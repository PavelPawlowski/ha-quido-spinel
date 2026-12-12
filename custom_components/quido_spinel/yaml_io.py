"""Channel configuration as YAML: safe parsing, strict structural validation and export (pure, no Home Assistant imports).

The file is a *complete record per channel*: a channel that appears replaces the whole integration setting of that channel,
a channel that does not appear is not touched. There is no patch semantics: an absent optional key means its documented
default (never "keep what is there"), ``null`` is never accepted anywhere, an empty string is meaningful only for ``name``
and ``area`` (it clears the user name / removes the area).

This module only checks the *document* (syntax and structure, independent of the target device). Everything that depends
on the target (channel counts, areas, current state) is done by ``channel_import.py``. The JSON Schema shipped next to the
integration (``channels.schema.json``) expresses exactly the rules of this module; ``tests/test_channels_schema.py`` keeps
the two in step.
"""

from __future__ import annotations

import math
import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from typing import Any

import yaml

from .binary_filter import DEFAULT_MODE, DELAY_MODES, DELAY_RANGE_MS, DELAY_STEP_MS
from .config import parse_input, parse_output
from .const import COUNTER_SENSORS, PROFILES
from .gestures import FORMATS, GAP_MS_RANGE, HOLD_MS_RANGE, MAX_CLICKS_RANGE, STEP_MS
from .metering import RATE_WINDOW_RANGE, UNIT_KINDS
from .models import AUTHORITIES, OUTPUT_TYPES, PULSE_MODES

FORMAT_VERSION = 1
MAX_BYTES = 512 * 1024
MAX_NODES = 40_000
MAX_NAME_LEN = 255
INPUT_CHANNELS = (1, 255)  # identity accepts up to 255 inputs / 127 outputs (runtime.py)
OUTPUT_CHANNELS = (1, 127)
COUNTER_MAX_CHANNEL = 60  # messages.MAX_COUNTERS: a counter profile exists only on inputs 1..60
EDGES = ("rising", "falling", "both")
CLASS_NONE = "none"
PULSE_RANGE = (0.5, 127.5)
PULSE_STEP = 0.5
RATE_RANGE = (0.001, 10000.0)
DEFAULT_PULSE_S = 0.5
DEFAULT_RATE_HZ = 50.0
DEFAULT_RATE_WINDOW = 60
DEFAULT_CLICKS, DEFAULT_HOLD, DEFAULT_GAP = 4, 250, 200

TOP_KEYS = ("format_version", "inputs", "outputs")
_COMMON_IN = ("name", "area", "profile", "invert")
# profile -> keys allowed inside the same-named section (profile-specific options live ONLY there)
INPUT_KEYS = {
    "binary": ("device_class", "binary_delay_ms", "binary_delay_mode"),
    "gestures": ("max_clicks", "hold_ms", "gap_ms", "gesture_format"),
    "counter": ("sensors", "unit_kind", "coefficient", "max_rate_hz", "rate_window_s", "counter_management", "counter_edge"),
}
_COMMON_OUT = ("name", "area", "type")
# output type -> keys of the same-named section: button has the pulse options, every other type has the authority
OUTPUT_KEYS = {"button": ("pulse_s", "pulse_mode"), **{t: ("authority",) for t in OUTPUT_TYPES if t != "button"}}
REQUIRED_IN = ("name", "area", "profile")  # plus the section named like the profile
REQUIRED_OUT = ("name", "area", "type")  # plus the section named like the type
CHANNEL_KEY_RE = re.compile(r"channel_([0-9]{3})")


def channel_key(n: int) -> str:
    """Canonical key of a physical channel: ``channel_001`` (always three digits)."""
    return f"channel_{n:03d}"


def parse_channel_key(key: Any, lo: int, hi: int) -> int | None:
    """Channel number of a canonical key within ``lo..hi``, else ``None`` (exact syntax: lowercase, ASCII, three digits)."""
    m = CHANNEL_KEY_RE.fullmatch(key) if isinstance(key, str) else None
    return int(m.group(1)) if m and lo <= int(m.group(1)) <= hi else None


