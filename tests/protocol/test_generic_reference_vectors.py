"""CHARACTERIZATION of the existing codec against generic format-97 framing examples (2005 reference).

Not TDD history: the codec already existed.  Frame fields only; the generic ACK 01H convention and the
generic 51H/F1H/F3H data layouts are deliberately NOT interpreted as current Quido semantics.
"""

import pytest

from custom_components.quido_spinel.protocol import messages as m
from custom_components.quido_spinel.protocol.frame import Frame, FrameError, decode_frame, encode_request
from custom_components.quido_spinel.protocol.stream import StreamDecoder
from custom_components.quido_spinel.protocol.tcp import DeviceError, ForbiddenInstruction, QuidoConnection
from tests.fixtures import generic_frame_vectors as g
from tests.fixtures import manual_vectors as mv
from tests.tcp_simulator import QuidoSim, sim_frame


def independent_sum(raw: bytes) -> int:  # arithmetic written out here, not taken from the codec
    return 0xFF - (sum(raw[:-2]) & 0xFF)


@pytest.mark.parametrize("req,resp", g.PAIRS)
def test_the_literal_checksums_and_lengths_of_the_generic_examples_are_self_consistent(req, resp):
    for raw in (req, resp):
        assert raw[0] == 0x2A and raw[1] == 0x61 and raw[-1] == 0x0D
        assert 4 + ((raw[2] << 8) | raw[3]) == len(raw)
        assert raw[-2] == independent_sum(raw)


def test_requests_are_encoded_byte_for_byte_like_the_generic_examples():
    assert encode_request(0x01, 0x02, 0x51) == g.P4_REQ_51
    assert encode_request(0x01, 0x02, 0x13) == g.P7_REQ_13
    assert encode_request(0x01, 0x02, 0xF1) == g.P7_REQ_F1
    assert encode_request(0x01, 0x02, 0xF4) == g.P9_REQ_F4
    assert encode_request(0xFE, 0x02, 0xF0) == g.P6_REQ_F0_UNIVERSAL
    assert encode_request(0x01, 0x02, 0xE4) == g.P5_REQ_E4  # frame-level only: the client can never send it


def test_responses_decode_to_the_documented_header_fields_only():
    assert decode_frame(g.P4_RESP_51) == Frame(0x01, 0x02, 0x01, b"\x12\x34")
    assert decode_frame(g.P6_RESP_F0) == Frame(0x04, 0x02, 0x01, b"\x04\x06")  # sender address from the response
    assert decode_frame(g.P7_RESP_13).data == b"\x23\x45"
    assert decode_frame(g.P7_RESP_F1).data == b"\x12"
    assert decode_frame(g.P9_RESP_F4).data == b"\x05"
    assert decode_frame(g.P5_RESP_ACK01).data == b""


@pytest.mark.parametrize("req,resp", g.PAIRS)
def test_single_byte_corruption_of_generic_examples_is_rejected(req, resp):
    for i in range(len(resp)):
        bad = bytearray(resp)
        bad[i] ^= 0x10
        with pytest.raises(FrameError):
            decode_frame(bytes(bad))


def test_generic_frames_split_and_coalesced_through_the_stream_decoder():
    stream = b"".join(r for _, r in g.PAIRS)
    d = StreamDecoder()
    got = []
    for b in stream:
        got += d.feed(bytes([b]))
    assert [f.code for f in got] == [1] * len(g.PAIRS) and d.buffered == 0
    assert len(StreamDecoder().feed(stream)) == len(g.PAIRS)


def test_format_65_ascii_prefix_is_out_of_scope_and_never_produces_a_frame():
    stream = g.FRM65_PREFIX + b",01,2,01,CR\r" + mv.INPUTS_8_RESP
    frames = StreamDecoder().feed(stream)
    assert frames == [Frame(0x01, 0x02, 0x00, b"\xc2")]  # the old-format bytes are discarded, the real frame survives


async def test_generic_ack_01_is_an_error_for_current_quido_not_a_success():
    sim = await QuidoSim().start()
    sim.response_override[0x31] = b""  # irrelevant: the frame below is injected by hand
    conn = QuidoConnection("127.0.0.1", sim.port, sim.state.address, request_timeout=0.4)
    try:
        await conn.connect()
        sim.drop_next = 1
        import asyncio

        task = asyncio.create_task(conn.request(m.read_inputs(8)))
        for _ in range(100):
            if sim.requests:
                break
            await asyncio.sleep(0.005)
        await sim.send_raw(sim_frame(sim.state.address, sim.requests[-1][1], 0x01, b""))  # an error reply carries no data (review fix 01)
        with pytest.raises(DeviceError) as err:
            await task
        assert err.value.ack == 1  # current Quido schema: ACK 00H is the only success
    finally:
        await conn.close()
        await sim.stop()


async def test_generic_configuration_and_status_instructions_remain_unreachable():
    sim = await QuidoSim().start()
    conn = QuidoConnection("127.0.0.1", sim.port, sim.state.address)
    try:
        await conn.connect()
        for inst in (0xE4, 0xE0, 0x12, 0xE1, 0xE2, 0xE3):
            with pytest.raises(ForbiddenInstruction):
                await conn.request(m.Request(inst, b"", lambda d: None))
        assert sim.requests == []
    finally:
        await conn.close()
        await sim.stop()
