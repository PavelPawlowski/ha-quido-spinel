"""Controlled-time helpers for gesture tests in real Home Assistant (loopback simulator only).

``fake_gesture_clock`` replaces only the runtime's gesture scheduler (``LoopClock``) by the deterministic
``tests.fake_clock.FakeClock``: edges are stamped with fake time and hold / gap timers fire exactly when the test
advances it, so no test sleeps.  Frames still travel through the real TCP loopback and the real runtime.
"""

from __future__ import annotations

import pytest
from homeassistant.core import callback

from custom_components.quido_spinel import runtime as rtmod
from tests.fake_clock import FakeClock
from tests.ha.harness import wait_for


@pytest.fixture
def gclock(monkeypatch):
    clock = FakeClock()
    monkeypatch.setattr(rtmod, "LoopClock", lambda loop: clock)
    return clock


class Recorder:
    """Records every state write of one event entity as (event_type, attributes) plus the raw states."""

    def __init__(self, hass, entity_id: str) -> None:
        self.hass, self.entity_id = hass, entity_id
        self.events: list[tuple[str, dict]] = []
        self.states: list = []
        self._unsub = hass.bus.async_listen("state_changed", self._on)

    @callback
    def _on(self, ev) -> None:
        if ev.data.get("entity_id") != self.entity_id:
            return
        new, old = ev.data.get("new_state"), ev.data.get("old_state")
        if new is None or new.state in ("unavailable", "unknown"):
            return
        if old is not None and old.state == new.state:
            return  # attribute-only write: not a new event
        self.states.append(new)
        self.events.append((new.attributes["event_type"], {k: v for k, v in new.attributes.items() if k not in ("event_types", "friendly_name", "device_class")}))

    @property
    def types(self) -> list[str]:
        return [t for t, _ in self.events]

    def close(self) -> None:
        self._unsub()


async def edge(hass, sim, ch: int, value: bool) -> None:
    """Send one live input notification and wait until the runtime consumed it (the engine saw the edge)."""
    runtime = next(iter(hass.config_entries.async_entries("quido_spinel"))).runtime_data.runtime
    eng = runtime._engines[ch]
    before = (eng.state, eng._gen)
    await sim.notify_single(ch, value)
    await wait_for(lambda: (eng.state, eng._gen) != before, 3.0)
    await hass.async_block_till_done()


async def advance(hass, clock: FakeClock, ms: float) -> None:
    clock.advance(ms)
    await hass.async_block_till_done()
