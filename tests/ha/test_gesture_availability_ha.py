"""Gestures stop while the input is unavailable / disabled / gone: no stale timer, no ghost event after recovery.

Real HA automations (device triggers + native), real loopback notifications, fake gesture clock; ``sim.writes`` stays empty
(no 0x20/0x23).  Owner semantics: events stop while the primary event entity is unavailable or disabled; gestures stay
available whenever the inputs group is available, regardless of the notification readback.
"""

import pytest
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from tests.ha.harness import wait_for
from tests.ha.gesture_env import Recorder, advance, edge, gclock  # noqa: F401
from tests.ha.test_entities import child, eid, load
from tests.ha.test_gesture_format_ha import HA_N3, N3, _automations, _dev_cfg, _tap

FORMATS = ["quido", "home_assistant"]


def _opts(fmt, channels=(2,)):
    return {"inputs": {str(c): {**N3["inputs"]["2"], "gesture_format": fmt} for c in channels}}


def _click(fmt):
    return "single_press" if fmt == "home_assistant" else "click_1"


@pytest.mark.parametrize("fmt", FORMATS)
async def test_a_pending_series_never_completes_after_the_group_went_down_and_came_back(hass, sim, gclock, fmt):
    entry = await load(hass, sim, _opts(fmt))
    rt = entry.runtime_data.runtime
    ent = eid(hass, "event", "input", 2, "gestures")
    fired = await _automations(hass, [_dev_cfg(child(hass, entry, "input", 2).id, "click_1")])
    rec = Recorder(hass, ent)
    await _tap(hass, sim, gclock)  # series pending, gap timer scheduled
    rt._group_fail("inputs")
    rt._publish()
    await hass.async_block_till_done()
    assert hass.states.get(ent).state == "unavailable"
    await advance(hass, gclock, 100)  # still inside the gap
    rt._group_ok("inputs")  # the group recovers BEFORE the old timer would have run
    rt._publish()
    await hass.async_block_till_done()
    assert hass.states.get(ent).state != "unavailable"
    await advance(hass, gclock, 5000)
    assert fired["click_1"] == [] and _click(fmt) not in rec.types  # lost continuity: no ghost click, ever
    assert gclock.pending() == 0
    # a fresh read re-arms from a released state, then ONE fresh click works (single recogniser, no duplicates)
    await rt._poll_inputs(rt._seq)
    await _tap(hass, sim, gclock)
    await advance(hass, gclock, 200)
    assert fired["click_1"] == [None] and rec.types.count(_click(fmt)) == 1
    assert sim.writes == []


@pytest.mark.parametrize("fmt", FORMATS)
async def test_no_dispatch_while_unavailable_even_for_a_fresh_edge(hass, sim, gclock, fmt):
    entry = await load(hass, sim, _opts(fmt))
    rt = entry.runtime_data.runtime
    dev = child(hass, entry, "input", 2).id
    fired = await _automations(hass, [_dev_cfg(dev, "press"), _dev_cfg(dev, "release")])
    rt._group_fail("inputs")
    rt._publish()
    await hass.async_block_till_done()
    for value in (True, False):  # live frames while the group is unavailable; wait until the runtime consumed each
        await sim.notify_single(2, value)
        await wait_for(lambda v=value: rt._inputs_raw[1] is v)
        await hass.async_block_till_done()
    await advance(hass, gclock, 5000)
    assert fired["press"] == [] and fired["release"] == []


@pytest.mark.parametrize("fmt", FORMATS)
async def test_a_disabled_event_entity_silences_its_device_triggers_and_re_enabling_arms_safely(hass, sim, gclock, fmt):
    entry = await load(hass, sim, _opts(fmt, (2, 3)))
    reg = er.async_get(hass)
    ent2, ent3 = eid(hass, "event", "input", 2, "gestures"), eid(hass, "event", "input", 3, "gestures")
    d2, d3 = child(hass, entry, "input", 2).id, child(hass, entry, "input", 3).id
    fired = await _automations(hass, [_dev_cfg(d2, "press", "p2"), _dev_cfg(d2, "click_1", "c2"), _dev_cfg(d3, "press", "p3")])
    reg.async_update_entity(ent2, disabled_by=er.RegistryEntryDisabler.USER)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(ent2) is None
    await _tap(hass, sim, gclock)  # input 2 while its entity is disabled
    await advance(hass, gclock, 5000)
    assert fired["p2"] == [] and fired["c2"] == []
    await sim.notify_single(3, True)  # the sibling input keeps working
    await wait_for(lambda: fired["p3"] == [None])
    await sim.notify_single(3, False)
    # re-enable: fresh engine arms from a released read, no replay of anything that happened while disabled
    reg.async_update_entity(ent2, disabled_by=None)
    await hass.config_entries.async_reload(entry.entry_id)  # HA reloads after a 30 s delay; do the same reload now
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(ent2) is not None and fired["p2"] == [] and fired["c2"] == []
    await _tap(hass, sim, gclock)
    await advance(hass, gclock, 200)
    assert fired["p2"] == [None] and fired["c2"] == [None]
    assert sim.writes == []


