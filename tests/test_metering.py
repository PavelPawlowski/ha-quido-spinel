"""A14: hardware counter ledger - baseline, wrap, reset, ambiguity, rate, coefficient epochs."""

import math

import pytest

from custom_components.quido_spinel.metering import (
    LedgerSchemaError,
    MeterLedger,
    MeterTracker,
    Sample,
    derived_flow_m3h,
    derived_power_w,
)


def tracker(**kw):
    ledger = MeterLedger(fingerprint="0254-1", channel=3, **kw.pop("ledger", {}))
    return MeterTracker(ledger, max_rate_hz=kw.pop("max_rate_hz", 50.0))


def s(raw, mono, runtime=None, bits=16, wall=None):
    return Sample(raw=raw, bits=bits, runtime_s=runtime, mono=mono, wall=mono if wall is None else wall)


def commit(t, sample):
    obs = t.observe(sample)
    t.commit(obs, sample)
    return obs


def test_first_reading_is_a_baseline_not_a_lifetime_total():
    t = tracker()
    obs = commit(t, s(41_000, 0, 100))
    assert obs.reason == "baseline" and obs.increment is None
    assert t.ledger.raw_checkpoint == 41_000 and t.ledger.total_pulses == 0


def test_positive_delta_adds_to_total_and_reports_period():
    t = tracker()
    commit(t, s(100, 0, 100))
    obs = commit(t, s(130, 30, 130))
    assert (obs.reason, obs.increment, obs.quality) == ("ok", 30, "ok")
    assert t.ledger.total_pulses == 30 and t.ledger.raw_checkpoint == 130
    assert obs.period_s == 30 and obs.rate_pps == 1.0


def test_uncommitted_observation_never_changes_state_and_next_read_does_not_double_count():
    t = tracker()
    commit(t, s(100, 0, 100))
    t.observe(s(150, 30, 130))  # store save failed -> commit() never called
    assert t.ledger.total_pulses == 0 and t.ledger.raw_checkpoint == 100
    obs = commit(t, s(170, 60, 160))
    assert obs.increment == 70 and t.ledger.total_pulses == 70  # exactly once, from the old checkpoint


def test_wrap_is_accepted_only_with_uptime_continuity_and_a_provable_bound():
    t = tracker()
    commit(t, s(65_530, 0, 1000))
    obs = commit(t, s(10, 30, 1030))
    assert (obs.reason, obs.increment) == ("wrap", 16)
    assert t.ledger.total_pulses == 16


def test_drop_without_uptime_evidence_is_ambiguous_wrap_vs_reset():
    t = tracker()
    commit(t, s(65_530, 0))
    obs = commit(t, s(10, 30))
    assert obs.reason == "ambiguous" and obs.increment is None and obs.quality == "gap"
    assert t.ledger.total_pulses == 0 and t.ledger.raw_checkpoint == 10 and t.ledger.gaps == 1


def test_uptime_going_backwards_is_a_reset_even_when_the_new_raw_is_higher():
    t = tracker()
    commit(t, s(100, 0, 5000))
    commit(t, s(160, 30, 5030))
    obs = commit(t, s(9_000, 60, 12))  # rebooted, counted 9000 since: NOT a delta of 8840
    assert obs.reason == "reset" and obs.increment is None and obs.quality == "gap"
    assert t.ledger.total_pulses == 60 and t.ledger.raw_checkpoint == 9_000


def test_multiple_wrap_ambiguity_includes_a_higher_new_raw_after_a_long_outage():
    t = tracker(max_rate_hz=50)
    commit(t, s(1_000, 0, 1000))
    # 2000 s at up to 50 Hz could be > 65536 pulses: new >= old proves nothing
    obs = commit(t, s(5_000, 2_000, 3000))
    assert obs.reason == "ambiguous" and obs.increment is None
    assert t.ledger.total_pulses == 0 and t.ledger.quality == "gap"


def test_ambiguity_uses_the_larger_of_monotonic_runtime_and_wall_elapsed_time():
    t = tracker()
    commit(t, s(1_000, 0, 1000, wall=0))
    obs = commit(t, s(1_100, 30, 1030, wall=5_000))  # HA was down: wall clock says 5000 s
    assert obs.reason == "ambiguous"


def test_delta_above_the_physical_rate_bound_is_implausible_not_counted():
    t = tracker(max_rate_hz=10)
    commit(t, s(0, 0, 100))
    obs = commit(t, s(5_000, 30, 130))
    assert obs.reason == "implausible" and obs.increment is None
    assert t.ledger.total_pulses == 0 and t.ledger.raw_checkpoint == 5_000


def test_counter_width_change_restarts_the_baseline():
    t = tracker()
    commit(t, s(100, 0, 100, bits=16))
    obs = commit(t, s(5, 30, 130, bits=32))
    assert obs.reason == "width" and t.ledger.bits == 32 and t.ledger.total_pulses == 0


def test_8bit_counter_with_default_bound_is_honestly_ambiguous_on_a_30s_poll():
    t = tracker()
    commit(t, s(10, 0, 100, bits=8))
    assert commit(t, s(20, 30, 130, bits=8)).reason == "ambiguous"
    t2 = tracker(max_rate_hz=5)
    commit(t2, s(10, 0, 100, bits=8))
    assert commit(t2, s(20, 30, 130, bits=8)).reason == "ok"


