"""Owner-approved pulse-rate estimator (docs/design.md section 15, "Rate estimator"): pure ledger-level behaviour.

Time is a fake monotonic clock (``Sample.mono``); nothing here sleeps.  The estimate is derived ONLY from accepted,
committed observations: count increase / observed elapsed time since the previous detected increase or fresh baseline;
after a full window without a detected increase the first later successful sample publishes exactly 0.
"""

import math

import pytest

from custom_components.quido_spinel.metering import (
    MeterLedger,
    MeterTracker,
    Sample,
    derived_flow_m3h,
    derived_power_w,
)

WINDOW = 60.0


def tracker(window=None, max_gap=None, **ledger):
    led = MeterLedger(fingerprint="0254-1", channel=3, **ledger)
    kw = {}
    if window is not None:
        kw["rate_window_s"] = window
    if max_gap is not None:
        kw["max_gap_s"] = max_gap
    return MeterTracker(led, max_rate_hz=1000.0, **kw)


def s(raw, mono, bits=32):
    return Sample(raw=raw, bits=bits, runtime_s=int(mono), mono=float(mono), wall=float(mono))


def feed(t, raw, mono):
    sample = s(raw, mono)
    obs = t.observe(sample)
    t.commit(obs, sample)
    return obs


def run(t, points):
    """points: [(mono, raw)] -> list of published rates."""
    return [feed(t, raw, mono).rate_pps for mono, raw in points]


# ---------------------------------------------------------------- baseline / unknown / timeout zero


def test_the_first_valid_read_is_a_baseline_with_unknown_rate():
    t = tracker()
    assert feed(t, 1000, 0).rate_pps is None


def test_unchanged_polls_are_unknown_not_zero_until_the_full_window_passes():
    t = tracker()
    rates = run(t, [(0, 10), (5, 10), (30, 10), (59.9, 10)])
    assert rates == [None, None, None, None]


def test_zero_is_published_exactly_at_the_window_and_at_the_next_successful_read():
    t = tracker()
    run(t, [(0, 10), (55, 10)])
    assert feed(t, 10, 60).rate_pps == 0.0  # exactly the window: timeout
    assert feed(t, 10, 65).rate_pps == 0.0


def test_zero_is_published_at_the_first_successful_read_after_the_window_even_if_late():
    t = tracker()
    run(t, [(0, 10), (50, 10)])
    assert feed(t, 10, 71.3).rate_pps == 0.0


def test_one_second_before_the_window_is_still_unknown():
    t = tracker()
    run(t, [(0, 10)])
    assert feed(t, 10, 59.0).rate_pps is None


# ---------------------------------------------------------------- estimation


def test_first_change_after_a_fresh_baseline_starts_an_estimate_from_the_baseline_time():
    t = tracker()
    feed(t, 100, 0)
    obs = feed(t, 110, 10)  # 10 counts / 10 s
    assert obs.rate_pps == pytest.approx(1.0)


def test_multiple_increments_between_reads_are_aggregated_not_assumed_single():
    t = tracker()
    feed(t, 0, 0)
    assert feed(t, 7, 5).rate_pps == pytest.approx(7 / 5)


def test_a_single_increment_is_one_over_the_elapsed_time():
    t = tracker()
    feed(t, 0, 0)
    assert feed(t, 1, 5).rate_pps == pytest.approx(0.2)


def test_the_estimate_uses_the_previous_detected_increase_as_anchor_and_holds_over_zero_polls():
    t = tracker()
    feed(t, 0, 0)
    feed(t, 1, 5)
    rates = run(t, [(10, 1), (15, 1), (20, 1)])
    assert rates == [pytest.approx(1 / 10), pytest.approx(1 / 15), pytest.approx(1 / 20)]  # rolling: counts / elapsed since baseline
    # next increase at 25: 3 counts detected since the baseline at t=0 -> 3 / 25 s
    assert feed(t, 3, 25).rate_pps == pytest.approx(2 / 25 + 1 / 25)


def test_polls_without_change_never_shorten_the_denominator():
    t = tracker()
    feed(t, 0, 0)
    feed(t, 1, 5)
    for m in range(10, 50, 5):
        feed(t, 1, m)
    assert feed(t, 2, 50).rate_pps == pytest.approx(2 / 50)


def test_hold_expires_a_full_window_after_the_last_detected_increase_then_zero():
    t = tracker()
    feed(t, 0, 0)
    feed(t, 1, 5)
    assert feed(t, 1, 64).rate_pps == pytest.approx(1 / 60)  # 59 s after the last detected increase: still in the window
    assert feed(t, 1, 65).rate_pps == 0.0  # 60 s: the detected count left the window


