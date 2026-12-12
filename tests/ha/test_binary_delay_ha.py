"""Binary sensor publication delay: real in-process Home Assistant + loopback simulator (never a real device).

Deterministic: ``gclock`` replaces the runtime/entity scheduler by ``FakeClock``; frames still travel through the real
TCP loopback. Only the *published* entity state is delayed; the runtime level, counters and gestures are not."""

import pytest
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from tests.ha.gesture_env import Recorder, advance, edge, gclock  # noqa: F401
from tests.ha.harness import wait_for
from tests.ha.test_entities import child, eid, load


def _opt(delay, mode="fixed", ch="1", **extra):
    return {"inputs": {ch: {"profile": "binary", "binary_delay_ms": delay, "binary_delay_mode": mode, **extra}}}


def _main(hass, ch=1):
    return hass.states.get(eid(hass, "binary_sensor", "input", ch, "binary"))


def _rt(hass):
    return next(iter(hass.config_entries.async_entries("quido_spinel"))).runtime_data.runtime


async def push(hass, sim, ch, value):
    """Deliver one live notification and wait until the runtime holds the new level (state not yet published)."""
    await sim.notify_single(ch, value)
    await wait_for(lambda: _rt(hass).state.inputs[ch - 1] is value)
    await hass.async_block_till_done()


class Writes:
    """Every state_changed of one entity: (state, raw_state, inverted)."""

    def __init__(self, hass, entity_id):
        self.rows = []
        self._eid = entity_id
        self._unsub = hass.bus.async_listen("state_changed", self._on)

    @callback
    def _on(self, ev):
        if ev.data["entity_id"] == self._eid and ev.data["new_state"] is not None:
            n = ev.data["new_state"]
            self.rows.append((n.state, n.attributes.get("raw_state"), n.attributes.get("inverted")))

    def close(self):
        self._unsub()


async def test_delay_holds_the_published_state_and_attributes_until_the_boundary(hass, sim, gclock):
    await load(hass, sim, _opt(1000))
    w = Writes(hass, eid(hass, "binary_sensor", "input", 1, "binary"))
    await push(hass, sim, 1, True)
    await advance(hass, gclock, 999)
    st = _main(hass)
    assert (st.state, st.attributes["raw_state"]) == ("off", False)  # one consistent published snapshot
    assert w.rows == []
    await advance(hass, gclock, 1)
    st = _main(hass)
    assert (st.state, st.attributes["raw_state"], st.attributes["inverted"]) == ("on", True, False)
    assert w.rows == [("on", True, False)]  # exactly one write, state and attributes together


@pytest.mark.parametrize("invert", [False, True])
async def test_inverted_input_keeps_state_and_raw_state_consistent(hass, sim, gclock, invert):
    await load(hass, sim, _opt(500, invert=invert))
    start = "on" if invert else "off"
    assert _main(hass).state == start
    await push(hass, sim, 1, True)
    assert (_main(hass).state, _main(hass).attributes["raw_state"]) == (start, False)
    await advance(hass, gclock, 500)
    assert (_main(hass).state, _main(hass).attributes["raw_state"]) == ("off" if invert else "on", True)
    assert _main(hass).attributes["inverted"] is invert


async def test_fixed_window_on_off_on_publishes_last_state_without_moving_the_end(hass, sim, gclock):
    await load(hass, sim, _opt(1000, "fixed"))
    w = Writes(hass, eid(hass, "binary_sensor", "input", 1, "binary"))
    await push(hass, sim, 1, True)
    await advance(hass, gclock, 400)
    await push(hass, sim, 1, False)
    await advance(hass, gclock, 400)
    await push(hass, sim, 1, True)
    await advance(hass, gclock, 199)
    assert _main(hass).state == "off"
    await advance(hass, gclock, 1)
    assert _main(hass).state == "on" and w.rows == [("on", True, False)]


async def test_published_on_then_off_on_inside_the_window_invents_no_intermediate_state(hass, sim, gclock):
    await load(hass, sim, _opt(1000), )
    await push(hass, sim, 1, True)
    await advance(hass, gclock, 1000)
    assert _main(hass).state == "on"
    w = Writes(hass, eid(hass, "binary_sensor", "input", 1, "binary"))
    await push(hass, sim, 1, False)
    await advance(hass, gclock, 300)
    await push(hass, sim, 1, True)
    await advance(hass, gclock, 700)
    assert _main(hass).state == "on" and w.rows == []  # no off, no new edge, no attribute-only write either


async def test_restart_mode_moves_the_end_with_every_real_change(hass, sim, gclock):
    await load(hass, sim, _opt(1000, "restart"))
    await push(hass, sim, 1, True)
    await advance(hass, gclock, 900)
    await push(hass, sim, 1, False)
    await advance(hass, gclock, 900)
    await push(hass, sim, 1, True)
    await advance(hass, gclock, 999)
    assert _main(hass).state == "off"
    await advance(hass, gclock, 1)
    assert _main(hass).state == "on"


