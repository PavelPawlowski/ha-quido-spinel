"""One TCP session to one Quido: single reader task, single in-flight request broker.

Rules enforced here (see docs/design.md):

* exactly one reader task per session; nothing else reads the socket;
* at most one solicited transaction in flight; waiters are served by priority, then FIFO;
* every received frame is fully validated (framing, checksum, sender address, SIG
  correlation, instruction schema) *before* it can complete a request, refresh the
  liveness timestamp or reach the notification callback;
* a timed-out SIG is quarantined and never reused during the quarantine window;
* a new connection epoch drops every pending request and buffered byte of the old one;
* only a closed allow-list can be sent: reads, separately permitted output writes and - under explicit
  opt-in with a concrete verified address - notification and single-channel counter-edge writes; all
  other configuration instructions are rejected;
* writes are never retried here.
"""

from __future__ import annotations

import asyncio
import contextlib
import heapq
import itertools
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from . import messages as msg
from .frame import Frame, encode_request
from .stream import StreamDecoder

READ_CHUNK = 4096


class ConnectionLost(Exception):
    """The session ended (or could not be established)."""


class RequestTimeout(Exception):
    """No valid response arrived in time; the outcome on the device is unknown."""


class DeviceError(Exception):
    """The device answered with a non-zero ACK."""

    def __init__(self, ack: int, payload: bytes = b""):
        super().__init__(f"device ACK 0x{ack:02X}")
        self.ack = ack
        self.payload = bytes(payload)

    @property
    def unsupported(self) -> bool:
        """The verified unknown-instruction reply: ACK 02 with a clean (empty) error schema. Anything else
        (timeouts, other ACKs, payload on an error) is NOT evidence that a command is unsupported."""
        return self.ack == 2 and not self.payload


class InvalidResponse(Exception):
    """A well-framed response violated the instruction schema."""


class ForbiddenInstruction(Exception):
    """The instruction is not on the integration's allow-list."""


class SendCancelled(Exception):
    """The caller's send precondition failed at the last moment: NOTHING was written."""


class NoFreeSig(Exception):
    """Every SIG is in flight or quarantined."""


@dataclass
class Stats:
    valid_frames: int = 0
    invalid_frames: int = 0
    foreign_address_frames: int = 0
    stale_frames: int = 0
    ignored_unsolicited: int = 0
    invalid_notifications: int = 0
    partial_timeouts: int = 0
    timeouts: int = 0
    reconnects: int = 0


@dataclass
class _Pending:
    epoch: int
    sig: int
    req: msg.Request
    future: asyncio.Future = field(default_factory=lambda: asyncio.get_running_loop().create_future())


class _Gate:
    """Mutual exclusion with bounded priority: lower number first, but never indefinitely.

    Policy (internal, not configurable): the best-priority waiter is served, except that after
    ``MAX_BURST`` consecutive grants that overtook an older waiter, the *oldest* waiter is served
    next. User actions stay responsive; background work waits at most ``MAX_BURST`` overtakes.
    """

    MAX_BURST = 8

    def __init__(self) -> None:
        self._heap: list[tuple[int, int, asyncio.Future]] = []
        self._busy = False
        self._seq = itertools.count()
        self._burst = 0

    async def acquire(self, priority: int) -> None:
        if not self._busy and not self._heap:
            self._busy = True
            return
        fut = asyncio.get_running_loop().create_future()
        self._heap.append((priority, next(self._seq), fut))
        try:
            await fut
        except asyncio.CancelledError:
            self._heap = [w for w in self._heap if w[2] is not fut]
            if fut.done() and not fut.cancelled():
                self.release()
            raise

    def release(self) -> None:
        self._heap = [w for w in self._heap if not w[2].done()]
        if not self._heap:
            self._busy = False
            self._burst = 0
            return
        oldest = min(self._heap, key=lambda w: w[1])
        best = min(self._heap, key=lambda w: (w[0], w[1]))
        pick = oldest if self._burst >= self.MAX_BURST else best
        self._burst = self._burst + 1 if pick is not oldest else 0
        self._heap.remove(pick)
        pick[2].set_result(None)  # ownership handed over, stays busy