def test_first_change_after_a_timeout_zero_is_measured_from_the_zero_baseline_not_old_data():
    t = tracker()
    feed(t, 0, 0)
    assert feed(t, 0, 60).rate_pps == 0.0  # zero published at the poll at t=60 (anchor reset to 60)
    obs = feed(t, 1, 70)  # the window is already covered: first count after a zero = 1 / W
    assert obs.rate_pps == pytest.approx(1 / 60)


def test_a_late_increase_after_a_long_quiet_time_is_not_divided_by_an_ancient_anchor():
    t = tracker()
    feed(t, 0, 0)
    feed(t, 0, 60)  # zero; anchor 60
    for m in range(65, 125, 5):
        feed(t, 0, m)  # stays zero; the anchor is renewed by the zero publications
    obs = feed(t, 4, 125)
    assert obs.rate_pps == pytest.approx(4 / 60)  # window covered: n / W, never n / a short elapsed


def test_quantisation_a_sparse_signal_is_bracketed_by_the_poll_interval():
    # 12 W on a 2000 pulses/kWh meter: 1 pulse every 150 s; poll 5 s
    t = tracker(window=300)
    feed(t, 0, 0)
    est = feed(t, 1, 150).rate_pps  # pulse seen at the poll covering t=147..150
    assert est == pytest.approx(1 / 150)
    assert derived_power_w(est, 2000) == pytest.approx(12.0)
    # the true interval could be 145..155 s: +-3.4 % quantisation, documented, never claimed exact
    assert derived_power_w(1 / 155, 2000) == pytest.approx(11.61, abs=0.01)
    assert derived_power_w(1 / 145, 2000) == pytest.approx(12.41, abs=0.01)


def test_a_120_second_window_can_report_zero_between_150_second_pulses():
    t = tracker(window=120)
    feed(t, 0, 0)
    feed(t, 1, 150)  # a 12 W / 2000 pulses per kWh pulse interval
    assert feed(t, 1, 269).rate_pps == pytest.approx(1 / 120)  # covered at once: 1 / W
    assert feed(t, 1, 270).rate_pps == 0.0  # timeout zero is an estimate, not proof of zero power


def test_the_window_is_configurable_per_tracker():
    short, long_ = tracker(window=10), tracker(window=120)
    for t in (short, long_):
        feed(t, 0, 0)
    assert feed(short, 0, 10).rate_pps == 0.0
    assert feed(long_, 0, 10).rate_pps is None


def test_two_trackers_are_independent():
    a, b = tracker(), tracker()
    feed(a, 0, 0)
    feed(b, 0, 0)
    feed(a, 5, 5)
    assert feed(b, 0, 60).rate_pps == 0.0
    assert a.rate_pps == pytest.approx(1.0)


# ---------------------------------------------------------------- units (coefficients 400/1000/2000)


@pytest.mark.parametrize("coef", [400, 1000, 2000])
def test_power_in_watt_for_the_three_supported_coefficients(coef):
    rate = 1 / 10  # 1 count per 10 s
    assert derived_power_w(rate, coef) == pytest.approx(3_600_000 * rate / coef)


def test_default_coefficient_1000_one_count_per_second_is_3600_watt():
    assert derived_power_w(1.0, 1000) == pytest.approx(3600.0)


def test_gas_flow_in_m3_per_hour():
    assert derived_flow_m3h(0.5, 100) == pytest.approx(3600 * 0.5 / 100)


# ---------------------------------------------------------------- unsafe boundaries


def test_a_gap_resets_the_estimator_to_unknown_and_a_new_baseline():
    t = tracker()
    feed(t, 0, 0)
    assert feed(t, 5, 5).rate_pps == pytest.approx(1.0)
    obs = feed(t, 1_000_000_000, 10)  # implausible increment -> gap
    assert obs.quality == "gap" and obs.rate_pps is None
    assert feed(t, 1_000_000_001, 11).rate_pps == pytest.approx(1.0)  # baseline at t=10, +1 in 1 s


def test_uptime_going_backwards_is_a_reset_and_never_bridged():
    t = tracker()
    feed(t, 0, 100)
    feed(t, 5, 105)
    sample = Sample(raw=50, bits=32, runtime_s=2, mono=110.0, wall=110.0)
    obs = t.observe(sample)
    t.commit(obs, sample)
    assert obs.reason == "reset" and obs.rate_pps is None


def test_exact_provable_wrap_yields_the_positive_increment_rate():
    t = MeterTracker(MeterLedger(fingerprint="0254-1", channel=3), max_rate_hz=50.0)  # 8-bit: needs a tight bound
    f = lambda raw, m: feed_bits(t, raw, m, 8)  # noqa: E731
    f(250, 0)
    obs = f(4, 2)  # 250 -> 4 = 10 counts in 2 s (uptime continuous)
    assert obs.reason == "wrap" and obs.rate_pps == pytest.approx(5.0)


