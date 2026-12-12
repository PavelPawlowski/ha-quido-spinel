"""A05/A06/A07 slice 8: persistent targets, save-before-send, authority, conflicts."""

import asyncio

import pytest

from custom_components.quido_spinel.controller import (
    CommandRejected,
    OutputConfig,
    OutputController,
)
from custom_components.quido_spinel.storage import QuidoStorage
from tests.fake_link import FakeLink
from tests.fake_store import FakeBackend

FP = "0254-4242"


class Env:
    def __init__(self, cfg=None, data=None, outputs=4):
        self.backend = FakeBackend(data)
        self.storage = QuidoStorage(self.backend, FP)
        self.link = FakeLink(outputs)
        self.cfg = cfg or {i: OutputConfig(type="switch") for i in range(1, outputs + 1)}
        self.ctrl = OutputController(self.storage, self.link, self.cfg)

    async def start(self):
        await self.storage.async_load()
        return self

    async def boot(self):
        await self.ctrl.bootstrap(await self.link.read_outputs())


def store_with(**outs):
    return {
        "schema_version": 1,
        "fingerprint": FP,
        "outputs": {str(ch): {"channel": int(ch), **rec} for ch, rec in outs.items()},
    }


async def test_first_setup_baselines_to_the_hardware_state_with_zero_writes():
    e = await Env().start()
    e.link.outputs[0] = True
    await e.boot()
    assert e.storage.doc.outputs[1].desired is True and e.storage.doc.outputs[2].desired is False
    assert e.link.sets() == []


async def test_restart_target_on_and_quido_on_sends_nothing():
    e = await Env(data=store_with(**{"1": {"desired": True, "generation": 4}})).start()
    e.link.outputs[0] = True
    await e.boot()
    assert e.link.sets() == []


async def test_restart_target_on_quido_off_restores_with_one_verified_write():
    e = await Env(data=store_with(**{"1": {"desired": True, "generation": 4}})).start()
    await e.boot()
    assert e.link.sets() == [("set", 1, True)]
    assert e.link.outputs[0] is True


async def test_command_saves_before_sending_and_a_save_failure_sends_nothing():
    e = await Env().start()
    await e.boot()
    e.backend.fail_next = 1
    with pytest.raises(CommandRejected) as err:
        await e.ctrl.command(1, True)
    assert err.value.reason == "store"
    assert e.link.sets() == [] and e.storage.doc.outputs[1].desired is False
    e.backend.log.clear()
    await e.ctrl.command(1, True)
    assert e.backend.log == ["save", "save"][: len(e.backend.log)] and e.link.sets() == [("set", 1, True)]
    assert e.storage.doc.outputs[1].desired is True and e.storage.doc.outputs[1].generation == 2


async def test_save_happens_strictly_before_the_send():
    e = await Env().start()
    await e.boot()
    order = []
    orig = e.backend.async_save

    async def tracking(data):
        order.append("save")
        await orig(data)

    e.backend.async_save = tracking
    e.link.on_set = lambda ch, on: order.append("send")
    await e.ctrl.command(2, True)
    assert order == ["save", "send"]


async def test_offline_rejects_new_commands_and_keeps_the_target():
    e = await Env().start()
    await e.boot()
    await e.ctrl.command(1, True)
    e.link.online = False
    with pytest.raises(CommandRejected) as err:
        await e.ctrl.command(1, False)
    assert err.value.reason == "offline"
    assert e.storage.doc.outputs[1].desired is True  # target retained, nothing queued
    e.link.online = True
    e.link.outputs[0] = False  # Quido power-cycled while HA was offline
    await e.ctrl.bootstrap(await e.link.read_outputs())
    assert e.link.outputs[0] is True  # latest target restored, no backlog of older commands
    assert [c for c in e.link.sets()] == [("set", 1, True), ("set", 1, True)]


async def test_identity_not_verified_blocks_everything():
    e = await Env().start()
    await e.boot()
    e.link.identity_ok = False
    with pytest.raises(CommandRejected) as err:
        await e.ctrl.command(1, True)
    assert err.value.reason == "identity"
    await e.ctrl.bootstrap(tuple(e.link.outputs))
    assert e.link.sets() == []


async def test_write_timeout_reads_back_first_and_does_not_resend_when_it_matches():
    e = await Env().start()
    await e.boot()
    e.link.timeout_sets = 1  # ACK lost, relay did change
    await e.ctrl.command(1, True)
    assert e.link.sets() == [("set", 1, True)]
    view = e.ctrl.view(1)
    assert view.desired is True and view.confirmed is True


async def test_unapplied_write_is_retried_at_most_three_times_then_conflict_latches():
    e = await Env().start()
    await e.boot()
    e.link.ignore_sets = 99
    await e.ctrl.command(1, True)
    assert len(e.link.sets()) == 3
    rec = e.storage.doc.outputs[1]
    assert rec.conflict is True and rec.desired is True  # target kept, enforcement stopped
    n = len(e.link.sets())
    await e.ctrl.observe_readback((False,) * 4)  # a poll must not restart the fight
    assert len(e.link.sets()) == n


async def test_conflict_latch_survives_restart_and_only_explicit_retry_clears_it():
    e = await Env().start()
    await e.boot()
    e.link.ignore_sets = 99
    await e.ctrl.command(1, True)
    e2 = Env(data=e.backend.data)
    e2.link.outputs = [False] * 4
    await e2.start()
    await e2.boot()
    assert e2.link.sets() == []  # restart did not re-start the tug of war
    assert e2.ctrl.view(1).conflict is True
    await e2.ctrl.retry_conflict(1)
    assert e2.ctrl.view(1).conflict is False and e2.link.outputs[0] is True


