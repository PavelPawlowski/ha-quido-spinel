"""A10/A11/A18 slice 16: config flow (read-only probe), reconfigure, options validation."""

import pytest
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType

from custom_components.quido_spinel.const import DOMAIN
from tests.ha.conftest import make_state
from tests.ha.harness import make_entry, setup_entry
from tests.tcp_simulator import QuidoSim

FP = "0254-4242"


def _valid_port_rejects(value):
    from custom_components.quido_spinel.config_flow import _valid_port

    try:
        _valid_port(value)
    except ValueError:
        return True
    return False


async def start_user(hass):
    return await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})


async def test_user_flow_probes_read_only_confirms_and_creates_the_entry(hass, sim):
    r = await start_user(hass)
    assert r["type"] is FlowResultType.FORM and r["step_id"] == "user"
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"host": "127.0.0.1", "port": sim.port})
    assert r["type"] is FlowResultType.FORM and r["step_id"] == "confirm"
    assert r["description_placeholders"]["inputs"] == "8" and r["description_placeholders"]["outputs"] == "8"
    assert sim.writes == []  # nothing but reads so far
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    assert r["data"]["fingerprint"] == FP and r["data"]["counts"] == [8, 8, 0] and r["data"]["address"] == 0x31
    assert r["result"].unique_id == FP
    await hass.async_block_till_done(wait_background_tasks=True)
    assert sim.writes == []
    assert {inst for inst, _, _ in sim.requests} <= {0x31, 0x30, 0x11, 0x16, 0xF3, 0xFA, 0xF1, 0x60, 0x6B, 0x58, 0x51, 0x1D, 0x3B, 0x3A, 0x33}


async def test_user_flow_errors_are_mapped_and_recoverable(hass, sim):
    r = await start_user(hass)
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"host": "127.0.0.1", "port": 9})
    assert r["errors"] == {"base": "cannot_connect"}
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"host": "", "port": 100})
    assert r["errors"] == {"base": "invalid_input"}
    from homeassistant.data_entry_flow import InvalidData

    with pytest.raises(InvalidData):  # the selector bound refuses an impossible port before the flow code
        await hass.config_entries.flow.async_configure(r["flow_id"], {"host": "127.0.0.1", "port": 70000})
    assert _valid_port_rejects(70000) and _valid_port_rejects(0) and _valid_port_rejects(80.5) and not _valid_port_rejects(10001.0)
    sim.state.unsupported = {0xFA}
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"host": "127.0.0.1", "port": sim.port})
    assert r["errors"] == {"base": "unsupported_device"}
    sim.state.unsupported = set()
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"host": "127.0.0.1", "port": sim.port})
    assert r["step_id"] == "confirm"


async def test_the_same_physical_unit_is_never_added_twice(hass, sim):
    entry = make_entry(FP, "127.0.0.2", 1234, (8, 8, 0))
    entry.add_to_hass(hass) if hasattr(entry, "add_to_hass") else await hass.config_entries.async_add(entry)
    r = await start_user(hass)
    r = await hass.config_entries.flow.async_configure(r["flow_id"], {"host": "127.0.0.1", "port": sim.port})
    assert r["type"] is FlowResultType.ABORT and r["reason"] == "already_configured"
    assert entry.data["host"] == "127.0.0.1" and entry.data["port"] == sim.port  # connection details refreshed


async def test_reconfigure_requires_the_same_physical_unit(hass, sim):
    entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0))
    assert await setup_entry(hass, entry)
    other_state = make_state()
    other_state.item = 1
    other = await QuidoSim(other_state).start()
    try:
        r = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_RECONFIGURE, "entry_id": entry.entry_id}
        )
        assert r["step_id"] == "reconfigure"
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"host": "127.0.0.1", "port": other.port})
        assert r["errors"] == {"base": "different_device"}
        assert entry.data["port"] == sim.port
        r = await hass.config_entries.flow.async_configure(r["flow_id"], {"host": "127.0.0.1", "port": sim.port})
        assert r["type"] is FlowResultType.ABORT and r["reason"] == "reconfigure_successful"
    finally:
        await other.stop()


# ------------------------------------------------------------------ options


