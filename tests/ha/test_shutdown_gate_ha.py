"""Fix03: early integration stop on Home Assistant's shutdown signal (real HA core, loopback simulator only).

HA 2026.11.0 / 2026.11.3 stop order: shutdown jobs (public ``async_add_shutdown_job``) -> EVENT_HOMEASSISTANT_STOP
-> final write -> close. Config entries are NOT unloaded at shutdown. Claims proven here: the runtime is gated at the
first shutdown step, before STOP; no new request is written afterwards; commands are rejected; hold timers are dead;
setup during shutdown is refused. Not claimed: revoking bytes already handed to the socket, cancelling a Store write
that HA already accepted.
"""

import asyncio

import pytest
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import CoreState

from custom_components.quido_spinel.controller import CommandRejected
from tests.fake_clock import FakeClock
from tests.ha.conftest import make_state
from tests.ha.harness import make_entry, setup_entry, wait_for
from tests.ha.test_entities import eid
from tests.tcp_simulator import QuidoSim

FP = "0254-4242"


async def loaded(hass, sim, options=None):
    entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), options)
    assert await setup_entry(hass, entry)
    return entry, entry.runtime_data.runtime


async def test_gate_closes_before_the_stop_event_and_nothing_new_is_written(hass):
    sim = await QuidoSim(make_state()).start()
    try:
        entry, rt = await loaded(hass, sim)
        seen = {}
        hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, lambda ev: seen.setdefault("gated", rt._shutdown))
        n = len(sim.requests)
        await hass.async_stop()
        assert seen["gated"] is True  # the shutdown job ran BEFORE the STOP event
        assert rt._conn.connected is False
        with pytest.raises(CommandRejected):
            await rt.controller.command(1, True)
        await asyncio.sleep(0.3)
        assert sim.writes == [] and len(sim.requests) == n
        assert all(t is None or t.done() for t in (rt._supervisor, rt._watchdog, rt._counter_task))
    finally:
        await sim.stop()


async def test_gate_is_synchronous_even_when_the_controller_shutdown_await_blocks(hass, monkeypatch):
    sim = await QuidoSim(make_state()).start()
    release = asyncio.Event()
    try:
        entry, rt = await loaded(hass, sim)
        original = rt.controller.shutdown

        async def blocked():
            await release.wait()
            await original()

        monkeypatch.setattr(rt.controller, "shutdown", blocked)
        n = len(sim.requests)
        stopper = asyncio.create_task(hass.async_stop())
        await wait_for(lambda: rt._shutdown)  # gate is up while controller.shutdown is still blocked
        assert not release.is_set()
        with pytest.raises(CommandRejected):
            await rt.controller.command(1, True)
        with pytest.raises(CommandRejected):
            await rt.controller.pulse(1)
        assert sim.writes == [] and len(sim.requests) == n
        release.set()
        await asyncio.wait_for(stopper, 10)
    finally:
        release.set()
        await sim.stop()


async def test_stop_event_alone_is_a_backstop(hass):
    sim = await QuidoSim(make_state()).start()
    try:
        entry, rt = await loaded(hass, sim)
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
        await hass.async_block_till_done()
        assert rt._shutdown and rt._stopping
        with pytest.raises(CommandRejected):
            await rt.controller.command(1, True)
    finally:
        await sim.stop()


async def test_a_pending_hold_timer_never_fires_after_the_signal(hass):
    sim = await QuidoSim(make_state()).start()
    try:
        entry, rt = await loaded(hass, sim, {"inputs": {"2": {"profile": "gestures", "hold_ms": 250}}})
        clock = FakeClock()
        rt._clock = clock
        rt._setup_gestures()
        rt._engines[2].snapshot(False)
        got = []
        original = rt._on_gesture
        rt._on_gesture = lambda ch, ev: (got.append(ev.kind), original(ch, ev))
        await sim.notify_single(2, True)
        await wait_for(lambda: got == ["press"])
        stopper = asyncio.create_task(hass.async_stop())
        await wait_for(lambda: rt._shutdown)
        clock.advance(250)
        await hass.async_block_till_done()
        assert got == ["press"]  # no hold after the gate
        await asyncio.wait_for(stopper, 10)
    finally:
        await sim.stop()


async def test_setup_during_shutdown_is_refused_and_never_connects(hass):
    sim = await QuidoSim(make_state()).start()
    try:
        hass.set_state(CoreState.stopping)
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0))
        assert not await setup_entry(hass, entry)
        assert sim.requests == [] and sim.writes == []
        hass.set_state(CoreState.running)
    finally:
        await sim.stop()


async def test_reload_after_the_signal_does_not_resume_hardware_activity(hass):
    sim = await QuidoSim(make_state()).start()
    try:
        entry, rt = await loaded(hass, sim)
        stopper = asyncio.create_task(hass.async_stop())
        await wait_for(lambda: rt._shutdown)
        await asyncio.wait_for(stopper, 10)
        n = len(sim.requests)
        await rt.resume()  # e.g. the parent device being re-enabled while stopping
        await rt.start()
        await asyncio.sleep(0.3)
        assert len(sim.requests) == n and sim.writes == []
    finally:
        await sim.stop()


async def test_entity_services_after_the_signal_are_rejected_and_write_nothing(hass):
    sim = await QuidoSim(make_state()).start()
    try:
        entry, rt = await loaded(hass, sim)
        entity = eid(hass, "switch", "output", 1, "control")
        assert entity
        rt.begin_shutdown()
        with pytest.raises(Exception):
            await hass.services.async_call("switch", "turn_on", {"entity_id": entity}, blocking=True)
        assert sim.writes == []
    finally:
        await sim.stop()
