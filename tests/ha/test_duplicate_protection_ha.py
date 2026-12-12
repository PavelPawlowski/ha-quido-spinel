"""0.1.10: one physical Quido is never owned by two entries, also under races (loopback + real HA core)."""

import asyncio

from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr

from custom_components.quido_spinel.const import DOMAIN
from tests.ha.harness import make_entry
from tests.tcp_simulator import QuidoSim  # noqa: F401

FP = "0254-4242"


async def _init(hass):
    return await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})


async def test_two_concurrent_user_flows_for_one_device_create_exactly_one_entry(hass, sim):
    a, b = await _init(hass), await _init(hass)
    user = {"host": "127.0.0.1", "port": sim.port}
    ra, rb = await asyncio.gather(
        hass.config_entries.flow.async_configure(a["flow_id"], user),
        hass.config_entries.flow.async_configure(b["flow_id"], user),
    )
    steps = sorted([ra["type"].value, rb["type"].value])
    assert steps == ["abort", "form"], (ra, rb)  # one reaches the confirmation, the other is refused
    winner = ra if ra["type"] is FlowResultType.FORM else rb
    done = await hass.config_entries.flow.async_configure(winner["flow_id"], {})
    assert done["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1


async def test_a_second_entry_for_the_same_physical_unit_is_refused_at_setup(hass, sim):
    first = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), logical_id="1" * 32)
    second = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), logical_id="2" * 32)
    await hass.config_entries.async_add(first)  # HA schedules each setup itself: both run concurrently
    await hass.config_entries.async_add(second)
    await hass.async_block_till_done(wait_background_tasks=True)
    states = sorted(e.state.value for e in (first, second))
    assert states == ["loaded", "setup_error"], states
    loser = first if first.state is not ConfigEntryState.LOADED else second
    # the reason is the translation key, or its English text once Home Assistant has loaded the translations
    assert loser.reason in ("duplicate_device", "Another entry already uses this physical Quido. Nothing was changed")
    assert not dr.async_entries_for_config_entry(dr.async_get(hass), loser.entry_id)
    assert sim.writes == []
    assert len(sim.writers) <= 1  # one TCP session only
