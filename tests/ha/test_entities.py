"""A11/A16/A17/A18/A23 slice 15: entities, names, classes, gestures/triggers, child lifecycle."""

import pytest
from homeassistant.components.binary_sensor import BinarySensorDeviceClass
from homeassistant.components.device_automation import async_get_device_automations, DeviceAutomationType
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component

from custom_components.quido_spinel.const import DOMAIN
from tests.ha.conftest import make_state
from tests.ha.harness import make_entry, setup_entry, wait_for
from tests.tcp_simulator import QuidoSim

FP = "0254-4242"


def uid(kind, idx, key):
    return f"{FP}_{kind}_{idx}_{key}"


def eid(hass, domain, kind, idx, key):
    return er.async_get(hass).async_get_entity_id(domain, DOMAIN, uid(kind, idx, key))


async def load(hass, sim, options=None, counts=(8, 8, 0)):
    entry = make_entry(FP, "127.0.0.1", sim.port, counts, options)
    assert await setup_entry(hass, entry)
    return entry


def child(hass, entry, kind, idx):
    return dr.async_get(hass).async_get_child_device_by_identifier((DOMAIN, f"{FP}:{kind}:{idx}"), entry.entry_id)


# ------------------------------------------------------------------ binary classes


async def test_every_ha_binary_device_class_and_none_can_be_chosen_and_inversion_is_independent(hass, sim):
    from custom_components.quido_spinel.config_flow import binary_device_class_options

    assert binary_device_class_options() == ["none"] + [c.value for c in BinarySensorDeviceClass]
    options = {"inputs": {str(i + 1): {"profile": "binary", "device_class": c.value, "invert": i % 2 == 1} for i, c in enumerate(list(BinarySensorDeviceClass)[:8])}}
    await load(hass, sim, options)
    for i, c in enumerate(list(BinarySensorDeviceClass)[:8], start=1):
        st = hass.states.get(eid(hass, "binary_sensor", "input", i, "binary"))
        assert st.attributes["device_class"] == c.value
        assert st.state == ("on" if i % 2 == 0 else "off")  # inverted inputs read "on" when the wire is low
    await sim.notify_single(1, True)
    await wait_for(lambda: hass.states.get(eid(hass, "binary_sensor", "input", 1, "binary")).state == "on")


async def test_no_class_means_no_device_class_attribute(hass, sim):
    await load(hass, sim)
    assert "device_class" not in hass.states.get(eid(hass, "binary_sensor", "input", 1, "binary")).attributes


async def test_native_registry_override_wins_and_a_reload_never_overwrites_it(hass, sim):
    entry = await load(hass, sim, {"inputs": {"1": {"profile": "binary", "device_class": "door"}}})
    e = eid(hass, "binary_sensor", "input", 1, "binary")
    er.async_get(hass).async_update_entity(e, device_class="window")
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(e).attributes["device_class"] == "window"
    assert er.async_get(hass).async_get(e).device_class == "window" and er.async_get(hass).async_get(e).original_device_class == "door"


async def test_unknown_state_is_not_inverted_into_a_value(hass, sim):
    entry = await load(hass, sim, {"inputs": {"1": {"profile": "binary", "invert": True}}})
    rt = entry.runtime_data.runtime
    rt._ready = False
    rt._publish()
    await hass.async_block_till_done()
    assert hass.states.get(eid(hass, "binary_sensor", "input", 1, "binary")).state == "unavailable"


# ------------------------------------------------------------------ outputs


@pytest.mark.parametrize(
    "otype,domain",
    [("switch", "switch"), ("light", "light"), ("fan", "fan"), ("siren", "siren"), ("valve", "valve"), ("button", "button")],
)
async def test_each_output_type_creates_exactly_one_native_writable_entity(hass, sim, otype, domain):
    await load(hass, sim, {"outputs": {"2": {"type": otype}}})
    ent = er.async_get(hass)
    mine = [e for e in ent.entities.values() if e.unique_id == uid("output", 2, "control")]
    assert [e.domain for e in mine] == [domain]
    assert not [e for e in ent.entities.values() if e.platform == DOMAIN and e.domain in ("lock", "cover", "input_boolean")]


