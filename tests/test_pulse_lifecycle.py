"""RAM-only pulse lifecycle and concurrency (controller level, deterministic): stop/unload/disable/epoch/connection generation,
parallel channels, bounded memory, repeated presses. A stale watchdog/reading/ACK never touches a newer pulse."""

import asyncio

import pytest

from custom_components.quido_spinel.controller import CommandRejected, PulseOutcomeUnknown
from custom_components.quido_spinel.protocol.tcp import InvalidResponse
from tests.pulse_env import Env


def pulses(e):
    return [c for c in e.link.calls if c[0] == "pulse"]


async def test_malformed_0x33_is_never_unsupported_never_evidence():
    e = await Env(pulse_s=1.0).start()
    await e.ctrl.pulse(2)
    e.idle(2)
    e.link.pulse_error = InvalidResponse("garbled")
    await e.sched.advance(12)
    assert e.ctrl.view(2).guard_state == "uncertain"


async def test_wait_mode_after_0x33_timeout_stays_blocked_but_restart_mode_may_execute():
    from custom_components.quido_spinel.protocol.tcp import RequestTimeout

    for mode, blocked in (("wait", True), ("restart", False)):
        e = await Env(pulse_s=1.0, mode=mode).start()
        await e.ctrl.pulse(2)
        e.idle(2)
        e.link.pulse_error = RequestTimeout("t")
        await e.sched.advance(12)
        assert e.ctrl.view(2).guard_state == "uncertain"
        e.link.pulse_error = None
        if blocked:
            with pytest.raises(CommandRejected) as rej:
                await e.ctrl.pulse(2)
            assert rej.value.reason == "guard" and len(pulses(e)) == 1
        else:
            await e.ctrl.pulse(2)
            assert len(pulses(e)) == 2


async def test_two_channels_run_and_verify_independently_in_parallel():
    e = await Env(pulse_s=1.0, mode="restart").start()
    e.cfg[3].pulse_mode = "restart"
    await asyncio.gather(e.ctrl.pulse(2), e.ctrl.pulse(3))
    assert sorted(c[1] for c in pulses(e)) == [2, 3]
    e.idle(2)
    await e.sched.advance(1.2)
    assert e.ctrl.view(2).guard_state == "none" and e.ctrl.view(3).guard_state == "in_flight"
    e.idle(3)
    await e.sched.advance(1.2)  # channel 3 still reported 1 s remaining at its first check: re-checked on the tick schedule
    assert e.ctrl.view(3).guard_state == "none"


async def test_memory_stays_bounded_by_the_output_count_over_many_presses():
    e = await Env(pulse_s=0.5, mode="restart").start()
    e.cfg[3].pulse_mode = "restart"
    for _ in range(200):
        await e.ctrl.pulse(2)
        await e.ctrl.pulse(3)
    assert set(e.ctrl._pulses) <= {2, 3} and len(e.ctrl._pulses) <= 2
    assert len(e.ctrl._watchdogs) <= 2  # the replaced watchdogs were cancelled, not accumulated
    e.idle(2)
    e.idle(3)
    await e.sched.advance(30)
    assert e.ctrl._pulses == {} and e.ctrl._watchdogs == {}


async def test_shutdown_during_the_verification_read_does_not_release_or_raise():
    e = await Env(pulse_s=1.0).start()
    await e.ctrl.pulse(2)
    e.idle(2)
    orig = e.link.read_pulse

    async def slow(ch):
        res = await orig(ch)
        e.ctrl.begin_shutdown()  # the unload lands while the reply is outstanding
        return res

    e.link.read_pulse = slow
    await e.sched.advance(1.2)
    assert e.ctrl.view(2).guard_state == "none" and e.ctrl._pulses == {}
    assert len(pulses(e)) == 1 and not [c for c in e.link.calls if c[0] == "set"]


async def test_epoch_change_while_sending_never_sends_and_leaves_nothing_behind():
    e = await Env().start()
    gate = asyncio.Event()
    orig = e.link.read_outputs

    async def held():
        await gate.wait()
        return await orig()

    e.link.read_outputs = held
    task = asyncio.ensure_future(e.ctrl.pulse(2))
    await e.sched.settle()
    e.cfg[2].mode_epoch += 1  # the type/mode generation changed meanwhile
    gate.set()
    with pytest.raises(CommandRejected) as rej:
        await task
    assert rej.value.reason == "mode" and pulses(e) == [] and e.ctrl._pulses == {}


async def test_connection_generation_change_during_a_send_is_an_unknown_outcome_never_a_replay():
    e = await Env().start()
    e.link.pulse_timeout = True
    with pytest.raises(PulseOutcomeUnknown):
        await e.ctrl.pulse(2)
    e.link.epoch += 1  # reconnect
    e.link.pulse_timeout = False
    await e.sched.advance(120)
    await e.ctrl.verify_guards()
    assert len(pulses(e)) == 1  # no replay after the reconnect
    assert e.ctrl.view(2).guard_state in ("uncertain", "none")


async def test_wait_press_after_a_reload_with_a_running_hardware_timer_is_refused_and_replays_nothing():
    e = await Env(pulse_s=5.0).start()
    await e.ctrl.pulse(2)
    await e.ctrl.shutdown()  # unload: RAM state gone
    e2 = await Env(pulse_s=5.0).start()  # reload: a new controller on the same (still active) hardware
    e2.link.outputs[1] = True
    e2.link.pulse_remaining[2] = 8
    with pytest.raises(CommandRejected) as rej:
        await e2.ctrl.pulse(2)
    assert rej.value.reason == "output_on" and pulses(e2) == []
    e2.link.outputs[1] = False  # an ON-less active timer is still caught by 0x33
    with pytest.raises(CommandRejected) as rej:
        await e2.ctrl.pulse(2)
    assert rej.value.reason == "pulse_active"


async def test_pulse_never_creates_or_changes_a_persistent_target_or_other_channels():
    e = await Env(mode="restart").start()
    before = dict(e.storage.doc.outputs)
    await e.ctrl.pulse(2)
    await e.ctrl.pulse(2)
    assert e.storage.doc.outputs == before and e.link.outputs[0] is False and e.link.outputs[2] is False
