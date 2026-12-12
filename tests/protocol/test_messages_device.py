"""A03/A14/A15/A16 slice 3b: identity, names, uptime, counters, temperature, pulse reads."""

import math

import pytest

from custom_components.quido_spinel.protocol import messages as m
from custom_components.quido_spinel.protocol.frame import decode_frame
from tests.fixtures import manual_vectors as mv


def data(raw):
    return decode_frame(raw).data


def test_identity_string_from_manual_example():
    ident = m.read_name_version().parse(data(mv.NAME_VERSION_RESP_F3))
    assert ident.text == "Quido USB 4/4; v0253.04.48; f66 97; t1"
    assert (ident.model, ident.inputs, ident.outputs) == ("Quido USB", 4, 4)
    assert (ident.product, ident.hw_version, ident.sw_version) == (253, 4, 48)
    assert ident.formats == ("66", "97")


def test_identity_string_rejects_garbage_and_unknown_shapes():
    for bad in [b"", b"\xff\xfe", b"Quido; v1", b"Quido ETH x/y; v0254.02.07; f66 97; t1"]:
        with pytest.raises(m.MessageError):
            m.read_name_version().parse(bad)


def test_getio_counts_and_manufacturing_data():
    assert m.read_io_counts().parse(data(mv.GETIO_RESP_F3)) == m.IoCounts(4, 4, 1)
    assert m.read_io_counts().data == b"\x01"
    man = m.read_manufacturing().parse(data(mv.MANUF_RESP_FA))
    assert (man.product, man.item, man.factory) == (199, 101, 0x20050923)
    with pytest.raises(m.MessageError):
        m.read_io_counts().parse(b"\x04\x04")
    with pytest.raises(m.MessageError):
        m.read_manufacturing().parse(b"\x00\x00\xc7\x00\x65")


def test_runtime_seconds():
    r = m.read_runtime().parse(data(mv.RUNTIME_RESP_F1))
    assert (r.status, r.seconds) == (0x12, 221)
    assert m.read_runtime().data == b"\x31"


def test_hardware_name_decoding_is_strict_ascii_with_safe_fallback():
    assert m.read_input_name(1).parse(data(mv.INPUT_NAME_RESP_3B)) == "0Kotelna"
    pad = lambda s: s + b"\x00" * (21 - len(s))  # noqa: E731
    p = m.read_output_name(4).parse
    assert p(pad(b"Siren")) == "Siren"
    assert p(pad(b"")) is None
    assert p(pad(b"   ")) is None
    assert p(pad(b"A\x01B")) is None  # control char: not safe, fallback
    assert p(pad(b"Kotel\xc3\xa1rna")) is None  # non-ASCII: encoding unproven, fallback
    assert p(b"x" * 20) is None  # wrong length -> unusable name, not a protocol failure
    assert (m.read_input_name(3).inst, m.read_input_name(3).data) == (0x3B, b"\x03")
    assert (m.read_output_name(2).inst, m.read_output_name(2).data) == (0x3A, b"\x02")


def test_counter_read_all_16bit_from_manual():
    rd = m.read_counters(10).parse(data(mv.COUNTER_RESP_60))
    assert rd.bits == 16
    assert rd.values[0] == 0x0123 and rd.values[2] == 0x00AC and rd.values[4] == 0x7000
    assert len(rd.values) == 10
    req = m.read_counters(10)
    assert (req.inst, req.data) == (0x60, b"\x00")  # C=0: read without reset


def test_counter_read_validates_shape_and_widths():
    p = m.read_counters(2).parse
    assert p(bytes([8, 1, 2])).values == (1, 2)
    assert p(bytes([32, 0, 0, 1, 0, 0, 0, 0, 2])).values == (256, 2)
    for bad in [b"", bytes([16, 0, 1]), bytes([0, 1, 2]), bytes([12, 0, 1, 0, 2]), bytes([8, 1, 2, 3])]:
        with pytest.raises(m.MessageError):
            p(bad)


def test_counters_only_cover_first_sixty_inputs():
    assert m.counter_channels(100) == 60 and m.counter_channels(16) == 16
    with pytest.raises(m.MessageError):
        m.read_counters(60).parse(bytes([8]) + bytes(59))


