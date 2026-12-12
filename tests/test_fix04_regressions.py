"""Fix cycle 04: an unrepresentable converted increment must be an explicit quality gap (QA03)."""

import math

from custom_components.quido_spinel.metering import MeterLedger, MeterTracker, Sample, derived_flow_m3h, derived_power_w


def overflow_tracker():
    led = MeterLedger("t", 1, unit_kind="energy", coefficient=1e-308, unit_total=1e308, bits=16, raw_checkpoint=0, runtime_s=10, wall=0.0)
    return MeterTracker(led, 100)


def test_precondition_really_overflows_the_converted_increment():
    assert not math.isfinite(1e308 + 100 / 1e-308)


def test_unrepresentable_conversion_is_a_recorded_gap_with_atomic_native_progress():
    t = overflow_tracker()
    obs = t.observe(Sample(raw=100, bits=16, runtime_s=20, mono=10, wall=10))
    led = obs.ledger
    assert obs.quality == "gap" and obs.reason == "conversion" and led.quality == "gap" and led.last_reason == "conversion"
    assert led.gaps == 1  # counted as a data gap
    assert led.unit_total == 1e308 and math.isfinite(led.unit_total)  # finite history retained
    assert led.total_pulses == 100 and led.raw_checkpoint == 100  # native pulses and checkpoint advance together
    assert obs.increment == 100 and obs.rate_pps == obs.rate_pps  # native interval itself stays valid
    nxt = Sample(raw=150, bits=16, runtime_s=30, mono=20, wall=20)
    t.commit(obs, Sample(raw=100, bits=16, runtime_s=20, mono=10, wall=10))
    assert t.observe(nxt).ledger.total_pulses == 150  # continues from the advanced checkpoint, nothing lost/doubled


def test_derived_converted_measurements_are_unknown_when_not_finite():
    assert derived_power_w(1e300, 1e-308) is None
    assert derived_flow_m3h(1e300, 1e-308) is None
    assert derived_power_w(1.0, 1000.0) == 3600.0


def test_a_normal_interval_is_unchanged_and_quality_ok():
    t = MeterTracker(MeterLedger("t", 1, unit_kind="energy", coefficient=1000.0, bits=16, raw_checkpoint=0, runtime_s=10, wall=0.0), 100)
    obs = t.observe(Sample(raw=100, bits=16, runtime_s=20, mono=10, wall=10))
    assert obs.quality == "ok" and obs.reason == "ok" and obs.ledger.unit_total == 0.1 and obs.ledger.gaps == 0