async def test_zero_delay_is_the_unchanged_immediate_behaviour(hass, sim, gclock):
    await load(hass, sim, _opt(0))
    await sim.notify_single(1, True)
    await wait_for(lambda: _main(hass).state == "on")
    assert _main(hass).attributes["raw_state"] is True and gclock.pending() == 0


async def test_missing_option_means_zero_for_existing_entries(hass, sim, gclock):
    await load(hass, sim, {"inputs": {"1": {"profile": "binary"}}})
    await sim.notify_single(1, True)
    await wait_for(lambda: _main(hass).state == "on")


async def test_neighbouring_channels_are_independent(hass, sim, gclock):
    await load(hass, sim, {"inputs": {"1": {"profile": "binary", "binary_delay_ms": 1000}, "2": {"profile": "binary", "binary_delay_ms": 500, "binary_delay_mode": "restart"}, "3": {"profile": "binary"}}})
    await push(hass, sim, 1, True)
    await push(hass, sim, 2, True)
    await push(hass, sim, 3, True)
    assert (_main(hass, 1).state, _main(hass, 2).state, _main(hass, 3).state) == ("off", "off", "on")
    await advance(hass, gclock, 500)
    assert (_main(hass, 1).state, _main(hass, 2).state) == ("off", "on")
    await advance(hass, gclock, 500)
    assert _main(hass, 1).state == "on"


async def test_outage_is_unavailable_at_once_cancels_timers_and_fresh_state_is_published_without_delay(hass, sim, gclock):
    await load(hass, sim, _opt(5000))
    await push(hass, sim, 1, True)
    assert gclock.pending() >= 1
    await sim.drop_connection()
    await wait_for(lambda: _main(hass).state == "unavailable")
    assert _main(hass).attributes.get("raw_state") is None
    sim.state.inputs[0] = False
    sim.state.inputs[1] = True  # changes while the link is down are not replayed as edges
    await wait_for(lambda: _main(hass).state != "unavailable", timeout=20)  # reconnect: fresh read, no 5 s wait
    assert (_main(hass).state, _main(hass).attributes["raw_state"]) == ("off", False)
    await advance(hass, gclock, 10000)
    assert _main(hass).state == "off"  # the pre-outage change never arrives later


async def test_fresh_level_that_differs_from_before_the_outage_is_published_at_once(hass, sim, gclock):
    await load(hass, sim, _opt(5000))
    await sim.drop_connection()
    await wait_for(lambda: _main(hass).state == "unavailable")
    sim.state.inputs[0] = True
    await wait_for(lambda: _main(hass).state == "on", timeout=20)
    assert _main(hass).attributes["raw_state"] is True


async def test_setup_with_the_input_already_on_publishes_at_once(hass, sim, gclock):
    sim.state.inputs[0] = True
    await load(hass, sim, _opt(5000))
    assert _main(hass).state == "on"  # first state of the entity: no delay


async def test_reload_cancels_the_timer_and_the_old_callback_cannot_publish(hass, sim, gclock):
    entry = await load(hass, sim, _opt(1000))
    await push(hass, sim, 1, True)
    old = [q for q in gclock._q if not q[2].cancelled]
    assert old
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert _main(hass).state == "on"  # the reload reads the fresh level and publishes it at once
    for _, _, h, fn in old:
        assert h.cancelled
        fn()  # even if a stale callback ran it must not change anything
    await advance(hass, gclock, 5000)
    assert _main(hass).state == "on"


async def test_unload_cancels_pending_timers(hass, sim, gclock):
    entry = await load(hass, sim, _opt(1000))
    await push(hass, sim, 1, True)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert all(q[2].cancelled for q in gclock._q)
    await advance(hass, gclock, 5000)


async def test_disabling_the_child_device_makes_the_entity_unavailable_and_drops_the_timer(hass, sim, gclock):
    entry = await load(hass, sim, _opt(1000))
    await push(hass, sim, 1, True)
    dev = child(hass, entry, "input", 1)
    dr.async_get(hass).async_update_child_device(dev.id, disabled_by=dr.DeviceEntryDisabler.USER)
    await hass.async_block_till_done()
    await advance(hass, gclock, 5000)
    assert gclock.pending() == 0  # the pending timer was dropped, nothing fires later
    st = _main(hass)
    assert st is None or st.state == "unavailable"  # never "on" from a pending timer


async def test_entity_removal_cancels_the_timer(hass, sim, gclock):
    await load(hass, sim, _opt(1000))
    await push(hass, sim, 1, True)
    er.async_get(hass).async_remove(eid(hass, "binary_sensor", "input", 1, "binary"))
    await hass.async_block_till_done()
    assert gclock.pending() == 0
    await advance(hass, gclock, 5000)


