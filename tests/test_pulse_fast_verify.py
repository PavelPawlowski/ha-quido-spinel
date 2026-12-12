"""0.1.3 fast verification: first targeted check at handoff + length + 0.1 s, never earlier; 0x30 OFF plus a valid 0x33 zero
(when supported) releases; positive remaining time is scheduled on the 0.5 s tick; bounded grace; no busy loop."""

import pytest

from custom_components.quido_spinel.controller import CommandRejected
from custom_components.quido_spinel.protocol.tcp import DeviceError, RequestTimeout
from tests.pulse_env import Env


def reads(e, since):
    return [c for c in e.link.calls[since:] if c[0] in ("read", "read_pulse")]


async def test_no_readback_before_length_plus_100ms_and_release_right_after():
    e = await Env(pulse_s=1.0).start()
    await e.ctrl.pulse(2)
    mark = len(e.link.calls)
    e.idle(2)
    await e.sched.advance(1.09)
    assert reads(e, mark) == [] and e.ctrl.view(2).guard_state == "in_flight"
    await e.sched.advance(0.03)
    assert reads(e, mark) == [("read",), ("read_pulse", 2)]  # exactly one 0x30 and one 0x33
    assert e.ctrl.view(2).guard_state == "none"


async def test_unsupported_0x33_releases_on_verified_off_after_the_minimum_time():
    e = await Env(pulse_s=1.0).start()
    e.link.pulse_supported = False
    await e.ctrl.pulse(2)
    e.idle(2)
    await e.sched.advance(1.12)
    assert e.ctrl.view(2).guard_state == "none"


async def test_positive_remaining_time_is_scheduled_on_the_tick_not_polled():
    e = await Env(pulse_s=3.0).start()
    await e.ctrl.pulse(2)  # relay ON, 6 ticks remaining on the fake device
    await e.sched.advance(3.05)
    mark = len(e.link.calls)
    e.link.pulse_remaining[2] = 4  # device still reports 2 s left at the first check
    await e.sched.advance(0.1)
    assert len(reads(e, mark)) == 2  # the first check only
    mark = len(e.link.calls)
    await e.sched.advance(1.9)
    assert reads(e, mark) == []  # sleeping until remaining*0.5 s + margin, not busy-polling
    e.idle(2)
    await e.sched.advance(0.4)
    assert e.ctrl.view(2).guard_state == "none"


async def test_on_without_time_information_retries_at_a_minimum_interval_and_ends_uncertain_after_the_grace():
    e = await Env(pulse_s=1.0).start()
    e.link.pulse_supported = False
    await e.ctrl.pulse(2)  # stays ON, never idle
    mark = len(e.link.calls)
    await e.sched.advance(10.9)  # deadline is length + 0.1 + 10 s grace = 11.1 s
    assert e.ctrl.view(2).guard_state == "in_flight"
    await e.sched.advance(0.3)
    assert e.ctrl.view(2).guard_state == "uncertain" and e.ctrl.guard_repair_needed(2)
    n = len(reads(e, mark))
    assert 10 <= len([c for c in reads(e, mark) if c == ("read",)]) <= 24  # ~0.5 s pacing over the window: bounded, no busy loop
    await e.sched.advance(30)
    assert len(reads(e, mark)) == n  # nothing is polled after it became uncertain


@pytest.mark.parametrize("err", [DeviceError(3), DeviceError(4), DeviceError(5), RequestTimeout("t")])
async def test_unknown_0x33_replies_are_never_unsupported_never_evidence(err):
    e = await Env(pulse_s=1.0).start()
    await e.ctrl.pulse(2)
    e.idle(2)
    e.link.pulse_error = err
    await e.sched.advance(12)
    assert e.ctrl.view(2).guard_state == "uncertain" and e.ctrl.guard_repair_needed(2)
    with pytest.raises(CommandRejected) as rej:
        await e.ctrl.pulse(2)  # wait mode stays blocked
    assert rej.value.reason == "guard"


async def test_an_off_read_across_a_connection_change_is_not_evidence():
    e = await Env(pulse_s=1.0).start()
    await e.ctrl.pulse(2)
    e.idle(2)
    orig = e.link.read_pulse
    state = {"first": True}

    async def hop(ch):
        res = await orig(ch)
        if state["first"]:
            state["first"] = False
            e.link.epoch += 1  # the link reconnected while the reply was outstanding
        return res

    e.link.read_pulse = hop
    await e.sched.advance(1.12)
    assert e.ctrl.view(2).guard_state == "in_flight"  # not released by that reading
    await e.sched.advance(0.7)
    assert e.ctrl.view(2).guard_state == "none"  # a fresh reading on the stable connection is


async def test_a_reading_is_not_evidence_after_the_mode_generation_changed():
    e = await Env(pulse_s=1.0).start()
    await e.ctrl.pulse(2)
    e.idle(2)
    e.cfg[2].mode_epoch += 1
    await e.sched.advance(1.5)
    await e.ctrl.verify_guards()
    assert e.ctrl.view(2).guard_state != "none"


async def test_the_poll_cycle_cannot_verify_earlier_than_the_threshold():
    e = await Env(pulse_s=3.0).start()
    await e.ctrl.pulse(2)
    e.idle(2)
    mark = len(e.link.calls)
    await e.sched.advance(2.0)
    await e.ctrl.verify_guards()
    assert reads(e, mark) == [] and e.ctrl.view(2).guard_state == "in_flight"
