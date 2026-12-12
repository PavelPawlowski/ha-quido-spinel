"""Typed Spinel format 97 messages: request builders and strict response parsers.

Every parser validates the exact data schema of the instruction it answers.  A
parser never returns a partially valid object: a schema violation raises
:class:`MessageError` and the caller must treat the whole response as invalid.
Only instructions in :data:`WRITE_INSTRUCTIONS` (outputs), :data:`NOTIFICATION_WRITE_INSTRUCTIONS`
(0x10/0x15, opt-in) and :data:`COUNTER_WRITE_INSTRUCTIONS` (0x6A, one confirmed channel) may mutate the
device; ``tcp.py`` rejects every other configuration instruction.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

# Instruction codes (manual "Quido Spinel", format 97 instructions)
INST_INPUTS = 0x31
INST_NOTIF_ALL_WRITE = 0x10
INST_NOTIF_ALL_READ = 0x11
INST_NOTIF_ONE_WRITE = 0x15
INST_NOTIF_ONE_READ = 0x16
INST_COUNTER_READ = 0x60
INST_COUNTER_MODE_READ = 0x6B
INST_COUNTER_MODE_WRITE = 0x6A
INST_OUTPUT_SET = 0x20
INST_OUTPUTS_READ = 0x30
INST_PULSE = 0x23
INST_PULSE_READ = 0x33
INST_TEMP_LEGACY = 0x51
INST_TEMP = 0x58
INST_TEMP_UNIT_READ = 0x1D
INST_NAME_VERSION = 0xF3
INST_MANUFACTURING = 0xFA
INST_RUNTIME = 0xF1
INST_INPUT_NAME_READ = 0x3B
INST_OUTPUT_NAME_READ = 0x3A

# Unsolicited ACK codes
ACK_INPUT_CHANGE = 0x0C
ACK_ALL_INPUTS = 0x0D

# Output control: the only relay-changing instructions (permission: ``allow_write``).
WRITE_INSTRUCTIONS = frozenset({INST_OUTPUT_SET, INST_PULSE})
# Counter edge management: its OWN permission (``allow_counter_write``), exactly one channel 1..60 per request.
COUNTER_WRITE_INSTRUCTIONS = frozenset({INST_COUNTER_MODE_WRITE})
# Notification configuration: a SEPARATE permission (``allow_notification_write``); never grants output writes.
NOTIFICATION_WRITE_INSTRUCTIONS = frozenset({INST_NOTIF_ALL_WRITE, INST_NOTIF_ONE_WRITE})
READ_INSTRUCTIONS = frozenset(
    {
        INST_INPUTS,
        INST_NOTIF_ALL_READ,
        INST_NOTIF_ONE_READ,
        INST_COUNTER_READ,
        INST_COUNTER_MODE_READ,
        INST_OUTPUTS_READ,
        INST_PULSE_READ,
        INST_TEMP_LEGACY,
        INST_TEMP,
        INST_TEMP_UNIT_READ,
        INST_NAME_VERSION,
        INST_MANUFACTURING,
        INST_RUNTIME,
        INST_INPUT_NAME_READ,
        INST_OUTPUT_NAME_READ,
    }
)


class MessageError(ValueError):
    """A frame was well formed but its content violates the instruction schema."""


@dataclass(frozen=True)
class Request:
    inst: int
    data: bytes
    parse: Callable[[bytes], Any]
    write: bool = False
    kind: str = "read"  # read | output | notification | counter (separate write permissions)


# ---------------------------------------------------------------- bit masks


def decode_bits(data: bytes, count: int, *, tolerate_padding: bool = False) -> tuple[bool, ...]:
    """Decode an input/output bit field (MSB-first byte order, input 1 = bit 0 of last byte).

    Padding bits (non-existent channels) must be zero unless ``tolerate_padding`` (only the 0x11 mask, see below)."""
    if count < 1:
        raise MessageError("count must be positive")
    nbytes = (count + 7) // 8
    if len(data) != nbytes:
        raise MessageError(f"expected {nbytes} bytes for {count} channels, got {len(data)}")
    out = []
    for idx in range(nbytes * 8):
        bit = bool(data[nbytes - 1 - idx // 8] >> (idx % 8) & 1)
        if idx < count:
            out.append(bit)
        elif bit and not tolerate_padding:
            raise MessageError("bit set for a non-existent channel")
    return tuple(out)


def encode_bits(states: tuple[bool, ...] | list[bool]) -> bytes:
    nbytes = (len(states) + 7) // 8
    raw = bytearray(nbytes)
    for idx, on in enumerate(states):
        if on:
            raw[nbytes - 1 - idx // 8] |= 1 << (idx % 8)
    return bytes(raw)


# ----------------------------------------------------------- notifications


@dataclass(frozen=True)
class FullInputsNotification:
    states: tuple[bool, ...]


@dataclass(frozen=True)
class SingleInputNotification:
    index: int  # 1-based physical input
    value: bool


def parse_notification(frame, n_inputs: int):
    """Return a typed unsolicited input notification, or None for other frames."""
    if frame.code == ACK_ALL_INPUTS:
        return FullInputsNotification(decode_bits(frame.data, n_inputs))
    if frame.code == ACK_INPUT_CHANGE:
        if len(frame.data) != 2:
            raise MessageError("single-input notification needs 2 bytes")
        index, value = frame.data
        if not 1 <= index <= n_inputs:
            raise MessageError("input index outside device range")
        if value not in (0, 1):
            raise MessageError("input value must be 0 or 1")
        return SingleInputNotification(index, bool(value))
    return None


# --------------------------------------------------------------- IO reads


def read_inputs(n_inputs: int) -> Request:
    return Request(INST_INPUTS, b"", lambda d: decode_bits(d, n_inputs))


def read_outputs(n_outputs: int) -> Request:
    return Request(INST_OUTPUTS_READ, b"", lambda d: decode_bits(d, n_outputs))


@dataclass(frozen=True)
class NotificationConfig:
    enabled: bool
    format97: bool
    mask: tuple[bool, ...] | None  # None = enabled format 97 answered WITHOUT a mask: coverage not reported (unknown)


def read_notification_config(n_inputs: int) -> Request:
    """Read-only query of the 0x10 notification setting (written only by write_notification_*)."""

    def parse(d: bytes) -> NotificationConfig:
        if not d:
            raise MessageError("empty notification config")
        enable = d[0]
        if enable not in (0x00, 0x42, 0x61):
            raise MessageError("unknown notification enable code")
        if len(d) == 1:
            # Manual (2023, pp.17-18) calls the mask "optional" and says an enable WITHOUT mask means all inputs, but
            # that is written for the request; no real answer without a mask was observed.  Format 97 enabled with no
            # mask therefore reports "not reported" (None), never an invented all-zero/all-one mask.  Disabled and the
            # format 66 enable (a mask exists only in format 97) carry no mask by definition: no coverage either way.
            return NotificationConfig(enable != 0, enable == 0x61, None if enable == 0x61 else tuple([False] * n_inputs))
        # A real Quido ETH 30/3 answers 61 ff ff ff ff: it sets the padding bits of the mask too (captured read-only
        # 2026-12-02).  Only this response tolerates that; the length (ceil(n/8)) stays exact and padding is dropped.
        return NotificationConfig(enable != 0, enable == 0x61, decode_bits(d[1:], n_inputs, tolerate_padding=True))

    return Request(INST_NOTIF_ALL_READ, b"", parse)


def read_single_notification_config() -> Request:
    """Read-only query of the 0x15 single-input notification setting (written only by write_notification_*)."""

    def parse(d: bytes) -> bool:
        if len(d) != 1 or d[0] not in (0, 1):
            raise MessageError("single-input notification state must be 0 or 1")
        return bool(d[0])

    return Request(INST_NOTIF_ONE_READ, b"", parse)


def all_inputs_mask(n_inputs: int) -> bytes:
    """Capability-derived "every input" mask: ceil(n/8) bytes, same bit order as 0x31, padding bits zero."""
    if isinstance(n_inputs, bool) or not isinstance(n_inputs, int) or n_inputs < 1:
        raise ValueError("input count must be a positive integer")
    return encode_bits((True,) * n_inputs)


def write_notification_all(enable: bool, mask: tuple[bool, ...] | None = None) -> Request:
    """0x10: enable/disable whole-input notifications, optionally with the per-input mask (enable only)."""
    if not isinstance(enable, bool):
        raise ValueError("enable must be a bool")
    if mask is not None and not enable:
        raise ValueError("a mask only accompanies an enable")
    data = bytes([1 if enable else 0]) + (encode_bits(mask) if mask is not None else b"")
    return Request(INST_NOTIF_ALL_WRITE, data, _expect_empty, True, "notification")


def write_notification_single(enable: bool) -> Request:
    """0x15: enable/disable single-input notifications (independent of the whole-input mode)."""
    if not isinstance(enable, bool):
        raise ValueError("enable must be a bool")
    return Request(INST_NOTIF_ONE_WRITE, bytes([1 if enable else 0]), _expect_empty, True, "notification")


def set_output(output: int, on: bool) -> Request:
    if not 1 <= output <= 127:
        raise ValueError("output number must be 1..127")
    return Request(INST_OUTPUT_SET, bytes([(0x80 if on else 0) | output]), _expect_empty, True, "output")


def _expect_empty(d: bytes) -> None:
    if d:
        raise MessageError("unexpected data in acknowledge")
    return None


# ---------------------------------------------------------------- identity


@dataclass(frozen=True)
class IdentityString:
    text: str
    model: str
    inputs: int
    outputs: int
    product: int
    hw_version: int
    sw_version: int
    formats: tuple[str, ...]
    thermometers: int | None


@dataclass(frozen=True)
class IoCounts:
    inputs: int
    outputs: int
    thermometers: int


@dataclass(frozen=True)
class Manufacturing:
    product: int
    item: int
    factory: int


_MODEL_RE = re.compile(r"^(?P<model>.+?) (?P<i>\d{1,3})/(?P<o>\d{1,3})$")
_VERSION_RE = re.compile(r"^v(?P<p>\d{4})\.(?P<h>\d{2})\.(?P<s>\d{2})$")
_FORMATS_RE = re.compile(r"^f(?P<f>\d{2}(?: \d{2})*)$")
_THERM_RE = re.compile(r"^t(?P<t>\d+)$")


def _ascii(d: bytes) -> str:
    try:
        text = d.decode("ascii")
    except UnicodeDecodeError as err:
        raise MessageError("non-ASCII identification string") from err
    if not text or any(not 0x20 <= ord(c) <= 0x7E for c in text):
        raise MessageError("identification string has control characters")
    return text


def _parse_identity(d: bytes) -> IdentityString:
    text = _ascii(d)
    parts = [p.strip() for p in text.split(";")]
    if len(parts) < 3:
        raise MessageError("identification string has too few fields")
    model = _MODEL_RE.match(parts[0])
    version = _VERSION_RE.match(parts[1])
    formats = _FORMATS_RE.match(parts[2])
    if not (model and version and formats):
        raise MessageError("unrecognised identification string shape")
    therm = None
    for extra in parts[3:]:
        # a field starting with "t" is the thermometer field and must be exactly "t" + ASCII digits (fail closed,
        # one only); other, unknown future extension fields are left alone and carry no thermometer information
        if extra.startswith("t"):
            t = _THERM_RE.match(extra)
            if t is None or therm is not None:
                raise MessageError("malformed thermometer field")
            # arbitrary zero padding stays valid (the grammar is "t" + any ASCII digits); only the SIGNIFICANT digits
            # are bounded, before any integer conversion, so a huge digit string is never converted
            significant = t["t"].lstrip("0")
            if len(significant) > 3 or (significant and int(significant) > 255):
                # getio carries the count in one byte: nothing above 255 can be a valid count
                raise MessageError("thermometer count out of range")
            therm = int(significant) if significant else 0
    return IdentityString(
        text=text,
        model=model["model"],
        inputs=int(model["i"]),
        outputs=int(model["o"]),
        product=int(version["p"]),
        hw_version=int(version["h"]),
        sw_version=int(version["s"]),
        formats=tuple(formats["f"].split()),
        thermometers=therm,
    )


def read_name_version() -> Request:
    return Request(INST_NAME_VERSION, b"", _parse_identity)


def read_io_counts() -> Request:
    def parse(d: bytes) -> IoCounts:
        if len(d) != 3:
            raise MessageError("getio response must be 3 bytes")
        return IoCounts(d[0], d[1], d[2])

    return Request(INST_NAME_VERSION, b"\x01", parse)


def read_manufacturing() -> Request:
    def parse(d: bytes) -> Manufacturing:
        if len(d) != 8:
            raise MessageError("manufacturing data must be 8 bytes")
        return Manufacturing(
            int.from_bytes(d[0:2], "big"), int.from_bytes(d[2:4], "big"), int.from_bytes(d[4:8], "big")
        )

    return Request(INST_MANUFACTURING, b"", parse)


@dataclass(frozen=True)
class Runtime:
    status: int
    seconds: int


def read_runtime() -> Request:
    def parse(d: bytes) -> Runtime:
        if len(d) != 5:
            raise MessageError("runtime response must be 5 bytes")
        return Runtime(d[0], int.from_bytes(d[1:5], "big"))

    return Request(INST_RUNTIME, b"\x31", parse)


# ------------------------------------------------------------------- names

NAME_LEN = 21


def _parse_name(d: bytes) -> str | None:
    """Decode a hardware name; None means "unusable, use the translated fallback".

    The encoding of hardware names is not documented, so only plain printable ASCII is
    accepted.  Anything else (control bytes, high bytes, data after the NUL padding,
    wrong length) yields None instead of a possibly corrupted string.
    """
    if len(d) != NAME_LEN:
        return None
    end = d.find(b"\x00")
    body = d if end < 0 else d[:end]
    if end >= 0 and any(d[end:]):
        return None
    if any(not 0x20 <= b <= 0x7E for b in body):
        return None
    text = body.decode("ascii").strip()
    return text or None


def read_input_name(index: int) -> Request:
    if not 1 <= index <= 255:
        raise ValueError("input index")
    return Request(INST_INPUT_NAME_READ, bytes([index]), _parse_name)


def read_output_name(index: int) -> Request:
    if not 1 <= index <= 255:
        raise ValueError("output index")
    return Request(INST_OUTPUT_NAME_READ, bytes([index]), _parse_name)


# ---------------------------------------------------------------- counters

MAX_COUNTERS = 60


def counter_channels(n_inputs: int) -> int:
    return min(n_inputs, MAX_COUNTERS)


@dataclass(frozen=True)
class CounterReading:
    bits: int
    values: tuple[int, ...]
    channels: tuple[int, ...] | None = None  # explicit selection, in REQUEST order; None = the all-counters form (1..n)

    def by_channel(self) -> dict[int, int]:
        chans = self.channels if self.channels is not None else tuple(range(1, len(self.values) + 1))
        return dict(zip(chans, self.values, strict=True))


def read_counters(n_inputs: int) -> Request:
    count = counter_channels(n_inputs)

    def parse(d: bytes) -> CounterReading:
        if not d:
            raise MessageError("empty counter response")
        bits = d[0]
        if bits not in (8, 16, 24, 32):
            raise MessageError("unsupported counter width")
        width = bits // 8
        if len(d) != 1 + count * width:
            raise MessageError("counter response length mismatch")
        vals = tuple(int.from_bytes(d[1 + i * width : 1 + (i + 1) * width], "big") for i in range(count))
        return CounterReading(bits, vals)

    # counter byte 0x00 = read all counters, C bit 0 = never reset after reading
    return Request(INST_COUNTER_READ, b"\x00", parse)


def read_counters_selected(n_inputs: int, channels: list[int] | tuple[int, ...]) -> Request:
    """0x60 for explicit counters 1..60, C=0 (never reset), reply values in request order.

    Each parameter byte is just the counter number (bit 7 reset flag and bit 6 never set, 0 = "all" is a different
    request).  Duplicates are refused so the mapping stays unambiguous.  There is NO batch limit other than the
    counters that exist (at most 60, manual p.20; the 12 of 0x6B/0x61 is not transferred to 0x60).  Physically only lists
    of 5 and 2 were observed on a real device; longer lists are documented-only and unverified on hardware."""
    chans = tuple(channels)
    limit = counter_channels(n_inputs)
    if (
        not chans
        or len(set(chans)) != len(chans)
        or any(isinstance(c, bool) or not isinstance(c, int) or not 1 <= c <= limit for c in chans)
    ):
        raise ValueError(f"counter selection must be distinct counters in 1..{limit}")

    def parse(d: bytes) -> CounterReading:
        if not d:
            raise MessageError("empty counter response")
        bits = d[0]
        if bits not in (8, 16, 24, 32):
            raise MessageError("unsupported counter width")
        width = bits // 8
        if len(d) != 1 + len(chans) * width:
            raise MessageError("counter response length mismatch")
        vals = tuple(int.from_bytes(d[1 + i * width : 1 + (i + 1) * width], "big") for i in range(len(chans)))
        return CounterReading(bits, vals, chans)

    return Request(INST_COUNTER_READ, bytes(chans), parse)


@dataclass(frozen=True)
class CounterMode:
    input: int
    mode_bits: int  # 0b00 off, 0b01/0b10 single edge, 0b11 both (the edge property maps them to rising/falling/both)

    @property
    def active(self) -> bool:
        return self.mode_bits != 0

    @property
    def edge(self) -> str | None:
        """Physical edge counted (manufacturer tables, 2020 v3.8 pp.22-23 and the 2023 tables): CC10 rising 0->1,
        CC01 falling 1->0, CC11 both; None = off. HA input inversion never swaps these."""
        return _EDGE_OF_BITS.get(self.mode_bits)


_EDGE_BITS = {"rising": 0b10, "falling": 0b01, "both": 0b11}
_EDGE_OF_BITS = {v: k for k, v in _EDGE_BITS.items()}
COUNTER_EDGES = tuple(_EDGE_BITS)


def write_counter_mode(channel: int, edge: str) -> Request:
    """0x6A for exactly ONE channel 1..60. Never selector 0 (all), never 61..63; only rising/falling/both."""
    if isinstance(channel, bool) or not isinstance(channel, int) or not 1 <= channel <= MAX_COUNTERS:
        raise ValueError("counter channel must be 1..60")
    if edge not in _EDGE_BITS or not isinstance(edge, str):
        raise ValueError("edge must be rising, falling or both")
    return Request(INST_COUNTER_MODE_WRITE, bytes([(_EDGE_BITS[edge] << 6) | channel]), _expect_empty, True, "counter")


def read_counter_modes(inputs: list[int]) -> Request:
    if not inputs or len(inputs) > 12 or any(not 1 <= i <= MAX_COUNTERS for i in inputs):
        raise ValueError("counter inputs must be 1..60, at most 12 per request")
    wanted = tuple(inputs)

    def parse(d: bytes) -> tuple[CounterMode, ...]:
        if len(d) != len(wanted):
            raise MessageError("counter mode response length mismatch")
        out = []
        for inp, b in zip(wanted, d, strict=True):
            low = b & 0x3F
            if low not in (inp, 0) or (low == 0 and b >> 6):
                raise MessageError("counter mode byte does not echo the input")
            out.append(CounterMode(inp, b >> 6))
        return tuple(out)

    return Request(INST_COUNTER_MODE_READ, bytes(wanted), parse)


# ------------------------------------------------------------- temperature


@dataclass(frozen=True)
class Temperature:
    slot: int
    valid: bool
    overflow: bool
    underflow: bool
    tenths: int | None

    @property
    def value(self) -> float | None:
        """Degrees in the device's configured unit, or None when not trustworthy."""
        if not self.valid or self.overflow or self.underflow or self.tenths is None:
            return None
        return self.tenths / 10