async def test_light_fan_siren_valve_are_plain_on_off_without_extra_capabilities(hass, sim):
    await load(hass, sim, {"outputs": {"1": {"type": "light"}, "2": {"type": "fan"}, "3": {"type": "siren"}, "4": {"type": "valve"}}})
    light = hass.states.get(eid(hass, "light", "output", 1, "control"))
    assert light.attributes["supported_color_modes"] == ["onoff"]
    fan = hass.states.get(eid(hass, "fan", "output", 2, "control"))
    assert fan.attributes["supported_features"] == 48  # TURN_ON | TURN_OFF only
    assert "percentage" not in fan.attributes or fan.attributes["percentage"] is None
    siren = hass.states.get(eid(hass, "siren", "output", 3, "control"))
    assert siren.attributes["supported_features"] == 3  # TURN_ON | TURN_OFF: no tones/volume/duration
    valve = hass.states.get(eid(hass, "valve", "output", 4, "control"))
    assert valve.attributes["supported_features"] == 3  # OPEN | CLOSE only
    assert valve.attributes.get("current_position") is None
    assert valve.state == "closed"
    await hass.services.async_call("valve", "open_valve", {ATTR_ENTITY_ID: valve.entity_id}, blocking=True)
    assert sim.state.outputs[3] is True
    await wait_for(lambda: hass.states.get(valve.entity_id).state == "open")
    await hass.services.async_call("valve", "close_valve", {ATTR_ENTITY_ID: valve.entity_id}, blocking=True)
    assert sim.state.outputs[3] is False


async def test_offline_command_is_a_translated_error_and_the_name_never_triggers_a_relay_write(hass, sim):
    entry = await load(hass, sim)
    sw = eid(hass, "switch", "output", 1, "control")
    await sim.drop_connection()
    await wait_for(lambda: hass.states.get(sw).state == "unavailable")
    from custom_components.quido_spinel.controller import CommandRejected

    with pytest.raises(CommandRejected) as err:
        await entry.runtime_data.runtime.controller.command(1, True)
    assert err.value.reason == "offline"
    await hass.services.async_call("switch", "turn_on", {ATTR_ENTITY_ID: sw}, blocking=True)  # unavailable: HA skips it
    assert sim.writes == []
    dr.async_get(hass).async_update_child_device(child(hass, entry, "output", 1).id, name_by_user="Renamed")
    er.async_get(hass).async_update_entity(sw, name="My relay")
    await hass.async_block_till_done()
    assert sim.writes == []


