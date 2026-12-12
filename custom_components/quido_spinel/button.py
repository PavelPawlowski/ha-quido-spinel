"""Hardware-timed pulse output (one 0x23 command, never retried, never replayed)."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .controller import CommandRejected
from .output_entity import QuidoOutputEntity, rejected_error


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    data = entry.runtime_data
    async_add_entities(QuidoPulseButton(data, ch) for ch, c in data.outputs.items() if c.type == "button")


class QuidoPulseButton(QuidoOutputEntity, ButtonEntity):
    def _snapshot(self):
        return self._view.guard_state

    @property
    def extra_state_attributes(self) -> dict:
        v = self._view
        return {"guard": v.guard_state, "pulse_s": self._data.outputs[self._ch].pulse_s}

    async def async_press(self) -> None:
        try:
            await self._data.runtime.controller.pulse(self._ch)
        except CommandRejected as err:
            raise rejected_error("pulse", err) from err
