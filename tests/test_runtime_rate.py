"""Pulse-rate estimator through the real DeviceRuntime against the loopback simulator (no real device).

Time: a fake monotonic clock (and a coherent fake wall clock) is injected through the runtime's ``mono``/``wall``
seams; each counter read is triggered explicitly with ``_read_counters`` so nothing depends on real sleeps.  The
periodic counter timer (5 s real) never fires within a test.  The simulator's counter and uptime are set by the
test.  Hardware writes are asserted absent.
"""

import asyncio

import pytest

from custom_components.quido_spinel import runtime as rtmod
from custom_components.quido_spinel.metering import derived_flow_m3h, derived_power_w
from custom_components.quido_spinel.runtime import CounterConfig, InputConfig
from tests.test_runtime import Rig, sim_state

RETRIES = rtmod.READ_RETRIES
STEP = 5.0  # the nominal counter poll interval; continuous polling never exceeds the continuity limit (~11.5 s)


class FakeTime:
    def __init__(self) -> None:
        self.now = 10_000.0

    def mono(self) -> float:
        return self.now

    def wall(self) -> float:
        return 1_800_000_000.0 + self.now


@pytest.fixture
def clock(monkeypatch):
    ft = FakeTime()
    real_init = rtmod.DeviceRuntime.__init__

    def init(self, *args, **kwargs):
        kwargs.setdefault("wall", ft.wall)
        kwargs.setdefault("mono", ft.mono)
        real_init(self, *args, **kwargs)

    monkeypatch.setattr(rtmod.DeviceRuntime, "__init__", init)
    return ft


def cnt(window=None, coef=1000.0, kind="energy"):
    kw = {} if window is None else {"rate_window_s": window}
    return InputConfig(
        profile="counter",
        counter=CounterConfig(unit_kind=kind, coefficient=coef, max_rate_hz=1e5, generation=1, **kw),
    )


def state32(**kw):
    st = sim_state(**kw)
    st.counter_bits = 32
    return st


async def make(clock, inputs, state=None, **kw):
    r = Rig(state=state or state32(), inputs=inputs, poll=3600, counter_poll_interval=5, **kw)
    await r.start()
    return r


async def read(r, clock, dt=STEP):
    clock.now += dt
    await r.rt._read_counters()


async def run(r, clock, seconds):
    for _ in range(int(seconds / STEP)):
        await read(r, clock)


def view(r, ch=3):
    return r.rt.state.counters[ch]


def n_req(r, inst):
    return sum(1 for q in r.sim.requests if q[0] == inst)


# ----------------------------------------------------------------------------- baseline behaviour


async def test_a_counter_that_does_not_move_is_unknown_not_zero_after_one_unchanged_poll(clock):
    r = await make(clock, {3: cnt()})
    try:
        assert view(r).rate_pps is None  # the bootstrap read is the baseline
        await read(r, clock)
        assert view(r).rate_pps is None  # the previous behaviour published 0 here, after 5 s
    finally:
        await r.stop()


async def test_zero_only_after_the_full_default_window_of_successful_reads(clock):
    r = await make(clock, {3: cnt()})
    try:
        await run(r, clock, 55)
        assert view(r).rate_pps is None
        await read(r, clock)  # exactly 60 s after the baseline
        assert view(r).rate_pps == 0.0
        assert view(r).total_pulses == 0
    finally:
        await r.stop()


async def test_the_default_window_is_60_seconds_for_a_config_without_the_option(clock):
    assert CounterConfig().rate_window_s == 60


async def test_estimate_from_increments_with_aggregation_hold_and_timeout(clock):
    st = state32()
    r = await make(clock, {3: cnt()}, st)
    try:
        st.counters[2] += 7  # seven counts between two reads: aggregated, not one pulse
        await read(r, clock)
        assert view(r).rate_pps == pytest.approx(7 / 5)
        assert view(r).total_pulses == 7
        await run(r, clock, 50)  # warm-up: the held count decays as counts / elapsed (t=55)
        assert view(r).rate_pps == pytest.approx(7 / 55)
        await run(r, clock, 5)  # t=60: the window is covered, the count detected at t=5 is still inside
        assert view(r).rate_pps == pytest.approx(7 / 60)
        await read(r, clock)  # t=65: 60 s after the detecting read -> timeout
        assert view(r).rate_pps == 0.0
        assert view(r).total_pulses == 7
        st.counters[2] += 1  # first change after the zero: window is full, so 1 / W
        await read(r, clock)
        assert view(r).rate_pps == pytest.approx(1 / 60)
    finally:
        await r.stop()


@pytest.mark.parametrize("coef", [400, 1000, 2000])
async def test_power_for_the_three_supported_coefficients(clock, coef):
    st = state32()
    r = await make(clock, {3: cnt(coef=coef)}, st)
    try:
        st.counters[2] += 10
        await read(r, clock)
        v = view(r)
        assert v.rate_pps == pytest.approx(2.0)
        assert derived_power_w(v.rate_pps, v.coefficient) == pytest.approx(3_600_000 * 2.0 / coef)
    finally:
        await r.stop()


