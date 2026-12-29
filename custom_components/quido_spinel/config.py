"""Options parsing and strict validation (pure: no Home Assistant imports)."""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

from .const import CONF_TEXT_COUNTS, COUNTER_POLL_RANGE, COUNTER_SENSORS, DEFAULT_COUNTER_POLL, DEFAULT_POLL, OPT_COUNTER_POLL, OPT_INPUTS, OPT_OUTPUTS, OPT_POLL, POLL_RANGE, PROFILES
from .binary_filter import DEFAULT_MODE, DELAY_MODES, validate_delay_ms
from .controller import OutputConfig
from .gestures import DEFAULT_GAP_MS, GestureConfig, validate_gesture_config
from .metering import DEFAULT_RATE_WINDOW_S, RATE_WINDOW_RANGE, UNIT_KINDS
from .models import AUTHORITIES, OUTPUT_TYPES, PULSE_MODES
from .protocol.messages import pulse_seconds_to_ticks
from .runtime import CounterConfig, InputConfig


def as_whole(value: Any) -> Any:
    """UI numbers arrive as floats: 250.0 is the whole number 250, 250.5 stays invalid (no rounding)."""
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return int(value)
    return value


def validate_poll_interval(value: Any) -> int:
    value = as_whole(value)
    if isinstance(value, bool) or not isinstance(value, int) or not POLL_RANGE[0] <= value <= POLL_RANGE[1]:
        raise ValueError(f"poll interval must be a whole number {POLL_RANGE[0]}..{POLL_RANGE[1]} s")
    return value


def validate_counter_poll_interval(value: Any) -> int:
    """Hardware-counter read interval: whole seconds 1..60 (own timer, independent of the general poll interval)."""
    value = as_whole(value)
    if isinstance(value, bool) or not isinstance(value, int) or not COUNTER_POLL_RANGE[0] <= value <= COUNTER_POLL_RANGE[1]:
        raise ValueError(f"counter poll interval must be a whole number {COUNTER_POLL_RANGE[0]}..{COUNTER_POLL_RANGE[1]} s")
    return value


def parse_counter_poll(options: Mapping[str, Any]) -> int:
    try:
        return validate_counter_poll_interval(options.get(OPT_COUNTER_POLL, DEFAULT_COUNTER_POLL))
    except ValueError:
        return DEFAULT_COUNTER_POLL


def validate_pulse_length(value: Any) -> float:
    pulse_seconds_to_ticks(value)  # raises ValueError unless 0.5..127.5 in 0.5 steps
    return float(value)


