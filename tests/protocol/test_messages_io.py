"""A02 slice 3a: input/output bit decoding, notifications, solicited reads."""

import pytest

from custom_components.quido_spinel.protocol import messages as m
from custom_components.quido_spinel.protocol.frame import decode_frame
from tests.fixtures import manual_vectors as mv


def active(states):
    return [i + 1 for i, s in enumerate(states) if s]


def test_manual_example_8_inputs_and_10_inputs():
    assert active(m.decode_bits(b"\xc2", 8)) == [2, 7, 8]
    assert active(m.decode_bits(b"\x02\xc2", 10)) == [2, 7, 8, 10]


def test_read_inputs_request_and_response_vectors():
    req = m.read_inputs(8)
    assert (req.inst, req.data) == (0x31, b"")
    assert active(req.parse(decode_frame(mv.INPUTS_8_RESP).data)) == [2, 7, 8]
    assert active(m.read_inputs(10).parse(decode_frame(mv.INPUTS_10_RESP).data)) == [2, 7, 8, 10]


@pytest.mark.parametrize(
    "count,nbytes", [(1, 1), (2, 1), (3, 1), (8, 1), (9, 2), (16, 2), (17, 3), (100, 13)]
)
def test_byte_boundaries_and_every_single_bit(count, nbytes):
    for idx in range(count):
        raw = bytearray(nbytes)
        raw[nbytes - 1 - idx // 8] |= 1 << (idx % 8)  # byte order MSB first
        states = m.decode_bits(bytes(raw), count)
        assert len(states) == count
        assert active(states) == [idx + 1]


def test_wrong_length_or_phantom_input_bits_are_rejected_not_padded():
    with pytest.raises(m.MessageError):
        m.decode_bits(b"\x00", 9)  # too short
    with pytest.raises(m.MessageError):
        m.decode_bits(b"\x00\x00", 8)  # too long
    with pytest.raises(m.MessageError):
        m.decode_bits(b"\x04", 2)  # bit for input 3 set on a 2-input device


def test_notifications_full_and_single():
    n = m.parse_notification(decode_frame(mv.NOTIF_ALL_0D), 8)
    # Manual p.18 prose says "IN6" for data 0x10, but the same manual's 0x31 examples
    # (0xC2 -> inputs 8,7,2; 0x02C2 -> 10,8,7,2) and the 0x1C03 mask example (inputs
    # 1,2,11,12,13) all map bit n to input n+1, so 0x10 is input 5.  The prose is the
    # outlier; physical confirmation is tracked as A13 (docs/technical/protocol.md).
    assert isinstance(n, m.FullInputsNotification) and active(n.states) == [5]
    n = m.parse_notification(decode_frame(mv.NOTIF_ONE_0C), 8)
    assert n == m.SingleInputNotification(index=5, value=True)
    with pytest.raises(m.MessageError):
        m.parse_notification(decode_frame(mv.NOTIF_ONE_0C), 4)  # input 5 on a 4-input device
    assert m.parse_notification(decode_frame(mv.INPUTS_8_RESP), 8) is None  # a solicited reply


def test_single_notification_value_must_be_zero_or_one():
    body = bytes([0x2A, 0x61, 0, 7, 0x31, 3, 0x0C, 5, 2])
    raw = body + bytes([(0xFF - (sum(body) & 0xFF)) & 0xFF, 0x0D])
    with pytest.raises(m.MessageError):
        m.parse_notification(decode_frame(raw), 8)


def test_outputs_read_and_set_requests():
    assert active(m.read_outputs(8).parse(decode_frame(mv.OUTPUTS_RESP_30).data)) == [1, 5]
    r = m.set_output(2, True)
    assert (r.inst, r.data, r.write) == (0x20, b"\x82", True)
    assert m.set_output(2, False).data == b"\x02"
    assert m.set_output(127, True).data == b"\xff"
    with pytest.raises(ValueError):
        m.set_output(128, True)
    with pytest.raises(ValueError):
        m.set_output(0, True)


def test_notification_config_read_only_decode():
    cfg = m.read_notification_config(8).parse(decode_frame(mv.NOTIF_READ_RESP_11).data)
    assert cfg.enabled and cfg.format97 and cfg.mask == (True, True, False, False, False, False, False, False)


def test_single_notification_config_read_only():
    req = m.read_single_notification_config()
    assert (req.inst, req.data, req.write) == (0x16, b"", False)
    assert req.parse(b"\x00") is False and req.parse(b"\x01") is True
    for bad in (b"", b"\x02", b"\x00\x00"):
        with pytest.raises(m.MessageError):
            req.parse(bad)
    assert 0x16 in m.READ_INSTRUCTIONS and 0x15 not in m.READ_INSTRUCTIONS
