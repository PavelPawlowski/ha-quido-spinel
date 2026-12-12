"""Helpers for the replacement-wizard tests: two loopback devices, the options-flow wizard driver, registry snapshots."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.quido_spinel.const import DOMAIN
from tests.ha.conftest import make_state
from tests.ha.harness import wait_for
from tests.tcp_simulator import QuidoSim

OLD_FP = "0254-4242"
NEW_FP = "0254-7"


async def start_sim(item: int | None = None, n_in=8, n_out=8, therm=0, **kw) -> QuidoSim:
    state = make_state(n_in, n_out, therm, **kw)
    if item is not None:
        state.item = item
    return await QuidoSim(state).start()


def no_hw_writes(sim: QuidoSim) -> bool:
    return sim.writes == [] and sim.notif_writes == [] and sim.counter_writes == []


async def open_wizard(hass, entry):
    r = await hass.config_entries.options.async_init(entry.entry_id)
    assert r["type"] is FlowResultType.MENU and "replace_device" in r["menu_options"]
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "replace_device"})
    assert r["type"] is FlowResultType.FORM and r["step_id"] == "replace_device"
    return r


async def preview(hass, entry, host: str, port: int):
    r = await open_wizard(hass, entry)
    return await hass.config_entries.options.async_configure(r["flow_id"], {"host": host, "port": port})


async def replace(hass, entry, host: str, port: int):
    r = await preview(hass, entry, host, port)
    assert r["type"] is FlowResultType.FORM and r["step_id"] == "replace_preview", r
    return await hass.config_entries.options.async_configure(r["flow_id"], {"confirm": True})


async def wait_loaded(hass, entry, sim=None):
    await hass.async_block_till_done(wait_background_tasks=True)
    await wait_for(lambda: entry.state is ConfigEntryState.LOADED and entry.runtime_data.runtime.state.ready, 10)
    if sim is not None:
        await wait_for(lambda: len(sim.writers) >= 1, 5)


def registry_snapshot(hass, entry):
    ent, dev = er.async_get(hass), dr.async_get(hass)
    ents = {
        e.unique_id: (e.entity_id, e.device_id, e.name, e.area_id, e.disabled_by, e.original_name)
        for e in er.async_entries_for_config_entry(ent, entry.entry_id)
    }
    devs = {
        tuple(sorted(d.identifiers)): (d.id, d.name_by_user, d.area_id, d.disabled_by, getattr(d, "parent_device_id", None))
        for d in dr.async_entries_for_config_entry(dev, entry.entry_id)
    }
    return ents, devs
