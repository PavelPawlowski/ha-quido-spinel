"""0.1.10: address reconfigure of the SAME physical Quido while the old live connection holds the single-client endpoint.

Root cause under test: the identity probe is a second TCP client on an endpoint that serves one client at a time, so
the integration's own live session made its probe fail ("cannot connect") although the address was right.
"""

import asyncio

from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType

from custom_components.quido_spinel.const import DOMAIN
from tests.ha.conftest import make_state
from tests.ha.harness import make_entry, setup_entry, wait_for
from tests.single_client_sim import SingleClientSim
from tests.tcp_simulator import QuidoSim

FP = "0254-4242"


def _no_config_writes(sim):
    assert sim.writes == [] and sim.notif_writes == [] and sim.counter_writes == []


async def _reconfigure(hass, entry):
    r = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_RECONFIGURE, "entry_id": entry.entry_id}
    )
    assert r["step_id"] == "reconfigure"
    return r


async def _live(hass, sim):
    entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), logical_id="c" * 32)
    assert await setup_entry(hass, entry)
    assert len(sim.writers) == 1
    return entry


async def test_active_connection_does_not_block_the_probe_of_the_same_device(hass):
    sim = await SingleClientSim(make_state()).start()
    try:
        entry = await _live(hass, sim)
        r = await _reconfigure(hass, entry)
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"host": "localhost", "port": sim.port})
        assert r["type"] is FlowResultType.ABORT and r["reason"] == "reconfigure_successful", r.get("errors")
        await hass.async_block_till_done(wait_background_tasks=True)
        assert entry.data["host"] == "localhost"
        assert entry.state is ConfigEntryState.LOADED
        await wait_for(lambda: len(sim.writers) == 1)  # re-established by the reload, one session
        _no_config_writes(sim)
    finally:
        await sim.stop()


async def test_failed_probe_restores_the_live_connection(hass):
    sim = await SingleClientSim(make_state()).start()
    try:
        entry = await _live(hass, sim)
        r = await _reconfigure(hass, entry)
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"host": "127.0.0.1", "port": 9})
        assert r["errors"] == {"base": "cannot_connect"}
        await wait_for(lambda: len(sim.writers) == 1 and entry.runtime_data.runtime.state.ready)  # restored
        assert entry.state is ConfigEntryState.LOADED and entry.data["port"] == sim.port
        _no_config_writes(sim)
    finally:
        await sim.stop()


async def test_different_device_restores_the_live_connection_and_changes_nothing(hass):
    sim = await SingleClientSim(make_state()).start()
    other_state = make_state()
    other_state.item = 1
    other = await QuidoSim(other_state).start()
    try:
        entry = await _live(hass, sim)
        r = await _reconfigure(hass, entry)
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"host": "127.0.0.1", "port": other.port})
        assert r["errors"] == {"base": "different_device"}
        await wait_for(lambda: entry.runtime_data.runtime.state.ready and len(sim.writers) == 1)
        assert entry.data["port"] == sim.port
        _no_config_writes(sim)
        _no_config_writes(other)
    finally:
        await other.stop()
        await sim.stop()


async def test_cancelled_flow_during_the_probe_restores_the_live_connection(hass):
    sim = await SingleClientSim(make_state()).start()
    try:
        entry = await _live(hass, sim)
        r = await _reconfigure(hass, entry)
        sim.delay = 30.0  # the probe of the freed endpoint hangs on the identity reads
        task = asyncio.create_task(hass.config_entries.flow.async_configure(r["flow_id"], {"host": "localhost", "port": sim.port}))
        await wait_for(lambda: sim.refused >= 1 and len(sim.requests) > 0 and not entry.runtime_data.runtime.state.ready)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        sim.delay = 0.0
        await wait_for(lambda: entry.runtime_data.runtime.state.ready and len(sim.writers) == 1, timeout=15)
        assert entry.data["host"] == "127.0.0.1"
        _no_config_writes(sim)
    finally:
        await sim.stop()


async def test_offline_entry_reconfigures_without_any_pause(hass):
    sim = await QuidoSim(make_state()).start()
    try:
        entry = make_entry(FP, "127.0.0.1", 9, (8, 8, 0), logical_id="d" * 32)
        assert not await setup_entry(hass, entry)
        assert entry.state is ConfigEntryState.SETUP_RETRY
        r = await _reconfigure(hass, entry)
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"host": "127.0.0.1", "port": sim.port})
        assert r["type"] is FlowResultType.ABORT and r["reason"] == "reconfigure_successful"
        await hass.async_block_till_done(wait_background_tasks=True)
        assert entry.state is ConfigEntryState.LOADED
        _no_config_writes(sim)
    finally:
        await sim.stop()
