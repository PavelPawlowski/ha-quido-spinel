"""Durable-save economy for hardware counters (approved scope item 5): unchanged counter => no store write, but never
at the price of a lost/doubled pulse, a missed state change or an unbounded stale checkpoint.  Loopback + fake store."""

import asyncio

import pytest

from custom_components.quido_spinel.runtime import CounterConfig, InputConfig
from tests.ha.sample_clock import sample_clock  # noqa: F401
from tests.test_runtime import Rig, sim_state

RATE = 50.0  # 16-bit: modulus / (4 * 50) = 327 s durable age bound


def cfg(rate=RATE):
    return InputConfig(profile="counter", counter=CounterConfig(unit_kind="energy", coefficient=1000.0, max_rate_hz=rate, generation=1))


def reads(r):
    return sum(1 for q in r.sim.requests if q[0] == 0x60)


async def more_reads(r, n):
    target = reads(r) + n
    await r.wait(lambda: reads(r) >= target)
    await asyncio.sleep(0)  # let the last commit land


async def test_unchanged_counter_does_not_write_the_store_again(sample_clock):
    st = sim_state()
    st.counters[2] = 100
    r = Rig(state=st, inputs={3: cfg()}, poll=60, counter_poll_interval=0.02)
    await r.start()
    try:
        await more_reads(r, 1)
        saves = r.backend.saves
        await more_reads(r, 6)
        assert r.backend.saves == saves  # 6 unchanged reads, zero writes
        assert r.rt.state.counters[3].quality == "ok" and r.rt.state.counters[3].total_pulses == 0
    finally:
        await r.stop()


async def test_a_pulse_is_saved_atomically_with_checkpoint_and_total(sample_clock):
    st = sim_state()
    st.counters[2] = 100
    r = Rig(state=st, inputs={3: cfg(5000.0)}, poll=60, counter_poll_interval=0.02)
    await r.start()
    try:
        await more_reads(r, 3)
        saves = r.backend.saves
        st.counters[2] = 107
        await r.wait(lambda: r.rt.state.counters[3].total_pulses == 7)
        assert r.backend.saves == saves + 1
        saved = r.backend.data["meters"]["3"]
        assert saved["raw_checkpoint"] == 107 and saved["total_pulses"] == 7
    finally:
        await r.stop()


async def test_the_durable_checkpoint_is_refreshed_once_it_is_older_than_the_bound(sample_clock):
    st = sim_state()
    st.counters[2] = 100
    r = Rig(state=st, inputs={3: cfg(2000.0)}, poll=60, counter_poll_interval=0.02)  # bound 65536/8000 = 8.2 s
    await r.start()
    try:
        await more_reads(r, 3)
        saves = r.backend.saves
        old_wall = r.backend.data["meters"]["3"]["wall"]
        sample_clock.now += 9.0  # the durable record is now older than the bound
        await r.wait(lambda: r.backend.saves > saves)
        assert r.backend.data["meters"]["3"]["wall"] > old_wall + 8
        c = r.rt.state.counters[3]
        assert c.quality == "ok" and c.total_pulses == 0
        again = r.backend.saves
        await more_reads(r, 4)
        assert r.backend.saves == again  # and quiet again right after
    finally:
        await r.stop()


async def test_a_restart_after_skipped_saves_counts_the_downtime_pulses_exactly_once(sample_clock):
    st = sim_state()
    st.counters[2] = 100
    r = Rig(state=st, inputs={3: cfg(5000.0)}, poll=60, counter_poll_interval=0.02)
    await r.start()
    await more_reads(r, 6)
    durable = dict(r.backend.data["meters"]["3"])
    assert durable["raw_checkpoint"] == 100
    await r.stop()
    st.counters[2] = 130  # 30 pulses while Home Assistant was down (hard stop: only the durable record exists)
    r2 = Rig(state=st, inputs={3: cfg(5000.0)}, data=r.backend.data, poll=60, counter_poll_interval=0.02)
    await r2.start()
    try:
        await r2.wait(lambda: r2.rt.state.counters[3].total_pulses == 30)
        c = r2.rt.state.counters[3]
        assert c.quality == "ok" and c.raw == 130
        await more_reads(r2, 3)
        assert r2.rt.state.counters[3].total_pulses == 30  # never doubled
    finally:
        await r2.stop()


async def test_a_quality_change_is_saved_even_without_a_raw_change(sample_clock):
    st = sim_state()
    st.counters[2] = 100
    r = Rig(state=st, inputs={3: cfg()}, poll=60, counter_poll_interval=0.02)
    await r.start()
    try:
        await more_reads(r, 3)
        saves = r.backend.saves
        st.counter_bits = 8  # width change: a state change although the raw value is unchanged
        await r.wait(lambda: r.rt.state.counters[3].quality == "gap")
        assert r.backend.saves > saves and r.backend.data["meters"]["3"]["gaps"] >= 1
    finally:
        await r.stop()