def test_rate_needs_two_continuous_samples_in_this_run_and_uses_sample_time():
    ledger = MeterLedger("0254-1", 3, bits=16, raw_checkpoint=500, runtime_s=100, wall=1000.0, total_pulses=40)
    t = MeterTracker(ledger, max_rate_hz=50)
    first = commit(t, Sample(raw=560, bits=16, runtime_s=130, mono=5.0, wall=1030.0))
    assert first.increment == 60 and first.rate_pps is None  # after restart: no continuous interval yet
    second = commit(t, Sample(raw=590, bits=16, runtime_s=165, mono=40.0, wall=1065.0))
    assert second.rate_pps == pytest.approx(30 / 35)  # real sample timestamps, not the nominal poll
    assert t.ledger.total_pulses == 40 + 60 + 30


def test_gap_breaks_rate_continuity():
    t = tracker()
    commit(t, s(100, 0, 100))
    commit(t, s(110, 30, 130))
    gap = commit(t, s(5, 60, 5))  # reset
    assert gap.quality == "gap" and gap.rate_pps is None  # the estimator is dropped, never bridged
    obs = commit(t, s(15, 90, 35))
    # the gap sample is the new baseline (period unknown across it); the estimate starts from it (approved estimator)
    assert obs.increment == 10 and obs.period_s is None and obs.rate_pps == pytest.approx(10 / 30)


def test_coefficient_change_never_rewrites_history():
    t = tracker(ledger={"unit_kind": "energy", "coefficient": 1000.0})
    commit(t, s(0, 0, 100))
    commit(t, s(1000, 30, 130))
    assert t.ledger.unit_total == pytest.approx(1.0)
    led = t.reconfigure("energy", 500.0)
    assert led.unit_total == pytest.approx(1.0) and led.metrology_epoch == t.ledger.metrology_epoch + 1
    t.ledger = led
    # fix cycle 02: the interval that straddles the change is NOT converted with the new factor (the earlier
    # oracle asserted +1.0 here, which applied an ambiguous interval wholly to the new coefficient)
    commit(t, s(1500, 60, 160))
    assert t.ledger.unit_total == pytest.approx(1.0) and t.ledger.total_pulses == 1500
    commit(t, s(2000, 90, 190))
    assert t.ledger.unit_total == pytest.approx(2.0)  # +500 pulses at the new 500/unit
    assert t.ledger.total_pulses == 2000


def test_unit_kind_change_starts_a_new_unit_ledger_instead_of_mixing_units():
    t = tracker(ledger={"unit_kind": "energy", "coefficient": 1000.0, "unit_total": 12.5})
    led = t.reconfigure("volume", 100.0)
    assert led.unit_kind == "volume" and led.unit_total == 0.0 and led.unit_epoch == t.ledger.unit_epoch + 1
    with pytest.raises(ValueError):
        t.reconfigure("energy", 0)
    with pytest.raises(ValueError):
        t.reconfigure("energy", -3)
    with pytest.raises(ValueError):
        t.reconfigure("energy", float("nan"))
    with pytest.raises(ValueError):
        t.reconfigure("water", 10)


def test_derived_power_and_flow_use_dimensionally_correct_conversions():
    # 1000 pulses/kWh, 1 pulse/s -> 3.6 kW
    assert derived_power_w(1.0, 1000.0) == pytest.approx(3600.0)
    # 100 pulses/m3, 0.5 pulse/s -> 0.005 m3/s = 18 m3/h
    assert derived_flow_m3h(0.5, 100.0) == pytest.approx(18.0)
    assert derived_power_w(None, 1000.0) is None


def test_ledger_roundtrip_and_newer_schema_is_refused():
    led = MeterLedger("0254-1", 3, bits=16, raw_checkpoint=7, total_pulses=9, unit_kind="volume", coefficient=2.5)
    assert MeterLedger.from_dict(led.to_dict()) == led
    data = led.to_dict()
    data["schema_version"] = 99
    with pytest.raises(LedgerSchemaError):
        MeterLedger.from_dict(data)
    with pytest.raises(LedgerSchemaError):
        MeterLedger.from_dict({"schema_version": 1})


def test_rate_bound_validation():
    for bad in (0, -1, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            MeterTracker(MeterLedger("x", 1), max_rate_hz=bad)
    assert math.isfinite(MeterTracker(MeterLedger("x", 1)).max_rate_hz)


def test_counter_mode_change_restarts_the_metrology_baseline():
    t = tracker()
    commit(t, Sample(raw=100, bits=16, runtime_s=100, mono=0, wall=0, mode=0b11))
    ok = commit(t, Sample(raw=110, bits=16, runtime_s=130, mono=30, wall=30, mode=0b11))
    assert ok.reason == "ok" and t.ledger.mode == 0b11
    changed = commit(t, Sample(raw=500, bits=16, runtime_s=160, mono=60, wall=60, mode=0b10))
    assert changed.reason == "mode" and changed.increment is None and changed.quality == "gap"
    assert t.ledger.total_pulses == 10 and t.ledger.raw_checkpoint == 500 and t.ledger.mode == 0b10
    # unread mode (None) never invalidates a known mode
    assert commit(t, Sample(raw=510, bits=16, runtime_s=190, mono=90, wall=90)).reason == "ok"
