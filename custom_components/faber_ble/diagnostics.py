"""Diagnostics support for the Faber fireplace integration."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant

from .const import CONF_APP_ID, CONF_CONTROL_SECRET
from .coordinator import FaberConfigEntry

TO_REDACT = {CONF_ADDRESS, CONF_APP_ID, CONF_CONTROL_SECRET}


def _serialize(value: Any) -> Any:
    """Convert bytes/dates in dataclass snapshots to JSON-friendly values."""
    if isinstance(value, bytes):
        return value.hex(" ")
    if isinstance(value, dict):
        return {key: _serialize(val) for key, val in value.items()}
    if isinstance(value, (list, tuple)):
        return [_serialize(item) for item in value]
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: FaberConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    coordinator = entry.runtime_data
    data = coordinator.data
    return {
        "entry": async_redact_data(entry.as_dict(), TO_REDACT),
        "last_update_success": coordinator.last_update_success,
        "data": _serialize(asdict(data)) if data is not None else None,
    }
