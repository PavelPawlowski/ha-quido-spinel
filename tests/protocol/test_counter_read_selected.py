"""0x60 explicit-channel reads (C=0 only).  Manual 2023 p.20-21: byte CXnnnnnn, nnnnnn 1..60 selects a counter, the
parameter may repeat, the reply carries one value per requested counter IN REQUEST ORDER.  A real Quido ETH 30/3
(read-only session 2026-12-02) answered lists of 5 and 2 channels with exactly that many 16-bit values; non-zero
ordinal mapping was only observed for the all-counters form."""

import pytest

from custom_components.quido_spinel.protocol import messages as m
from custom_components.quido_spinel.protocol.tcp import ForbiddenInstruction, QuidoConnection


def test_selected_request_carries_plain_channel_numbers_without_reset_or_reserved_bits():
    req = m.read_counters_selected(30, [30, 1, 11])
    assert (req.inst, req.data, req.write) == (0x60, bytes([30, 1, 11]), False)


def test_values_map_to_channels_by_request_order():
    req = m.read_counters_selected(30, [30, 1, 11])
    reading = req.parse(bytes([16]) + (7).to_bytes(2, "big") + (0).to_bytes(2, "big") + (92).to_bytes(2, "big"))
    assert reading.channels == (30, 1, 11) and reading.values == (7, 0, 92)
    assert reading.by_channel() == {30: 7, 1: 0, 11: 92}


@pytest.mark.parametrize("bad", [[], [0], [61], [31], [1, 1], [True]])
def test_invalid_selection_is_refused_at_build(bad):
    with pytest.raises(ValueError):
        m.read_counters_selected(30, bad)


def test_response_length_must_match_the_selection_exactly():
    req = m.read_counters_selected(30, [1, 2])
    for raw in (bytes([16]) + bytes(2), bytes([16]) + bytes(6), b"", bytes([12]) + bytes(4)):
        with pytest.raises(m.MessageError):
            req.parse(raw)


@pytest.mark.parametrize("data", [b"\x80", b"\x81", b"\x40", b"\x3d", b"\x00\x01", b"\xc1", b""])
async def test_transport_refuses_any_non_plain_counter_read(data):
    conn = QuidoConnection("127.0.0.1", 9, address=1)
    with pytest.raises(ForbiddenInstruction):
        await conn.request(m.Request(0x60, data, lambda d: d))


@pytest.mark.parametrize("count", [1, 12, 13, 30, 60])
def test_any_number_of_counters_up_to_sixty_is_selectable_with_no_arbitrary_batch_limit(count):
    # 100-input device: counters exist on the first 60 inputs only (manual p.20); the parameter byte is the plain number
    chans = [(i * 60) // count + 1 for i in range(count)]  # spread over 1..60, ascending, distinct
    assert len(chans) == count
    req = m.read_counters_selected(100, chans)
    assert req.inst == 0x60 and req.data == bytes(chans) and all(b < 0x40 for b in req.data)  # C=0, X=0
    values = [(c * 7) % 65536 for c in chans]
    raw = bytes([16]) + b"".join(v.to_bytes(2, "big") for v in values)
    reading = req.parse(raw)
    assert reading.values == tuple(values) and reading.by_channel() == dict(zip(chans, values))


def test_a_non_ordinal_selection_returns_each_value_under_its_own_channel():
    req = m.read_counters_selected(100, [60, 3, 41, 2])
    raw = bytes([16]) + b"".join(v.to_bytes(2, "big") for v in (6000, 300, 4100, 200))
    assert req.parse(raw).by_channel() == {60: 6000, 3: 300, 41: 4100, 2: 200}


def test_more_than_sixty_or_beyond_the_counter_capable_inputs_is_refused():
    with pytest.raises(ValueError):
        m.read_counters_selected(100, list(range(1, 62)))
    with pytest.raises(ValueError):
        m.read_counters_selected(30, [31])