@dataclass(frozen=True)
class Issue:
    """One validation finding; ``code`` is a stable key rendered per language by ``channel_import``."""

    code: str
    path: str = ""
    params: tuple[tuple[str, Any], ...] = ()

    def p(self) -> dict[str, Any]:
        return dict(self.params)


def _issue(code: str, path: str = "", **params: Any) -> Issue:
    return Issue(code, path, tuple(sorted(params.items())))


class DocumentError(Exception):
    """The document is unusable; nothing was parsed beyond the listed issues."""

    def __init__(self, issues: list[Issue]):
        super().__init__(issues[0].code if issues else "invalid")
        self.issues = issues


@dataclass(frozen=True)
class InputRecord:
    channel: int
    name: str
    area: str
    options: dict[str, Any]  # exactly what the options flow would store for this input


@dataclass(frozen=True)
class OutputRecord:
    channel: int
    name: str
    area: str
    options: dict[str, Any]  # without mode_epoch (decided against the live controller)


@dataclass
class ChannelsDocument:
    inputs: dict[int, InputRecord] = field(default_factory=dict)
    outputs: dict[int, OutputRecord] = field(default_factory=dict)
    warnings: list[Issue] = field(default_factory=list)


# ---------------------------------------------------------------- safe loading


class _Unsafe(yaml.YAMLError):
    def __init__(self, code: str, line: int | None = None):
        super().__init__(code)
        self.code, self.line = code, line


class _Duplicate(yaml.YAMLError):
    def __init__(self, key: str, line: int | None):
        super().__init__(key)
        self.key, self.line = key, line


class _SafeLoader(yaml.SafeLoader):
    """SafeLoader without tags, anchors, aliases, merge keys, duplicate keys or non-string keys, with a node budget."""

    def __init__(self, stream: str) -> None:
        super().__init__(stream)
        self._nodes = 0

    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            raise _Unsafe("alias", self.peek_event().start_mark.line + 1)
        ev = self.peek_event()
        if getattr(ev, "anchor", None) is not None:
            raise _Unsafe("anchor", ev.start_mark.line + 1)
        if getattr(ev, "tag", None) is not None:
            raise _Unsafe("tag", ev.start_mark.line + 1)
        self._nodes += 1
        if self._nodes > MAX_NODES:
            raise _Unsafe("too_complex", ev.start_mark.line + 1)
        return super().compose_node(parent, index)

    def construct_mapping(self, node, deep=False):
        seen: set[str] = set()
        for key_node, _ in node.value:
            if not isinstance(key_node, yaml.ScalarNode):
                raise _Unsafe("complex_key", key_node.start_mark.line + 1)
            key = self.construct_object(key_node, deep=True)
            if not isinstance(key, str) or key == "<<":
                raise _Unsafe("bad_key", key_node.start_mark.line + 1)
            if key in seen:
                raise _Duplicate(key, key_node.start_mark.line + 1)
            seen.add(key)
        return super().construct_mapping(node, deep=True)


def load_yaml(text: Any) -> Any:
    """Parse one YAML document safely. Raises ``DocumentError`` (only), never executes or builds anything unsafe."""
    if not isinstance(text, str):
        raise DocumentError([_issue("yaml_syntax")])
    text = text.lstrip("﻿")
    if len(text.encode("utf-8", "replace")) > MAX_BYTES:
        raise DocumentError([_issue("file_too_large", limit=MAX_BYTES)])
    if "\x00" in text:
        raise DocumentError([_issue("yaml_syntax")])
    loader = _SafeLoader(text)
    try:
        try:
            data = loader.get_single_data()
        finally:
            loader.dispose()
    except _Duplicate as err:
        raise DocumentError([_issue("duplicate_key", key=err.key, line=err.line or 0)]) from None
    except _Unsafe as err:
        raise DocumentError([_issue(f"unsafe_{err.code}", line=err.line or 0)]) from None
    except yaml.YAMLError as err:
        mark = getattr(err, "problem_mark", None)
        raise DocumentError([_issue("yaml_syntax", line=(mark.line + 1) if mark else 0)]) from None
    except (RecursionError, ValueError, OverflowError):
        raise DocumentError([_issue("yaml_syntax")]) from None
    if data is None:
        raise DocumentError([_issue("empty_document")])
    return data


