"""Spinel format 97 frame codec.

Layout (manual "Quido Spinel", format 97)::

    PRE(0x2A) FRM(0x61) NUM(2, big endian) ADR SIG INST|ACK [DATA] SUM CR(0x0D)

NUM counts the bytes from ADR up to and including CR (minimum 5).
SUM = 0xFF - ((sum of all bytes from PRE through DATA) & 0xFF).
The checksum is an error-detection code only, not authentication.
"""

from __future__ import annotations

from dataclasses import dataclass

PRE = 0x2A
FRM = 0x61
CR = 0x0D
HEADER_LEN = 4  # PRE FRM NUM NUM
MIN_NUM = 5  # ADR SIG INST SUM CR
MAX_ADDRESS = 0xFD
ACK_MAX = 0x0F


class FrameError(ValueError):
    """The bytes are not a valid format 97 frame."""


@dataclass(frozen=True)
class Frame:
    """A validated device->host frame. `code` is the ACK byte."""

    address: int
    sig: int
    code: int
    data: bytes


def checksum(body: bytes) -> int:
    """SUM for the bytes PRE..DATA."""
    return (0xFF - (sum(body) & 0xFF)) & 0xFF


def encode_request(address: int, sig: int, inst: int, data: bytes = b"") -> bytes:
    if not 0 <= address <= 0xFE:
        raise ValueError("address out of range")
    if not 0 <= sig <= 0xFF:
        raise ValueError("sig out of range")
    if not 0x10 <= inst <= 0xFF:
        raise ValueError("instruction code must be 0x10..0xFF")
    num = MIN_NUM + len(data)
    if num > 0xFFFF:
        raise ValueError("payload too long")
    body = bytes([PRE, FRM, num >> 8, num & 0xFF, address, sig, inst]) + bytes(data)
    return body + bytes([checksum(body), CR])


def decode_frame(raw: bytes) -> Frame:
    """Validate one complete device->host frame; raises FrameError on any defect."""
    if len(raw) < HEADER_LEN + MIN_NUM:
        raise FrameError("frame too short")
    if raw[0] != PRE or raw[1] != FRM:
        raise FrameError("bad prefix/format byte")
    num = (raw[2] << 8) | raw[3]
    if num < MIN_NUM:
        raise FrameError("NUM below minimum")
    if len(raw) != HEADER_LEN + num:
        raise FrameError("length does not match NUM")
    if raw[-1] != CR:
        raise FrameError("bad terminator")
    if raw[-2] != checksum(raw[:-2]):
        raise FrameError("checksum mismatch")
    address, sig, code = raw[4], raw[5], raw[6]
    if address > MAX_ADDRESS:
        raise FrameError("reserved sender address")
    if code > ACK_MAX:
        raise FrameError("ACK out of range")
    return Frame(address, sig, code, bytes(raw[7:-2]))
