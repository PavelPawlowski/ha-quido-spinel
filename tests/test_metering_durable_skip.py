"""Pure decision: when may a durable counter save be skipped? (volatile last-observed vs durable checkpoint)"""

from dataclasses import replace

import pytest

from custom_components.quido_spinel.metering import (
    MAX_DURABLE_AGE_S,
    MeterLedger,
    MeterTracker,
    Sample,
    durable_age_bound_s,
    may_skip_durable_save,
)

RATE = 50.0


def settled(bits=16, wall=1000.0, run=500, raw=100):
    t = MeterTracker(MeterLedger("fp", 3, unit_kind="energy", coefficient=1000.0, profile_generation=1), RATE)
    first = Sample(raw, bits, run, 10.0, wall, 3)
    t.commit(t.observe(first), first)
    second = Sample(raw, bits, run + 1, 11.0, wall + 1, 3)
    t.commit(t.observe(second), second)  # durable = this settled "ok" record
    return t, t.ledger.to_dict()


def probe(t, durable, **kw):
    s = Sample(kw.get("raw", 100), kw.get("bits", 16), kw.get("run", 510), 20.0, kw.get("wall", 1010.0), 3)
    return may_skip_durable_save(durable, t.observe(s), s, RATE), s


def test_unchanged_raw_inside_the_age_bound_is_skipped():
    t, durable = settled()
    assert probe(t, durable)[0] is True


@pytest.mark.parametrize(
    "kw",
    [
        {"raw": 101},  # a pulse
        {"run": 100},  # device reboot (uptime went backwards)
        {"wall": 900.0},  # wall clock went backwards
        {"wall": 1000.0 + 400},  # older than the 327 s bound for 16 bit / 50 Hz
        {"bits": 8},  # width change
    ],
)
def test_every_state_change_or_stale_record_forces_a_save(kw):
    t, durable = settled()
    assert probe(t, durable, **kw)[0] is False


def test_no_durable_record_or_missing_timestamps_force_a_save():
    t, durable = settled()
    s = Sample(100, 16, 510, 20.0, 1010.0, 3)
    obs = t.observe(s)
    assert may_skip_durable_save(None, obs, s, RATE) is False
    assert may_skip_durable_save({**durable, "wall": None}, obs, s, RATE) is False
    assert may_skip_durable_save({**durable, "runtime_s": None}, obs, s, RATE) is False


@pytest.mark.parametrize("field,value", [("total_pulses", 5), ("unit_total", 1.5), ("gaps", 1), ("quality", "gap"), ("manual_adjustments", 1), ("coefficient", 2000.0), ("pending_edge", "both"), ("last_reason", "baseline")])
def test_any_difference_other_than_the_timestamps_forces_a_save(field, value):
    t, durable = settled()
    s = Sample(100, 16, 510, 20.0, 1010.0, 3)
    assert may_skip_durable_save({**durable, field: value}, t.observe(s), s, RATE) is False


def test_the_bound_follows_modulus_and_rate_and_is_capped():
    assert durable_age_bound_s(16, 50.0) == pytest.approx(327.68)
    assert durable_age_bound_s(32, 50.0) == MAX_DURABLE_AGE_S
    assert durable_age_bound_s(8, 50.0) == pytest.approx(1.28)  # shorter than any poll: every read is saved
    assert durable_age_bound_s(16, 10000.0) < 2.0