async def test_rapid_on_then_off_never_ends_on_the_older_target():
    e = await Env().start()
    await e.boot()
    e.link.set_delay = 0.02
    t1 = asyncio.create_task(e.ctrl.command(1, True))
    await asyncio.sleep(0.005)
    t2 = asyncio.create_task(e.ctrl.command(1, False))
    await asyncio.gather(t1, t2)
    assert e.link.outputs[0] is False
    assert e.storage.doc.outputs[1].desired is False
    assert e.ctrl.view(1).confirmed is True


async def test_old_generation_ack_cannot_confirm_a_newer_target():
    e = await Env().start()
    await e.boot()
    e.link.set_delay = 0.03
    t1 = asyncio.create_task(e.ctrl.command(1, True))
    await asyncio.sleep(0.005)
    e.link.set_delay = 0.0
    await e.ctrl.command(1, False)
    await t1
    assert e.storage.doc.outputs[1].generation == 3  # baseline, on, off
    assert e.ctrl.view(1).desired is False and e.link.outputs[0] is False


async def test_external_toggle_is_corrected_a_limited_number_of_times_then_latched():
    e = await Env().start()
    await e.boot()
    await e.ctrl.command(1, True)
    for _ in range(6):
        e.link.outputs[0] = False  # a local automat flips it back every poll
        await e.ctrl.observe_readback(tuple(e.link.outputs))
    assert e.storage.doc.outputs[1].conflict is True
    assert len(e.link.sets()) <= 1 + 3 + 3  # bounded, not an endless switching loop


async def test_device_authority_never_enforces_and_stores_no_target():
    cfg = {1: OutputConfig(type="switch", authority="device")}
    e = await Env(cfg=cfg, outputs=1).start()
    await e.boot()
    assert e.storage.doc.outputs.get(1) is None or e.storage.doc.outputs[1].desired is None
    await e.ctrl.command(1, True)
    assert e.link.outputs[0] is True and e.link.sets() == [("set", 1, True)]
    e.link.outputs[0] = False
    await e.ctrl.observe_readback((False,))
    assert e.link.sets() == [("set", 1, True)]  # readback wins, nothing restored
    assert e.ctrl.view(1).desired is None


async def test_authority_ha_to_device_invalidates_target_without_io():
    e = await Env().start()
    await e.boot()
    await e.ctrl.command(1, True)
    before = list(e.link.calls)
    await e.ctrl.set_authority(1, "device")
    assert e.link.calls == before
    rec = e.storage.doc.outputs[1]
    assert rec.authority == "device" and rec.desired is None and rec.generation > 2


async def test_authority_device_to_ha_takes_a_fresh_baseline_never_an_old_target():
    cfg = {1: OutputConfig(type="switch", authority="device")}
    e = await Env(cfg=cfg, outputs=1, data=store_with(**{"1": {"desired": True, "authority": "device"}})).start()
    e.link.outputs[0] = False
    await e.boot()
    cfg[1].authority = "ha"
    await e.ctrl.set_authority(1, "ha")
    assert e.storage.doc.outputs[1].desired is False and e.link.sets() == []


@pytest.mark.parametrize("problem", ["garbage", {"schema_version": 9, "fingerprint": FP}])
async def test_unusable_store_blocks_ha_authority_writes_and_restores(problem):
    e = await Env(data=problem).start()
    await e.boot()
    with pytest.raises(CommandRejected) as err:
        await e.ctrl.command(1, True)
    assert err.value.reason == "store" and e.link.sets() == []
    assert e.backend.data == problem  # never overwritten


async def test_other_device_with_a_foreign_fingerprint_never_inherits_targets():
    data = store_with(**{"1": {"desired": True}})
    data["fingerprint"] = "0254-9999"
    e = await Env(data=data).start()
    await e.boot()
    assert e.link.sets() == []
    with pytest.raises(CommandRejected):
        await e.ctrl.command(1, True)


async def test_suspended_channel_keeps_its_target_but_nothing_is_enforced():
    e = await Env(data=store_with(**{"1": {"desired": True, "suspended": True, "suspend_reason": "x"}})).start()
    await e.boot()
    assert e.link.sets() == []
    with pytest.raises(CommandRejected) as err:
        await e.ctrl.command(1, False)
    assert err.value.reason == "suspended"
    assert e.storage.doc.outputs[1].desired is True


async def test_disabled_child_pauses_commands_and_reconciliation_and_reenable_needs_bootstrap():
    e = await Env().start()
    await e.boot()
    await e.ctrl.command(1, True)
    e.ctrl.set_enabled(1, False)
    e.link.outputs[0] = False
    await e.ctrl.observe_readback(tuple(e.link.outputs))
    assert len(e.link.sets()) == 1  # target kept but not enforced
    with pytest.raises(CommandRejected) as err:
        await e.ctrl.command(1, True)
    assert err.value.reason == "disabled"
    assert e.storage.doc.outputs[1].desired is True
    e.ctrl.set_enabled(1, True)
    await e.ctrl.observe_readback(tuple(e.link.outputs))
    assert len(e.link.sets()) == 1  # re-enable alone does not enforce: bootstrap first
    await e.ctrl.bootstrap(tuple(e.link.outputs))
    assert len(e.link.sets()) == 2 and e.link.outputs[0] is True


async def test_unload_close_never_switches_outputs_off():
    e = await Env().start()
    await e.boot()
    await e.ctrl.command(1, True)
    n = len(e.link.sets())
    await e.ctrl.shutdown()
    assert len(e.link.sets()) == n and e.link.outputs[0] is True
    with pytest.raises(CommandRejected):
        await e.ctrl.command(2, True)
