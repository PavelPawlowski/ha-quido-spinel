"""Fix cycle 01: defects found by independent QA of candidate 6f6208c (written against that candidate first).

Items 1-3 reproduce the QA probes through the *existing* public API so they fail on the candidate for
behavioural reasons.  Characterization of fixes added later is labelled in docs/technical/traceability.md.
"""

import asyncio

import pytest

from custom_components.quido_spinel.controller import CommandRejected, OutputConfig
from custom_components.quido_spinel.protocol import messages as msg
from custom_components.quido_spinel.protocol.tcp import QuidoConnection
from tests.test_controller_targets import Env
from tests.tcp_simulator import QuidoSim


class QueueLink:
    """Real broker underneath, a link that knows nothing about guards (worst case for the controller)."""

    online = True
    identity_ok = True

    def __init__(self, conn):
        self.conn = conn

    async def set_output(self, ch, on):
        await self.conn.request(msg.set_output(ch, on), allow_write=True, priority=1)

    async def read_outputs(self):
        return await self.conn.request(msg.read_outputs(8))

    async def start_pulse(self, ch, ticks):
        await self.conn.request(msg.start_pulse(ch, ticks), allow_write=True, priority=1)

    async def read_pulse(self, ch):
        return (await self.conn.request(msg.read_pulse_state(ch)))[ch]


async def queued(env, coro_factory):
    """Block the broker, start the action, wait until it sits in the broker queue."""
    sim = await QuidoSim().start()
    conn = QuidoConnection("127.0.0.1", sim.port, sim.state.address)
    await conn.connect()
    env.ctrl.link = QueueLink(conn)
    await conn._gate.acquire(0)
    task = asyncio.create_task(coro_factory())
    for _ in range(200):
        if conn._gate._heap:
            break
        await asyncio.sleep(0.001)
    assert conn._gate._heap, "action did not reach the broker queue"
    return sim, conn, task


async def finish(conn, task):
    conn._gate.release()
    try:
        await task
    except BaseException:
        pass


async def test_device_authority_disable_during_lock_wait():
    e = await Env(cfg={1: OutputConfig(type="switch", authority="device")}, outputs=1).start()
    await e.boot()
    lock = e.ctrl._lock(1)
    await lock.acquire()
    task = asyncio.create_task(e.ctrl.command(1, True))
    await asyncio.sleep(0)
    e.ctrl.set_enabled(1, False)
    lock.release()
    with pytest.raises(CommandRejected):
        await task
    assert e.link.sets() == []


async def test_ha_authority_disable_while_waiting_in_the_broker_queue():
    e = await Env(outputs=1).start()
    await e.boot()
    sim, conn, task = await queued(e, lambda: e.ctrl.command(1, True))
    try:
        e.ctrl.set_enabled(1, False)
        await finish(conn, task)
        assert not sim.writes
    finally:
        await conn.close()
        await sim.stop()


async def test_device_authority_disable_while_waiting_in_the_broker_queue():
    e = await Env(cfg={1: OutputConfig(type="switch", authority="device")}, outputs=1).start()
    await e.boot()
    sim, conn, task = await queued(e, lambda: e.ctrl.command(1, True))
    try:
        e.ctrl.set_enabled(1, False)
        await finish(conn, task)
        assert not sim.writes
    finally:
        await conn.close()
        await sim.stop()


async def test_shutdown_while_a_write_waits_in_the_broker_queue():
    e = await Env(outputs=1).start()
    await e.boot()
    sim, conn, task = await queued(e, lambda: e.ctrl.command(1, True))
    try:
        await e.ctrl.shutdown()
        await finish(conn, task)
        assert not sim.writes
    finally:
        await conn.close()
        await sim.stop()


async def test_an_older_generation_queued_in_the_broker_is_never_sent_after_a_newer_target():
    e = await Env(outputs=1).start()
    await e.boot()
    sim, conn, task = await queued(e, lambda: e.ctrl.command(1, True))
    try:
        # the newer target is saved while the older write still waits for the broker
        gen2 = await e.ctrl._save_target(1, False)
        assert gen2 == 3
        await finish(conn, task)
        assert [w for w in sim.writes if w[1][0] & 0x80] == []  # no stale ON ever reaches the wire
    finally:
        await conn.close()
        await sim.stop()


async def test_queued_pulse_is_not_sent_after_the_child_is_disabled_and_the_guard_does_not_block_forever():
    e = await Env(cfg={1: OutputConfig(type="button", pulse_s=1.0)}, outputs=1).start()
    await e.boot()
    sim, conn, task = await queued(e, lambda: e.ctrl.pulse(1))
    try:
        e.ctrl.set_enabled(1, False)
        await finish(conn, task)
        assert not sim.writes
        # not sent for sure -> the guard must not pretend the outcome is unknown
        assert e.ctrl.view(1).guard_state == "none"
    finally:
        await conn.close()
        await sim.stop()


async def test_queued_pulse_is_not_sent_after_shutdown():
    e = await Env(cfg={1: OutputConfig(type="button", pulse_s=1.0)}, outputs=1).start()
    await e.boot()
    sim, conn, task = await queued(e, lambda: e.ctrl.pulse(1))
    try:
        await e.ctrl.shutdown()
        await finish(conn, task)
        assert not sim.writes
    finally:
        await conn.close()
        await sim.stop()


