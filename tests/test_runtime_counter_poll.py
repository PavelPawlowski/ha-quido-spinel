"""Independent hardware-counter polling (approved scope item 4).  Loopback simulator only; timing is real but tiny."""

import asyncio

from custom_components.quido_spinel.runtime import CounterConfig
from custom_components.quido_spinel.runtime import InputConfig
from tests.test_runtime import Rig, sim_state

CNT = lambda: InputConfig(profile="counter", counter=CounterConfig(unit_kind="energy", coefficient=1000.0, max_rate_hz=1e5))  # noqa: E731


def n_req(r, inst):
    return sum(1 for q in r.sim.requests if q[0] == inst)


async def test_counters_are_read_on_their_own_interval_independent_of_the_general_cycle():
    st = sim_state()
    r = Rig(state=st, inputs={3: CNT()}, poll=60, counter_poll_interval=0.05)
    await r.start()
    try:
        base = n_req(r, 0x60)
        st.counters[2] = 40
        await r.wait(lambda: r.rt.state.counters[3].total_pulses == 40)
        await asyncio.sleep(0.2)
        assert n_req(r, 0x60) >= base + 3
        assert r.rt.stats.cycles == 0  # the general 60 s cycle never ran
    finally:
        await r.stop()


async def test_the_general_cycle_no_longer_reads_counters():
    r = Rig(state=sim_state(), inputs={3: CNT()}, poll=0.05, counter_poll_interval=60)
    await r.start()
    try:
        base = n_req(r, 0x60)
        await r.wait(lambda: r.rt.stats.cycles >= 3)
        assert n_req(r, 0x60) == base
    finally:
        await r.stop()


async def test_no_active_counter_means_no_periodic_counter_traffic_at_all():
    r = Rig(state=sim_state(), inputs={}, poll=60, counter_poll_interval=0.02)
    await r.start()
    try:
        base = {i: n_req(r, i) for i in (0x60, 0xF1, 0x6B)}
        await asyncio.sleep(0.3)
        assert {i: n_req(r, i) for i in (0x60, 0xF1, 0x6B)} == base
    finally:
        await r.stop()


async def test_only_the_configured_counters_are_requested_and_values_map_by_request_order():
    st = sim_state()
    st.counters[2], st.counters[4] = 500, 70
    r = Rig(state=st, inputs={5: CNT(), 3: CNT()}, poll=60, counter_poll_interval=0.05)
    await r.start()
    try:
        await r.wait(lambda: n_req(r, 0x60) >= 2)
        datas = {q[2] for q in r.sim.requests if q[0] == 0x60}
        assert datas == {bytes([3, 5])}  # explicit, ascending, C=0, never the all-form for a subset
        st.counters[2], st.counters[4] = 510, 75
        await r.wait(lambda: r.rt.state.counters[3].total_pulses == 10 and r.rt.state.counters[5].total_pulses == 5)
    finally:
        await r.stop()


async def test_every_input_configured_uses_the_all_counters_form():
    st = sim_state(n_in=3)
    r = Rig(state=st, inputs={1: CNT(), 2: CNT(), 3: CNT()}, poll=60, counter_poll_interval=0.05)
    await r.start()
    try:
        await r.wait(lambda: n_req(r, 0x60) >= 2)
        assert {q[2] for q in r.sim.requests if q[0] == 0x60} == {b"\x00"}
    finally:
        await r.stop()


async def test_a_counter_read_carries_the_runtime_uptime_for_reboot_detection():
    r = Rig(state=sim_state(), inputs={3: CNT()}, poll=60, counter_poll_interval=0.05)
    await r.start()
    try:
        base = n_req(r, 0xF1)
        await r.wait(lambda: n_req(r, 0xF1) >= base + 2)
        assert n_req(r, 0x60) >= 3
    finally:
        await r.stop()


async def test_thirteen_of_thirty_active_counters_are_requested_as_exactly_those_thirteen():
    st = sim_state(n_in=30)
    active = [1, 2, 4, 5, 7, 9, 11, 14, 20, 22, 25, 28, 30]
    for ch in active:
        st.counters[ch - 1] = ch * 10
    r = Rig(state=st, inputs={ch: CNT() for ch in active}, poll=60, counter_poll_interval=0.05)
    await r.start()
    try:
        await r.wait(lambda: n_req(r, 0x60) >= 2)
        assert {q[2] for q in r.sim.requests if q[0] == 0x60} == {bytes(active)}
        assert all(not (b & 0xC0) for q in r.sim.requests if q[0] == 0x60 for b in q[2])  # C=0, reserved bit 0
        st.counters[29] += 5
        await r.wait(lambda: r.rt.state.counters[30].total_pulses == 5 and r.rt.state.counters[1].total_pulses == 0)
    finally:
        await r.stop()
