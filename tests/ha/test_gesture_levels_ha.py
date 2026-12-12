"""Shared N in real Home Assistant: event types, device triggers, options storage and EN/CS wording."""

import asyncio
import json
import pathlib

import pytest
from homeassistant.components.device_automation import DeviceAutomationType, async_get_device_automations
from homeassistant.components.device_automation.exceptions import InvalidDeviceAutomationConfig
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.quido_spinel import device_trigger as dt
from custom_components.quido_spinel.const import DOMAIN
from tests.ha.harness import make_entry, setup_entry, wait_for
from tests.ha.test_entities import child, eid

FP = "0254-4242"


async def load(hass, sim, n):
    opts = None if n is None else {"inputs": {"2": {"profile": "gestures", "max_clicks": n}}}
    if n is None:
        opts = {"inputs": {"2": {"profile": "gestures"}}}  # legacy: no key stored
    entry = make_entry(FP, "127.0.0.1", sim.port, (8, 8, 0), opts)
    assert await setup_entry(hass, entry)
    return entry


@pytest.mark.parametrize("n", [1, 4, 10])
async def test_event_types_and_device_triggers_list_exactly_1_to_n(hass, sim, n):
    entry = await load(hass, sim, n)
    st = hass.states.get(eid(hass, "event", "input", 2, "gestures"))
    types = st.attributes["event_types"]
    assert [t for t in types if t.startswith("hold_")] == [f"hold_{k}" for k in range(1, n + 1)]
    dev = child(hass, entry, "input", 2).id
    trig = await async_get_device_automations(hass, DeviceAutomationType.TRIGGER, [dev])
    mine = sorted(t["type"] for t in trig[dev] if t["domain"] == DOMAIN)
    assert mine == sorted(["press", "release"] + [f"click_{k}" for k in range(1, n + 1)] + [f"hold_{k}" for k in range(1, n + 1)])


async def test_legacy_options_without_the_key_default_to_n4_for_clicks_and_holds(hass, sim):
    entry = await load(hass, sim, None)
    types = hass.states.get(eid(hass, "event", "input", 2, "gestures")).attributes["event_types"]
    assert [t for t in types if t.startswith("hold_")] == [f"hold_{k}" for k in range(1, 5)]
    assert "max_clicks" not in entry.options["inputs"]["2"]  # nothing migrated or rewritten


async def test_a_stored_n_is_kept_as_is_and_identity_is_unchanged(hass, sim):
    entry = await load(hass, sim, 7)
    assert entry.options["inputs"]["2"]["max_clicks"] == 7
    assert child(hass, entry, "input", 2).name == "Input 2"


async def test_reducing_n_makes_higher_triggers_invalid_not_remapped_and_cancels_the_gesture(hass, sim):
    entry = await load(hass, sim, 10)
    dev = child(hass, entry, "input", 2).id
    rt = entry.runtime_data.runtime
    await sim.notify_single(2, True)
    await wait_for(lambda: rt._engines[2].state == "pressed")
    cfg = {"platform": "device", "domain": DOMAIN, "device_id": dev, "type": "hold_8"}
    await dt.async_validate_trigger_config(hass, cfg)
    hass.config_entries.async_update_entry(entry, options={"inputs": {"2": {"profile": "gestures", "max_clicks": 3}}})
    await hass.async_block_till_done(wait_background_tasks=True)
    for bad in ("hold_8", "hold_4", "click_5"):
        with pytest.raises(InvalidDeviceAutomationConfig):
            await dt.async_validate_trigger_config(hass, {**cfg, "type": bad})
    await dt.async_validate_trigger_config(hass, {**cfg, "type": "hold_3"})
    assert child(hass, entry, "input", 2).id == dev
    # the reload re-armed from the snapshot: the held contact (released at the device) never replays holds
    types = hass.states.get(eid(hass, "event", "input", 2, "gestures")).attributes["event_types"]
    assert "hold_4" not in types and "hold_3" in types


async def test_hold_n_plus_one_never_reaches_the_event_entity(hass, sim):
    entry = await load(hass, sim, 2)
    fired = []
    hass.bus.async_listen("state_changed", lambda ev: fired.append(ev.data["new_state"].attributes.get("event_type")) if ev.data.get("entity_id") == eid(hass, "event", "input", 2, "gestures") and ev.data.get("new_state") else None)
    await sim.notify_single(2, True)
    await wait_for(lambda: "hold_2" in fired, 3.0)
    await asyncio.sleep(0.4)
    assert "hold_3" not in fired and fired.count("hold_1") == 1 and fired.count("hold_2") == 1


def test_options_label_is_number_of_levels_in_english_and_czech_with_truthful_help():
    base = pathlib.Path(__file__).resolve().parents[2] / "custom_components" / "quido_spinel" / "translations"
    en = json.loads((base / "en.json").read_text(encoding="utf-8"))["options"]["step"]["input_gestures"]
    cs = json.loads((base / "cs.json").read_text(encoding="utf-8"))["options"]["step"]["input_gestures"]
    assert en["data"]["max_clicks"] == "Number of levels" and cs["data"]["max_clicks"] == "Počet úrovní"
    assert "hold" in en["data_description"]["max_clicks"].lower() and "click" in en["data_description"]["max_clicks"].lower()
    assert "držení" in cs["data_description"]["max_clicks"] and "klik" in cs["data_description"]["max_clicks"]
    assert set(en["data"]) == {"max_clicks", "hold_ms", "gap_ms", "gesture_format"}  # one format selector, no second hold-level selector
