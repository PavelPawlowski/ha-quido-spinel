"""A04/A01 slice 4: one-session TCP transport, broker, epochs, SIG quarantine."""

import asyncio

import pytest

from custom_components.quido_spinel.protocol import messages as m
from custom_components.quido_spinel.protocol.tcp import (
    ConnectionLost,
    DeviceError,
    ForbiddenInstruction,
    InvalidResponse,
    NoFreeSig,
    QuidoConnection,
    RequestTimeout,
)
from tests.tcp_simulator import QuidoSim, sim_frame


@pytest.fixture
async def sim():
    s = await QuidoSim().start()
    yield s
    await s.stop()


def make(sim, **kw):
    kw.setdefault("request_timeout", 0.15)
    return QuidoConnection("127.0.0.1", sim.port, sim.state.address, **kw)


async def test_request_response_roundtrip_and_sig_echo(sim):
    sim.state.inputs[1] = True
    c = make(sim)
    await c.connect()
    states = await c.request(m.read_inputs(8))
    assert states[1] is True and states.count(True) == 1
    assert sim.requests[0][0] == 0x31
    await c.close()


async def test_async_notification_is_delivered_while_a_request_waits(sim):
    got = []
    c = make(sim, on_notification=lambda epoch, n: got.append((epoch, n)), n_inputs=8)
    await c.connect()
    sim.delay = 0.05
    task = asyncio.create_task(c.request(m.read_inputs(8)))
    await asyncio.sleep(0.01)
    await sim.notify_single(3, True)
    states = await task
    assert got and got[0][1] == m.SingleInputNotification(3, True)
    assert len(states) == 8  # solicited reply still completes after the interleaved notification
    await c.close()


async def test_bad_checksum_response_does_not_complete_or_refresh_liveness(sim):
    c = make(sim)
    await c.connect()
    sim.corrupt_next = 1
    before = c.last_valid_rx
    with pytest.raises(RequestTimeout):
        await c.request(m.read_inputs(8))
    assert c.last_valid_rx == before
    assert c.stats.invalid_frames >= 1
    await c.close()


async def test_foreign_address_is_not_accepted(sim):
    c = make(sim)
    await c.connect()
    sim.foreign_address_next = 1
    with pytest.raises(RequestTimeout):
        await c.request(m.read_inputs(8))
    assert c.stats.foreign_address_frames == 1
    await c.close()


async def test_schema_invalid_ack_payload_is_an_error_not_a_state(sim):
    c = make(sim)
    await c.connect()
    sim.response_override[0x31] = b"\x01\x02\x03"  # wrong length for 8 inputs
    # fix cycle 02: a schema-invalid payload is discarded, not delivered as an error; the request times out
    with pytest.raises(RequestTimeout):
        await c.request(m.read_inputs(8))
    assert c.stats.invalid_frames >= 1
    await c.close()


async def test_device_error_ack_is_reported(sim):
    sim.state.unsupported.add(0x58)
    c = make(sim)
    await c.connect()
    with pytest.raises(DeviceError) as e:
        await c.request(m.read_temperatures())
    assert e.value.ack == 2
    await c.close()


async def test_late_response_after_timeout_never_completes_the_next_request(sim):
    c = make(sim, quarantine=60.0)
    await c.connect()
    sim.delay = 0.3
    with pytest.raises(RequestTimeout):
        await c.request(m.read_inputs(8))
    sig_used = sim.requests[0][1]
    sim.delay = 0.0
    sim.state.inputs[0] = True
    states = await c.request(m.read_inputs(8))
    assert states[0] is True
    assert sim.requests[-1][1] != sig_used  # SIG not recycled during quarantine
    await asyncio.sleep(0.3)  # the stale first response arrives now
    assert c.stats.stale_frames == 1
    await c.close()


async def test_quarantine_expires_by_injected_clock_and_pool_exhaustion(sim):
    now = [0.0]
    c = make(sim, sig_pool=(5, 6), quarantine=10.0, clock=lambda: now[0])
    await c.connect()
    sim.drop_next = 2
    for _ in range(2):
        with pytest.raises(RequestTimeout):
            await c.request(m.read_inputs(8))
    with pytest.raises(NoFreeSig):
        await c.request(m.read_inputs(8))
    now[0] = 11.0
    assert (await c.request(m.read_inputs(8))) is not None
    await c.close()


