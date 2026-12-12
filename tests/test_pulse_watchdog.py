"""Timed pulse verification (0.1.3): a normal confirmed pulse releases its in-memory guard by a targeted
readback after ``length + 0.1 s`` (no wait for the 30 s cycle); an unprovable end becomes ``uncertain`` after a bounded
grace. Exact fast-path timing: tests/test_pulse_fast_verify.py. Deterministic fake clock/sleeper, FakeLink only (no socket, no hardware)."""

import asyncio

import pytest

from custom_components.quido_spinel.controller import (
    CommandRejected,
    OutputConfig,
    OutputController,
    PulseOutcomeUnknown,
)
from tests.pulse_env import FP, Env, Sched  # noqa: F401 - shared deterministic environment


async def test_normal_pulse_releases_its_guard_by_a_targeted_readback_at_length_plus_100_ms():
    e = await Env().start()
    await e.ctrl.pulse(2)
    assert e.ctrl.view(2).guard_state == "in_flight"
    before = len(e.reads())
    e.idle(2)  # the contact returned
    await e.sched.advance(0.55)
    assert e.ctrl.view(2).guard_state == "in_flight" and len(e.reads()) == before  # no early readback
    await e.sched.advance(0.1)  # 0.5 s + 0.1 s elapsed
    assert e.ctrl.view(2).guard_state == "none"
    assert e.link.sets() == [("pulse", 2, 1)]  # one 0x23, never an OFF, never a repeat
    assert e.sched.pending() == 0


async def test_unsupported_0x33_with_off_readback_releases_by_the_same_run_elapsed_rule():
    e = await Env().start()
    e.link.pulse_supported = False
    await e.ctrl.pulse(2)
    e.idle(2)
    await e.sched.advance(0.7)
    assert e.ctrl.view(2).guard_state == "none"


async def test_output_still_on_after_the_grace_becomes_uncertain_and_the_watchdog_ends():
    e = await Env().start()
    await e.ctrl.pulse(2)  # the fake keeps the relay ON
    await e.sched.advance(0.7)
    assert e.ctrl.view(2).guard_state == "in_flight"  # first check failed: still only a normal wait
    await e.sched.advance(60)
    assert e.ctrl.view(2).guard_state == "uncertain"
    assert e.sched.pending() == 0 and e.link.sets() == [("pulse", 2, 1)]


async def test_remaining_pulse_time_blocks_the_release_until_the_grace_ends():
    e = await Env().start()
    await e.ctrl.pulse(2)
    e.link.outputs[1] = False
    e.link.pulse_remaining[2] = 3
    await e.sched.advance(0.7)
    assert e.ctrl.view(2).guard_state == "in_flight"
    await e.sched.advance(60)
    assert e.ctrl.view(2).guard_state == "uncertain"


async def test_a_failed_readback_is_retried_only_within_the_grace_then_uncertain():
    e = await Env().start()
    await e.ctrl.pulse(2)
    e.idle(2)
    e.link.read_fail = True
    await e.sched.advance(0.7)
    assert e.ctrl.view(2).guard_state == "in_flight"
    await e.sched.advance(60)
    assert e.ctrl.view(2).guard_state == "uncertain"
    n = len(e.reads())
    await e.sched.advance(600)
    assert len(e.reads()) == n and e.sched.pending() == 0  # no endless busy retry


async def test_a_transient_failure_then_idle_still_releases_within_the_grace():
    e = await Env().start()
    await e.ctrl.pulse(2)
    e.idle(2)
    e.link.read_fail = True
    await e.sched.advance(0.7)
    e.link.read_fail = False
    await e.sched.advance(0.7)
    assert e.ctrl.view(2).guard_state == "none"


async def test_offline_at_the_deadline_never_releases_and_ends_uncertain():
    e = await Env().start()
    await e.ctrl.pulse(2)
    e.idle(2)
    e.link.online = False
    await e.sched.advance(60)
    assert e.ctrl.view(2).guard_state == "uncertain"


