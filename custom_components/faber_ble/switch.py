"""Switches for the Faber fireplace."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import FaberConfigEntry, FaberCoordinator
from .entity import FaberEntity
from .protocol import DEFAULT_HEATING_TIMER, FaberData


@dataclass(frozen=True, kw_only=True)
class FaberSwitchDescription(SwitchEntityDescription):
    """Describes a fireplace setting that is on or off."""

    exists_fn: Callable[[FaberData], bool]
    value_fn: Callable[[FaberData], bool | None]
    set_fn: Callable[[FaberCoordinator, bool], Awaitable[None]]


SETTINGS: tuple[FaberSwitchDescription, ...] = (
    FaberSwitchDescription(
        key="heating_follows_flame",
        exists_fn=lambda data: data.fp_config is not None,
        value_fn=lambda data: data.fp_config and data.fp_config.heating_follows_flame,
        set_fn=lambda coordinator, on: coordinator.async_set_fp_setting(
            "heating_follows_flame", int(on)
        ),
    ),
    FaberSwitchDescription(
        key="heating_auto_off",
        exists_fn=lambda data: data.has_heating_timer
        and data.energy_saving is not None,
        value_fn=lambda data: data.energy_saving
        and data.energy_saving.heating_timer > 0,
        set_fn=lambda coordinator, on: coordinator.async_set_energy_saving(
            heating_timer=DEFAULT_HEATING_TIMER if on else 0
        ),
    ),
    FaberSwitchDescription(
        key="max_room_temperature_check",
        exists_fn=lambda data: data.room_limit is not None,
        value_fn=lambda data: data.room_limit and data.room_limit.enabled,
        set_fn=lambda coordinator, on: coordinator.async_set_room_limit(enabled=on),
    ),
    FaberSwitchDescription(
        key="thermostat_allowed",
        exists_fn=lambda data: data.schedule is not None,
        value_fn=lambda data: data.schedule and data.schedule.thermostat_allowed,
        set_fn=lambda coordinator, on: coordinator.async_set_thermostat_allowed(on),
    ),
    FaberSwitchDescription(
        key="schedule_allowed",
        exists_fn=lambda data: data.schedule is not None,
        value_fn=lambda data: data.schedule and data.schedule.schedule_allowed,
        set_fn=lambda coordinator, on: coordinator.async_set_schedule_allowed(on),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FaberConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the switches."""
    coordinator = entry.runtime_data
    added: set[str] = set()

    def _add(key: str, factory: Callable[[], SwitchEntity], out: list[SwitchEntity]) -> None:
        if key not in added:
            added.add(key)
            out.append(factory())

    def _async_add_new_entities() -> None:
        data = coordinator.data
        entities: list[SwitchEntity] = []
        _add("power", lambda: FaberPowerSwitch(coordinator), entities)
        _add(
            "thermostat_program",
            lambda: FaberThermostatProgramSwitch(coordinator),
            entities,
        )
        if data.effect is not None and data.effect.has_beleving_hardware:
            _add("mood_light", lambda: FaberMoodSwitch(coordinator), entities)
        if data.effect is not None:
            _add(
                "ember_bed_follow",
                lambda: FaberEmberBedFollowSwitch(coordinator),
                entities,
            )
        if data.energy_saving is not None:
            _add(
                "open_window_detection",
                lambda: FaberOpenWindowSwitch(coordinator),
                entities,
            )
            _add(
                "presence_detection",
                lambda: FaberPresenceDetectionSwitch(coordinator),
                entities,
            )
        for description in SETTINGS:
            if description.key not in added and description.exists_fn(data):
                added.add(description.key)
                entities.append(FaberSettingSwitch(coordinator, description))
        if entities:
            async_add_entities(entities)

    _async_add_new_entities()
    entry.async_on_unload(coordinator.async_add_listener(_async_add_new_entities))


class FaberSettingSwitch(FaberEntity, SwitchEntity):
    """A fireplace setting that is on or off."""

    _attr_entity_category = EntityCategory.CONFIG
    entity_description: FaberSwitchDescription

    def __init__(
        self, coordinator: FaberCoordinator, description: FaberSwitchDescription
    ) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, description.key)
        self.entity_description = description
        self._attr_translation_key = description.key

    @property
    def is_on(self) -> bool | None:
        """Return True when the setting is on."""
        return self.entity_description.value_fn(self.coordinator.data)

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Switch the setting on."""
        await self.entity_description.set_fn(self.coordinator, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Switch the setting off."""
        await self.entity_description.set_fn(self.coordinator, False)


