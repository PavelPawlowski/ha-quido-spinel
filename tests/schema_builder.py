"""Builds ``channels.schema.json`` from the same constants the parser uses (``python tests/schema_builder.py > <file>``)."""

from __future__ import annotations

import json
import sys

from custom_components.quido_spinel import yaml_io as y
from custom_components.quido_spinel.binary_filter import DELAY_MODES, DELAY_RANGE_MS, DELAY_STEP_MS
from custom_components.quido_spinel.const import COUNTER_SENSORS, PROFILES
from custom_components.quido_spinel.gestures import FORMATS, GAP_MS_RANGE, HOLD_MS_RANGE, MAX_CLICKS_RANGE, STEP_MS
from custom_components.quido_spinel.metering import RATE_WINDOW_RANGE, UNIT_KINDS
from custom_components.quido_spinel.models import AUTHORITIES, OUTPUT_TYPES, PULSE_MODES

SCHEMA_URL = "https://raw.githubusercontent.com/PavelPawlowski/ha-quido-spinel/main/custom_components/quido_spinel/channels.schema.json"


def _int(lo, hi, step=None, default=None, desc=""):
    d = {"type": "integer", "minimum": lo, "maximum": hi}
    if step:
        d["multipleOf"] = step
    if default is not None:
        d["default"] = default
    if desc:
        d["description"] = desc
    return d


# "$" also matches before a final newline in Python's re (jsonschema), so the end is "nothing follows" instead
END = r"(?![\s\S])"


def _key_pattern(alternatives: str) -> str:
    return f"^channel_({alternatives}){END}"


# canonical keys: exactly three ASCII digits; one pattern per numeric range (the schema cannot do arithmetic on keys)
KEY_IN_COUNTER_OK = _key_pattern("00[1-9]|0[1-5][0-9]|060")  # 001..060: any profile
KEY_IN_NO_COUNTER = _key_pattern("06[1-9]|0[7-9][0-9]|1[0-9]{2}|2[0-4][0-9]|25[0-5]")  # 061..255: no counter profile
KEY_IN_ANY = _key_pattern("00[1-9]|0[1-9][0-9]|1[0-9]{2}|2[0-4][0-9]|25[0-5]")
KEY_OUT = _key_pattern("00[1-9]|0[1-9][0-9]|1[01][0-9]|12[0-7]")


def _section(props: dict, extra: list | None = None, desc: str = "") -> dict:
    d = {"type": "object", "properties": props, "additionalProperties": False, "description": desc}
    if extra:
        d["allOf"] = extra
    return d


