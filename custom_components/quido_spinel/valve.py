"""Simple valve: relay ON = open, relay OFF = closed. No position and no motion feedback."""

from __future__ import annotations

from homeassistant.components.valve import ValveEntity, ValveEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .output_entity import QuidoOutputEntity


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    data = entry.runtime_data
    async_add_entities(QuidoValve(data, ch) for ch, c in data.outputs.items() if c.type == "valve")


class QuidoValve(QuidoOutputEntity, ValveEntity):
    _attr_reports_position = False
    _attr_supported_features = ValveEntityFeature.OPEN | ValveEntityFeature.CLOSE

    @property
    def is_closed(self) -> bool | None:
        state = self._view.state
        return None if state is None else not state

    async def async_open_valve(self) -> None:
        await self._set(True)

    async def async_close_valve(self) -> None:
        await self._set(False)