async def test_flow_for_a_volume_counter(clock):
    st = state32()
    r = await make(clock, {3: cnt(coef=100.0, kind="volume")}, st)
    try:
        st.counters[2] += 5
        await read(r, clock)
        v = view(r)
        assert derived_flow_m3h(v.rate_pps, v.coefficient) == pytest.approx(3600 * 1.0 / 100.0)
    finally:
        await r.stop()


async def test_the_window_is_per_input_and_inputs_are_independent(clock):
    st = state32()
    r = await make(clock, {3: cnt(window=10), 4: cnt(window=120)}, st)
    try:
        await run(r, clock, 10)
        assert view(r, 3).rate_pps == 0.0 and view(r, 4).rate_pps is None
        st.counters[3] += 3  # only the second input moves
        await read(r, clock)
        assert view(r, 4).rate_pps == pytest.approx(3 / 15)
        assert view(r, 3).rate_pps == 0.0
        assert view(r, 3).total_pulses == 0 and view(r, 4).total_pulses == 3
    finally:
        await r.stop()


# ----------------------------------------------------------------------------- outage / unsafe boundaries


async def test_a_failed_read_drops_the_estimate_and_the_next_read_is_a_new_baseline(clock):
    st = state32()
    r = await make(clock, {3: cnt()}, st)
    try:
        st.counters[2] += 5
        await read(r, clock)
        assert view(r).rate_pps == pytest.approx(1.0)
        r.sim.drop_next = RETRIES + 1  # the 0x60 response never arrives, also not on the built-in retries
        await read(r, clock)
        assert r.rt.state.groups["counters"].available is False
        assert view(r).rate_pps is None  # the stale estimate is gone
        st.counters[2] += 4  # moved while the read was failing
        await read(r, clock)
        assert r.rt.state.groups["counters"].available is True
        assert view(r).total_pulses == 9  # the ledger still reconciles the whole increase
        assert view(r).rate_pps is None  # but no rate across the hole: this read is only the baseline
        st.counters[2] += 1
        await read(r, clock)
        assert view(r).rate_pps == pytest.approx(1 / 5)
    finally:
        await r.stop()


async def test_a_single_lost_response_that_the_built_in_retry_recovers_is_an_ordinary_successful_read(clock):
    st = state32()
    r = await make(clock, {3: cnt()}, st)
    try:
        st.counters[2] += 5
        await read(r, clock)
        assert view(r).rate_pps == pytest.approx(1.0)
        r.sim.drop_next = 1  # one lost frame, answered on the retry: no hole in the evidence, nothing unavailable
        await read(r, clock)
        assert r.rt.state.groups["counters"].available is True
        assert view(r).rate_pps == pytest.approx(5 / 10)  # no hole: still counts / elapsed since the baseline
    finally:
        await r.stop()


async def test_no_false_zero_across_an_outage_longer_than_the_window(clock):
    r = await make(clock, {3: cnt()})
    try:
        await run(r, clock, 30)
        r.sim.drop_next = RETRIES + 1
        await read(r, clock)
        await read(r, clock, dt=40)  # recovered 75 s after the last good read before the hole
        assert view(r).rate_pps is None  # NOT 0: a full window of continuous reads has not been observed
        await run(r, clock, 55)
        assert view(r).rate_pps is None
        await read(r, clock)
        assert view(r).rate_pps == 0.0  # 60 s of verified continuous reads after the new baseline
    finally:
        await r.stop()


async def test_a_reconnect_starts_unknown_even_if_the_counter_moved_during_the_outage(clock):
    st = state32()
    r = await make(clock, {3: cnt()}, st)
    try:
        st.counters[2] += 5
        await read(r, clock)
        assert view(r).rate_pps == pytest.approx(1.0)
        st.counters[2] += 100  # during the outage
        clock.now += 30  # the outage takes (fake) time, so the plausibility bound of the ledger has a real interval
        base = r.rt.stats.reconnects
        await r.sim.drop_connection()
        await r.wait(lambda: r.rt.stats.reconnects > base and r.rt.state.ready, timeout=5)
        await r.wait(lambda: view(r).total_pulses == 105)  # the ledger reconciliation is unchanged
        assert view(r).rate_pps is None
        st.counters[2] += 2
        await read(r, clock)
        assert view(r).rate_pps is not None and view(r).total_pulses == 107
    finally:
        await r.stop()


async def test_a_poll_hole_without_a_flagged_failure_is_not_bridged(clock):
    st = state32()
    r = await make(clock, {3: cnt()}, st)
    try:
        st.counters[2] += 3
        await read(r, clock, dt=500)  # the loop stalled: far beyond the continuity limit
        assert view(r).total_pulses == 3  # counted by the unchanged ledger rules
        assert view(r).rate_pps is None  # but no rate over a hole of unknown content
        await read(r, clock, dt=500)
        assert view(r).rate_pps is None  # and no false zero either
    finally:
        await r.stop()


