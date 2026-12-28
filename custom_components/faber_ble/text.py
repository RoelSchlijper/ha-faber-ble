"""Weekly thermostat schedule of the Faber fireplace."""

from __future__ import annotations

from homeassistant.components.text import TextEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import FaberConfigEntry, FaberCoordinator
from .entity import FaberEntity
from .protocol import WEEKDAYS, parse_schedule_day


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FaberConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up one text entity for each day of the schedule."""
    coordinator = entry.runtime_data
    added = False

    def _async_add_new_entities() -> None:
        nonlocal added
        if added or coordinator.data.schedule is None:
            return
        added = True
        async_add_entities(FaberScheduleText(coordinator, day) for day in range(7))

    _async_add_new_entities()
    entry.async_on_unload(coordinator.async_add_listener(_async_add_new_entities))


class FaberScheduleText(FaberEntity, TextEntity):
    """The four times and temperatures of one day.

    For example: 07:00 20.5, 09:00 17, 17:00 21, 23:00 15
    """

    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_max = 100

    def __init__(self, coordinator: FaberCoordinator, day: int) -> None:
        """Initialize the text entity."""
        super().__init__(coordinator, f"schedule_{WEEKDAYS[day]}")
        self._day = day
        self._attr_translation_key = f"schedule_{WEEKDAYS[day]}"

    @property
    def native_value(self) -> str | None:
        """Return the schedule of this day."""
        if self.coordinator.data.schedule is None:
            return None
        return self.coordinator.data.schedule.day(self._day)

    async def async_set_value(self, value: str) -> None:
        """Replace the schedule of this day."""
        try:
            points = parse_schedule_day(value)
        except ValueError as err:
            raise ServiceValidationError(
                f"Invalid schedule: {err}. "
                "Example: 07:00 20.5, 09:00 17, 17:00 21, 23:00 15"
            ) from err
        await self.coordinator.async_set_schedule_day(self._day, points)
