"""Select entities for the Faber fireplace."""

from __future__ import annotations

from collections.abc import Callable

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import FaberConfigEntry, FaberCoordinator
from .entity import FaberEntity
from .protocol import (
    HEATER_LEVELS,
    MOOD_RGB_IDS,
    MOOD_THEME_NAMES,
    MOOD_YELLOW_IDS,
    PATTERN_IDS,
    PATTERN_NAMES,
    RC_HEAT_LEVELS,
    SELECTABLE_MODES,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FaberConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the select entities."""
    coordinator = entry.runtime_data
    added: set[str] = set()

    def _add(
        key: str, factory: Callable[[], SelectEntity], out: list[SelectEntity]
    ) -> None:
        if key not in added:
            added.add(key)
            out.append(factory())

    def _async_add_new_entities() -> None:
        data = coordinator.data
        entities: list[SelectEntity] = []
        _add("mode_select", lambda: FaberModeSelect(coordinator), entities)
        _add("heater", lambda: FaberHeaterSelect(coordinator), entities)
        # Gas flame patterns do not apply to electric models (e-MatriX 800/1050/1300).
        if not data.is_electric_model:
            _add("pattern", lambda: FaberPatternSelect(coordinator), entities)
        if data.effect is not None and data.effect.has_beleving_hardware:
            _add("mood_theme", lambda: FaberMoodThemeSelect(coordinator), entities)
        if data.fp_config is not None:
            _add(
                "remote_heat_level",
                lambda: FaberRemoteHeatSelect(coordinator),
                entities,
            )
        if entities:
            async_add_entities(entities)

    _async_add_new_entities()
    entry.async_on_unload(coordinator.async_add_listener(_async_add_new_entities))


class FaberModeSelect(FaberEntity, SelectEntity):
    """Selects the fireplace operating mode."""

    _attr_options = list(SELECTABLE_MODES)
    _attr_translation_key = "mode"

    def __init__(self, coordinator: FaberCoordinator) -> None:
        """Initialize the select entity."""
        super().__init__(coordinator, "mode_select")

    @property
    def current_option(self) -> str | None:
        """Return the current mode if it is a selectable option."""
        name = self.coordinator.data.control.mode_name
        return name if name in SELECTABLE_MODES else None

    async def async_select_option(self, option: str) -> None:
        """Change the fireplace operating mode."""
        await self.coordinator.async_set_mode(SELECTABLE_MODES[option])


class FaberHeaterSelect(FaberEntity, SelectEntity):
    """Selects the electric heater stage (Verwarming: uit/min/max)."""

    _attr_options = list(HEATER_LEVELS)
    _attr_translation_key = "heater"

    def __init__(self, coordinator: FaberCoordinator) -> None:
        """Initialize the select entity."""
        super().__init__(coordinator, "heater")

    @property
    def current_option(self) -> str | None:
        """Return the current heater stage."""
        return self.coordinator.data.control.heater_name

    async def async_select_option(self, option: str) -> None:
        """Change the heater stage."""
        await self.coordinator.async_set_heater(HEATER_LEVELS[option])


class FaberRemoteHeatSelect(FaberEntity, SelectEntity):
    """Selects the heating level the remote control switches on.

    Verwarmingsniveau afstandsbediening in the app.
    """

    _attr_entity_category = EntityCategory.CONFIG
    _attr_options = list(RC_HEAT_LEVELS)
    _attr_translation_key = "remote_heat_level"

    def __init__(self, coordinator: FaberCoordinator) -> None:
        """Initialize the select entity."""
        super().__init__(coordinator, "remote_heat_level")

    @property
    def current_option(self) -> str | None:
        """Return the current heating level of the remote control."""
        if self.coordinator.data.fp_config is None:
            return None
        return "high" if self.coordinator.data.fp_config.rc_heat_high else "low"

    async def async_select_option(self, option: str) -> None:
        """Change the heating level of the remote control."""
        await self.coordinator.async_set_rc_heat(RC_HEAT_LEVELS[option])


class FaberMoodThemeSelect(FaberEntity, SelectEntity):
    """Selects a preset mood theme (Sfeerthema)."""

    _attr_translation_key = "mood_theme"

    def __init__(self, coordinator: FaberCoordinator) -> None:
        """Initialize the select entity."""
        super().__init__(coordinator, "mood_theme")
        effect = coordinator.data.effect
        if effect is not None and (
            effect.strip1_connected
            or effect.strip2_connected
            or effect.strip3_connected
            or effect.strip4_connected
            or effect.fire_led_connected
        ):
            mood_ids = MOOD_RGB_IDS
        else:
            mood_ids = MOOD_YELLOW_IDS
        self._mood_ids = mood_ids
        self._attr_options = [
            MOOD_THEME_NAMES.get(mood_id, f"theme_{index + 1}")
            for index, mood_id in enumerate(mood_ids)
        ]

    @property
    def current_option(self) -> str | None:
        """Return the selected mood theme, if it is a preset."""
        effect = self.coordinator.data.effect
        if effect is None:
            return None
        try:
            index = self._mood_ids.index(effect.mood_id)
        except ValueError:
            return None
        return self._attr_options[index]

    async def async_select_option(self, option: str) -> None:
        """Activate the selected mood theme."""
        index = self._attr_options.index(option)
        await self.coordinator.async_set_mood_theme(self._mood_ids[index])


class FaberPatternSelect(FaberEntity, SelectEntity):
    """Selects the dynamic flame pattern."""

    _attr_options = list(PATTERN_NAMES.values())
    _attr_translation_key = "pattern"

    def __init__(self, coordinator: FaberCoordinator) -> None:
        """Initialize the select entity."""
        super().__init__(coordinator, "pattern")

    @property
    def current_option(self) -> str | None:
        """Return the current flame pattern."""
        return self.coordinator.data.control.pattern_name

    async def async_select_option(self, option: str) -> None:
        """Change the flame pattern."""
        await self.coordinator.async_set_pattern(PATTERN_IDS[option])
