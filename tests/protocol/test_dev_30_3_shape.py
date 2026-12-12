"""Synthetic QUIDO ETH 30/3 shape (the ordered DEV model, owner-confirmed 2026-11-29; hardware NOT received).

All firmware/serial/address values here are SYNTHETIC loopback fixtures, not the actual DEV identity.
Expected bit positions are written out by hand (4-byte bitmap, input 1 = bit 0 of the LAST byte) and do not
use the production mapper as oracle. Detection stays generic: nothing in production knows "30".
CHARACTERIZATION of the existing generic decoder (no production change was needed).
"""

import pytest

from custom_components.quido_spinel.protocol import messages as m
from custom_components.quido_spinel.protocol.frame import Frame
from tests.tcp_simulator import sim_frame

N = 30


@pytest.mark.parametrize(
    "raw,active",
    [
        ("00 00 00 01", [1]),
        ("00 00 00 80", [8]),
        ("00 00 01 00", [9]),
        ("00 00 80 00", [16]),
        ("00 01 00 00", [17]),
        ("00 80 00 00", [24]),  # boundary 24
        ("01 00 00 00", [25]),  # boundary 25: first bit of the 4th byte
        ("20 00 00 00", [30]),  # last valid input
        ("21 00 00 80", [8, 25, 30]),
        ("3F FF FF FF", list(range(1, 31))),
    ],
)
def test_30_input_bitmap_is_four_bytes_with_hand_computed_positions(raw, active):
    data = bytes.fromhex(raw.replace(" ", ""))
    states = m.decode_bits(data, N)
    assert len(states) == 30
    assert [i + 1 for i, s in enumerate(states) if s] == active


@pytest.mark.parametrize("raw", ["40 00 00 00", "80 00 00 00", "C0 00 00 00", "7F FF FF FF", "FF FF FF FF"])
def test_padding_bits_31_and_32_are_rejected(raw):
    with pytest.raises(m.MessageError):
        m.decode_bits(bytes.fromhex(raw.replace(" ", "")), N)


@pytest.mark.parametrize("raw", ["", "00", "00 00 00", "00 00 00 00 00"])
def test_a_30_input_bitmap_must_be_exactly_four_bytes(raw):
    with pytest.raises(m.MessageError):
        m.decode_bits(bytes.fromhex(raw.replace(" ", "")), N)


def test_notifications_single_index_30_is_valid_31_and_0_are_not():
    ok = m.parse_notification(Frame(0x31, 3, 0x0C, bytes([30, 1])), N)
    assert ok == m.SingleInputNotification(30, True)
    for bad in (31, 32, 0):
        with pytest.raises(m.MessageError):
            m.parse_notification(Frame(0x31, 3, 0x0C, bytes([bad, 1])), N)


def test_full_notification_with_the_30_input_shape():
    n = m.parse_notification(Frame(0x31, 2, 0x0D, bytes.fromhex("20000001")), N)
    assert [i + 1 for i, s in enumerate(n.states) if s] == [1, 30]
    with pytest.raises(m.MessageError):
        m.parse_notification(Frame(0x31, 2, 0x0D, bytes.fromhex("40000000")), N)


def test_input_read_and_counter_read_use_the_generic_counts():
    assert m.read_inputs(N).parse(bytes.fromhex("01000000"))[24] is True
    assert m.counter_channels(30) == 30
    reading = m.read_counters(30).parse(bytes([16]) + bytes(60))
    assert len(reading.values) == 30
    with pytest.raises(m.MessageError):
        m.read_counters(30).parse(bytes([16]) + bytes(58))


def test_the_simulator_frame_helper_agrees_with_the_hand_computed_30_input_bitmap():
    assert sim_frame(0x31, 2, 0x00, bytes.fromhex("20000000"))[7:11] == bytes.fromhex("20000000")
