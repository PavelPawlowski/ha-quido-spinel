"""Fix cycle 02: additional independent findings against candidate01 (written against the cycle-01 source first)."""

import asyncio
import math

import pytest

from custom_components.quido_spinel.metering import LedgerSchemaError, MeterLedger, MeterTracker, Sample
from custom_components.quido_spinel.protocol import messages as m
from custom_components.quido_spinel.protocol.tcp import QuidoConnection, RequestTimeout
from tests.tcp_simulator import QuidoSim, sim_frame


def s(raw, mono, runtime=100, bits=16):
    return Sample(raw=raw, bits=bits, runtime_s=runtime, mono=mono, wall=mono)


def commit(t, sample):
    obs = t.observe(sample)
    t.commit(obs, sample)
    return obs


# ---------------------------------------------------------------- 1 coefficient boundary


def test_the_interval_that_spans_a_coefficient_change_is_not_converted_with_the_new_factor():
    t = MeterTracker(MeterLedger("0254-1", 3, unit_kind="energy", coefficient=1000.0), max_rate_hz=1000)
    commit(t, s(1000, 0, 100))
    t.ledger = t.reconfigure("energy", 500.0)
    obs = commit(t, s(1500, 30, 130))  # 500 pulses accumulated across the change
    assert t.ledger.unit_total == pytest.approx(0.0)  # history (0) kept, ambiguous interval NOT converted
    assert t.ledger.total_pulses == 500 and t.ledger.raw_checkpoint == 1500  # native pulses and checkpoint are kept
    assert obs.quality == "gap" and obs.reason == "coefficient" and t.ledger.gaps == 1
    obs = commit(t, s(2000, 60, 160))
    assert obs.reason == "ok" and t.ledger.unit_total == pytest.approx(1.0)  # new factor from the new boundary on


def test_unit_history_before_the_change_is_preserved_across_the_boundary():
    t = MeterTracker(MeterLedger("0254-1", 3, unit_kind="energy", coefficient=1000.0), max_rate_hz=1000)
    commit(t, s(0, 0, 100))
    commit(t, s(1000, 30, 130))
    assert t.ledger.unit_total == pytest.approx(1.0)
    t.ledger = t.reconfigure("energy", 500.0)
    commit(t, s(1500, 60, 160))
    assert t.ledger.unit_total == pytest.approx(1.0)


# ---------------------------------------------------------------- 3 invalid schema never completes the pending request


async def test_a_schema_invalid_matching_response_is_discarded_and_a_later_valid_one_completes():
    sim = await QuidoSim().start()
    conn = QuidoConnection("127.0.0.1", sim.port, sim.state.address, request_timeout=0.4)
    try:
        await conn.connect()
        sim.drop_next = 1  # the simulator stays silent; the test plays the device by hand
        task = asyncio.create_task(conn.request(m.read_inputs(8)))
        for _ in range(100):
            if sim.requests:
                break
            await asyncio.sleep(0.005)
        sig = sim.requests[-1][1]
        before = conn.last_valid_rx
        await sim.send_raw(sim_frame(sim.state.address, sig, 0, b"\x01\x02\x03"))  # right SIG, wrong schema
        await asyncio.sleep(0.05)
        assert not task.done(), "an invalid payload completed the pending request"
        assert conn.last_valid_rx == before and conn.stats.invalid_frames >= 1
        await sim.send_raw(sim_frame(sim.state.address, sig, 0, b"\x04"))
        states = await task
        assert states[2] is True
    finally:
        await conn.close()
        await sim.stop()


async def test_only_invalid_responses_end_in_the_normal_bounded_timeout():
    sim = await QuidoSim().start()
    sim.response_override[0x31] = b"\x01\x02\x03"
    conn = QuidoConnection("127.0.0.1", sim.port, sim.state.address, request_timeout=0.15)
    try:
        await conn.connect()
        with pytest.raises(RequestTimeout):
            await conn.request(m.read_inputs(8))
    finally:
        await conn.close()
        await sim.stop()


# ---------------------------------------------------------------- 4 meter ledger validation


def good(**kw):
    d = MeterLedger("0254-1", 3, bits=16, raw_checkpoint=5, total_pulses=2, unit_kind="energy", coefficient=10.0).to_dict()
    d.update(kw)
    return d


@pytest.mark.parametrize(
    "patch",
    [
        {"raw_checkpoint": "5"}, {"raw_checkpoint": -1}, {"raw_checkpoint": 70000}, {"raw_checkpoint": True},
        {"raw_checkpoint": float("nan")}, {"total_pulses": -3}, {"total_pulses": "2"}, {"total_pulses": 1.5},
        {"unit_total": float("nan")}, {"unit_total": -1.0}, {"unit_total": "1"}, {"unit_total": float("inf")},
        {"coefficient": 0}, {"coefficient": -2.0}, {"coefficient": float("nan")}, {"coefficient": "10"},
        {"unit_kind": "water"}, {"bits": 12}, {"bits": "16"}, {"mode": 7}, {"gaps": -1}, {"gaps": True},
        {"quality": "great"}, {"metrology_epoch": 0}, {"unit_epoch": "1"}, {"runtime_s": -5}, {"wall": float("nan")},
        {"fingerprint": "0254-999"}, {"channel": 4}, {"fingerprint": 5}, {"channel": "3"},
        {"schema_version": 2}, {"schema_version": True}, {"applied_ops": "abc"}, {"applied_ops": [1, 2]},
        {"offset_applied": "yes"}, {"resets": -1}, {"manual_adjustments": 1.5},
    ],
)  # fmt: skip
def test_every_persisted_meter_field_is_validated_against_its_owner(patch):
    with pytest.raises(LedgerSchemaError):
        MeterLedger.from_dict(good(**patch), fingerprint="0254-1", channel=3)


def test_a_valid_record_loads_and_the_owner_check_is_required_when_given():
    assert MeterLedger.from_dict(good(), fingerprint="0254-1", channel=3).total_pulses == 2
    with pytest.raises(LedgerSchemaError):
        MeterLedger.from_dict(good(), fingerprint="other", channel=3)


# ---------------------------------------------------------------- 5 temperature slots


def rec(slot, status=0x80, tenths=100):
    return bytes([slot, status]) + tenths.to_bytes(2, "big", signed=True) + bytes(4) + b" " * 10


def test_a_specific_slot_request_accepts_only_that_slot_exactly_once():
    p = m.read_temperatures(1).parse
    assert p(rec(1))[0].slot == 1
    for bad in (rec(2), rec(1) + rec(1), rec(1) + rec(2), b""):
        with pytest.raises(m.MessageError):
            p(bad)
