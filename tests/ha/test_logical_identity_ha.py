"""0.1.10: stable logical id for HA identity, physical fingerprint verified on every connection (loopback + real HA core)."""

import re

from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.quido_spinel.const import DOMAIN
from tests.ha.conftest import make_state
from tests.ha.harness import make_entry, setup_entry
from tests.tcp_simulator import QuidoSim

FP = "0254-4242"
HEX32 = re.compile(r"^[0-9a-f]{32}$")


async def _create_via_flow(hass, sim):
    r = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"host": "127.0.0.1", "port": sim.port})
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done(wait_background_tasks=True)
    return r["result"]


async def test_new_entry_gets_a_synthetic_logical_id_separate_from_the_fingerprint(hass, sim):
    entry = await _create_via_flow(hass, sim)
    lid = entry.data["logical_id"]
    assert HEX32.match(lid) and lid != FP and FP not in lid
    assert entry.data["fingerprint"] == FP and entry.unique_id == FP  # physical identity stays the duplicate key
    reg = dr.async_get(hass)
    assert reg.async_get_device_by_identifier((DOMAIN, lid), entry.entry_id) is not None
    assert reg.async_get_device_by_identifier((DOMAIN, FP), entry.entry_id) is None
    assert reg.async_get_child_device_by_identifier((DOMAIN, f"{lid}:input:1"), entry.entry_id) is not None
    uids = {e.unique_id for e in er.async_get(hass).entities.values() if e.platform == DOMAIN}
    assert uids and all(u.startswith(f"{lid}_") for u in uids)
    assert sim.writes == []


async def test_two_instances_get_distinct_ids_and_stay_isolated(hass, sim):
    other_state = make_state()
    other_state.item = 7
    other = await QuidoSim(other_state).start()
    try:
        a = await _create_via_flow(hass, sim)
        b = await _create_via_flow(hass, other)
        assert a.data["logical_id"] != b.data["logical_id"]
        ent = er.async_get(hass)
        ua = {e.unique_id for e in er.async_entries_for_config_entry(ent, a.entry_id)}
        ub = {e.unique_id for e in er.async_entries_for_config_entry(ent, b.entry_id)}
        assert ua and ub and not (ua & ub)
    finally:
        await other.stop()


async def test_entry_without_logical_id_keeps_fingerprint_identifiers_and_is_not_rewritten(hass, sim):
    """Observed behaviour only: such an entry still loads; it is unsupported for replacement and is not migrated."""
    entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0))  # the shape the dev install / older entries have
    assert await setup_entry(hass, entry)
    assert "logical_id" not in entry.data  # no migration is performed
    assert dr.async_get(hass).async_get_device_by_identifier((DOMAIN, FP), entry.entry_id) is not None


async def test_wrong_physical_device_is_refused_and_creates_no_registry_record(hass):
    state = make_state()
    state.item = 999
    sim = await QuidoSim(state).start()
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), logical_id="a" * 32)
        assert not await setup_entry(hass, entry)
        assert entry.state is ConfigEntryState.SETUP_ERROR
        assert not dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
        assert sim.writes == []
    finally:
        await sim.stop()


async def test_option_labels_and_yaml_export_follow_the_logical_id_devices(hass, sim):
    from custom_components.quido_spinel import channel_import as chimp

    entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), logical_id="b" * 32)
    assert await setup_entry(hass, entry)
    reg = dr.async_get(hass)
    child = reg.async_get_child_device_by_identifier((DOMAIN, f"{'b' * 32}:input:1"), entry.entry_id)
    reg.async_update_child_device(child.id, name_by_user="Garage door")
    r = await hass.config_entries.options.async_init(entry.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "input_pick"})
    labels = [o["label"] for o in r["data_schema"].schema["channel"].config["options"]]
    assert labels[0] == "1 — Garage door"
    assert "Garage door" in chimp.export_text(hass, entry)