@pytest.mark.parametrize("fmt", FORMATS)
async def test_a_disabled_child_device_and_a_removed_profile_deliver_nothing(hass, sim, gclock, fmt):
    entry = await load(hass, sim, _opts(fmt))
    dev = child(hass, entry, "input", 2)
    fired = await _automations(hass, [_dev_cfg(dev.id, "press")])
    dr.async_get(hass).async_update_child_device(dev.id, disabled_by=dr.DeviceEntryDisabler.USER)
    await hass.async_block_till_done(wait_background_tasks=True)
    await sim.notify_single(2, True)
    await sim.notify_single(2, False)
    await advance(hass, gclock, 1000)
    assert fired["press"] == []
    dr.async_get(hass).async_update_child_device(dev.id, disabled_by=None)
    await hass.async_block_till_done(wait_background_tasks=True)
    hass.config_entries.async_update_entry(entry, options={"inputs": {"2": {"profile": "binary"}}})  # profile change
    await hass.async_block_till_done(wait_background_tasks=True)
    await sim.notify_single(2, True)
    await sim.notify_single(2, False)
    await advance(hass, gclock, 1000)
    assert fired["press"] == [] and sim.writes == []


@pytest.mark.parametrize("fmt", FORMATS)
async def test_disconnect_and_unload_cancel_pending_work_and_recovery_needs_a_fresh_edge(hass, sim, gclock, fmt):
    entry = await load(hass, sim, _opts(fmt))
    fired = await _automations(hass, [_dev_cfg(child(hass, entry, "input", 2).id, "click_1")])
    await _tap(hass, sim, gclock)
    await sim.drop_connection()
    await wait_for(lambda: not entry.runtime_data.runtime.state.connected)
    await advance(hass, gclock, 5000)
    assert fired["click_1"] == [] and gclock.pending() == 0
    await wait_for(lambda: entry.runtime_data.runtime.state.connected, 10.0)  # reconnects by itself
    await hass.async_block_till_done()
    await advance(hass, gclock, 5000)
    assert fired["click_1"] == []  # nothing replayed after the reconnect
    await _tap(hass, sim, gclock)
    await advance(hass, gclock, 200)
    assert fired["click_1"] == [None]
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert gclock.pending() == 0 and sim.writes == []


@pytest.mark.parametrize("fmt", FORMATS)
async def test_subscribers_detach_resubscribe_and_standard_hold_still_works_while_available(hass, sim, gclock, fmt):
    entry = await load(hass, sim, _opts(fmt))
    dev = child(hass, entry, "input", 2).id
    fired = await _automations(hass, [_dev_cfg(dev, "hold_2", "a"), _dev_cfg(dev, "hold_2", "b")])
    await edge(hass, sim, 2, True)
    await advance(hass, gclock, 500)
    assert fired["a"] == [None] and fired["b"] == [None]  # both subscribers, once each, hold_2 crossed
    await edge(hass, sim, 2, False)
    await hass.services.async_call("automation", "turn_off", {"entity_id": "automation.a"}, blocking=True)
    await edge(hass, sim, 2, True)
    await advance(hass, gclock, 500)
    assert fired["a"] == [None] and fired["b"] == [None, None]  # detached one stays silent
    await edge(hass, sim, 2, False)
    await hass.services.async_call("automation", "turn_on", {"entity_id": "automation.a"}, blocking=True)
    await edge(hass, sim, 2, True)
    await advance(hass, gclock, 500)
    assert fired["a"] == [None, None] and fired["b"] == [None, None, None]


# ---------------------------------------------------------------- fix02 F4: nothing is recognised while the inputs group is down


async def _outage(hass, rt):
    rt._group_fail("inputs")
    rt._publish()
    await hass.async_block_till_done()


async def _live(hass, sim, rt, value):
    await sim.notify_single(2, value)
    await wait_for(lambda: rt._inputs_raw[1] is value)
    await hass.async_block_till_done()


@pytest.mark.parametrize("fmt", FORMATS)
async def test_a_press_held_through_the_outage_and_released_after_recovery_makes_no_gesture(hass, sim, gclock, fmt):
    entry = await load(hass, sim, _opts(fmt))
    rt = entry.runtime_data.runtime
    ent = eid(hass, "event", "input", 2, "gestures")
    dev = child(hass, entry, "input", 2).id
    fired = await _automations(hass, [_dev_cfg(dev, t, t) for t in ("press", "release", "click_1", "hold_1")])
    rec = Recorder(hass, ent)
    await _outage(hass, rt)
    await _live(hass, sim, rt, True)  # pressed during the outage: no valid snapshot, nothing may start
    await advance(hass, gclock, 600)
    assert rt._engines[2].state == "unarmed" and gclock.pending() == 0
    await rt._poll_inputs(rt._seq)  # recovery reads the contact still ON: not a released state, stays unarmed
    await advance(hass, gclock, 600)
    assert rt._engines[2].state == "unarmed" and fired["hold_1"] == [] and fired["press"] == []
    await _live(hass, sim, rt, False)  # a live release is a known released state: arms, but is itself no gesture
    await advance(hass, gclock, 600)
    assert fired["release"] == [] and fired["click_1"] == [] and not [t for t in rec.types if "press" in t or "click" in t or "hold" in t]
    assert sim.writes == []


@pytest.mark.parametrize("fmt", FORMATS)
async def test_fast_recovery_without_pending_work_then_one_fresh_press_gives_exactly_one_click(hass, sim, gclock, fmt):
    entry = await load(hass, sim, _opts(fmt))
    rt = entry.runtime_data.runtime
    ent = eid(hass, "event", "input", 2, "gestures")
    fired = await _automations(hass, [_dev_cfg(child(hass, entry, "input", 2).id, "click_1")])
    rec = Recorder(hass, ent)
    await _outage(hass, rt)
    await rt._poll_inputs(rt._seq)  # fast recovery, fresh released snapshot arms the recogniser
    assert rt._engines[2].state == "idle"
    await _tap(hass, sim, gclock)
    await advance(hass, gclock, 200)
    assert fired["click_1"] == [None] and rec.types.count(_click(fmt)) == 1
    await advance(hass, gclock, 5000)
    assert fired["click_1"] == [None]  # no queued ghost behind it