async def options_for(hass, sim, options=None):
    entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), options)
    assert await setup_entry(hass, entry)
    r = await hass.config_entries.options.async_init(entry.entry_id)
    assert r["type"] is FlowResultType.MENU
    return entry, r


async def nav(hass, r, step, data=None):
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": step})
    return r


@pytest.mark.parametrize("value,ok", [(5, True), (30, True), (300, True), (4, False), (301, False), (30.5, False), (0, False), (-5, False)])
async def test_poll_interval_is_5_to_300_whole_seconds(hass, sim, value, ok):
    entry, r = await options_for(hass, sim)
    r = await nav(hass, r, "general")
    try:
        r = await hass.config_entries.options.async_configure(r["flow_id"], {"poll_interval": value})
    except Exception:
        assert not ok  # the voluptuous range check of the selector may reject first
        return
    if ok:
        assert r["type"] is FlowResultType.CREATE_ENTRY and r["data"]["poll_interval"] == int(value)
    else:
        assert r["type"] is FlowResultType.FORM and r["errors"]


@pytest.mark.parametrize(
    "n,t,gap,bad",
    [
        (4, 250, 100, None),
        (1, 100, 100, None),
        (10, 10000, 1000, None),
        (11, 250, 100, "max_clicks"),
        (4.5, 250, 100, "max_clicks"),
        (4, 255, 100, "hold_ms"),
        (4, 40, 100, "hold_ms"),
        (4, 50, 100, "hold_ms"),  # a NEW hold below 100 is refused (retained stored 50..90 are in test_hold_select_ha.py)
        (4, 90, 100, "hold_ms"),
        (4, 250, 55, "gap_ms"),
        (4, 250, 40, "gap_ms"),
        (4, 250, 50, "gap_ms"),  # a NEW value below 100 is refused (retained stored 50..90 are tested separately)
        (4, 250, 90, "gap_ms"),
        (4, 250, 1010, "gap_ms"),
    ],
)
async def test_gesture_options_are_strict_and_never_rounded(hass, sim, n, t, gap, bad):
    entry, r = await options_for(hass, sim)
    r = await nav(hass, r, "input_pick")
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"channel": "2"})
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"profile": "gestures", "invert": False})
    assert r["step_id"] == "input_gestures"
    try:
        r = await hass.config_entries.options.async_configure(r["flow_id"], {"max_clicks": n, "hold_ms": t, "gap_ms": gap})
    except Exception:
        assert bad  # selector bounds may reject first
        return
    if bad is None:
        assert r["type"] is FlowResultType.CREATE_ENTRY
        saved = r["data"]["inputs"]["2"]
        assert (saved["profile"], saved["max_clicks"], saved["hold_ms"], saved["gap_ms"]) == ("gestures", n, t, gap)
    else:
        assert r["type"] is FlowResultType.FORM and set(r["errors"]) == {bad}


async def test_binary_profile_offers_none_plus_every_current_device_class(hass, sim):
    from homeassistant.components.binary_sensor import BinarySensorDeviceClass

    entry, r = await options_for(hass, sim)
    r = await nav(hass, r, "input_pick")
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"channel": "1"})
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"profile": "binary", "invert": True})
    schema = r["data_schema"].schema
    sel = next(v for k, v in schema.items() if k == "device_class")
    assert list(sel.config["options"]) == ["none"] + [c.value for c in BinarySensorDeviceClass]
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"device_class": "moisture"})
    assert r["data"]["inputs"]["1"] == {"profile": "binary", "invert": True, "device_class": "moisture"}


async def test_counter_options_validate_and_require_confirmation_for_metrology_changes(hass, sim):
    opts = {"inputs": {"3": {"profile": "counter", "unit_kind": "energy", "coefficient": 1000.0}}}
    entry, r = await options_for(hass, sim, opts)
    r = await nav(hass, r, "input_pick")
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"channel": "3"})
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"profile": "counter", "invert": False})
    base = {"sensors": ["total", "converted"], "unit_kind": "energy", "coefficient": 500.0, "max_rate_hz": 50.0}
    r2 = await hass.config_entries.options.async_configure(r["flow_id"], dict(base))
    assert r2["type"] is FlowResultType.FORM and r2["errors"] == {"confirm_metrology_change": "confirm_required"}
    from homeassistant.data_entry_flow import InvalidData

    with pytest.raises(InvalidData):  # the selector bound rejects before our own validation
        await hass.config_entries.options.async_configure(r["flow_id"], {**base, "coefficient": -1, "confirm_metrology_change": True})
    r4 = await hass.config_entries.options.async_configure(r["flow_id"], {**base, "confirm_metrology_change": True})
    assert r4["type"] is FlowResultType.CREATE_ENTRY and r4["data"]["inputs"]["3"]["coefficient"] == 500.0