def validate_coefficient(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        raise ValueError("coefficient must be a positive finite number")
    return float(value)


def validate_max_rate(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError("max rate must be a number")
    if not 0.001 <= value <= 10000:
        raise ValueError("max rate must be 0.001..10000 edges/s")
    return float(value)


def validate_rate_window(value: Any) -> int:
    """Per-input estimator window / timeout in whole seconds (UI range 10..3600, default 60)."""
    value = as_whole(value)
    if isinstance(value, bool) or not isinstance(value, int) or not RATE_WINDOW_RANGE[0] <= value <= RATE_WINDOW_RANGE[1]:
        raise ValueError(f"rate window must be a whole number {RATE_WINDOW_RANGE[0]}..{RATE_WINDOW_RANGE[1]} s")
    return value


def parse_notification_policy(options: Mapping[str, Any]) -> str:
    """Missing, legacy or unknown values mean ``preserve`` (never a hardware write)."""
    return "automatic" if options.get("notification_management") == "automatic" else "preserve"


def parse_text_counts(data: Mapping[str, Any]) -> bool:
    """Only the real boolean ``True`` selects the text-counts compatibility; missing/any other value is strict."""
    return data.get(CONF_TEXT_COUNTS) is True


def parse_input(raw: Mapping[str, Any] | None) -> InputConfig:
    raw = raw or {}
    profile = raw.get("profile", "binary")
    if profile not in PROFILES:
        profile = "binary"
    try:
        gesture = validate_gesture_config(
            as_whole(raw.get("max_clicks", 4)), as_whole(raw.get("hold_ms", 250)), as_whole(raw.get("gap_ms", DEFAULT_GAP_MS)), raw.get("gesture_format")
        )
    except ValueError:
        gesture = GestureConfig()
    kind = raw.get("unit_kind")
    coefficient: float | None = None
    if kind in UNIT_KINDS:
        try:
            coefficient = validate_coefficient(raw.get("coefficient"))
        except ValueError:
            kind = None
    else:
        kind = None
    try:
        max_rate = validate_max_rate(raw.get("max_rate_hz", 50.0))
    except ValueError:
        max_rate = 50.0
    try:  # missing (existing entries) or invalid -> the default 60 s; nothing is written back
        rate_window = validate_rate_window(raw.get("rate_window_s", int(DEFAULT_RATE_WINDOW_S)))
    except ValueError:
        rate_window = int(DEFAULT_RATE_WINDOW_S)
    try:  # missing (existing entries) or invalid -> 0 ms (immediate); nothing is written back
        delay = validate_delay_ms(raw.get("binary_delay_ms", 0))
    except ValueError:
        delay = 0
    delay_mode = raw.get("binary_delay_mode") if raw.get("binary_delay_mode") in DELAY_MODES else DEFAULT_MODE
    sensors = frozenset(s for s in raw.get("sensors", ["total"]) if s in COUNTER_SENSORS)
    # managed edge needs BOTH the explicit intent and a valid edge; anything else is preserve (never a write)
    edge = raw.get("counter_edge") if raw.get("counter_edge") in ("rising", "falling", "both") else None
    management = "managed" if raw.get("counter_management") == "managed" and edge else "preserve"
    generation = raw.get("counter_generation", 0)
    generation = generation if isinstance(generation, int) and not isinstance(generation, bool) and generation >= 0 else 0
    return InputConfig(
        profile=profile,
        invert=bool(raw.get("invert", False)),
        device_class=raw.get("device_class") or None,
        binary_delay_ms=delay,
        binary_delay_mode=delay_mode,
        gesture=gesture,
        counter=CounterConfig(
            unit_kind=kind, coefficient=coefficient, max_rate_hz=max_rate, sensors=sensors, management=management, edge=edge, generation=generation,
            rate_window_s=rate_window,
        ),
    )


def parse_output(raw: Mapping[str, Any] | None) -> OutputConfig:
    raw = raw or {}
    otype = raw.get("type", "switch")
    if otype not in OUTPUT_TYPES:
        otype = "switch"
    authority = raw.get("authority", "ha")
    if authority not in AUTHORITIES:
        authority = "ha"
    epoch = raw.get("mode_epoch", 1)
    if isinstance(epoch, bool) or not isinstance(epoch, int) or epoch < 1:
        epoch = 1
    try:
        pulse = validate_pulse_length(raw.get("pulse_s", 0.5))
    except ValueError:
        pulse = 0.5
    mode = raw.get("pulse_mode", "wait")
    if mode not in PULSE_MODES:  # unknown/malformed values fall back to the compatible default
        mode = "wait"
    return OutputConfig(type=otype, authority=authority, mode_epoch=epoch, pulse_s=pulse, pulse_mode=mode)


def parse_options(options: Mapping[str, Any], n_inputs: int, n_outputs: int):
    try:
        poll = validate_poll_interval(options.get(OPT_POLL, DEFAULT_POLL))
    except ValueError:
        poll = DEFAULT_POLL
    ins_raw = options.get(OPT_INPUTS, {}) or {}
    outs_raw = options.get(OPT_OUTPUTS, {}) or {}
    inputs = {i: parse_input(ins_raw.get(str(i))) for i in range(1, n_inputs + 1)}
    outputs = {o: parse_output(outs_raw.get(str(o))) for o in range(1, n_outputs + 1)}
    return poll, inputs, outputs
