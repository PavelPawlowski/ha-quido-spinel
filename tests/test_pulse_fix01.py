"""Fix01 (independent QA findings 1-3): lost continuity, 0x33 error classification, timing from the real handoff.
(0.1.3: pulse state is RAM-only; margins are length + 0.1 s; tests that asserted persistence were adapted or removed, see REPORT.)"""

import asyncio

import pytest

from custom_components.quido_spinel.controller import CommandRejected, PulseOutcomeUnknown
from custom_components.quido_spinel.protocol.tcp import DeviceError, InvalidResponse, RequestTimeout
from tests.test_pulse_watchdog import Env


# ---- finding 1: cancelled watchdog / lost continuity must stay visible ---------------------------
async def test_a_normal_success_is_not_a_repair_right_after_the_pulse():
    e = await Env().start()
    await e.ctrl.pulse(2)
    assert e.ctrl.view(2).guard_state == "in_flight" and not e.ctrl.guard_repair_needed(2)


async def test_a_disabled_and_re_enabled_channel_forgets_the_ram_only_pulse_and_replays_nothing():
    e = await Env().start()
    await e.ctrl.pulse(2)
    e.ctrl.set_enabled(2, False)
    e.ctrl.set_enabled(2, True)
    assert e.ctrl.view(2).guard_state == "none" and not e.ctrl.guard_repair_needed(2)
    assert e.link.sets() == [("pulse", 2, 1)]  # nothing was replayed or switched


async def test_after_re_enable_a_wait_press_is_derived_from_the_hardware_not_from_old_state():
    e = await Env().start()
    await e.ctrl.pulse(2)
    e.ctrl.set_enabled(2, False)
    e.ctrl.set_enabled(2, True)
    await e.ctrl.bootstrap(await e.link.read_outputs())
    with pytest.raises(CommandRejected) as err:
        await e.ctrl.pulse(2)  # relay still reads ON: wait mode refuses
    assert err.value.reason == "output_on"
    e.idle(2)
    await e.ctrl.pulse(2)
    assert e.link.sets() == [("pulse", 2, 1), ("pulse", 2, 1)]





# ---- finding 2: only a clean ACK 02 is "unsupported" -----------------------------------------------------------
BAD = [DeviceError(3), DeviceError(4), DeviceError(5), DeviceError(255), DeviceError(2, b"\x01"), RequestTimeout("x"), InvalidResponse("x")]


@pytest.mark.parametrize("err", BAD, ids=lambda e: f"{type(e).__name__}-{getattr(e, 'ack', '')}-{bool(getattr(e, 'payload', b''))}")
async def test_a_0x33_error_other_than_a_clean_ack02_blocks_the_preflight_and_sends_nothing(err):
    e = await Env().start()
    e.link.pulse_error = err
    with pytest.raises(CommandRejected) as r:
        await e.ctrl.pulse(2)
    assert r.value.reason == "unverified" and e.link.sets() == [] and e.ctrl.view(2).guard_state == "none"


@pytest.mark.parametrize("err", BAD, ids=lambda e: f"{type(e).__name__}-{getattr(e, 'ack', '')}-{bool(getattr(e, 'payload', b''))}")
async def test_a_0x33_error_other_than_a_clean_ack02_never_releases_a_guard(err):
    e = await Env().start()
    await e.ctrl.pulse(2)
    e.idle(2)
    e.link.pulse_error = err
    await e.sched.advance(5)
    await e.ctrl.verify_guards()
    assert e.ctrl.view(2).guard_state in ("in_flight", "uncertain")
    await e.sched.advance(60)
    assert e.ctrl.view(2).guard_state == "uncertain"


async def test_a_clean_ack02_remains_the_only_unsupported_evidence():
    e = await Env().start()
    e.link.pulse_error = DeviceError(2)
    await e.ctrl.pulse(2)  # preflight accepts: 0x33 is unsupported
    e.idle(2)
    await e.sched.advance(0.7)
    assert e.ctrl.view(2).guard_state == "none"


