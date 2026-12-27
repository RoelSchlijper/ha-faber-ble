"""Base entity for the Faber fireplace."""

from __future__ import annotations

from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import FaberCoordinator


class FaberEntity(CoordinatorEntity[FaberCoordinator]):
    """An entity that belongs to the fireplace device."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: FaberCoordinator, key: str) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.address}_{key}"
        self._attr_device_info = DeviceInfo(
            connections={(CONNECTION_BLUETOOTH, coordinator.address)},
            identifiers={(DOMAIN, coordinator.address)},
            manufacturer="Faber",
            name=coordinator.config_entry.title,
        )