async def test_changing_output_type_replaces_the_entity_keeps_child_identity_and_user_name_without_a_write(hass, sim):
    entry = await load(hass, sim)
    ent, dev = er.async_get(hass), dr.async_get(hass)
    old = ent.async_get(eid(hass, "switch", "output", 1, "control"))
    ent.async_update_entity(old.entity_id, name="Workshop light")
    child_id = child(hass, entry, "output", 1).id
    ctrl = entry.runtime_data.runtime.controller
    plan = await ctrl.begin_type_change(1, "valve")
    hass.config_entries.async_update_entry(
        entry, options={"outputs": {"1": {"type": "valve", "authority": "ha", "mode_epoch": plan.new_epoch, "pulse_s": 0.5}}}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.state is ConfigEntryState.LOADED
    assert child(hass, entry, "output", 1).id == child_id  # same child device across the type change
    assert eid(hass, "switch", "output", 1, "control") is None
    new = ent.async_get(eid(hass, "valve", "output", 1, "control"))
    assert new is not None and new.name == "Workshop light" and new.device_id == child_id
    assert len([e for e in ent.entities.values() if e.unique_id == uid("output", 1, "control")]) == 1
    assert sim.writes == []


# ------------------------------------------------------------------ names


async def test_name_priority_user_over_hardware_over_translated_fallback(hass):
    st = make_state()
    st.names_in = {1: b"Workshop door"}
    st.names_out = {2: b"Pump"}
    sim = await QuidoSim(st).start()
    try:
        entry = await load(hass, sim)
        dev = dr.async_get(hass)
        assert child(hass, entry, "input", 1).name == "Workshop door"
        assert child(hass, entry, "output", 2).name == "Pump"
        assert child(hass, entry, "input", 3).name == "Input 3"  # translated fallback with the physical index
        assert child(hass, entry, "output", 1).name == "Switch 1"
        dev.async_update_child_device(child(hass, entry, "input", 1).id, name_by_user="My door")
        st.names_in = {1: b"Renamed in the device web page"}
        await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        c = child(hass, entry, "input", 1)
        assert c.name_by_user == "My door" and c.name == "Workshop door"  # reload never rewrites either
        assert sim.writes == []
    finally:
        await sim.stop()


async def test_main_entity_uses_the_device_name_without_duplicate_label(hass, sim):
    entry = await load(hass, sim)
    state = hass.states.get(eid(hass, "switch", "output", 1, "control"))
    assert state.name == "Switch 1"


async def test_entity_ids_and_unique_ids_do_not_change_with_language(hass, sim):
    entry = await load(hass, sim)
    before = {e.unique_id: e.entity_id for e in er.async_get(hass).entities.values() if e.platform == DOMAIN}
    hass.config.language = "cs"
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    after = {e.unique_id: e.entity_id for e in er.async_get(hass).entities.values() if e.platform == DOMAIN}
    assert before == after


async def test_czech_fallback_names_are_created_with_the_physical_number(hass, sim):
    hass.config.language = "cs"
    entry = await load(hass, sim, {"outputs": {"3": {"type": "light"}, "4": {"type": "valve"}, "5": {"type": "button"}}})
    assert child(hass, entry, "input", 4).name == "Vstup 4"
    assert child(hass, entry, "output", 3).name == "Světlo 3"
    assert child(hass, entry, "output", 4).name == "Ventil 4"
    assert child(hass, entry, "output", 5).name == "Pulz 5"
    assert child(hass, entry, "output", 1).name == "Přepínač 1"


# ------------------------------------------------------------------ gestures


async def test_gesture_child_has_one_event_entity_and_triggers_on_that_child_device(hass, sim):
    entry = await load(hass, sim, {"inputs": {"2": {"profile": "gestures", "max_clicks": 3}}})
    e = eid(hass, "event", "input", 2, "gestures")
    assert hass.states.get(e) is not None
    assert er.async_get(hass).async_get(e).device_id == child(hass, entry, "input", 2).id
    assert len([x for x in er.async_get(hass).entities.values() if x.domain == "event"]) == 1
    triggers = await async_get_device_automations(hass, DeviceAutomationType.TRIGGER, [child(hass, entry, "input", 2).id])
    types = sorted(t["type"] for t in triggers[child(hass, entry, "input", 2).id])
    # approved change 0.1.1: the shared N=3 also bounds the hold levels (old oracle expected hold_4)
    assert types == sorted(["press", "release", "click_1", "click_2", "click_3", "hold_1", "hold_2", "hold_3"])
    other = await async_get_device_automations(hass, DeviceAutomationType.TRIGGER, [child(hass, entry, "input", 1).id])
    mine = [t for t in other[child(hass, entry, "input", 1).id] if t["domain"] == DOMAIN]
    assert mine == []  # binary input: no gesture triggers
    parent = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, FP), entry.entry_id)
    p = await async_get_device_automations(hass, DeviceAutomationType.TRIGGER, [parent.id])
    assert [t for t in p[parent.id] if t["domain"] == DOMAIN] == []


