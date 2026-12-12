"""Pulse-counter sensors and temperature sensors."""

from __future__ import annotations

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import EntityCategory, UnitOfEnergy, UnitOfPower, UnitOfTemperature, UnitOfVolume, UnitOfVolumeFlowRate
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import KIND_INPUT, KIND_TEMP, PROFILE_COUNTER
from .entity import QuidoData, QuidoEntity
from .metering import derived_flow_m3h, derived_power_w

_TEMP_UNITS = {"C": UnitOfTemperature.CELSIUS, "F": UnitOfTemperature.FAHRENHEIT, "K": UnitOfTemperature.KELVIN}


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddConfigEntryEntitiesCallback) -> None:
    data: QuidoData = entry.runtime_data
    entities: list[SensorEntity] = []
    for ch, icfg in data.inputs.items():
        if icfg.profile != PROFILE_COUNTER:
            continue
        sel = icfg.counter.sensors
        kind = icfg.counter.unit_kind
        for role in ("raw", "total", "period", "rate"):
            if role in sel:
                entities.append(QuidoCounterSensor(data, ch, role))
        if kind and "converted" in sel:
            entities.append(QuidoCounterSensor(data, ch, "energy" if kind == "energy" else "volume"))
        if kind and "derived" in sel:
            entities.append(QuidoCounterSensor(data, ch, "power" if kind == "energy" else "flow"))
    for slot in range(1, data.counts[2] + 1):
        entities.append(QuidoTemperature(data, slot))
    async_add_entities(entities)


class QuidoCounterSensor(QuidoEntity, SensorEntity):
    def __init__(self, data: QuidoData, ch: int, role: str) -> None:
        # converted quantities: a new unit profile (energy <-> volume) is a new statistics identity, so a
        # return to an earlier unit never re-uses a history that was reset in between
        epoch = data.runtime.unit_epoch(ch) if role in ("energy", "volume", "power", "flow") else 1
        super().__init__(data, KIND_INPUT, ch, role if epoch == 1 else f"{role}_u{epoch}", "counters")
        self._ch, self._role = ch, role
        self._attr_translation_key = f"counter_{role}" if epoch == 1 else f"counter_{role}_epoch"
        if epoch != 1:  # distinct name => distinct entity_id => distinct statistics identity
            self._attr_translation_placeholders = {"epoch": str(epoch)}
        if role == "raw":
            self._attr_entity_category = EntityCategory.DIAGNOSTIC
        elif role == "total":
            self._attr_state_class = SensorStateClass.TOTAL_INCREASING
            self._attr_native_unit_of_measurement = "pulses"
        elif role == "period":
            self._attr_native_unit_of_measurement = "pulses"
        elif role == "rate":
            self._attr_state_class = SensorStateClass.MEASUREMENT
            self._attr_native_unit_of_measurement = "pulses/s"
        elif role == "energy":
            self._attr_device_class = SensorDeviceClass.ENERGY
            self._attr_state_class = SensorStateClass.TOTAL_INCREASING
            self._attr_native_unit_of_measurement = UnitOfEnergy.KILO_WATT_HOUR
        elif role == "volume":
            self._attr_device_class = SensorDeviceClass.VOLUME
            self._attr_state_class = SensorStateClass.TOTAL_INCREASING
            self._attr_native_unit_of_measurement = UnitOfVolume.CUBIC_METERS
        elif role == "power":
            self._attr_device_class = SensorDeviceClass.POWER
            self._attr_state_class = SensorStateClass.MEASUREMENT
            self._attr_native_unit_of_measurement = UnitOfPower.WATT
        elif role == "flow":
            self._attr_device_class = SensorDeviceClass.VOLUME_FLOW_RATE
            self._attr_state_class = SensorStateClass.MEASUREMENT
            self._attr_native_unit_of_measurement = UnitOfVolumeFlowRate.CUBIC_METERS_PER_HOUR

    @property
    def _view(self):
        return self._data.runtime.state.counters.get(self._ch)

    @property
    def available(self) -> bool:
        v = self._view
        return super().available and v is not None and v.quality not in ("off", "unsupported", "corrupt")

    def _snapshot(self):
        return (self.native_value, self.extra_state_attributes.get("data_gaps"))

    @property
    def native_value(self):
        v = self._view
        if v is None or self._role == "raw" and v.raw is None:
            return None
        match self._role:
            case "raw":
                return v.raw
            case "total":
                return v.total_pulses
            case "period":
                return v.last_increment
            case "rate":
                return None if v.rate_pps is None else round(v.rate_pps, 6)
            case "energy" | "volume":
                return round(v.unit_total, 6)
            case "power" | "flow" if v.reason in ("conversion", "coefficient"):
                return None  # the converted quantity of this interval is unknown, never a false 0/inf
            case "power":
                return derived_power_w(v.rate_pps, v.coefficient)
            case "flow":
                return derived_flow_m3h(v.rate_pps, v.coefficient)
        return None

    @property
    def extra_state_attributes(self) -> dict:
        v = self._view
        if v is None:
            return {}
        return {"data_gaps": v.gaps, "quality": v.quality, "last_reason": v.reason, "save_pending": v.save_pending,
            "counter_edge": v.edge,
            "edge_management": "managed" if v.managed else "preserve",
            "edge_error": v.edge_error,
            "edge_pending": v.pending,
            "replacement_pending": v.replacement_pending,
            "offset_applied": v.offset_applied,
            "manual_adjustments": v.manual_adjustments,
            "resets": v.resets,
        }


class QuidoTemperature(QuidoEntity, SensorEntity):
    _attr_name = None
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, data: QuidoData, slot: int) -> None:
        super().__init__(data, KIND_TEMP, slot, "value", "temperature")
        self._slot = slot

    @property
    def _view(self):
        return self._data.runtime.state.temperatures.get(self._slot)

    @property
    def available(self) -> bool:
        v = self._view
        return super().available and v is not None and v.available and v.unit is not None

    def _snapshot(self):
        v = self._view
        return (v.value, v.unit, v.status) if v else None

    @property
    def native_value(self):
        v = self._view
        return v.value if v else None

    @property
    def native_unit_of_measurement(self):
        v = self._view
        return _TEMP_UNITS.get(v.unit) if v and v.unit else UnitOfTemperature.CELSIUS

    @property
    def extra_state_attributes(self) -> dict:
        v = self._view
        return {"status": v.status} if v else {}
