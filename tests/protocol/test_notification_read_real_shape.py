"""0x11 read response shape captured from a real Quido ETH 30/3 (DEV, read-only session 2026-12-02).

REAL capture (sanitized, no identifiers): enable code 0x61 followed by a 4-byte mask ``ff ff ff ff``, i.e. the two
padding bits of the 30-input bitmap are ALSO set by the firmware.  Only this instruction's mask tolerates set
padding bits; every other bitmap (0x30/0x31, notifications) and every other length/code stays strict.
"""

import pytest

from custom_components.quido_spinel.protocol import messages as m

N = 30
REAL_0X11 = bytes.fromhex("61ffffffff")  # captured on the real device


def test_real_device_0x11_response_with_set_padding_bits_parses_as_all_inputs():
    cfg = m.read_notification_config(N).parse(REAL_0X11)
    assert cfg.enabled and cfg.format97
    assert cfg.mask == (True,) * N


def test_padding_bits_do_not_leak_into_the_mask_when_real_bits_differ():
    cfg = m.read_notification_config(N).parse(bytes.fromhex("61c0000001"))
    assert [i + 1 for i, s in enumerate(cfg.mask) if s] == [1]


@pytest.mark.parametrize("raw", ["61 ff ff ff", "61 ff ff ff ff ff", "62 ff ff ff ff", "", "61 00 00 00 00 00 00 00 00 00 00 00 00 00"])
def test_other_deviations_stay_rejected(raw):
    with pytest.raises(m.MessageError):
        m.read_notification_config(N).parse(bytes.fromhex(raw.replace(" ", "")))


def test_other_bitmaps_stay_strict_about_padding():
    with pytest.raises(m.MessageError):
        m.decode_bits(bytes.fromhex("ffffffff"), N)
    with pytest.raises(m.MessageError):
        m.read_inputs(N).parse(bytes.fromhex("c0000000"))


# --- independent review (QA finding 2): enabled 0x11 without a mask, 30 inputs -------------------------------------
# Manual 2023 p.17-18: "mask ... This parameter is optional" and "enabled without the mask parameter: notifications are
# set internally from all inputs" (both said about the REQUEST); the response text only lists "mask 1-13 byte".  Whether a
# real firmware answers an enabled 0x61 without mask is NOT observed.  Therefore: absent mask on 0x61 is "not reported"
# (mask None, never zeros, never verified coverage); 0x42 (format 66) has no mask by definition; off may carry nothing.


def test_enabled_format97_without_mask_is_reported_as_unknown_not_as_all_zero():
    cfg = m.read_notification_config(N).parse(b"\x61")
    assert cfg.enabled and cfg.format97 and cfg.mask is None


def test_format66_enable_without_mask_is_ordinary_and_disabled_may_carry_nothing_or_a_reset_mask():
    assert m.read_notification_config(N).parse(b"\x42").mask == (False,) * N  # format 66 has no mask, never coverage
    assert m.read_notification_config(N).parse(b"\x00").mask == (False,) * N
    assert m.read_notification_config(N).parse(bytes.fromhex("00 00000000")).mask == (False,) * N


@pytest.mark.parametrize("n_bytes", [1, 2, 3, 5, 6, 13])
@pytest.mark.parametrize("code", [0x61, 0x42, 0x00])
def test_partial_or_excess_masks_are_rejected_for_every_mode(code, n_bytes):
    with pytest.raises(m.MessageError):
        m.read_notification_config(N).parse(bytes([code]) + b"\xff" * n_bytes)


@pytest.mark.parametrize("mask", ["ffffffff", "3fffffff", "c0000001", "00000000", "20000001"])
def test_exact_four_byte_masks_parse_with_padding_ignored_only_here(mask):
    cfg = m.read_notification_config(N).parse(bytes.fromhex("61" + mask))
    expected = int(mask, 16) & ((1 << 30) - 1)
    assert [i + 1 for i, s in enumerate(cfg.mask) if s] == [i + 1 for i in range(30) if expected >> i & 1]
