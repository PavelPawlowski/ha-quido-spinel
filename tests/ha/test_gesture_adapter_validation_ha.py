"""Fix04: every real mapped event is validated BEFORE its device trigger is dispatched; reset errors close, never leak.

Real HA 2026.12.0, native automation engine, loopback simulator, fake gesture clock.  Incompatibility is MODELLED
(monkeypatched EventEntity behaviour); nothing here proves any real HA release behaves that way.  Best effort only:
type/attributes/timestamp evidence of the event just triggered; a future semantic change elsewhere is not detected.
"""

import pytest
from homeassistant.components.event import EventEntity
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util

from custom_components.quido_spinel.const import DOMAIN
from custom_components.quido_spinel.event import QuidoGestureEvent
from tests.ha.gesture_env import Recorder, advance, edge, gclock  # noqa: F401
from tests.ha.test_entities import child, eid, load
from tests.ha.test_gesture_adapter_gate_ha import _issues
from tests.ha.test_gesture_format_ha import HA_N3, N3, _automations, _dev_cfg, _tap


def _on_real_entity(monkeypatch, make):
    """Replace EventEntity._trigger_event ONLY for the integration's real entities (the throw-away probe stays healthy)."""
    original = EventEntity._trigger_event

    def changed(self, event_type, attrs=None):
        if isinstance(self, QuidoGestureEvent):
            return make(self, original, event_type, attrs)
        return original(self, event_type, attrs)

    monkeypatch.setattr(EventEntity, "_trigger_event", changed)


async def test_a_changed_event_type_on_the_real_entity_is_detected_before_any_device_trigger(hass, sim, gclock, monkeypatch):
    entry = await load(hass, sim, HA_N3)
    ent = eid(hass, "event", "input", 2, "gestures")
    fired = await _automations(hass, [_dev_cfg(child(hass, entry, "input", 2).id, "press")])
    _on_real_entity(monkeypatch, lambda s, orig, t, a: orig(s, "press_end" if t == "press_start" else t, a))
    await edge(hass, sim, 2, True)
    assert hass.states.get(ent).state == "unavailable" and fired["press"] == [] and len(_issues(hass)) == 1
    assert sim.writes == []


@pytest.mark.parametrize("n", [1, 10])
async def test_legitimate_rapid_bursts_with_a_frozen_clock_are_never_flagged(hass, sim, gclock, monkeypatch, n):
    opts = {"inputs": {"2": {**N3["inputs"]["2"], "max_clicks": n, "gesture_format": "home_assistant"}}}
    entry = await load(hass, sim, opts)
    ent = eid(hass, "event", "input", 2, "gestures")
    frozen = dt_util.utcnow()
    monkeypatch.setattr(dt_util, "utcnow", lambda: frozen)  # every event 'happens' at the same instant: HA still orders them
    fired = await _automations(hass, [_dev_cfg(child(hass, entry, "input", 2).id, "press", "p"), _dev_cfg(child(hass, entry, "input", 2).id, "release", "r")])
    rec = Recorder(hass, ent)
    for _ in range(n):
        await _tap(hass, sim, gclock, 5)
        await advance(hass, gclock, 5)
    await advance(hass, gclock, 300)
    assert len(fired["p"]) == len(fired["r"]) == n and not entry.runtime_data.adapter_broken
    assert len(rec.states) == len({s.state for s in rec.states}) and _issues(hass) == set()  # strictly distinct timestamps
    assert rec.types[-1] == ("single_press" if n == 1 else "multi_press")


