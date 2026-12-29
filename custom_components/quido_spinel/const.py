"""Constants for the Quido Spinel integration."""

from __future__ import annotations

DOMAIN = "quido_spinel"
MANUFACTURER = "Papouch s.r.o."

CONF_HOST = "host"
CONF_PORT = "port"
CONF_ADDRESS = "address"
CONF_FINGERPRINT = "fingerprint"  # PHYSICAL identity (manufacturing type-unit); verified on every connection
CONF_LOGICAL_ID = "logical_id"  # stable synthetic identity of this integration instance (HA registries, unique ids)
CONF_COUNTS = "counts"  # [inputs, outputs, thermometers]
CONF_MODEL = "model"
CONF_SW = "sw_version"
CONF_HW = "hw_version"
# per-entry legacy compatibility: channel counts from the F3 identification text (getio never sent). Stored in entry.data;
# only the real boolean True selects it, a missing/other value is the strict default.
CONF_TEXT_COUNTS = "text_channel_counts"

OPT_POLL = "poll_interval"
OPT_NOTIF = "notification_management"
OPT_INPUTS = "inputs"
OPT_OUTPUTS = "outputs"

DEFAULT_POLL = 30
POLL_RANGE = (5, 300)
OPT_COUNTER_POLL = "counter_poll_interval"
DEFAULT_COUNTER_POLL = 5
COUNTER_POLL_RANGE = (1, 60)

PROFILE_BINARY = "binary"
PROFILE_COUNTER = "counter"
PROFILE_GESTURES = "gestures"
PROFILES = (PROFILE_BINARY, PROFILE_COUNTER, PROFILE_GESTURES)

COUNTER_SENSORS = ("raw", "total", "period", "rate", "converted", "derived")

# Quido-format gesture event types (the default format): integration-recognised, not hardware-reported
EVT_PRESS = "press"
EVT_RELEASE = "release"
EVT_CLICK = "click_{count}"
EVT_HOLD = "hold_{level}"

# Home Assistant-format event types (standard ButtonEventType values of HA 2026.12; see docs/en/gesture-formats.md)
HA_PRESS_START = "press_start"
HA_PRESS_END = "press_end"
HA_SINGLE = "single_press"
HA_MULTI = "multi_press"
HA_HOLD_START = "long_press_start"
HA_HOLD_END = "long_press_end"

KIND_INPUT = "input"
KIND_OUTPUT = "output"
KIND_TEMP = "temperature"

PLATFORM_FOR_TYPE = {
    "switch": "switch",
    "light": "light",
    "fan": "fan",
    "siren": "siren",
    "valve": "valve",
    "button": "button",
}
