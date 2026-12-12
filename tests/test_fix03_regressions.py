"""Fix cycle 03: safety regressions found by independent QA of candidate ecaa870 (RED first against that source)."""

import asyncio
import math

import pytest

from custom_components.quido_spinel.controller import SEND_GUARD, CommandRejected, OutputConfig
from custom_components.quido_spinel.metering import ActionError, MeterLedger, MeterTracker
from custom_components.quido_spinel.protocol import messages as msg
from custom_components.quido_spinel.protocol.tcp import NoFreeSig, QuidoConnection, _Gate
from tests.test_controller_targets import Env
from tests.test_fix01_regressions import QueueLink
from tests.tcp_simulator import QuidoSim, sim_frame


class WriteLink(QueueLink):
    """Link that honours the send-guard contract and lets the test drop the device's ACK."""

    sim = None

    async def start_pulse(self, ch, ticks):
        self.sim.drop_next = 1
        await self.conn.request(msg.start_pulse(ch, ticks), allow_write=True, priority=1, precondition=SEND_GUARD.get())


@pytest.mark.parametrize("action", ["disable", "shutdown", "type_change"])
async def test_a_pulse_that_was_written_keeps_its_guard_when_cancelled_while_the_ack_is_outstanding(action):
    env = await Env(cfg={1: OutputConfig(type="button", pulse_s=2.0)}, outputs=1).start()
    await env.boot()
    sim = await QuidoSim().start()
    conn = QuidoConnection("127.0.0.1", sim.port, sim.state.address, request_timeout=1)
    try:
        await conn.connect()
        link = WriteLink(conn)
        link.sim = sim
        env.ctrl.link = link
        task = asyncio.create_task(env.ctrl.pulse(1))
        for _ in range(1000):
            if sim.writes:
                break
            await asyncio.sleep(0.001)
        assert sim.writes and sim.writes[0][0] == 0x23
        if action == "disable":
            env.ctrl.set_enabled(1, False)
        elif action == "shutdown":
            await env.ctrl.shutdown()
        else:
            with pytest.raises(CommandRejected) as err:
                await env.ctrl.begin_type_change(1, "switch")
            assert err.value.reason == "guard"
        try:
            await asyncio.wait_for(task, 2) if action == "type_change" else await task
        except (CommandRejected, asyncio.TimeoutError, Exception):
            pass
        if action == "type_change":
            assert env.ctrl.view(1).guard_state in ("in_flight", "uncertain")
        else:
            # 0.1.3 (RAM only): disable/shutdown end the in-memory pulse state; a wait-mode press after re-enable/reload is
            # re-derived from the hardware (see test_pulse_lifecycle.py). Nothing is stored, nothing is replayed.
            assert env.ctrl.view(1).guard_state == "none"
        assert len(sim.writes) == 1  # never retried, never replayed, no OFF
    finally:
        await conn.close()
        await sim.stop()


async def test_cancellation_after_the_write_quarantines_the_sig():
    sim = await QuidoSim().start()
    sim.drop_next = 1
    conn = QuidoConnection("127.0.0.1", sim.port, sim.state.address, request_timeout=1, quarantine=60, sig_pool=(7,))
    try:
        await conn.connect()
        task = asyncio.create_task(conn.request(msg.set_output(1, True), allow_write=True))
        for _ in range(1000):
            if sim.writes:
                break
            await asyncio.sleep(0.001)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        with pytest.raises(NoFreeSig):
            conn._alloc_sig()
    finally:
        await conn.close()
        await sim.stop()


async def test_cancellation_before_the_write_does_not_burn_a_sig():
    sim = await QuidoSim().start()
    conn = QuidoConnection("127.0.0.1", sim.port, sim.state.address, quarantine=60, sig_pool=(7,))
    try:
        await conn.connect()
        await conn._gate.acquire(0)
        task = asyncio.create_task(conn.request(msg.set_output(1, True), allow_write=True))
        await asyncio.sleep(0.02)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        conn._gate.release()
        assert conn._alloc_sig() == 7 and not sim.writes
    finally:
        await conn.close()
        await sim.stop()


async def test_a_late_ack_of_a_cancelled_write_cannot_complete_the_next_request():
    sim = await QuidoSim().start()
    sim.drop_next = 2
    conn = QuidoConnection("127.0.0.1", sim.port, sim.state.address, request_timeout=0.3, quarantine=60, sig_pool=(7, 8))
    try:
        await conn.connect()
        first = asyncio.create_task(conn.request(msg.set_output(1, True), allow_write=True))
        for _ in range(1000):
            if sim.writes:
                break
            await asyncio.sleep(0.001)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        second = asyncio.create_task(conn.request(msg.set_output(1, False), allow_write=True))
        for _ in range(1000):
            if len(sim.writes) == 2:
                break
            await asyncio.sleep(0.001)
        assert sim.requests[-1][1] == 8  # SIG 7 is quarantined, the next request uses another one
        await sim.send_raw(sim_frame(sim.state.address, 7, 0))  # the old ACK arrives late
        await asyncio.sleep(0.03)
        assert not second.done()
        await sim.send_raw(sim_frame(sim.state.address, 8, 0))
        await second
    finally:
        await conn.close()
        await sim.stop()