async def test_partial_frame_has_an_absolute_deadline_that_trickled_bytes_cannot_extend():
    sim = await QuidoSim().start()
    conn = QuidoConnection("127.0.0.1", sim.port, sim.state.address, partial_timeout=0.12)
    try:
        await conn.connect()
        while not sim.writers:
            await asyncio.sleep(0.001)
        await sim.send_raw(bytes([0x2A, 0x61, 0x00, 0x40]))
        for _ in range(4):
            await asyncio.sleep(0.06)
            await sim.send_raw(b"X")
        assert conn.stats.partial_timeouts >= 1
    finally:
        await conn.close()
        await sim.stop()


async def test_legitimate_slow_fragments_inside_the_deadline_still_assemble_and_resync_works():
    sim = await QuidoSim().start()
    got = []
    conn = QuidoConnection("127.0.0.1", sim.port, sim.state.address, partial_timeout=0.3, n_inputs=8,
                           on_notification=lambda e, n: got.append(n))
    try:
        await conn.connect()
        while not sim.writers:
            await asyncio.sleep(0.001)
        frame = bytes.fromhex("2a610007310 30c0501".replace(" ", ""))
        body = frame
        full = body + bytes([(0xFF - (sum(body) & 0xFF)) & 0xFF, 0x0D])
        for b in full:  # 5 ms per byte: well inside the deadline
            await sim.send_raw(bytes([b]))
            await asyncio.sleep(0.005)
        await asyncio.sleep(0.05)
        assert got and conn.stats.partial_timeouts == 0
        # after an expired bogus candidate a valid frame is accepted again
        await sim.send_raw(bytes([0x2A, 0x61, 0x00, 0x40]))
        await asyncio.sleep(0.4)
        assert conn.stats.partial_timeouts == 1
        await sim.send_raw(full)
        await asyncio.sleep(0.05)
        assert len(got) == 2
    finally:
        await conn.close()
        await sim.stop()


async def test_switch_valve_switch_and_light_keep_the_target_because_all_boolean_domains_share_semantics():
    e = await Env(outputs=1).start()
    await e.boot()
    await e.ctrl.command(1, True)
    for new in ("valve", "light", "valve", "switch", "fan", "siren", "valve"):
        plan = await e.ctrl.begin_type_change(1, new)
        assert plan.keeps_target and plan.new_epoch == 1, new
        await e.ctrl.finish_type_change(1, new, plan.new_epoch)
        assert e.storage.doc.outputs[1].desired is True and e.storage.doc.outputs[1].mode_epoch == 1
    assert e.link.sets() == [("set", 1, True)]  # presentation change never sends anything


# ---- added after the fixes (regression/characterization, not historical RED) ----------------------


async def test_pulse_disabled_after_the_guard_was_saved_but_before_the_write_is_cancelled_cleanly():
    e = await Env(cfg={1: OutputConfig(type="button", pulse_s=1.0)}, outputs=1).start()
    await e.boot()
    sim = await QuidoSim().start()
    conn = QuidoConnection("127.0.0.1", sim.port, sim.state.address)
    await conn.connect()
    release = asyncio.Event()

    class SlowWriteLink(QueueLink):
        async def start_pulse(self, ch, ticks):
            await release.wait()  # models the broker queue between guard save and socket write
            await super().start_pulse(ch, ticks)

    e.ctrl.link = SlowWriteLink(conn)
    try:
        task = asyncio.create_task(e.ctrl.pulse(1))
        for _ in range(300):
            if e.ctrl.view(1).guard_state == "in_flight":
                break
            await asyncio.sleep(0.001)
        assert e.ctrl.view(1).guard_state == "in_flight"
        e.ctrl.set_enabled(1, False)
        release.set()
        with pytest.raises(CommandRejected):
            await task
        assert not sim.writes and e.ctrl.view(1).guard_state == "none"
    finally:
        await conn.close()
        await sim.stop()


async def test_transport_precondition_is_checked_after_the_broker_wait_and_cancels_without_writing():
    from custom_components.quido_spinel.protocol.tcp import SendCancelled

    sim = await QuidoSim().start()
    conn = QuidoConnection("127.0.0.1", sim.port, sim.state.address)
    try:
        await conn.connect()
        ok = [True]
        await conn._gate.acquire(0)
        task = asyncio.create_task(
            conn.request(msg.set_output(1, True), allow_write=True, precondition=lambda: ok[0])
        )
        await asyncio.sleep(0.02)
        ok[0] = False  # flips while queued
        conn._gate.release()
        with pytest.raises(SendCancelled):
            await task
        assert sim.requests == [] and not sim.writes
        assert await conn.request(msg.read_inputs(8)) is not None  # the session stays healthy
        ok[0] = True
        await conn.request(msg.set_output(1, True), allow_write=True, precondition=lambda: ok[0])
        assert len(sim.writes) == 1
    finally:
        await conn.close()
        await sim.stop()