async def test_rejected_ack_clears_the_guard_and_schedules_nothing():
    e = await Env().start()

    async def refuse(ch, ticks):
        from custom_components.quido_spinel.protocol.tcp import DeviceError

        raise DeviceError(3)

    e.link.start_pulse = refuse
    with pytest.raises(CommandRejected):
        await e.ctrl.pulse(2)
    assert e.ctrl.view(2).guard_state == "none" and e.sched.pending() == 0


async def test_an_unclear_ack_is_uncertain_at_once_and_has_no_timed_release():
    e = await Env().start()
    e.link.pulse_timeout = True
    with pytest.raises(PulseOutcomeUnknown):
        await e.ctrl.pulse(2)
    assert e.ctrl.view(2).guard_state == "uncertain" and e.sched.pending() == 0


async def test_shutdown_cancels_the_watchdog_and_forgets_the_ram_only_pulse():
    e = await Env().start()
    await e.ctrl.pulse(2)
    e.idle(2)
    e.ctrl.begin_shutdown()
    n = len(e.reads())
    await e.sched.advance(60)
    assert e.ctrl.view(2).guard_state == "none" and len(e.reads()) == n and e.sched.pending() == 0


async def test_unload_and_device_disable_cancel_the_watchdog_and_forget_the_ram_only_pulse():
    e = await Env().start()
    await e.ctrl.pulse(2)
    await e.ctrl.pulse(3)
    e.idle(2)
    e.idle(3)
    e.ctrl.set_enabled(2, False)
    await e.ctrl.shutdown()
    await e.sched.advance(60)
    assert e.ctrl.view(2).guard_state == "none" and e.ctrl.view(3).guard_state == "none"
    assert e.sched.pending() == 0


async def test_each_output_has_its_own_deadline_and_they_do_not_mix():
    e = await Env().start()
    await e.ctrl.pulse(2)  # 0.5 s -> check at 0.6 s
    await e.ctrl.pulse(3)  # 1.0 s -> check at 1.1 s
    e.idle(2)  # 3 stays on
    await e.sched.advance(0.7)
    assert e.ctrl.view(2).guard_state == "none" and e.ctrl.view(3).guard_state == "in_flight"
    e.idle(3)
    await e.sched.advance(0.6)
    assert e.ctrl.view(3).guard_state == "none"


async def test_a_second_pulse_while_the_guard_is_set_is_rejected_and_never_retriggers():
    e = await Env().start()
    await e.ctrl.pulse(2)
    with pytest.raises(CommandRejected) as err:
        await e.ctrl.pulse(2)
    assert err.value.reason == "in_progress"
    assert e.link.sets() == [("pulse", 2, 1)]


async def test_concurrent_rapid_presses_send_exactly_one_pulse():
    e = await Env().start()
    res = await asyncio.gather(*(e.ctrl.pulse(2) for _ in range(5)), return_exceptions=True)
    assert sum(r is None for r in res) == 1
    assert e.link.sets() == [("pulse", 2, 1)]


async def test_an_old_watchdog_never_releases_the_guard_of_a_newer_pulse():
    e = await Env().start()
    await e.ctrl.pulse(2)
    e.idle(2)
    await e.sched.advance(0.7)
    assert e.ctrl.view(2).guard_state == "none"
    await e.ctrl.pulse(2)  # second pulse, relay ON again
    await e.sched.advance(1.0)
    assert e.ctrl.view(2).guard_state == "in_flight"
    assert e.link.sets() == [("pulse", 2, 1), ("pulse", 2, 1)]


async def test_a_mode_epoch_change_stops_the_watchdog_without_touching_the_guard():
    e = await Env().start()
    await e.ctrl.pulse(2)
    e.idle(2)
    e.cfg[2].mode_epoch += 1
    await e.sched.advance(60)
    assert e.ctrl.view(2).guard_state == "in_flight" and e.sched.pending() == 0


async def test_a_cyclic_verify_racing_the_watchdog_releases_once_without_error():
    e = await Env().start()
    await e.ctrl.pulse(2)
    e.idle(2)
    e.sched.t += 0.7  # time passed without the sleeper firing yet
    await e.ctrl.verify_guards()
    assert e.ctrl.view(2).guard_state == "none"
    await e.sched.advance(60)
    assert e.ctrl.view(2).guard_state == "none"
