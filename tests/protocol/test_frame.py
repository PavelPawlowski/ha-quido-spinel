"""A01 slice 1: Frame97 encode/validate against hard-coded public manual vectors."""

import pytest

from custom_components.quido_spinel.protocol.frame import (
    Frame,
    FrameError,
    decode_frame,
    encode_request,
)
from tests.fixtures import manual_vectors as mv


def test_encode_matches_manual_request_vectors():
    assert encode_request(0x31, 0x02, 0x61, b"\x38\xe6") == mv.REQ_P14_INST61
    assert encode_request(0x01, 0x02, 0x31) == mv.INPUTS_REQ_31
    assert encode_request(0x31, 0x02, 0x60, b"\x00") == mv.COUNTER_REQ_60
    assert encode_request(0xFE, 0x02, 0xF3, b"\x01") == mv.GETIO_REQ_F3
    assert encode_request(0x35, 0x02, 0x23, b"\x04\x81\x84") == mv.PULSE_REQ_23


def test_decode_matches_manual_response_vectors():
    f = decode_frame(mv.INPUTS_8_RESP)
    assert f == Frame(address=0x01, sig=0x02, code=0x00, data=b"\xc2")
    f = decode_frame(mv.NOTIF_ONE_0C)
    assert (f.address, f.sig, f.code, f.data) == (0x31, 0x03, 0x0C, b"\x05\x01")
    assert decode_frame(mv.REQ_ACK_00).data == b""
    assert decode_frame(mv.COUNTER_RESP_60).data[0] == 0x10


@pytest.mark.parametrize("index", range(0, 9))
def test_every_byte_flip_in_a_valid_frame_is_rejected(index):
    raw = bytearray(mv.INPUTS_8_RESP)
    raw[index] ^= 0x01
    with pytest.raises(FrameError):
        decode_frame(bytes(raw))


def test_checksum_failure_is_rejected_even_when_everything_else_is_valid():
    raw = bytearray(mv.INPUTS_8_RESP)
    raw[-2] = (raw[-2] + 1) & 0xFF
    with pytest.raises(FrameError, match="checksum"):
        decode_frame(bytes(raw))


def test_length_and_terminator_and_reserved_address_are_enforced():
    with pytest.raises(FrameError, match="length"):
        decode_frame(mv.INPUTS_8_RESP[:-1] + b"\x00\x0d")
    with pytest.raises(FrameError):
        decode_frame(mv.INPUTS_8_RESP[:-1] + b"\x0a")  # wrong terminator
    with pytest.raises(FrameError, match="address"):
        decode_frame(bytes.fromhex("2a610005ff02006e0d"))  # checksum-valid, sender 0xFF
    with pytest.raises(FrameError, match="NUM"):
        decode_frame(bytes.fromhex("2a61000401020000") + b"\x0d")


def test_encoder_rejects_out_of_range_fields():
    for args in [(0x100, 1, 0x31), (1, 0x100, 0x31), (1, 1, 0x0F), (1, 1, 0x100)]:
        with pytest.raises(ValueError):
            encode_request(*args)
