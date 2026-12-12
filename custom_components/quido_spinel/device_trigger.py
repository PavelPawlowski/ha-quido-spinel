"""Device triggers for input gestures, routed to the input's child device.

Trigger types: ``press`` (raw press, immediate), ``release`` (raw release),
``click_1`` .. ``click_N`` (one completed multi-click result) and ``hold_1`` .. ``hold_N`` (shared N).
A trigger the current profile / N no longer offers is invalid and never fires.
"""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.components.device_automation import DEVICE_TRIGGER_BASE_SCHEMA
from homeassistant.components.device_automation.exceptions import InvalidDeviceAutomationConfig
from homeassistant.const import CONF_DEVICE_ID, CONF_DOMAIN, CONF_PLATFORM, CONF_TYPE
from homeassistant.core import CALLBACK_TYPE, HassJob, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.trigger import TriggerActionType, TriggerInfo
from homeassistant.helpers.typing import ConfigType

from .config import parse_options
from .const import CONF_COUNTS, DOMAIN, KIND_INPUT, PROFILE_GESTURES
from .devices import gesture_signal, logical_id_of, parse_child_identifier
from .gestures import GestureEvent

TRIGGER_SCHEMA = DEVICE_TRIGGER_BASE_SCHEMA.extend({vol.Required(CONF_TYPE): str})


def trigger_types(max_clicks: int) -> list[str]:
    return ["press", "release", *[f"click_{k}" for k in range(1, max_clicks + 1)], *[f"hold_{k}" for k in range(1, max_clicks + 1)]]


def _wanted(trigger_type: str, event: GestureEvent) -> bool:
    """Whether a recognised gesture is the one this trigger type stands for (format-independent)."""
    if trigger_type == "press":
        return event.kind == "press"
    if trigger_type == "release":
        return event.kind == "release"
    kind, _, num = trigger_type.partition("_")
    if kind == "click":
        return event.kind == "click" and event.count == int(num)
    return event.kind == "hold" and event.level == int(num)


def _channel_of(hass: HomeAssistant, device_id: str):
    """Return (config_entry, input_index) for a gesture-profile input child device, else None."""
    dev = dr.async_get(hass).async_get(device_id)
    if dev is None:
        return None
    for ident in dev.identifiers:
        parsed = parse_child_identifier(ident)
        if not parsed or parsed[1] != KIND_INPUT:
            continue
        for entry_id in {dev.config_entry_id}:
            entry = hass.config_entries.async_get_entry(entry_id)
            if entry is None or entry.domain != DOMAIN or logical_id_of(entry.data) != parsed[0]:
                continue
            n_in, n_out, _ = entry.data[CONF_COUNTS]
            _, inputs, _ = parse_options(entry.options, n_in, n_out)
            cfg = inputs.get(parsed[2])
            if cfg and cfg.profile == PROFILE_GESTURES:
                return entry, parsed[2], cfg
    return None


async def async_get_triggers(hass: HomeAssistant, device_id: str) -> list[dict[str, Any]]:
    found = _channel_of(hass, device_id)
    if found is None:
        return []
    _, _, cfg = found
    return [
        {CONF_PLATFORM: "device", CONF_DOMAIN: DOMAIN, CONF_DEVICE_ID: device_id, CONF_TYPE: t}
        for t in trigger_types(cfg.gesture.max_clicks)
    ]


async def async_validate_trigger_config(hass: HomeAssistant, config: ConfigType) -> ConfigType:
    config = TRIGGER_SCHEMA(config)
    found = _channel_of(hass, config[CONF_DEVICE_ID])
    if found is None or config[CONF_TYPE] not in trigger_types(found[2].gesture.max_clicks):
        raise InvalidDeviceAutomationConfig(
            translation_domain=DOMAIN, translation_key="trigger_not_offered", translation_placeholders={"type": str(config[CONF_TYPE])}
        )
    return config


async def async_attach_trigger(
    hass: HomeAssistant, config: ConfigType, action: TriggerActionType, trigger_info: TriggerInfo
) -> CALLBACK_TYPE:
    found = _channel_of(hass, config[CONF_DEVICE_ID])
    if found is None or config[CONF_TYPE] not in trigger_types(found[2].gesture.max_clicks):
        raise InvalidDeviceAutomationConfig(translation_domain=DOMAIN, translation_key="trigger_unavailable")
    entry, channel, _ = found
    ttype = config[CONF_TYPE]
    job = HassJob(action)
    data = {**trigger_info["trigger_data"], CONF_PLATFORM: "device", CONF_DOMAIN: DOMAIN, CONF_DEVICE_ID: config[CONF_DEVICE_ID], CONF_TYPE: ttype}

    @callback
    def _gesture(event: GestureEvent) -> None:
        if _wanted(ttype, event):
            hass.async_run_hass_job(job, {"trigger": {**data, "description": ttype}})

    return async_dispatcher_connect(hass, gesture_signal(logical_id_of(entry.data), channel), _gesture)