async def test_gestures_and_runtime_levels_are_not_delayed_by_a_neighbour_filter(hass, sim, gclock):
    opts = {"inputs": {"1": {"profile": "binary", "binary_delay_ms": 10000}, "2": {"profile": "gestures", "max_clicks": 3, "hold_ms": 250, "gap_ms": 200}}}
    await load(hass, sim, opts)
    rec = Recorder(hass, eid(hass, "event", "input", 2, "gestures"))
    await edge(hass, sim, 2, True)
    await advance(hass, gclock, 20)
    await edge(hass, sim, 2, False)
    await advance(hass, gclock, 300)
    assert rec.types[:2] == ["press", "release"] and rec.types[-1] == "click_1"
    assert _rt(hass).state.inputs[0] is False


async def test_counter_neighbour_counts_every_edge_while_a_binary_filter_is_pending(hass, sim, gclock):
    opts = {"inputs": {"1": {"profile": "binary", "binary_delay_ms": 10000}, "2": {"profile": "counter", "unit_kind": "energy", "coefficient": 1000.0}}}
    await load(hass, sim, opts)
    await push(hass, sim, 1, True)
    sim.state.counters[1] = 7
    await _rt(hass).poll_now()
    assert _rt(hass).state.counters[2].raw == 7
    assert _main(hass).state == "off"


async def test_diagnostic_raw_entity_next_to_a_counter_is_never_delayed(hass, sim, gclock):
    entry = await load(hass, sim, {"inputs": {"2": {"profile": "counter", "binary_delay_ms": 5000, "unit_kind": "energy", "coefficient": 1000.0}}})
    reg = er.async_get(hass)
    e = eid(hass, "binary_sensor", "input", 2, "raw")
    reg.async_update_entity(e, disabled_by=None)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    await sim.notify_single(2, True)
    await wait_for(lambda: hass.states.get(e).state == "on")


async def test_options_with_garbage_delay_values_fall_back_to_zero_immediate(hass, sim, gclock):
    await load(hass, sim, {"inputs": {"1": {"profile": "binary", "binary_delay_ms": 125, "binary_delay_mode": "weird"}}})
    await sim.notify_single(1, True)
    await wait_for(lambda: _main(hass).state == "on")


async def test_one_hundred_channels_hold_one_timer_per_changed_channel(hass, sim, gclock):
    from tests.ha.conftest import make_state
    from tests.tcp_simulator import QuidoSim

    big = await QuidoSim(make_state(n_in=100, n_out=0)).start()
    try:
        opts = {"inputs": {str(i): {"profile": "binary", "binary_delay_ms": 1000} for i in range(1, 101)}}
        from tests.ha.harness import make_entry, setup_entry
        from tests.ha.test_entities import FP

        assert await setup_entry(hass, make_entry(FP, "127.0.0.1", big.port, (100, 0, 0), opts))
        assert gclock.pending() == 0  # nothing is scheduled while nothing changes
        for i in (1, 50, 100):
            await push(hass, big, i, True)
        assert gclock.pending() == 3
        await advance(hass, gclock, 1000)
        assert [_main(hass, i).state for i in (1, 2, 50, 51, 100)] == ["on", "off", "on", "off", "on"]
        assert gclock.pending() == 0
    finally:
        await big.stop()


async def test_real_ha_shutdown_with_a_delayed_close_never_publishes_a_pending_change(hass, sim, gclock, monkeypatch):
    """Real in-process ``hass.async_stop()``; runtime.stop is held back so the interval can pass AFTER the shutdown
    gate went down. Neither the pending channel nor its siblings may write any state or attribute afterwards."""
    import asyncio

    from custom_components.quido_spinel import shutdown_gate

    opts = {"inputs": {"1": {"profile": "binary", "binary_delay_ms": 1000}, "2": {"profile": "binary", "binary_delay_ms": 500, "binary_delay_mode": "restart"}, "3": {"profile": "binary"}}}
    await load(hass, sim, opts)
    writes = [Writes(hass, eid(hass, "binary_sensor", "input", ch, "binary")) for ch in (1, 2, 3)]
    await push(hass, sim, 1, True)
    await push(hass, sim, 2, True)
    rt = _rt(hass)
    original_stop = rt.stop
    reached, release = asyncio.Event(), asyncio.Event()

    async def delayed_stop():
        reached.set()
        await release.wait()
        await original_stop()

    monkeypatch.setattr(rt, "stop", delayed_stop)
    stopper = asyncio.create_task(hass.async_stop())
    try:
        await asyncio.wait_for(reached.wait(), 5)
        assert shutdown_gate(hass).down
        assert gclock.pending() == 0  # invalidated synchronously with the shutdown, before any await
        gclock.advance(5000)
        await asyncio.sleep(0)
        assert [w.rows for w in writes] == [[], [], []]  # no state, raw_state or inverted write by anyone
        for ch, exp in ((1, "off"), (2, "off"), (3, "off")):
            st = _main(hass, ch)
            assert (st.state, st.attributes["raw_state"]) == (exp, False)  # the last published snapshot, unchanged
    finally:
        release.set()
        await asyncio.wait_for(stopper, 10)