# ---- finding 3: the margin starts at the real handoff -----------------------------------------------------------
def _delayed(e, *, ack_latency=0.0, fail=None, idle_at_ack=False):
    gate = asyncio.Event()
    entered = asyncio.Event()
    original = e.link.start_pulse

    async def delayed(ch, ticks):
        entered.set()
        await gate.wait()  # broker/dispatcher queue before the bytes are handed over
        try:
            await original(ch, ticks)  # marks the handoff
        finally:
            e.sched.t += ack_latency  # time between handoff and ACK
            if idle_at_ack:
                e.idle(ch)  # the contact has returned by the time the ACK is processed
        if fail:
            raise fail

    e.link.start_pulse = delayed
    return gate, entered


async def test_the_margin_starts_at_the_handoff_not_at_the_queue_entry():
    e = await Env().start()
    e.link.pulse_supported = False
    gate, entered = _delayed(e)
    task = asyncio.create_task(e.ctrl.pulse(2))
    await entered.wait()
    e.sched.t += 10  # before handoff
    gate.set()
    await task
    e.idle(2)
    await e.sched.advance(0.55)
    assert e.ctrl.view(2).guard_state == "in_flight"
    await e.sched.advance(0.1)
    assert e.ctrl.view(2).guard_state == "none"


async def test_handoff_ack_and_release_are_three_distinct_events():
    e = await Env().start()
    gate, entered = _delayed(e, ack_latency=0.3, idle_at_ack=True)
    task = asyncio.create_task(e.ctrl.pulse(2))
    await entered.wait()
    e.sched.t += 10  # before handoff
    gate.set()
    await task  # handoff at +10, ACK at +10.3
    await e.sched.advance(0.2)  # 0.5 s after the handoff
    assert e.ctrl.view(2).guard_state == "in_flight"
    await e.sched.advance(0.2)  # 0.7 s after the handoff (0.5 s + 0.1 s)
    assert e.ctrl.view(2).guard_state == "none"


async def test_a_cyclic_verification_during_a_delayed_send_cannot_release_early():
    e = await Env().start()
    e.link.pulse_supported = False
    gate, entered = _delayed(e)
    task = asyncio.create_task(e.ctrl.pulse(2))
    await entered.wait()
    e.sched.t += 10
    await e.ctrl.verify_guards()  # relay reads OFF only because nothing was sent yet
    assert e.ctrl.view(2).guard_state == "in_flight"
    gate.set()
    await task
    assert e.ctrl.view(2).guard_state == "in_flight"


async def test_a_no_ack_outcome_is_measured_from_the_handoff_and_never_early_inactive():
    e = await Env().start()
    gate, entered = _delayed(e, ack_latency=0.3, fail=RequestTimeout("ack lost"))
    e.link.pulse_supported = False
    task = asyncio.create_task(e.ctrl.pulse(2))
    await entered.wait()
    e.sched.t += 10
    gate.set()
    with pytest.raises(PulseOutcomeUnknown):
        await task
    e.idle(2)
    assert e.ctrl.view(2).guard_state == "uncertain"
    await e.ctrl.verify_guards()  # 0.3 s after the handoff (the timeout itself took 0.3 s): too early
    assert e.ctrl.view(2).guard_state == "uncertain"
    e.sched.t += 0.4
    await e.ctrl.verify_guards()
    assert e.ctrl.view(2).guard_state == "none"


async def test_repeated_pulses_on_one_channel_use_their_own_handoff_and_do_not_mix_channels():
    e = await Env().start()
    await e.ctrl.pulse(2)
    e.idle(2)
    await e.sched.advance(0.7)
    assert e.ctrl.view(2).guard_state == "none"
    e.sched.t += 5
    await e.ctrl.pulse(2)
    await e.ctrl.pulse(3)  # another channel, later handoff
    e.idle(2)
    await e.sched.advance(0.7)
    assert e.ctrl.view(2).guard_state == "none" and e.ctrl.view(3).guard_state == "in_flight"
