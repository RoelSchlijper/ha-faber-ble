"""Buttons for the Faber fireplace."""

from __future__ import annotations

from homeassistant.components.button import ButtonDeviceClass, ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import FaberConfigEntry, FaberCoordinator
from .entity import FaberEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FaberConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the buttons."""
    coordinator = entry.runtime_data
    async_add_entities(
        [FaberResetButton(coordinator), FaberSyncClockButton(coordinator)]
    )


class FaberResetButton(FaberEntity, ButtonEntity):
    """Sends a reset command to clear fireplace lockouts or errors."""

    _attr_device_class = ButtonDeviceClass.RESTART
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "reset"

    def __init__(self, coordinator: FaberCoordinator) -> None:
        """Initialize the button."""
        super().__init__(coordinator, "reset")

    async def async_press(self) -> None:
        """Send the reset command."""
        await self.coordinator.async_reset()


class FaberSyncClockButton(FaberEntity, ButtonEntity):
    """Sets the fireplace clock, which the weekly schedule runs on."""

    _attr_entity_category = EntityCategory.CONFIG
    _attr_translation_key = "sync_clock"

    def __init__(self, coordinator: FaberCoordinator) -> None:
        """Initialize the button."""
        super().__init__(coordinator, "sync_clock")

    async def async_press(self) -> None:
        """Set the clock to the local time."""
        await self.coordinator.async_sync_clock()
