"""Fix02: the Repair for an unverifiable pulse is published as soon as the attempt ends (busy -> idle) and when a watchdog is
cancelled while its guard stays; never early during a normal confirmed pulse, never at unload/shutdown."""

import pytest

from custom_components.quido_spinel.controller import CommandRejected, PulseOutcomeUnknown
from custom_components.quido_spinel.protocol.tcp import DeviceError, RequestTimeout
from tests.test_pulse_watchdog import Env


def _watch_changes(e):
    seen = []
    e.ctrl._on_change = lambda: seen.append(e.ctrl.guard_repair_needed(2))
    return seen


async def test_no_ack_publishes_the_repair_state_when_the_attempt_ends_and_needs_no_store():
    e = await Env().start()
    seen = _watch_changes(e)
    e.link.pulse_timeout = True  # handoff happened, ACK lost
    e.backend.fail_always = True  # irrelevant now: pulse state is RAM-only (0.1.3)
    with pytest.raises(PulseOutcomeUnknown):
        await e.ctrl.pulse(2)
    assert e.ctrl.view(2).guard_state == "uncertain" and e.ctrl.guard_repair_needed(2)
    assert seen and seen[-1] is True  # the LAST publication already shows the need: no waiting for another event
    assert e.link.sets() == [("pulse", 2, 1)]  # fail closed: one 0x23, no OFF
    with pytest.raises(CommandRejected) as err:
        await e.ctrl.pulse(2)
    assert err.value.reason == "guard" and e.link.sets() == [("pulse", 2, 1)]


async def test_a_normal_confirmed_pulse_never_publishes_a_repair_need():
    e = await Env().start()
    seen = _watch_changes(e)
    await e.ctrl.pulse(2)
    assert seen and not any(seen)
    e.idle(2)
    await e.sched.advance(0.7)
    assert e.ctrl.view(2).guard_state == "none" and not any(seen)


async def test_cancelling_a_watchdog_whose_guard_stays_publishes_at_once():
    e = await Env().start()
    await e.ctrl.pulse(2)
    seen = _watch_changes(e)
    e.ctrl._cancel_watchdogs(2)  # e.g. explicit cancellation outside the disable path
    assert seen and seen[-1] is True


async def test_unload_and_shutdown_cancel_without_publishing_a_stale_repair():
    e = await Env().start()
    await e.ctrl.pulse(2)
    seen = _watch_changes(e)
    await e.ctrl.shutdown()
    e.ctrl.begin_shutdown()
    assert seen == [] and e.ctrl.view(2).guard_state == "none"  # RAM-only state is forgotten; nothing published


@pytest.mark.parametrize("ack", [2, 3, 4])
async def test_an_explicit_device_refusal_stays_a_refusal_without_guard_or_repair(ack):
    e = await Env().start()
    seen = _watch_changes(e)

    async def refuse(ch, ticks):
        raise DeviceError(ack)

    e.link.start_pulse = refuse
    with pytest.raises(CommandRejected) as err:
        await e.ctrl.pulse(2)
    assert err.value.reason == "device_error" and e.ctrl.view(2).guard_state == "none" and not any(seen)





async def test_an_unclear_ack_without_save_problems_is_unchanged_uncertain():
    e = await Env().start()
    e.link.start_pulse = None
    e.link.pulse_timeout = True
    del e.link.start_pulse
    with pytest.raises(PulseOutcomeUnknown):
        await e.ctrl.pulse(2)
    assert e.ctrl.view(2).guard_state == "uncertain" and e.ctrl.guard_repair_needed(2)
