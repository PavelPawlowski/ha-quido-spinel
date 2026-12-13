"""Rolling rate estimator (docs/design.md section 15): detected increments over the per-input window W.

Production path only (MeterTracker.observe/commit with a fake monotonic clock; nothing sleeps)."""

import pytest

from custom_components.quido_spinel.metering import MeterLedger, MeterTracker, Sample

W = 60.0


def tracker(window=W, max_gap=14.0, poll=5.0):
    kw = {"poll_s": poll}
    return MeterTracker(MeterLedger(fingerprint="0254-1", channel=3), max_rate_hz=1000.0, rate_window_s=window, max_gap_s=max_gap, **kw)


def feed(t, raw, mono):
    sample = Sample(raw=raw, bits=32, runtime_s=int(mono), mono=float(mono), wall=float(mono))
    obs = t.observe(sample)
    t.commit(obs, sample)
    return obs


def run(t, points):
    return [feed(t, raw, mono).rate_pps for mono, raw in points]


def test_warmup_divides_by_actual_elapsed_and_whole_window_averages_detected_counts():
    t = tracker()
    out = run(t, [(0, 100), (5, 100), (10, 101), (15, 101), (20, 102)])
    assert out == [None, None, pytest.approx(1 / 10), pytest.approx(1 / 15), pytest.approx(2 / 20)]


def test_load_stops_value_decays_stepwise_then_exact_zero():
    t = tracker()
    run(t, [(0, 0)] + [(5 * i, i) for i in range(1, 13)])  # one count per read up to t=60
    assert t.rate_pps == pytest.approx(12 / 60)
    out = dict(zip(range(65, 130, 5), run(t, [(x, 12) for x in range(65, 130, 5)])))
    assert out[65] == pytest.approx(11 / 60)  # the count detected at t=5 left the window at t=65
    assert out[70] == pytest.approx(10 / 60)
    assert out[115] == pytest.approx(1 / 60)
    assert out[120] == 0.0  # the last count (t=60) expired at t=120
    assert out[125] == 0.0


# ---------------------------------------------------------------- boundaries and arithmetic (same comparison as v0.1.10)


def test_decimal_boundary_expires_exactly_like_the_frozen_timeout_expression():
    # 60.001 - 60 = 0.00099999... < 0.001 but 60.001 - 0.001 = 60.0 >= 60: the count has expired (QA6)
    t = tracker(max_gap=1000.0)
    feed(t, 0, 0.0)
    feed(t, 1, 0.001)
    for m in (10.0, 20.0, 30.0, 40.0, 50.0):
        feed(t, 1, m)
    assert feed(t, 1, 60.001).rate_pps == 0.0
    assert feed(t, 1, 65.001).rate_pps == 0.0


def test_ulp_neighbours_of_the_expiry_boundary():
    import math

    t_e, w = 0.5, 60.0
    for t, expect in ((math.nextafter(t_e + w, 0), 1 / w), (t_e + w, 0.0), (math.nextafter(t_e + w, 1e9), 0.0)):
        tr = tracker(max_gap=1000.0)
        feed(tr, 0, 0.0)
        feed(tr, 1, t_e)
        feed(tr, 1, 30.0)
        assert feed(tr, 1, t).rate_pps == pytest.approx(expect)


def test_no_pulse_is_unknown_until_the_whole_window_then_exact_zero():
    t = tracker()
    out = run(t, [(5 * i, 7) for i in range(0, 13)])
    assert out[:12] == [None] * 12 and out[12] == 0.0


def test_random_decimal_schedules_match_a_full_list_oracle_exactly():
    import random

    rng = random.Random(7)
    for window, poll in ((60.0, 5.0), (10.0, 5.0), (120.0, 1.0)):
        t = tracker(window=window, max_gap=3 * poll, poll=poll)
        now, raw, seg, floor = 0.0, 0, [], 0.0
        feed(t, 0, now)
        for _ in range(600):
            now = round(now + rng.uniform(0.6, 1.4) * poll, 3)
            n = rng.choice((0, 0, 0, 1, 1, 2))
            raw += n
            got = feed(t, raw, now).rate_pps
            if n:
                seg.append((now, n))
            if now - floor >= window:
                want = sum(i for tr, i in seg if now - tr < window) / window
            else:
                tot = sum(i for tr, i in seg)
                want = None if tot == 0 else tot / (now - floor)
            assert got == want, (window, now)


# ---------------------------------------------------------------- physical scenarios


def test_300w_2000_per_kwh_with_jitter_stays_near_300w_once_covered():
    import random

    rng = random.Random(1)
    t = tracker(poll=5.0, max_gap=14.0)
    feed(t, 0, 0.0)
    now, emitted, vals = 0.0, 0, []
    while now < 400:
        now = round(now + 5 + rng.uniform(-0.5, 0.5), 3)
        emitted = int(now / 6.0)  # 300 W at 2000/kWh = one pulse per 6 s
        vals.append((now, feed(t, emitted, now).rate_pps))
    watts = [v * 1800 for tt, v in vals if tt >= 120]  # pps -> W at 2000 pulses/kWh
    assert min(watts) >= 270 and max(watts) <= 330  # quantised to whole counts / W, never a multiple of the poll


