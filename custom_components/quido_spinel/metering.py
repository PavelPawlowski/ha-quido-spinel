"""Hardware pulse-counter ledger: baseline, wrap/reset classification, quality gaps.

The Quido counts pulses in hardware; this module only *reads* them (never zeroes or
subtracts; the 0x6A mode write is sent by runtime.py, this module only keeps the durable boundary) and accumulates validated increments.  An increment is accepted only when it
can be proven unambiguous from two raw readings:

* the raw value dropping is a wrap only with device-uptime continuity and a plausible
  delta; otherwise it is a reset or ambiguous and becomes a quality gap;
* a higher raw value after a reset (uptime going backwards) is a reset, not a delta;
* if ``max_rate * elapsed`` can reach the counter modulus, several wraps cannot be
  excluded, so nothing is added (a gap) even when new >= old;
* an increment above ``max_rate * elapsed`` is physically implausible and not counted.

``observe`` is pure with respect to the persisted ledger: the caller saves
``Observation.ledger`` (checkpoint and total together, in one record) and only then calls
``commit``.  A failed save leaves the old consistent pair in place.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, fields, replace
from typing import Any

SCHEMA_VERSION = 1
DEFAULT_MAX_RATE_HZ = 50.0  # two edges per pulse at the default 20 ms input filter
UNIT_KINDS = ("energy", "volume")
DEFAULT_RATE_WINDOW_S = 60.0  # per-input estimator window / timeout (seconds)
RATE_WINDOW_RANGE = (10, 3600)  # whole seconds accepted by the options flow; see docs/technical/metering.md


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


class LedgerSchemaError(ValueError):
    """Stored ledger is corrupt or written by a newer schema."""


@dataclass(frozen=True)
class Sample:
    raw: int
    bits: int
    runtime_s: int | None  # device uptime (0xF1) read next to the counter
    mono: float  # HA monotonic seconds
    wall: float  # HA wall clock seconds (only used to bound downtime conservatively)
    mode: int | None = None  # hardware counter mode bits (0x6B), None = not read


@dataclass(frozen=True)
class MeterLedger:
    fingerprint: str
    channel: int
    metrology_epoch: int = 1
    unit_epoch: int = 1
    bits: int | None = None
    mode: int | None = None
    raw_checkpoint: int | None = None
    runtime_s: int | None = None
    wall: float | None = None
    total_pulses: int = 0
    unit_kind: str | None = None
    coefficient: float | None = None  # pulses per kWh (energy) or per m3 (volume)
    unit_total: float = 0.0
    gaps: int = 0
    quality: str = "ok"  # "ok" | "gap" (last observation)
    last_reason: str = "none"
    offset_applied: bool = False
    applied_ops: tuple = ()
    manual_adjustments: int = 0
    resets: int = 0
    coef_boundary: bool = False  # next counted interval spans a coefficient/unit change: never converted
    pending_edge: str | None = None  # a hardware mode write may have reset the counter: no delta across it
    mode_edge: str | None = None  # last verified physical edge
    replacement_pending: bool = False  # the physical device was replaced: the next read is a fresh baseline AND a data gap
    baseline_required: bool = False  # profile left/returned: the stale interval must not be counted
    profile_generation: int | None = None  # options generation this ledger last counted under
    schema_version: int = SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_replaced(self, new_fingerprint: str) -> MeterLedger:
        """The same meter on a REPLACEMENT device: totals, unit, coefficient and history are kept; everything that
        describes the old hardware counter (raw checkpoint, device uptime, wall time, mode, a pending edge window) is
        dropped, so no raw value of the new device is ever compared with the old one. The next read is a fresh
        baseline that counts as one data gap (``replacement_pending`` until then)."""
        return replace(
            self,
            fingerprint=new_fingerprint,
            raw_checkpoint=None,
            runtime_s=None,
            wall=None,
            bits=None,
            mode=None,
            pending_edge=None,
            mode_edge=None,
            baseline_required=False,
            coef_boundary=False,
            replacement_pending=True,
            metrology_epoch=self.metrology_epoch + 1,
            quality="gap",
            last_reason="replacement_pending",
        )

    @classmethod
    def from_dict(cls, data: Any, fingerprint: str | None = None, channel: int | None = None) -> MeterLedger:
        """Strictly validate EVERY persisted field (type, range, finiteness, owner); never coerce."""
        if not isinstance(data, dict):
            raise LedgerSchemaError("ledger is not a mapping")
        version = data.get("schema_version")
        if not _is_int(version) or version > SCHEMA_VERSION or version < 1:
            raise LedgerSchemaError(f"unsupported ledger schema {version!r}")
        if not isinstance(data.get("fingerprint"), str) or not _is_int(data.get("channel")):
            raise LedgerSchemaError("ledger identity missing or malformed")
        if fingerprint is not None and data["fingerprint"] != fingerprint:
            raise LedgerSchemaError("ledger belongs to another device")
        if channel is not None and data["channel"] != channel:
            raise LedgerSchemaError("ledger belongs to another channel")
        known = {f.name for f in fields(cls)}
        kw = {k: v for k, v in data.items() if k in known}

        def need(cond: bool, name: str) -> None:
            if not cond:
                raise LedgerSchemaError(f"invalid ledger field {name}")

        def opt(name: str, check) -> None:
            if kw.get(name) is not None:
                need(check(kw[name]), name)

        for name in ("metrology_epoch", "unit_epoch"):
            if name in kw:
                need(_is_int(kw[name]) and kw[name] >= 1, name)
        for name in ("total_pulses", "gaps", "manual_adjustments", "resets"):
            if name in kw:
                need(_is_int(kw[name]) and kw[name] >= 0, name)
        opt("bits", lambda v: _is_int(v) and v in (8, 16, 24, 32))
        opt("mode", lambda v: _is_int(v) and 0 <= v <= 3)
        opt("runtime_s", lambda v: _is_int(v) and v >= 0)
        opt("wall", lambda v: _is_num(v) and math.isfinite(v))
        bits = kw.get("bits")
        opt("raw_checkpoint", lambda v: _is_int(v) and v >= 0 and (bits is None or v < (1 << bits)))
        opt("unit_kind", lambda v: v in UNIT_KINDS)
        opt("coefficient", lambda v: _is_num(v) and math.isfinite(v) and v > 0)
        if "unit_total" in kw:
            need(_is_num(kw["unit_total"]) and math.isfinite(kw["unit_total"]) and kw["unit_total"] >= 0, "unit_total")
        if "quality" in kw:
            need(kw["quality"] in ("ok", "gap"), "quality")
        if "last_reason" in kw:
            need(isinstance(kw["last_reason"], str), "last_reason")
        for name in ("pending_edge", "mode_edge"):
            if kw.get(name) is not None:
                need(isinstance(kw[name], str) and kw[name] in ("rising", "falling", "both"), name)
        if kw.get("profile_generation") is not None:
            need(_is_int(kw["profile_generation"]) and kw["profile_generation"] >= 0, "profile_generation")
        for name in ("offset_applied", "coef_boundary", "baseline_required", "replacement_pending"):
            if name in kw:
                need(isinstance(kw[name], bool), name)
        if "applied_ops" in kw:
            ops = kw["applied_ops"]
            need(isinstance(ops, (list, tuple)) and len(ops) <= 16 and all(isinstance(o, str) for o in ops), "applied_ops")
            kw["applied_ops"] = tuple(ops)
        kw["schema_version"] = version
        try:
            return cls(**kw)
        except TypeError as err:
            raise LedgerSchemaError(str(err)) from err


@dataclass(frozen=True)
class RateState:
    """RAM-only state of the rolling rate estimator (never persisted).

    ``anchor``: monotonic time of the baseline read (start of the continuous segment).
    ``last``: monotonic time of the last accepted sample (continuity / clock checks).
    ``events``: ``(read time, increment)`` of every read with a detected increase still inside the window (bounded).
    ``total``: sum of ``events``; ``last_inc``: time of the newest detected increase.
    ``recovering``: a bounded-memory overflow happened; unknown until a complete clean window after the latest baseline.
    ``overflows`` / ``last_overflow``: diagnostics, kept across holes.
    ``value``: published estimate in counts/s (None = unknown, 0.0 = timeout zero)."""

    anchor: float | None = None
    last: float | None = None
    value: float | None = None
    events: tuple = ()
    total: int = 0
    last_inc: float | None = None
    recovering: bool = False
    overflows: int = 0
    last_overflow: float | None = None


def _finite(v: Any) -> bool:
    return _is_num(v) and math.isfinite(v)


def rate_event_cap(window_s: float, poll_s: float) -> int:
    """Hard bound of stored increase-reads per window (a read with no increase stores nothing)."""
    return 2 * math.ceil(window_s / poll_s) + 2


def advance_rate(
    state: RateState,
    *,
    quality: str,
    increment: int | None,
    mono: float,
    window_s: float,
    max_gap_s: float | None,
    cap: int = 7202,
) -> RateState:
    """Pure transition of the rolling estimator for ONE accepted observation (called from ``observe``, applied by ``commit``).

    Baseline = first successful read after start/reconnect/failed read/gap/hole. ``elapsed = mono - anchor``.
    * ``elapsed < window``: unknown until an increase is detected, then ``detected counts / elapsed``;
    * ``elapsed >= window``: counts detected by reads with ``mono - read_time < window``, divided by ``window``;
      none left = exactly 0.
    All expiry/coverage/zero tests use the same ``difference >= window`` comparison (no ``t - window`` form).
    Detected counts are attributed to the read that saw them (sample-aligned estimate, not a physical measurement).
    * gaps, holes (``max_gap_s``), non-advancing or backwards time and non-finite values restart the baseline;
    * more than ``cap`` stored increase-reads: the increment is never dropped silently, the estimator re-baselines and
      stays unknown until a complete clean window (the lock survives holes)."""
    if not _finite(mono):
        return replace(RateState(), recovering=state.recovering, overflows=state.overflows, last_overflow=state.last_overflow)

    def fresh(**kw: Any) -> RateState:
        return RateState(
            anchor=mono, last=mono, last_inc=mono, recovering=state.recovering, overflows=state.overflows,
            last_overflow=state.last_overflow, **kw,
        )

    if quality != "ok" or increment is None or state.anchor is None or state.last is None:
        return fresh()
    if mono < state.last or (max_gap_s is not None and mono - state.last > max_gap_s):
        return fresh()
    if mono == state.last:
        return state if increment == 0 else fresh()
    events = list(state.events)
    total = state.total
    while events and mono - events[0][0] >= window_s:
        total -= events.pop(0)[1]
    last_inc = state.last_inc
    if increment > 0:
        if len(events) >= cap:
            return replace(fresh(), recovering=True, overflows=state.overflows + 1, last_overflow=mono)
        events.append((mono, increment))
        total += increment
        last_inc = mono
    covered = mono - state.anchor >= window_s
    recovering = state.recovering and not covered
    if recovering:
        value = None
    elif covered:
        value = total / window_s
    elif total > 0:
        value = total / (mono - state.anchor)
        if not math.isfinite(value):
            return fresh()
    else:
        value = None
    return RateState(
        anchor=state.anchor, last=mono, value=value, events=tuple(events), total=total, last_inc=last_inc,
        recovering=recovering, overflows=state.overflows, last_overflow=state.last_overflow,
    )


@dataclass(frozen=True)
class Observation:
    ledger: MeterLedger  # proposed ledger; persist atomically before commit()
    increment: int | None
    reason: str  # baseline | ok | wrap | reset | ambiguous | implausible | width | mode_pending | profile | mode | coefficient | conversion
    quality: str  # ok | gap
    period_s: float | None = None
    rate_pps: float | None = None  # estimator value if this observation is committed (see advance_rate)
    rate_state: RateState = RateState()


class ActionError(ValueError):
    """A manual counter action was refused; ``code`` is a stable translation key."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class MeterTracker:
    def __init__(
        self,
        ledger: MeterLedger,
        max_rate_hz: float = DEFAULT_MAX_RATE_HZ,
        rate_window_s: float = DEFAULT_RATE_WINDOW_S,
        max_gap_s: float | None = None,
        poll_s: float = 1.0,
    ) -> None:
        if isinstance(max_rate_hz, bool) or not isinstance(max_rate_hz, (int, float)):
            raise ValueError("max_rate_hz must be a number")
        if not math.isfinite(max_rate_hz) or max_rate_hz <= 0:
            raise ValueError("max_rate_hz must be positive and finite")
        if isinstance(rate_window_s, bool) or not isinstance(rate_window_s, (int, float)):
            raise ValueError("rate_window_s must be a number")
        if not math.isfinite(rate_window_s) or rate_window_s <= 0:
            raise ValueError("rate_window_s must be positive and finite")
        if max_gap_s is not None and (
            isinstance(max_gap_s, bool) or not isinstance(max_gap_s, (int, float)) or not math.isfinite(max_gap_s) or max_gap_s <= 0
        ):
            raise ValueError("max_gap_s must be positive and finite")
        self.ledger = ledger
        self.max_rate_hz = float(max_rate_hz)
        self.rate_window_s = float(rate_window_s)
        if isinstance(poll_s, bool) or not isinstance(poll_s, (int, float)) or not math.isfinite(poll_s) or poll_s <= 0:
            raise ValueError("poll_s must be positive and finite")
        self.rate_cap = rate_event_cap(self.rate_window_s, float(poll_s))  # default poll 1 s = the largest (safe) bound
        self.max_gap_s = None if max_gap_s is None else float(max_gap_s)
        self._prev: Sample | None = None  # in-memory only: the per-read period needs a continuous interval
        self._rate = RateState()  # in-memory only: estimator timing is never stored

    # ------------------------------------------------------------------

    def _elapsed(self, s: Sample) -> float | None:
        led = self.ledger
        cands = []
        if self._prev is not None:
            cands.append(s.mono - self._prev.mono)
        if s.runtime_s is not None and led.runtime_s is not None and s.runtime_s >= led.runtime_s:
            cands.append(float(s.runtime_s - led.runtime_s))
        if led.wall is not None and s.wall >= led.wall:
            cands.append(s.wall - led.wall)
        return max(cands) if cands else None

    def observe(self, s: Sample) -> Observation:
        led = self.ledger
        prev = self._prev
        if led.raw_checkpoint is None:
            return self._result(s, None, "replacement" if led.replacement_pending else "baseline", prev)
        if led.pending_edge is not None:  # a mode write may have zeroed the counter: never a delta across it
            return self._result(s, None, "mode_pending", None)
        if led.baseline_required:  # the profile was left and came back: the stale interval is not countable
            return self._result(s, None, "profile", None)
        if led.bits != s.bits:
            return self._result(s, None, "width", None)
        if s.mode is not None and led.mode is not None and s.mode != led.mode:
            return self._result(s, None, "mode", None)
        if s.runtime_s is not None and led.runtime_s is not None and s.runtime_s < led.runtime_s:
            return self._result(s, None, "reset", None)
        modulus = 1 << s.bits
        dt = self._elapsed(s)
        if dt is None:
            return self._result(s, None, "ambiguous", None)
        bound = self.max_rate_hz * dt
        if bound >= modulus:
            return self._result(s, None, "ambiguous", None)
        if s.raw >= led.raw_checkpoint:
            delta, reason = s.raw - led.raw_checkpoint, "ok"
        else:
            have_uptime = s.runtime_s is not None and led.runtime_s is not None
            if not have_uptime:
                return self._result(s, None, "ambiguous", None)
            delta, reason = s.raw + modulus - led.raw_checkpoint, "wrap"
        if delta > bound + 1:
            return self._result(s, None, "implausible", None)
        if led.coef_boundary:
            reason = "coefficient"  # ambiguous interval: native pulses count, no unit conversion
        return self._result(s, delta, reason, prev)

    def _result(self, s: Sample, delta: int | None, reason: str, prev: Sample | None) -> Observation:
        led = self.ledger
        total, unit_total = led.total_pulses, led.unit_total
        if delta:
            total += delta
            if led.unit_kind and led.coefficient and reason != "coefficient":
                converted = unit_total + delta / led.coefficient
                if math.isfinite(converted):
                    unit_total = converted
                else:
                    # unrepresentable converted increment: keep the finite history and the native pulses
                    # (atomically with the checkpoint) but record an explicit conversion gap
                    reason = "conversion"
        good = reason in ("baseline", "ok", "wrap")
        period = None
        if delta is not None and prev is not None and s.mono > prev.mono:
            period = s.mono - prev.mono
        rate_state = advance_rate(
            self._rate,
            quality="ok" if good else "gap",
            increment=delta,
            mono=s.mono,
            window_s=self.rate_window_s,
            max_gap_s=self.max_gap_s,
            cap=self.rate_cap,
        )
        new = replace(
            led,
            bits=s.bits,
            mode=s.mode if s.mode is not None else led.mode,
            raw_checkpoint=s.raw,
            runtime_s=s.runtime_s,
            wall=s.wall,
            total_pulses=total,
            unit_total=unit_total,
            gaps=led.gaps + (0 if good or reason == "mode_pending" else 1),
            quality="ok" if good else "gap",
            last_reason=reason,
            coef_boundary=False,  # any observation re-establishes a baseline at the current checkpoint
            baseline_required=False,
            replacement_pending=False,
        )
        return Observation(new, delta, reason, "ok" if good else "gap", period, rate_state.value, rate_state)

    def commit(self, obs: Observation, sample: Sample) -> None:
        """Call only after ``obs.ledger`` has been durably saved."""
        self.ledger = obs.ledger
        self._prev = sample if obs.quality == "ok" else None
        self._rate = obs.rate_state

    @property
    def rate_pps(self) -> float | None:
        """Published estimate (counts/s) of the last COMMITTED observation; None = unknown, 0.0 = timeout zero."""
        return self._rate.value

    def reset_rate(self) -> None:
        """Drop the estimator timing (outage, failed read, unsafe boundary): unknown until a fresh baseline and a
        later detected increase; the ledger and its totals are not touched. An overflow lock and the overflow
        diagnostics survive (only a new tracker, i.e. restart/reload, clears them)."""
        r = self._rate
        self._rate = RateState(recovering=r.recovering, overflows=r.overflows, last_overflow=r.last_overflow)

    def inherit_rate_lock(self, previous: MeterTracker) -> None:
        """Carry ONLY the overflow lock and its diagnostics over from the tracker this one replaces (an internal
        rebootstrap in the same runtime). The estimate itself stays a fresh baseline; a new runtime (reload/restart)
        never calls this, so it starts clear."""
        p = previous._rate
        self._rate = RateState(recovering=p.recovering, overflows=p.overflows, last_overflow=p.last_overflow)

    @property
    def rate_diagnostics(self) -> dict[str, Any]:
        """JSON-safe state of the estimator for diagnostics (no timestamps, addresses or raw values)."""
        r = self._rate
        if r.last is None or r.anchor is None:
            phase = "recovering" if r.recovering else "none"
        elif r.recovering:
            phase = "recovering"
        else:
            phase = "ok" if r.last - r.anchor >= self.rate_window_s else "warmup"
        return {"window_s": int(self.rate_window_s), "phase": phase, "overflows": r.overflows, "recovering": r.recovering}

    @property
    def rate_overflows(self) -> tuple[int, float | None, bool]:
        """(overflow count, monotonic time of the last overflow, recovery lock active)."""
        r = self._rate
        return r.overflows, r.last_overflow, r.recovering

    def reset_continuity(self) -> None:
        """Forget the in-memory previous sample: periods and the rate stay unknown until new valid samples."""
        self._prev = None
        self.reset_rate()

    def begin_mode_change(self, edge: Any) -> MeterLedger:
        """Durable reset boundary, to be saved BEFORE a possibly resetting 0x6A write is sent.

        Totals and checkpoint stay consistent; the metrology epoch advances; until the change is completed
        no delta is ever counted from the old checkpoint (the hardware counter may have been zeroed)."""
        if edge not in ("rising", "falling", "both") or not isinstance(edge, str):
            raise ValueError("edge must be rising, falling or both")
        led = self.ledger
        return replace(
            led,
            pending_edge=edge,
            metrology_epoch=led.metrology_epoch + 1,
            quality="gap",
            last_reason="mode_pending",
            gaps=led.gaps + 1,
        )

    def complete_mode_change(self, sample: Sample, verified_edge: str) -> MeterLedger:
        """After a fresh readback (``verified_edge`` is what the device actually reports, None = off): fresh raw
        baseline, pending cleared, totals retained. A fresh baseline is safe whatever happened to the counter."""
        led = self.ledger
        if led.pending_edge is None or verified_edge not in (None, "rising", "falling", "both"):
            raise ValueError("no pending mode change to complete")
        return replace(
            led,
            pending_edge=None,
            mode_edge=verified_edge,
            bits=sample.bits,
            mode=sample.mode if sample.mode is not None else led.mode,
            raw_checkpoint=sample.raw,
            runtime_s=sample.runtime_s,
            wall=sample.wall,
            quality="ok",
            last_reason="baseline_mode",
            coef_boundary=False,
            baseline_required=False,
            replacement_pending=False,  # this fresh baseline (after a recorded gap) also ends a pending device replacement
        )

    # --------------------------------------------------------- manual actions

    MAX_OPS = 16
    ACTIONS = ("initial_offset", "adjust", "reset_total")

    def apply_action(self, action: str, value: Any, op_id: str) -> tuple[MeterLedger, bool]:
        """Explicit, confirmed HA-side correction of the *converted* total. Never touches the hardware
        counter, its mode or the raw checkpoint (so no pulse is lost or counted twice).

        Returns ``(ledger, applied)``; a repeated ``op_id`` returns the ledger unchanged (``applied`` False).
        """
        led = self.ledger
        if action not in self.ACTIONS:
            raise ActionError("unknown_action")
        if op_id in led.applied_ops:
            return led, False
        ops = (*led.applied_ops, op_id)[-self.MAX_OPS :]
        if action == "reset_total":
            return replace(led, total_pulses=0, unit_total=0.0, resets=led.resets + 1, applied_ops=ops), True
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise ActionError("invalid_value")
        if not led.unit_kind or not led.coefficient:
            raise ActionError("no_unit")
        if action == "initial_offset":
            if led.offset_applied:
                raise ActionError("offset_already_applied")
            new_total = led.unit_total + float(value)
            if not math.isfinite(new_total):
                raise ActionError("invalid_value")  # the RESULT must be representable, not just the input
            return replace(led, unit_total=new_total, offset_applied=True, applied_ops=ops), True
        return (
            replace(led, unit_total=float(value), manual_adjustments=led.manual_adjustments + 1, applied_ops=ops),
            True,
        )

    # ------------------------------------------------------- metrology change

    def reconfigure(self, unit_kind: str | None, coefficient: float | None) -> MeterLedger:
        """New ledger for a confirmed coefficient/unit change; history is never recomputed."""
        led = self.ledger
        if unit_kind is None:
            return replace(led, unit_kind=None, coefficient=None, metrology_epoch=led.metrology_epoch + 1, coef_boundary=True)
        if unit_kind not in UNIT_KINDS:
            raise ValueError("unit kind must be 'energy' or 'volume'")
        if isinstance(coefficient, bool) or not isinstance(coefficient, (int, float)):
            raise ValueError("coefficient must be a number")
        if not math.isfinite(coefficient) or coefficient <= 0:
            raise ValueError("coefficient must be positive and finite")
        if unit_kind == led.unit_kind:
            return replace(led, coefficient=float(coefficient), metrology_epoch=led.metrology_epoch + 1, coef_boundary=True)
        return replace(
            led,
            unit_kind=unit_kind,
            coefficient=float(coefficient),
            unit_total=0.0,
            unit_epoch=led.unit_epoch + 1,
            metrology_epoch=led.metrology_epoch + 1,
            coef_boundary=True,
        )


