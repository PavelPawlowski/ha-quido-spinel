"""Per-channel counter edge management, protocol layer (0x6A/0x6B).

Expected bytes are literals written out here from the manufacturer TABLES (2020 CZ v3.8 pp.22-23; 2023 CZ p21 /
EN p22): bits 7:6 CC10 = rising 0->1 (0x80), CC01 = falling 1->0 (0x40), CC11 = both (0xC0), low 6 bits = the
channel. The 2023 example captions are reversed relative to those tables and are NOT followed. The write frames
are table-derived, the read frames/response are manufacturer literals of the 2020 document (p23).
"""

import pytest

from custom_components.quido_spinel.protocol import messages as m
from custom_components.quido_spinel.protocol.frame import decode_frame, encode_request
from custom_components.quido_spinel.protocol.tcp import ForbiddenInstruction, QuidoConnection, RequestTimeout
from tests.fixtures.manual_vectors import h
from tests.tcp_simulator import QuidoSim

IN1_RISING = h("2A 61 00 06 31 02 6A 81 50 0D")
IN1_FALLING = h("2A 61 00 06 31 02 6A 41 90 0D")
IN1_BOTH = h("2A 61 00 06 31 02 6A C1 10 0D")
READ_REQ_2020 = h("2A 61 00 09 31 02 6B 01 05 07 09 B7 0D")
READ_RESP_2020 = h("2A 61 00 09 31 02 00 81 C5 47 49 62 0D")


def frame_sum_ok(raw: bytes) -> bool:  # independent: sum of PRE..DATA, CR excluded
    return raw[-2] == 0xFF - (sum(raw[:-2]) & 0xFF)


def test_the_literals_are_self_consistent_frames():
    for raw in (IN1_RISING, IN1_FALLING, IN1_BOTH, READ_REQ_2020, READ_RESP_2020):
        assert frame_sum_ok(raw)


@pytest.mark.parametrize("edge,payload,frame", [("rising", 0x81, IN1_RISING), ("falling", 0x41, IN1_FALLING), ("both", 0xC1, IN1_BOTH)])
def test_channel_1_write_bytes_follow_the_manufacturer_tables(edge, payload, frame):
    req = m.write_counter_mode(1, edge)
    assert (req.inst, req.data, req.write, req.kind) == (0x6A, bytes([payload]), True, "counter")
    assert encode_request(0x31, 0x02, req.inst, req.data) == frame


@pytest.mark.parametrize("edge,payload", [("rising", 0xBC), ("falling", 0x7C), ("both", 0xFC)])
def test_channel_60_payloads(edge, payload):
    assert m.write_counter_mode(60, edge).data == bytes([payload])


@pytest.mark.parametrize("channel", [0, 61, 62, 63, 64, -1, 100, True, None, "1", 1.0])
def test_only_one_specific_channel_1_to_60_can_be_built_never_selector_0_or_61_to_63(channel):
    with pytest.raises(ValueError):
        m.write_counter_mode(channel, "rising")


@pytest.mark.parametrize("edge", ["off", "raw", "none", "RISING", None, 1, True, ""])
def test_only_rising_falling_both_can_be_requested_no_off_or_raw_substitute(edge):
    with pytest.raises(ValueError):
        m.write_counter_mode(1, edge)


def test_read_mapping_follows_the_2020_labelled_example_not_the_reversed_2023_captions():
    req = m.read_counter_modes([1, 5, 7, 9])
    assert encode_request(0x31, 0x02, req.inst, req.data) == READ_REQ_2020
    modes = req.parse(decode_frame(READ_RESP_2020).data)
    assert [x.edge for x in modes] == ["rising", "both", "falling", "falling"]
    assert m.read_counter_modes([2]).parse(b"\x02")[0].edge is None  # off is readable, never a requested value


def test_write_builder_requests_carry_their_own_kind():
    assert m.write_counter_mode(3, "both").kind == "counter"
    assert m.write_notification_single(True).kind == "notification" and m.set_output(1, True).kind == "output"


async def make(**kw):
    sim = await QuidoSim().start()
    conn = QuidoConnection("127.0.0.1", sim.port, kw.pop("address", sim.state.address), request_timeout=0.3)
    await conn.connect()
    return sim, conn


async def test_the_counter_permission_is_separate_from_output_and_notification_permissions():
    sim, conn = await make()
    try:
        w = m.write_counter_mode(1, "rising")
        for kw in ({}, {"allow_write": True}, {"allow_notification_write": True}):
            with pytest.raises(ForbiddenInstruction):
                await conn.request(w, **kw)
        for req in (m.set_output(1, True), m.write_notification_single(True)):
            with pytest.raises(ForbiddenInstruction):
                await conn.request(req, allow_counter_write=True)
        assert sim.requests == []
        await conn.request(w, allow_counter_write=True)
        assert [r[0] for r in sim.requests] == [0x6A] and sim.requests[0][2] == b"\x81"
        assert sim.write_addrs == [sim.state.address]
    finally:
        await conn.close()
        await sim.stop()


@pytest.mark.parametrize("address", [None, 0xFE, 0xFF])
async def test_a_counter_write_needs_a_concrete_verified_address(address):
    sim, conn = await make(address=address)
    try:
        with pytest.raises(ForbiddenInstruction):
            await conn.request(m.write_counter_mode(1, "both"), allow_counter_write=True)
        assert sim.requests == []
    finally:
        await conn.close()
        await sim.stop()


async def test_a_counter_write_is_never_retried_and_adjacent_counter_instructions_stay_unreachable():
    sim, conn = await make()
    try:
        sim.drop_next = 3
        with pytest.raises(RequestTimeout):
            await conn.request(m.write_counter_mode(2, "falling"), allow_counter_write=True, retries=2)
        assert len([r for r in sim.requests if r[0] == 0x6A]) == 1
        sim.drop_next = 0
        # selector 0 / 61..63 forged below the builder, a subtract, a reset-bit read and a filter write: all refused
        for forged in (
            m.Request(0x6A, b"\x80", lambda d: None, True, "counter"),
            m.Request(0x6A, b"\xBD", lambda d: None, True, "counter"),
            m.Request(0x6A, b"\xFF", lambda d: None, True, "counter"),
            m.Request(0x6A, b"\x81\x82", lambda d: None, True, "counter"),
            m.Request(0x61, b"\x01\x00\x01", lambda d: None, True, "counter"),
            m.Request(0x62, b"\x0A", lambda d: None, True, "counter"),
            m.Request(0x60, b"\x80", lambda d: None, False),
        ):
            with pytest.raises(ForbiddenInstruction):
                await conn.request(forged, allow_counter_write=True, allow_write=True, allow_notification_write=True)
        assert [r[0] for r in sim.requests] == [0x6A]
    finally:
        await conn.close()
        await sim.stop()