def test_several_counts_in_one_read_after_a_covered_zero_are_divided_by_the_window():
    t = tracker()
    run(t, [(5 * i, 0) for i in range(0, 14)])
    assert t.rate_pps == 0.0
    assert feed(t, 4, 70).rate_pps == pytest.approx(4 / 60)
    assert feed(t, 5, 75).rate_pps == pytest.approx(5 / 60)  # cumulative case


def test_window_shorter_than_poll_divides_the_whole_gap_count_by_w():
    t = tracker(window=10.0, poll=60.0, max_gap=124.0)
    out = run(t, [(0, 0), (10, 0), (11, 0), (60, 1), (120, 1), (180, 2)])
    assert out == [None, 0.0, 0.0, pytest.approx(1 / 10), 0.0, pytest.approx(1 / 10)]  # W=10 reached at t=10


# ---------------------------------------------------------------- failure, gaps, overflow


def test_failed_read_makes_the_next_success_a_baseline():
    t = tracker()
    run(t, [(0, 0), (5, 1)])
    t.reset_rate()  # what the runtime does after a failed read
    assert feed(t, 10, 15).rate_pps is None  # increment of 9 is not used
    assert feed(t, 11, 20).rate_pps == pytest.approx(1 / 5)


def test_gap_sample_is_itself_the_baseline():
    t = tracker()
    run(t, [(0, 0), (5, 1)])
    assert feed(t, 0, 10).rate_pps is None  # raw went backwards without uptime continuity -> ledger gap
    assert feed(t, 1, 15).rate_pps == pytest.approx(1 / 5)


def test_gap_longer_than_g_is_a_hole_without_zero():
    t = tracker()
    run(t, [(0, 0), (5, 1)])
    assert feed(t, 1, 100).rate_pps is None
    assert feed(t, 2, 105).rate_pps == pytest.approx(1 / 5)


def test_overflow_is_fail_closed_never_drops_counts_and_recovers_after_a_clean_window():
    t = tracker(window=60.0, poll=5.0)  # cap 26
    assert t.rate_cap == 26
    feed(t, 0, 0.0)
    raw, now, vals = 0, 0.0, []
    while now < 13.4:
        now = round(now + 0.5, 3)
        raw += 1
        vals.append(feed(t, raw, now).rate_pps)
    # the dense stream (a read every 0.5 s, below the poll) overflows at the 27th increase-read
    assert t.rate_overflows[0] >= 1 and t.rate_overflows[2] is True
    assert vals[-1] is None
    n_over, _, _ = t.rate_overflows
    # a hole does not release the lock
    t.reset_rate()
    assert t.rate_overflows[2] is True and t.rate_overflows[0] == n_over
    raw += 1
    assert feed(t, raw, 100.0).rate_pps is None
    # a clean full window with sparse counts releases it with the exact detected sum
    for k in range(1, 12):
        now = 100.0 + 5 * k
        assert feed(t, raw, now).rate_pps is None  # still recovering (< W since the baseline)
    out = feed(t, raw + 1, 160.0)
    assert t.rate_overflows[2] is False
    assert out.rate_pps == pytest.approx(1 / 60)


def test_restart_new_tracker_clears_the_lock():
    assert tracker().rate_overflows == (0, None, False)


def test_memory_is_bounded_by_the_cap():
    t = tracker(window=60.0, poll=5.0)
    feed(t, 0, 0.0)
    raw = 0
    for k in range(1, 400):
        raw += 1
        feed(t, raw, k * 0.5)
        assert len(t._rate.events) <= t.rate_cap


# ---------------------------------------------------------------- ledger / unit interplay


def test_total_and_ledger_are_unchanged_by_the_estimator():
    t = tracker()
    for i, m in enumerate(range(0, 200, 5)):
        feed(t, i * 3, m)
    assert t.ledger.total_pulses == (len(range(0, 200, 5)) - 1) * 3


def test_rate_unit_conversion_uses_the_same_estimator_for_power_and_flow():
    from custom_components.quido_spinel.metering import derived_flow_m3h, derived_power_w

    t = tracker()
    run(t, [(5 * i, 0) for i in range(0, 13)])
    feed(t, 6, 65)  # 6 counts / 60 s = 0.1 pps
    assert derived_power_w(t.rate_pps, 2000) == pytest.approx(180.0)
    assert derived_flow_m3h(t.rate_pps, 100) == pytest.approx(3.6)


def test_rate_diagnostics_phases_are_json_safe_and_keep_the_overflow_count_across_a_hole():
    import json

    t = tracker(window=60.0, poll=5.0)
    assert t.rate_diagnostics == {"window_s": 60, "phase": "none", "overflows": 0, "recovering": False}
    feed(t, 0, 0.0)
    assert t.rate_diagnostics["phase"] == "warmup"
    raw = 0
    for k in range(1, 28):
        raw += 1
        feed(t, raw, k * 0.5)
    assert t.rate_diagnostics == {"window_s": 60, "phase": "recovering", "overflows": 1, "recovering": True}
    t.reset_rate()
    assert t.rate_diagnostics == {"window_s": 60, "phase": "recovering", "overflows": 1, "recovering": True}
    json.dumps(t.rate_diagnostics)
