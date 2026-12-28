"""Faber e-MatriX fireplace over Bluetooth."""

from __future__ import annotations

from homeassistant.const import CONF_ADDRESS, EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import Event, HomeAssistant

from .const import DEFAULT_NAME
from .coordinator import FaberConfigEntry, FaberCoordinator

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.CLIMATE,
    Platform.LIGHT,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
    Platform.TEXT,
]


async def async_setup_entry(hass: HomeAssistant, entry: FaberConfigEntry) -> bool:
    """Set up a fireplace from a config entry."""
    # Version 0.1.0 could use the Bluetooth address as the title.
    if entry.title == entry.data[CONF_ADDRESS]:
        hass.config_entries.async_update_entry(entry, title=DEFAULT_NAME)
    coordinator = FaberCoordinator(hass, entry)

    async def _async_reload(
        _hass: HomeAssistant, updated_entry: FaberConfigEntry
    ) -> None:
        await hass.config_entries.async_reload(updated_entry.entry_id)

    entry.async_on_unload(entry.add_update_listener(_async_reload))

    async def _async_stop(_event: Event) -> None:
        await coordinator.async_shutdown()

    entry.async_on_unload(
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _async_stop)
    )
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: FaberConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
