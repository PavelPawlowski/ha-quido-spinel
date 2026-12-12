"""Publication filter of one binary input (pure: no Home Assistant imports).

The filter sits between the runtime's latest known input level and what the binary sensor publishes. Nothing else
reads it: counters, gestures and the runtime never see the delay.

* ``published`` is the level the entity shows (``None`` = unavailable/unknown, never on or off).
* A level that arrives while there is no published level (first start, reconnect) is published at once.
* ``fixed`` (default): the first change away from the published level starts one interval; later changes only
  change the candidate. ``restart``: every real change of the input restarts the whole interval.
* When the interval ends the newest known level is published (it may equal the old one: no state change).
* The delay and the mode are read when a cycle starts; a running cycle always finishes with those values.
* ``freeze()`` (Home Assistant shutdown) cancels the timer permanently and ignores everything afterwards.
* Losing the level (``observe(None)``) cancels the timer and clears ``published`` immediately; a timer that was
  cancelled or belongs to an older cycle can never publish.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

DELAY_RANGE_MS = (0, 10000)
DELAY_STEP_MS = 50
DEFAULT_DELAY_MS = 0
MODE_FIXED = "fixed"
MODE_RESTART = "restart"
DELAY_MODES = (MODE_FIXED, MODE_RESTART)
DEFAULT_MODE = MODE_FIXED


def validate_delay_ms(value: Any) -> int:
    """Whole milliseconds 0..10000 in steps of 50 (a UI float such as 250.0 is the whole number 250)."""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not DELAY_RANGE_MS[0] <= value <= DELAY_RANGE_MS[1]
        or value % DELAY_STEP_MS
    ):
        raise ValueError(f"delay must be a whole number {DELAY_RANGE_MS[0]}..{DELAY_RANGE_MS[1]} ms in steps of {DELAY_STEP_MS}")
    return value


class PublishFilter:
    def __init__(self, clock: Any, params: Callable[[], tuple[int, str]], on_publish: Callable[[], None]) -> None:
        self._clock = clock  # call_later(seconds, fn) -> handle with cancel(); monotonic
        self._params = params
        self._on_publish = on_publish  # called only when a timer (not observe) changed the published level
        self.published: bool | None = None
        self._latest: bool | None = None
        self._timer: Any = None
        self._gen = 0
        self._cycle: tuple[int, str] | None = None
        self._frozen = False

    @property
    def running(self) -> bool:
        return self._timer is not None

    def _cancel(self) -> None:
        self._gen += 1
        if self._timer is not None:
            self._timer.cancel()
        self._timer = None
        self._cycle = None

    def _start(self, delay_ms: int) -> None:
        self._gen += 1
        if self._timer is not None:
            self._timer.cancel()
        gen = self._gen
        self._timer = self._clock.call_later(delay_ms / 1000, lambda: self._fire(gen))

    def _fire(self, gen: int) -> None:
        if self._frozen or gen != self._gen or self._timer is None:
            return  # cancelled, restarted or older cycle: never publishes
        self._timer = None
        self._cycle = None
        if self._latest is None:
            return
        if self.published != self._latest:
            self.published = self._latest
            self._on_publish()

    def observe(self, live: bool | None) -> None:
        """Feed the newest known level (``None`` = not known / unavailable). Updates ``published`` synchronously."""
        if self._frozen:
            return
        if live is None:
            self._cancel()
            self._latest = None
            self.published = None
            return
        previous, self._latest = self._latest, live
        if self.published is None:  # first level, or the first fresh level after an outage: no delay
            self._cancel()
            self.published = live
            return
        if self._timer is not None:
            if self._cycle and self._cycle[1] == MODE_RESTART and live != previous:
                self._start(self._cycle[0])
            return
        if live == self.published:
            return
        delay_ms, mode = self._params()
        if delay_ms <= 0:
            self.published = live
            return
        self._cycle = (delay_ms, mode)
        self._start(delay_ms)

    def freeze(self) -> None:
        """Home Assistant is stopping: cancel the timer for good and publish nothing more (the shown snapshot stays)."""
        self._frozen = True
        self._cancel()

    def close(self) -> None:
        self._cancel()
        self._latest = None
        self.published = None
