"""Sensors for the Faber fireplace."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfPressure,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import FaberConfigEntry, FaberCoordinator
from .entity import FaberEntity
from .protocol import FLAME_STATE_NAMES, MODE_NAMES, RUNNING_MODE_NAMES


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FaberConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    coordinator = entry.runtime_data
    added: set[str] = set()

    def _add(
        key: str, factory: Callable[[], SensorEntity], out: list[SensorEntity]
    ) -> None:
        if key not in added:
            added.add(key)
            out.append(factory())

    def _async_add_new_entities() -> None:
        data = coordinator.data
        entities: list[SensorEntity] = []
        _add("mode", lambda: FaberModeSensor(coordinator), entities)
        _add("running_mode", lambda: FaberRunningModeSensor(coordinator), entities)
        if data.flame_status is not None:
            _add("flame_state", lambda: FaberFlameStateSensor(coordinator), entities)
        if data.climate is not None:
            if data.climate.temperature is not None:
                _add(
                    "temperature", lambda: FaberTemperatureSensor(coordinator), entities
                )
            if data.climate.humidity is not None:
                _add("humidity", lambda: FaberHumiditySensor(coordinator), entities)
            if data.climate.pressure is not None:
                _add("pressure", lambda: FaberPressureSensor(coordinator), entities)
            if data.climate.air_quality is not None:
                _add(
                    "air_quality", lambda: FaberAirQualitySensor(coordinator), entities
                )
        if data.maintenance is not None:
            _add(
                "maintenance_date",
                lambda: FaberMaintenanceDateSensor(coordinator),
                entities,
            )
            _add(
                "maintenance_hours",
                lambda: FaberMaintenanceHoursSensor(coordinator),
                entities,
            )
        if data.errors is not None:
            _add(
                "active_errors", lambda: FaberActiveErrorsSensor(coordinator), entities
            )
        if entities:
            async_add_entities(entities)

    _async_add_new_entities()
    entry.async_on_unload(coordinator.async_add_listener(_async_add_new_entities))


class FaberModeSensor(FaberEntity, SensorEntity):
    """Shows the mode the fireplace reports."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_options = list(MODE_NAMES.values())
    _attr_translation_key = "mode"

    def __init__(self, coordinator: FaberCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, "mode")

    @property
    def native_value(self) -> str | None:
        """Return the current mode."""
        return self.coordinator.data.control.mode_name


class FaberRunningModeSensor(FaberEntity, SensorEntity):
    """Shows the controller running mode."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_options = list(RUNNING_MODE_NAMES.values())
    _attr_translation_key = "running_mode"

    def __init__(self, coordinator: FaberCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, "running_mode")

    @property
    def native_value(self) -> str | None:
        """Return the current running mode."""
        return self.coordinator.data.control.running_mode_name


class FaberFlameStateSensor(FaberEntity, SensorEntity):
    """Shows the detailed flame state from characteristic 0602."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = list(FLAME_STATE_NAMES.values())
    _attr_translation_key = "flame_state"

    def __init__(self, coordinator: FaberCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, "flame_state")

    @property
    def native_value(self) -> str | None:
        """Return the current flame state."""
        if self.coordinator.data.flame_status is None:
            return None
        return self.coordinator.data.flame_status.flame_state_name


class FaberTemperatureSensor(FaberEntity, SensorEntity):
    """Room temperature reported by the fireplace."""

    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_translation_key = "temperature"

    def __init__(self, coordinator: FaberCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, "temperature")

    @property
    def native_value(self) -> float | None:
        """Return the room temperature."""
        if self.coordinator.data.climate is None:
            return None
        return self.coordinator.data.climate.temperature


class FaberHumiditySensor(FaberEntity, SensorEntity):
    """Room humidity reported by the fireplace."""

    _attr_device_class = SensorDeviceClass.HUMIDITY
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_translation_key = "humidity"

    def __init__(self, coordinator: FaberCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, "humidity")

    @property
    def native_value(self) -> float | None:
        """Return the room humidity."""
        if self.coordinator.data.climate is None:
            return None
        return self.coordinator.data.climate.humidity


class FaberPressureSensor(FaberEntity, SensorEntity):
    """Room air pressure reported by the fireplace."""

    _attr_device_class = SensorDeviceClass.PRESSURE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfPressure.HPA
    _attr_translation_key = "pressure"

    def __init__(self, coordinator: FaberCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, "pressure")

    @property
    def native_value(self) -> float | None:
        """Return the air pressure."""
        if self.coordinator.data.climate is None:
            return None
        return self.coordinator.data.climate.pressure


class FaberAirQualitySensor(FaberEntity, SensorEntity):
    """Room air quality index reported by the fireplace."""

    _attr_device_class = SensorDeviceClass.AQI
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_translation_key = "air_quality"

    def __init__(self, coordinator: FaberCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, "air_quality")

    @property
    def native_value(self) -> int | None:
        """Return the air quality index."""
        if self.coordinator.data.climate is None:
            return None
        return self.coordinator.data.climate.air_quality


class FaberMaintenanceDateSensor(FaberEntity, SensorEntity):
    """Next scheduled maintenance date."""

    _attr_device_class = SensorDeviceClass.DATE
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "maintenance_date"

    def __init__(self, coordinator: FaberCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, "maintenance_date")

    @property
    def native_value(self) -> date | None:
        """Return the maintenance date."""
        if self.coordinator.data.maintenance is None:
            return None
        return self.coordinator.data.maintenance.maintenance_date


class FaberMaintenanceHoursSensor(FaberEntity, SensorEntity):
    """Maintenance burning hours threshold."""

    _attr_device_class = SensorDeviceClass.DURATION
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_native_unit_of_measurement = UnitOfTime.HOURS
    _attr_translation_key = "maintenance_hours"

    def __init__(self, coordinator: FaberCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, "maintenance_hours")

    @property
    def native_value(self) -> int | None:
        """Return the maintenance burning hours."""
        if self.coordinator.data.maintenance is None:
            return None
        return self.coordinator.data.maintenance.burning_hours


class FaberActiveErrorsSensor(FaberEntity, SensorEntity):
    """Number of active errors reported by the fireplace."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_translation_key = "active_errors"

    def __init__(self, coordinator: FaberCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, "active_errors")

    @property
    def native_value(self) -> int | None:
        """Return the count of active errors."""
        if self.coordinator.data.errors is None:
            return None
        return len(self.coordinator.data.errors.active_errors)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return active and recent error codes."""
        if self.coordinator.data.errors is None:
            return None
        return {
            "active_codes": list(self.coordinator.data.errors.active_errors),
            "history_codes": list(self.coordinator.data.errors.history_errors[:10]),
        }