def build(device_classes: list[str]) -> dict:
    text = lambda desc: {"type": "string", "maxLength": y.MAX_NAME_LEN, "pattern": r"^(?:[^\s\x00-\x1f\x7f](?:[^\x00-\x1f\x7f]*[^\s\x00-\x1f\x7f])?)?" + END, "description": desc}
    name = text("User name of the channel device. Empty string = no user name (the hardware/default name is shown).")
    area = text("Exact name of an EXISTING Home Assistant area. Empty string = remove the area from the device.")
    binary = {
        "device_class": {"enum": [y.CLASS_NONE, *device_classes], "default": y.CLASS_NONE},
        "binary_delay_ms": _int(*DELAY_RANGE_MS, DELAY_STEP_MS, 0, "Publication delay of the binary sensor (ms)."),
        "binary_delay_mode": {"enum": list(DELAY_MODES), "default": y.DEFAULT_MODE},
    }
    gestures = {
        "max_clicks": _int(*MAX_CLICKS_RANGE, None, y.DEFAULT_CLICKS),
        "hold_ms": _int(*HOLD_MS_RANGE, STEP_MS, y.DEFAULT_HOLD),
        "gap_ms": _int(*GAP_MS_RANGE, STEP_MS, y.DEFAULT_GAP),
        "gesture_format": {"enum": list(FORMATS), "default": FORMATS[0]},
    }
    counter = {
        "sensors": {"type": "array", "uniqueItems": True, "items": {"enum": list(COUNTER_SENSORS)}, "default": ["total"]},
        "unit_kind": {"enum": [y.CLASS_NONE, *UNIT_KINDS], "default": y.CLASS_NONE},
        "coefficient": {"type": "number", "exclusiveMinimum": 0, "description": "Required with unit_kind energy/volume, forbidden with none."},
        "max_rate_hz": {"type": "number", "minimum": y.RATE_RANGE[0], "maximum": y.RATE_RANGE[1], "default": y.DEFAULT_RATE_HZ},
        "rate_window_s": _int(*RATE_WINDOW_RANGE, None, y.DEFAULT_RATE_WINDOW),
        "counter_management": {"enum": ["preserve", "managed"], "default": "preserve", "description": "managed may write the counter edge to the hardware after an explicit extra confirmation."},
        "counter_edge": {"enum": list(y.EDGES), "description": "Required with counter_management managed, forbidden otherwise."},
    }
    counter_rules = [
        {"if": {"properties": {"unit_kind": {"enum": list(UNIT_KINDS)}}, "required": ["unit_kind"]}, "then": {"required": ["coefficient"]}},
        {"if": {"properties": {"unit_kind": {"const": y.CLASS_NONE}}, "required": ["unit_kind"]}, "then": {"not": {"required": ["coefficient"]}}},
        {"if": {"properties": {"counter_management": {"const": "managed"}}, "required": ["counter_management"]}, "then": {"required": ["counter_edge"]}},
        {"if": {"required": ["counter_edge"]}, "then": {"required": ["counter_management"], "properties": {"counter_management": {"const": "managed"}}}},
        {"if": {"required": ["coefficient"]}, "then": {"required": ["unit_kind"], "properties": {"unit_kind": {"enum": list(UNIT_KINDS)}}}},
    ]
    sections_in = {
        "binary": _section(binary, desc="Options of the binary profile (all optional, documented defaults). Required when profile is binary."),
        "gestures": _section(gestures, desc="Options of the gestures profile (all optional, documented defaults). Required when profile is gestures."),
        "counter": _section(counter, counter_rules, "Options of the counter profile (all optional, documented defaults). Required when profile is counter; inputs 001-060 only."),
    }
    assert set(sections_in) == set(PROFILES) == set(y.INPUT_KEYS)
    input_props = {
        "name": name,
        "area": area,
        "profile": {"enum": list(PROFILES), "description": "Dictates the required same-named section; the other sections are not allowed."},
        "invert": {"type": "boolean", "default": False, "description": "Invert the input (all profiles)."},
        **sections_in,
    }
    input_item = {
        "type": "object",
        "required": list(y.REQUIRED_IN),
        "properties": input_props,
        "additionalProperties": False,
        "allOf": [
            {
                "if": {"properties": {"profile": {"const": p}}, "required": ["profile"]},
                "then": {"required": [p], "properties": {q: False for q in PROFILES if q != p}},
            }
            for p in PROFILES
        ],
    }
    input_item_no_counter = {
        "allOf": [input_item],
        "properties": {"profile": {"enum": [p for p in PROFILES if p != "counter"], "description": "The counter profile exists only on inputs 001-060."}},
    }
    persistent = [t for t in OUTPUT_TYPES if t != "button"]
    sections_out = {t: _section({"authority": {"enum": list(AUTHORITIES), "default": "ha"}}, desc=f"Options of type {t} (optional). Required when type is {t}.") for t in persistent}
    sections_out["button"] = _section(
        {
            "pulse_s": {"type": "number", "minimum": y.PULSE_RANGE[0], "maximum": y.PULSE_RANGE[1], "multipleOf": y.PULSE_STEP, "default": y.DEFAULT_PULSE_S},
            "pulse_mode": {"enum": list(PULSE_MODES), "default": "wait"},
        },
        desc="Options of type button (one timed pulse; all optional). Required when type is button.",
    )
    assert set(sections_out) == set(OUTPUT_TYPES) == set(y.OUTPUT_KEYS)
    output_item = {
        "type": "object",
        "required": list(y.REQUIRED_OUT),
        "properties": {
            "name": name,
            "area": area,
            "type": {"enum": list(OUTPUT_TYPES), "description": "Dictates the required same-named section; the other sections are not allowed."},
            **sections_out,
        },
        "additionalProperties": False,
        "allOf": [
            {
                "if": {"properties": {"type": {"const": t}}, "required": ["type"]},
                "then": {"required": [t], "properties": {q: False for q in OUTPUT_TYPES if q != t}},
            }
            for t in OUTPUT_TYPES
        ],
    }
    key_help = "Keys are channel_NNN with exactly three digits"
    return_inputs = {
        "type": "object",
        "description": f"{key_help}: channel_001 .. channel_255. Each key may appear only once (checked by the importer, not by this schema).",
        "propertyNames": {"pattern": KEY_IN_ANY},
        "patternProperties": {KEY_IN_COUNTER_OK: input_item, KEY_IN_NO_COUNTER: input_item_no_counter},
        "additionalProperties": False,
    }
    return_outputs = {
        "type": "object",
        "description": f"{key_help}: channel_001 .. channel_127. Each key may appear only once (checked by the importer, not by this schema).",
        "propertyNames": {"pattern": KEY_OUT},
        "patternProperties": {KEY_OUT: output_item},
        "additionalProperties": False,
    }
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "$id": SCHEMA_URL,
        "title": "Quido Spinel channel configuration",
        "description": (
            "Integration settings of Quido inputs/outputs for the Home Assistant integration quido_spinel. A listed channel REPLACES the whole "
            "integration setting of that channel; channels not listed are left unchanged. Rules that need the live system (area exists, channel "
            "exists on the target model, duplicate channel keys, YAML tags and aliases) are checked only by the importer."
        ),
        "type": "object",
        "required": ["format_version"],
        "additionalProperties": False,
        "properties": {
            "format_version": {"const": y.FORMAT_VERSION},
            "inputs": return_inputs,
            "outputs": return_outputs,
        },
    }


if __name__ == "__main__":
    from homeassistant.components.binary_sensor import BinarySensorDeviceClass

    json.dump(build([c.value for c in BinarySensorDeviceClass]), sys.stdout, indent=2, ensure_ascii=False)
    sys.stdout.write("\n")
