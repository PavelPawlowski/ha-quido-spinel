"""Uncertainty is established synchronously (RAM only, 0.1.3): there is no awaited persistence window in which a message could
call the moment a normal wait. FakeLink + fake clock only."""

import pytest

from custom_components.quido_spinel.controller import CommandRejected
from tests.test_pulse_watchdog import Env


async def test_watchdog_final_unverified_outcome_is_not_a_normal_wait_at_the_same_instant():
    e = await Env().start()
    await e.ctrl.pulse(2)
    e.link.read_fail = True  # the end can never be proven
    await e.sched.advance(15)  # 0.5 s + 0.1 s + 10 s grace
    assert e.ctrl.view(2).guard_state == "uncertain" and e.ctrl.guard_repair_needed(2)
    with pytest.raises(CommandRejected) as exc:
        await e.ctrl.pulse(2)
    assert exc.value.reason == "guard" and e.link.sets() == [("pulse", 2, 1)]


async def test_normal_in_flight_has_no_repair_and_a_verified_release_cleans_the_flag():
    e = await Env().start()
    await e.ctrl.pulse(2)
    assert not e.ctrl.guard_repair_needed(2)  # no premature Repair in the normal wait
    e.idle(2)
    await e.sched.advance(0.7)
    assert e.ctrl.view(2).guard_state == "none" and not e.ctrl.guard_repair_needed(2)
    await e.ctrl.pulse(2)  # a verified release leaves nothing behind
    assert e.link.sets() == [("pulse", 2, 1), ("pulse", 2, 1)]


async def test_unproven_end_stays_guard_and_manual_clear_cleans_everything_without_a_store_write():
    e = await Env().start()
    await e.ctrl.pulse(2)
    e.link.read_fail = True
    await e.sched.advance(15)
    assert e.ctrl.guard_repair_needed(2) and e.ctrl._pulse_guard_reason(2) == "guard"
    e.link.read_fail = False
    e.idle(2)
    await e.ctrl.clear_guard_manual(2)
    assert e.ctrl.view(2).guard_state == "none" and not e.ctrl.guard_repair_needed(2)
    await e.ctrl.pulse(2)
    assert not e.ctrl.guard_repair_needed(2) and len(e.link.sets()) == 2
    assert e.pulse_saves() == 0