class FaberPowerSwitch(FaberEntity, SwitchEntity):
    """Switches the fireplace on and off."""

    _attr_name = None
    _attr_translation_key = "power"

    def __init__(self, coordinator: FaberCoordinator) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, "power")

    @property
    def is_on(self) -> bool:
        """Return True when the fireplace is on."""
        return self.coordinator.data.control.is_on

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the fireplace on."""
        await self.coordinator.async_set_power(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the fireplace off."""
        await self.coordinator.async_set_power(False)


class FaberThermostatProgramSwitch(FaberEntity, SwitchEntity):
    """Enables or disables the clock thermostat program."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "thermostat_program"

    def __init__(self, coordinator: FaberCoordinator) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, "thermostat_program")

    @property
    def is_on(self) -> bool | None:
        """Return True when the clock thermostat program is active."""
        return self.coordinator.data.control.thermostat_program_enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable the clock thermostat program."""
        if not self.coordinator.data.control.is_on:
            raise ServiceValidationError(
                "Turn the fireplace on before enabling the thermostat schedule"
            )
        await self.coordinator.async_set_thermostat(program_enabled=True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable the clock thermostat program."""
        # The command selects thermostat mode, which would start a fire that is off.
        if self.is_on:
            await self.coordinator.async_set_thermostat(program_enabled=False)


class FaberOpenWindowSwitch(FaberEntity, SwitchEntity):
    """Enables or disables open-window detection."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "open_window_detection"

    def __init__(self, coordinator: FaberCoordinator) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, "open_window_detection")

    @property
    def is_on(self) -> bool | None:
        """Return True when open-window detection is enabled."""
        if self.coordinator.data.energy_saving is None:
            return None
        return self.coordinator.data.energy_saving.open_window_detection

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable open-window detection."""
        await self.coordinator.async_set_energy_saving(open_window_detection=True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable open-window detection."""
        await self.coordinator.async_set_energy_saving(open_window_detection=False)


class FaberPresenceDetectionSwitch(FaberEntity, SwitchEntity):
    """Enables or disables presence detection."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "presence_detection"

    def __init__(self, coordinator: FaberCoordinator) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, "presence_detection")

    @property
    def is_on(self) -> bool | None:
        """Return True when presence detection is enabled."""
        if self.coordinator.data.energy_saving is None:
            return None
        return self.coordinator.data.energy_saving.presence_detection

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable presence detection."""
        await self.coordinator.async_set_energy_saving(presence_detection=True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable presence detection."""
        await self.coordinator.async_set_energy_saving(presence_detection=False)


class FaberMoodSwitch(FaberEntity, SwitchEntity):
    """Switches the mood lighting (sfeerlicht) on and off."""

    _attr_translation_key = "mood_light"

    def __init__(self, coordinator: FaberCoordinator) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, "mood_light")

    @property
    def is_on(self) -> bool | None:
        """Return True when mood lighting is enabled."""
        if self.coordinator.data.effect is None:
            return None
        return self.coordinator.data.effect.mood_enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable mood lighting."""
        await self.coordinator.async_set_mood_enabled(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable mood lighting."""
        await self.coordinator.async_set_mood_enabled(False)


class FaberEmberBedFollowSwitch(FaberEntity, SwitchEntity):
    """Lets the ember bed glow follow the flame (Gloeibed vlam volgend)."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "ember_bed_follow"

    def __init__(self, coordinator: FaberCoordinator) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, "ember_bed_follow")

    @property
    def is_on(self) -> bool | None:
        """Return True when the ember bed follows the flame."""
        if self.coordinator.data.effect is None:
            return None
        return self.coordinator.data.effect.auto_start

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Let the ember bed follow the flame."""
        await self.coordinator.async_set_ember_bed_follow(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Stop the ember bed from following the flame."""
        await self.coordinator.async_set_ember_bed_follow(False)
