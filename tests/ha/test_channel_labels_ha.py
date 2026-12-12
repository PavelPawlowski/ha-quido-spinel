"""Options flow channel pickers: number + the CURRENT name of the HA sub-device (user name > HA name > fallback)."""

from homeassistant.helpers import device_registry as dr

from tests.ha.conftest import make_state
from tests.ha.harness import make_entry, setup_entry
from tests.ha.test_entities import FP, child
from tests.tcp_simulator import QuidoSim


async def labels(hass, entry, step):
    r = await hass.config_entries.options.async_init(entry.entry_id)
    r = await hass.config_entries.options.async_configure(r["flow_id"], {"next_step_id": step})
    assert r["type"].value == "form", r
    opts = r["data_schema"].schema["channel"].config["options"]
    return {o["value"]: o["label"] for o in opts}, r


async def test_picker_shows_number_and_current_user_name_of_the_child_device_each_time_it_opens(hass):
    st = make_state(30, 3)
    sim = await QuidoSim(st).start()
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (30, 3, 0), {"inputs": {"2": {"profile": "gestures"}}})
        assert await setup_entry(hass, entry)
        reg = dr.async_get(hass)
        reg.async_update_child_device(child(hass, entry, "input", 2).id, name_by_user="Hall switch")
        reg.async_update_child_device(child(hass, entry, "output", 3).id, name_by_user="Pump")
        inputs, _ = await labels(hass, entry, "input_pick")
        assert inputs["2"] == "2 — Hall switch" and len(inputs) == 30 and list(inputs)[:3] == ["1", "2", "3"]
        assert inputs["12"].startswith("12")  # other channels keep their own number, no mix-up
        outputs, _ = await labels(hass, entry, "output_pick")
        assert outputs["3"] == "3 — Pump" and set(outputs) == {"1", "2", "3"}
        reg.async_update_child_device(child(hass, entry, "input", 2).id, name_by_user="Renamed")  # current rename on every open
        inputs, _ = await labels(hass, entry, "input_pick")
        assert inputs["2"] == "2 — Renamed"
    finally:
        await sim.stop()


async def test_picker_falls_back_to_the_device_name_without_a_user_name_and_works_when_runtime_is_offline(hass):
    st = make_state(30, 3)
    sim = await QuidoSim(st).start()
    try:
        entry = make_entry(FP, "127.0.0.1", sim.port, (30, 3, 0), {})
        assert await setup_entry(hass, entry)
        dev = child(hass, entry, "input", 5)
        expected_name = dev.name_by_user or dev.name
        await hass.config_entries.async_unload(entry.entry_id)
        inputs, _ = await labels(hass, entry, "input_pick")
        assert inputs["5"] == (f"5 — {expected_name}" if expected_name else "5")
        assert len(inputs) == 30
    finally:
        await sim.stop()