# ---------------------------------------------------------------- structural validation


def _is_int(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _whole(v: Any) -> Any:
    """JSON-Schema ``integer`` also admits 250.0; keep the parser equal to the schema."""
    if isinstance(v, float) and math.isfinite(v) and v.is_integer():
        return int(v)
    return v


def _num(v: Any) -> bool:
    return (isinstance(v, (int, float)) and not isinstance(v, bool)) and math.isfinite(v)


class _Ctx:
    def __init__(self) -> None:
        self.issues: list[Issue] = []

    def add(self, code: str, path: str, **params: Any) -> None:
        if len(self.issues) < 60:
            self.issues.append(_issue(code, path, **params))

    def integer(self, path: str, v: Any, lo: int, hi: int, step: int | None = None) -> int | None:
        v = _whole(v)
        if not _is_int(v):
            self.add("wrong_type", path, expected="integer")
        elif not lo <= v <= hi or (step and v % step):
            self.add("out_of_range", path, lo=lo, hi=hi, step=step or 1)
        else:
            return v
        return None

    def enum(self, path: str, v: Any, allowed: Collection[str]) -> str | None:
        if not isinstance(v, str):
            self.add("wrong_type", path, expected="string")
        elif v not in allowed:
            self.add("bad_value", path, allowed=", ".join(sorted(allowed)))
        else:
            return v
        return None

    def boolean(self, path: str, v: Any) -> bool | None:
        if not isinstance(v, bool):
            self.add("wrong_type", path, expected="boolean")
            return None
        return v

    def text(self, path: str, v: Any) -> str | None:
        if not isinstance(v, str):
            self.add("wrong_type", path, expected="string")
        elif len(v) > MAX_NAME_LEN or v != v.strip() or any(ord(c) < 32 or ord(c) == 127 for c in v):
            self.add("bad_text", path, limit=MAX_NAME_LEN)
        else:
            return v
        return None


_SECTIONS = frozenset((*INPUT_KEYS, *OUTPUT_KEYS))
_OPTION_NAMES = frozenset(k for keys in (*INPUT_KEYS.values(), *OUTPUT_KEYS.values()) for k in keys)
_ALL_KNOWN = _OPTION_NAMES | _SECTIONS | frozenset((*_COMMON_IN, *_COMMON_OUT))


def _unknown_or_foreign(k: str) -> str:
    return "not_for_profile" if k in _ALL_KNOWN else "unknown_key"


def _section(ctx: _Ctx, base: str, rec: dict, name: str | None, allowed: tuple[str, ...], common: tuple[str, ...], required: tuple[str, ...]):
    """Check the top-level keys of a channel record and return its options section (a dict) or ``None``.

    ``name`` is the profile/type (``None`` when it is missing or invalid); the section named like it is required, every other
    section and every option outside its section is refused."""
    for k in required:
        if k not in rec:
            ctx.add("missing_key", f"{base}.{k}")
    for k in rec:
        if k in common or k == name:
            continue
        if k in _SECTIONS and name is None:
            continue  # the profile/type is unusable: its own error is reported, the section cannot be judged
        ctx.add(_unknown_or_foreign(k), f"{base}.{k}")
    if name is None:
        return None
    if name not in rec:
        ctx.add("missing_key", f"{base}.{name}")
        return None
    sec = rec[name]
    if not isinstance(sec, dict):
        ctx.add("not_mapping", f"{base}.{name}")
        return None
    for k in sec:
        if k not in allowed:
            ctx.add(_unknown_or_foreign(k), f"{base}.{name}.{k}")
    return sec


def _input(ctx: _Ctx, key: Any, rec: Any, device_classes: Collection[str]) -> InputRecord | None:
    base = f"inputs.{key}"
    channel = parse_channel_key(key, *INPUT_CHANNELS)
    if channel is None:
        ctx.add("bad_channel_key", base, lo=INPUT_CHANNELS[0], hi=INPUT_CHANNELS[1])
    if not isinstance(rec, dict):
        ctx.add("not_mapping", base)
        return None
    before = len(ctx.issues)
    profile = ctx.enum(f"{base}.profile", rec["profile"], PROFILES) if "profile" in rec else None
    sec = _section(ctx, base, rec, profile, INPUT_KEYS.get(profile, ()), _COMMON_IN, REQUIRED_IN)
    name = ctx.text(f"{base}.name", rec["name"]) if "name" in rec else None
    area = ctx.text(f"{base}.area", rec["area"]) if "area" in rec else None
    invert = ctx.boolean(f"{base}.invert", rec["invert"]) if "invert" in rec else False
    opts: dict[str, Any] = {"profile": profile, "invert": invert}
    sbase = f"{base}.{profile}"
    sec = sec if sec is not None else {}

    def get(k: str, default: Any, check) -> Any:
        return check(f"{sbase}.{k}", sec[k]) if k in sec else default

    if profile == "binary":
        dc = get("device_class", CLASS_NONE, lambda p, v: ctx.enum(p, v, {CLASS_NONE, *device_classes}))
        delay = get("binary_delay_ms", 0, lambda p, v: ctx.integer(p, v, *DELAY_RANGE_MS, DELAY_STEP_MS))
        mode = get("binary_delay_mode", DEFAULT_MODE, lambda p, v: ctx.enum(p, v, DELAY_MODES))
        opts["device_class"] = None if dc in (CLASS_NONE, None) else dc
        if delay or mode != DEFAULT_MODE:  # defaults are never written (same as the options flow)
            opts.update({"binary_delay_ms": delay, "binary_delay_mode": mode})
    elif profile == "gestures":
        opts["max_clicks"] = get("max_clicks", DEFAULT_CLICKS, lambda p, v: ctx.integer(p, v, *MAX_CLICKS_RANGE))
        opts["hold_ms"] = get("hold_ms", DEFAULT_HOLD, lambda p, v: ctx.integer(p, v, *HOLD_MS_RANGE, STEP_MS))
        opts["gap_ms"] = get("gap_ms", DEFAULT_GAP, lambda p, v: ctx.integer(p, v, *GAP_MS_RANGE, STEP_MS))
        opts["gesture_format"] = get("gesture_format", FORMATS[0], lambda p, v: ctx.enum(p, v, FORMATS))
    elif profile == "counter":
        if channel is not None and channel > COUNTER_MAX_CHANNEL:
            ctx.add("counter_channel", f"{base}.profile", limit=COUNTER_MAX_CHANNEL)
        sensors = get("sensors", ["total"], lambda p, v: _sensors(ctx, p, v))
        kind = get("unit_kind", CLASS_NONE, lambda p, v: ctx.enum(p, v, {CLASS_NONE, *UNIT_KINDS}))
        coef = None
        if "coefficient" in sec:
            if not _num(sec["coefficient"]) or sec["coefficient"] <= 0:
                ctx.add("coefficient", f"{sbase}.coefficient")
            elif kind == CLASS_NONE:
                ctx.add("coefficient_without_unit", f"{sbase}.coefficient")
            else:
                coef = float(sec["coefficient"])
        elif kind not in (CLASS_NONE, None):
            ctx.add("missing_key", f"{sbase}.coefficient")
        rate = get("max_rate_hz", DEFAULT_RATE_HZ, lambda p, v: _rate(ctx, p, v))
        window = get("rate_window_s", DEFAULT_RATE_WINDOW, lambda p, v: ctx.integer(p, v, *RATE_WINDOW_RANGE))
        mgmt = get("counter_management", "preserve", lambda p, v: ctx.enum(p, v, ("preserve", "managed")))
        edge = get("counter_edge", None, lambda p, v: ctx.enum(p, v, EDGES))
        if mgmt == "managed" and "counter_edge" not in sec:
            ctx.add("missing_key", f"{sbase}.counter_edge")
        if mgmt == "preserve" and "counter_edge" in sec:
            ctx.add("edge_without_management", f"{sbase}.counter_edge")
        opts.update(
            {
                "unit_kind": None if kind in (CLASS_NONE, None) else kind,
                "coefficient": coef,
                "max_rate_hz": float(rate) if rate is not None else None,
                "rate_window_s": window,
                "sensors": sensors,
                "counter_management": mgmt,
                "counter_edge": edge if mgmt == "managed" else None,
            }
        )
    if len(ctx.issues) > before or channel is None or profile is None or name is None or area is None:
        return None
    return InputRecord(channel, name, area, opts)


def _sensors(ctx: _Ctx, path: str, v: Any) -> list[str] | None:
    if not isinstance(v, list):
        ctx.add("wrong_type", path, expected="array")
        return None
    out: list[str] = []
    for n, s in enumerate(v):
        if not isinstance(s, str) or s not in COUNTER_SENSORS:
            ctx.add("bad_value", f"{path}[{n}]", allowed=", ".join(COUNTER_SENSORS))
        elif s in out:
            ctx.add("duplicate_item", f"{path}[{n}]")
        else:
            out.append(s)
    return [s for s in COUNTER_SENSORS if s in out]


def _rate(ctx: _Ctx, path: str, v: Any) -> float | None:
    if not _num(v):
        ctx.add("wrong_type", path, expected="number")
    elif not RATE_RANGE[0] <= v <= RATE_RANGE[1]:
        ctx.add("out_of_range", path, lo=RATE_RANGE[0], hi=RATE_RANGE[1], step=0)
    else:
        return float(v)
    return None


def _output(ctx: _Ctx, key: Any, rec: Any) -> OutputRecord | None:
    base = f"outputs.{key}"
    channel = parse_channel_key(key, *OUTPUT_CHANNELS)
    if channel is None:
        ctx.add("bad_channel_key", base, lo=OUTPUT_CHANNELS[0], hi=OUTPUT_CHANNELS[1])
    if not isinstance(rec, dict):
        ctx.add("not_mapping", base)
        return None
    before = len(ctx.issues)
    otype = ctx.enum(f"{base}.type", rec["type"], OUTPUT_TYPES) if "type" in rec else None
    sec = _section(ctx, base, rec, otype, OUTPUT_KEYS.get(otype, ()), _COMMON_OUT, REQUIRED_OUT)
    name = ctx.text(f"{base}.name", rec["name"]) if "name" in rec else None
    area = ctx.text(f"{base}.area", rec["area"]) if "area" in rec else None
    opts: dict[str, Any] = {"type": otype, "authority": "ha", "pulse_s": DEFAULT_PULSE_S, "pulse_mode": "wait"}
    sec = sec if sec is not None else {}
    sbase = f"{base}.{otype}"
    if otype == "button":
        if "pulse_s" in sec:
            v = sec["pulse_s"]
            if not _num(v):
                ctx.add("wrong_type", f"{sbase}.pulse_s", expected="number")
            elif not PULSE_RANGE[0] <= v <= PULSE_RANGE[1] or (v / PULSE_STEP) != int(v / PULSE_STEP):
                ctx.add("out_of_range", f"{sbase}.pulse_s", lo=PULSE_RANGE[0], hi=PULSE_RANGE[1], step=PULSE_STEP)
            else:
                opts["pulse_s"] = float(v)
        if "pulse_mode" in sec:
            opts["pulse_mode"] = ctx.enum(f"{sbase}.pulse_mode", sec["pulse_mode"], PULSE_MODES)
    elif otype and "authority" in sec:
        opts["authority"] = ctx.enum(f"{sbase}.authority", sec["authority"], AUTHORITIES)
    if len(ctx.issues) > before or channel is None or otype is None or name is None or area is None:
        return None
    return OutputRecord(channel, name, area, opts)


def validate_document(data: Any, device_classes: Collection[str]) -> ChannelsDocument:
    """Structural validation of a parsed document; raises ``DocumentError`` listing every finding (no partial result)."""
    ctx = _Ctx()
    if not isinstance(data, dict):
        raise DocumentError([_issue("not_mapping", "")])
    for k in data:
        if k not in TOP_KEYS:
            ctx.add("unknown_key", k)
    if "format_version" not in data:
        ctx.add("missing_key", "format_version")
    else:
        v = _whole(data["format_version"])
        if not _is_int(v):
            ctx.add("wrong_type", "format_version", expected="integer")
        elif v != FORMAT_VERSION:
            ctx.add("unsupported_version", "format_version", supported=FORMAT_VERSION)
    doc = ChannelsDocument()
    for key, build, store in (
        ("inputs", lambda i, r: _input(ctx, i, r, device_classes), doc.inputs),
        ("outputs", lambda i, r: _output(ctx, i, r), doc.outputs),
    ):
        if key not in data:
            continue
        rows = data[key]
        if not isinstance(rows, dict):
            ctx.add("wrong_type", key, expected="object")  # the former array shape is not accepted
            continue
        for k, row in rows.items():
            rec = build(k, row)
            if rec is not None:  # canonical keys are unique mappings of channel numbers: no duplicate can reach here
                store[rec.channel] = rec
    if ctx.issues:
        raise DocumentError(ctx.issues)
    return doc


def parse_channels_yaml(text: Any, device_classes: Collection[str]) -> ChannelsDocument:
    return validate_document(load_yaml(text), device_classes)


# ---------------------------------------------------------------- export


def input_row(channel: int, raw: Mapping[str, Any] | None, name: str, area: str) -> dict[str, Any]:
    """Effective (parsed) integration setting of one input as a complete YAML record."""
    cfg = parse_input(raw)
    row: dict[str, Any] = {"channel": channel, "name": name, "area": area, "profile": cfg.profile, "invert": cfg.invert}
    if cfg.profile == "binary":
        row["device_class"] = cfg.device_class or CLASS_NONE
        row["binary_delay_ms"] = cfg.binary_delay_ms
        row["binary_delay_mode"] = cfg.binary_delay_mode
    elif cfg.profile == "gestures":
        g = cfg.gesture
        row.update({"max_clicks": g.max_clicks, "hold_ms": g.hold_ms, "gap_ms": g.gap_ms, "gesture_format": g.output})
    else:
        c = cfg.counter
        row["sensors"] = [s for s in COUNTER_SENSORS if s in c.sensors]
        row["unit_kind"] = c.unit_kind or CLASS_NONE
        if c.unit_kind:
            row["coefficient"] = c.coefficient
        row["max_rate_hz"] = c.max_rate_hz
        row["rate_window_s"] = c.rate_window_s
        row["counter_management"] = c.management
        if c.management == "managed":
            row["counter_edge"] = c.edge
    return row


def output_row(channel: int, raw: Mapping[str, Any] | None, name: str, area: str) -> dict[str, Any]:
    cfg = parse_output(raw)
    row: dict[str, Any] = {"channel": channel, "name": name, "area": area, "type": cfg.type}
    if cfg.type == "button":
        row["pulse_s"] = cfg.pulse_s
        row["pulse_mode"] = cfg.pulse_mode
    else:
        row["authority"] = cfg.authority
    return row


def _nest(row: dict[str, Any], common: tuple[str, ...], section: str) -> tuple[int, dict[str, Any]]:
    """Flat effective row -> (channel, keyed record): common keys first, then the options in the same-named section."""
    rec = {k: row[k] for k in common if k in row}
    rec[section] = {k: v for k, v in row.items() if k != "channel" and k not in common}
    return row["channel"], rec


def dump_yaml(inputs: list[dict[str, Any]], outputs: list[dict[str, Any]]) -> str:
    """Rows from ``input_row``/``output_row`` as a keyed document (``channel_001`` ... in channel order)."""
    ins = dict(sorted(_nest(r, _COMMON_IN, r["profile"]) for r in inputs))
    outs = dict(sorted(_nest(r, _COMMON_OUT, r["type"]) for r in outputs))
    body = yaml.safe_dump(
        {
            "format_version": FORMAT_VERSION,
            "inputs": {channel_key(n): rec for n, rec in ins.items()},
            "outputs": {channel_key(n): rec for n, rec in outs.items()},
        },
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
        width=1_000_000,
    )
    header = (
        "# Quido Spinel channel configuration (Home Assistant integration settings, not the Quido's own configuration).\n"
        "# Each listed channel replaces that channel's whole integration setting; channels not listed are left unchanged.\n"
        "# Quote names and areas (a bare no/yes/on/off/123 is not text in YAML).\n"
    )
    return header + body
