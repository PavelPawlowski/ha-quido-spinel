"""A06 slice 7: versioned store document, save-failure semantics, corruption handling."""

import asyncio

import pytest

from custom_components.quido_spinel.models import TargetRecord
from custom_components.quido_spinel.storage import (
    QuidoStorage,
    StoreReadOnly,
    StoreSaveError,
)
from tests.fake_store import FakeBackend

FP = "0254-4242"


async def loaded(data=None):
    be = FakeBackend(data)
    st = QuidoStorage(be, FP)
    await st.async_load()
    return be, st


async def test_empty_store_loads_as_empty_valid_document():
    _, st = await loaded()
    assert st.problem is None and st.doc.outputs == {} and st.doc.legacy_guards == {}


async def test_save_persists_and_reload_round_trips_records():
    be, st = await loaded()
    await st.save(lambda d: d.outputs.__setitem__(1, TargetRecord(channel=1, desired=True, generation=3)))
    st2 = QuidoStorage(be, FP)
    await st2.async_load()
    assert st2.doc.outputs[1] == TargetRecord(channel=1, desired=True, generation=3)
    assert be.data["schema_version"] == 1 and be.data["fingerprint"] == FP


async def test_failed_save_raises_and_leaves_memory_and_disk_unchanged():
    be, st = await loaded()
    await st.save(lambda d: d.outputs.__setitem__(1, TargetRecord(channel=1, desired=False, generation=1)))
    be.fail_next = 1
    with pytest.raises(StoreSaveError):
        await st.save(lambda d: d.outputs.__setitem__(1, TargetRecord(channel=1, desired=True, generation=2)))
    assert st.doc.outputs[1].generation == 1
    assert be.data["outputs"]["1"]["generation"] == 1


async def test_saves_are_serialised_and_applied_in_order():
    be, st = await loaded()
    be.delay = 0.01
    order = []

    async def one(i):
        def mut(d):
            order.append(i)
            d.outputs[1] = TargetRecord(channel=1, desired=bool(i % 2), generation=i)

        await st.save(mut)

    await asyncio.gather(*(one(i) for i in range(1, 6)))
    assert order == [1, 2, 3, 4, 5] and st.doc.outputs[1].generation == 5


@pytest.mark.parametrize(
    "data,problem",
    [
        ("garbage", "corrupt"),
        ({"schema_version": 99, "fingerprint": FP}, "too_new"),
        ({"schema_version": 1, "fingerprint": "other-serial"}, "foreign"),
        ({"schema_version": 1, "fingerprint": FP, "outputs": {"1": {"channel": "x"}}}, "corrupt"),
        ({"schema_version": "1", "fingerprint": FP}, "corrupt"),
    ],
)
async def test_bad_documents_make_the_store_read_only_and_are_never_overwritten(data, problem):
    be, st = await loaded(data)
    assert st.problem == problem
    saves = be.saves
    with pytest.raises(StoreReadOnly):
        await st.save(lambda d: None)
    assert be.saves == saves and be.data == data


async def test_unknown_future_fields_inside_known_schema_are_ignored_not_fatal():
    data = {"schema_version": 1, "fingerprint": FP, "outputs": {"1": {"channel": 1, "desired": True, "generation": 2, "x": 1}}}
    _, st = await loaded(data)
    assert st.problem is None and st.doc.outputs[1].desired is True


async def test_meter_ledger_and_checkpoint_are_one_record_in_one_save():
    be, st = await loaded()
    led = {"schema_version": 1, "fingerprint": FP, "channel": 3, "raw_checkpoint": 10, "total_pulses": 7}
    await st.save(lambda d: d.meters.__setitem__(3, led))
    assert be.saves == 1
    assert be.data["meters"]["3"]["raw_checkpoint"] == 10 and be.data["meters"]["3"]["total_pulses"] == 7


LEGACY = {"2": {"channel": 2, "state": "uncertain", "max_duration_s": 5.0, "sent_wall": 1.5}}


async def test_legacy_pulse_guards_are_preserved_verbatim_by_an_unrelated_save_and_never_interpreted():
    # 0.1.3 owner change: pulse protection is RAM-only; an older store payload is neither current state nor destroyed
    be = FakeBackend({"schema_version": 1, "fingerprint": FP, "guards": LEGACY})
    st = QuidoStorage(be, FP)
    await st.async_load()
    assert st.problem is None
    await st.save(lambda d: d.outputs.__setitem__(1, TargetRecord(channel=1, desired=True, generation=1)))
    assert be.data["guards"] == LEGACY


@pytest.mark.parametrize("junk", [[], "x", {"2": "garbage"}, {"x": None}, 5])
async def test_any_shape_of_legacy_guards_never_makes_the_store_unusable(junk):
    be = FakeBackend({"schema_version": 1, "fingerprint": FP, "guards": junk})
    st = QuidoStorage(be, FP)
    await st.async_load()
    assert st.problem is None
    await st.save(lambda d: d.outputs.__setitem__(1, TargetRecord(channel=1, desired=True, generation=1)))
    assert be.data["guards"] == junk
