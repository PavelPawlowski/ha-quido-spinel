"""A01/A04 slice 2: bounded stream framing."""

from custom_components.quido_spinel.protocol.frame import Frame
from custom_components.quido_spinel.protocol.stream import MAX_FRAME_BYTES, StreamDecoder
from tests.fixtures import manual_vectors as mv

TWO = mv.INPUTS_8_RESP + mv.NOTIF_ONE_0C


def frames(chunks):
    d = StreamDecoder()
    out = []
    for c in chunks:
        out.extend(d.feed(c))
    return out, d


def test_split_at_every_byte_boundary_yields_same_frames():
    expected, _ = frames([TWO])
    assert [type(f) for f in expected] == [Frame, Frame]
    for i in range(1, len(TWO)):
        got, d = frames([TWO[:i], TWO[i:]])
        assert got == expected, i
        assert d.buffered == 0


def test_one_byte_at_a_time_and_many_frames_in_one_read():
    got, _ = frames([bytes([b]) for b in TWO])
    assert len(got) == 2
    got, _ = frames([TWO * 5])
    assert len(got) == 10


def test_garbage_prefix_is_skipped_and_counted():
    got, d = frames([b"\x00\xff\x2a\x00" + mv.INPUTS_8_RESP])
    assert got == [Frame(0x01, 0x02, 0x00, b"\xc2")]
    assert d.discarded_bytes == 4


def test_checksum_failure_produces_no_frame_but_resyncs_to_next_valid():
    bad = bytearray(mv.INPUTS_8_RESP)
    bad[-2] ^= 0xFF
    got, d = frames([bytes(bad) + mv.NOTIF_ONE_0C])
    assert [f.code for f in got] == [0x0C]
    assert d.invalid_frames >= 1


def test_oversize_num_is_rejected_before_waiting_for_payload():
    header_only = bytes.fromhex("2a61ffff")  # NUM 65535 claims a huge payload
    got, d = frames([header_only, mv.INPUTS_8_RESP])
    assert [f.code for f in got] == [0x00]
    assert d.buffered == 0


def test_garbage_flood_is_bounded_in_memory_and_work():
    d = StreamDecoder()
    junk = (b"\x2a\x61" + b"\x03\xff") * 8192  # 64 KiB of frame-looking headers
    for i in range(0, len(junk), 997):
        d.feed(junk[i : i + 997])
        assert d.buffered <= MAX_FRAME_BYTES
    assert d.scan_steps <= 20 * len(junk)


def test_incomplete_frame_age_is_reported_for_timeout_handling():
    d = StreamDecoder()
    d.feed(mv.INPUTS_8_RESP[:5])
    assert d.has_partial
    d.feed(mv.INPUTS_8_RESP[5:])
    assert not d.has_partial
