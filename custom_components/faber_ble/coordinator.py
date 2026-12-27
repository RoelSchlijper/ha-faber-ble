"""Update coordinator for the Faber fireplace."""

from __future__ import annotations

import logging

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .client import FaberClient, FaberError, FaberNotPairedError
from .const import CONF_APP_ID, CONF_CONTROL_SECRET, DOMAIN, UPDATE_INTERVAL
from .protocol import MODE_MANUAL, MODE_RESET, MODE_THERMOSTAT, FaberData

_LOGGER = logging.getLogger(__name__)

type FaberConfigEntry = ConfigEntry[FaberCoordinator]


class FaberCoordinator(DataUpdateCoordinator[FaberData]):
    """Polls the fireplace and sends commands to it."""

    config_entry: FaberConfigEntry

    def __init__(self, hass: HomeAssistant, entry: FaberConfigEntry) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
        )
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
        )

    async def async_shutdown(self) -> None:
        """Stop polling and release the Bluetooth connection."""
        await super().async_shutdown()
        await self._client.async_disconnect()

    async def _async_update_data(self) -> FaberData:
        try:
            return await self._client.async_get_data()
        except FaberNotPairedError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except FaberError as err:
            raise UpdateFailed(f"Error reading the fireplace: {err}") from err

    async def async_set_power(self, on: bool) -> None:
        """Switch the fireplace on or off."""
        try:
            data = await self._client.async_set_power(on)
        except FaberError as err:
            raise HomeAssistantError(f"Error switching the fireplace: {err}") from err
        self.async_set_updated_data(data)

    async def async_set_mode(self, mode: int) -> None:
        """Set the fireplace operating mode."""
        try:
            data = await self._client.async_update_control(mode=mode)
        except FaberError as err:
            raise HomeAssistantError(f"Error setting fireplace mode: {err}") from err
        self.async_set_updated_data(data)

    async def async_set_volume(self, volume: int) -> None:
        """Set the flame volume (0-100%) in manual mode."""
        try:
            data = await self._client.async_update_control(
                mode=MODE_MANUAL, volume=volume
            )
        except FaberError as err:
            raise HomeAssistantError(f"Error setting flame volume: {err}") from err
        self.async_set_updated_data(data)

    async def async_set_pattern(self, pattern_id: int) -> None:
        """Set the flame pattern."""
        try:
            data = await self._client.async_update_control(pattern_id=pattern_id)
        except FaberError as err:
            raise HomeAssistantError(f"Error setting flame pattern: {err}") from err
        self.async_set_updated_data(data)

    async def async_set_thermostat(
        self,
        *,
        setpoint: float | None = None,
        program_enabled: bool | None = None,
    ) -> None:
        """Set thermostat target temperature and/or clock program."""
        try:
            data = await self._client.async_update_control(
                mode=MODE_THERMOSTAT,
                thermostat_setpoint=setpoint,
                thermostat_program_enabled=program_enabled,
            )
        except FaberError as err:
            raise HomeAssistantError(f"Error setting thermostat: {err}") from err
        self.async_set_updated_data(data)

    async def async_reset(self) -> None:
        """Send a controller reset command."""
        try:
            data = await self._client.async_update_control(mode=MODE_RESET)
        except FaberError as err:
            raise HomeAssistantError(f"Error resetting the fireplace: {err}") from err
        self.async_set_updated_data(data)

    async def async_set_energy_saving(self, **kwargs: object) -> None:
        """Update energy saving settings."""
        try:
            data = await self._client.async_update_energy_saving(**kwargs)
        except FaberError as err:
            raise HomeAssistantError(
                f"Error updating energy saving settings: {err}"
            ) from err
        self.async_set_updated_data(data)

    async def async_set_heater(self, level: int) -> None:
        """Set the electric heater stage (0=uit, 1=min, 2=max)."""
        try:
            data = await self._client.async_set_heater(level)
        except FaberError as err:
            raise HomeAssistantError(f"Error setting heater: {err}") from err
        self.async_set_updated_data(data)

    async def async_set_mood_theme(self, mood_id: int) -> None:
        """Activate a preset mood theme (Sfeerthema)."""
        try:
            data = await self._client.async_update_effect(
                mood_id=mood_id, enabled=True
            )
        except FaberError as err:
            raise HomeAssistantError(f"Error setting mood theme: {err}") from err
        self.async_set_updated_data(data)

    async def async_set_mood_enabled(self, enabled: bool) -> None:
        """Switch mood lighting on or off."""
        try:
            data = await self._client.async_update_effect(enabled=enabled)
        except FaberError as err:
            raise HomeAssistantError(f"Error switching mood lighting: {err}") from err
        self.async_set_updated_data(data)

    async def async_set_mood_intensity(self, intensity: int) -> None:
        """Set the mood lighting intensity (0-100%)."""
        try:
            data = await self._client.async_update_effect(mood_intensity=intensity)
        except FaberError as err:
            raise HomeAssistantError(f"Error setting mood intensity: {err}") from err
        self.async_set_updated_data(data)

    async def async_set_audio_volume(self, volume: int) -> None:
        """Set the crackling sound volume (Geluid, 0-100%)."""
        try:
            data = await self._client.async_update_global_setting(
                "audio_volume", volume
            )
        except FaberError as err:
            raise HomeAssistantError(f"Error setting audio volume: {err}") from err
        self.async_set_updated_data(data)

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
        self.async_set_updated_data(data)

    async def async_set_fp_setting(self, name: str, value: int) -> None:
        """Change one of the electric fireplace settings."""
        try:
            data = await self._client.async_set_fp_setting(name, value)
        except FaberError as err:
            raise HomeAssistantError(f"Error setting fireplace option: {err}") from err
        self.async_set_updated_data(data)

    async def async_set_fog_balance(self, value: int) -> None:
        """Set the fog balance (-50..50)."""
        try:
            data = await self._client.async_set_fog_balance(value)
        except FaberError as err:
            raise HomeAssistantError(f"Error setting fog balance: {err}") from err
        self.async_set_updated_data(data)

    async def async_set_rc_heat(self, level: int) -> None:
        """Set the heating level used by the remote control."""
        try:
            data = await self._client.async_set_rc_heat(level)
        except FaberError as err:
            raise HomeAssistantError(f"Error setting remote control heating level: {err}") from err
        self.async_set_updated_data(data)

    async def async_set_global_setting(self, field: str, value: int) -> None:
        """Set one of the mood lighting intensities (0-100)."""
        try:
            data = await self._client.async_update_global_setting(field, value)
        except FaberError as err:
            raise HomeAssistantError(f"Error setting intensity: {err}") from err
        self.async_set_updated_data(data)

    async def async_set_room_limit(self, **kwargs: object) -> None:
        """Update the maximum room temperature."""
        try:
            data = await self._client.async_update_room_limit(**kwargs)
        except FaberError as err:
            raise HomeAssistantError(f"Error setting maximum room temperature: {err}") from err
        self.async_set_updated_data(data)

    async def async_set_calibration(self, **kwargs: object) -> None:
        """Update the room sensor offsets."""
        try:
            data = await self._client.async_update_calibration(**kwargs)
        except FaberError as err:
            raise HomeAssistantError(f"Error setting sensor offset: {err}") from err
        self.async_set_updated_data(data)

    async def async_set_thermostat_allowed(self, allowed: bool) -> None:
        """Release or block thermostat mode."""
        try:
            data = await self._client.async_set_thermostat_allowed(allowed)
        except FaberError as err:
            raise HomeAssistantError(f"Error setting thermostat permission: {err}") from err
        self.async_set_updated_data(data)

    async def async_set_schedule_allowed(self, allowed: bool) -> None:
        """Release or block the weekly schedule."""
        try:
            data = await self._client.async_set_schedule_allowed(allowed)
        except FaberError as err:
            raise HomeAssistantError(f"Error setting schedule permission: {err}") from err
        self.async_set_updated_data(data)

    async def async_set_schedule_day(self, day: int, points: bytes) -> None:
        """Replace the schedule of one day."""
        try:
            data = await self._client.async_set_schedule_day(day, points)
        except FaberError as err:
            raise HomeAssistantError(f"Error setting schedule: {err}") from err
        self.async_set_updated_data(data)

    async def async_sync_clock(self) -> None:
        """Set the fireplace clock to the local time."""
        try:
            data = await self._client.async_set_clock(dt_util.now())
        except FaberError as err:
            raise HomeAssistantError(f"Error setting clock: {err}") from err
        self.async_set_updated_data(data)

    async def async_set_ember_bed_follow(self, enabled: bool) -> None:
        """Set whether the ember bed glow follows the flame."""
        try:
            data = await self._client.async_update_effect(auto_start=enabled)
        except FaberError as err:
            raise HomeAssistantError(f"Error setting ember bed: {err}") from err
        self.async_set_updated_data(data)
