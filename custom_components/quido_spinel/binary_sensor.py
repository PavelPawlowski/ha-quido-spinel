"""Binary input sensors (every Home Assistant BinarySensorDeviceClass + None, independent inversion)."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .binary_filter import PublishFilter
from .const import KIND_INPUT, PROFILE_BINARY
from .entity import QuidoData, QuidoEntity
from . import runtime as _runtime_mod


def make_clock(hass: HomeAssistant):
    """Monotonic scheduler of the publication filter (replaced by a deterministic clock in tests)."""
    return _runtime_mod.LoopClock(hass.loop)


def device_class_of(value: str | None) -> BinarySensorDeviceClass | None:
    try:
        return BinarySensorDeviceClass(value) if value else None
    except ValueError:
        return None


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    data: QuidoData = entry.runtime_data
    entities: list = [QuidoConnectivity(data)]
    for ch, icfg in data.inputs.items():
        entities.append(QuidoBinaryInput(data, ch, main=icfg.profile == PROFILE_BINARY))
    async_add_entities(entities)


class QuidoBinaryInput(QuidoEntity, BinarySensorEntity):
    def __init__(self, data: QuidoData, ch: int, main: bool) -> None:
        super().__init__(data, KIND_INPUT, ch, "binary" if main else "raw", "inputs")
        self._ch = ch
        self._main = main
        self._filter: PublishFilter | None = None
        if main:
            self._attr_name = None
            self._attr_device_class = device_class_of(data.inputs[ch].device_class)
        else:  # raw state next to a counter / gesture profile: diagnostic, off by default
            self._attr_translation_key = "raw_input"
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
            self._attr_entity_registry_enabled_default = False

    # ---- publication filter (main entity only; the diagnostic raw entity is never delayed)
    def _params(self) -> tuple[int, str]:
        cfg = self._data.inputs[self._ch]
        return cfg.binary_delay_ms, cfg.binary_delay_mode

    def _live_level(self) -> bool | None:
        """The newest level known from the Quido before any inversion; None while unavailable or not known."""
        if not self.available:
            return None  # never the last value presented as fresh
        st = self._data.runtime.state
        return None if st.inputs is None else st.inputs[self._ch - 1]

    async def async_added_to_hass(self) -> None:
        if self._main:
            self._filter = PublishFilter(make_clock(self.hass), self._params, self._publish_after_delay)
            self._filter.observe(self._live_level())  # the first state is published at once
            self.async_on_remove(self._data.runtime.add_shutdown_callback(self._filter.freeze))
        await super().async_added_to_hass()

    async def async_will_remove_from_hass(self) -> None:
        if self._filter is not None:
            self._filter.close()  # unload, disable, reload, removal: a pending timer never publishes
        await super().async_will_remove_from_hass()

    @callback
    def _handle_update(self) -> None:
        if self._filter is not None:
            self._filter.observe(self._live_level())
        super()._handle_update()

    @callback
    def _publish_after_delay(self) -> None:
        super()._handle_update()

    def _snapshot(self):
        return (self.is_on, self._raw())  # state and attributes always come from the same published level

    def _raw(self) -> bool | None:
        """The level shown by the entity before any inversion: the published one (main) or the live one (diagnostic)."""
        live = self._live_level()
        if live is None:
            return None  # unavailable or not known: no published level is ever presented as fresh
        return self._filter.published if self._filter is not None else live

    @property
    def extra_state_attributes(self) -> dict[str, bool | None] | None:
        if not self._main:
            return None  # the diagnostic Raw state entity is the raw level itself
        return {"inverted": self._data.inputs[self._ch].invert, "raw_state": self._raw()}

    @property
    def is_on(self) -> bool | None:
        raw = self._raw()
        if raw is None:
            return None
        # main entity: respects the invert option; the diagnostic entity next to a button/counter shows the real raw level
        return raw != self._data.inputs[self._ch].invert if self._main else raw


class QuidoConnectivity(QuidoEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "connection"

    def __init__(self, data: QuidoData) -> None:
        super().__init__(data, None, 0, "connection", "inputs")

    @property
    def available(self) -> bool:
        return True  # reports the very fact that the device is not reachable

    def _snapshot(self):
        return self.is_on

    @property
    def is_on(self) -> bool:
        st = self._data.runtime.state
        return bool(st.ready and not st.fatal and st.connected)