async def test_requests_are_serialised_single_in_flight(sim):
    c = make(sim)
    await c.connect()
    sim.delay = 0.02
    await asyncio.gather(*(c.request(m.read_inputs(8)) for _ in range(5)))
    assert sim.max_in_flight == 1
    assert len(sim.requests) == 5
    await c.close()


async def test_eof_fails_pending_and_new_epoch_ignores_old_session_data(sim):
    lost = []
    c = make(sim, on_disconnect=lambda epoch, why: lost.append(epoch))
    await c.connect()
    epoch1 = c.epoch
    sim.delay = 0.3
    task = asyncio.create_task(c.request(m.read_inputs(8)))
    await asyncio.sleep(0.05)
    await sim.drop_connection()
    with pytest.raises(ConnectionLost):
        await task
    assert lost == [epoch1] and not c.connected
    sim.delay = 0
    await c.connect()
    assert c.epoch == epoch1 + 1
    # a stray frame carrying a plausible SIG must not complete anything in the new epoch
    await sim.send_raw(sim_frame(sim.state.address, 1, 0, b"\x00"))
    await asyncio.sleep(0.02)
    assert c.stats.stale_frames == 1
    await c.close()


async def test_connect_failure_is_reported_without_hanging():
    c = QuidoConnection("127.0.0.1", 9, 0x31, connect_timeout=0.3)  # discard port, loopback
    with pytest.raises(ConnectionLost):
        await c.connect()


async def test_only_whitelisted_instructions_can_be_sent(sim):
    c = make(sim)
    await c.connect()
    forbidden = m.Request(0x10, b"\x01", lambda d: None)  # enable notifications: hardware write
    with pytest.raises(ForbiddenInstruction):
        await c.request(forbidden)
    for inst in (0x15, 0x6A, 0x61, 0xE0, 0xE3, 0xED, 0x8F, 0x1C, 0x2B, 0x2A, 0x26, 0x25):
        with pytest.raises(ForbiddenInstruction):
            await c.request(m.Request(inst, b"", lambda d: None))
    with pytest.raises(ForbiddenInstruction):  # output write needs explicit permission
        await c.request(m.set_output(1, True))
    assert sim.requests == []
    await c.request(m.set_output(1, True), allow_write=True)
    assert sim.state.outputs[0] is True
    await c.close()


async def test_reads_retry_twice_but_writes_are_never_retried(sim):
    c = make(sim, request_timeout=0.05)
    await c.connect()
    sim.drop_next = 2
    assert await c.request(m.read_inputs(8), retries=2)  # third attempt succeeds
    assert len([r for r in sim.requests if r[0] == 0x31]) == 3
    sim.drop_next = 5
    with pytest.raises(RequestTimeout):
        await c.request(m.set_output(2, True), allow_write=True, retries=2)
    assert len([r for r in sim.requests if r[0] == 0x20]) == 1
    await c.close()


async def test_garbage_flood_closes_the_session_with_bounded_buffer(sim):
    c = make(sim, max_invalid_frames=20)
    await c.connect()
    await sim.send_raw((b"\x2a\x61\x00\x05" + b"\x00" * 5) * 200)
    await asyncio.sleep(0.2)
    assert not c.connected
    await c.close()


async def test_incomplete_frame_times_out_and_resyncs(sim):
    c = make(sim, partial_timeout=0.05)
    await c.connect()
    await sim.send_raw(b"\x2a\x61\x00\x20\x31")  # promises 32 bytes, never delivers
    await asyncio.sleep(0.15)
    assert c.stats.partial_timeouts == 1
    assert (await c.request(m.read_inputs(8))) is not None
    await c.close()


async def test_exactly_one_reader_task(sim):
    c = make(sim)
    await c.connect()
    first = c._reader_task
    await asyncio.gather(*(c.request(m.read_inputs(8)) for _ in range(3)))
    assert c._reader_task is first and not first.done()
    await c.close()
    assert first.done()