def test_counter_mode_read_manual_vector_and_request():
    req = m.read_counter_modes([1, 5, 7, 9])
    assert (req.inst, req.data) == (0x6B, b"\x01\x05\x07\x09")
    modes = req.parse(data(mv.COUNTER_MODE_RESP_6B))
    assert [x.mode_bits for x in modes] == [0b10, 0b11, 0b01, 0b01]
    assert [x.active for x in modes] == [True, True, True, True]
    assert m.read_counter_modes([1]).parse(b"\x41")[0].active is True
    assert m.read_counter_modes([1]).parse(b"\x00")[0].active is False
    with pytest.raises(m.MessageError):
        req.parse(b"\x81")
    with pytest.raises(m.MessageError):
        m.read_counter_modes([1]).parse(b"\x42")  # echoes input 2, asked for 1
    with pytest.raises(ValueError):
        m.read_counter_modes([61])


def test_temperature_0x58_valid_status_and_string_cross_check():
    t = m.read_temperatures().parse(data(mv.TEMP_RESP_58))
    assert len(t) == 1
    assert t[0].slot == 1 and t[0].valid and not t[0].overflow and not t[0].underflow
    assert t[0].tenths == 272 and math.isclose(t[0].value, 27.2)
    assert m.read_temperatures().data == b"\x00"


def test_temperature_status_bits_and_sentinel_never_become_values():
    def rec(slot, status, tenths):
        return bytes([slot, status]) + tenths.to_bytes(2, "big", signed=True) + bytes(4) + b" " * 10

    p = m.read_temperatures().parse
    invalid = p(rec(1, 0x00, -9999))[0]
    assert not invalid.valid and invalid.value is None
    over = p(rec(1, 0x82, 1500))[0]
    assert over.valid and over.overflow and over.value is None
    under = p(rec(2, 0x81, -500))[0]
    assert under.underflow and under.value is None
    neg = p(rec(1, 0x80, -123))[0]
    assert neg.value == -12.3
    zero = p(rec(1, 0x80, 0))[0]
    assert zero.value == 0.0 and zero.valid
    with pytest.raises(m.MessageError):
        p(rec(1, 0x80, 1)[:-1])
    with pytest.raises(m.MessageError):
        p(rec(1, 0x40, 1))  # reserved status bits set


def test_temperature_legacy_0x51_and_ack_faults():
    t = m.read_temperature_legacy(1).parse(data(mv.TEMP_RESP_51))
    assert t.slot == 1 and t.value == 24.6 and t.valid
    with pytest.raises(m.MessageError):
        m.read_temperature_legacy(1).parse(b"\x02\x00\xf6")  # wrong slot echoed
    assert m.read_temperature_legacy(2).data == b"\x02"


def test_temperature_unit_codes():
    assert m.read_temp_unit().parse(data(mv.TEMP_UNIT_RESP_1D)) == "F"
    assert m.read_temp_unit().parse(b"\x01\x00") == "C"
    assert m.read_temp_unit().parse(b"\x01\x02") == "K"
    for bad in [b"\x01\x03", b"\x00\x00", b"\x01"]:
        with pytest.raises(m.MessageError):
            m.read_temp_unit().parse(bad)


def test_pulse_state_read_and_start_pulse_request():
    p = m.read_pulse_state(0).parse(data(mv.PULSE_READ_RESP_33))
    assert p[1].on and p[1].remaining_ticks == 27 and p[2].on is False and p[3].remaining_ticks == 9
    one = m.read_pulse_state(3)
    assert (one.inst, one.data) == (0x33, b"\x03")
    assert one.parse(b"\x83\x09")[3].remaining_ticks == 9
    with pytest.raises(m.MessageError):
        one.parse(b"\x84\x09")  # wrong output echoed
    r = m.start_pulse(1, 4)
    assert (r.inst, r.data, r.write) == (0x23, b"\x04\x81", True)
    assert m.start_pulse(4, 255).data == b"\xff\x84"
    for output, ticks in [(1, 0), (1, 256), (0, 1), (128, 1)]:
        with pytest.raises(ValueError):
            m.start_pulse(output, ticks)


def test_pulse_ticks_conversion_is_exact_half_seconds_only():
    assert m.pulse_seconds_to_ticks(0.5) == 1 and m.pulse_seconds_to_ticks(127.5) == 255
    assert m.pulse_seconds_to_ticks(2) == 4 and m.pulse_seconds_to_ticks(13.5) == 27
    for bad in [0, -0.5, 0.7, 0.25, 128, 127.6, float("nan"), float("inf"), "1", True, None]:
        with pytest.raises(ValueError):
            m.pulse_seconds_to_ticks(bad)
