"""A08 slice 9: hardware-timed pulse, in-memory guard (0.1.3: never persisted), no replay."""

import pytest

from custom_components.quido_spinel.controller import (
    CommandRejected,
    OutputConfig,
    OutputController,
    PulseOutcomeUnknown,
)
from custom_components.quido_spinel.storage import QuidoStorage
from tests.fake_link import FakeLink
from tests.fake_store import FakeBackend

FP = "0254-4242"


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Env:
    def __init__(self, data=None, pulse_s=0.5):
        self.backend = FakeBackend(data)
        self.storage = QuidoStorage(self.backend, FP)
        self.link = FakeLink(4)
        self.clock = Clock()
        self.cfg = {1: OutputConfig(type="switch"), 2: OutputConfig(type="button", pulse_s=pulse_s)}
        self.saves_after_start = 0
        self.ctrl = OutputController(self.storage, self.link, self.cfg, clock=self.clock, wall=lambda: 5000.0)

    async def start(self):
        await self.storage.async_load()
        await self.ctrl.bootstrap(await self.link.read_outputs())
        self.saves_after_start = self.backend.saves
        return self

    def pulse_saves(self):
        return self.backend.saves - self.saves_after_start


def guard_store(state="uncertain"):
    return {
        "schema_version": 1,
        "fingerprint": FP,
        "guards": {"2": {"channel": 2, "state": state, "max_duration_s": 3.0}},
    }


async def test_pulse_sends_exactly_one_timed_command_with_the_configured_ticks():
    e = await Env(pulse_s=2.5).start()
    await e.ctrl.pulse(2)
    assert e.link.sets() == [("pulse", 2, 5)]  # 2.5 s = 5 half-seconds, one 0x23, no OFF
    assert e.ctrl.view(2).guard_state == "in_flight"


async def test_default_pulse_is_half_a_second_and_max_is_127_5():
    e = await Env().start()
    await e.ctrl.pulse(2)
    assert e.link.sets() == [("pulse", 2, 1)]
    e2 = await Env(pulse_s=127.5).start()
    await e2.ctrl.pulse(2)
    assert e2.link.sets() == [("pulse", 2, 255)]


@pytest.mark.parametrize("bad", [0, -1, 0.7, 128, float("nan"), "1", None])
async def test_invalid_pulse_length_never_sends(bad):
    e = await Env(pulse_s=bad).start()
    with pytest.raises(CommandRejected) as err:
        await e.ctrl.pulse(2)
    assert err.value.reason == "config" and e.link.sets() == []





async def test_known_on_output_is_rejected_without_sending_off_or_pulse():
    e = await Env().start()
    e.link.outputs[1] = True
    with pytest.raises(CommandRejected) as err:
        await e.ctrl.pulse(2)
    assert err.value.reason == "output_on" and e.link.sets() == [] and e.link.outputs[1] is True


async def test_unverifiable_state_or_active_hardware_pulse_rejects():
    e = await Env().start()
    e.link.read_fail = True
    with pytest.raises(CommandRejected) as err:
        await e.ctrl.pulse(2)
    assert err.value.reason == "unverified"
    e.link.read_fail = False
    e.link.pulse_remaining[2] = 4
    with pytest.raises(CommandRejected) as err:
        await e.ctrl.pulse(2)
    assert err.value.reason == "pulse_active"
    assert e.link.sets() == []


async def test_offline_rejects_and_second_press_during_the_pulse_is_blocked():
    e = await Env().start()
    e.link.online = False
    with pytest.raises(CommandRejected) as err:
        await e.ctrl.pulse(2)
    assert err.value.reason == "offline"
    e.link.online = True
    await e.ctrl.pulse(2)
    with pytest.raises(CommandRejected) as err:
        await e.ctrl.pulse(2)
    assert err.value.reason == "in_progress"
    assert len(e.link.sets()) == 1