def feed_bits(t, raw, mono, bits):
    sample = s(raw, mono, bits)
    obs = t.observe(sample)
    t.commit(obs, sample)
    return obs


def test_an_observation_that_was_not_committed_is_not_evidence():
    t = tracker()
    feed(t, 0, 0)
    sample = s(9, 5)
    t.observe(sample)  # save failed: commit() is never called
    assert t.rate_pps is None
    # the old consistent checkpoint continues; the next committed sample covers both intervals
    assert feed(t, 9, 10).rate_pps == pytest.approx(0.9)


def test_reset_rate_forgets_all_timing_and_needs_a_new_baseline():
    t = tracker()
    feed(t, 0, 0)
    feed(t, 5, 5)
    t.reset_rate()
    assert t.rate_pps is None
    assert feed(t, 9, 10).rate_pps is None  # first sample after a reset is only the baseline, delta ignored
    assert feed(t, 11, 12).rate_pps == pytest.approx(1.0)


def test_reset_rate_does_not_touch_the_ledger_or_totals():
    t = tracker()
    feed(t, 0, 0)
    feed(t, 5, 5)
    before = t.ledger
    t.reset_rate()
    assert t.ledger == before and t.ledger.total_pulses == 5


def test_after_a_reset_zero_is_still_only_published_after_a_full_window_of_continuous_reads():
    t = tracker()
    feed(t, 0, 0)
    feed(t, 0, 50)
    t.reset_rate()
    assert feed(t, 0, 55).rate_pps is None  # baseline at 55
    assert feed(t, 0, 114).rate_pps is None
    assert feed(t, 0, 115).rate_pps == 0.0


# ---------------------------------------------------------------- clock / cadence robustness


def test_a_poll_gap_longer_than_the_continuity_limit_is_a_new_baseline_never_a_false_zero():
    t = tracker(max_gap=14.0)
    feed(t, 0, 0)
    feed(t, 0, 5)
    obs = feed(t, 0, 200)  # polling was not continuous: nothing is known about the hole
    assert obs.rate_pps is None
    for m in range(210, 260, 10):  # continuous polling again, anchor = the post-hole baseline at t=200
        assert feed(t, 0, m).rate_pps is None
    assert feed(t, 0, 259).rate_pps is None
    assert feed(t, 0, 260).rate_pps == 0.0


def test_a_change_after_a_continuity_hole_is_not_estimated_across_the_hole():
    t = tracker(max_gap=14.0)
    feed(t, 0, 0)
    assert feed(t, 3, 100).rate_pps is None  # counts are in the ledger total, but no rate across the hole
    assert feed(t, 5, 105).rate_pps == pytest.approx(2 / 5)


def test_jittered_cadence_uses_real_elapsed_time():
    t = tracker()
    feed(t, 0, 0)
    assert feed(t, 3, 5.7).rate_pps == pytest.approx(3 / 5.7)


def test_a_non_advancing_or_backwards_monotonic_sample_never_divides_by_zero_or_negative_time():
    t = tracker()
    feed(t, 0, 10)
    obs = feed(t, 2, 10)  # same instant but counts changed
    assert obs.rate_pps is None
    obs = feed(t, 4, 9)  # clock stepped back
    assert obs.rate_pps is None
    assert feed(t, 6, 11).rate_pps == pytest.approx(1.0)  # re-anchored at the backwards sample (t=9)


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_non_finite_time_never_produces_a_rate(bad):
    t = tracker()
    feed(t, 0, 0)
    sample = Sample(raw=3, bits=32, runtime_s=1, mono=bad, wall=1.0)
    obs = t.observe(sample)
    t.commit(obs, sample)
    assert obs.rate_pps is None


# ---------------------------------------------------------------- total unaffected


def test_the_total_and_converted_total_are_identical_to_the_pure_ledger_arithmetic():
    t = tracker(unit_kind="energy", coefficient=1000.0)
    feed(t, 0, 0)
    feed(t, 4, 5)
    feed(t, 4, 70)
    feed(t, 10, 75)
    assert t.ledger.total_pulses == 10
    assert t.ledger.unit_total == pytest.approx(0.01)


def test_estimator_arguments_are_validated():
    ledger = MeterLedger(fingerprint="0254-1", channel=3)
    for bad in (0, -1, math.nan, math.inf, True, "60"):
        with pytest.raises(ValueError):
            MeterTracker(ledger, rate_window_s=bad)
