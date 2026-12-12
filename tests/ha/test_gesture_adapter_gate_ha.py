"""Fail-closed gate for the unsupported EventEntity internals (HA-format entities only), real HA 2026.12.0.

Incompatibility is MODELLED independently of the integration's own names: the last-event slots of ``EventEntity`` are
replaced by data descriptors that accept writes of a value but silently ignore the reset to ``None`` (a future HA whose
slots changed meaning).  Required: the affected HA-format entity is published ``unavailable`` at once (never the stale
``long_press_start`` as available), nothing is delivered to it or to its device triggers, a Repair issue explains it, a
fresh setup on a compatible HA resumes.  No synthetic event is ever created; no output opcode is sent.
"""

import pytest
from homeassistant.components.event import EventEntity
from homeassistant.helpers import issue_registry as ir

from custom_components.quido_spinel.const import DOMAIN
from tests.ha.gesture_env import Recorder, advance, edge, gclock  # noqa: F401
from tests.ha.test_entities import child, eid, load
from tests.ha.test_gesture_continuity_ha import _cond, _held_now, _restart_with_last_event
from tests.ha.test_gesture_format_ha import HA_N3, N3, _automations, _dev_cfg, _native_cfg, _tap

SLOTS = ("triggered", "type", "attributes")


class IgnoreReset:
    """Data descriptor: stores a real value, ignores the reset to None (clearing is silently ineffective)."""

    def __init__(self, key):
        self.key = key

    def __get__(self, obj, cls=None):
        return None if obj is None else obj.__dict__.get(self.key)

    def __set__(self, obj, value):
        if value is not None:
            obj.__dict__[self.key] = value


def break_slots(monkeypatch, which=SLOTS):
    for s in which:
        key = f"_EventEntity__last_event_{s}"
        monkeypatch.setattr(EventEntity, key, IgnoreReset(key))


def _issues(hass):
    return {i for (d, i) in ir.async_get(hass).issues if d == DOMAIN and i.startswith("event_adapter_")}


class StateLog:
    """Every state the entity ever publishes: (state, event_type) – to prove the stale event is never visible as available."""

    def __init__(self, hass, entity_id):
        self.rows = []
        hass.bus.async_listen("state_changed", self._on)
        self.entity_id = entity_id

    def _on(self, ev):
        if ev.data.get("entity_id") == self.entity_id and ev.data.get("new_state") is not None:
            st = ev.data["new_state"]
            self.rows.append((st.state, st.attributes.get("event_type")))

    def visible_stale(self):
        return [r for r in self.rows if r[0] != "unavailable" and r[1] in ("long_press_start", "press_start")]


@pytest.mark.parametrize("which", [SLOTS, ("type",), ("triggered",)])
async def test_losing_continuity_mid_hold_with_an_ineffective_reset_makes_the_entity_unavailable_not_held(hass, sim, gclock, monkeypatch, which):
    entry = await load(hass, sim, HA_N3)
    rt = entry.runtime_data.runtime
    ent = eid(hass, "event", "input", 2, "gestures")
    dev = child(hass, entry, "input", 2).id
    fired = await _automations(hass, [_dev_cfg(dev, x, x) for x in ("press", "release", "click_1", "hold_1", "hold_2")] + [_native_cfg(ent, "held", None, "native"), _cond(ent)])
    await edge(hass, sim, 2, True)
    await advance(hass, gclock, 250)
    assert await _held_now(hass, fired)
    break_slots(monkeypatch, which)
    log = StateLog(hass, ent)
    rt._group_fail("inputs")
    rt._publish()
    await hass.async_block_till_done()
    await rt._poll_inputs(rt._seq)  # group is back, the contact is still ON
    await hass.async_block_till_done()
    assert hass.states.get(ent).state == "unavailable"  # the gate keeps it closed although the inputs group is up
    assert log.visible_stale() == [] and not await _held_now(hass, fired)
    assert len(_issues(hass)) == 1  # an actionable Repair issue names the problem
    before = {k: len(v) for k, v in fired.items()}
    await sim.notify_single(2, False)
    await rt._poll_inputs(rt._seq)
    await _tap(hass, sim, gclock)  # even fresh physical activity is delivered nowhere for this input
    await advance(hass, gclock, 2000)
    assert {k: len(v) for k, v in fired.items()} == before and hass.states.get(ent).state == "unavailable"
    assert sim.writes == []


