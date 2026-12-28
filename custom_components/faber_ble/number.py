"""Number entities for the Faber fireplace."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from homeassistant.components.number import (
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import FaberConfigEntry, FaberCoordinator
from .entity import FaberEntity
from .protocol import FaberData


@dataclass(frozen=True, kw_only=True)
class FaberNumberDescription(NumberEntityDescription):
    """Describes a fireplace setting with a numeric value."""

    exists_fn: Callable[[FaberData], bool]
    value_fn: Callable[[FaberData], float | None]
    set_fn: Callable[[FaberCoordinator, float], Awaitable[None]]


SETTINGS: tuple[FaberNumberDescription, ...] = (
    FaberNumberDescription(
        key="ember_bed_intensity",
        native_min_value=0,
        native_max_value=100,
        native_step=1,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        exists_fn=lambda data: data.effect is not None
        and data.effect.bed_basic_connected,
        value_fn=lambda data: data.global_setting and data.global_setting.bed_basic,
        set_fn=lambda coordinator, value: coordinator.async_set_global_setting(
            "bed_basic", round(value)
        ),
    ),
    FaberNumberDescription(
        key="wood_glow_intensity",
        native_min_value=0,
        native_max_value=100,
        native_step=1,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.SLIDER,
        exists_fn=lambda data: data.effect is not None
        and data.effect.spot_basic_connected,
        value_fn=lambda data: data.global_setting and data.global_setting.spot_basic,
        set_fn=lambda coordinator, value: coordinator.async_set_global_setting(
            "spot_basic", round(value)
        ),
    ),
    FaberNumberDescription(
        key="water_hardness",
        entity_category=EntityCategory.CONFIG,
        native_min_value=0,
        native_max_value=40,
        native_step=1,
        native_unit_of_measurement="°dH",
        mode=NumberMode.BOX,
        exists_fn=lambda data: data.has_heating_timer,
        value_fn=lambda data: data.fp_config and data.fp_config.water_hardness,
        set_fn=lambda coordinator, value: coordinator.async_set_fp_setting(
            "water_hardness", round(value)
        ),
    ),
    FaberNumberDescription(
        # Without a value while the timer is off; setting one switches it on.
        key="heating_timer",
        entity_category=EntityCategory.CONFIG,
        native_min_value=1,
        native_max_value=31,
        native_step=1,
        native_unit_of_measurement=UnitOfTime.HOURS,
        mode=NumberMode.BOX,
        exists_fn=lambda data: data.has_heating_timer
        and data.energy_saving is not None,
        value_fn=lambda data: (data.energy_saving and data.energy_saving.heating_timer)
        or None,
        set_fn=lambda coordinator, value: coordinator.async_set_energy_saving(
            heating_timer=round(value)
        ),
    ),
    FaberNumberDescription(
        key="open_window_temp_drop",
        entity_category=EntityCategory.CONFIG,
        native_min_value=0.5,
        native_max_value=10,
        native_step=0.1,
        # No temperature device class: this is a difference, not a temperature.
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        mode=NumberMode.BOX,
        exists_fn=lambda data: data.energy_saving is not None,
        value_fn=lambda data: data.energy_saving
        and data.energy_saving.open_window_temp_drop,
        set_fn=lambda coordinator, value: coordinator.async_set_energy_saving(
            open_window_temp_drop=value
        ),
    ),
    FaberNumberDescription(
        key="open_window_drop_time",
        entity_category=EntityCategory.CONFIG,
        native_min_value=1,
        native_max_value=30,
        native_step=1,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        mode=NumberMode.BOX,
        exists_fn=lambda data: data.energy_saving is not None,
        value_fn=lambda data: data.energy_saving
        and data.energy_saving.open_window_drop_time,
        set_fn=lambda coordinator, value: coordinator.async_set_energy_saving(
            open_window_drop_time=round(value)
        ),
    ),
    FaberNumberDescription(
        key="max_room_temperature",
        entity_category=EntityCategory.CONFIG,
        native_min_value=20,
        native_max_value=40,
        native_step=0.5,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        mode=NumberMode.BOX,
        exists_fn=lambda data: data.room_limit is not None,
        value_fn=lambda data: data.room_limit and data.room_limit.temperature,
        set_fn=lambda coordinator, value: coordinator.async_set_room_limit(
            temperature=value
        ),
    ),
    FaberNumberDescription(
        key="temperature_offset",
        entity_category=EntityCategory.CONFIG,
        native_min_value=-3,
        native_max_value=3,
        native_step=0.1,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        mode=NumberMode.BOX,
        exists_fn=lambda data: data.calibration is not None,
        value_fn=lambda data: data.calibration and data.calibration.temperature_offset,
        set_fn=lambda coordinator, value: coordinator.async_set_calibration(
            temperature_offset=value
        ),
    ),
    FaberNumberDescription(
        key="humidity_offset",
        entity_category=EntityCategory.CONFIG,
        native_min_value=-5,
        native_max_value=5,
        native_step=0.1,
        native_unit_of_measurement=PERCENTAGE,
        mode=NumberMode.BOX,
        exists_fn=lambda data: data.calibration is not None
        and data.climate is not None
        and data.climate.humidity is not None,
        value_fn=lambda data: data.calibration and data.calibration.humidity_offset,
        set_fn=lambda coordinator, value: coordinator.async_set_calibration(
            humidity_offset=value
        ),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FaberConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the number entities."""
    coordinator = entry.runtime_data
    added: set[str] = set()

    def _add(key: str, factory: Callable[[], NumberEntity], out: list[NumberEntity]) -> None:
        if key not in added:
            added.add(key)
            out.append(factory())

    def _async_add_new_entities() -> None:
        data = coordinator.data
        entities: list[NumberEntity] = []
        _add("flame_volume", lambda: FaberFlameVolumeNumber(coordinator), entities)
        if data.energy_saving is not None:
            _add(
                "interaction_timeout",
                lambda: FaberInteractionTimeoutNumber(coordinator),
                entities,
            )
            _add(
                "presence_timeout",
                lambda: FaberPresenceTimeoutNumber(coordinator),
                entities,
            )
        if data.effect is not None and data.effect.has_beleving_hardware:
            _add(
                "mood_intensity",
                lambda: FaberMoodIntensityNumber(coordinator),
                entities,
            )
            if data.effect.audio_connected or (
                data.beleving_config is not None and data.beleving_config.audio_used
            ):
                _add(
                    "audio_volume",
                    lambda: FaberAudioVolumeNumber(coordinator),
                    entities,
                )
        if data.fp_config is not None:
            _add("fog_height", lambda: FaberFogHeightNumber(coordinator), entities)
        if data.fog_balance is not None:
            _add("fog_balance", lambda: FaberFogBalanceNumber(coordinator), entities)
        for description in SETTINGS:
            if description.key not in added and description.exists_fn(data):
                added.add(description.key)
                entities.append(FaberSettingNumber(coordinator, description))
        if entities:
            async_add_entities(entities)

    _async_add_new_entities()
    entry.async_on_unload(coordinator.async_add_listener(_async_add_new_entities))


