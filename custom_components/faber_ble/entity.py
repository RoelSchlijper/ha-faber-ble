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
        data = coordinator.data
        model = (
            f"e-MatriX {data.beleving_config.model}"
            if data and data.beleving_config and data.beleving_config.model
            else None
        )
        sw_version = (
            f"{data.firmware:04X}"
            if data and data.firmware is not None
            else None
        )
        self._attr_device_info = DeviceInfo(
            connections={(CONNECTION_BLUETOOTH, coordinator.address)},
            identifiers={(DOMAIN, coordinator.address)},
            manufacturer="Faber",
            model=model,
            sw_version=sw_version,
            name=coordinator.config_entry.title,
        )
