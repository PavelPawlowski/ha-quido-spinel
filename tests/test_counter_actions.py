"""Fix cycle 01: HA-side counter initial offset / manual adjustment / reset-total (never a hardware write)."""

import pytest

from custom_components.quido_spinel.metering import ActionError, MeterLedger, MeterTracker, Sample
from custom_components.quido_spinel.runtime import CounterConfig, InputConfig
from tests.fake_store import FakeBackend
from tests.test_runtime import Rig, sim_state
from tests.ha.sample_clock import sample_clock  # noqa: F401  (tests-only deterministic sampling wall clock)


def tracker(**kw):
    led = MeterLedger("0254-1", 3, unit_kind=kw.pop("unit_kind", "energy"), coefficient=kw.pop("coefficient", 1000.0), **kw)
    return MeterTracker(led, max_rate_hz=1000)


def counted(t, pulses):
    s0 = Sample(raw=0, bits=16, runtime_s=10, mono=0, wall=0)
    t.commit(t.observe(s0), s0)
    s1 = Sample(raw=pulses, bits=16, runtime_s=40, mono=30, wall=30)
    t.commit(t.observe(s1), s1)


def test_initial_offset_adds_the_starting_reading_once_and_keeps_pulse_totals():
    t = tracker()
    counted(t, 500)
    led, applied = t.apply_action("initial_offset", 1234.5, "op1")
    assert applied and led.unit_total == pytest.approx(1234.5 + 0.5) and led.total_pulses == 500
    assert led.offset_applied and led.raw_checkpoint == t.ledger.raw_checkpoint
    t.ledger = led
    with pytest.raises(ActionError) as err:
        t.apply_action("initial_offset", 10, "op2")
    assert err.value.code == "offset_already_applied"


def test_repeating_the_same_confirmation_is_idempotent():
    t = tracker()
    led, applied = t.apply_action("adjust", 77.0, "same")
    t.ledger = led
    again, applied2 = t.apply_action("adjust", 99.0, "same")
    assert applied and not applied2 and again == led and again.unit_total == 77.0
    assert led.manual_adjustments == 1


def test_adjust_sets_the_converted_reading_without_touching_native_pulses_and_reset_clears_both():
    t = tracker()
    counted(t, 2000)
    led, _ = t.apply_action("adjust", 12.0, "a")
    assert led.unit_total == 12.0 and led.total_pulses == 2000 and led.manual_adjustments == 1
    t.ledger = led
    led, _ = t.apply_action("reset_total", None, "r")
    assert led.unit_total == 0.0 and led.total_pulses == 0 and led.resets == 1
    assert led.raw_checkpoint == 2000  # the hardware checkpoint is never changed: no double count after reset
    t.ledger = led
    s = Sample(raw=2300, bits=16, runtime_s=70, mono=60, wall=60)
    obs = t.observe(s)
    assert obs.increment == 300 and obs.ledger.total_pulses == 300


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -1.0, True, "5", None])
def test_values_are_finite_non_negative_numbers(bad):
    with pytest.raises(ActionError) as err:
        tracker().apply_action("adjust", bad, "x")
    assert err.value.code == "invalid_value"


def test_unit_actions_need_a_configured_unit_but_reset_does_not_and_unknown_actions_fail():
    t = tracker(unit_kind=None, coefficient=None)
    for action in ("initial_offset", "adjust"):
        with pytest.raises(ActionError) as err:
            t.apply_action(action, 1.0, "o")
        assert err.value.code == "no_unit"
    led, applied = t.apply_action("reset_total", None, "o")
    assert applied
    with pytest.raises(ActionError):
        t.apply_action("write_hardware_counter", 1, "o")


def test_ledger_roundtrip_keeps_the_operation_ids():
    t = tracker()
    led, _ = t.apply_action("adjust", 3.0, "abc")
    assert MeterLedger.from_dict(led.to_dict()).applied_ops == ("abc",) == led.applied_ops


def test_applied_ops_history_is_bounded():
    t = tracker()
    for i in range(40):
        t.ledger, _ = t.apply_action("adjust", float(i), f"op{i}")
    assert len(t.ledger.applied_ops) <= 16 and t.ledger.applied_ops[-1] == "op39"


async def counter_rig(**kw):
    st = sim_state()
    st.counters[2] = 500
    r = Rig(state=st, inputs={3: InputConfig(profile="counter", counter=CounterConfig(unit_kind="energy", coefficient=1000.0, max_rate_hz=20000))}, **kw)
    await r.start()
    return r, st


async def test_runtime_action_is_saved_atomically_with_the_checkpoint_and_published(sample_clock):
    r, st = await counter_rig()
    try:
        await r.rt.counter_action(3, "initial_offset", 100.0, "op-1")
        saved = r.backend.data["meters"]["3"]
        assert saved["unit_total"] == pytest.approx(100.0) and saved["raw_checkpoint"] == 500 and saved["offset_applied"]
        assert r.rt.state.counters[3].unit_total == pytest.approx(100.0)
        st.counters[2] = 560
        await r.rt.poll_now()  # later pulses keep adding on top of the offset
        assert r.rt.state.counters[3].unit_total == pytest.approx(100.06)
        assert r.sim.writes == [] and 0x6A not in {x[0] for x in r.sim.requests} and 0x61 not in {x[0] for x in r.sim.requests}
    finally:
        await r.stop()


async def test_runtime_save_failure_applies_nothing_and_a_retry_applies_exactly_once():
    r, st = await counter_rig()
    try:
        r.backend.fail_next = 1
        from custom_components.quido_spinel.runtime import CounterActionFailed

        with pytest.raises(CounterActionFailed) as err:
            await r.rt.counter_action(3, "adjust", 55.0, "op-9")
        assert err.value.code == "store_failed" and r.rt.state.counters[3].unit_total == 0.0
        await r.rt.counter_action(3, "adjust", 55.0, "op-9")
        await r.rt.counter_action(3, "adjust", 55.0, "op-9")  # repeated confirmation
        assert r.rt.state.counters[3].unit_total == 55.0
        assert r.backend.data["meters"]["3"]["manual_adjustments"] == 1
    finally:
        await r.stop()


async def test_action_survives_a_restart_and_is_not_applied_twice():
    r, st = await counter_rig()
    await r.rt.counter_action(3, "initial_offset", 10.0, "o1")
    data = r.backend.data
    await r.stop()
    r2 = Rig(state=st, inputs=r.inputs, data=data)
    await r2.start()
    try:
        assert r2.rt.state.counters[3].unit_total == pytest.approx(10.0)
        from custom_components.quido_spinel.runtime import CounterActionFailed

        with pytest.raises(CounterActionFailed) as err:
            await r2.rt.counter_action(3, "initial_offset", 10.0, "o2")
        assert err.value.code == "offset_already_applied"
    finally:
        await r2.stop()


async def test_action_on_a_non_counter_or_unavailable_channel_is_refused():
    r, _ = await counter_rig()
    try:
        from custom_components.quido_spinel.runtime import CounterActionFailed

        with pytest.raises(CounterActionFailed) as err:
            await r.rt.counter_action(1, "reset_total", None, "x")
        assert err.value.code == "counter_unavailable"
    finally:
        await r.stop()
