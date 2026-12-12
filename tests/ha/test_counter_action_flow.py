"""Fix cycle 01: counter initial offset / adjustment / reset-total through the real options flow."""

import pytest
from homeassistant.data_entry_flow import FlowResultType

from custom_components.quido_spinel.const import DOMAIN
from tests.ha.conftest import make_state
from tests.ha.harness import make_entry, setup_entry
from tests.ha.test_entities import eid
from tests.tcp_simulator import QuidoSim

FP = "0254-4242"
OPTS = {"inputs": {"3": {"profile": "counter", "unit_kind": "energy", "coefficient": 1000.0, "max_rate_hz": 5000, "sensors": ["total", "converted"]},
                   "1": {"profile": "binary"}}}


async def open_action(hass, entry, channel="3"):
    r = await hass.config_entries.options.async_init(entry.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": "counter_action_pick"})
    assert r["step_id"] == "counter_action_pick"
    return await hass.config_entries.options.async_configure(r["flow_id"], {"channel": channel})


async def test_offset_adjust_and_reset_through_the_ui_with_confirmation_and_no_hardware_write(hass):
    st = make_state()
    st.counters[2] = 400
    sim = await QuidoSim(st).start()
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), OPTS)
        assert await setup_entry(hass, entry)
        energy = eid(hass, "sensor", "input", 3, "energy")
        r = await open_action(hass, entry)
        assert r["step_id"] == "counter_action"
        # confirmation is mandatory
        bad = await hass.config_entries.options.async_configure(r["flow_id"], {"action": "initial_offset", "value": 100.0, "confirm": False})
        assert bad["type"] is FlowResultType.FORM and bad["errors"] == {"confirm": "confirm_required"}
        assert float(hass.states.get(energy).state) == 0
        ok = await hass.config_entries.options.async_configure(r["flow_id"], {"action": "initial_offset", "value": 100.0, "confirm": True})
        assert ok["type"] is FlowResultType.ABORT and ok["reason"] == "counter_action_done"
        assert float(hass.states.get(energy).state) == pytest.approx(100.0)
        # a second initial offset is refused (applied once only)
        r = await open_action(hass, entry)
        again = await hass.config_entries.options.async_configure(r["flow_id"], {"action": "initial_offset", "value": 5.0, "confirm": True})
        assert again["errors"] == {"base": "offset_already_applied"}
        adj = await hass.config_entries.options.async_configure(r["flow_id"], {"action": "adjust", "value": 250.5, "confirm": True})
        assert adj["reason"] == "counter_action_done" and float(hass.states.get(energy).state) == pytest.approx(250.5)
        r = await open_action(hass, entry)
        rst = await hass.config_entries.options.async_configure(r["flow_id"], {"action": "reset_total", "confirm": True})
        assert rst["reason"] == "counter_action_done"
        assert float(hass.states.get(energy).state) == 0 and hass.states.get(eid(hass, "sensor", "input", 3, "total")).state == "0"
        assert sim.writes == [] and not {0x6A, 0x61} & {x[0] for x in sim.requests}
        ledger = entry.runtime_data.storage.doc.meters[3]
        assert ledger["resets"] == 1 and ledger["manual_adjustments"] == 1 and ledger["offset_applied"] and ledger["raw_checkpoint"] == 400
        attrs = hass.states.get(energy).attributes
        assert attrs["manual_adjustments"] == 1 and attrs["resets"] == 1
    finally:
        await sim.stop()


async def test_invalid_values_and_non_counter_inputs_are_refused_in_the_flow(hass, sim):
    entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), OPTS)
    assert await setup_entry(hass, entry)
    r = await open_action(hass, entry)
    from homeassistant.data_entry_flow import InvalidData

    with pytest.raises(InvalidData):
        await hass.config_entries.options.async_configure(r["flow_id"], {"action": "adjust", "value": -5.0, "confirm": True})
    missing = await hass.config_entries.options.async_configure(r["flow_id"], {"action": "adjust", "confirm": True})
    assert missing["errors"] == {"value": "invalid_value"}
    # the picker offers only counter-profile inputs
    r2 = await hass.config_entries.options.async_init(entry.entry_id)
    r2 = await hass.config_entries.options.async_configure(r2["flow_id"], {"next_step_id": "counter_action_pick"})
    opts = [o["value"] for o in r2["data_schema"].schema["channel"].config["options"]]
    assert opts == ["3"]


async def test_a_storage_failure_changes_nothing_and_repeating_the_confirmation_applies_once(hass):
    sim = await QuidoSim(make_state()).start()
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), OPTS)
        assert await setup_entry(hass, entry)
        store_backend = entry.runtime_data.storage._backend
        real = store_backend.async_save
        calls = {"n": 0}

        async def failing(data):
            calls["n"] += 1
            raise OSError("disk")

        store_backend.async_save = failing
        r = await open_action(hass, entry)
        failed = await hass.config_entries.options.async_configure(r["flow_id"], {"action": "adjust", "value": 9.0, "confirm": True})
        assert failed["errors"] == {"base": "store_failed"}
        assert float(hass.states.get(eid(hass, "sensor", "input", 3, "energy")).state) == 0
        store_backend.async_save = real
        done = await hass.config_entries.options.async_configure(r["flow_id"], {"action": "adjust", "value": 9.0, "confirm": True})
        assert done["reason"] == "counter_action_done"
        assert entry.runtime_data.storage.doc.meters[3]["manual_adjustments"] == 1
        assert float(hass.states.get(eid(hass, "sensor", "input", 3, "energy")).state) == 9.0
    finally:
        await sim.stop()
