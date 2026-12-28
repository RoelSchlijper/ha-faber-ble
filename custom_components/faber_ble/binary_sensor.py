"""Binary sensors for the Faber fireplace."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import FaberConfigEntry, FaberCoordinator
from .entity import FaberEntity
from .protocol import FaberData


@dataclass(frozen=True, kw_only=True)
class FaberBinarySensorDescription(BinarySensorEntityDescription):
    """Describes a Faber binary sensor."""

    value_fn: Callable[[FaberData], bool | None]
    requires_flame_status: bool = False


BINARY_SENSORS: tuple[FaberBinarySensorDescription, ...] = (
    FaberBinarySensorDescription(
        key="flame",
        translation_key="flame",
        device_class=BinarySensorDeviceClass.HEAT,
        requires_flame_status=True,
        value_fn=lambda data: (
            data.flame_status.flame if data.flame_status is not None else None
        ),
    ),
    FaberBinarySensorDescription(
        key="control_disabled",
        translation_key="control_disabled",
        device_class=BinarySensorDeviceClass.LOCK,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.control.control_disabled,
    ),
    FaberBinarySensorDescription(
        key="warning",
        translation_key="warning",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        requires_flame_status=True,
        value_fn=lambda data: (
            data.flame_status.warning if data.flame_status is not None else None
        ),
    ),
    FaberBinarySensorDescription(
        key="no_start_warning",
        translation_key="no_start_warning",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        requires_flame_status=True,
        value_fn=lambda data: (
            data.flame_status.no_start_warning
            if data.flame_status is not None
            else None
        ),
    ),
    FaberBinarySensorDescription(
        key="error",
        translation_key="error",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        requires_flame_status=True,
        value_fn=lambda data: (
            data.flame_status.error if data.flame_status is not None else None
        ),
    ),
    FaberBinarySensorDescription(
        key="maintenance_expired",
        translation_key="maintenance_expired",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        requires_flame_status=True,
        value_fn=lambda data: (
            data.flame_status.maintenance_expired
            if data.flame_status is not None
            else None
        ),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FaberConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the binary sensors."""
    coordinator = entry.runtime_data
    added: set[str] = set()

    def _async_add_new_entities() -> None:
        has_flame_status = coordinator.data.flame_status is not None
        new_entities = [
            FaberBinarySensor(coordinator, description)
            for description in BINARY_SENSORS
            if description.key not in added
            and (not description.requires_flame_status or has_flame_status)
        ]
        if new_entities:
            added.update(entity.entity_description.key for entity in new_entities)
            async_add_entities(new_entities)

    _async_add_new_entities()
    entry.async_on_unload(coordinator.async_add_listener(_async_add_new_entities))


class FaberBinarySensor(FaberEntity, BinarySensorEntity):
    """A binary sensor for the Faber fireplace."""

    entity_description: FaberBinarySensorDescription

    def __init__(
        self,
        coordinator: FaberCoordinator,
        description: FaberBinarySensorDescription,
    ) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        """Return the binary sensor state."""
        return self.entity_description.value_fn(self.coordinator.data)
