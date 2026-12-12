"""0.1.10: store transition to a replacement device and the meter ledger's fresh-baseline rule (pure, fake backend)."""

import pytest

from custom_components.quido_spinel.metering import MeterLedger, MeterTracker, Sample
from custom_components.quido_spinel.models import TargetRecord
from custom_components.quido_spinel.storage import QuidoStorage, StoreReadOnly, StoreSaveError
from tests.fake_store import FakeBackend

OLD, NEW = "0254-4242", "0254-7"


def sample(raw, mono=100.0, runtime=500, bits=16):
    return Sample(raw, bits, runtime, mono, 1_000_000.0 + mono, 3)


async def old_store_with_meter():
    be = FakeBackend()
    st = QuidoStorage(be, OLD)
    await st.async_load()
    led = MeterLedger(OLD, 1, raw_checkpoint=5000, runtime_s=400, wall=1_000_000.0, bits=16, mode=3, total_pulses=1234,
                      unit_kind="energy", coefficient=1000.0, unit_total=1.234, gaps=2, pending_edge="rising", mode_edge="rising")
    await st.save(lambda d: (d.meters.__setitem__(1, led.to_dict()), d.outputs.__setitem__(1, TargetRecord(channel=1, desired=True))))
    return be, st


async def test_marker_is_written_under_the_old_fingerprint_and_changes_nothing_else():
    be, st = await old_store_with_meter()
    before = dict(be.data)
    await st.begin_replacement(NEW)
    assert be.data["fingerprint"] == OLD  # the old entry still owns the document until the new one adopts it
    assert be.data["replacement"] == {"from": OLD, "to": NEW}
    assert be.data["meters"] == before["meters"] and be.data["outputs"] == before["outputs"]


async def test_marker_save_failure_raises_and_leaves_the_store_untouched():
    be, st = await old_store_with_meter()
    be.fail_next = 1
    with pytest.raises(StoreSaveError):
        await st.begin_replacement(NEW)
    assert "replacement" not in be.data and st.doc.replacement is None


async def test_old_device_keeps_working_with_a_pending_marker():
    be, st = await old_store_with_meter()
    await st.begin_replacement(NEW)
    again = QuidoStorage(be, OLD)
    await again.async_load()
    assert again.problem is None and again.adopted_from is None and again.doc.meters[1]["raw_checkpoint"] == 5000


async def test_new_entry_adopts_the_document_and_every_ledger_needs_a_fresh_baseline():
    be, st = await old_store_with_meter()
    await st.begin_replacement(NEW)
    new = QuidoStorage(be, NEW)
    await new.async_load()
    assert new.problem is None and new.adopted_from == OLD and new.doc.replacement is None
    rec = new.doc.meters[1]
    assert rec["fingerprint"] == NEW
    assert rec["raw_checkpoint"] is None and rec["runtime_s"] is None and rec["wall"] is None  # never transplanted
    assert rec["pending_edge"] is None and rec["mode_edge"] is None
    assert (rec["total_pulses"], rec["unit_total"], rec["gaps"], rec["coefficient"]) == (1234, 1.234, 2, 1000.0)
    assert rec["replacement_pending"] is True and rec["quality"] == "gap" and rec["last_reason"] == "replacement_pending"
    assert new.doc.outputs[1].desired is True  # the requested state is retained (restore policy applies later)
    await new.save(lambda d: None)  # first save persists the adopted document under the new fingerprint
    assert be.data["fingerprint"] == NEW and "replacement" not in be.data


async def test_adoption_is_repeatable_when_the_first_save_never_happened():
    be, st = await old_store_with_meter()
    await st.begin_replacement(NEW)
    a, b = QuidoStorage(be, NEW), QuidoStorage(be, NEW)
    await a.async_load()
    await b.async_load()  # nothing was saved in between (crash / write error): the same result
    assert a.doc.meters == b.doc.meters and b.problem is None


async def test_a_foreign_document_without_a_matching_marker_stays_foreign():
    be, st = await old_store_with_meter()
    other = QuidoStorage(be, NEW)
    await other.async_load()
    assert other.problem == "foreign"
    await st.begin_replacement("0254-99")
    third = QuidoStorage(be, NEW)
    await third.async_load()
    assert third.problem == "foreign"
    with pytest.raises(StoreReadOnly):
        await third.save(lambda d: None)


def adopted_ledger():
    old = MeterLedger(OLD, 1, raw_checkpoint=5000, runtime_s=400, wall=1_000_000.0, bits=16, mode=3, total_pulses=1234,
                      unit_kind="energy", coefficient=1000.0, unit_total=1.234, gaps=2)
    return MeterLedger.from_dict(old.to_replaced(NEW).to_dict(), NEW, 1)


def test_first_read_on_the_new_device_is_a_baseline_gap_and_adds_nothing():
    tr = MeterTracker(adopted_ledger())
    obs = tr.observe(sample(60000))  # the new device's raw value may be anything: never compared with the old one
    assert obs.increment is None and obs.reason == "replacement" and obs.quality == "gap"
    assert (obs.ledger.total_pulses, obs.ledger.unit_total) == (1234, 1.234)
    assert obs.ledger.gaps == 3 and obs.ledger.replacement_pending is False and obs.ledger.raw_checkpoint == 60000
    tr.commit(obs, sample(60000))
    nxt = tr.observe(sample(60010, mono=101.0, runtime=501))
    assert nxt.increment == 10 and nxt.ledger.total_pulses == 1244 and nxt.quality == "ok"  # increments only afterwards


def test_a_raw_value_lower_than_the_old_checkpoint_is_still_no_wrap_or_reset_false_increment():
    tr = MeterTracker(adopted_ledger())
    obs = tr.observe(sample(3))
    assert obs.increment is None and obs.ledger.total_pulses == 1234


def test_repeated_replacements_keep_the_totals_and_count_one_gap_each():
    led = adopted_ledger()
    tr = MeterTracker(led)
    obs = tr.observe(sample(10))
    tr.commit(obs, sample(10))
    second = MeterLedger.from_dict(tr.ledger.to_replaced("0254-9").to_dict(), "0254-9", 1)
    tr2 = MeterTracker(second)
    o2 = tr2.observe(sample(50000))
    assert o2.ledger.total_pulses == 1234 and o2.ledger.gaps == 4 and o2.increment is None


def test_ledger_roundtrip_validates_the_new_flag():
    d = adopted_ledger().to_dict()
    assert d["replacement_pending"] is True
    d["replacement_pending"] = "yes"
    from custom_components.quido_spinel.metering import LedgerSchemaError

    with pytest.raises(LedgerSchemaError):
        MeterLedger.from_dict(d, NEW, 1)


def test_a_managed_edge_window_on_the_new_device_also_ends_the_pending_state_and_keeps_one_gap():
    tr = MeterTracker(adopted_ledger())
    pending = tr.begin_mode_change("rising")  # the managed policy writes the new device's edge first
    assert pending.replacement_pending is True and pending.gaps == 3  # the window itself is a recorded gap
    tr.ledger = pending
    done = tr.complete_mode_change(sample(7), "rising")
    assert done.replacement_pending is False and done.raw_checkpoint == 7 and done.total_pulses == 1234 and done.gaps == 3
