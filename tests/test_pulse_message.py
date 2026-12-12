"""Pulse rejection reason: a plain wait (``in_progress``, no Repairs reference) only when the guard state is provably
normal; uncertain / unwatched / unprovable states stay ``guard`` (see Repairs). Never a second 0x23, never a queue."""

import asyncio

import pytest

from custom_components.quido_spinel.controller import CommandRejected
from tests.test_controller_pulse import guard_store
from tests.test_pulse_watchdog import Env


async def _reason(e, ch=2):
    with pytest.raises(CommandRejected) as err:
        await e.ctrl.pulse(ch)
    return err.value.reason


async def test_active_pulse_with_a_live_watchdog_is_a_plain_wait():
    e = await Env().start()
    await e.ctrl.pulse(2)
    assert e.ctrl._watchdogs.get(2) is not None
    assert await _reason(e) == "in_progress"
    assert e.link.sets() == [("pulse", 2, 1)] and not e.ctrl.guard_repair_needed(2)


async def test_uncertain_guard_still_points_to_repairs():
    e = await Env().start()
    e.link.pulse_timeout = True
    with pytest.raises(CommandRejected):
        await e.ctrl.pulse(2)
    e.link.pulse_timeout = False
    assert await _reason(e) == "guard" and len(e.link.sets()) == 1 and e.ctrl.guard_repair_needed(2)


async def test_a_legacy_in_flight_guard_in_the_store_is_ignored_it_is_neither_normal_nor_a_block():
    # 0.1.3: pulse state is RAM-only, a 0.1.2 payload is stale history and never "current"
    e = await Env(data=guard_store("in_flight")).start()
    await e.ctrl.pulse(2)
    assert e.link.sets() == [("pulse", 2, 1)]


async def test_closed_controller_is_never_classified_as_a_plain_wait():
    e = await Env().start()
    await e.ctrl.pulse(2)
    e.ctrl._closed = True
    assert e.ctrl._pulse_guard_reason(2) == "guard"





async def test_press_while_another_attempt_is_in_its_preflight_is_a_plain_wait_and_sends_nothing():
    e = await Env().start()
    gate = asyncio.Event()
    orig = e.link.read_outputs

    async def read_outputs():
        await gate.wait()
        return await orig()

    e.link.read_outputs = read_outputs
    first = asyncio.ensure_future(e.ctrl.pulse(2))
    for _ in range(20):
        await asyncio.sleep(0)
    assert e.ctrl._pulses[2].phase == "sending" and await _reason(e) == "in_progress"
    gate.set()
    await first
    assert e.link.sets() == [("pulse", 2, 1)]