async def test_a_reset_error_on_one_channel_does_not_interrupt_the_group_or_its_neighbour(hass, sim, gclock, monkeypatch):
    opts = {"inputs": {str(c): {**N3["inputs"]["2"], "gesture_format": "home_assistant"} for c in (2, 3)}}
    entry = await load(hass, sim, opts)
    rt = entry.runtime_data.runtime
    e2, e3 = eid(hass, "event", "input", 2, "gestures"), eid(hass, "event", "input", 3, "gestures")
    await edge(hass, sim, 2, True)
    await edge(hass, sim, 3, True)
    await advance(hass, gclock, 250)
    sink2 = entry.runtime_data.gesture_sinks[2]

    class Reject:
        def __get__(self, obj, cls=None):
            return None if obj is None else obj.__dict__.get("_EventEntity__last_event_type")

        def __set__(self, obj, value):
            if obj is sink2 and value is None:
                raise ValueError("boom")
            obj.__dict__["_EventEntity__last_event_type"] = value

    monkeypatch.setattr(EventEntity, "_EventEntity__last_event_type", Reject())
    rt._group_fail("inputs")  # must not raise, and must still cancel channel 3 and mark the group down
    assert rt._engines[3].state == "unarmed" and not rt._groups["inputs"].available
    rt._publish()
    await hass.async_block_till_done()
    assert hass.states.get(e2).state == "unavailable" and len(_issues(hass)) == 1
    assert hass.states.get(e3).state == "unavailable"  # the group is down (not a gate): it recovers with the group
    assert sim.writes == []


# ---------------------------------------------------------------- fix05: a read failure while restoring closes with a Repair


@pytest.mark.parametrize("which", ["state", "state_attributes"])
async def test_a_persistently_raising_getter_at_restore_closes_that_input_with_a_repair_and_nothing_else(hass, sim, gclock, monkeypatch, caplog, which):
    """Modelled change (not a known HA behaviour): the real entity's `state`/`state_attributes` raise during restore."""
    from datetime import timedelta

    from homeassistant.components.event.entity import EventExtraStoredData
    from homeassistant.helpers import entity_registry as er
    from homeassistant.helpers import restore_state as rs

    from tests.ha.test_gesture_continuity_ha import _cond, _held_now

    opts = {"inputs": {"2": {**N3["inputs"]["2"], "gesture_format": "home_assistant"}, "3": {**N3["inputs"]["2"], "gesture_format": "home_assistant"}}}
    entry = await load(hass, sim, opts)
    e2, e3 = eid(hass, "event", "input", 2, "gestures"), eid(hass, "event", "input", 3, "gestures")
    fired = await _automations(hass, [_cond(e2), _dev_cfg(child(hass, entry, "input", 2).id, "press"), _dev_cfg(child(hass, entry, "input", 3).id, "press", "p3")])
    old = hass.states.get(e2)
    stamp = dt_util.utcnow() - timedelta(seconds=2)
    saved = old.__class__(e2, stamp.isoformat(timespec="milliseconds"), {"event_type": "long_press_start", "event_types": old.attributes["event_types"]})
    assert await hass.config_entries.async_unload(entry.entry_id)
    rs.async_get(hass).last_states_by_entity_registry_id[er.async_get(hass).async_get(e2).id] = rs.StoredState(saved, EventExtraStoredData("long_press_start", {}), dt_util.utcnow())
    orig = getattr(EventEntity, which).fget

    def fail(self):
        if isinstance(self, QuidoGestureEvent) and self.entity_id == e2:
            raise ValueError("simulated real entity read")
        return orig(self)

    monkeypatch.setattr(EventEntity, which, property(fail))
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert "Error adding entity" not in caplog.text  # setup did not escape into Home Assistant
    st = hass.states.get(e2)
    assert st is not None and st.state == "unavailable" and not await _held_now(hass, fired)
    assert len(_issues(hass)) == 1  # the localized Repair exists (channel 2 only)
    assert hass.states.get(e3).state != "unavailable"  # the neighbour channel is not interrupted
    rec = Recorder(hass, e3)
    await edge(hass, sim, 2, True)  # the closed input delivers nothing; the neighbour still works
    await edge(hass, sim, 3, True)
    assert fired["press"] == [] and fired["p3"] == [None] and rec.types == ["press_start"]
    assert sim.writes == [] and sim.notif_writes == [] and sim.counter_writes == []
