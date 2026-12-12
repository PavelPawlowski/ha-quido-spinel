"""Per-input gesture recogniser: press, release, click(count 1..N) and hold levels 1..N (N = max_clicks, 1..10, default 4).

Pure logic over an injected monotonic ``clock`` (``now()`` in seconds, ``call_later``);
no Home Assistant imports, no I/O, no blocking.  Rules (docs/design.md, "Gestures"):

* only validated *live* edges open or finish a gesture; ``snapshot`` may arm the engine
  or cancel a disagreeing gesture but never invents a press or release;
* a press shorter than T is a click candidate, a press of T or longer is long
  (release exactly at T is long); hold levels T, 2T, ..., N*T fire once each;
* the release-to-next-press gap decides series continuation by edge timestamps: a press
  exactly ``gap`` after the release starts a new series;
* one shared N (``max_clicks``, 1..10) bounds the click counts 1..N *and* the hold levels T..N*T;
* reaching ``max_clicks`` completes at once; a long press cancels an unfinished series;
* ``cancel`` (disconnect, reload, config change) drops every timer, emits nothing and
  leaves the engine UNARMED until a known released state is seen.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

MAX_CLICKS_RANGE = (1, 10)
HOLD_MS_RANGE = (50, 10000)
GAP_MS_RANGE = (50, 1000)
STEP_MS = 10

DEFAULT_MAX_CLICKS = 4
DEFAULT_HOLD_MS = 250
DEFAULT_GAP_MS = 200  # default for NEW / missing values; explicitly stored values (including 100) are never touched
HOLD_SELECT_MIN_MS = 100  # lowest hold the options UI offers; the runtime still accepts a stored 50..90 (HOLD_MS_RANGE)
GAP_SELECT_MIN_MS = 100  # lowest value the UI offers for a new choice (50..90 only survive as retained stored values)

FORMAT_QUIDO = "quido"
FORMAT_HA = "home_assistant"
FORMATS = (FORMAT_QUIDO, FORMAT_HA)


def normalize_format(value: Any) -> str:
    """Missing or unknown stored values mean the Quido format (fail-safe default, nothing rewritten)."""
    return value if value in FORMATS else FORMAT_QUIDO


@dataclass(frozen=True)
class GestureConfig:
    max_clicks: int = DEFAULT_MAX_CLICKS
    hold_ms: int = DEFAULT_HOLD_MS
    gap_ms: int = DEFAULT_GAP_MS
    output: str = FORMAT_QUIDO  # event-entity vocabulary only; the recogniser itself is format-independent


def retained_legacy_gap(stored: Any) -> int | None:
    """A stored gap below the new UI minimum (50..90, step 10) that stays valid, selectable and exact until changed."""
    if isinstance(stored, bool) or not isinstance(stored, int):
        return None
    return stored if GAP_MS_RANGE[0] <= stored < GAP_SELECT_MIN_MS and stored % STEP_MS == 0 else None


def _strict_int(value: Any, name: str, lo: int, hi: int, step: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be a whole number")
    if not lo <= value <= hi:
        raise ValueError(f"{name} must be {lo}..{hi}")
    if step and value % step:
        raise ValueError(f"{name} must be a multiple of {step}")
    return value


def validate_gesture_config(max_clicks: Any, hold_ms: Any, gap_ms: Any, output: Any = FORMAT_QUIDO) -> GestureConfig:
    """Strict validation; values are never rounded or coerced."""
    return GestureConfig(
        _strict_int(max_clicks, "max_clicks", *MAX_CLICKS_RANGE),
        _strict_int(hold_ms, "hold_ms", *HOLD_MS_RANGE, STEP_MS),
        _strict_int(gap_ms, "gap_ms", *GAP_MS_RANGE, STEP_MS),
        normalize_format(output),
    )


@dataclass(frozen=True)
class GestureEvent:
    kind: str  # press | release | click | hold
    count: int | None = None  # click: 1..N
    level: int | None = None  # hold: 1..N; release: highest hold level reached (0 = short)
    duration_ms: int | None = None  # release: length of this press


class Scheduler(Protocol):
    def now(self) -> float: ...
    def call_later(self, delay: float, fn: Callable[[], None]) -> Any: ...


UNARMED, IDLE, PRESSED, WAIT_NEXT, HELD = "unarmed", "idle", "pressed", "wait_next", "held"


def _ms(seconds: float) -> int:
    return round(seconds * 1000)


class GestureEngine:
    def __init__(
        self,
        config: GestureConfig,
        clock: Scheduler,
        emit: Callable[[GestureEvent], None],
        on_cancel: Callable[[], None] | None = None,
    ) -> None:
        self._on_cancel = on_cancel  # told synchronously about every loss of continuity; never an event
        self._cfg = config
        self._clock = clock
        self._emit = emit
        self.state = UNARMED
        self._gen = 0
        self._count = 0
        self._press_t = 0.0
        self._release_t = 0.0
        self._levels = 0
        self._handles: list[Any] = []

    # ------------------------------------------------------------ plumbing

    def _drop_timers(self) -> None:
        for h in self._handles:
            h.cancel()
        self._handles.clear()

    def cancel(self) -> None:
        """Loss of continuity: forget everything, emit nothing."""
        self._drop_timers()
        self._gen += 1
        self._count = 0
        self._levels = 0
        self.state = UNARMED
        if self._on_cancel is not None:
            self._on_cancel()

    def reconfigure(self, config: GestureConfig) -> None:
        self.cancel()
        self._cfg = config

    # ------------------------------------------------------------- inputs

    def snapshot(self, pressed: bool) -> None:
        """Raw state from a poll/bootstrap read: arms or cancels, never emits."""
        if self.state == UNARMED:
            if not pressed:
                self.state = IDLE
        elif self.state == IDLE:
            if pressed:
                self.cancel()
        elif self.state == WAIT_NEXT:
            if pressed:
                self.cancel()
        elif not pressed:  # PRESSED / HELD but the device says released
            self.cancel()
            self.state = IDLE

    def edge(self, pressed: bool) -> None:
        """A validated live edge (polarity already applied)."""
        now = self._clock.now()
        if self.state == UNARMED:
            if not pressed:
                self.state = IDLE
            return
        if pressed:
            self._on_press(now)
        else:
            self._on_release(now)

    # ------------------------------------------------------------ handlers

    def _on_press(self, now: float) -> None:
        if self.state in (PRESSED, HELD):
            return
        if self.state == WAIT_NEXT:
            if _ms(now - self._release_t) >= self._cfg.gap_ms:
                self._finish_series()
            else:
                self._drop_timers()  # series continues
        self._gen += 1
        self._emit(GestureEvent("press"))
        self.state = PRESSED
        self._press_t = now
        self._levels = 0
        gen = self._gen
        for level in range(1, self._cfg.max_clicks + 1):  # shared N: hold levels 1..N
            delay = level * self._cfg.hold_ms / 1000
            self._handles.append(self._clock.call_later(delay, lambda lv=level: self._on_hold_timer(gen, lv)))

    def _emit_hold(self, level: int) -> None:
        if self._levels == 0:
            self._count = 0  # a long press cancels the unfinished short series
        self._levels = level
        self.state = HELD
        self._emit(GestureEvent("hold", level=level))

    def _on_hold_timer(self, gen: int, level: int) -> None:
        if gen != self._gen or self.state not in (PRESSED, HELD) or level <= self._levels:
            return
        for lv in range(self._levels + 1, level + 1):
            self._emit_hold(lv)

    def _on_release(self, now: float) -> None:
        if self.state not in (PRESSED, HELD):
            return  # duplicate raw value, not an edge
        duration = _ms(now - self._press_t)
        reached = min(self._cfg.max_clicks, duration // self._cfg.hold_ms)
        for lv in range(self._levels + 1, reached + 1):  # timers lagged: use edge timestamps
            self._emit_hold(lv)
        self._drop_timers()
        self._gen += 1
        level = self._levels
        self._emit(GestureEvent("release", level=level, duration_ms=duration))
        if level:
            self._count = 0
            self._levels = 0
            self.state = IDLE
            return
        self._count += 1
        if self._count >= self._cfg.max_clicks:
            self._finish_series()
            return
        self.state = WAIT_NEXT
        self._release_t = now
        gen = self._gen
        self._handles.append(self._clock.call_later(self._cfg.gap_ms / 1000, lambda: self._on_gap_timer(gen)))

    def _on_gap_timer(self, gen: int) -> None:
        if gen != self._gen or self.state != WAIT_NEXT:
            return
        self._finish_series()

    def _finish_series(self) -> None:
        self._drop_timers()
        count, self._count = self._count, 0
        self._levels = 0
        self.state = IDLE
        self._gen += 1
        if count:
            self._emit(GestureEvent("click", count=count))
