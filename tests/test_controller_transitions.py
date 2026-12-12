"""A09 slice 10: output type / authority transitions are fail-closed and never touch relays."""

import pytest

from custom_components.quido_spinel.controller import CommandRejected, OutputConfig, OutputController, PulseOutcomeUnknown
from custom_components.quido_spinel.storage import QuidoStorage
from tests.fake_link import FakeLink
from tests.fake_store import FakeBackend

FP = "0254-4242"


class Env:
    def __init__(self, cfg, data=None):
        self.backend = FakeBackend(data)
        self.storage = QuidoStorage(self.backend, FP)
        self.link = FakeLink(4)
        self.cfg = cfg
        self.ctrl = OutputController(self.storage, self.link, cfg)

    async def start(self):
        await self.storage.async_load()
        self.issues = await self.ctrl.reconcile_startup()
        await self.ctrl.bootstrap(await self.link.read_outputs())
        return self


def cfg_of(t="switch", epoch=1, **kw):
    return {1: OutputConfig(type=t, mode_epoch=epoch, **kw)}


async def test_switch_light_fan_siren_keep_their_valid_target_and_epoch():
    e = await Env(cfg_of("switch")).start()
    await e.ctrl.command(1, True)
    for new in ("light", "fan", "siren", "valve", "switch"):
        plan = await e.ctrl.begin_type_change(1, new)
        assert plan.new_epoch == 1 and plan.keeps_target
        await e.ctrl.finish_type_change(1, new, plan.new_epoch)
        assert e.storage.doc.outputs[1].desired is True
    assert e.link.sets() == [("set", 1, True)]  # no relay command for a presentation change


async def test_valve_shares_boolean_semantics_so_switch_valve_keeps_target_and_epoch():
    # architecture-owner ruling (fix cycle 01): ON=open / OFF=closed, presentation change only
    e = await Env(cfg_of("switch")).start()
    await e.ctrl.command(1, True)
    plan = await e.ctrl.begin_type_change(1, "valve")
    assert plan.new_epoch == 1 and plan.keeps_target
    await e.ctrl.finish_type_change(1, "valve", plan.new_epoch)
    assert e.storage.doc.outputs[1].desired is True and e.storage.doc.outputs[1].mode_epoch == 1
    assert e.link.sets() == [("set", 1, True)]


async def test_to_button_tombstones_the_old_target_before_config_changes_and_sends_nothing():
    e = await Env(cfg_of("switch")).start()
    await e.ctrl.command(1, True)
    n = len(e.link.calls)
    plan = await e.ctrl.begin_type_change(1, "button")
    rec = e.storage.doc.outputs[1]
    assert rec.desired is None and rec.mode_epoch == plan.new_epoch == 2
    assert e.storage.doc.transitions[1].to_type == "button"
    assert e.link.calls[n:] == []
    await e.ctrl.finish_type_change(1, "button", plan.new_epoch)
    assert 1 not in e.storage.doc.transitions
    # old desired ON must not revive when the user goes back to a persistent type
    e.link.outputs[0] = False
    plan2 = await e.ctrl.begin_type_change(1, "switch")
    await e.ctrl.finish_type_change(1, "switch", plan2.new_epoch)
    assert e.storage.doc.outputs[1].desired is False
    assert e.link.sets() == [("set", 1, True)]


@pytest.mark.parametrize("state", ["in_flight", "uncertain"])
async def test_active_or_uncertain_pulse_blocks_any_type_change(state):
    cfg = {1: OutputConfig(type="button")}
    e = await Env(cfg).start()
    if state == "uncertain":
        e.link.pulse_timeout = True
        with pytest.raises(PulseOutcomeUnknown):
            await e.ctrl.pulse(1)
    else:
        await e.ctrl.pulse(1)
    e.link.calls.clear()
    with pytest.raises(CommandRejected) as err:
        await e.ctrl.begin_type_change(1, "switch")
    assert err.value.reason == "guard"
    assert e.link.sets() == []


async def test_crash_after_marker_before_config_update_rolls_back_without_relay_command():
    e = await Env(cfg_of("switch")).start()
    await e.ctrl.command(1, True)
    await e.ctrl.begin_type_change(1, "button")  # ... crash: options never changed
    e2 = Env(cfg_of("switch", epoch=1), data=e.backend.data)
    e2.link.outputs[0] = False
    await e2.start()
    assert e2.issues == []  # a crash inside the protocol is repaired, not escalated
    assert 1 not in e2.storage.doc.transitions
    assert e2.storage.doc.outputs[1].desired is False  # fresh baseline from the readback
    assert e2.storage.doc.outputs[1].mode_epoch == 1
    assert e2.link.sets() == []


async def test_crash_after_config_update_before_finish_completes_the_transition():
    e = await Env(cfg_of("switch")).start()
    await e.ctrl.begin_type_change(1, "button")  # options already show button, epoch 2
    e2 = Env(cfg_of("button", epoch=2), data=e.backend.data)
    await e2.start()
    assert 1 not in e2.storage.doc.transitions and e2.issues == []
    assert e2.link.sets() == []


async def test_config_updated_but_tombstone_never_saved_is_suspended_with_a_repair_not_off():
    e = await Env(cfg_of("switch")).start()
    await e.ctrl.command(1, True)
    e2 = Env(cfg_of("button", epoch=2), data=e.backend.data)  # options moved on, store did not
    await e2.start()
    assert [(i.channel, i.reason) for i in e2.issues] == [(1, "mode_epoch_mismatch")]
    assert e2.storage.doc.outputs[1].suspended is True
    assert e2.link.sets() == []


async def test_authority_mismatch_between_options_and_store_suspends_with_repair():
    e = await Env(cfg_of("switch")).start()
    await e.ctrl.command(1, True)
    cfg2 = cfg_of("switch", authority="device")
    e2 = Env(cfg2, data=e.backend.data)
    await e2.start()
    assert [(i.channel, i.reason) for i in e2.issues] == [(1, "authority_mismatch")]
    assert e2.link.sets() == []


async def test_explicit_suspend_stops_enforcement_and_resume_requires_a_fresh_baseline():
    e = await Env(cfg_of("switch")).start()
    await e.ctrl.command(1, True)
    await e.ctrl.set_suspended(1, True)
    e.link.outputs[0] = False
    await e.ctrl.observe_readback(tuple(e.link.outputs))
    assert len(e.link.sets()) == 1
    with pytest.raises(CommandRejected) as err:
        await e.ctrl.command(1, True)
    assert err.value.reason == "suspended"
    await e.ctrl.set_suspended(1, False)
    assert e.storage.doc.outputs[1].desired is False  # fresh baseline from the readback
    assert len(e.link.sets()) == 1


async def test_type_change_during_an_active_write_waits_for_it():
    import asyncio

    e = await Env(cfg_of("switch")).start()
    e.link.set_delay = 0.03
    t = asyncio.create_task(e.ctrl.command(1, True))
    await asyncio.sleep(0.005)
    plan = await e.ctrl.begin_type_change(1, "button")
    await t
    assert plan.new_epoch == 2 and e.storage.doc.outputs[1].desired is None
    assert e.link.sets() == [("set", 1, True)]
