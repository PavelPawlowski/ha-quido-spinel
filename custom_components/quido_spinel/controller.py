"""Per-entry output controller: requested targets, readback, authority, conflicts.

Invariants (docs/design.md, "Outputs"):

* the *requested* state (persisted ``TargetRecord.desired``) and the *readback* state are
  different things; entities report the readback, never the request;
* an explicit online command first saves the new target+generation under the storage
  lock; a failed save means nothing is sent;
* every send and every readback commit re-checks generation, availability and identity,
  so an older command can never confirm or overwrite a newer one;
* a write timeout is followed by a readback before anything is resent; at most three
  writes per episode, then the conflict latch (persisted, restart does not clear it);
* offline: new commands are rejected, targets are retained, nothing is queued;
* nothing here sends OFF on unload or removal.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Protocol

from .models import (
    AUTHORITY_DEVICE,
    AUTHORITY_HA,
    OUTPUT_TYPES,
    PERSISTENT_TYPES,
    SAME_SEMANTICS,
    TargetRecord,
    Transition,
)
from .protocol.messages import PulseState, pulse_seconds_to_ticks
from .protocol.tcp import ConnectionLost, DeviceError, InvalidResponse, RequestTimeout, SendCancelled
from .storage import QuidoStorage, StoreReadOnly, StoreSaveError

MAX_WRITES_PER_EPISODE = 3
MAX_EXTERNAL_CORRECTIONS = 3
# Set around every link write: a zero-argument predicate the transport evaluates immediately before the
# bytes reach the socket (see QuidoConnection.request(precondition=...)).
SEND_GUARD: contextvars.ContextVar = contextvars.ContextVar("quido_send_guard", default=None)
_LINK_ERRORS = (RequestTimeout, DeviceError, ConnectionLost, InvalidResponse)


class SendGuard:
    """Callable precondition handed to the transport; the transport marks it once the bytes were handed
    to the socket, so a later cancellation can tell *provably unsent* from *maybe sent*."""

    def __init__(self, check, clock: Callable[[], float] = time.monotonic) -> None:
        self._check = check
        self._clock = clock
        self.written = False
        self.written_at: float | None = None  # monotonic time of the actual socket handoff

    def __call__(self) -> bool:
        return bool(self._check())

    def mark_written(self) -> None:
        self.written = True
        if self.written_at is None:
            self.written_at = self._clock()


class SendAmbiguous(Exception):
    """A write was cancelled after it may have reached the socket: the outcome is unknown."""


class CommandRejected(Exception):
    """A user/automation action was refused; ``reason`` is a stable translation key."""

    def __init__(self, reason: str, **placeholders: Any):
        super().__init__(reason)
        self.reason = reason
        self.placeholders = placeholders


_LOGGER = logging.getLogger(__name__)

PULSE_TICK_S = 0.5  # the device counts pulse time in 0.5 s ticks
PULSE_VERIFY_MARGIN_S = 0.1  # added to the configured length (and to a reported remaining time) before a targeted readback
PULSE_VERIFY_GRACE_S = 10.0  # fixed, bounded window after the margin in which a non-idle/failed check may be retried
PULSE_VERIFY_MIN_INTERVAL_S = 0.5  # lower bound of the spacing of those checks (never a busy loop)


class PulseOutcomeUnknown(CommandRejected):
    """The pulse ACK was lost: the contact may or may not have moved. Never resent."""

    def __init__(self):
        super().__init__("pulse_unknown")


@dataclass(eq=False)
class _Pulse:
    """One in-memory pulse attempt (identity-compared: an older attempt can never touch a newer one)."""

    token: int
    epoch: int  # mode epoch at the press
    link_epoch: Any  # session generation (connection epoch + identity session) when the preflight started
    duration_s: float
    strict_session: bool = False  # wait mode: the preflight evidence is valid for exactly this session, up to the socket handoff
    phase: str = "sending"  # sending (reserved, 0x23 not acknowledged) | verifying | uncertain
    sent_at: float | None = None  # monotonic, socket handoff
    next_check_s: float = 0.5  # pacing hint left by the last check


@dataclass(frozen=True)
class TransitionPlan:
    new_type: str
    new_epoch: int
    keeps_target: bool


class _BaselineSuperseded(Exception):
    """Raised inside a Store mutation: the baseline must not be written (``superseded`` = a newer target, ``stale`` = stale read)."""


@dataclass(frozen=True)
class TransitionRequest:
    channel: int
    new_type: str
    new_authority: str


@dataclass(frozen=True)
class TransitionUndo:
    channel: int
    epoch: int
    authority: str


@dataclass(frozen=True)
class StartupIssue:
    channel: int
    reason: str


class DeviceLink(Protocol):
    online: bool
    identity_ok: bool

    async def set_output(self, channel: int, on: bool) -> None: ...
    async def read_outputs(self) -> tuple[bool, ...]: ...
    async def start_pulse(self, channel: int, ticks: int) -> None: ...
    async def read_pulse(self, channel: int) -> PulseState: ...


@dataclass
class OutputConfig:
    type: str = "switch"
    authority: str = AUTHORITY_HA
    mode_epoch: int = 1
    pulse_s: float = 0.5
    pulse_mode: str = "wait"  # wait (default) | restart: see docs/design.md "7. Pulse"
    enabled: bool = True


@dataclass(frozen=True)
class OutputView:
    type: str
    authority: str
    desired: bool | None
    state: bool | None  # readback
    confirmed: bool
    pending: bool
    conflict: bool
    suspended: bool
    store_blocked: bool
    generation: int
    guard_state: str = "none"
    needs_bootstrap: bool = False  # waits for a fresh identity + hardware read; every write is refused meanwhile


class OutputController:
    def __init__(
        self,
        storage: QuidoStorage,
        link: DeviceLink,
        cfg: dict[int, OutputConfig],
        *,
        clock: Callable[[], float] = time.monotonic,
        wall: Callable[[], float] = time.time,
        on_change: Callable[[], None] | None = None,
        output_allowed: Callable[[int], bool] | None = None,
    ) -> None:
        self._output_allowed = output_allowed or (lambda ch: True)  # live registry view, no I/O
        self.storage = storage
        self.link = link
        self.cfg = cfg
        self._clock = clock
        self._wall = wall
        self._on_change = on_change
        self._closed = False
        self._shutdown = False
        self._readback: tuple[bool, ...] | None = None
        self._locks: dict[int, asyncio.Lock] = {}
        self._needs_bootstrap: set[int] = set()
        self._store_blocked: set[int] = set()
        self._external: dict[tuple[int, int], int] = {}
        self._disabled: set[int] = {c for c, o in cfg.items() if not o.enabled}
        self._pulses: dict[int, _Pulse] = {}  # RAM only, at most one per output (bounded by the output count)
        self._sleep: Callable[[float], Awaitable[None]] = asyncio.sleep  # injectable for deterministic tests
        self._watchdogs: dict[int, asyncio.Task] = {}
        self._token_seq = 0
        self._sends: dict[int, set[asyncio.Task]] = {}
        self._cancelled_sends: set[asyncio.Task] = set()

    # ------------------------------------------------------------- helpers

    def _lock(self, ch: int) -> asyncio.Lock:
        return self._locks.setdefault(ch, asyncio.Lock())

    def _changed(self) -> None:
        if self._on_change:
            self._on_change()

    def _rec(self, ch: int) -> TargetRecord | None:
        return self.storage.doc.outputs.get(ch)

    def _is_ha(self, ch: int) -> bool:
        return self.cfg[ch].authority == AUTHORITY_HA

    def view(self, channel: int) -> OutputView:
        rec = self._rec(channel)
        cfg = self.cfg[channel]
        state = None
        if self._readback is not None and channel <= len(self._readback):
            state = self._readback[channel - 1]
        desired = rec.desired if rec and cfg.authority == AUTHORITY_HA else None
        return OutputView(
            type=cfg.type,
            authority=cfg.authority,
            desired=desired,
            state=state,
            confirmed=desired is not None and state == desired,
            pending=desired is not None and state != desired and not (rec and (rec.conflict or rec.suspended)),
            conflict=bool(rec and rec.conflict),
            suspended=bool(rec and rec.suspended),
            store_blocked=channel in self._store_blocked or (self._is_ha(channel) and bool(self.storage.problem)),
            generation=rec.generation if rec else 0,
            guard_state=self._guard_state(channel),
            needs_bootstrap=channel in self._needs_bootstrap,
        )

    def _require_online(self) -> None:
        if self._closed:
            raise CommandRejected("closed")
        if not self.link.online:
            raise CommandRejected("offline")
        if not self.link.identity_ok:
            raise CommandRejected("identity")

    def _gate_persistent(self, ch: int) -> None:
        if ch not in self.cfg or self.cfg[ch].type not in PERSISTENT_TYPES:
            raise CommandRejected("mode")
        self._require_online()
        if self._is_disabled(ch):
            raise CommandRejected("disabled")
        if ch in self._needs_bootstrap:
            raise CommandRejected("needs_bootstrap")  # after a re-enable: fresh identity/readback first
        if self._is_ha(ch):
            if self.storage.problem or ch in self._store_blocked:
                raise CommandRejected("store")
            rec = self._rec(ch)
            if rec and rec.suspended:
                raise CommandRejected("suspended")
            if rec and rec.mode_epoch != self.cfg[ch].mode_epoch:
                raise CommandRejected("suspended")

    async def _send(self, ch: int, factory, guard) -> None:
        """Run one link write as a cancellable task with a last-moment guard.

        Invalidation (disable, shutdown, newer target, suspend, type/authority change) cancels the task
        while it still waits for the broker; the guard additionally stops it at the final synchronous
        check before the socket write. Bytes already written cannot be recalled.
        """

        if not isinstance(guard, SendGuard):
            guard = SendGuard(guard, self._clock)

        async def run() -> None:
            SEND_GUARD.set(guard)
            await factory()

        task = asyncio.ensure_future(run())
        self._sends.setdefault(ch, set()).add(task)
        try:
            await task
        except asyncio.CancelledError:
            if task in self._cancelled_sends:
                self._cancelled_sends.discard(task)
                if guard.written:
                    raise SendAmbiguous("cancelled after the write") from None
                raise SendCancelled("invalidated") from None
            task.cancel()
            raise
        finally:
            self._sends.get(ch, set()).discard(task)

    def _invalidate_sends(self, ch: int | None = None) -> None:
        for c, tasks in list(self._sends.items()):
            if ch is None or c == ch:
                for t in list(tasks):
                    if not t.done():
                        self._cancelled_sends.add(t)
                        t.cancel()

    def _device_ok(self, ch: int) -> bool:
        rec = self._rec(ch)
        cfg = self.cfg.get(ch)
        return bool(
            cfg
            and not self._closed
            and self.link.online
            and self.link.identity_ok
            and not self._is_disabled(ch)
            and ch not in self._needs_bootstrap
            and cfg.authority == AUTHORITY_DEVICE
            and cfg.type in PERSISTENT_TYPES
            and not (rec and rec.suspended)
        )

    def _is_disabled(self, ch: int) -> bool:
        """Runtime flag OR the current registry state: authoritative at every send, also before bootstrap."""
        return ch in self._disabled or not self._output_allowed(ch)

    def set_enabled(self, channel: int, enabled: bool) -> None:
        """Child device enable/disable: pauses writes; re-enabling needs a fresh bootstrap."""
        if enabled:
            self._disabled.discard(channel)
            self._needs_bootstrap.add(channel)
        else:
            self._disabled.add(channel)
            self._invalidate_sends(channel)
            self._cancel_watchdogs(channel)
            self._pulses.pop(channel, None)  # RAM only: a disabled child is re-verified from the hardware after re-enable
        self._changed()

    def begin_shutdown(self) -> None:
        """Synchronous gate (Home Assistant stopping): reject commands, invalidate queued/pending sends."""
        self._closed = True
        self._shutdown = True
        self._invalidate_sends()
        self._cancel_watchdogs()
        self._pulses.clear()

    def resume(self) -> None:
        if self._shutdown:
            return
        self._closed = False
        self._needs_bootstrap.update(self.cfg)

    async def shutdown(self) -> None:
        """Unload/remove: stop acting; never touches the relays."""
        self._closed = True
        self._invalidate_sends()
        self._cancel_watchdogs()
        self._pulses.clear()  # RAM only: after a resume/reload the next press is derived from the hardware

    # ------------------------------------------------------------ commands

    async def command(self, channel: int, on: bool) -> None:
        self._gate_persistent(channel)
        if not self._is_ha(channel):
            await self._device_authority_write(channel, on)
            return
        gen = await self._save_target(channel, on)
        await self._enforce(channel, gen)

    async def _device_authority_write(self, ch: int, on: bool) -> None:
        async with self._lock(ch):
            if not self._device_ok(ch):  # re-validated after the lock wait
                raise CommandRejected("closed" if self._closed else "disabled" if self._is_disabled(ch) else "offline")
            try:
                await self._send(ch, lambda: self.link.set_output(ch, on), lambda: self._device_ok(ch))
            except (SendCancelled, SendAmbiguous) as err:
                raise CommandRejected("closed" if self._closed else "disabled" if self._is_disabled(ch) else "offline") from err
            except RequestTimeout:
                pass  # outcome unknown: the readback below is the truth
            except _LINK_ERRORS as err:
                raise CommandRejected("offline") from err
            await self._refresh_readback()

    async def _refresh_readback(self) -> None:
        with contextlib.suppress(*_LINK_ERRORS):
            self._readback = await self.link.read_outputs()
        self._changed()

    async def _save_target(self, ch: int, on: bool) -> int:
        box: dict[str, int] = {}
        cfg = self.cfg[ch]

        def mutate(doc):
            rec = doc.outputs.get(ch) or TargetRecord(channel=ch)
            rec.mode_epoch = cfg.mode_epoch
            rec.authority = AUTHORITY_HA
            rec.desired = on
            rec.generation += 1
            rec.conflict = False  # an explicit new command starts a new episode
            doc.outputs[ch] = rec
            box["gen"] = rec.generation

        try:
            await self.storage.save(mutate)
        except (StoreSaveError, StoreReadOnly) as err:
            raise CommandRejected("store") from err
        self._invalidate_sends(ch)  # an older generation must not reach the wire any more
        self._changed()
        return box["gen"]

    def _runnable(self, ch: int, gen: int) -> bool:
        rec = self._rec(ch)
        return bool(
            not self._closed
            and self.link.online
            and self.link.identity_ok
            and not self._is_disabled(ch)
            and ch not in self._needs_bootstrap
            and rec
            and rec.generation == gen
            and rec.desired is not None
            and not rec.suspended
            and not rec.conflict
            and rec.mode_epoch == self.cfg[ch].mode_epoch
        )

    async def _enforce(self, ch: int, gen: int) -> None:
        async with self._lock(ch):
            for _ in range(MAX_WRITES_PER_EPISODE):
                if not self._runnable(ch, gen):
                    return
                want = self._rec(ch).desired  # type: ignore[union-attr]
                try:
                    await self._send(ch, lambda w=want: self.link.set_output(ch, w), lambda: self._runnable(ch, gen))
                except (SendCancelled, SendAmbiguous):
                    return  # superseded/disabled/shut down; a maybe-written write is corrected by the next readback
                except RequestTimeout:
                    pass  # unknown outcome: read back before deciding to resend
                except ConnectionLost:
                    return
                except _LINK_ERRORS:
                    continue
                if not self._runnable(ch, gen):
                    return  # superseded: this ACK must not touch the newer target
                try:
                    readback = await self.link.read_outputs()
                except _LINK_ERRORS:
                    continue
                if not self._runnable(ch, gen):
                    return
                self._readback = readback
                self._changed()
                if readback[ch - 1] == want:
                    return
            if self._runnable(ch, gen):
                await self._latch_conflict(ch, gen)

    async def _latch_conflict(self, ch: int, gen: int) -> None:
        def mutate(doc):
            rec = doc.outputs.get(ch)
            if rec and rec.generation == gen:
                rec.conflict = True

        try:
            await self.storage.save(mutate)
        except (StoreSaveError, StoreReadOnly):
            self._store_blocked.add(ch)
        self._changed()

    async def retry_conflict(self, channel: int) -> None:
        self._require_online()
        rec = self._rec(channel)
        if not rec or not rec.conflict or rec.desired is None:
            return
        box: dict[str, int] = {}

        def mutate(doc):
            r = doc.outputs[channel]
            r.conflict = False
            r.generation += 1
            box["gen"] = r.generation

        try:
            await self.storage.save(mutate)
        except (StoreSaveError, StoreReadOnly) as err:
            raise CommandRejected("store") from err
        await self._enforce(channel, box["gen"])

    # --------------------------------------------------- bootstrap and polls

    async def bootstrap(self, readback: tuple[bool, ...], generations: dict[int, int] | None = None) -> None:
        """After a verified identity and a fresh output read: baseline or restore, never guess.

        ``generations`` = ``self.generations()`` captured by the caller BEFORE ``readback`` was read. Where a record moved since
        (an import tombstoned it, a command saved a target) the snapshot is stale for that channel: it is neither baselined nor used
        to decide an enforce; a fresh read is taken instead, or the channel stays pending (fail-closed, no relay write)."""
        self._readback = readback
        if self._closed or not self.link.online or not self.link.identity_ok:
            return
        self._needs_bootstrap.clear()
        self._store_blocked.clear()
        for ch, cfg in self.cfg.items():
            if cfg.type not in PERSISTENT_TYPES or self._is_disabled(ch) or cfg.authority != AUTHORITY_HA:
                continue
            if self.storage.problem:
                continue
            rec = self._rec(ch)
            if rec and (rec.suspended or rec.conflict):
                continue
            if rec and rec.mode_epoch != cfg.mode_epoch:
                await self._suspend(ch, "mode_epoch_mismatch")
                continue
            snap_gen = generations.get(ch, 0) if generations is not None else (rec.generation if rec else 0)
            if rec is None or rec.desired is None:
                await self._baseline(ch, readback[ch - 1], snap_gen)
                continue
            state = readback[ch - 1]
            if rec.generation != snap_gen:  # the target is newer than the snapshot: do not decide from stale information
                fresh = await self._fresh_state(ch)
                if fresh is None:
                    self._needs_bootstrap.add(ch)
                    continue
                state = fresh[1]
                rec = self._rec(ch)
                if rec is None or rec.desired is None or rec.generation != fresh[0]:
                    # tombstoned again, or a newer target was saved WHILE this fresh read was in flight: the read is stale for the
                    # new record. Whoever changed it owns its enforcement (a command enforces its own target); deciding from this
                    # read would only add a redundant relay frame.
                    continue
            if state != rec.desired:
                await self._enforce(ch, rec.generation)
        self._changed()

    async def _suspend(self, ch: int, reason: str) -> None:
        def mutate(doc):
            rec = doc.outputs.get(ch) or TargetRecord(channel=ch)
            rec.suspended = True
            rec.suspend_reason = reason
            doc.outputs[ch] = rec

        with contextlib.suppress(StoreSaveError, StoreReadOnly):
            await self.storage.save(mutate)

    def generations(self) -> dict[int, int]:
        """Record generation of every output right now (0 = no record). Capture it BEFORE a hardware snapshot is read and hand it
        to ``bootstrap``: a snapshot is only valid for the generations that existed when it was taken."""
        return {ch: (self._rec(ch).generation if self._rec(ch) else 0) for ch in self.cfg}

    async def _baseline(self, ch: int, state: bool, expect_gen: int | None = None, *, fresh: bool = True) -> str:
        """Take ``state`` (a hardware read) as the requested state - but only while NO target exists and the read is current.

        Compare-and-set at the real save boundary (inside the Store's own lock): if a newer explicit target was saved after the
        read (``desired`` is set) nothing is written (``superseded``). If the record changed after the read without a target
        (e.g. a tombstone written by an import meanwhile) the read is **stale**: it is never written; one fresh read is taken
        and tried once more, otherwise the channel waits for the next bootstrap (``pending_read``, fail-closed, nothing sent).
        Returns ``done`` | ``superseded`` | ``store_failed`` | ``pending_read``.
        """
        result = await self._baseline_once(ch, state, expect_gen)
        if result != "stale":
            return result
        if not fresh or ch in self._needs_bootstrap:
            self._needs_bootstrap.add(ch)
            return "pending_read"
        value = await self._fresh_state(ch)
        if value is None:
            self._needs_bootstrap.add(ch)  # a real read at the next bootstrap decides; nothing is invented
            return "pending_read"
        gen0, state = value
        result = await self._baseline_once(ch, state, gen0)
        if result == "stale":
            self._needs_bootstrap.add(ch)
            return "pending_read"
        return result

    async def _fresh_state(self, ch: int) -> tuple[int, bool] | None:
        """(generation captured before the read, hardware state of ``ch``) or None when it cannot be read now."""
        if self._closed or not self.link.online or not self.link.identity_ok:
            return None
        gen0 = self.generations().get(ch, 0)
        try:
            return gen0, (await self.link.read_outputs())[ch - 1]
        except _LINK_ERRORS:
            return None

    async def _baseline_once(self, ch: int, state: bool, expect_gen: int | None) -> str:
        cfg = self.cfg[ch]

        def mutate(doc):
            rec = doc.outputs.get(ch)
            gen = rec.generation if rec else 0
            if rec is not None and rec.desired is not None:
                raise _BaselineSuperseded("superseded")
            if expect_gen is not None and gen != expect_gen:
                raise _BaselineSuperseded("stale")
            rec = rec or TargetRecord(channel=ch)
            rec.mode_epoch = cfg.mode_epoch
            rec.authority = AUTHORITY_HA
            rec.desired = state
            rec.generation += 1
            rec.conflict = False
            doc.outputs[ch] = rec

        try:
            await self.storage.save(mutate)
        except _BaselineSuperseded as why:
            return str(why)
        except (StoreSaveError, StoreReadOnly):
            self._store_blocked.add(ch)  # no HA-authoritative writes until storage works
            return "store_failed"
        return "done"

    async def observe_readback(self, readback: tuple[bool, ...]) -> None:
        """A validated periodic/notification readback; may start one bounded correction episode."""
        self._readback = readback
        self._changed()
        if self._closed or not self.link.online or not self.link.identity_ok:
            return
        for ch, cfg in self.cfg.items():
            if cfg.type not in PERSISTENT_TYPES or cfg.authority != AUTHORITY_HA:
                continue
            rec = self._rec(ch)
            if (
                not rec
                or rec.desired is None
                or rec.conflict
                or rec.suspended
                or self._is_disabled(ch)
                or ch in self._needs_bootstrap
                or self._lock(ch).locked()
                or readback[ch - 1] == rec.desired
            ):
                continue
            key = (ch, rec.generation)
            self._external[key] = self._external.get(key, 0) + 1
            if self._external[key] > MAX_EXTERNAL_CORRECTIONS:
                await self._latch_conflict(ch, rec.generation)
            else:
                await self._enforce(ch, rec.generation)

    # ------------------------------------------------------------ authority

    async def set_authority(self, channel: int, authority: str) -> None:
        if authority not in (AUTHORITY_HA, AUTHORITY_DEVICE):
            raise ValueError(authority)
        self._invalidate_sends(channel)
        if authority == AUTHORITY_DEVICE:
            desired = None
        else:
            self._require_online()
            try:
                desired = (await self.link.read_outputs())[channel - 1]
            except _LINK_ERRORS as err:
                raise CommandRejected("offline") from err

        def mutate(doc):
            rec = doc.outputs.get(channel) or TargetRecord(channel=channel)
            rec.authority = authority
            rec.desired = desired
            rec.generation += 1
            rec.conflict = False
            rec.mode_epoch = self.cfg[channel].mode_epoch
            doc.outputs[channel] = rec

        try:
            await self.storage.save(mutate)
        except (StoreSaveError, StoreReadOnly) as err:
            raise CommandRejected("store") from err
        self.cfg[channel].authority = authority
        self._changed()


    # ----------------------------------------------------------------- pulse
    # Pulse protection is RAM-only (owner decision 0.1.3): nothing here touches the Store. A restart/reload forgets
    # every running pulse; the next explicit press re-derives the truth from the hardware (0x30, 0x33).

    def _guard_state(self, ch: int) -> str:
        p = self._pulses.get(ch)
        if p is None:
            return "none"
        return "uncertain" if p.phase == "uncertain" else "in_flight"

    def _link_epoch(self) -> Any:
        return getattr(self.link, "epoch", 0)

    async def pulse(self, channel: int) -> None:
        """One hardware-timed pulse (0x23). Never retried, never replayed, never an OFF."""
        cfg = self.cfg.get(channel)
        if cfg is None or cfg.type != "button":
            raise CommandRejected("mode")
        self._require_online()
        if self._is_disabled(channel):
            raise CommandRejected("disabled")
        if channel in self._needs_bootstrap:
            raise CommandRejected("needs_bootstrap")
        try:
            ticks = pulse_seconds_to_ticks(cfg.pulse_s)
        except ValueError as err:
            raise CommandRejected("config") from err
        restart = cfg.pulse_mode == "restart"
        prev = self._pulses.get(channel)
        if prev is not None and (prev.phase == "sending" or not restart):
            # a concurrent press is rejected before the first await, so it never reaches the preflight. An overlapping press
            # during the previous send/ACK is always refused (OPEN with the owner: reject vs. queue); restart overwrites only
            # a pulse whose send finished.
            raise CommandRejected(self._pulse_guard_reason(channel))
        epoch = cfg.mode_epoch
        self._token_seq += 1
        mine = _Pulse(
            token=self._token_seq, epoch=epoch, link_epoch=self._link_epoch(), duration_s=ticks / 2, strict_session=not restart
        )
        self._pulses[channel] = mine  # reservation before any await: one attempt per channel at a time
        self._cancel_watchdogs(channel)
        self._changed()
        sent_started = False
        try:
            if not restart:  # restart is an explicit overwrite: a running timer or an ON output is exactly its case
                await self._pulse_preflight(channel, mine)
            self._require_online()  # re-validate after every await above (shutdown, offline, identity)
            self._pulse_revalidate(channel, mine)
            sg = SendGuard(lambda: self._pulse_ok(channel, mine), self._clock)
            sent_started = True
            try:
                await self._send(channel, lambda: self.link.start_pulse(channel, ticks), sg)  # once
            except SendCancelled as err:
                # the guard/cancellation fired before anything was written: nothing to be uncertain about
                self._drop_pulse(channel, mine, prev)
                raise CommandRejected(self._cancelled_reason(channel, mine)) from err
            except SendAmbiguous as err:
                # bytes may be on the wire: unknown outcome; no retry, no OFF
                self._note_handoff(mine, sg)
                self._mark_uncertain(channel, mine)
                raise PulseOutcomeUnknown() from err
            except asyncio.CancelledError:
                self._note_handoff(mine, sg)
                self._mark_uncertain(channel, mine)  # cancelled from outside: the write may or may not have happened
                raise
            except DeviceError as err:
                if err.ack in (2, 3, 4):  # the device refused the instruction: it did not run
                    self._drop_pulse(channel, mine, prev)
                    raise CommandRejected("device_error", ack=err.ack) from err
                self._note_handoff(mine, sg)
                self._mark_uncertain(channel, mine)
                raise PulseOutcomeUnknown() from err
            except _LINK_ERRORS as err:
                self._note_handoff(mine, sg)
                self._mark_uncertain(channel, mine)
                raise PulseOutcomeUnknown() from err
            self._note_handoff(mine, sg)
            if self._pulses.get(channel) is mine:
                mine.phase = "verifying"
                self._start_watchdog(channel, mine)  # accepted ACK only: the end of the pulse is verified, never assumed
        finally:
            if not sent_started:  # rejected, failed or cancelled before the send phase: nothing reached the device
                self._drop_pulse(channel, mine, prev)
            self._changed()

    def _same_session(self, p: _Pulse) -> bool:
        return self._link_epoch() == p.link_epoch

    def _cancelled_reason(self, channel: int, p: _Pulse) -> str:
        if self._closed:
            return "closed"
        if self._is_disabled(channel):
            return "disabled"
        cfg = self.cfg.get(channel)
        if cfg is None or cfg.type != "button" or cfg.mode_epoch != p.epoch:
            return "mode"
        if p.strict_session and self.link.online and self.link.identity_ok and not self._same_session(p):
            return "unverified"  # reconnected/re-identified since the evidence was read: stale, a new press must start over
        return "offline"

    async def _pulse_preflight(self, channel: int, p: _Pulse) -> None:
        """0x30 + 0x33 are ONE piece of evidence for ONE session: a connection/identity change between the two reads (or
        before the socket handoff, see ``_pulse_ok``) voids it - online + identity_ok at the end does not prove the same session."""
        try:
            readback = await self.link.read_outputs()
        except _LINK_ERRORS as err:
            raise CommandRejected("unverified") from err
        if not self._same_session(p):
            raise CommandRejected("unverified")
        self._readback = readback
        if readback[channel - 1]:
            raise CommandRejected("output_on")
        try:
            status = await self.link.read_pulse(channel)
        except DeviceError as err:
            if not err.unsupported:  # only a clean ACK 02 means "instruction unsupported"; anything else is unknown
                raise CommandRejected("unverified") from err
            status = None  # pulse status unsupported by this firmware: cannot prove "active"
        except _LINK_ERRORS as err:
            raise CommandRejected("unverified") from err
        if not self._same_session(p):
            raise CommandRejected("unverified")
        if status is not None and (status.on or status.remaining_ticks > 0):
            raise CommandRejected("pulse_active")

    def _drop_pulse(self, channel: int, p: _Pulse, restore: _Pulse | None = None) -> None:
        """Forget this pulse - only if it is still the current one (an older attempt never touches a newer one).

        ``restore`` is the pulse a restart press replaced: when nothing reached the device the old pulse is unchanged
        on the hardware, so it is tracked again."""
        if self._pulses.get(channel) is p:
            del self._pulses[channel]
            if restore is not None and not self._closed:
                self._pulses[channel] = restore
                if restore.phase == "verifying":
                    self._start_watchdog(channel, restore)
            self._changed()

    def _pulse_revalidate(self, channel: int, p: _Pulse) -> None:
        """Everything the first (synchronous) checks established, re-checked after the preflight awaits."""
        cfg = self.cfg.get(channel)
        if cfg is None or cfg.type != "button" or cfg.mode_epoch != p.epoch:
            raise CommandRejected("mode")
        if self._is_disabled(channel):
            raise CommandRejected("disabled")
        if channel in self._needs_bootstrap:
            raise CommandRejected("needs_bootstrap")
        if self._pulses.get(channel) is not p:
            raise CommandRejected("closed" if self._closed else "offline")
        if p.strict_session and not self._same_session(p):
            raise CommandRejected("unverified")

    def _pulse_ok(self, ch: int, p: _Pulse) -> bool:
        cfg = self.cfg.get(ch)
        return bool(
            cfg
            and cfg.type == "button"
            and cfg.mode_epoch == p.epoch
            and not self._closed
            and self.link.online
            and self.link.identity_ok
            and not self._is_disabled(ch)
            and ch not in self._needs_bootstrap
            and self._pulses.get(ch) is p
            and p.phase == "sending"
            and (not p.strict_session or self._same_session(p))  # evaluated right before the socket write by the transport
        )

    def _pulse_guard_reason(self, channel: int) -> str:
        """Why a pulse is refused because of the in-memory pulse. ``in_progress`` (plain wait, no Repairs) only when it is
        provably a normal state: the attempt is still being sent, or a live watchdog verifies it. Anything else stays
        ``guard`` = see Repairs."""
        if self._closed:
            return "guard"
        p = self._pulses.get(channel)
        if p is None or p.phase == "uncertain":
            return "guard"
        if p.phase == "sending":
            return "in_progress"
        task = self._watchdogs.get(channel)
        if p.phase == "verifying" and task is not None and not task.done():
            return "in_progress"
        return "guard"

    def _note_handoff(self, p: _Pulse, sg: SendGuard) -> None:
        """The margin counts from the actual socket handoff; if it was never observed, from now (later = safer)."""
        p.sent_at = sg.written_at if sg.written_at is not None else self._clock()

    def guard_repair_needed(self, channel: int) -> bool:
        """An unknown outcome (or a verified pulse nothing verifies any more) needs the user's attention; a pulse that
        is being sent or watched is a normal wait."""
        if self._closed:
            return False
        p = self._pulses.get(channel)
        if p is None or p.phase == "sending":
            return False
        if p.phase == "uncertain":
            return True
        task = self._watchdogs.get(channel)
        return task is None or task.done()

    def repair_channels(self) -> list[int]:
        return [ch for ch in sorted(self._pulses) if self.guard_repair_needed(ch)]

    def _mark_uncertain(self, channel: int, p: _Pulse) -> None:
        if self._pulses.get(channel) is p:
            p.phase = "uncertain"  # synchronously: nothing may call this moment normal
            self._changed()

    def _cancel_watchdogs(self, channel: int | None = None) -> None:
        cancelled = False
        for ch, task in list(self._watchdogs.items()):
            if channel is None or ch == channel:
                self._watchdogs.pop(ch, None)
                if not task.done() and task is not asyncio.current_task():
                    task.cancel()
                    cancelled = True
        if cancelled and not self._closed:
            self._changed()

    def _start_watchdog(self, channel: int, p: _Pulse) -> None:
        self._watchdogs[channel] = asyncio.ensure_future(self._watch(channel, p))

    def _watch_valid(self, ch: int, p: _Pulse) -> bool:
        cfg = self.cfg.get(ch)
        return bool(
            cfg
            and not self._closed
            and not self._is_disabled(ch)
            and self._pulses.get(ch) is p
            and cfg.mode_epoch == p.epoch
            and p.phase == "verifying"
        )

    async def _watch(self, ch: int, p: _Pulse) -> None:
        """Targeted verification of one accepted pulse: the first check at handoff + length + 0.1 s (never earlier), then
        paced by the reported remaining time (0.5 s tick) or the minimum interval, inside a fixed grace window; at its end
        the outcome is ``uncertain`` (Repairs). It only ever reads; it never sends, repeats or turns anything OFF."""
        try:
            sent = p.sent_at
            if sent is None:
                return
            threshold = p.duration_s + PULSE_VERIFY_MARGIN_S
            deadline = threshold + PULSE_VERIFY_GRACE_S
            while True:
                elapsed = self._clock() - sent
                if elapsed < threshold:
                    await self._sleep(threshold - elapsed)
                    continue
                if not self._watch_valid(ch, p):
                    return
                result = await self._check_pulse(ch, p)
                if result == "released" or not self._watch_valid(ch, p):
                    return
                left = deadline - (self._clock() - sent)
                if left <= 0:
                    self._mark_uncertain(ch, p)
                    return
                await self._sleep(min(max(p.next_check_s, PULSE_VERIFY_MIN_INTERVAL_S), max(left, 0.001)))
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - fail closed and visible instead of a silently dead watchdog
            _LOGGER.exception("pulse verification failed for output %s", ch)
            self._mark_uncertain(ch, p)
        finally:
            if self._watchdogs.get(ch) is asyncio.current_task():
                self._watchdogs.pop(ch, None)
                if not self._closed:
                    self._changed()

    async def _check_pulse(self, ch: int, p: _Pulse) -> str:
        """One verification of one pulse. Returns ``released`` or ``open`` (still unproven). Reads only.

        Evidence is a pair of fresh requests issued after handoff + length + 0.1 s on one stable connection: 0x30 reads
        OFF and, when supported, 0x33 reports no activity. Unknown 0x33 replies (ACK 03/04/05, malformed, timeout) are
        never "unsupported"; only a clean ACK 02 is. The two reads are not atomic and no atomic snapshot is claimed."""
        p.next_check_s = PULSE_VERIFY_MIN_INTERVAL_S
        cfg = self.cfg.get(ch)
        if (
            self._closed
            or not self.link.online
            or not self.link.identity_ok
            or p.phase == "sending"
            or p.sent_at is None
            or cfg is None
            or cfg.mode_epoch != p.epoch
            or self._clock() - p.sent_at < p.duration_s + PULSE_VERIFY_MARGIN_S
        ):
            return "open"
        link_epoch = self._link_epoch()
        try:
            readback = await self.link.read_outputs()
        except _LINK_ERRORS:
            return "open"
        self._readback = readback
        supported = True
        ticks = 0
        active = False
        try:
            status = await self.link.read_pulse(ch)
            ticks = status.remaining_ticks
            active = status.on or ticks > 0
        except DeviceError as err:
            if not err.unsupported:  # ACK 03/04/05/..., or a payload on the error: unknown, never evidence
                return "open"
            supported = False
        except _LINK_ERRORS:
            return "open"
        if self._pulses.get(ch) is not p or self._link_epoch() != link_epoch or cfg.mode_epoch != p.epoch:
            return "open"  # superseded, dropped, or another connection/mode generation: never evidence for this pulse
        if ticks > 0:
            p.next_check_s = ticks * PULSE_TICK_S + PULSE_VERIFY_MARGIN_S
        if readback[ch - 1] or (supported and active):
            return "open"
        self._drop_pulse(ch, p)
        return "released"

    async def verify_guards(self) -> None:
        """Release a pulse only on proof of inactivity (see docs/design.md, "7. Pulse")."""
        if self._closed or not self.link.online or not self.link.identity_ok:
            return
        for ch, p in list(self._pulses.items()):
            if p.phase == "sending" or ch not in self.cfg or self._is_disabled(ch):
                continue
            await self._check_pulse(ch, p)

    async def clear_guard_manual(self, channel: int) -> None:
        """Explicit user confirmation that the contact is idle. Sends nothing, stores nothing."""
        self._require_online()
        p = self._pulses.get(channel)
        if p is not None and p.phase == "sending":
            raise CommandRejected("guard")
        try:
            readback = await self.link.read_outputs()
        except _LINK_ERRORS as err:
            raise CommandRejected("unverified") from err
        if readback[channel - 1]:
            raise CommandRejected("output_on")
        cur = self._pulses.get(channel)
        if cur is not None and cur.phase == "sending":
            raise CommandRejected("guard")  # a new attempt appeared meanwhile: never drop it
        if cur is not None:
            self._drop_pulse(channel, cur)
        self._cancel_watchdogs(channel)


    # ----------------------------------------------------------- transitions

    async def begin_type_change(self, channel: int, new_type: str) -> TransitionPlan:
        """Phase 1 of a type change: block, tombstone and mark - before the ConfigEntry changes.

        No relay command is ever sent. Same-semantics persistent types keep the target.
        """
        if new_type not in OUTPUT_TYPES:
            raise ValueError(new_type)
        cfg = self.cfg[channel]
        old = cfg.type
        if self._guard_state(channel) != "none":
            raise CommandRejected("guard")
        if self.storage.problem:
            raise CommandRejected("store")
        async with self._lock(channel):  # wait for an active write transaction
            if old == new_type or (old in SAME_SEMANTICS and new_type in SAME_SEMANTICS):
                return TransitionPlan(new_type, cfg.mode_epoch, True)
            new_epoch = cfg.mode_epoch + 1
            self._invalidate_sends(channel)

            def mutate(doc):
                rec = doc.outputs.get(channel) or TargetRecord(channel=channel)
                rec.mode_epoch = new_epoch
                rec.desired = None
                rec.generation += 1
                rec.conflict = False
                rec.suspended = False
                rec.suspend_reason = None
                doc.outputs[channel] = rec
                doc.transitions[channel] = Transition(channel, old, new_type, new_epoch)

            try:
                await self.storage.save(mutate)
            except (StoreSaveError, StoreReadOnly) as err:
                raise CommandRejected("store") from err
            self._changed()
            return TransitionPlan(new_type, new_epoch, False)

    async def apply_transitions(self, requests: list[TransitionRequest]) -> dict[int, int]:
        """Several output type/authority changes of one import as ONE document save (all or nothing in the Store).

        Makes exactly the record changes ``begin_type_change`` (tombstone, new epoch, marker) and ``set_authority`` make, but
        in a single ``storage.save``: a failing save leaves memory and disk untouched, so there is no half-applied sequence.
        Reads the hardware only (``read_outputs``) for an authority change to Home Assistant; no relay command is ever sent.
        Returns ``{channel: epoch the options must carry}``. ``CommandRejected`` = nothing was changed.
        """
        if self.storage.problem:
            raise CommandRejected("store")
        channels = sorted({r.channel for r in requests})
        for r in requests:
            if r.new_type not in OUTPUT_TYPES or r.new_authority not in (AUTHORITY_HA, AUTHORITY_DEVICE) or r.channel not in self.cfg:
                raise ValueError(r)
            if self._guard_state(r.channel) != "none":
                raise CommandRejected("guard")
        locks = [self._lock(c) for c in channels]
        for lock in locks:  # fixed ascending order: no deadlock between two imports
            await lock.acquire()
        try:
            readback: dict[int, bool | None] = {}
            for r in requests:
                semantic = r.new_type != self.cfg[r.channel].type and not (
                    self.cfg[r.channel].type in SAME_SEMANTICS and r.new_type in SAME_SEMANTICS
                )
                if r.new_type != "button" and r.new_authority != self.cfg[r.channel].authority and r.new_authority == AUTHORITY_HA and not semantic:
                    self._require_online()
                    try:
                        readback[r.channel] = (await self.link.read_outputs())[r.channel - 1]
                    except _LINK_ERRORS as err:
                        raise CommandRejected("offline") from err
            plan: dict[int, tuple[TransitionRequest, bool, int]] = {}
            for r in requests:
                cfg = self.cfg[r.channel]
                semantic = r.new_type != cfg.type and not (cfg.type in SAME_SEMANTICS and r.new_type in SAME_SEMANTICS)
                plan[r.channel] = (r, semantic, cfg.mode_epoch + 1 if semantic else cfg.mode_epoch)
            for c in channels:
                self._invalidate_sends(c)

            def mutate(doc):
                for ch, (r, semantic, epoch) in plan.items():
                    cfg = self.cfg[ch]
                    rec = doc.outputs.get(ch) or TargetRecord(channel=ch)
                    if semantic:
                        rec.mode_epoch = epoch
                        rec.desired = None
                        rec.generation += 1
                        rec.conflict = False
                        rec.suspended = False
                        rec.suspend_reason = None
                        doc.transitions[ch] = Transition(ch, cfg.type, r.new_type, epoch)
                    if r.new_type != "button" and r.new_authority != cfg.authority:
                        rec.authority = r.new_authority
                        if not semantic:
                            rec.desired = readback.get(ch) if r.new_authority == AUTHORITY_HA else None
                            rec.generation += 1
                            rec.conflict = False
                            rec.mode_epoch = cfg.mode_epoch
                    doc.outputs[ch] = rec

            try:
                await self.storage.save(mutate)
            except (StoreSaveError, StoreReadOnly) as err:
                raise CommandRejected("store") from err
            for ch, (r, _semantic, _epoch) in plan.items():
                if r.new_type != "button" and r.new_authority != self.cfg[ch].authority:
                    self.cfg[ch].authority = r.new_authority
            self._changed()
            return {ch: epoch for ch, (_r, _s, epoch) in plan.items()}
        finally:
            for lock in reversed(locks):
                lock.release()

    async def rollback_transitions(self, undo: list[TransitionUndo]) -> dict[int, str]:
        """Take back ``apply_transitions`` when the rest of an import failed (one save, no hardware write).

        Same policy as the startup rollback (``reconcile_startup``): the marker goes, epoch and authority return to the options'
        values and the requested target stays tombstoned (``desired=None``); a fresh baseline is read from the hardware afterwards
        (a read, never a command). The previous requested state is deliberately NOT restored. ``CommandRejected('store')`` =
        the rollback itself could not be saved (the markers remain; a reload reconciles them at startup).
        Returns ``{channel: done | superseded | store_failed | pending_read}``: ``superseded`` = a newer explicit target
        appeared meanwhile and is kept; ``store_failed`` / ``pending_read`` = no baseline yet (reported to the user).
        """

        def mutate(doc):
            for u in undo:
                doc.transitions.pop(u.channel, None)
                rec = doc.outputs.get(u.channel) or TargetRecord(channel=u.channel)
                rec.mode_epoch = u.epoch
                rec.authority = u.authority
                rec.desired = None
                rec.generation += 1
                rec.conflict = False
                doc.outputs[u.channel] = rec

        try:
            await self.storage.save(mutate)
        except (StoreSaveError, StoreReadOnly) as err:
            raise CommandRejected("store") from err
        # generations of the freshly tombstoned records, captured with NO await since the save: any explicit command that
        # saves a target after this point bumps the generation and makes the baseline below stand down (compare-and-set)
        gens = {u.channel: (self._rec(u.channel).generation if self._rec(u.channel) else 0) for u in undo}
        outcome: dict[int, str] = {}
        todo: list[int] = []
        for u in undo:
            self.cfg[u.channel].authority = u.authority
            cfg = self.cfg[u.channel]
            if cfg.type in PERSISTENT_TYPES and cfg.authority == AUTHORITY_HA:
                todo.append(u.channel)
            else:
                outcome[u.channel] = "done"  # no Home Assistant target to baseline (pulse / device authority)
        if todo:
            if self.link.online and self.link.identity_ok:
                try:
                    state = await self.link.read_outputs()
                except _LINK_ERRORS:
                    state = None
            else:
                state = None
            for ch in todo:
                if state is None:
                    self._needs_bootstrap.add(ch)  # a real read at the next bootstrap decides; nothing is invented
                    outcome[ch] = "pending_read"
                else:
                    outcome[ch] = await self._baseline(ch, state[ch - 1], gens[ch])
        self._changed()
        return outcome

    async def finish_type_change(self, channel: int, new_type: str, new_epoch: int) -> None:
        """Phase 3: options carry the new type/epoch; clear the marker, baseline a persistent type."""
        cfg = self.cfg[channel]
        cfg.type, cfg.mode_epoch = new_type, new_epoch

        def mutate(doc):
            doc.transitions.pop(channel, None)
            rec = doc.outputs.get(channel)
            if rec:
                rec.mode_epoch = new_epoch

        if channel in self.storage.doc.transitions or (self._rec(channel) and self._rec(channel).mode_epoch != new_epoch):
            try:
                await self.storage.save(mutate)
            except (StoreSaveError, StoreReadOnly) as err:
                raise CommandRejected("store") from err
        rec = self._rec(channel)
        if new_type in PERSISTENT_TYPES and cfg.authority == AUTHORITY_HA and (rec is None or rec.desired is None):
            if self.link.online and self.link.identity_ok:
                gen0 = rec.generation if rec else 0  # before the read: a newer target saved meanwhile wins
                try:
                    state = (await self.link.read_outputs())[channel - 1]
                except _LINK_ERRORS:
                    self._needs_bootstrap.add(channel)
                else:
                    await self._baseline(channel, state, gen0)
            else:
                self._needs_bootstrap.add(channel)
        self._changed()

    async def reconcile_startup(self) -> list[StartupIssue]:
        """Detect a crash between Store and ConfigEntry updates; repair or suspend, never guess."""
        issues: list[StartupIssue] = []
        if self.storage.problem:
            return issues
        for ch, cfg in self.cfg.items():
            tr = self.storage.doc.transitions.get(ch)
            rec = self._rec(ch)
            if tr:
                if cfg.type == tr.to_type and cfg.mode_epoch == tr.new_epoch:
                    await self._clear_marker(ch, None)  # options were updated: finish
                elif cfg.type == tr.from_type and cfg.mode_epoch != tr.new_epoch:
                    await self._clear_marker(ch, cfg.mode_epoch)  # options were not: roll back
                else:
                    await self._suspend(ch, "transition_mismatch")
                    issues.append(StartupIssue(ch, "transition_mismatch"))
                continue
            if rec and rec.mode_epoch != cfg.mode_epoch:
                await self._suspend(ch, "mode_epoch_mismatch")
                issues.append(StartupIssue(ch, "mode_epoch_mismatch"))
            elif rec and cfg.type in PERSISTENT_TYPES and rec.authority != cfg.authority:
                await self._suspend(ch, "authority_mismatch")
                issues.append(StartupIssue(ch, "authority_mismatch"))
        return issues

    async def _clear_marker(self, ch: int, rollback_epoch: int | None) -> None:
        def mutate(doc):
            doc.transitions.pop(ch, None)
            rec = doc.outputs.get(ch)
            if rec and rollback_epoch is not None:
                rec.mode_epoch = rollback_epoch
                rec.desired = None  # stay tombstoned: a fresh baseline is taken, no relay command

        with contextlib.suppress(StoreSaveError, StoreReadOnly):
            await self.storage.save(mutate)

    async def set_suspended(self, channel: int, suspended: bool) -> None:
        """Explicit suspend; resume re-aligns epoch/authority with the options and re-baselines."""
        cfg = self.cfg[channel]
        if suspended:
            self._invalidate_sends(channel)

        def mutate(doc):
            rec = doc.outputs.get(channel) or TargetRecord(channel=channel)
            rec.suspended = suspended
            rec.suspend_reason = "user" if suspended else None
            if not suspended:
                rec.desired = None
                rec.conflict = False
                rec.mode_epoch = cfg.mode_epoch
                rec.authority = cfg.authority
                rec.generation += 1
            doc.outputs[channel] = rec

        try:
            await self.storage.save(mutate)
        except (StoreSaveError, StoreReadOnly) as err:
            raise CommandRejected("store") from err
        if not suspended and cfg.type in PERSISTENT_TYPES and cfg.authority == AUTHORITY_HA:
            gen0 = self._rec(channel).generation if self._rec(channel) else 0  # before the read
            try:
                state = (await self.link.read_outputs())[channel - 1]
            except _LINK_ERRORS:
                self._needs_bootstrap.add(channel)
            else:
                await self._baseline(channel, state, gen0)
        self._changed()
