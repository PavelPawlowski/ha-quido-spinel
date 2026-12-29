"""Per-device runtime: one TCP session, one scheduler, per-group freshness.

Owns the connection (``protocol.tcp``), the output controller, the gesture engines, the
meter trackers and the immutable ``DeviceState`` that entities render.  No Home Assistant
imports: timing uses the asyncio loop clock so tests run against the loopback simulator.

Safety invariants implemented here (docs/design.md):

* identity (product/serial from 0xFA) is verified before any state is published and on
  every full cycle; a different unit or changed capability quarantines the runtime;
* a snapshot or poll never produces a gesture edge; only validated live notifications do;
* a poll response that raced a newer notification never regresses that channel, a
  follow-up read repairs it;
* inputs/outputs, counters and temperature are separate freshness groups;
* disconnect cancels gestures and publishes everything unavailable; reconnect bootstraps
  again (identity, snapshot, restore) with bounded jittered backoff;
* only a closed allow-list is sent: reads, explicit output writes (0x20/0x23) via the controller,
  notification writes 0x10/0x15 under the explicit per-device 'automatic' policy, and a single-channel
  counter-edge write 0x6A under confirmed per-input 'managed' intent.  Nothing is switched at stop.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import random
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any

from .controller import SEND_GUARD, OutputConfig, OutputController, StartupIssue
from .gestures import GestureConfig, GestureEngine, GestureEvent
from .notifications import AUTOMATIC, PRESERVE, NotificationManager, NotifStatus
from .metering import (
    ActionError,
    LedgerSchemaError,
    MeterLedger,
    MeterTracker,
    Observation,
    Sample,
    may_skip_durable_save,
)
from .protocol import messages as msg
from .protocol.frame import FrameError  # noqa: F401  (re-export for callers)
from .protocol.tcp import (
    ConnectionLost,
    DeviceError,
    ForbiddenInstruction,
    InvalidResponse,
    QuidoConnection,
    RequestTimeout,
    SendCancelled,
)
from .storage import QuidoStorage, StoreReadOnly, StoreSaveError

_LOGGER = logging.getLogger(__name__)

GROUPS = ("inputs", "outputs", "counters", "temperature")
READ_RETRIES = 2
UNIVERSAL_ADDRESS = 0xFE
# Fallback when getio (0xF3 0x01) is answered with a CLEAN ACK 0x02 only: exact model literals (owner-approved list of the
# catalogued Quido ETH channel combinations; the integration supports Quido ETH only). A match never proves what any historic
# firmware answers; it only authorises inferring counts from an otherwise valid, FA-bound Quido F3 text.
LEGACY_WHITELIST = frozenset(
    {
        "Quido ETH 3/0",
        "Quido ETH 10/1",
        "Quido ETH 4/4",
        "Quido ETH 8/8",
        "Quido ETH 30/3",
        "Quido ETH 60/3",
        "Quido ETH 100/3",
        "Quido ETH 0/2",
        "Quido ETH 2/2",
        "Quido ETH 2/16",
        "Quido ETH 2/32",
    }
)
TEXT_UNAVAILABLE = "identity_text_unavailable"
WRONG_MODEL = "unsupported_model"  # probe-only code: the device is not a Quido ETH (config flow shows the ETH-only error)
ETH_FAMILY = "Quido ETH"
COMM_ERRORS = (ConnectionLost, RequestTimeout, DeviceError, InvalidResponse, msg.MessageError)


class ProbeError(Exception):
    pass


class CannotConnect(ProbeError):
    pass


class UnsupportedDevice(ProbeError):
    pass


class IdentificationFailed(UnsupportedDevice):
    """The connection was accepted but identification died on a communication error (also what a Quido that is
    already serving another client looks like); not evidence that the device is unsupported."""


class CounterActionFailed(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class _Fatal(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class _WrongFamily(_Fatal):
    """A valid F3 text whose model family is not exactly "Quido ETH" (runtime code stays unsupported_device)."""


class _TextUnavailable(_Fatal):
    """No usable F3 name/version text: nothing proves the device is a Quido (fail closed)."""


class _TextTimeout(RequestTimeout):
    """The F3 text request got no valid response (a transient comm error at runtime, a rejection in the probe)."""


# ------------------------------------------------------------------ models


@dataclass(frozen=True)
class Identity:
    product: int
    item: int
    inputs: int
    outputs: int
    thermometers: int
    address: int | None = None
    model: str | None = None
    hw_version: int | None = None
    sw_version: int | None = None
    # where the counts of THIS successful read came from: "getio" | "identification_text" (text-count opt-in, or the
    # approved strict ACK 02 fallback); None = not recorded. A statement about the identification path only.
    source: str | None = None

    @property
    def fingerprint(self) -> str:
        return f"{self.product:04d}-{self.item}"


@dataclass
class CounterConfig:
    unit_kind: str | None = None  # energy | volume | None
    coefficient: float | None = None  # pulses per kWh / per m3
    max_rate_hz: float = 50.0
    sensors: frozenset = frozenset({"total"})
    management: str = "preserve"  # preserve | managed (explicitly confirmed per input)
    edge: str | None = None  # rising | falling | both; only meaningful when managed
    generation: int = 0  # per-input profile generation from the options (bumped when the profile changes)
    rate_window_s: int = 60  # estimator window / timeout for the pulse rate (seconds), per input


@dataclass
class InputConfig:
    profile: str = "binary"  # binary | counter | gestures
    invert: bool = False
    device_class: str | None = None
    binary_delay_ms: int = 0  # binary profile only: publication delay of the sensor state (0 = immediate)
    binary_delay_mode: str = "fixed"  # fixed (no restart) | restart (debounce)
    gesture: GestureConfig = field(default_factory=GestureConfig)
    counter: CounterConfig = field(default_factory=CounterConfig)


@dataclass
class RuntimeConfig:
    host: str = ""
    port: int = 0
    address: int | None = None
    fingerprint: str | None = None
    expected_counts: tuple[int, int, int] | None = None
    inputs: dict[int, InputConfig] = field(default_factory=dict)
    outputs: dict[int, OutputConfig] = field(default_factory=dict)
    poll_interval: float = 30.0
    counter_poll_interval: float = 5.0  # hardware counters: own timer, independent of the general cycle
    request_timeout: float = 1.0
    connect_timeout: float = 5.0
    backoff: tuple[float, ...] = (2, 5, 10, 30)
    jitter: float = 0.2
    quarantine: float = 10.0
    notification_management: str = "preserve"  # preserve | automatic (explicit per-device opt-in)
    text_counts: bool = False  # opt-in legacy compatibility: channel counts from the F3 text, getio (0xF3 0x01) never sent


@dataclass(frozen=True)
class GroupState:
    available: bool = False
    last_good: float | None = None
    failures: int = 0


@dataclass(frozen=True)
class CounterView:
    quality: str  # ok | gap | off | unsupported
    raw: int | None = None
    bits: int | None = None
    total_pulses: int = 0
    unit_total: float = 0.0
    last_increment: int | None = None
    period_s: float | None = None
    rate_pps: float | None = None
    gaps: int = 0
    reason: str = "none"
    save_pending: bool = False
    offset_applied: bool = False
    manual_adjustments: int = 0
    resets: int = 0
    unit_kind: str | None = None
    coefficient: float | None = None
    edge: str | None = None  # physical edge read from the device (None = off/unknown)
    managed: bool = False
    edge_error: str | None = None
    pending: bool = False
    replacement_pending: bool = False  # device replaced: waiting for the first fresh baseline read (a data gap follows)
    rate_info: tuple = ()  # (window_s, phase, overflows, recovering) of the rate estimator, for diagnostics only


@dataclass(frozen=True)
class TempView:
    slot: int
    value: float | None
    unit: str | None
    available: bool
    status: str = "ok"  # ok | invalid | overflow | underflow


@dataclass(frozen=True)
class DeviceState:
    ready: bool = False
    fatal: str | None = None
    connected: bool = False
    identity: Identity | None = None
    inputs: tuple[bool, ...] | None = None
    outputs: tuple[bool, ...] | None = None
    groups: dict[str, GroupState] = field(default_factory=lambda: {g: GroupState() for g in GROUPS})
    counters: dict[int, CounterView] = field(default_factory=dict)
    temperatures: dict[int, TempView] = field(default_factory=dict)
    names: dict[tuple[str, int], str | None] = field(default_factory=dict)
    notifications: dict[str, bool | None] = field(default_factory=lambda: {"all": None, "single": None})
    notif: NotifStatus = field(default_factory=NotifStatus)


@dataclass
class RuntimeStats:
    bootstraps: int = 0
    cycles: int = 0
    followups: int = 0
    notifications: int = 0
    reconnects: int = 0
    counter_saves: int = 0  # durable counter store writes
    counter_save_skips: int = 0  # reads whose only difference was volatile timestamps (not written)


class LoopClock:
    """Scheduler adapter for the gesture engine on the asyncio loop (monotonic)."""

    def __init__(self, loop: asyncio.AbstractEventLoop):
        self._loop = loop

    def now(self) -> float:
        return self._loop.time()

    def call_later(self, delay: float, fn: Callable[[], None]):
        return self._loop.call_later(delay, fn)


# ------------------------------------------------------------------- probe


async def probe_device(host: str, port: int, timeout: float = 5.0, *, text_counts: bool = False) -> Identity:
    """Read-only identity probe on the single endpoint the user typed (universal address).

    ``text_counts`` is the stored per-entry legacy-compatibility choice (see ``_read_identity``)."""
    conn = QuidoConnection(host, port, None, request_timeout=timeout, connect_timeout=timeout)
    try:
        try:
            await conn.connect()
        except ConnectionLost as err:
            raise CannotConnect(str(err)) from err
        try:
            ident = await _read_identity(conn, text_counts=text_counts)
        except _WrongFamily as err:
            raise UnsupportedDevice(WRONG_MODEL) from err
        except (_TextTimeout, _TextUnavailable) as err:
            raise UnsupportedDevice(TEXT_UNAVAILABLE) from err
        except COMM_ERRORS as err:
            raise IdentificationFailed(f"identification failed: {type(err).__name__}") from err
        except _Fatal as err:
            raise UnsupportedDevice(err.code) from err
        return Identity(**{**ident.__dict__, "address": conn.peer_address})
    finally:
        await conn.close()


async def _read_identity(
    conn: QuidoConnection, priority: int = 5, man: msg.Manufacturing | None = None, *, text_counts: bool = False
) -> Identity:
    """FA (mandatory) + counts + F3 text.

    ``text_counts`` (explicit per-entry opt-in "legacy firmware compatibility") skips getio ENTIRELY (no request, no
    timeout) and takes the counts from the F3 text, which must still be a valid ``Quido ETH`` text whose exact first
    field is an approved model literal. The default (False) is the strict behaviour: getio is asked, a mismatch is
    rejected and a timeout never falls back to the text. This is a statement about where the counts come from, not
    about the physical device."""
    if man is None:
        man = await conn.request(msg.read_manufacturing(), retries=READ_RETRIES, priority=priority)
    counts: msg.IoCounts | None = None
    if not text_counts:
        try:
            counts = await conn.request(msg.read_io_counts(), retries=READ_RETRIES, priority=priority)
        except DeviceError as err:
            # only a clean ACK 0x02 (invalid instruction) proves that this firmware has no getio form;
            # any other error is not evidence of that and fails closed
            if err.ack != 2:
                raise _Fatal("unsupported_device") from err
            counts = None
    try:
        string = await conn.request(msg.read_name_version(), retries=READ_RETRIES, priority=priority)
    except RequestTimeout as err:
        raise _TextTimeout(str(err)) from err
    except (DeviceError, InvalidResponse, msg.MessageError) as err:
        # fail closed: FA and counts alone never prove a Quido (owner-approved)
        raise _TextUnavailable("unsupported_device") from err
    # The manufacturing type (0xFA) and the product number inside the F3 text are different numbers
    # (observed: type 451 vs text v0230): they are deliberately not compared. Identity is the
    # manufacturing type + unit number; the text only has to be a parseable Quido model.
    if string.model != ETH_FAMILY:  # exact, case-sensitive, single space: only Quido ETH (Spinel over TCP)
        raise _WrongFamily("unsupported_device")
    if counts is not None and (string.inputs, string.outputs) != (counts.inputs, counts.outputs):
        raise _Fatal("unsupported_device")
    # a PRESENT text t-field is an advertised thermometer count and must agree with getio (absent t is permitted)
    if counts is not None and string.thermometers is not None and string.thermometers != counts.thermometers:
        raise _Fatal("unsupported_device")
    source = "getio" if counts is not None else "identification_text"
    if counts is None:
        # exact literal of the first F3 field (not the parsed/normalised numbers: "03/0" is not "3/0")
        if string.text.partition(";")[0] not in LEGACY_WHITELIST:
            raise _Fatal("unsupported_device")
        therm = string.thermometers or 0
        counts = msg.IoCounts(string.inputs, string.outputs, therm)
    if counts.inputs + counts.outputs == 0 or counts.inputs > 255 or counts.outputs > 127:
        raise _Fatal("unsupported_device")
    return Identity(
        product=man.product,
        item=man.item,
        inputs=counts.inputs,
        outputs=counts.outputs,
        thermometers=counts.thermometers,
        model=string.model,
        hw_version=string.hw_version,
        sw_version=string.sw_version,
        source=source,
    )


# ----------------------------------------------------------------- runtime


class _Link:
    """DeviceLink implementation used by the output controller."""

    def __init__(self, rt: DeviceRuntime):
        self._rt = rt
        self._session = 0
        self._identity_ok = False

    @property
    def identity_ok(self) -> bool:
        return self._identity_ok

    @identity_ok.setter
    def identity_ok(self, value: bool) -> None:
        # every (re)verification or loss of identity starts a new session, also on the very same TCP connection
        self._identity_ok = value
        self._session += 1

    @property
    def online(self) -> bool:
        return self._rt._conn.connected and self._rt._ready and not self._rt._fatal

    @property
    def epoch(self) -> tuple[int, int]:
        """Session generation: (connection epoch, identity session). Equal values = the same verified session."""
        return (self._rt._conn.epoch, self._session)

    async def set_output(self, channel: int, on: bool) -> None:
        await self._rt._conn.request(
            msg.set_output(channel, on), allow_write=True, priority=1, precondition=SEND_GUARD.get()
        )

    async def read_outputs(self) -> tuple[bool, ...]:
        res = await self._rt._conn.request(msg.read_outputs(self._rt._ident.outputs), priority=1)
        self._rt._outputs = res
        self._rt._publish()
        return res

    async def start_pulse(self, channel: int, ticks: int) -> None:
        await self._rt._conn.request(
            msg.start_pulse(channel, ticks), allow_write=True, priority=1, precondition=SEND_GUARD.get()
        )

    async def read_pulse(self, channel: int) -> msg.PulseState:
        res = await self._rt._conn.request(msg.read_pulse_state(channel), priority=2)
        return res[channel]


class DeviceRuntime:
    def __init__(
        self,
        cfg: RuntimeConfig,
        storage: QuidoStorage,
        on_gesture: Callable[[int, GestureEvent], None] | None = None,
        *,
        on_gesture_reset: Callable[[int], None] | None = None,
        wall: Callable[[], float] = time.time,
        mono: Callable[[], float] | None = None,
        rng: random.Random | None = None,
        input_allowed: Callable[[int], bool] | None = None,
        output_allowed: Callable[[int], bool] | None = None,
    ) -> None:
        self.cfg = cfg
        self._input_allowed = input_allowed or (lambda ch: True)  # live registry view, no I/O; default for pure tests
        self.storage = storage
        self._on_gesture = on_gesture
        self._on_gesture_reset = on_gesture_reset
        self._wall = wall
        self._mono = mono or self._loop_time  # monotonic counter-sample clock; ``mono`` is a tests-only seam like ``wall``
        self._rng = rng or random.Random()
        self._loop = asyncio.get_running_loop()
        self._conn = QuidoConnection(
            cfg.host,
            cfg.port,
            cfg.address,
            request_timeout=cfg.request_timeout,
            connect_timeout=cfg.connect_timeout,
            quarantine=cfg.quarantine,
            on_notification=self._on_notification,
            on_disconnect=self._on_disconnect,
        )
        self.link = _Link(self)
        self.controller = OutputController(storage, self.link, cfg.outputs, on_change=self._publish, output_allowed=output_allowed)
        self.stats = RuntimeStats()
        self.startup_issues: list[StartupIssue] = []
        self._listeners: list[Callable[[], None]] = []
        self._shutdown_callbacks: list[Callable[[], None]] = []
        self._ready = False
        self._fatal: str | None = None
        self._ident: Identity | None = None
        self._counts_source: str | None = None  # source of the newest successful identity read; None = none verified
        self._inputs_raw: list[bool] | None = None
        self._early_inputs: dict[int, bool] | None = None  # live levels that arrive while the bootstrap snapshot is read
        self._outputs: tuple[bool, ...] | None = None
        self._groups = {g: GroupState() for g in GROUPS}
        self._counters: dict[int, CounterView] = {}
        self._temps: dict[int, TempView] = {}
        self._names: dict[tuple[str, int], str | None] = {}
        self._notif: dict[str, bool | None] = {"all": None, "single": None}
        self._seq = 0
        self._changed_seq: dict[int, int] = {}
        self._engines: dict[int, GestureEngine] = {}
        self._trackers: dict[int, MeterTracker] = {}
        self._rate_carry: dict[int, MeterTracker] = {}  # last tracker per channel: only its overflow lock survives a rebootstrap
        self._temp_unit: str | None = None
        self._last_runtime: int | None = None
        self._supervisor: asyncio.Task | None = None
        self._watchdog: asyncio.Task | None = None
        self._counter_task: asyncio.Task | None = None
        self._stopping = False
        self._shutdown = False  # Home Assistant is stopping: terminal for this runtime object
        self._rebootstrap = False
        self._wake = asyncio.Event()
        self._first = asyncio.Event()
        self._disabled_inputs: set[int] = set()
        self._gestures_gated = False  # whole-integration teardown started: no gesture may be emitted or armed
        self._mgmt_gated = False  # notification configuration in flux / unverified: no gesture emitted or armed
        self._notif_mgr: NotificationManager | None = None
        self._notif_lock = asyncio.Lock()
        self._mgmt_gen = 0
        self._cycle_lock = asyncio.Lock()
        self._counter_lock = asyncio.Lock()
        self._edge_state: dict[int, dict[str, Any]] = {}  # per counter channel: read edge, error, last attempt epoch
        self._counter_gen = 0
        self._boundary_unsaved: set[int] = set()
        self._input_life: dict[int, int] = {}  # bumped on every own enable/disable of a child
        self._state: DeviceState = DeviceState()
        self._clock = LoopClock(self._loop)

    # ------------------------------------------------------------- public

    @property
    def state(self) -> DeviceState:
        return self._state

    def add_shutdown_callback(self, cb: Callable[[], None]) -> Callable[[], None]:
        """Called synchronously by :meth:`begin_shutdown` (Home Assistant is stopping); returns the unsubscribe."""
        self._shutdown_callbacks.append(cb)
        return lambda: self._shutdown_callbacks.remove(cb) if cb in self._shutdown_callbacks else None

    def add_listener(self, cb: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(cb)
        return lambda: self._listeners.remove(cb) if cb in self._listeners else None

    def _tasks_alive(self) -> int:
        return sum(1 for t in (self._supervisor, self._watchdog) if t and not t.done())

    _resuming = False

    async def start(self) -> None:
        if self._shutdown:
            return
        self._stopping = False
        self._gestures_gated = False
        self._mgmt_gated = False
        self._fatal = None
        self.startup_issues = await self.controller.reconcile_startup() if not self.storage.problem else []
        if self._shutdown:  # the signal landed while reconcile_startup awaited: start nothing
            return
        self._supervisor = asyncio.create_task(self._supervise(), name="quido-supervisor")
        self._watchdog = asyncio.create_task(self._watch(), name="quido-watchdog")
        self._counter_task = asyncio.create_task(self._counter_loop(), name="quido-counter-poll")

    @property
    def _gated(self) -> bool:
        return self._gestures_gated or self._mgmt_gated

    # ------------------------------------------------- notification management

    def _begin_mutation(self) -> None:
        """Synchronous, before the first potentially mutating await: invalidate gesture continuity."""
        self._mgmt_gated = True
        for eng in self._engines.values():
            eng.cancel()
        if self._notif_mgr is not None:
            st = self._notif_mgr.status
            self._notif_mgr.status = replace(st, generation=st.generation + 1, delivery_observed=False)

    async def _end_mutation(self) -> None:
        """Fresh snapshot, then re-arm from a KNOWN released state only (never an edge from a snapshot)."""
        self._mgmt_gated = False
        await self._poll_inputs(self._seq)

    def _notif_guard(self, kind_generation: int):
        epoch = self._conn.epoch

        def ok() -> bool:
            return bool(
                self.cfg.notification_management == AUTOMATIC
                and not self._stopping
                and self._ident is not None
                and self._conn.connected
                and self._conn.epoch == epoch
                and self._mgmt_gen == kind_generation
            )

        return ok

    async def _notif_request(self, req: msg.Request, notification_write: bool) -> Any:
        if not notification_write:
            return await self._conn.request(req, retries=READ_RETRIES, priority=3)
        return await self._conn.request(
            req, allow_notification_write=True, priority=3, precondition=self._notif_guard(self._mgmt_gen)
        )

    def _make_notif_manager(self) -> NotificationManager:
        ident = self._ident
        key = f"{ident.fingerprint}:{ident.sw_version}" if ident else ""
        keep = self._notif_mgr.unsupported_cache if self._notif_mgr else set()
        return NotificationManager(self._notif_request, ident.inputs if ident else 0, self._begin_mutation, key, keep)

    def _sync_notif_dict(self) -> None:
        st = self._notif_mgr.status if self._notif_mgr else NotifStatus()
        self._notif["all"] = None if st.whole == "unknown" else st.whole == "on97"
        self._notif["single"] = None if st.single in ("unknown", "unsupported") else st.single == "on"

    async def retry_notifications(self) -> None:
        """Explicit retry: fresh reads first; writes only under the CURRENT automatic policy."""
        mgr = self._notif_mgr
        if mgr is None:
            return
        async with self._notif_lock:
            self._mgmt_gen += 1  # a new policy/attempt generation: older queued writes are rejected
            if self.cfg.notification_management == AUTOMATIC:
                await mgr.read_state(AUTOMATIC)
                await mgr.reconcile()
            else:
                await mgr.verify(PRESERVE)
            self._sync_notif_dict()
            if mgr.status.error is None:
                await self._end_mutation()
            self._publish()

    async def _check_notifications(self) -> None:
        """Ordinary-cadence verification. Unchanged and healthy: nothing happens (no cancel, no write)."""
        mgr = self._notif_mgr
        if mgr is None or self._notif_lock.locked():
            return
        async with self._notif_lock:
            prev = mgr.status
            st = await mgr.verify(self.cfg.notification_management)
            changed = (st.single, st.whole, st.whole_mask, st.error) != (prev.single, prev.whole, prev.whole_mask, prev.error)
            if not changed:
                return
            self._begin_mutation()  # newly observed drift/error: continuity is gone
            if (
                self.cfg.notification_management == AUTOMATIC
                and st.error is None
                and not mgr.satisfied(st)
                and not prev.read_required
            ):
                await mgr.reconcile()
            self._sync_notif_dict()
            if mgr.status.error is None:
                await self._end_mutation()

    def prepare_unload(self) -> None:
        """Synchronous, called before the FIRST potentially blocking unload await.

        Cancels every pending gesture timer/engine and gates emission and re-arming, so nothing can fire
        while platforms are still being unloaded. No output is touched, no edge is invented.
        """
        self._gestures_gated = True
        for eng in self._engines.values():
            eng.cancel()

    def begin_shutdown(self) -> None:
        """Home Assistant is stopping. Synchronous, idempotent, terminal: no await before it takes effect.

        From this call on no new hardware output / configuration write is started, commands are rejected,
        polling / reconnect / gesture timers stop and the background tasks are cancelled. Bytes already handed
        to the socket cannot be revoked. The socket itself is closed by :meth:`stop`.
        """
        self._shutdown = True
        for cb in list(self._shutdown_callbacks):  # synchronous: publication timers die before anything can await
            try:
                cb()
            except Exception:  # one failing owner must never keep the others from being invalidated
                _LOGGER.exception("shutdown callback failed")
        self.prepare_unload()
        self._stopping = True
        self._wake.set()
        self._conn.block()  # reads AND writes: nothing new reaches the socket, whatever path asked for it
        self.controller.begin_shutdown()
        for task in (self._supervisor, self._watchdog, self._counter_task):
            if task and not task.done():
                task.cancel()

    def cancel_unload(self) -> None:
        if self._shutdown:
            return
        """The unload did not complete (returned False / raised): the runtime stays loaded.

        Gestures stay UNARMED and re-arm only on a known released state from the next snapshot.
        """
        self._gestures_gated = False

    async def stop(self) -> None:
        """Unload: stop work, cancel gestures, close the socket. Never switches outputs."""
        self.prepare_unload()  # before any await
        self._stopping = True
        self._wake.set()
        await self.controller.shutdown()
        for task in (self._supervisor, self._watchdog, self._counter_task):
            if task:
                task.cancel()
        for task in (self._supervisor, self._watchdog, self._counter_task):
            if task:
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
        for eng in self._engines.values():
            eng.cancel()
        await self._conn.close()
        self._ready = False

    async def wait_first(self, timeout: float) -> bool:
        """Wait for the first completed bootstrap (or a fatal verdict); False on timeout."""
        try:
            await asyncio.wait_for(self._first.wait(), timeout)
        except TimeoutError:
            return False
        return True

    @property
    def connected(self) -> bool:
        """The TCP session to the device is up right now (not proof of a verified identity)."""
        return bool(self._conn.connected)

    async def pause(self) -> None:
        """Parent device disabled: stop all device work without touching the outputs."""
        await self.stop()

    async def resume(self) -> None:
        """Start again after ``pause``. Idempotent: a second call while a start is under way, or while the supervisor
        is already running, does nothing (several owners - a flow lease, a failed replacement - may ask for it)."""
        if self._shutdown or self._resuming or (self._supervisor is not None and not self._supervisor.done()):
            return
        self._resuming = True
        try:
            self.controller.resume()
            self._first.clear()
            await self.start()
        finally:
            self._resuming = False

    def _input_blocked(self, ch: int) -> bool:
        """Authoritative at the send boundary: the runtime flag OR the current registry state (known before bootstrap)."""
        return ch in self._disabled_inputs or not self._input_allowed(ch)

    def set_input_enabled(self, channel: int, enabled: bool) -> None:
        self._input_life[channel] = self._input_life.get(channel, 0) + 1  # in-flight operations of the old lifecycle die
        tracker = self._trackers.get(channel)
        if tracker is not None:
            tracker.reset_rate()  # lifecycle change of the child: the estimate restarts from a fresh baseline
            if self._refresh_rate_view(channel, tracker):
                self._publish()
        if enabled:
            self._disabled_inputs.discard(channel)
        else:
            self._disabled_inputs.add(channel)
            eng = self._engines.get(channel)
            if eng:
                eng.cancel()

    def _refresh_rate_view(self, ch: int, tracker: MeterTracker) -> bool:
        """After the estimator was reset: bring ONLY the rate fields of the already published view in line with the
        tracker (all other fields, e.g. totals, are untouched). Synchronous, so nothing can interleave."""
        view = self._counters.get(ch)
        if view is None:
            return False
        self._counters[ch] = replace(view, rate_pps=tracker.rate_pps, rate_info=tuple(tracker.rate_diagnostics.values()))
        return True

    def _trigger_rebootstrap(self) -> None:
        self._rebootstrap = True
        self._wake.set()

    def unit_epoch(self, channel: int) -> int:
        """Unit-profile epoch of a counter channel (part of the converted sensors' identity)."""
        tr = self._trackers.get(channel)
        return tr.ledger.unit_epoch if tr else 1

    async def counter_action(self, channel: int, action: str, value: Any, op_id: str) -> None:
        """Explicit counter initial offset / adjustment / reset-total (HA side only, atomic with the checkpoint)."""
        async with self._counter_lock:
            tracker = self._trackers.get(channel)
            if tracker is None or not self._ready:
                raise CounterActionFailed("counter_unavailable")
            try:
                ledger, applied = tracker.apply_action(action, value, op_id)
            except ActionError as err:
                raise CounterActionFailed(err.code) from err
            if not applied:
                return
            try:
                await self.storage.save(lambda d: d.meters.__setitem__(channel, ledger.to_dict()))
            except (StoreSaveError, StoreReadOnly) as err:
                raise CounterActionFailed("store_failed") from err
            tracker.ledger = ledger
            self._counters[channel] = self._counter_view(tracker, None, False)
        self._publish()

    async def poll_now(self) -> None:
        """Explicit refresh: one full cycle plus one counter read (the periodic timers stay independent)."""
        await self._cycle()
        await self._read_counters()

    # -------------------------------------------------------------- state

    def _publish(self) -> None:
        self._state = DeviceState(
            ready=self._ready,
            fatal=self._fatal,
            connected=self._conn.connected,
            identity=self._ident if self._ready or self._fatal else None,
            inputs=tuple(self._inputs_raw) if self._inputs_raw is not None and self._ready else None,
            outputs=self._outputs if self._ready else None,
            groups=dict(self._groups),
            counters=dict(self._counters),
            temperatures=dict(self._temps),
            names=dict(self._names),
            notifications=dict(self._notif),
            notif=self._notif_mgr.status if self._notif_mgr else NotifStatus(policy=self.cfg.notification_management),
        )
        for cb in list(self._listeners):
            try:
                cb()
            except Exception:  # a listener must never break the runtime
                _LOGGER.exception("state listener failed")

    def _group_ok(self, name: str) -> None:
        self._groups[name] = GroupState(True, self._loop.time(), 0)

    def _group_fail(self, name: str) -> None:
        if name == "inputs":  # lost continuity: pending clicks / holds die now and re-arm only from a fresh released read
            for eng in self._engines.values():
                eng.cancel()
        if name == "counters":  # a failed read is a hole in the evidence: no zero may be asserted across it
            for ch, tracker in self._trackers.items():
                tracker.reset_rate()
                self._refresh_rate_view(ch, tracker)  # the already published view must not keep the dropped estimate
        g = self._groups[name]
        self._groups[name] = GroupState(False, g.last_good, g.failures + 1)

    def _all_groups_down(self) -> None:
        for name in GROUPS:
            self._group_fail(name)

    # ---------------------------------------------------------- supervisor

    async def _supervise(self) -> None:
        attempt = 0
        while not self._stopping:
            try:
                await self._conn.connect()
                if self._stopping:  # shutdown raced the connect: no bootstrap, no writes
                    await self._conn.close()
                    return
                self.stats.reconnects += 1
                await self._bootstrap()
                attempt = 0
                self._ready = True
                self.link.identity_ok = True
                self._publish()
                self._first.set()
                await self._run()
            except _Fatal as fatal:
                self._fatal = fatal.code
                self._ready = False
                self.link.identity_ok = False
                self._all_groups_down()
                await self._conn.close()
                self._publish()
                self._first.set()
                return
            except COMM_ERRORS as err:
                _LOGGER.debug("session ended: %s", type(err).__name__)
            except asyncio.CancelledError:
                raise
            self._ready = False
            self.link.identity_ok = False
            for eng in self._engines.values():
                eng.cancel()
            self._all_groups_down()
            self._publish()
            if self._stopping:
                return
            if self._conn.connected and self._rebootstrap:
                self._rebootstrap = False
                continue  # same session, new bootstrap
            await self._conn.close()
            delays = self.cfg.backoff
            delay = delays[min(attempt, len(delays) - 1)]
            attempt += 1
            delay *= 1 + self._rng.uniform(0, self.cfg.jitter)
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._wait_stop(), delay)

    async def _wait_stop(self) -> None:
        while not self._stopping:
            await asyncio.sleep(0.01)

    async def _run(self) -> None:
        while self._conn.connected and not self._stopping and not self._rebootstrap:
            self._wake.clear()
            try:
                await asyncio.wait_for(self._wake.wait(), self.cfg.poll_interval)
            except TimeoutError:
                pass
            if self._stopping or self._rebootstrap or not self._conn.connected:
                break
            await self._cycle()

    def _loop_time(self) -> float:
        return self._loop.time()

    def _counter_max_gap(self) -> float:
        """Longest gap between two accepted counter samples that still counts as continuous polling (the same limit
        as the freshness watchdog)."""
        return self.cfg.counter_poll_interval * 2 + self.cfg.request_timeout * 3 + 1

    async def _counter_loop(self) -> None:
        """Hardware counters on their OWN interval; idle (no traffic at all) while no counter channel is active."""
        while not self._stopping:
            await asyncio.sleep(max(0.01, self.cfg.counter_poll_interval))
            if self._stopping or not self._ready or not self._conn.connected or not self._trackers:
                continue
            try:
                await self._read_counters(epoch=self._conn.epoch)
            except COMM_ERRORS:
                pass  # the read itself already marked the counters group

    async def _watch(self) -> None:
        """Monotonic watchdog: a stuck scheduler must not leave stale data 'available'."""
        while not self._stopping:
            await asyncio.sleep(max(0.01, min(self.cfg.poll_interval, self.cfg.counter_poll_interval)))
            now = self._loop.time()
            changed = False
            for name, g in list(self._groups.items()):
                interval = self.cfg.counter_poll_interval if name == "counters" else self.cfg.poll_interval
                limit = interval * 2 + self.cfg.request_timeout * 3 + 1
                if g.available and g.last_good is not None and now - g.last_good > limit:
                    self._group_fail(name)
                    changed = True
            if changed:
                self._publish()

    # ----------------------------------------------------------- bootstrap

    @property
    def counts_source(self) -> str | None:
        """Actual source of the channel counts of the newest successful identity read (None = unknown)."""
        return self._counts_source

    async def _read(self, req: msg.Request, priority: int = 7) -> Any:
        return await self._conn.request(req, retries=READ_RETRIES, priority=priority)

    async def _bootstrap(self) -> None:
        self.stats.bootstraps += 1
        self._counts_source = None  # a new identification starts unknown until it succeeds
        ident = await _read_identity(self._conn, text_counts=self.cfg.text_counts)
        if self.cfg.fingerprint is not None and ident.fingerprint != self.cfg.fingerprint:
            raise _Fatal("identity_mismatch")
        if self.cfg.expected_counts is not None and (
            ident.inputs,
            ident.outputs,
            ident.thermometers,
        ) != tuple(self.cfg.expected_counts):
            raise _Fatal("capabilities_changed")
        self._ident = ident
        self._counts_source = ident.source
        self._conn.n_inputs = ident.inputs
        for ch in list(self.cfg.outputs):
            if not 1 <= ch <= ident.outputs:
                raise _Fatal("capabilities_changed")
        self._mgmt_gen += 1
        self._notif_mgr = self._make_notif_manager() if ident.inputs >= 1 else None
        if self._notif_mgr is not None:
            async with self._notif_lock:
                self._begin_mutation()  # the snapshot below re-arms from a known release
                await self._notif_mgr.verify(self.cfg.notification_management)
                if self.cfg.notification_management == AUTOMATIC:
                    await self._notif_mgr.reconcile()
            self._sync_notif_dict()
        # a legitimate zero-channel group (e.g. 0/2, 3/0) has nothing to read (and the bit-field decoder needs count >= 1)
        self._inputs_raw = None
        self._early_inputs = {}  # validated live notifications are kept, never dropped, while the snapshot is read
        try:
            inputs = await self._read(msg.read_inputs(ident.inputs)) if ident.inputs else ()
        finally:
            early, self._early_inputs = self._early_inputs or {}, None
        raw_levels = list(inputs)
        for idx, level in early.items():  # a live level seen meanwhile wins over the snapshot (the follow-up read below
            raw_levels[idx - 1] = level  # resolves the rare case that it was older than the snapshot)
            self._seq += 1
            self._changed_seq[idx] = self._seq
        self._inputs_raw = raw_levels
        generations = self.controller.generations()  # BEFORE the snapshot: it is only valid for these record generations
        outputs = await self._read(msg.read_outputs(ident.outputs)) if ident.outputs else ()
        self._outputs = outputs
        with contextlib.suppress(*COMM_ERRORS):
            self._last_runtime = (await self._read(msg.read_runtime())).seconds
        await self._import_names(ident)
        self._setup_gestures()
        await self._setup_counters()
        await self._setup_temperature()
        self._group_ok("inputs")
        self._group_ok("outputs")
        self.link.identity_ok = True
        self._ready = True  # the controller's online check needs it during restore
        try:
            await self.controller.bootstrap(outputs, generations)
        finally:
            self._ready = False
        # Gestures follow validated LIVE notifications, not the configuration readback: an unverified/failed
        # notification configuration (read_failed) is reported separately and does not gate real edges.
        self._mgmt_gated = False
        for ch, eng in self._engines.items():
            if not self._input_blocked(ch) and not self._gated:
                eng.snapshot(pressed=self._pressed(ch, self._inputs_raw[ch - 1]))  # newest known level, never an edge
        if early:
            # the held live levels may predate the snapshot (stream order is not observable): one read settles it,
            # as a baseline only (a poll never makes a press)
            await self._poll_inputs(self._seq, follow=True)

    def _pressed(self, ch: int, raw: bool) -> bool:
        return raw != self.cfg.inputs.get(ch, InputConfig()).invert

    def _setup_gestures(self) -> None:
        for eng in self._engines.values():
            eng.cancel()
        self._engines = {}
        for ch, icfg in self.cfg.inputs.items():
            if icfg.profile == "gestures" and 1 <= ch <= (self._ident.inputs if self._ident else 0):
                self._engines[ch] = GestureEngine(
                    icfg.gesture,
                    self._clock,
                    lambda ev, ch=ch: self._emit_gesture(ch, ev),
                    lambda ch=ch: self._gesture_reset(ch),
                )

    def _gesture_reset(self, ch: int) -> None:
        """Continuity of one input's recogniser was lost (never gated: it only forgets, it emits nothing)."""
        if self._on_gesture_reset:
            try:
                self._on_gesture_reset(ch)
            except Exception:  # one input's adapter problem must never interrupt the cancel of its neighbours / the group
                _LOGGER.exception("gesture reset of input %s failed", ch)

    def _emit_gesture(self, ch: int, event: GestureEvent) -> None:
        if self._gated or self._stopping:
            return
        if self._on_gesture:
            self._on_gesture(ch, event)

    async def _import_names(self, ident: Identity) -> None:
        todo = [("input", i, msg.read_input_name(i), i) for i in range(1, ident.inputs + 1)]
        todo += [("output", o, msg.read_output_name(o), 1000 + o) for o in range(1, ident.outputs + 1)]
        fresh: dict[int, dict[str, Any]] = {}
        failures = 0
        for kind, idx, req, key in todo:
            rec = self.storage.doc.names.get(key)
            if rec is not None:
                self._names[(kind, idx)] = rec.get("hw")
                continue
            if failures >= 3:
                break
            try:
                name = await self._conn.request(req, retries=0, priority=9)
            except DeviceError:
                name = None  # name command unsupported on this firmware: fallback
            except (RequestTimeout, InvalidResponse, msg.MessageError):
                failures += 1
                continue
            self._names[(kind, idx)] = name
            fresh[key] = {"hw": name}
        if fresh:
            with contextlib.suppress(StoreSaveError, StoreReadOnly):
                await self.storage.save(lambda d: d.names.update(fresh))

    # ------------------------------------------------------------ counters

    async def _setup_counters(self) -> None:
        # an internal rebootstrap keeps each channel's overflow lock, also across a bootstrap that fails before it
        # builds trackers (the carry is only replaced by a newer tracker); a new runtime starts clear
        self._rate_carry.update(self._trackers)
        previous = self._rate_carry
        self._trackers = {}
        self._counters = {}
        chans = {ch: c for ch, c in self.cfg.inputs.items() if c.profile == "counter" and ch <= (self._ident.inputs)}
        for info in self._edge_state.values():
            info["attempt_epoch"] = None  # a fresh bootstrap is a new permitted application
        await self._flag_profile_boundaries(set(chans))
        if not chans:
            self._group_ok("counters")
            return
        modes: dict[int, int] = {}
        ok = [ch for ch in sorted(chans) if ch <= msg.MAX_COUNTERS]
        for ch in chans:
            if ch > msg.MAX_COUNTERS:
                self._counters[ch] = CounterView("unsupported")
        try:
            for i in range(0, len(ok), 12):
                part = ok[i : i + 12]
                for m in await self._read(msg.read_counter_modes(part)):
                    modes[m.input] = m.mode_bits
        except COMM_ERRORS:
            for ch in ok:  # a failed mode read never justifies assuming or writing a mode
                self._edge_info(ch)["error"] = "read_failed"
                self._counters[ch] = CounterView("gap", managed=self._is_managed(ch), edge_error="read_failed")
            self._group_fail("counters")
            return
        for ch in ok:
            doc = self.storage.doc.meters.get(ch)
            keep = self._is_managed(ch) or bool(isinstance(doc, dict) and doc.get("pending_edge"))
            self._edge_info(ch)["edge"] = msg.CounterMode(ch, modes.get(ch, 0)).edge
            if modes.get(ch, 0) == 0 and not keep:
                self._counters[ch] = CounterView("off")
                continue
            try:
                ledger = (
                    MeterLedger.from_dict(doc, self._ident.fingerprint, ch)
                    if doc
                    else MeterLedger(self._ident.fingerprint, ch)
                )
            except LedgerSchemaError:
                # fail closed for this counter only: keep the stored record untouched (never overwritten),
                # report it through Repairs, leave digital I/O and the other counters running
                self._counters[ch] = CounterView("corrupt")
                continue
            cc = chans[ch].counter
            have = ledger.profile_generation
            if ledger.raw_checkpoint is not None and (cc.generation <= 0 or have != cc.generation):
                # no versioned continuity evidence (generation 0 = unversioned, or it differs from the one this ledger
                # last counted under): an away/back profile change cannot be excluded, so the interval is never
                # integrated. Totals/history are retained; a gap baseline, a new epoch, unknown rate; no hardware action.
                ledger = replace(
                    ledger, baseline_required=True, profile_generation=cc.generation, metrology_epoch=ledger.metrology_epoch + 1
                )
            elif ledger.profile_generation != cc.generation:
                ledger = replace(ledger, profile_generation=cc.generation)
            # the estimator window is per input; a poll hole longer than the watchdog limit is never bridged
            tracker = MeterTracker(ledger, cc.max_rate_hz, cc.rate_window_s, self._counter_max_gap(), self.cfg.counter_poll_interval)
            if (cc.unit_kind, cc.coefficient) != (ledger.unit_kind, ledger.coefficient):
                try:
                    if ledger.raw_checkpoint is None and ledger.unit_kind is None:
                        # brand-new ledger: nothing to protect, no epoch change
                        tracker.ledger = replace(ledger, unit_kind=cc.unit_kind, coefficient=cc.coefficient)
                    else:
                        tracker.ledger = tracker.reconfigure(cc.unit_kind, cc.coefficient)
                except ValueError:
                    pass
            if ch in previous and previous[ch].rate_window_s == tracker.rate_window_s:
                tracker.inherit_rate_lock(previous[ch])
            self._trackers[ch] = tracker
            self._counters[ch] = self._counter_view(tracker, None, False)
        self._modes = modes
        for ch in sorted(self._trackers):
            await self._reconcile_counter_edge(ch)
        if self._trackers:
            await self._read_counters()
        else:
            self._group_ok("counters")

    # ---------------------------------------------- managed counter edge (0x6A)

    def _edge_info(self, ch: int) -> dict[str, Any]:
        return self._edge_state.setdefault(ch, {"edge": None, "error": None, "attempt_epoch": None})

    def _is_managed(self, ch: int) -> bool:
        c = self.cfg.inputs.get(ch)
        return bool(
            c is not None
            and c.profile == "counter"
            and c.counter.management == "managed"
            and c.counter.edge in msg.COUNTER_EDGES
            and 1 <= ch <= min(msg.MAX_COUNTERS, self._ident.inputs if self._ident else 0)
        )

    async def _flag_profile_boundaries(self, current: set[int]) -> None:
        """A stored ledger whose channel is not a counter in this run: when it comes back, no stale interval."""
        updates: dict[int, dict[str, Any]] = {}
        for ch, doc in self.storage.doc.meters.items():
            if ch in current or not isinstance(doc, dict) or doc.get("baseline_required") or doc.get("raw_checkpoint") is None:
                continue
            try:
                led = MeterLedger.from_dict(doc, self._ident.fingerprint, ch)
            except LedgerSchemaError:
                continue  # corrupt records are never touched
            updates[ch] = replace(led, baseline_required=True, metrology_epoch=led.metrology_epoch + 1).to_dict()
        if updates:
            try:
                await self.storage.save(lambda d: d.meters.update(updates))
            except (StoreSaveError, StoreReadOnly):
                # not silently accepted: remembered and visible; the authoritative evidence is the per-input
                # options generation compared at counter setup
                self._boundary_unsaved |= set(updates)

    def _counter_token(self, ch: int) -> tuple[int, int, int]:
        return (self._conn.epoch, self._counter_gen, self._input_life.get(ch, 0))

    def _counter_guard(self, ch: int, desired: str, token: tuple[int, int, int]):
        """Valid only for the transaction identity captured at its birth (connection epoch, application
        generation, child lifecycle): an older operation can never adopt a newer one."""

        def ok() -> bool:
            return bool(
                not self._stopping
                and self._ident is not None
                and not self._fatal
                and self._conn.connected
                and self._counter_token(ch) == token
                and not self._input_blocked(ch)
                and self._is_managed(ch)
                and self.cfg.inputs[ch].counter.edge == desired
            )

        return ok

    async def _complete_window(self, ch: int, tracker: MeterTracker, mode: msg.CounterMode) -> bool:
        """Fresh raw baseline closes a reset window (safe whatever happened); totals are retained."""
        info = self._edge_info(ch)
        try:
            reading = await self._read(msg.read_counters(self._ident.inputs))
            runtime = (await self._read(msg.read_runtime())).seconds
        except COMM_ERRORS:
            info["error"] = "read_failed"
            return False
        sample = Sample(reading.by_channel()[ch], reading.bits, runtime, self._mono(), self._wall(), mode.mode_bits)
        new = tracker.complete_mode_change(sample, mode.edge)
        try:
            await self.storage.save(lambda d: d.meters.__setitem__(ch, new.to_dict()))
        except (StoreSaveError, StoreReadOnly):
            info["error"] = "store_failed"
            return False
        tracker.ledger = new
        tracker.reset_continuity()
        return True

    async def retry_counter_edge(self, channel: int) -> None:
        """Explicit bounded retry (Repairs): fresh reads first, one write at most, only if still managed."""
        self._counter_gen += 1
        await self._reconcile_counter_edge(channel, explicit=True)
        self._publish()

    async def _reconcile_counter_edge(self, ch: int, explicit: bool = False) -> None:
        tracker = self._trackers.get(ch)
        if tracker is None or self._input_blocked(ch):
            return
        info = self._edge_info(ch)
        managed = self._is_managed(ch)
        desired = self.cfg.inputs[ch].counter.edge if managed else None
        token = self._counter_token(ch)  # captured BEFORE the first await
        async with self._counter_lock:
            if self._counter_token(ch) != token or self._input_blocked(ch):
                return  # the lifecycle changed while this operation waited: it is stale
            try:
                mode = (await self._read(msg.read_counter_modes([ch])))[0]
            except COMM_ERRORS:
                info["error"] = "read_failed"  # never assume or write a mode on a failed read
                self._counters[ch] = self._counter_view(tracker, None, False)
                return
            self._modes[ch] = mode.mode_bits
            info["edge"] = mode.edge
            if tracker.ledger.pending_edge is not None and not await self._complete_window(ch, tracker, mode):
                self._counters[ch] = self._counter_view(tracker, None, False)
                return
            if not managed or mode.edge == desired:
                info["error"] = None
                self._counters[ch] = self._counter_view(tracker, None, False)
                return
            if not explicit and info["attempt_epoch"] == self._conn.epoch:
                info["error"] = info["error"] or "mismatch"  # one automatic attempt per connection
                self._counters[ch] = self._counter_view(tracker, None, False)
                return
            if self._counter_token(ch) != token or not self._is_managed(ch):
                return  # stale after the reads: nothing is staged
            info["attempt_epoch"] = self._conn.epoch
            pending = tracker.begin_mode_change(desired)
            try:  # durable reset boundary + consistent totals BEFORE the possibly resetting write
                await self.storage.save(lambda d: d.meters.__setitem__(ch, pending.to_dict()))
            except (StoreSaveError, StoreReadOnly):
                info["error"] = "store_failed"  # nothing is sent
                self._counters[ch] = self._counter_view(tracker, None, False)
                return
            tracker.ledger = pending
            tracker.reset_continuity()
            info["error"] = None
            try:
                await self._conn.request(
                    msg.write_counter_mode(ch, desired),
                    allow_counter_write=True,
                    priority=3,
                    precondition=self._counter_guard(ch, desired, token),
                )
                wrote = "ok"
            except DeviceError as err:
                wrote = "unsupported" if err.unsupported else "write_failed"
            except (RequestTimeout, ConnectionLost, ForbiddenInstruction, SendCancelled, InvalidResponse, msg.MessageError):
                wrote = "write_failed"  # possibly applied (and the counter reset): the window stays until fresh reads
            if wrote != "ok":
                info["error"] = wrote
            try:
                mode2 = (await self._read(msg.read_counter_modes([ch])))[0]
            except COMM_ERRORS:
                info["error"] = info["error"] or "read_failed"
                self._counters[ch] = self._counter_view(tracker, None, False)
                return
            self._modes[ch] = mode2.mode_bits
            info["edge"] = mode2.edge
            if not await self._complete_window(ch, tracker, mode2):
                pass  # store_failed (or read_failed) stays explicit and the window stays pending: no false READY
            elif wrote == "ok":
                info["error"] = None if mode2.edge == desired else "verify_mismatch"
            elif mode2.edge == desired:
                info["error"] = None  # the lost-ACK write did take effect: verified by readback AND saved, no resend
            self._counters[ch] = self._counter_view(tracker, None, False)

    def _counter_view(self, tracker: MeterTracker, obs: Observation | None, pending: bool) -> CounterView:
        led = tracker.ledger
        return CounterView(
            quality=led.quality,
            raw=led.raw_checkpoint,
            bits=led.bits,
            total_pulses=led.total_pulses,
            unit_total=led.unit_total,
            last_increment=obs.increment if obs else None,
            period_s=obs.period_s if obs else None,
            rate_info=tuple(tracker.rate_diagnostics.values()),
            rate_pps=tracker.rate_pps,  # estimator value of the last COMMITTED observation (None = unknown)
            gaps=led.gaps,
            reason=led.last_reason,
            save_pending=pending,
            offset_applied=led.offset_applied,
            manual_adjustments=led.manual_adjustments,
            resets=led.resets,
            edge=self._edge_info(led.channel).get("edge"),
            managed=self._is_managed(led.channel),
            edge_error=self._edge_info(led.channel).get("error"),
            pending=led.pending_edge is not None,
            replacement_pending=led.replacement_pending,
            unit_kind=led.unit_kind,
            coefficient=led.coefficient,
        )

    def _counter_request(self) -> msg.Request:
        """Exactly the ACTIVE counters, explicit and ascending (C=0).  The all-counters form is used only when the
        active set IS every counter-capable input (identical result, the live-evidenced form) - never because a list
        is "too long"."""
        chans = sorted(self._trackers)
        total = msg.counter_channels(self._ident.inputs)
        if chans == list(range(1, total + 1)):
            return msg.read_counters(self._ident.inputs)
        return msg.read_counters_selected(self._ident.inputs, chans)

    async def _read_counters(self, epoch: int | None = None) -> None:
        if not self._trackers:
            return
        async with self._counter_lock:  # the sample reads AND their commit are one transaction: a reset/repair that
            # ran meanwhile can never be followed by a sample captured before it (and actions never interleave)
            try:
                reading = await self._read(self._counter_request())
                runtime = (await self._read(msg.read_runtime())).seconds
            except COMM_ERRORS:
                self._group_fail("counters")
                self._publish()
                return
            if epoch is not None and (self._conn.epoch != epoch or not self._ready):
                return  # the session changed while reading: a stale sample is never committed
            values = reading.by_channel()
            mono, wall = self._mono(), self._wall()
            proposals: dict[int, tuple[Observation, Sample]] = {}
            for ch, tracker in self._trackers.items():
                sample = Sample(values[ch], reading.bits, runtime, mono, wall, self._modes.get(ch))
                proposals[ch] = (tracker.observe(sample), sample)
            try:
                if all(
                    may_skip_durable_save(
                        self.storage.doc.meters.get(ch), o, sample, self._trackers[ch].max_rate_hz
                    )
                    for ch, (o, sample) in proposals.items()
                ):
                    self.stats.counter_save_skips += 1  # only volatile timestamps differ: volatile last-observed
                else:
                    self.stats.counter_saves += 1
                    await self.storage.save(
                        lambda d: [d.meters.__setitem__(ch, o.ledger.to_dict()) for ch, (o, _) in proposals.items()]
                    )
            except (StoreSaveError, StoreReadOnly):
                for ch, tracker in self._trackers.items():
                    tracker.reset_rate()  # an uncommitted sample is no evidence: no held/zero estimate across it
                    self._counters[ch] = self._counter_view(tracker, None, True)
                self._group_ok("counters")
                self._publish()
                return
            for ch, (obs, sample) in proposals.items():
                self._trackers[ch].commit(obs, sample)
                self._counters[ch] = self._counter_view(self._trackers[ch], obs, False)
            self._group_ok("counters")
            self._publish()

    # --------------------------------------------------------- temperature

    async def _setup_temperature(self) -> None:
        if not self._ident or self._ident.thermometers == 0:
            self._group_ok("temperature")
            return
        with contextlib.suppress(*COMM_ERRORS):
            self._temp_unit = await self._read(msg.read_temp_unit())
        await self._read_temperatures()

    async def _read_temperatures(self) -> None:
        n = self._ident.thermometers if self._ident else 0
        if not n:
            return
        temps: dict[int, msg.Temperature] = {}
        try:
            try:
                for t in await self._read(msg.read_temperatures(0)):
                    temps[t.slot] = t
            except DeviceError as err:
                if err.ack != 2:
                    raise
                for slot in range(1, n + 1):
                    try:
                        temps[slot] = await self._read(msg.read_temperature_legacy(slot))
                    except DeviceError as inner:
                        if inner.ack == 5:
                            temps[slot] = msg.Temperature(slot, False, False, False, None)
                        else:
                            raise
            if set(temps) != set(range(1, n + 1)):
                raise msg.MessageError("temperature slot set does not match the reported thermometer count")
        except COMM_ERRORS:
            self._group_fail("temperature")
            self._temps = {s: TempView(s, None, self._temp_unit, False, "invalid") for s in range(1, n + 1)}
            return
        views = {}
        for slot in range(1, n + 1):
            t = temps.get(slot)
            if t is None:
                views[slot] = TempView(slot, None, self._temp_unit, False, "invalid")
                continue
            status = "overflow" if t.overflow else "underflow" if t.underflow else "ok" if t.valid else "invalid"
            val = t.value
            views[slot] = TempView(slot, val, self._temp_unit, val is not None, status)
        self._temps = views
        self._group_ok("temperature")

    # --------------------------------------------------------------- cycle

    async def _cycle(self) -> None:
        async with self._cycle_lock:
            if not self._ready or not self._conn.connected:
                return
            self.stats.cycles += 1
            seq0 = self._seq
            try:
                # every full cycle re-verifies the complete identity: FA binding first, then the F3 counts/text
                # (a transient communication error is skipped like any other read; a changed or inconsistent
                # answer quarantines)
                # FA is compared the moment it is read, BEFORE any F3 request: a changed unit quarantines at once
                # and can never be lost to a later F3 timeout/communication error.
                man = await self._read(msg.read_manufacturing())
                fp = f"{man.product:04d}-{man.item}"
                if (self.cfg.fingerprint is not None and fp != self.cfg.fingerprint) or (
                    self._ident and fp != self._ident.fingerprint
                ):
                    raise _Fatal("identity_mismatch")
                cur = await _read_identity(self._conn, priority=7, man=man, text_counts=self.cfg.text_counts)
                if self._ident and (cur.inputs, cur.outputs, cur.thermometers) != (
                    self._ident.inputs,
                    self._ident.outputs,
                    self._ident.thermometers,
                ):
                    raise _Fatal("capabilities_changed")
                self._counts_source = cur.source  # the newest successful re-verification
                runtime = (await self._read(msg.read_runtime())).seconds
                if self._last_runtime is not None and runtime < self._last_runtime:
                    self._last_runtime = runtime
                    self._trigger_rebootstrap()  # the Quido restarted: identity, snapshot, restore again
                    return
                self._last_runtime = runtime
            except _Fatal as fatal:
                await self._quarantine(fatal.code)
                return
            except COMM_ERRORS:
                pass  # per-group reads below decide availability
            await self._poll_inputs(seq0)
            await self._poll_outputs()
            for ch in sorted(self._trackers):
                if self._is_managed(ch) or self._trackers[ch].ledger.pending_edge is not None:
                    await self._reconcile_counter_edge(ch)
            await self._read_temperatures()
            with contextlib.suppress(*COMM_ERRORS):
                await self.controller.verify_guards()
            await self._check_notifications()
            self._publish()

    async def _quarantine(self, code: str) -> None:
        self._fatal = code
        self._counts_source = None
        self._ready = False
        self.link.identity_ok = False
        for eng in self._engines.values():
            eng.cancel()
        self._all_groups_down()
        self._publish()
        self._stopping = True
        self._wake.set()
        await self._conn.close()

    async def _poll_inputs(self, seq0: int, follow: bool = False) -> None:
        try:
            states = await self._read(msg.read_inputs(self._ident.inputs)) if self._ident.inputs else ()
        except COMM_ERRORS:
            self._group_fail("inputs")
            return
        raced = False
        for idx, raw in enumerate(states, start=1):
            if self._changed_seq.get(idx, 0) > seq0:
                raced = True  # a newer live notification wins; the follow-up read repairs it
                continue
            self._inputs_raw[idx - 1] = raw
            eng = self._engines.get(idx) if not self._input_blocked(idx) and not self._gated else None
            if eng is not None:
                eng.snapshot(pressed=self._pressed(idx, raw))
        self._group_ok("inputs")
        self._publish()
        if raced and not follow:
            self.stats.followups += 1
            await self._poll_inputs(self._seq, follow=True)

    async def _poll_outputs(self) -> None:
        try:
            outputs = await self._read(msg.read_outputs(self._ident.outputs)) if self._ident.outputs else ()
        except COMM_ERRORS:
            self._group_fail("outputs")
            return
        self._outputs = outputs
        self._group_ok("outputs")
        self._publish()
        with contextlib.suppress(*COMM_ERRORS):
            await self.controller.observe_readback(outputs)

    # --------------------------------------------------------- notifications

    def _on_notification(self, epoch: int, note: Any) -> None:
        if epoch != self._conn.epoch or self._stopping:
            return
        if self._inputs_raw is None:
            if self._early_inputs is None:
                return  # no bootstrap in progress: nothing to hold the level against
            self.stats.notifications += 1
            if isinstance(note, msg.SingleInputNotification):
                self._early_inputs[note.index] = note.value
            else:
                self._early_inputs.update({i + 1: v for i, v in enumerate(note.states)})
            return
        self.stats.notifications += 1
        if self._notif_mgr is not None and self._notif_mgr.status.error is None:
            self._notif_mgr.note_delivery()  # a validated live message in the current verified epoch
        if isinstance(note, msg.SingleInputNotification):
            updates = {note.index: note.value}
        else:
            updates = {i + 1: v for i, v in enumerate(note.states)}
        changed = False
        for idx, raw in updates.items():
            if self._inputs_raw[idx - 1] == raw:
                continue
            self._inputs_raw[idx - 1] = raw
            self._seq += 1
            self._changed_seq[idx] = self._seq
            changed = True
            # no recognition while the inputs group is unavailable: a series formed during an outage must not
            # survive the recovery; the engine stays UNARMED until a fresh released snapshot arms it
            eng = self._engines.get(idx) if not self._input_blocked(idx) and not self._gated and self._groups["inputs"].available else None
            if eng is not None and self._ready:
                eng.edge(self._pressed(idx, raw))
        if changed:
            self._publish()

    def _on_disconnect(self, epoch: int, reason: str) -> None:
        self._ready = False
        self._counts_source = None  # nothing verified on a lost connection
        self.link.identity_ok = False
        for eng in self._engines.values():
            eng.cancel()
        self._all_groups_down()
        self._publish()
        self._wake.set()