class FaberSettingNumber(FaberEntity, NumberEntity):
    """A numeric fireplace setting."""

    entity_description: FaberNumberDescription

    def __init__(
        self, coordinator: FaberCoordinator, description: FaberNumberDescription
    ) -> None:
        """Initialize the number entity."""
        super().__init__(coordinator, description.key)
        self.entity_description = description
        self._attr_translation_key = description.key

    @property
    def native_value(self) -> float | None:
        """Return the current value."""
        return self.entity_description.value_fn(self.coordinator.data)

    async def async_set_native_value(self, value: float) -> None:
        """Change the setting."""
        await self.entity_description.set_fn(self.coordinator, value)


class FaberFlameVolumeNumber(FaberEntity, NumberEntity):
    """Controls the flame height / volume (0-100%) in manual mode."""

    _attr_mode = NumberMode.SLIDER
    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_translation_key = "flame_volume"

    def __init__(self, coordinator: FaberCoordinator) -> None:
        """Initialize the number entity."""
        super().__init__(coordinator, "flame_volume")

    @property
    def native_value(self) -> float | None:
        """Return the current flame volume."""
        return self.coordinator.data.control.volume

    async def async_set_native_value(self, value: float) -> None:
        """Set the flame volume."""
        if not self.coordinator.data.control.is_on:
            raise ServiceValidationError(
                "Turn the fireplace on before setting the flame height"
            )
        await self.coordinator.async_set_volume(int(round(value)))


