"""Mood lighting zones (Personaliseren) for the Faber fireplace."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_RGB_COLOR,
    ColorMode,
    LightEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .coordinator import FaberConfigEntry, FaberCoordinator
from .entity import FaberEntity
from .protocol import CUSTOM_MOOD_FLAGS

BLACK = (0, 0, 0)


@dataclass(frozen=True, kw_only=True)
class FaberZoneLightDescription:
    """Describes a mood lighting zone."""

    zone: str
    translation_key: str
    connected_attr: str
    intensity_field: str | None
    default_rgb: tuple[int, int, int]


ZONES: tuple[FaberZoneLightDescription, ...] = (
    FaberZoneLightDescription(
        zone="bottom",
        translation_key="bottom_light",
        connected_attr="strip1_connected",
        intensity_field="strip1",
        default_rgb=(255, 90, 0),
    ),
    FaberZoneLightDescription(
        zone="top",
        translation_key="top_light",
        connected_attr="strip2_connected",
        intensity_field="strip2",
        default_rgb=(255, 200, 40),
    ),
    FaberZoneLightDescription(
        zone="ground",
        translation_key="ground_light",
        connected_attr="strip3_connected",
        intensity_field="strip3",
        default_rgb=(255, 170, 60),
    ),
    FaberZoneLightDescription(
        zone="aux",
        translation_key="aux_light",
        connected_attr="strip4_connected",
        intensity_field="strip4",
        default_rgb=(255, 160, 40),
    ),
    FaberZoneLightDescription(
        zone="flame",
        translation_key="flame_light",
        connected_attr="fire_led_connected",
        intensity_field=None,
        default_rgb=(255, 120, 0),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FaberConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the mood lighting zone lights."""
    coordinator = entry.runtime_data
    added: set[str] = set()

    def _async_add_new_entities() -> None:
        effect = coordinator.data.effect
        if effect is None:
            return
        new_entities = [
            FaberZoneLight(coordinator, description)
            for description in ZONES
            if description.zone not in added
            and getattr(effect, description.connected_attr)
        ]
        if new_entities:
            added.update(entity._description.zone for entity in new_entities)
            async_add_entities(new_entities)

    _async_add_new_entities()
    entry.async_on_unload(coordinator.async_add_listener(_async_add_new_entities))


class FaberZoneLight(FaberEntity, RestoreEntity, LightEntity):
    """One mood lighting zone (bottom/top/ground/aux/flame)."""

    _attr_color_mode = ColorMode.RGB
    _attr_supported_color_modes = {ColorMode.RGB}

    def __init__(
        self, coordinator: FaberCoordinator, description: FaberZoneLightDescription
    ) -> None:
        """Initialize the zone light."""
        super().__init__(coordinator, f"{description.zone}_light")
        self._description = description
        self._attr_translation_key = description.translation_key
        self._rgb: tuple[int, int, int] = description.default_rgb
        coordinator.zone_colors.setdefault(description.zone, self._rgb)

    async def async_added_to_hass(self) -> None:
        """Restore the last color used from the previous run."""
        await super().async_added_to_hass()
        last_state = await self.async_get_last_state()
        if last_state is None:
            return
        rgb = last_state.attributes.get(ATTR_RGB_COLOR)
        if rgb is not None:
            try:
                self._rgb = (int(rgb[0]), int(rgb[1]), int(rgb[2]))
                self.coordinator.zone_colors[self._description.zone] = self._rgb
            except (TypeError, ValueError, IndexError):
                pass

    def _intensity_pct(self) -> int | None:
        """Return the zone intensity (0-100%) from the global settings."""
        field = self._description.intensity_field
        if field is None or self.coordinator.data.global_setting is None:
            return None
        return getattr(self.coordinator.data.global_setting, field)

    @property
    def is_on(self) -> bool | None:
        """Return True when this zone is lit."""
        effect = self.coordinator.data.effect
        if effect is None or not effect.mood_enabled:
            return False
        intensity = self._intensity_pct()
        if intensity is not None:
            return intensity > 0
        custom_mood = effect.mood_id & CUSTOM_MOOD_FLAGS == CUSTOM_MOOD_FLAGS
        color = self.coordinator.zone_colors.get(self._description.zone)
        return not (custom_mood and color == BLACK)

    @property
    def brightness(self) -> int | None:
        """Return the zone brightness (0-255)."""
        intensity = self._intensity_pct()
        if intensity is None:
            return None
        return round(intensity / 100 * 255)

    @property
    def rgb_color(self) -> tuple[int, int, int]:
        """Return the last color sent to this zone."""
        return self._rgb

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn the zone on with the requested color/brightness."""
        rgb_value = kwargs.get(ATTR_RGB_COLOR)
        if rgb_value is not None:
            self._rgb = (int(rgb_value[0]), int(rgb_value[1]), int(rgb_value[2]))
        brightness_pct: int | None = None
        if self._description.intensity_field is not None:
            if (brightness := kwargs.get(ATTR_BRIGHTNESS)) is not None:
                brightness_pct = max(1, round(brightness / 255 * 100))
            else:
                brightness_pct = self._intensity_pct() or 100
        # Sending a color replaces the active theme, so only do that on request.
        # The flame LED has no intensity of its own and always needs its color.
        send_color = rgb_value is not None or self._description.intensity_field is None
        await self.coordinator.async_set_zone_light(
            self._description.zone,
            rgb=self._rgb if send_color else None,
            brightness_pct=brightness_pct,
        )

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn the zone off (intensity 0, or black for the flame LED)."""
        if self._description.intensity_field is not None:
            await self.coordinator.async_set_zone_light(
                self._description.zone, brightness_pct=0
            )
        else:
            await self.coordinator.async_set_zone_light(
                self._description.zone, rgb=BLACK
            )