async def test_lost_ack_is_unknown_outcome_with_uncertain_guard_and_never_resent():
    e = await Env().start()
    e.link.pulse_timeout = True
    with pytest.raises(PulseOutcomeUnknown):
        await e.ctrl.pulse(2)
    assert len(e.link.sets()) == 1
    assert e.ctrl.view(2).guard_state == "uncertain"
    e.link.pulse_timeout = False
    with pytest.raises(CommandRejected) as err:
        await e.ctrl.pulse(2)
    assert err.value.reason == "guard" and len(e.link.sets()) == 1
    await e.ctrl.observe_readback(tuple(e.link.outputs))  # polls never replay or force OFF
    assert len(e.link.sets()) == 1


async def test_guard_clears_in_run_only_after_duration_plus_margin_and_verified_idle():
    e = await Env(pulse_s=3.0).start()
    await e.ctrl.pulse(2)
    e.clock.t += 3.0
    await e.ctrl.verify_guards()
    assert e.ctrl.view(2).guard_state == "in_flight"  # < 3 s + 0.1 s margin: not even asked
    e.clock.t += 0.2
    e.link.outputs[1] = True  # relay still reads ON: not idle
    await e.ctrl.verify_guards()
    assert e.ctrl.view(2).guard_state == "in_flight"
    e.link.outputs[1] = False
    e.link.pulse_remaining[2] = 0
    await e.ctrl.verify_guards()
    assert e.ctrl.view(2).guard_state == "none"
    await e.ctrl.pulse(2)  # a new press is possible again
    assert len(e.link.sets()) == 2


async def test_in_run_clear_works_without_pulse_status_support_when_time_and_readback_agree():
    e = await Env().start()
    e.link.pulse_supported = False
    e.link.pulse_timeout = True
    with pytest.raises(PulseOutcomeUnknown):
        await e.ctrl.pulse(2)
    e.link.outputs[1] = False
    e.clock.t += 0.7
    await e.ctrl.verify_guards()
    assert e.ctrl.view(2).guard_state == "none"


async def test_an_old_persisted_guard_is_not_a_current_guard_and_nothing_is_replayed():
    # 0.1.3 owner change: pulse protection is RAM-only; a 0.1.2 store payload is ignored (it can no longer be current)
    e = await Env(data=guard_store("in_flight")).start()
    assert e.ctrl.view(2).guard_state == "none"
    assert e.link.sets() == []
    await e.ctrl.pulse(2)  # re-derived from the hardware: OFF and no active timer
    assert len(e.link.sets()) == 1





async def test_uncertain_pulse_stays_blocked_until_explicit_confirmation_that_sends_and_stores_nothing():
    e = await Env().start()
    e.link.pulse_timeout = True
    e.link.pulse_supported = False
    with pytest.raises(PulseOutcomeUnknown):
        await e.ctrl.pulse(2)
    e.link.pulse_timeout = False
    e.link.outputs[1] = True
    with pytest.raises(CommandRejected) as err:
        await e.ctrl.clear_guard_manual(2)  # relay reads ON: do not unblock
    assert err.value.reason == "output_on"
    e.link.outputs[1] = False
    await e.ctrl.clear_guard_manual(2)
    assert e.ctrl.view(2).guard_state == "none" and len(e.link.sets()) == 1 and e.pulse_saves() == 0
    e.link.online = False
    with pytest.raises(CommandRejected):
        await e.ctrl.clear_guard_manual(2)


async def test_pulse_on_a_persistent_channel_is_rejected_and_pulse_never_creates_a_target():
    e = await Env().start()
    with pytest.raises(CommandRejected) as err:
        await e.ctrl.pulse(1)
    assert err.value.reason == "mode"
    await e.ctrl.pulse(2)
    assert 2 not in e.storage.doc.outputs or e.storage.doc.outputs[2].desired is None


async def test_disabled_child_cannot_pulse():
    e = await Env().start()
    e.ctrl.set_enabled(2, False)
    with pytest.raises(CommandRejected) as err:
        await e.ctrl.pulse(2)
    assert err.value.reason == "disabled"