async def test_a_save_failure_is_not_evidence_and_never_leaves_an_optimistic_rate(clock):
    st = state32()
    r = await make(clock, {3: cnt()}, st)
    try:
        st.counters[2] += 5
        await read(r, clock)
        assert view(r).rate_pps == pytest.approx(1.0)
        st.counters[2] += 5
        r.backend.fail_next = 1
        await read(r, clock)
        v = view(r)
        assert v.save_pending is True and v.total_pulses == 5  # old consistent pair stays
        assert v.rate_pps is None
        await read(r, clock)
        assert view(r).total_pulses == 10 and view(r).save_pending is False  # nothing lost or counted twice
        assert view(r).rate_pps is None  # first committed sample after the failure is only a baseline
        st.counters[2] += 2
        await read(r, clock)
        assert view(r).rate_pps == pytest.approx(2 / 5)
    finally:
        await r.stop()


async def test_a_device_reset_is_never_bridged(clock):
    st = state32()
    st.uptime = 5000
    r = await make(clock, {3: cnt()}, st)
    try:
        st.counters[2] += 5
        await read(r, clock)
        assert view(r).rate_pps == pytest.approx(1.0)
        st.uptime = 3  # the Quido rebooted: uptime went backwards
        st.counters[2] = 7
        await read(r, clock)
        assert view(r).reason == "reset" and view(r).rate_pps is None
        st.counters[2] += 1
        await read(r, clock)
        assert view(r).rate_pps == pytest.approx(1 / 5)  # the reset read is the new baseline
    finally:
        await r.stop()


async def test_a_counter_mode_change_on_the_device_resets_the_estimator(clock):
    st = state32()
    r = await make(clock, {3: cnt()}, st)
    try:
        st.counters[2] += 5
        await read(r, clock)
        assert view(r).rate_pps == pytest.approx(1.0)
        r.rt._modes[3] = 0b01 if r.rt._modes.get(3) != 0b01 else 0b10  # as seen by a changed 0x6B readback
        await read(r, clock)
        assert view(r).reason == "mode" and view(r).rate_pps is None
    finally:
        await r.stop()


async def test_disabling_and_re_enabling_the_child_restarts_the_estimate(clock):
    st = state32()
    r = await make(clock, {3: cnt()}, st)
    try:
        st.counters[2] += 5
        await read(r, clock)
        assert view(r).rate_pps == pytest.approx(1.0)
        r.rt.set_input_enabled(3, False)
        r.rt.set_input_enabled(3, True)
        assert r.rt._trackers[3].rate_pps is None
    finally:
        await r.stop()


# ----------------------------------------------------------------------------- no side effects


async def test_estimating_adds_no_traffic_no_store_writes_and_no_hardware_writes(clock):
    st = state32()
    r = await make(clock, {3: cnt()}, st)
    try:
        await read(r, clock)
        saves, reqs60, reqsf1 = r.backend.saves, n_req(r, 0x60), n_req(r, 0xF1)
        await run(r, clock, 60)  # includes the timeout zero publication
        assert view(r).rate_pps == 0.0
        assert r.backend.saves == saves  # a no-delta read and the timeout zero write nothing
        assert (n_req(r, 0x60), n_req(r, 0xF1)) == (reqs60 + 12, reqsf1 + 12)  # one 0x60 + one 0xF1 per read, as before
        assert r.sim.writes == []
        assert all(k in ("meters",) or True for k in (r.backend.data or {}))
        assert "rate" not in str(r.backend.data).lower()  # the estimator state is RAM only
    finally:
        await r.stop()


async def test_total_and_converted_total_equal_the_ledger_arithmetic_whatever_the_rate(clock):
    st = state32()
    r = await make(clock, {3: cnt(coef=2000.0)}, st)
    try:
        for add in (3, 0, 0, 12, 0, 5):
            st.counters[2] += add
            await read(r, clock)
        v = view(r)
        assert v.total_pulses == 20
        assert v.unit_total == pytest.approx(20 / 2000.0)
    finally:
        await r.stop()


async def test_no_task_survives_stop(clock):
    r = await make(clock, {3: cnt()})
    await read(r, clock)
    await r.stop()
    await asyncio.sleep(0)
    left = [t for t in asyncio.all_tasks() if (t.get_name() or "").startswith("quido") and not t.done()]
    assert left == []


async def test_the_periodic_counter_timer_with_the_real_clock_never_publishes_zero_for_unchanged_polls():
    """No injected clock: the production timer and monotonic clock. Several unchanged polls << 60 s stay unknown."""
    r = Rig(state=state32(), inputs={3: cnt()}, poll=3600, counter_poll_interval=0.02)
    await r.start()
    try:
        start = n_req(r, 0x60)
        await r.wait(lambda: n_req(r, 0x60) >= start + 4)
        assert view(r).rate_pps is None  # the previous behaviour was 0.0 after the first unchanged poll
        assert view(r).total_pulses == 0
    finally:
        await r.stop()
