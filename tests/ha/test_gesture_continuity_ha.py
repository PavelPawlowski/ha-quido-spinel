"""Continuity loss must not leave a stale 'held' behind on the HA event entity (real HA 2026.12.0 native condition).

No synthetic long_press_end / release / press_end / click is ever emitted to clear it: the previously exposed open
event is forgotten (entity state 'unknown', no event_type) exactly like a fresh entity.  Controlled gesture clock;
restart is modelled with the real RestoreEntity machinery and controlled timestamps.
"""

import asyncio
from datetime import timedelta

import pytest
from homeassistant.helpers import restore_state as rs
from homeassistant.util import dt as dt_util

from tests.ha.gesture_env import Recorder, advance, edge, gclock  # noqa: F401
from tests.ha.test_entities import child, eid, load
from tests.ha.test_gesture_format_ha import HA_N3, N3, _automations, _dev_cfg, _native_cfg, _tap

COND = {"triggers": [{"trigger": "event", "event_type": "qa_check"}], "actions": [{"event": "native_fired", "event_data": {"n": "cond"}}]}


def _cond(ent):
    return {"alias": "cond", **COND, "conditions": [{"condition": "button.is_being_held", "target": {"entity_id": ent}}]}


async def _held_now(hass, fired) -> bool:
    before = len(fired["cond"])
    hass.bus.async_fire("qa_check")
    await hass.async_block_till_done()
    return len(fired["cond"]) > before


async def test_installed_ha_event_entity_still_has_the_private_last_event_slots_we_reset():
    from homeassistant.components.event import EventEntity

    for name in ("triggered", "type", "attributes"):
        assert hasattr(EventEntity, f"_EventEntity__last_event_{name}"), name  # fails loudly if HA renames them


async def test_after_group_failure_and_recovery_with_the_input_still_on_no_native_hold_remains(hass, sim, gclock):
    entry = await load(hass, sim, HA_N3)
    rt = entry.runtime_data.runtime
    ent = eid(hass, "event", "input", 2, "gestures")
    dev = child(hass, entry, "input", 2).id
    rec = Recorder(hass, ent)
    fired = await _automations(hass, [_dev_cfg(dev, x, x) for x in ("hold_2", "release", "click_1")] + [_native_cfg(ent, "held", {"interval": {"seconds": 0.1}}, "native"), _cond(ent)])
    await edge(hass, sim, 2, True)
    await advance(hass, gclock, 250)
    assert rec.types == ["press_start", "long_press_start"] and await _held_now(hass, fired)
    rt._group_fail("inputs")
    rt._publish()
    await hass.async_block_till_done()
    assert hass.states.get(ent).state == "unavailable" and not await _held_now(hass, fired)
    await rt._poll_inputs(rt._seq)  # recovers while the contact is still physically ON: engine stays unarmed
    await hass.async_block_till_done()
    st = hass.states.get(ent)
    assert st.state == "unknown" and st.attributes["event_type"] is None  # stale held history is gone
    assert not await _held_now(hass, fired)
    await advance(hass, gclock, 2000)
    await asyncio.sleep(0.25)  # bounded real observation: the native repeat stays stopped
    await hass.async_block_till_done()
    assert len(fired["native"]) == 1 and fired["hold_2"] == [] and fired["release"] == [] and fired["click_1"] == []
    assert rec.types == ["press_start", "long_press_start"]  # nothing synthetic was emitted to clear the state
    # physical release, fresh released snapshot, then a legitimate new hold works again
    await sim.notify_single(2, False)
    await rt._poll_inputs(rt._seq)
    await hass.async_block_till_done()
    await edge(hass, sim, 2, True)
    await advance(hass, gclock, 250)
    assert rec.types[-2:] == ["press_start", "long_press_start"] and await _held_now(hass, fired)
    assert sim.writes == []


async def test_the_other_input_keeps_its_open_event_when_one_input_is_cancelled_alone(hass, sim, gclock):
    opts = {"inputs": {str(c): {**N3["inputs"]["2"], "gesture_format": "home_assistant"} for c in (2, 3)}}
    await load(hass, sim, opts)
    e2, e3 = eid(hass, "event", "input", 2, "gestures"), eid(hass, "event", "input", 3, "gestures")
    await sim.notify_single(2, True)
    await sim.notify_single(3, True)
    await advance(hass, gclock, 1)
    await asyncio.sleep(0.05)
    await advance(hass, gclock, 250)
    assert hass.states.get(e2).attributes["event_type"] == hass.states.get(e3).attributes["event_type"] == "long_press_start"
    entry = hass.config_entries.async_entries("quido_spinel")[0]
    entry.runtime_data.runtime._engines[2].cancel()  # continuity lost for input 2 only
    await hass.async_block_till_done()
    assert hass.states.get(e2).attributes["event_type"] is None
    assert hass.states.get(e3).attributes["event_type"] == "long_press_start"


async def _restart_with_last_event(hass, sim, entry, ent, event_type, attrs=None):
    """Model an HA restart: unload, plant the stored state the previous run would have written, set up again."""
    rd = rs.async_get(hass)
    old = hass.states.get(ent)
    stamp = dt_util.utcnow() - timedelta(seconds=2)  # controlled: the stored event is 2 s old
    state = old.__class__(ent, stamp.isoformat(timespec="milliseconds"), {"event_type": event_type, **(attrs or {}), "event_types": old.attributes["event_types"]})
    from homeassistant.components.event.entity import EventExtraStoredData

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    from homeassistant.helpers import entity_registry as er

    rd.last_states_by_entity_registry_id[er.async_get(hass).async_get(ent).id] = rs.StoredState(state, EventExtraStoredData(event_type, attrs), dt_util.utcnow())
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_a_long_press_start_restored_after_an_ha_restart_is_not_a_held_button(hass, sim, gclock):
    entry = await load(hass, sim, HA_N3)
    ent = eid(hass, "event", "input", 2, "gestures")
    fired = await _automations(hass, [_cond(ent)])
    await edge(hass, sim, 2, True)
    await advance(hass, gclock, 250)
    assert await _held_now(hass, fired)
    await _restart_with_last_event(hass, sim, entry, ent, "long_press_start")
    st = hass.states.get(ent)
    assert st.attributes["event_type"] is None and st.state == "unknown"
    assert not await _held_now(hass, fired)  # within HOLD_TIMEOUT of the restart, yet not held: nothing armed it


@pytest.mark.parametrize("old_type,expected", [("single_press", "single_press"), ("press_end", "press_end"), ("hold_level_1", None), ("multi_press_end", None)])
async def test_restore_keeps_finished_events_and_drops_open_or_foreign_ones(hass, sim, gclock, old_type, expected):
    entry = await load(hass, sim, HA_N3)
    ent = eid(hass, "event", "input", 2, "gestures")
    await _restart_with_last_event(hass, sim, entry, ent, old_type)
    assert hass.states.get(ent).attributes["event_type"] == expected  # 0.1.3 names never resurface as live events