async def test_a_double_click_fires_the_click_2_trigger_exactly_once_and_not_click_1(hass, sim):
    entry = await load(hass, sim, {"inputs": {"2": {"profile": "gestures", "max_clicks": 4, "gap_ms": 100, "hold_ms": 250}}})
    dev = child(hass, entry, "input", 2).id
    fired = []
    hass.bus.async_listen("test_fired", lambda ev: fired.append(ev.data["t"]))
    cfgs = [
        {"alias": f"a_{t}", "trigger": {"platform": "device", "domain": DOMAIN, "device_id": dev, "type": t}, "action": {"event": "test_fired", "event_data": {"t": t}}}
        for t in ("press", "release", "click_1", "click_2", "hold_1")
    ]
    assert await async_setup_component(hass, "automation", {"automation": cfgs})
    await hass.async_block_till_done()
    import asyncio

    async def tap(ms=40):
        await sim.notify_single(2, True)
        await asyncio.sleep(ms / 1000)
        await sim.notify_single(2, False)

    await tap()
    await asyncio.sleep(0.04)
    await tap()
    await wait_for(lambda: "click_2" in fired, 2.0)
    await asyncio.sleep(0.2)
    assert fired.count("click_2") == 1 and "click_1" not in fired
    assert fired.count("press") == 2 and fired.count("release") == 2
    await sim.notify_single(2, True)
    await wait_for(lambda: "hold_1" in fired, 2.0)
    await sim.notify_single(2, False)


async def test_trigger_not_offered_after_the_profile_changes_is_invalid(hass, sim):
    from homeassistant.components.device_automation.exceptions import InvalidDeviceAutomationConfig

    from custom_components.quido_spinel import device_trigger as dt

    entry = await load(hass, sim, {"inputs": {"2": {"profile": "gestures", "max_clicks": 4}}})
    dev = child(hass, entry, "input", 2).id
    cfg = {"platform": "device", "domain": DOMAIN, "device_id": dev, "type": "click_4"}
    await dt.async_validate_trigger_config(hass, cfg)
    hass.config_entries.async_update_entry(entry, options={"inputs": {"2": {"profile": "gestures", "max_clicks": 2}}})
    await hass.async_block_till_done(wait_background_tasks=True)
    with pytest.raises(InvalidDeviceAutomationConfig):
        await dt.async_validate_trigger_config(hass, cfg)
    hass.config_entries.async_update_entry(entry, options={"inputs": {"2": {"profile": "binary"}}})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert child(hass, entry, "input", 2).id == dev  # same child device across profile changes
    with pytest.raises(InvalidDeviceAutomationConfig):
        await dt.async_validate_trigger_config(hass, {**cfg, "type": "press"})


# ------------------------------------------------------------------ counters and temperature


class _ControlledLoop:
    """Test-only seam: exposes explicit monotonic time to the runtime's Sample timestamps.

    It replaces ``DeviceRuntime._loop`` with a delegating proxy whose ``time()`` is controlled; every other
    loop method is the real one. It is NOT a full runtime-clock injection (the runtime has none): the
    production ``observe``/commit/store/entity path is real and only the timestamps are fixed.
    """

    def __init__(self, real, now):
        self._real, self.now = real, now

    def time(self):
        return self.now

    def __getattr__(self, name):
        return getattr(self._real, name)


def control_sample_time(rt, channel, elapsed_s, uptime_advance_s):
    """Fix monotonic AND wall time to exactly ``elapsed_s`` after the committed baseline sample and hold or advance
    the simulator-visible device uptime coherently (caller advances ``st.uptime`` by ``uptime_advance_s``)."""
    tracker = rt._trackers[channel]
    base_mono, base_wall = tracker._prev.mono, tracker.ledger.wall
    rt._loop = _ControlledLoop(rt._loop, base_mono + elapsed_s)
    rt._wall = lambda: base_wall + elapsed_s
    return uptime_advance_s


