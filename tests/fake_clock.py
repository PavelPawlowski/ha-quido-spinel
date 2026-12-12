"""Deterministic monotonic clock + scheduler for timing tests (no wall-clock sleeps)."""

from __future__ import annotations

import heapq
import itertools


class _Handle:
    def __init__(self):
        self.cancelled = False

    def cancel(self):
        self.cancelled = True


class FakeClock:
    def __init__(self):
        self._now = 0.0
        self._q: list = []
        self._seq = itertools.count()

    def now(self) -> float:
        return self._now

    def call_later(self, delay: float, fn):
        h = _Handle()
        heapq.heappush(self._q, (self._now + delay, next(self._seq), h, fn))
        return h

    def advance(self, ms: float) -> None:
        """Advance time, firing due timers in order (ties: scheduling order)."""
        target = self._now + ms / 1000
        while self._q and self._q[0][0] <= target + 1e-12:
            when, _, h, fn = heapq.heappop(self._q)
            if h.cancelled:
                continue
            self._now = max(self._now, when)
            fn()
        self._now = target

    def pending(self) -> int:
        return sum(1 for _, _, h, _ in self._q if not h.cancelled)
