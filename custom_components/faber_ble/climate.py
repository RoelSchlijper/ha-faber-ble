"""Climate entity for the Faber fireplace."""

from __future__ import annotations

from typing import Any

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import FaberConfigEntry, FaberCoordinator
from .entity import FaberEntity
from .protocol import MODE_MANUAL, MODE_OFF, MODE_PATTERN, MODE_THERMOSTAT

PRESET_MANUAL = "manual"
PRESET_PATTERN = "pattern"
PRESET_THERMOSTAT = "thermostat"

_PRESET_TO_MODE = {
    PRESET_MANUAL: MODE_MANUAL,
    PRESET_PATTERN: MODE_PATTERN,
    PRESET_THERMOSTAT: MODE_THERMOSTAT,
}
_MODE_TO_PRESET = {mode: preset for preset, mode in _PRESET_TO_MODE.items()}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FaberConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the climate entity."""
    async_add_entities([FaberClimate(entry.runtime_data)])


class FaberClimate(FaberEntity, ClimateEntity):
    """Thermostat and mode control for the Faber fireplace."""

    _attr_name = None
    _attr_translation_key = "fireplace"
    _attr_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_min_temp = 5.0
    _attr_max_temp = 30.0
    _attr_target_temperature_step = 0.5
    _attr_hvac_modes = [HVACMode.OFF, HVACMode.HEAT]
    _attr_preset_modes = [PRESET_MANUAL, PRESET_PATTERN, PRESET_THERMOSTAT]
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.PRESET_MODE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )

    def __init__(self, coordinator: FaberCoordinator) -> None:
        """Initialize the climate entity."""
        super().__init__(coordinator, "climate")

    @property
    def hvac_mode(self) -> HVACMode:
        """Return OFF when off/standby, HEAT otherwise."""
        return (
            HVACMode.HEAT
            if self.coordinator.data.control.is_on
            else HVACMode.OFF
        )

    @property
    def hvac_action(self) -> HVACAction:
        """Return the current heating action."""
        if not self.coordinator.data.control.is_on:
            return HVACAction.OFF
        flame_status = self.coordinator.data.flame_status
        if flame_status is not None:
            return HVACAction.HEATING if flame_status.flame else HVACAction.IDLE
        return HVACAction.HEATING

    @property
    def preset_modes(self) -> list[str]:
        """Return preset modes; electric models have no flame pattern preset."""
        if self.coordinator.data.is_electric_model:
            return [PRESET_MANUAL, PRESET_THERMOSTAT]
        return [PRESET_MANUAL, PRESET_PATTERN, PRESET_THERMOSTAT]

    @property
    def preset_mode(self) -> str | None:
        """Return the active preset mode."""
        return _MODE_TO_PRESET.get(self.coordinator.data.control.mode)

    @property
    def current_temperature(self) -> float | None:
        """Return the room temperature from characteristic 0701."""
        if self.coordinator.data.climate is None:
            return None
        return self.coordinator.data.climate.temperature

    @property
    def current_humidity(self) -> float | None:
        """Return the room humidity from characteristic 0701."""
        if self.coordinator.data.climate is None:
            return None
        return self.coordinator.data.climate.humidity

    @property
    def target_temperature(self) -> float | None:
        """Return the thermostat target temperature."""
        return self.coordinator.data.control.thermostat_setpoint

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Set HVAC mode (OFF or HEAT)."""
        if hvac_mode == HVACMode.OFF:
            await self.coordinator.async_set_mode(MODE_OFF)
        elif hvac_mode == HVACMode.HEAT:
            if not self.coordinator.data.control.is_on:
                await self.coordinator.async_set_mode(MODE_THERMOSTAT)

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Switch between manual, pattern, and thermostat modes."""
        if preset_mode in _PRESET_TO_MODE:
            await self.coordinator.async_set_mode(_PRESET_TO_MODE[preset_mode])

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set the thermostat target temperature."""
        if not self.coordinator.data.control.is_on:
            raise ServiceValidationError(
                "Turn the fireplace on before setting the target temperature"
            )
        temperature = kwargs.get(ATTR_TEMPERATURE)
        if temperature is not None:
            await self.coordinator.async_set_thermostat(setpoint=float(temperature))

    async def async_turn_on(self) -> None:
        """Turn the fireplace on."""
        await self.coordinator.async_set_power(True)

    async def async_turn_off(self) -> None:
        """Turn the fireplace off."""
        await self.coordinator.async_set_power(False)