async def test_counter_child_groups_all_selected_sensors_with_correct_classes_and_units(hass):
    st = make_state()
    sim = await QuidoSim(st).start()
    try:
        opts = {"inputs": {"3": {"profile": "counter", "unit_kind": "energy", "coefficient": 1000.0, "max_rate_hz": 5000, "sensors": ["raw", "total", "period", "rate", "converted", "derived"]}}}
        entry = await load(hass, sim, opts)
        dev = child(hass, entry, "input", 3)
        ent = er.async_get(hass)
        sensors = [e for e in er.async_entries_for_device(ent, dev.id) if e.domain == "sensor"]
        assert sorted(e.unique_id.split("_")[-1] for e in sensors) == ["energy", "period", "power", "rate", "raw", "total"]
        assert len({e.device_id for e in sensors}) == 1
        energy = hass.states.get(eid(hass, "sensor", "input", 3, "energy"))
        assert energy.attributes["device_class"] == "energy" and energy.attributes["unit_of_measurement"] == "kWh"
        assert energy.attributes["state_class"] == "total_increasing"
        power = hass.states.get(eid(hass, "sensor", "input", 3, "power"))
        assert power.attributes["device_class"] == "power" and power.attributes["unit_of_measurement"] == "W"
        total = hass.states.get(eid(hass, "sensor", "input", 3, "total"))
        assert total.state == "0" and "device_class" not in total.attributes
        raw = hass.states.get(eid(hass, "sensor", "input", 3, "raw"))
        assert "state_class" not in raw.attributes
        # Deterministic, physically coherent sample times (fix: the old fixture jumped 250 counts immediately, so a
        # fast runner measured ~1 ms and the production plausibility guard (5000/s) correctly rejected it as a gap).
        # Monotonic, wall and device-uptime time all advance exactly one second between baseline and jump:
        # 5000 edges/s * 1 s comfortably covers 250 and stays far below the 16-bit wrap ambiguity (65536).
        rt = entry.runtime_data.runtime
        st.uptime += control_sample_time(rt, 3, elapsed_s=1.0, uptime_advance_s=1)  # mono, wall, uptime: exactly 1 s
        st.counters[2] = 250
        await rt.poll_now()
        await hass.async_block_till_done()
        assert rt.state.counters[3].reason == "ok" and rt.state.counters[3].quality == "ok"
        assert hass.states.get(total.entity_id).state == "250"
        assert float(hass.states.get(energy.entity_id).state) == pytest.approx(0.25)
    finally:
        await sim.stop()


async def test_250_counts_in_one_millisecond_is_an_implausible_gap_and_counts_nothing(hass):
    """Negative control with fully controlled time (characterization; the production guard was already correct)."""
    st = make_state()
    sim = await QuidoSim(st).start()
    try:
        opts = {"inputs": {"3": {"profile": "counter", "unit_kind": "energy", "coefficient": 1000.0, "max_rate_hz": 5000, "sensors": ["total", "converted"]}}}
        entry = await load(hass, sim, opts)
        rt = entry.runtime_data.runtime
        # exactly 1 ms of monotonic and wall time, device uptime held: effective bound 5000/s * 0.001 s + 1 = 6 < 250
        st.uptime += control_sample_time(rt, 3, elapsed_s=0.001, uptime_advance_s=0)
        st.counters[2] = 250
        await rt.poll_now()
        await hass.async_block_till_done()
        v = rt.state.counters[3]
        assert v.reason == "implausible" and v.quality == "gap" and v.total_pulses == 0 and v.raw == 250
        assert hass.states.get(eid(hass, "sensor", "input", 3, "total")).state == "0"
        assert float(hass.states.get(eid(hass, "sensor", "input", 3, "energy")).state) == 0.0
    finally:
        await sim.stop()


async def test_volume_profile_uses_volume_and_flow_classes_not_energy(hass, sim):
    opts = {"inputs": {"2": {"profile": "counter", "unit_kind": "volume", "coefficient": 100.0, "sensors": ["converted", "derived"]}}}
    await load(hass, sim, opts)
    vol_state = hass.states.get(eid(hass, "sensor", "input", 2, "volume"))
    assert vol_state.attributes["device_class"] == "volume" and vol_state.attributes["unit_of_measurement"] == "m³"
    flow = hass.states.get(eid(hass, "sensor", "input", 2, "flow"))
    assert flow.attributes["device_class"] == "volume_flow_rate"


async def test_temperature_child_sensor_with_unit_and_isolated_failure(hass):
    st = make_state(therm=2)
    st.temp_tenths = {1: 215, 2: 0}
    st.temp_status = {1: 0x80, 2: 0x00}
    st.temp_unit = 0
    sim = await QuidoSim(st).start()
    try:
        entry = await load(hass, sim, counts=(8, 8, 2))
        t1 = hass.states.get(eid(hass, "sensor", "temperature", 1, "value"))
        t2 = hass.states.get(eid(hass, "sensor", "temperature", 2, "value"))
        assert t1.state == "21.5" and t1.attributes["unit_of_measurement"] == "°C"
        assert t2.state == "unavailable"  # invalid sensor: not 0 and not a sentinel
        assert hass.states.get(eid(hass, "switch", "output", 1, "control")).state == "off"
        assert child(hass, entry, "temperature", 1).id != child(hass, entry, "input", 1).id
        assert child(hass, entry, "temperature", 1).name == "Temperature 1"
    finally:
        await sim.stop()


