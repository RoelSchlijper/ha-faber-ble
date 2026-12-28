"""Diagnostics support for the Faber fireplace integration."""

from __future__ import annotations

import re
from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant

from .const import CONF_APP_ID, CONF_CONTROL_SECRET
from .coordinator import FaberConfigEntry

TO_REDACT = {CONF_ADDRESS, CONF_APP_ID, CONF_CONTROL_SECRET, "unique_id"}
_MAC_RE = re.compile(r"(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}")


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
    last_success_time = getattr(coordinator, "last_update_success_time", None)
    client_info = dict(getattr(coordinator._client, "diagnostics_info", lambda: {})())
    if isinstance(scanner := client_info.get("scanner_name"), str):
        client_info["scanner_name"] = _MAC_RE.sub("**REDACTED**", scanner)
    return {
        "entry": async_redact_data(entry.as_dict(), TO_REDACT),
        "last_update_success": coordinator.last_update_success,
        "last_update_success_time": (
            last_success_time.isoformat() if last_success_time is not None else None
        ),
        "poll": {
            "count": getattr(coordinator, "_poll_count", None),
            "last_duration_seconds": getattr(
                coordinator, "_last_poll_duration_seconds", None
            ),
        },
        "client": client_info,
        "data": _serialize(asdict(data)) if data is not None else None,
    }
