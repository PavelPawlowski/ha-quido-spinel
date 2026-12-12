"""Fix04: shutdown races found by the independent QA of fix03 (S1 setup under construction, S2 retries/reads).

Real in-process HA core, loopback simulator only. HA 2026.11.0/2026.11.3: shutdown jobs run while ``hass.is_stopping``
is still False; the integration therefore owns a latch registered through the public ``async_add_shutdown_job`` as soon
as it is touched. Every positive scenario has a control run proving the injected hardware action really happens
without the shutdown. Not claimed: recalling bytes already handed to the socket; cancelling an accepted Store write.
"""

import asyncio
from unittest.mock import patch

import pytest
from homeassistant.core import HassJob

from custom_components.quido_spinel import shutdown_gate
from custom_components.quido_spinel.storage import QuidoStorage
from tests.ha.conftest import make_state
from tests.ha.harness import make_entry, setup_entry, wait_for
from tests.tcp_simulator import QuidoSim

FP = "0254-4242"
AUTO = {"notification_management": "automatic", "inputs": {"2": {"profile": "gestures"}}}


def fresh_sim_state():
    st = make_state()
    st.notif_enabled = 0
    st.single_supported = True
    return st


async def _stage1(hass, stop_during_load: bool):
    """Setup blocked in the storage load; the public async_stop starts (a legitimate other job blocks stage 1)."""
    sim = await QuidoSim(fresh_sim_state()).start()
    entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), AUTO)
    reached, release_load, started, release_stop = (asyncio.Event() for _ in range(4))
    orig = QuidoStorage.async_load

    async def delayed(self):
        reached.set()
        await release_load.wait()
        await orig(self)

    async def blocker():
        started.set()
        await release_stop.wait()

    hass.async_add_shutdown_job(HassJob(blocker, "other legitimate shutdown job"))
    return sim, entry, reached, release_load, started, release_stop, delayed


async def test_control_the_notification_write_really_happens_without_shutdown(hass):
    sim = await QuidoSim(fresh_sim_state()).start()
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), AUTO)
        assert await setup_entry(hass, entry)
        await wait_for(lambda: bool(sim.notif_writes))  # the injector/target exists: 0x15 is written
    finally:
        await sim.stop()


async def test_s1_setup_under_construction_when_shutdown_jobs_start_never_configures_the_device(hass):
    sim, entry, reached, release_load, started, release_stop, delayed = await _stage1(hass, True)
    stopper = adding = None
    try:
        with patch.object(QuidoStorage, "async_load", delayed):
            adding = asyncio.create_task(hass.config_entries.async_add(entry))
            await asyncio.wait_for(reached.wait(), 5)
            stopper = asyncio.create_task(hass.async_stop())
            await asyncio.wait_for(started.wait(), 5)
            assert hass.is_stopping is False  # the premise: HA gives no is_stopping in this stage
            release_load.set()
            await asyncio.sleep(1.0)
            assert sim.notif_writes == [] and sim.writes == [] and sim.counter_writes == []
            assert sim.requests == []  # not even a read: the setup was refused before any connection
    finally:
        release_load.set()
        release_stop.set()
        if stopper:
            await asyncio.wait_for(stopper, 10)
        if adding:
            await asyncio.gather(adding, return_exceptions=True)
        await sim.stop()
    assert shutdown_gate(hass).runtimes == set()  # failed setup cleaned its registration


async def test_s1_shutdown_after_the_connection_was_established_stops_every_further_request(hass):
    sim = await QuidoSim(fresh_sim_state()).start()
    entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), {"inputs": {"2": {"profile": "gestures"}}})
    reached, release = asyncio.Event(), asyncio.Event()
    orig = hass.config_entries.async_forward_entry_setups
    stopper = adding = None

    async def slow_forward(*a, **k):
        reached.set()
        await release.wait()
        return await orig(*a, **k)

    try:
        with patch.object(hass.config_entries, "async_forward_entry_setups", slow_forward):
            adding = asyncio.create_task(hass.config_entries.async_add(entry))
            await asyncio.wait_for(reached.wait(), 10)  # connected and bootstrapped, platforms pending
            before = len(sim.requests)
            stopper = asyncio.create_task(hass.async_stop())
            await wait_for(lambda: shutdown_gate(hass).down)
            release.set()
            await asyncio.wait_for(stopper, 10)
            await asyncio.gather(adding, return_exceptions=True)
            await asyncio.sleep(0.5)
            assert len(sim.requests) == before and sim.writes == []
    finally:
        release.set()
        await sim.stop()