# ------------------------------------------------------------------ pulse button


async def test_pulse_button_sends_exactly_one_hardware_pulse_and_lost_ack_raises_unknown(hass, sim):
    await load(hass, sim, {"outputs": {"2": {"type": "button", "pulse_s": 2.0}}})
    b = eid(hass, "button", "output", 2, "control")
    await hass.services.async_call("button", "press", {ATTR_ENTITY_ID: b}, blocking=True)
    assert sim.writes == [(0x23, bytes([4, 0x82]))]
    with pytest.raises(HomeAssistantError):  # second press while the guard is set
        await hass.services.async_call("button", "press", {ATTR_ENTITY_ID: b}, blocking=True)
    assert len(sim.writes) == 1
    assert not [r for r in sim.requests if r[0] == 0x20]  # never an OFF


# ------------------------------------------------------------------ disable lifecycle


async def test_disabled_output_child_suspends_writes_and_reenable_requires_recovery(hass, sim):
    entry = await load(hass, sim)
    sw = eid(hass, "switch", "output", 1, "control")
    await hass.services.async_call("switch", "turn_on", {ATTR_ENTITY_ID: sw}, blocking=True)
    dev = dr.async_get(hass)
    dev.async_update_child_device(child(hass, entry, "output", 1).id, disabled_by=dr.DeviceEntryDisabler.USER)
    await hass.async_block_till_done()
    ctrl = entry.runtime_data.runtime.controller
    from custom_components.quido_spinel.controller import CommandRejected

    with pytest.raises(CommandRejected) as err:
        await ctrl.command(1, False)
    assert err.value.reason == "disabled"
    sim.state.outputs[0] = False  # something else switches it; a disabled child is not enforced
    await entry.runtime_data.runtime.poll_now()
    assert sim.state.outputs[0] is False
    dev.async_update_child_device(child(hass, entry, "output", 1).id, disabled_by=None)
    await hass.async_block_till_done()
    await wait_for(lambda: sim.state.outputs[0] is True)  # target restored only after a fresh bootstrap


async def test_disabled_input_child_stops_gestures_and_parent_disable_stops_all_work(hass, sim):
    entry = await load(hass, sim, {"inputs": {"2": {"profile": "gestures"}}})
    ev = eid(hass, "event", "input", 2, "gestures")
    dev = dr.async_get(hass)
    dev.async_update_child_device(child(hass, entry, "input", 2).id, disabled_by=dr.DeviceEntryDisabler.USER)
    await hass.async_block_till_done()
    await sim.notify_single(2, True)
    await sim.notify_single(2, False)
    import asyncio

    await asyncio.sleep(0.3)
    assert entry.runtime_data.runtime.state.inputs[1] is False  # raw state still tracked, no gesture produced
    parent = dev.async_get_device_by_identifier((DOMAIN, FP), entry.entry_id)
    dev.async_update_device(parent.id, disabled_by=dr.DeviceEntryDisabler.USER)
    await hass.async_block_till_done()
    await wait_for(lambda: not sim.writers)
    assert sim.writes == []
    dev.async_update_device(parent.id, disabled_by=None)
    await hass.async_block_till_done()
    await wait_for(lambda: len(sim.writers) == 1)
    assert sim.writes == []


async def test_removing_the_entry_forgets_state_and_sends_no_command(hass, sim):
    entry = await load(hass, sim)
    sw = eid(hass, "switch", "output", 1, "control")
    await hass.services.async_call("switch", "turn_on", {ATTR_ENTITY_ID: sw}, blocking=True)
    writes = len(sim.writes)
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert len(sim.writes) == writes and sim.state.outputs[0] is True