def read_temperatures(slot: int = 0) -> Request:
    if not 0 <= slot <= 255:
        raise ValueError("slot")

    def parse(d: bytes) -> tuple[Temperature, ...]:
        if not d or len(d) % 18:
            raise MessageError("temperature response must be 18-byte records")
        out = []
        for off in range(0, len(d), 18):
            rec = d[off : off + 18]
            slot_no, status = rec[0], rec[1]
            if slot_no < 1 or status & 0x7C:
                raise MessageError("bad temperature record")
            if out and slot_no <= out[-1].slot:
                raise MessageError("temperature slots not ascending")
            tenths = int.from_bytes(rec[2:4], "big", signed=True)
            valid = bool(status & 0x80)
            if tenths == -9999:  # documented sensor-fault sentinel, never a measurement
                valid = False
            out.append(Temperature(slot_no, valid, bool(status & 2), bool(status & 1), tenths if valid else None))
        if slot and [t.slot for t in out] != [slot]:
            raise MessageError("temperature response does not match the requested slot")
        return tuple(out)

    return Request(INST_TEMP, bytes([slot]), parse)


def read_temperature_legacy(slot: int) -> Request:
    if not 1 <= slot <= 255:
        raise ValueError("slot")

    def parse(d: bytes) -> Temperature:
        if len(d) != 3 or d[0] != slot:
            raise MessageError("legacy temperature response mismatch")
        tenths = int.from_bytes(d[1:3], "big", signed=True)
        if tenths == -9999:
            return Temperature(slot, False, False, False, None)
        return Temperature(slot, True, False, False, tenths)

    return Request(INST_TEMP_LEGACY, bytes([slot]), parse)


