"""Per-output pulse mode: default ``wait`` keeps the in-process guard; opt-in ``restart`` lets a new explicit press
overwrite a running/uncertain pulse. Never an implicit retry/replay/queue, never a 0x20, never a stored guard."""

import asyncio

import pytest

from custom_components.quido_spinel.controller import CommandRejected, PulseOutcomeUnknown
from custom_components.quido_spinel.protocol.tcp import DeviceError
from tests.pulse_env import Env


def pulses(e):
    return [c for c in e.link.calls if c[0] == "pulse"]


async def test_wait_mode_is_the_default_and_a_second_press_during_the_pulse_is_refused():
    e = await Env().start()
    assert e.cfg[2].pulse_mode == "wait"
    await e.ctrl.pulse(2)
    with pytest.raises(CommandRejected) as rej:
        await e.ctrl.pulse(2)
    assert rej.value.reason == "in_progress" and len(pulses(e)) == 1


async def test_restart_mode_overwrites_a_running_pulse_even_though_the_output_is_on_and_shortens_it():
    e = await Env(pulse_s=4.0, mode="restart").start()
    await e.ctrl.pulse(2)
    assert e.link.outputs[1] is True
    await e.sched.advance(1.0)
    e.cfg[2].pulse_s = 0.5  # a shorter pulse may shorten the older one
    await e.ctrl.pulse(2)
    assert pulses(e) == [("pulse", 2, 8), ("pulse", 2, 1)]
    assert not [c for c in e.link.calls if c[0] == "set"]  # never an automatic 0x20 OFF
    e.idle(2)
    await e.sched.advance(0.7)
    assert e.ctrl.view(2).guard_state == "none"  # tracked by the NEW pulse (0.5 s + 0.1 s), not the old 4 s one
    assert e.pulse_saves() == 0


async def test_the_old_watchdog_never_releases_or_overwrites_the_newest_pulse():
    e = await Env(pulse_s=1.0, mode="restart").start()
    await e.ctrl.pulse(2)
    await e.sched.advance(0.5)
    await e.ctrl.pulse(2)  # new pulse handed over at t=0.5; the first watchdog would fire at 1.1
    e.idle(2)
    await e.sched.advance(0.7)  # t=1.2: the old watchdog's moment has passed, the new one's (1.6) has not
    assert e.ctrl.view(2).guard_state == "in_flight"
    await e.sched.advance(0.5)
    assert e.ctrl.view(2).guard_state == "none"


async def test_a_reading_in_flight_for_the_old_pulse_cannot_release_the_new_one():
    e = await Env(pulse_s=1.0, mode="restart").start()
    await e.ctrl.pulse(2)
    e.idle(2)
    orig = e.link.read_pulse
    fired = {"n": 0}

    async def during(ch):
        res = await orig(ch)
        if not fired["n"]:
            fired["n"] = 1
            e.link.outputs[1] = True  # the user's new press lands while the old check awaits its reply
            await e.ctrl.pulse(2)
        return res

    e.link.read_pulse = during
    await e.sched.advance(1.15)
    assert len(pulses(e)) == 2 and e.ctrl.view(2).guard_state == "in_flight"  # old reading was OFF, yet nothing released


async def test_restart_mode_overwrites_an_uncertain_pulse_after_a_lost_ack_without_any_retry():
    e = await Env(mode="restart").start()
    e.link.pulse_timeout = True
    with pytest.raises(PulseOutcomeUnknown):
        await e.ctrl.pulse(2)
    assert len(pulses(e)) == 1 and e.ctrl.view(2).guard_state == "uncertain"
    await e.sched.advance(60)
    assert len(pulses(e)) == 1  # no automatic retry or replay, ever
    e.link.pulse_timeout = False
    await e.ctrl.pulse(2)  # only the explicit press
    assert len(pulses(e)) == 2 and e.ctrl.view(2).guard_state == "in_flight"


async def test_wait_mode_stays_blocked_after_a_lost_ack():
    e = await Env().start()
    e.link.pulse_timeout = True
    with pytest.raises(PulseOutcomeUnknown):
        await e.ctrl.pulse(2)
    with pytest.raises(CommandRejected) as rej:
        await e.ctrl.pulse(2)
    assert rej.value.reason == "guard" and len(pulses(e)) == 1


@pytest.mark.parametrize("what,reason", [("offline", "offline"), ("identity", "identity")])
async def test_restart_press_while_unavailable_is_rejected_and_never_queued(what, reason):
    e = await Env(mode="restart").start()
    await e.ctrl.pulse(2)
    if what == "offline":
        e.link.online = False
    else:
        e.link.identity_ok = False
    with pytest.raises(CommandRejected) as rej:
        await e.ctrl.pulse(2)
    assert rej.value.reason == reason
    e.link.online, e.link.identity_ok = True, True
    await e.sched.advance(30)
    assert len(pulses(e)) == 1  # nothing was queued for later


async def test_restart_mode_does_not_apply_to_other_types_or_channels():
    e = await Env(mode="restart").start()
    with pytest.raises(CommandRejected) as rej:
        await e.ctrl.pulse(1)  # a switch output
    assert rej.value.reason == "mode"
    await e.ctrl.pulse(3)  # channel 3 keeps the default mode
    with pytest.raises(CommandRejected) as rej:
        await e.ctrl.pulse(3)
    assert rej.value.reason == "in_progress"
    await e.ctrl.pulse(2)
    await e.ctrl.pulse(2)  # channel 2 restarts independently
    assert len(pulses(e)) == 3


async def test_a_press_overlapping_the_send_of_the_previous_one_is_refused_in_both_modes_OPEN_QUESTION():
    # Owner has NOT decided between rejecting and queuing an overlapping press; the conservative reject is implemented.
    for mode in ("wait", "restart"):
        e = await Env(mode=mode).start()
        gate = asyncio.Event()
        orig = e.link.start_pulse

        async def slow(ch, ticks, orig=orig, gate=gate):
            await gate.wait()
            await orig(ch, ticks)

        e.link.start_pulse = slow
        first = asyncio.ensure_future(e.ctrl.pulse(2))
        await e.sched.settle()
        with pytest.raises(CommandRejected) as rej:
            await e.ctrl.pulse(2)
        assert rej.value.reason == "in_progress"
        gate.set()
        await first
        assert len(pulses(e)) == 1


async def test_restart_press_refused_by_the_device_keeps_tracking_the_previous_pulse():
    e = await Env(pulse_s=1.0, mode="restart").start()
    await e.ctrl.pulse(2)
    e.link.start_error = DeviceError(3)
    with pytest.raises(CommandRejected) as rej:
        await e.ctrl.pulse(2)
    assert rej.value.reason == "device_error"
    assert e.ctrl.view(2).guard_state == "in_flight"  # the old pulse is untouched on the device
    e.link.start_error = None
    e.idle(2)
    await e.sched.advance(1.2)
    assert e.ctrl.view(2).guard_state == "none"  # and its own verification still ran