class QuidoConnection:
    def __init__(
        self,
        host: str,
        port: int,
        address: int | None,
        *,
        request_timeout: float = 1.0,
        connect_timeout: float = 5.0,
        partial_timeout: float = 1.0,
        quarantine: float = 10.0,
        sig_pool=range(1, 0xF0),
        clock: Callable[[], float] = time.monotonic,
        on_notification: Callable[[int, Any], None] | None = None,
        on_disconnect: Callable[[int, str], None] | None = None,
        n_inputs: int | None = None,
        max_invalid_frames: int = 16,
    ) -> None:
        self.host, self.port, self.address = host, port, address
        self.request_timeout = request_timeout
        self.connect_timeout = connect_timeout
        self.partial_timeout = partial_timeout
        self.quarantine = quarantine
        self._sig_pool = tuple(sig_pool)
        self._blocked = False
        self._clock = clock
        self._on_notification = on_notification
        self._on_disconnect = on_disconnect
        self.n_inputs = n_inputs
        self._max_invalid = max_invalid_frames
        self.stats = Stats()
        self.epoch = 0
        self.connected = False
        self.last_valid_rx: float | None = None
        self.peer_address: int | None = None  # sender of the last valid frame (probe with 0xFE)
        self._reader_task: asyncio.Task | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._decoder = StreamDecoder()
        self._pending: _Pending | None = None
        self._gate = _Gate()
        self._quarantined: dict[int, float] = {}
        self._sig_cursor = 0
        self._invalid_run = 0

    # ------------------------------------------------------------ lifecycle

    def block(self) -> None:
        """Terminal and synchronous: no request (read or write) is handed to the socket and no connection is
        opened from now on. Requests already on the wire cannot be recalled; ``close()`` still works."""
        self._blocked = True

    async def connect(self) -> None:
        if self._blocked:
            raise ConnectionLost("blocked")
        if self.connected:
            return
        await self._join_reader()
        try:
            reader, writer = await asyncio.wait_for(
                asyncio.open_connection(self.host, self.port), self.connect_timeout
            )
        except (OSError, TimeoutError) as err:
            raise ConnectionLost(f"cannot connect: {type(err).__name__}") from err
        self.epoch += 1
        self.stats.reconnects += 1
        self._decoder = StreamDecoder()
        self._pending = None
        self._quarantined.clear()
        self._invalid_run = 0
        self._writer = writer
        self.connected = True
        self._reader_task = asyncio.create_task(self._reader_loop(reader, self.epoch), name="quido-reader")

    async def close(self) -> None:
        self._teardown("closed")
        await self._join_reader()

    async def _join_reader(self) -> None:
        task, self._reader_task = self._reader_task, None
        if task and not task.done():
            task.cancel()
        if task:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    def _teardown(self, reason: str) -> None:
        if not self.connected:
            return
        self.connected = False
        pending, self._pending = self._pending, None
        if pending and not pending.future.done():
            pending.future.set_exception(ConnectionLost(reason))
        writer, self._writer = self._writer, None
        if writer:
            with contextlib.suppress(Exception):
                writer.close()
        self._decoder.reset()
        if self._on_disconnect:
            self._on_disconnect(self.epoch, reason)

    # --------------------------------------------------------------- reader

    async def _reader_loop(self, reader: asyncio.StreamReader, epoch: int) -> None:
        deadline: float | None = None  # absolute monotonic end of the current partial candidate
        try:
            while True:
                timeout = None
                if deadline is not None:
                    timeout = deadline - self._clock()
                    if timeout <= 0:
                        self.stats.partial_timeouts += 1
                        self._decoder.reset()
                        deadline = None
                        timeout = None
                try:
                    data = await asyncio.wait_for(reader.read(READ_CHUNK), timeout)
                except TimeoutError:
                    self.stats.partial_timeouts += 1
                    self._decoder.reset()
                    deadline = None
                    continue
                if not data:
                    self._teardown("eof")
                    return
                before = self._decoder.invalid_frames
                discarded = self._decoder.discarded_bytes
                had_partial = self._decoder.has_partial
                frames = self._decoder.feed(data)
                invalid = self._decoder.invalid_frames - before
                self.stats.invalid_frames += invalid
                self._invalid_run += invalid
                if frames:
                    self._invalid_run = 0
                if self._invalid_run > self._max_invalid:
                    self._teardown("invalid stream")
                    return
                # the deadline belongs to the candidate: it starts when a candidate starts and is only
                # cleared by completion/discard; further trickled bytes never extend it
                if not self._decoder.has_partial:
                    deadline = None
                elif deadline is None or frames or self._decoder.discarded_bytes != discarded or not had_partial:
                    deadline = self._clock() + self.partial_timeout
                for frame in frames:
                    if epoch != self.epoch or not self.connected:
                        return
                    self._on_frame(frame, epoch)
        except (OSError, asyncio.IncompleteReadError) as err:
            self._teardown(f"read error {type(err).__name__}")

    def _on_frame(self, frame: Frame, epoch: int) -> None:
        if self.address is not None and frame.address != self.address:
            self.stats.foreign_address_frames += 1
            return
        self.peer_address = frame.address
        if 0x0A <= frame.code <= 0x0F:
            self._on_unsolicited(frame, epoch)
            return
        pending = self._pending
        if pending is None or pending.epoch != epoch or pending.sig != frame.sig or pending.future.done():
            self.stats.stale_frames += 1
            return
        if frame.code != 0 and frame.data:
            # an error reply has no data: a payload violates the error schema, so it is not a response at all
            # (no completion, no liveness, no state); the request waits for a valid reply or its timeout
            self.stats.invalid_frames += 1
            return
        if frame.code != 0:
            self.stats.valid_frames += 1
            self.last_valid_rx = self._clock()
            pending.future.set_exception(DeviceError(frame.code, frame.data))
            return
        try:
            result = pending.req.parse(frame.data)
        except msg.MessageError:
            # a schema-invalid payload is not a response: it never completes the request, never refreshes
            # liveness; the request keeps waiting for a valid reply or its normal bounded timeout
            self.stats.invalid_frames += 1
            return
        self.stats.valid_frames += 1
        self.last_valid_rx = self._clock()
        pending.future.set_result(result)

    def _on_unsolicited(self, frame: Frame, epoch: int) -> None:
        if self.n_inputs is None:
            self.stats.ignored_unsolicited += 1
            return
        try:
            note = msg.parse_notification(frame, self.n_inputs)
        except msg.MessageError:
            self.stats.invalid_notifications += 1
            self.stats.invalid_frames += 1
            return
        if note is None:
            self.stats.ignored_unsolicited += 1
            return
        self.stats.valid_frames += 1
        self.last_valid_rx = self._clock()
        if self._on_notification:
            self._on_notification(epoch, note)

    # -------------------------------------------------------------- requests

    def _alloc_sig(self) -> int:
        now = self._clock()
        for sig in [s for s, until in self._quarantined.items() if until <= now]:
            del self._quarantined[sig]
        n = len(self._sig_pool)
        for step in range(n):
            sig = self._sig_pool[(self._sig_cursor + step) % n]
            if sig not in self._quarantined:
                self._sig_cursor = (self._sig_cursor + step + 1) % n
                return sig
        raise NoFreeSig("all SIG values are quarantined")

    def _check_allowed(
        self, req: msg.Request, allow_write: bool, allow_notification_write: bool = False, allow_counter_write: bool = False
    ) -> None:
        if req.write and req.kind == "counter":
            if req.inst not in msg.COUNTER_WRITE_INSTRUCTIONS or not allow_counter_write:
                raise ForbiddenInstruction(f"counter write 0x{req.inst:02X} not permitted")
            if self.address is None or not 0 <= self.address <= 0xFD:
                raise ForbiddenInstruction("a configuration write needs a concrete verified address")
            # exactly one selected channel 1..60: never selector 0, never 61..63, never a batch
            if len(req.data) != 1 or not 1 <= (req.data[0] & 0x3F) <= msg.MAX_COUNTERS or req.data[0] >> 6 == 0:
                raise ForbiddenInstruction("counter write must select exactly one channel 1..60 with a non-off edge")
        elif req.write and req.kind == "notification":
            if req.inst not in msg.NOTIFICATION_WRITE_INSTRUCTIONS or not allow_notification_write:
                raise ForbiddenInstruction(f"notification write 0x{req.inst:02X} not permitted")
            if self.address is None or not 0 <= self.address <= 0xFD:  # never universal FE / broadcast FF
                raise ForbiddenInstruction("a configuration write needs a concrete verified address")
        elif req.write:
            if req.kind != "output" or req.inst not in msg.WRITE_INSTRUCTIONS or not allow_write:
                raise ForbiddenInstruction(f"write instruction 0x{req.inst:02X} not permitted")
        elif req.inst not in msg.READ_INSTRUCTIONS:
            raise ForbiddenInstruction(f"instruction 0x{req.inst:02X} not on the read allow-list")
        elif req.inst == msg.INST_COUNTER_READ and not (
            req.data == b"\x00" or (req.data and all(1 <= b <= msg.MAX_COUNTERS for b in req.data))
        ):
            # only "all, C=0" or explicit counters 1..60: never the reset-after-read bit, the reserved bit, 0 mixed in
            raise ForbiddenInstruction("a counter read must be all (0x00) or plain counter numbers 1..60 (no reset bit)")

    async def request(
        self,
        req: msg.Request,
        *,
        allow_write: bool = False,
        allow_notification_write: bool = False,
        allow_counter_write: bool = False,
        retries: int = 0,
        priority: int = 5,
        precondition: Callable[[], bool] | None = None,
    ) -> Any:
        """Send one request. ``precondition`` is evaluated synchronously *after* every await
        (broker queue, SIG allocation) and immediately before the bytes are handed to the socket;
        returning False raises :class:`SendCancelled` with nothing written. Bytes already handed
        to the socket cannot be recalled."""
        self._check_allowed(req, allow_write, allow_notification_write, allow_counter_write)
        if self._blocked:
            raise ConnectionLost("blocked")
        attempts = 1 + (0 if req.write else max(0, retries))
        await self._gate.acquire(priority)
        try:
            last: Exception | None = None
            for _ in range(attempts):
                try:
                    return await self._transact(req, precondition)
                except RequestTimeout as err:
                    last = err
            assert last is not None
            raise last
        finally:
            self._gate.release()

    async def _transact(self, req: msg.Request, precondition: Callable[[], bool] | None = None) -> Any:
        if not self.connected or self._writer is None:
            raise ConnectionLost("not connected")
        if self._blocked:  # re-checked after every wait (queue, retry), immediately before the socket
            raise ConnectionLost("blocked")
        sig = self._alloc_sig()
        pending = _Pending(self.epoch, sig, req)
        self._pending = pending
        address = self.address if self.address is not None else 0xFE
        frame = encode_request(address, sig, req.inst, req.data)
        wrote = False
        try:
            if precondition is not None and not precondition():
                self._pending = None
                raise SendCancelled("send precondition no longer holds")
            self._writer.write(frame)
            wrote = True  # from here on the request may be on the wire: it can no longer be "unsent"
            mark = getattr(precondition, "mark_written", None)
            if mark is not None:
                mark()
            await asyncio.wait_for(self._writer.drain(), self.request_timeout)
            return await asyncio.wait_for(asyncio.shield(pending.future), self.request_timeout)
        except TimeoutError:
            self.stats.timeouts += 1
            self._quarantined[sig] = self._clock() + self.quarantine
            if not self.connected:
                raise ConnectionLost("closed while waiting") from None
            raise RequestTimeout(f"no valid response to 0x{req.inst:02X}") from None
        except OSError as err:
            self._teardown(f"write error {type(err).__name__}")
            raise ConnectionLost("write failed") from err
        finally:
            if self._pending is pending:
                self._pending = None
            if not pending.future.done():
                if wrote:  # cancelled/aborted after the write: a late ACK must never match a reused SIG
                    self._quarantined[sig] = self._clock() + self.quarantine
                pending.future.cancel()
