"""Durable reset boundary of a managed counter-edge change (pure ledger/tracker logic)."""

import pytest

from custom_components.quido_spinel.metering import LedgerSchemaError, MeterLedger, MeterTracker, Sample


def s(raw, mono=0.0, runtime=100, bits=16, mode=None):
    return Sample(raw=raw, bits=bits, runtime_s=runtime, mono=mono, wall=mono, mode=mode)


def tracker(**kw):
    led = MeterLedger("0254-1", 3, bits=16, raw_checkpoint=900, runtime_s=100, wall=0.0, total_pulses=900, unit_kind="energy", coefficient=1000.0, unit_total=0.9, **kw)
    return MeterTracker(led, max_rate_hz=1000)


def test_begin_keeps_every_total_marks_the_reset_window_and_advances_the_epoch():
    t = tracker()
    new = t.begin_mode_change("rising")
    assert new.pending_edge == "rising" and new.metrology_epoch == t.ledger.metrology_epoch + 1
    assert (new.total_pulses, new.unit_total, new.raw_checkpoint, new.unit_epoch) == (900, 0.9, 900, 1)
    assert new.quality == "gap" and new.last_reason == "mode_pending" and new.gaps == t.ledger.gaps + 1


@pytest.mark.parametrize("bad", ["off", "raw", None, "RISING", 1])
def test_begin_accepts_only_the_three_physical_edges(bad):
    with pytest.raises(ValueError):
        tracker().begin_mode_change(bad)


def test_a_pending_ledger_never_counts_a_delta_across_the_possible_reset_even_if_raw_is_higher():
    t = tracker()
    t.ledger = t.begin_mode_change("both")
    for raw in (50, 5000, 901, 12):  # a reset to anything, or none at all: unknowable
        sample = s(raw, mono=raw)
        obs = t.observe(sample)
        assert obs.increment is None and obs.reason == "mode_pending" and obs.rate_pps is None
        assert obs.ledger.total_pulses == 900 and obs.ledger.unit_total == 0.9 and obs.ledger.pending_edge == "both"
        assert obs.ledger.gaps == t.ledger.gaps  # counted once at the boundary, not on every poll
        t.commit(obs, sample)


def test_completion_clears_only_the_pending_marker_takes_a_fresh_baseline_and_keeps_the_totals():
    t = tracker()
    t.ledger = t.begin_mode_change("falling")
    done = t.complete_mode_change(s(7, mono=5, runtime=130), "falling")
    assert done.pending_edge is None and done.mode_edge == "falling"
    assert (done.raw_checkpoint, done.runtime_s, done.total_pulses, done.unit_total) == (7, 130, 900, 0.9)
    assert done.last_reason == "baseline_mode"
    t.ledger = done
    t.commit(t.observe(s(7, mono=5, runtime=130)), s(7, mono=5, runtime=130))
    nxt = t.observe(s(57, mono=35, runtime=160))
    assert nxt.increment == 50 and nxt.ledger.total_pulses == 950  # counting resumes from the fresh baseline only
    assert nxt.rate_pps is None or nxt.rate_pps > 0


def test_completion_records_what_the_device_actually_reports_and_needs_a_pending_window():
    # refined in the runtime slice: a fresh baseline is safe whatever the device reports (the write may have been
    # refused or may have failed); the stored mode_edge is the READ edge, the desired one is separate intent.
    t = tracker()
    t.ledger = t.begin_mode_change("both")
    assert t.complete_mode_change(s(1), "rising").mode_edge == "rising"
    assert t.complete_mode_change(s(1), None).mode_edge is None
    with pytest.raises(ValueError):
        t.complete_mode_change(s(1), "sideways")
    with pytest.raises(ValueError):
        tracker().complete_mode_change(s(1), "both")  # nothing pending


def test_a_profile_baseline_marker_prevents_counting_a_stale_interval():
    t = tracker(baseline_required=True)
    obs = t.observe(s(950, mono=30, runtime=130))
    assert obs.increment is None and obs.reason == "profile" and obs.ledger.baseline_required is False
    assert obs.ledger.total_pulses == 900 and obs.ledger.raw_checkpoint == 950


def test_new_fields_round_trip_and_are_strictly_validated():
    led = tracker().begin_mode_change("rising")
    assert MeterLedger.from_dict(led.to_dict(), "0254-1", 3) == led
    for patch in ({"pending_edge": "off"}, {"pending_edge": 1}, {"mode_edge": "x"}, {"baseline_required": "yes"}):
        with pytest.raises(LedgerSchemaError):
            MeterLedger.from_dict({**led.to_dict(), **patch}, "0254-1", 3)


def test_an_old_record_without_the_new_fields_loads_with_safe_defaults():
    d = tracker().ledger.to_dict()
    for k in ("pending_edge", "mode_edge", "baseline_required"):
        d.pop(k)
    led = MeterLedger.from_dict(d, "0254-1", 3)
    assert led.pending_edge is None and led.mode_edge is None and led.baseline_required is False