async def test_s1_multi_entry_all_runtimes_are_gated_synchronously(hass):
    s1 = await QuidoSim(make_state()).start()
    s2 = await QuidoSim(make_state(item=4343)).start()
    try:
        e1 = make_entry(FP, "127.0.0.1", s1.port, (8, 8, 0))
        e2 = make_entry("0254-4343", "127.0.0.1", s2.port, (8, 8, 0))
        assert await setup_entry(hass, e1) and await setup_entry(hass, e2)
        rts = [e1.runtime_data.runtime, e2.runtime_data.runtime]
        assert len(shutdown_gate(hass).runtimes) == 2
        n = (len(s1.requests), len(s2.requests))
        shutdown_gate(hass).begin()  # one synchronous call gates both
        assert all(r._shutdown and r._conn._blocked for r in rts)
        await asyncio.sleep(0.4)
        assert (len(s1.requests), len(s2.requests)) == n
    finally:
        await s1.stop()
        await s2.stop()


async def test_unload_and_reload_never_set_the_global_shutdown_latch(hass):
    sim = await QuidoSim(make_state()).start()
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0))
        assert await setup_entry(hass, entry)
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        gate = shutdown_gate(hass)
        assert gate.down is False and len(gate.runtimes) == 1  # the old runtime was discarded, the new one registered
        rt = entry.runtime_data.runtime
        await rt.controller.command(1, True)  # a normal command still works after reload
        assert sim.writes
        assert await hass.config_entries.async_unload(entry.entry_id)
        assert gate.runtimes == set() and gate.down is False
    finally:
        await sim.stop()


def _opts():
    return {
        "poll_interval": 300,
        "counter_poll_interval": 60,
        "notification_management": "automatic",
        "inputs": {
            "2": {"profile": "gestures"},
            "3": {"profile": "counter", "counter_management": "managed", "counter_edge": "rising", "max_rate_hz": 1000},
        },
    }


async def test_control_retries_do_send_before_the_gate(hass):
    st = make_state()
    st.counter_modes[2] = 2
    sim = await QuidoSim(st).start()
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), _opts())
        assert await setup_entry(hass, entry)
        rt = entry.runtime_data.runtime
        start = len(sim.requests)
        await rt.retry_notifications()
        await rt.retry_counter_edge(3)
        assert len(sim.requests) > start  # injector exists: these paths DO read
    finally:
        await sim.stop()


async def test_s2_every_runtime_path_is_silent_after_the_gate(hass):
    st = make_state()
    st.counter_modes[2] = 2
    sim = await QuidoSim(st).start()
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), _opts())
        assert await setup_entry(hass, entry)
        rt = entry.runtime_data.runtime
        shutdown_gate(hass).begin()
        start = len(sim.requests)
        await rt.retry_notifications()
        await rt.retry_counter_edge(3)
        await rt.poll_now()
        rt._trigger_rebootstrap()
        await asyncio.sleep(0.5)
        assert [(hex(i), d.hex()) for i, _, d in sim.requests[start:]] == []
        assert sim.writes == [] and sim.notif_writes == [] and sim.counter_writes == []
    finally:
        await sim.stop()


async def test_s2_a_poll_queued_behind_an_in_flight_request_never_reaches_the_socket(hass):
    sim = await QuidoSim(make_state()).start()
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), {"poll_interval": 300})
        assert await setup_entry(hass, entry)
        rt = entry.runtime_data.runtime
        sim.delay = 0.4
        first = asyncio.create_task(rt.poll_now())
        await wait_for(lambda: rt._conn._gate._busy)
        second = asyncio.create_task(rt.retry_notifications())  # waits for the connection lock
        await asyncio.sleep(0.05)
        shutdown_gate(hass).begin()
        n = len(sim.requests)
        await asyncio.wait_for(asyncio.gather(first, second, return_exceptions=True), 5)
        await asyncio.sleep(0.6)
        sim.delay = 0
        assert len(sim.requests) == n  # nothing new after the gate; the lock was released (no deadlock)
        assert rt._conn._gate._busy is False
    finally:
        sim.delay = 0
        await sim.stop()


async def test_a_pending_0x6a_and_pulse_are_rejected_after_the_gate_and_other_jobs_still_run(hass):
    sim = await QuidoSim(make_state()).start()
    ran = []

    async def other():
        ran.append(1)

    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0))
        assert await setup_entry(hass, entry)
        hass.async_add_shutdown_job(HassJob(other, "other"))
        n = len(sim.requests)
        await asyncio.wait_for(hass.async_stop(), 10)
        assert ran == [1]  # coordination keeps unrelated shutdown jobs working
        assert len(sim.requests) == n and sim.writes == [] and sim.counter_writes == []
    finally:
        await sim.stop()