async def test_counter_profile_is_refused_beyond_the_first_60_inputs(hass):
    st = make_state(n_in=100, n_out=3)
    sim = await QuidoSim(st).start()
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (100, 3, 0))
        assert await setup_entry(hass, entry)
        r = await hass.config_entries.options.async_init(entry.entry_id)
        r = await nav(hass, r, "input_pick")
        r = await hass.config_entries.options.async_configure(r["flow_id"], {"channel": "61"})
        r = await hass.config_entries.options.async_configure(r["flow_id"], {"profile": "counter", "invert": False})
        assert r["type"] is FlowResultType.ABORT and r["reason"] == "counter_unsupported_channel"
    finally:
        await sim.stop()


async def test_output_options_pulse_length_authority_and_type_change_rules(hass, sim):
    entry, r = await options_for(hass, sim, {"outputs": {"2": {"type": "button", "pulse_s": 1.0}}})
    r = await nav(hass, r, "output_pick")
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"channel": "2"})
    bad = await hass.config_entries.options.async_configure(r["flow_id"], {"type": "button", "authority": "ha", "pulse_s": 0.7})
    assert bad["errors"] == {"pulse_s": "invalid_pulse_s"}
    ok = await hass.config_entries.options.async_configure(r["flow_id"], {"type": "button", "authority": "ha", "pulse_s": 127.5})
    assert ok["type"] is FlowResultType.CREATE_ENTRY and ok["data"]["outputs"]["2"]["pulse_s"] == 127.5
    await hass.async_block_till_done(wait_background_tasks=True)
    assert sim.writes == []


async def test_type_change_during_an_unresolved_pulse_is_refused_in_the_flow(hass, sim):
    from tests.ha.test_entities import eid

    entry, r = await options_for(hass, sim, {"outputs": {"2": {"type": "button"}}})
    await hass.services.async_call("button", "press", {"entity_id": eid(hass, "button", "output", 2, "control")}, blocking=True)
    r = await nav(hass, r, "output_pick")
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"channel": "2"})
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"type": "switch", "authority": "ha", "pulse_s": 0.5})
    assert r["type"] is FlowResultType.FORM and r["errors"] == {"base": "output_change_guard"}
    assert len(sim.writes) == 1  # only the pulse itself, no OFF


async def test_changing_authority_to_device_invalidates_the_stored_target_without_io(hass, sim):
    from tests.ha.test_entities import eid

    entry, r = await options_for(hass, sim)
    await hass.services.async_call("switch", "turn_on", {"entity_id": eid(hass, "switch", "output", 1, "control")}, blocking=True)
    n = len(sim.requests)
    r = await nav(hass, r, "output_pick")
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"channel": "1"})
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"type": "switch", "authority": "device", "pulse_s": 0.5})
    assert r["type"] is FlowResultType.CREATE_ENTRY
    rec = entry.runtime_data.storage.doc.outputs[1]
    assert rec.authority == "device" and rec.desired is None
    assert len(sim.writes) == 1


async def test_output_options_pulse_mode_is_saved_per_output_defaults_to_wait_and_sends_nothing(hass, sim):
    entry, r = await options_for(hass, sim, {"outputs": {"2": {"type": "button", "pulse_s": 1.0}}})
    r = await nav(hass, r, "output_pick")
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"channel": "2"})
    assert r["data_schema"]({"type": "button", "authority": "ha"})["pulse_mode"] == "wait"
    ok = await hass.config_entries.options.async_configure(
        r["flow_id"], {"type": "button", "authority": "ha", "pulse_s": 1.0, "pulse_mode": "restart"}
    )
    assert ok["type"] is FlowResultType.CREATE_ENTRY and ok["data"]["outputs"]["2"]["pulse_mode"] == "restart"
    await hass.async_block_till_done(wait_background_tasks=True)
    assert sim.writes == []  # saving options never pulses
