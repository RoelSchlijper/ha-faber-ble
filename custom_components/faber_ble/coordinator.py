"""Update coordinator for the Faber fireplace."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import timedelta
import logging
import time

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS, CONF_SCAN_INTERVAL
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .client import FaberClient, FaberError, FaberNotPairedError
from .const import (
    CONF_APP_ID,
    CONF_CONTROL_SECRET,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    FAST_POLL_FIELDS,
    FULL_POLL_EVERY,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)
from .protocol import MODE_MANUAL, MODE_RESET, MODE_THERMOSTAT, FaberData

_LOGGER = logging.getLogger(__name__)

type FaberConfigEntry = ConfigEntry[FaberCoordinator]


class FaberCoordinator(DataUpdateCoordinator[FaberData]):
    """Polls the fireplace and sends commands to it."""

    config_entry: FaberConfigEntry

    def __init__(self, hass: HomeAssistant, entry: FaberConfigEntry) -> None:
        """Initialize the coordinator."""
        try:
            scan_interval = int(entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL))
        except (TypeError, ValueError):
            scan_interval = DEFAULT_SCAN_INTERVAL
        scan_interval = min(MAX_SCAN_INTERVAL, max(MIN_SCAN_INTERVAL, scan_interval))
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(seconds=scan_interval),
        )
        self._poll_count = 0
        self._last_poll_duration_seconds: float | None = None
        self.address: str = entry.data[CONF_ADDRESS]
        # The fireplace cannot report zone colors, so remember what was sent.
        self.zone_colors: dict[str, tuple[int, int, int]] = {}
        self._client = FaberClient(
            self.address,
            entry.data[CONF_APP_ID],
            entry.data[CONF_CONTROL_SECRET],
            lambda: bluetooth.async_ble_device_from_address(
                hass, self.address, connectable=True
            ),
            on_data=self._async_apply,
        )
        self._bluetooth_unavailable = False
        self._unregister_bluetooth_callback = self._async_register_bluetooth_callback()

    def _async_register_bluetooth_callback(self) -> Callable[[], None] | None:
        """Refresh promptly when the fireplace becomes available again."""
        register = getattr(bluetooth, "async_register_callback", None)
        if register is None:
            return None

        def _callback(_service_info: object, change: object) -> None:
            self._async_on_bluetooth_change(change)

        try:
            return register(
                self.hass, _callback, {"address": self.address, "connectable": True}
            )
        except Exception as err:  # noqa: BLE001 - polling remains the fallback
            _LOGGER.debug("Could not register Bluetooth availability callback: %s", err)
            return None

    def _async_on_bluetooth_change(self, change: object) -> None:
        name = getattr(change, "name", str(change)).upper().rsplit(".", 1)[-1]
        if name == "UNAVAILABLE":
            self._bluetooth_unavailable = True
            return
        if name != "AVAILABLE":
            return
        if not self._bluetooth_unavailable and self.last_update_success:
            return
        self._bluetooth_unavailable = False
        _LOGGER.debug("Fireplace is available again; refreshing")
        self.hass.async_create_task(self.async_request_refresh())

    def _sync_timing_issue(self) -> None:
        """Create or clear the unsafe-connection-timing repair issue."""
        applied = getattr(self._client, "_slow_timing_applied", None)
        try:
            if applied is True:
                ir.async_delete_issue(
                    self.hass, DOMAIN, "unsafe_connection_timing"
                )
            elif applied is False:
                ir.async_create_issue(
                    self.hass,
                    DOMAIN,
                    "unsafe_connection_timing",
                    is_fixable=False,
                    severity=ir.IssueSeverity.WARNING,
                    translation_key="unsafe_connection_timing",
                    translation_placeholders={
                        "scanner": getattr(self._client, "_scanner_name", None)
                        or "unknown"
                    },
                )
        except Exception as err:  # noqa: BLE001 - repairs are best-effort
            _LOGGER.debug("Could not sync connection timing issue: %s", err)

    async def async_shutdown(self) -> None:
        """Stop polling and release the Bluetooth connection."""
        if self._unregister_bluetooth_callback is not None:
            self._unregister_bluetooth_callback()
            self._unregister_bluetooth_callback = None
        try:
            ir.async_delete_issue(self.hass, DOMAIN, "unsafe_connection_timing")
        except Exception:  # noqa: BLE001 - best-effort cleanup
            pass
        await super().async_shutdown()
        await self._client.async_disconnect()

    async def _async_update_data(self) -> FaberData:
        self._poll_count += 1
        started = time.monotonic()
        try:
            if self.data is None or self._poll_count % FULL_POLL_EVERY == 0:
                data = await self._client.async_get_data()
            else:
                data = await self._client.async_refresh_fields(*FAST_POLL_FIELDS)
            self._sync_timing_issue()
            return data
        except FaberNotPairedError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except FaberError as err:
            raise UpdateFailed(f"Error reading the fireplace: {err}") from err
        finally:
            self._last_poll_duration_seconds = time.monotonic() - started

    def _async_apply(self, data: FaberData) -> None:
        """Publish the state after a command without postponing the next poll.

        Commands only refresh what they change. async_set_updated_data would
        restart the poll timer, so frequent commands could delay the full read.
        """
        self.data = data
        self.last_update_success = True
        self.last_update_success_time = dt_util.utcnow()
        self.async_update_listeners()

    async def _async_command(
        self, action: Awaitable[FaberData], error_prefix: str
    ) -> None:
        """Run a client command, wrap errors, and push the resulting state."""
        try:
            data = await action
        except FaberError as err:
            raise HomeAssistantError(f"{error_prefix}: {err}") from err
        self._async_apply(data)

    async def async_set_power(self, on: bool) -> None:
        """Switch the fireplace on or off."""
        await self._async_command(
            self._client.async_set_power(on), "Error switching the fireplace"
        )

    async def async_set_mode(self, mode: int) -> None:
        """Set the fireplace operating mode."""
        await self._async_command(
            self._client.async_update_control(mode=mode),
            "Error setting fireplace mode",
        )

    async def async_set_volume(self, volume: int) -> None:
        """Set the flame volume (0-100%) in manual mode."""
        await self._async_command(
            self._client.async_update_control(
                mode=MODE_MANUAL, volume=volume, require_on=True
            ),
            "Error setting flame volume",
        )

    async def async_set_pattern(self, pattern_id: int) -> None:
        """Set the flame pattern."""
        await self._async_command(
            self._client.async_update_control(pattern_id=pattern_id),
            "Error setting flame pattern",
        )

    async def async_set_thermostat(
        self,
        *,
        setpoint: float | None = None,
        program_enabled: bool | None = None,
    ) -> None:
        """Set thermostat target temperature and/or clock program."""
        await self._async_command(
            self._client.async_update_control(
                mode=MODE_THERMOSTAT,
                thermostat_setpoint=setpoint,
                thermostat_program_enabled=program_enabled,
                require_on=setpoint is not None or program_enabled is not None,
            ),
            "Error setting thermostat",
        )

    async def async_reset(self) -> None:
        """Send a controller reset command."""
        await self._async_command(
            self._client.async_update_control(mode=MODE_RESET),
            "Error resetting the fireplace",
        )

    async def async_set_energy_saving(self, **kwargs: object) -> None:
        """Update energy saving settings."""
        await self._async_command(
            self._client.async_update_energy_saving(**kwargs),
            "Error updating energy saving settings",
        )

    async def async_set_heater(self, level: int) -> None:
        """Set the electric heater stage (0=uit, 1=min, 2=max)."""
        await self._async_command(
            self._client.async_set_heater(level), "Error setting heater"
        )

    async def async_set_mood_theme(self, mood_id: int) -> None:
        """Activate a preset mood theme (Sfeerthema)."""
        await self._async_command(
            self._client.async_update_effect(mood_id=mood_id, enabled=True),
            "Error setting mood theme",
        )

    async def async_set_mood_enabled(self, enabled: bool) -> None:
        """Switch mood lighting on or off."""
        await self._async_command(
            self._client.async_update_effect(enabled=enabled),
            "Error switching mood lighting",
        )

    async def async_set_mood_intensity(self, intensity: int) -> None:
        """Set the mood lighting intensity (0-100%)."""
        await self._async_command(
            self._client.async_update_effect(mood_intensity=intensity),
            "Error setting mood intensity",
        )

    async def async_set_audio_volume(self, volume: int) -> None:
        """Set the crackling sound volume (Geluid, 0-100%)."""
        await self._async_command(
            self._client.async_update_global_setting("audio_volume", volume),
            "Error setting audio volume",
        )

    async def async_set_zone_light(
        self,
        zone: str,
        *,
        rgb: tuple[int, int, int] | None = None,
        brightness_pct: int | None = None,
    ) -> None:
        """Set a mood lighting zone color/intensity (Personaliseren)."""
        colors = None if rgb is None else {**self.zone_colors, zone: rgb}
        try:
            data = await self._client.async_set_zone_light(
                zone, colors=colors, brightness_pct=brightness_pct
            )
        except FaberError as err:
            raise HomeAssistantError(f"Error setting zone light: {err}") from err
        if colors is not None:
            self.zone_colors = colors
        self._async_apply(data)

    async def async_set_fp_setting(self, name: str, value: int) -> None:
        """Change one of the electric fireplace settings."""
        await self._async_command(
            self._client.async_set_fp_setting(name, value),
            "Error setting fireplace option",
        )

    async def async_set_fog_balance(self, value: int) -> None:
        """Set the fog balance (-50..50)."""
        await self._async_command(
            self._client.async_set_fog_balance(value), "Error setting fog balance"
        )

    async def async_set_rc_heat(self, level: int) -> None:
        """Set the heating level used by the remote control."""
        await self._async_command(
            self._client.async_set_rc_heat(level),
            "Error setting remote control heating level",
        )

    async def async_set_global_setting(self, field: str, value: int) -> None:
        """Set one of the mood lighting intensities (0-100)."""
        await self._async_command(
            self._client.async_update_global_setting(field, value),
            "Error setting intensity",
        )

    async def async_set_room_limit(self, **kwargs: object) -> None:
        """Update the maximum room temperature."""
        await self._async_command(
            self._client.async_update_room_limit(**kwargs),
            "Error setting maximum room temperature",
        )

    async def async_set_calibration(self, **kwargs: object) -> None:
        """Update the room sensor offsets."""
        await self._async_command(
            self._client.async_update_calibration(**kwargs),
            "Error setting sensor offset",
        )

    async def async_set_thermostat_allowed(self, allowed: bool) -> None:
        """Release or block thermostat mode."""
        await self._async_command(
            self._client.async_set_thermostat_allowed(allowed),
            "Error setting thermostat permission",
        )

    async def async_set_schedule_allowed(self, allowed: bool) -> None:
        """Release or block the weekly schedule."""
        await self._async_command(
            self._client.async_set_schedule_allowed(allowed),
            "Error setting schedule permission",
        )

    async def async_set_schedule_day(self, day: int, points: bytes) -> None:
        """Replace the schedule of one day."""
        await self._async_command(
            self._client.async_set_schedule_day(day, points),
            "Error setting schedule",
        )

    async def async_sync_clock(self) -> None:
        """Set the fireplace clock to the local time."""
        await self._async_command(
            self._client.async_set_clock(dt_util.now()), "Error setting clock"
        )

    async def async_set_ember_bed_follow(self, enabled: bool) -> None:
        """Set whether the ember bed glow follows the flame."""
        await self._async_command(
            self._client.async_update_effect(auto_start=enabled),
            "Error setting ember bed",
        )