async def test_setup_with_a_restored_stale_hold_under_an_ineffective_reset_is_never_published_as_available(hass, sim, gclock, monkeypatch):
    entry = await load(hass, sim, HA_N3)
    ent = eid(hass, "event", "input", 2, "gestures")
    fired = await _automations(hass, [_cond(ent), _dev_cfg(child(hass, entry, "input", 2).id, "press", "press")])
    await edge(hass, sim, 2, True)
    await advance(hass, gclock, 250)
    assert await _held_now(hass, fired)
    with monkeypatch.context() as broken:  # (not monkeypatch.undo(): that would also undo the gesture clock fixture)
        break_slots(broken)
        log = StateLog(hass, ent)
        await _restart_with_last_event(hass, sim, entry, ent, "long_press_start")  # restart / reload with the stale event
        assert log.rows and log.visible_stale() == []  # not one tick with the stale event available
        assert hass.states.get(ent).state == "unavailable" and not await _held_now(hass, fired)
        assert len(_issues(hass)) == 1
    assert hass.states.get(ent).state == "unavailable"  # compatible again, but only a FRESH setup resumes
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(ent).state != "unavailable" and _issues(hass) == set()
    rec = Recorder(hass, ent)
    await edge(hass, sim, 2, False)
    await entry.runtime_data.runtime._poll_inputs(entry.runtime_data.runtime._seq)
    await edge(hass, sim, 2, True)
    await advance(hass, gclock, 250)
    assert rec.types == ["press_start", "long_press_start"] and await _held_now(hass, fired)


async def test_the_gate_is_scoped_quido_sibling_outputs_and_other_devices_are_unaffected(hass, sim, gclock, monkeypatch):
    opts = {"inputs": {"2": {**N3["inputs"]["2"], "gesture_format": "home_assistant"}, "3": {**N3["inputs"]["2"], "gesture_format": "quido"}}}
    entry = await load(hass, sim, opts)
    rt = entry.runtime_data.runtime
    e2, e3 = eid(hass, "event", "input", 2, "gestures"), eid(hass, "event", "input", 3, "gestures")
    d3 = child(hass, entry, "input", 3).id
    fired = await _automations(hass, [_dev_cfg(d3, "click_1", "c3")])
    await edge(hass, sim, 2, True)
    await advance(hass, gclock, 250)
    break_slots(monkeypatch)
    rt._group_fail("inputs")
    rt._publish()
    await rt._poll_inputs(rt._seq)
    await hass.async_block_till_done()
    assert hass.states.get(e2).state == "unavailable"
    assert hass.states.get(e3).state != "unavailable"  # the Quido input needs no internals
    await sim.notify_single(2, False)
    await rt._poll_inputs(rt._seq)
    await edge(hass, sim, 3, True)
    await advance(hass, gclock, 50)
    await edge(hass, sim, 3, False)
    await advance(hass, gclock, 250)
    assert fired["c3"] == [None]
    assert hass.states.get("switch.quido_eth_output_1") is None or hass.states.get("switch.quido_eth_output_1").state != "unavailable"
    assert sim.writes == [] and sim.notif_writes == [] and sim.counter_writes == []


# ---------------------------------------------------------------- characterisation (written after the implementation)


class IgnoreEverything(IgnoreReset):
    def __set__(self, obj, value):
        pass  # even a real event is not registered any more: semantics changed completely


async def test_adapter_self_test_passes_on_the_verified_ha_and_fails_on_changed_semantics(monkeypatch):
    from custom_components.quido_spinel.event import adapter_self_test

    assert adapter_self_test() is True
    with monkeypatch.context() as m:
        break_slots(m, ("type",))
        assert adapter_self_test() is False
    with monkeypatch.context() as m:
        for s in SLOTS:
            key = f"_EventEntity__last_event_{s}"
            m.setattr(EventEntity, key, IgnoreEverything(key))
        assert adapter_self_test() is False


async def test_a_healthy_ha_has_no_adapter_issue_and_a_totally_changed_ha_closes_the_ha_entity_at_setup(hass, sim, gclock, monkeypatch):
    entry = await load(hass, sim, HA_N3)
    ent = eid(hass, "event", "input", 2, "gestures")
    assert _issues(hass) == set() and hass.states.get(ent).state != "unavailable"
    assert await hass.config_entries.async_unload(entry.entry_id)
    with monkeypatch.context() as m:
        for s in SLOTS:
            key = f"_EventEntity__last_event_{s}"
            m.setattr(EventEntity, key, IgnoreEverything(key))
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
        assert hass.states.get(ent).state == "unavailable" and len(_issues(hass)) == 1
        fired = await _automations(hass, [_dev_cfg(child(hass, entry, "input", 2).id, "press")])
        await edge(hass, sim, 2, True)
        assert fired["press"] == [] and sim.writes == []