def read_temp_unit() -> Request:
    def parse(d: bytes) -> str:
        if len(d) != 2 or d[0] != 1 or d[1] > 2:
            raise MessageError("bad temperature unit response")
        return "CFK"[d[1]]

    return Request(INST_TEMP_UNIT_READ, b"", parse)


# ------------------------------------------------------------------- pulse


@dataclass(frozen=True)
class PulseState:
    on: bool
    remaining_ticks: int  # 0.5 s units


def read_pulse_state(output: int) -> Request:
    """Read the remaining time of a timed pulse (0 = all outputs)."""
    if not 0 <= output <= 255:
        raise ValueError("output")

    def parse(d: bytes) -> dict[int, PulseState]:
        if not d or len(d) % 2:
            raise MessageError("pulse state needs (set,time) pairs")
        out: dict[int, PulseState] = {}
        for off in range(0, len(d), 2):
            number = d[off] & 0x7F
            if number == 0 or number in out or (out and number < max(out)):
                raise MessageError("bad output number in pulse state")
            out[number] = PulseState(bool(d[off] & 0x80), d[off + 1])
        if output and set(out) != {output}:
            raise MessageError("pulse state for the wrong output")
        return out

    return Request(INST_PULSE_READ, bytes([output]), parse)


def start_pulse(output: int, ticks: int) -> Request:
    if not 1 <= output <= 127:
        raise ValueError("output number must be 1..127")
    if not 1 <= ticks <= 255:
        raise ValueError("pulse ticks must be 1..255")
    return Request(INST_PULSE, bytes([ticks, 0x80 | output]), _expect_empty, True, "output")


def pulse_seconds_to_ticks(seconds: Any) -> int:
    """Strict conversion: only exact multiples of 0.5 s within 0.5..127.5 s."""
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
        raise ValueError("pulse length must be a number")
    if not math.isfinite(seconds):
        raise ValueError("pulse length must be finite")
    ticks = seconds * 2
    if ticks != int(ticks) or not 1 <= ticks <= 255:
        raise ValueError("pulse length must be 0.5..127.5 s in 0.5 s steps")
    return int(ticks)

