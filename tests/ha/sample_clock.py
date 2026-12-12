"""Tests-only deterministic sampling clock for real-HA counter flows.

What it controls: the ``wall`` time source of every ``DeviceRuntime`` built while the fixture is active (the
runtime's documented ``wall`` constructor seam). Each read advances one shared value by ``STEP_S`` seconds, so
consecutive counter samples are always at least ``STEP_S`` apart, also across reload/profile reconstruction
(the persisted ``MeterLedger.wall`` comes from the same clock, so continuity holds). The first read starts at the real
wall time, so seeded ledgers stay in the past.

What it does not control: the asyncio loop, HA timers/schedulers, the monotonic clock (after a reconstruction the
tracker has no previous monotonic sample) and the simulator's device uptime (it stays constant; it is only a
non-concealing candidate in ``max(mono, uptime, wall)``). The production plausibility guard is untouched.

STEP_S = 0.05 s: 5000/s * 0.05 s = 250 counts of headroom (far above the 20..50 used), and many reads stay below
the 16-bit wrap ambiguity bound (~13.1 s). Scoped through ``monkeypatch``; nothing leaks between tests.
"""

import time

import pytest

from custom_components.quido_spinel import runtime as rtmod

STEP_S = 0.05


class SampleClock:
    def __init__(self) -> None:
        self.now = time.time()

    def __call__(self) -> float:
        self.now += STEP_S
        return self.now


@pytest.fixture
def sample_clock(monkeypatch):
    clock = SampleClock()
    real_init = rtmod.DeviceRuntime.__init__

    def init(self, *args, **kwargs):
        kwargs.setdefault("wall", clock)
        real_init(self, *args, **kwargs)

    monkeypatch.setattr(rtmod.DeviceRuntime, "__init__", init)
    return clock
