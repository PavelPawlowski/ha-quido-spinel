"""Fix03: per-channel reservation before the first await of the pulse preflight (controller level, barriers)."""

import asyncio

import pytest

from custom_components.quido_spinel.controller import CommandRejected, PulseOutcomeUnknown
from tests.test_pulse_watchdog import Env


def _sending(e, ch=2):
    """A press holds the reservation (0x23 not yet acknowledged)."""
    p = e.ctrl._pulses.get(ch)
    return p is not None and p.phase == "sending"


def _barrier(e, turns=40):
    """Hold the first preflight readback; other callers get every chance to arrive meanwhile."""
    st = {"entries": 0, "gate": None}
    orig = e.link.read_outputs

    async def read_outputs():
        st["entries"] += 1
        if st["entries"] == 1:
            if st["gate"] is not None:
                await st["gate"].wait()
            else:
                for _ in range(turns):
                    await asyncio.sleep(0)
        return await orig()

    e.link.read_outputs = read_outputs
    return st


@pytest.mark.parametrize("n", [2, 5, 20])
async def test_n_concurrent_pulses_send_one_0x23_and_reject_the_rest_as_in_progress(n):
    e = await Env().start()
    st = _barrier(e)
    res = await asyncio.gather(*(e.ctrl.pulse(2) for _ in range(n)), return_exceptions=True)
    assert e.link.sets() == [("pulse", 2, 1)]
    assert sum(r is None for r in res) == 1
    assert all(isinstance(r, CommandRejected) and r.reason == "in_progress" for r in res if r is not None)
    assert st["entries"] == 1  # the others were rejected before any preflight traffic
    assert not _sending(e) and e.ctrl.view(2).guard_state == "in_flight" and not e.ctrl.guard_repair_needed(2)


async def test_other_channels_are_not_serialised_by_a_busy_channel():
    e = await Env().start()
    st = _barrier(e)
    st["gate"] = asyncio.Event()
    first = asyncio.create_task(e.ctrl.pulse(2))
    for _ in range(10):
        await asyncio.sleep(0)
    await e.ctrl.pulse(3)  # completes while channel 2 waits in its preflight
    st["gate"].set()
    await first
    assert sorted(c[1] for c in e.link.sets()) == [2, 3]


async def test_a_preflight_failure_releases_the_channel_and_a_retry_by_the_user_works():
    e = await Env().start()
    e.link.read_fail = True
    with pytest.raises(CommandRejected) as err:
        await e.ctrl.pulse(2)
    assert err.value.reason == "unverified" and not _sending(e) and e.link.sets() == []
    e.link.read_fail = False
    await e.ctrl.pulse(2)
    assert e.link.sets() == [("pulse", 2, 1)]


async def test_no_ack_is_uncertain_and_concurrent_presses_never_retry():
    e = await Env().start()
    e.link.pulse_timeout = True
    _barrier(e)
    res = await asyncio.gather(*(e.ctrl.pulse(2) for _ in range(5)), return_exceptions=True)
    assert sum(isinstance(r, PulseOutcomeUnknown) for r in res) == 1
    assert e.link.sets() == [("pulse", 2, 1)] and e.ctrl.view(2).guard_state == "uncertain" and not _sending(e)
    with pytest.raises(CommandRejected):
        await e.ctrl.pulse(2)
    assert e.link.sets() == [("pulse", 2, 1)]


async def test_disable_while_queued_in_the_preflight_sends_nothing_and_releases():
    e = await Env().start()
    st = _barrier(e)
    st["gate"] = asyncio.Event()
    t = asyncio.create_task(e.ctrl.pulse(2))
    for _ in range(10):
        await asyncio.sleep(0)
    e.ctrl.set_enabled(2, False)
    st["gate"].set()
    with pytest.raises(CommandRejected) as err:
        await t
    assert err.value.reason == "disabled" and e.link.sets() == [] and not _sending(e)


async def test_mode_change_or_epoch_change_while_queued_sends_nothing():
    for change in ("type", "epoch"):
        e = await Env().start()
        st = _barrier(e)
        st["gate"] = asyncio.Event()
        t = asyncio.create_task(e.ctrl.pulse(2))
        for _ in range(10):
            await asyncio.sleep(0)
        if change == "type":
            e.cfg[2].type = "switch"
        else:
            e.cfg[2].mode_epoch += 1
        st["gate"].set()
        with pytest.raises(CommandRejected):
            await t
        assert e.link.sets() == [] and not _sending(e) and e.ctrl.view(2).guard_state == "none"


async def test_reconnect_or_shutdown_while_queued_sends_nothing_and_releases():
    for action in ("offline", "shutdown", "rebootstrap"):
        e = await Env().start()
        st = _barrier(e)
        st["gate"] = asyncio.Event()
        t = asyncio.create_task(e.ctrl.pulse(2))
        for _ in range(10):
            await asyncio.sleep(0)
        if action == "offline":
            e.link.online = False
        elif action == "shutdown":
            e.ctrl.begin_shutdown()
        else:
            e.ctrl._needs_bootstrap.add(2)
        st["gate"].set()
        with pytest.raises(CommandRejected):
            await t
        assert e.link.sets() == [] and not _sending(e) and e.ctrl.view(2).guard_state == "none"


async def test_targeted_verification_still_releases_after_a_concurrent_burst():
    e = await Env().start()
    _barrier(e)
    await asyncio.gather(*(e.ctrl.pulse(2) for _ in range(5)), return_exceptions=True)
    e.idle(2)
    await e.sched.advance(0.7)
    assert e.ctrl.view(2).guard_state == "none" and e.link.sets() == [("pulse", 2, 1)]


async def test_cancelling_a_queued_press_releases_the_reservation_without_a_pulse():
    e = await Env().start()
    st = _barrier(e)
    st["gate"] = asyncio.Event()
    t = asyncio.create_task(e.ctrl.pulse(2))
    for _ in range(10):
        await asyncio.sleep(0)
    assert _sending(e)
    t.cancel()
    with pytest.raises(asyncio.CancelledError):
        await t
    assert not _sending(e) and e.link.sets() == []
    await e.ctrl.pulse(2)
    assert e.link.sets() == [("pulse", 2, 1)]
