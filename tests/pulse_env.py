"""Shared deterministic environment for the RAM-only pulse tests (fake clock + sleeper, FakeLink, fake store)."""

from __future__ import annotations

import asyncio

from custom_components.quido_spinel.controller import OutputConfig, OutputController
from custom_components.quido_spinel.storage import QuidoStorage
from tests.fake_link import FakeLink
from tests.fake_store import FakeBackend

FP = "0254-4242"


class Sched:
    """Fake monotonic clock + sleep: ``advance`` fires due sleepers in order and lets the loop settle."""

    def __init__(self):
        self.t = 1000.0
        self._sleepers: list[tuple[float, asyncio.Future]] = []

    def __call__(self):
        return self.t

    async def sleep(self, delay):
        fut = asyncio.get_running_loop().create_future()
        self._sleepers.append((self.t + delay, fut))
        await fut

    def pending(self):
        return sum(1 for _, f in self._sleepers if not f.done())

    async def settle(self):
        for _ in range(30):
            await asyncio.sleep(0)

    async def advance(self, seconds):
        target = self.t + seconds
        await self.settle()
        while True:
            due = sorted(((w, f) for w, f in self._sleepers if not f.done() and w <= target + 1e-9), key=lambda x: x[0])
            if not due:
                break
            when, fut = due[0]
            self.t = max(self.t, when)
            fut.set_result(None)
            await self.settle()
        self.t = target
        await self.settle()


class Env:
    def __init__(self, data=None, pulse_s=0.5, outputs=4, mode="wait"):
        self.backend = FakeBackend(data)
        self.storage = QuidoStorage(self.backend, FP)
        self.link = FakeLink(outputs)
        self.sched = Sched()
        kw = {} if mode == "wait" else {"pulse_mode": mode}
        self.cfg = {
            1: OutputConfig(type="switch"),
            2: OutputConfig(type="button", pulse_s=pulse_s, **kw),
            3: OutputConfig(type="button", pulse_s=1.0),
        }
        self.ctrl = OutputController(self.storage, self.link, self.cfg, clock=self.sched, wall=lambda: 5000.0)
        self.ctrl._sleep = self.sched.sleep

    async def start(self):
        await self.storage.async_load()
        await self.ctrl.bootstrap(await self.link.read_outputs())
        self.saves_after_start = self.backend.saves
        self.log_after_start = len(self.backend.log)
        return self

    def pulse_saves(self):
        """Store writes since start (a pulse must cause none)."""
        return self.backend.saves - self.saves_after_start

    def log_since_start(self):
        return self.backend.log[self.log_after_start :]

    def idle(self, ch):
        self.link.outputs[ch - 1] = False
        self.link.pulse_remaining[ch] = 0

    def reads(self):
        return [c for c in self.link.calls if c[0] in ("read", "read_pulse")]
