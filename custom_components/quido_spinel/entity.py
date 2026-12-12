"""Shared entity base: child-device placement, availability, change-gated writes."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import ChildDeviceInfo, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, KIND_INPUT, KIND_OUTPUT, KIND_TEMP
from .devices import child_identifier, gesture_signal, parent_identifier
from .gestures import GestureEvent
from .runtime import DeviceRuntime, InputConfig, OutputConfig
from .storage import QuidoStorage


@dataclass
class QuidoData:
    """Typed ``entry.runtime_data``."""

    runtime: DeviceRuntime
    storage: QuidoStorage
    fingerprint: str
    parent_id: str
    inputs: dict[int, InputConfig]
    outputs: dict[int, OutputConfig]
    counts: tuple[int, int, int]
    child_ids: dict[tuple[str, int], str] = field(default_factory=dict)
    gesture_sinks: dict[int, Any] = field(default_factory=dict)
    disabled_children: set[tuple[str, int]] = field(default_factory=set)
    unsub: list[Any] = field(default_factory=list)
    expected_uids: set[str] = field(default_factory=set)
    issue_signature: tuple | None = None
    adapter_broken: set[int] = field(default_factory=set)  # input channels whose HA-format event adapter failed closed
    logical_id: str = ""  # stable HA identity (registries, unique ids, signals); empty = use the fingerprint

    @property
    def ident_key(self) -> str:
        return self.logical_id or self.fingerprint

    def dispatch_gesture(self, channel: int, event: GestureEvent, hass: HomeAssistant | None = None) -> None:
        """One recognised gesture -> the event entity AND the device triggers (integration-local signal).

        Checked at EVERY dispatch, including a timer callback: the child is not disabled and the input's primary
        event entity exists (enabled, added) and is available (identity/ready, inputs group up). Otherwise nothing is
        delivered anywhere, so a disabled or unavailable input never fires a device automation either.
        The signal is keyed by device fingerprint and input, so listeners never see another device or input, and
        it survives a reload (listeners connect to the name, not to a runtime object).
        """
        if (KIND_INPUT, channel) in self.disabled_children:
            return
        sink = self.gesture_sinks.get(channel)
        if sink is None or not sink.available or sink.hass is None:
            return
        # the entity applies (and, in the Home Assistant format, validates) the event FIRST; device triggers only follow
        if sink.on_gesture(event) and hass is not None:
            async_dispatcher_send(hass, gesture_signal(self.ident_key, channel), event)

    def reset_gesture(self, channel: int) -> None:
        """Continuity of one input's recogniser was lost: the entity forgets an unfinished press/hold it had shown."""
        sink = self.gesture_sinks.get(channel)
        if sink is not None:
            sink.forget_open_event()


def child_info(data: QuidoData, kind: str, index: int) -> ChildDeviceInfo:
    return ChildDeviceInfo(
        identifiers={child_identifier(data.ident_key, kind, index)}, parent_device_id=data.parent_id
    )


def parent_info(data: QuidoData) -> DeviceInfo:
    return DeviceInfo(identifiers={parent_identifier(data.ident_key)})


class QuidoEntity(Entity):
    """Base for every Quido entity. State is pushed by the runtime; never polled."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, data: QuidoData, kind: str | None, index: int, key: str, group: str) -> None:
        self._data = data
        self._kind = kind
        self._index = index
        self._group = group
        suffix = f"{kind}_{index}" if kind else "device"
        self._attr_unique_id = f"{data.ident_key}_{suffix}_{key}"
        data.expected_uids.add(self._attr_unique_id)
        self._attr_device_info = child_info(data, kind, index) if kind else parent_info(data)
        self._last: Any = object()

    @property
    def capability_attributes(self) -> dict[str, Any] | None:
        """Channel entities (never the parent) expose the physical channel number and whether it is an input/output.

        Merged into the base attributes: existing platform/extra attributes are kept and never overwritten."""
        attrs = super().capability_attributes
        if self._kind in (KIND_INPUT, KIND_OUTPUT):
            attrs = {**(attrs or {}), "physical_channel": int(self._index), "channel_type": self._kind}
        return attrs

    # ---- subclass hooks
    def _snapshot(self) -> Any:
        return None

    @property
    def available(self) -> bool:
        st = self._data.runtime.state
        if not st.ready or st.fatal:
            return False
        if self._kind and (self._kind, self._index) in self._data.disabled_children:
            return False
        return st.groups[self._group].available

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(self._data.runtime.add_listener(self._handle_update))
        self._last = self._full_snapshot()

    def _full_snapshot(self) -> Any:
        return (self.available, self._snapshot())

    @callback
    def _handle_update(self) -> None:
        snap = self._full_snapshot()
        if snap != self._last and self.hass is not None:
            self._last = snap
            self.async_write_ha_state()


def hass_data(hass: HomeAssistant, entry) -> QuidoData:
    return entry.runtime_data


__all__ = ["DOMAIN", "KIND_OUTPUT", "KIND_TEMP", "QuidoData", "QuidoEntity", "child_info", "parent_info"]