MAX_DURABLE_AGE_S = 600.0
VOLATILE_FIELDS = frozenset({"runtime_s", "wall"})  # refreshed by every read; never decide a count by themselves


def durable_age_bound_s(bits: int, max_rate_hz: float) -> float:
    """How old the DURABLE checkpoint may get while the raw value stays unchanged.

    After a restart the elapsed time is measured from the durable ``wall``/``runtime_s``; ``max_rate * elapsed``
    must stay well below the counter modulus or the first read after the restart is an ambiguous gap.  A quarter of
    the modulus keeps that headroom (16-bit at 50 Hz: 327 s; capped at 10 min).  Fast or narrow counters get a
    bound shorter than the poll interval, i.e. every read is saved - correct, because such a counter cannot be
    continued across a long gap anyway."""
    return min(MAX_DURABLE_AGE_S, (1 << bits) / (4.0 * max_rate_hz))


def may_skip_durable_save(durable: Any, obs: Observation, sample: Sample, max_rate_hz: float) -> bool:
    """True only when persisting ``obs.ledger`` would change nothing but the volatile read timestamps.

    Every other difference (increment, total, quality, gap, reason, mode, width, epoch, coefficient, manual action,
    pending boundary, profile generation, ...) forces a save, as does a missing/older/non-monotonic durable record
    or one older than :func:`durable_age_bound_s`.  Skipping never loses a pulse: the unchanged raw value equals the
    durable checkpoint, so the next increment is computed from the same durable base."""
    if not isinstance(durable, dict) or obs.increment != 0 or obs.reason != "ok" or obs.quality != "ok":
        return False
    new = obs.ledger.to_dict()
    if any(new.get(k) != v for k, v in durable.items() if k not in VOLATILE_FIELDS) or set(new) != set(durable):
        return False
    d_wall, d_run = durable.get("wall"), durable.get("runtime_s")
    if d_wall is None or d_run is None or sample.runtime_s is None:
        return False
    if sample.wall < d_wall or sample.runtime_s < d_run:
        return False
    return sample.wall - d_wall < durable_age_bound_s(sample.bits, max_rate_hz)


def derived_power_w(rate_pps: float | None, pulses_per_kwh: float | None) -> float | None:
    """Average power in W from pulses/s and pulses per kWh."""
    if rate_pps is None or not pulses_per_kwh:
        return None
    value = rate_pps / pulses_per_kwh * 3600.0 * 1000.0
    return value if math.isfinite(value) else None


def derived_flow_m3h(rate_pps: float | None, pulses_per_m3: float | None) -> float | None:
    """Average volume flow in m3/h from pulses/s and pulses per m3."""
    if rate_pps is None or not pulses_per_m3:
        return None
    value = rate_pps / pulses_per_m3 * 3600.0
    return value if math.isfinite(value) else None