class FaberInteractionTimeoutNumber(FaberEntity, NumberEntity):
    """Controls the interaction auto-off timeout (0-24 hours, 0 = disabled)."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = NumberMode.BOX
    _attr_native_min_value = 0
    _attr_native_max_value = 24
    _attr_native_step = 1
    _attr_native_unit_of_measurement = UnitOfTime.HOURS
    _attr_translation_key = "interaction_timeout"

    def __init__(self, coordinator: FaberCoordinator) -> None:
        """Initialize the number entity."""
        super().__init__(coordinator, "interaction_timeout")

    @property
    def native_value(self) -> float | None:
        """Return the current interaction timeout."""
        if self.coordinator.data.energy_saving is None:
            return None
        return self.coordinator.data.energy_saving.interaction_timeout

    async def async_set_native_value(self, value: float) -> None:
        """Set the interaction timeout."""
        await self.coordinator.async_set_energy_saving(
            interaction_timeout=int(round(value))
        )


class FaberPresenceTimeoutNumber(FaberEntity, NumberEntity):
    """Controls the presence detection timeout (1-24 hours)."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = NumberMode.BOX
    _attr_native_min_value = 1
    _attr_native_max_value = 24
    _attr_native_step = 1
    _attr_native_unit_of_measurement = UnitOfTime.HOURS
    _attr_translation_key = "presence_timeout"

    def __init__(self, coordinator: FaberCoordinator) -> None:
        """Initialize the number entity."""
        super().__init__(coordinator, "presence_timeout")

    @property
    def native_value(self) -> float | None:
        """Return the current presence timeout."""
        if self.coordinator.data.energy_saving is None:
            return None
        timeout = self.coordinator.data.energy_saving.presence_timeout
        return timeout if timeout > 0 else None

    async def async_set_native_value(self, value: float) -> None:
        """Set the presence timeout and enable presence detection."""
        await self.coordinator.async_set_energy_saving(
            presence_detection=True, presence_timeout=int(round(value))
        )


class FaberMoodIntensityNumber(FaberEntity, NumberEntity):
    """Controls the overall mood lighting intensity (0-100%)."""

    _attr_mode = NumberMode.SLIDER
    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_translation_key = "mood_intensity"

    def __init__(self, coordinator: FaberCoordinator) -> None:
        """Initialize the number entity."""
        super().__init__(coordinator, "mood_intensity")

    @property
    def native_value(self) -> float | None:
        """Return the current mood intensity."""
        if self.coordinator.data.effect is None:
            return None
        return self.coordinator.data.effect.mood_intensity

    async def async_set_native_value(self, value: float) -> None:
        """Set the mood intensity."""
        await self.coordinator.async_set_mood_intensity(int(round(value)))


class FaberAudioVolumeNumber(FaberEntity, NumberEntity):
    """Controls the crackling sound volume (Geluid, 0-100%)."""

    _attr_mode = NumberMode.SLIDER
    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_translation_key = "audio_volume"

    def __init__(self, coordinator: FaberCoordinator) -> None:
        """Initialize the number entity."""
        super().__init__(coordinator, "audio_volume")

    @property
    def native_value(self) -> float | None:
        """Return the current audio volume."""
        if self.coordinator.data.global_setting is None:
            return None
        return self.coordinator.data.global_setting.audio_volume

    async def async_set_native_value(self, value: float) -> None:
        """Set the audio volume."""
        await self.coordinator.async_set_audio_volume(int(round(value)))


class FaberFogHeightNumber(FaberEntity, NumberEntity):
    """Controls the fog height (Vlambeeld: Mist hoogte)."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = NumberMode.SLIDER
    _attr_native_min_value = 0
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_translation_key = "fog_height"

    def __init__(self, coordinator: FaberCoordinator) -> None:
        """Initialize the number entity."""
        super().__init__(coordinator, "fog_height")

    @property
    def native_value(self) -> float | None:
        """Return the current fog height."""
        if self.coordinator.data.fp_config is None:
            return None
        return self.coordinator.data.fp_config.fog_height

    async def async_set_native_value(self, value: float) -> None:
        """Set the fog height."""
        await self.coordinator.async_set_fp_setting("fog_height", int(round(value)))


class FaberFogBalanceNumber(FaberEntity, NumberEntity):
    """Controls the left/right fog balance (Vlambeeld: Mist balans)."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_mode = NumberMode.SLIDER
    _attr_native_min_value = -50
    _attr_native_max_value = 50
    _attr_native_step = 1
    _attr_translation_key = "fog_balance"

    def __init__(self, coordinator: FaberCoordinator) -> None:
        """Initialize the number entity."""
        super().__init__(coordinator, "fog_balance")

    @property
    def native_value(self) -> float | None:
        """Return the current fog balance."""
        return self.coordinator.data.fog_balance

    async def async_set_native_value(self, value: float) -> None:
        """Set the fog balance."""
        await self.coordinator.async_set_fog_balance(int(round(value)))