async def test_device_authority_reenable_needs_a_fresh_bootstrap_before_any_write():
    env = await Env(cfg={1: OutputConfig(type="switch", authority="device")}, outputs=1).start()
    await env.boot()
    env.ctrl.set_enabled(1, False)
    env.ctrl.set_enabled(1, True)
    with pytest.raises(CommandRejected) as err:
        await env.ctrl.command(1, True)
    assert err.value.reason == "needs_bootstrap" and env.link.sets() == []
    await env.ctrl.bootstrap(await env.link.read_outputs())
    await env.ctrl.command(1, True)
    assert env.link.sets() == [("set", 1, True)]


async def test_pulse_reenable_needs_a_fresh_bootstrap_too():
    env = await Env(cfg={1: OutputConfig(type="button")}, outputs=1).start()
    await env.boot()
    env.ctrl.set_enabled(1, False)
    env.ctrl.set_enabled(1, True)
    with pytest.raises(CommandRejected) as err:
        await env.ctrl.pulse(1)
    assert err.value.reason == "needs_bootstrap" and env.link.sets() == []


async def test_a_device_write_queued_while_the_channel_is_re_enabled_without_bootstrap_is_not_sent():
    env = await Env(cfg={1: OutputConfig(type="switch", authority="device")}, outputs=1).start()
    await env.boot()
    lock = env.ctrl._lock(1)
    await lock.acquire()
    task = asyncio.create_task(env.ctrl.command(1, True))
    await asyncio.sleep(0)
    env.ctrl.set_enabled(1, False)
    env.ctrl.set_enabled(1, True)
    lock.release()
    with pytest.raises(CommandRejected):
        await task
    assert env.link.sets() == []


async def test_sustained_high_priority_arrivals_cannot_starve_older_background_work():
    gate = _Gate()
    await gate.acquire(0)
    low = asyncio.create_task(gate.acquire(9))
    await asyncio.sleep(0)
    served_high = 0
    for _ in range(60):
        high = asyncio.create_task(gate.acquire(1))
        await asyncio.sleep(0)
        gate.release()
        await asyncio.sleep(0)  # let the granted waiter run
        if low.done():
            break
        await high
        served_high += 1
    assert low.done(), "background work starved by sustained high-priority arrivals"
    assert served_high <= 16  # bounded by the documented burst cap, not by luck
    gate.release()


async def test_high_priority_stays_responsive_when_no_old_work_waits():
    gate = _Gate()
    await gate.acquire(5)
    a = asyncio.create_task(gate.acquire(9))
    await asyncio.sleep(0)
    b = asyncio.create_task(gate.acquire(1))
    await asyncio.sleep(0)
    gate.release()
    await b  # the user action jumps ahead of the older low-priority waiter
    assert not a.done()
    gate.release()
    await a


def test_finite_inputs_cannot_produce_an_unrepresentable_total_and_the_old_ledger_is_kept():
    t = MeterTracker(MeterLedger("t", 1, unit_kind="energy", coefficient=1000.0, unit_total=1e308))
    before = t.ledger
    with pytest.raises(ActionError) as err:
        t.apply_action("initial_offset", 1e308, "one")
    assert err.value.code == "invalid_value" and t.ledger is before
    led, _ = t.apply_action("adjust", 1e12, "two")  # ordinary values and strict ranges unchanged
    assert math.isfinite(led.unit_total)
    with pytest.raises(ActionError):
        t.apply_action("adjust", -1.0, "three")


def test_conversion_of_a_counted_interval_never_persists_a_non_finite_total():
    from custom_components.quido_spinel.metering import Sample

    t = MeterTracker(MeterLedger("t", 1, unit_kind="energy", coefficient=1e-300, unit_total=1e308, bits=16, raw_checkpoint=0, runtime_s=10, wall=0.0), 100)
    obs = t.observe(Sample(raw=100, bits=16, runtime_s=20, mono=10, wall=10))
    assert math.isfinite(obs.ledger.unit_total) and obs.ledger.total_pulses == 100


async def test_parent_pause_while_a_gesture_is_running_emits_nothing_afterwards():
    from custom_components.quido_spinel.runtime import InputConfig
    from tests.test_runtime import Rig

    r = Rig(inputs={2: InputConfig(profile="gestures")})
    await r.start()
    try:
        await r.sim.notify_single(2, True)
        for _ in range(200):
            if r.events.get(2):
                break
            await asyncio.sleep(0.005)
        n = len(r.events[2])
        await r.rt.pause()
        await asyncio.sleep(0.4)  # the 250 ms hold timer of the old press must not fire
        assert len(r.events[2]) == n
    finally:
        await r.sim.stop()
