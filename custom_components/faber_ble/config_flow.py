"""Config flow for the Faber fireplace."""

from __future__ import annotations

from collections.abc import Mapping
import json
import logging
from pathlib import Path
import secrets
from typing import Any

import voluptuous as vol

from homeassistant.components import bluetooth
from homeassistant.components.bluetooth import BluetoothServiceInfoBleak
from homeassistant.config_entries import (
    SOURCE_REAUTH,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_ADDRESS, CONF_SCAN_INTERVAL

from .client import FaberClient, FaberConnectionError, FaberNotPairedError
from .const import (
    CONF_APP_ID,
    CONF_CONTROL_SECRET,
    DEFAULT_NAME,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    LEGACY_STATE_FILE,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)

MANUFACTURER_ID = 30513


def _read_legacy_pairing(path: Path, address: str) -> tuple[str, str] | None:
    """Return (app id, control secret) from the test tool's file, if usable."""
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        app_id = state["app_id"]
        secret = state["fireplaces"][address]["control_secret"]
        if len(bytes.fromhex(app_id)) != 16 or len(bytes.fromhex(secret)) != 8:
            return None
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return app_id, secret


class FaberConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up a fireplace that is found over Bluetooth."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the flow."""
        self._address = ""
        self._name = DEFAULT_NAME
        self._app_id = secrets.token_hex(16)
        self._discovered: dict[str, str] = {}
        self._discovered_names: dict[str, str] = {}

    def _client(self, app_id: str, secret: str | None) -> FaberClient:
        return FaberClient(
            self._address,
            app_id,
            secret,
            lambda: bluetooth.async_ble_device_from_address(
                self.hass, self._address, connectable=True
            ),
        )

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """Handle a fireplace discovered by Home Assistant."""
        await self.async_set_unique_id(discovery_info.address)
        self._abort_if_unique_id_configured()
        self._address = discovery_info.address
        if (name := (getattr(discovery_info, "name", None) or "").strip()):
            self._name = name
        self.context["title_placeholders"] = {"name": self._name}
        return await self.async_step_confirm()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Let the user pick a fireplace."""
        if user_input is not None:
            self._address = user_input[CONF_ADDRESS]
            self._name = self._discovered_names.get(self._address, DEFAULT_NAME)
            await self.async_set_unique_id(self._address, raise_on_progress=False)
            self._abort_if_unique_id_configured()
            return await self.async_step_confirm()

        configured = self._async_current_ids(include_ignore=False)
        discovered = [
            info
            for info in bluetooth.async_discovered_service_info(self.hass, True)
            if MANUFACTURER_ID in info.manufacturer_data
            and info.address not in configured
        ]
        self._discovered_names = {
            info.address: (info.name or DEFAULT_NAME).strip() or DEFAULT_NAME
            for info in discovered
        }
        self._discovered = {
            info.address: f"{self._discovered_names[info.address]} ({info.address})"
            for info in discovered
        }
        if not self._discovered:
            return self.async_abort(reason="no_devices_found")
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {vol.Required(CONF_ADDRESS): vol.In(self._discovered)}
            ),
        )

    async def async_step_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm setup, reusing an existing pairing when there is one."""
        errors: dict[str, str] = {}
        if user_input is not None:
            pairing = await self.hass.async_add_executor_job(
                _read_legacy_pairing,
                Path(self.hass.config.path(LEGACY_STATE_FILE)),
                self._address.upper(),
            )
            if pairing is None:
                return await self.async_step_pair()
            client = self._client(*pairing)
            try:
                await client.async_get_data()
            except FaberNotPairedError:
                return await self.async_step_pair()
            except FaberConnectionError as err:
                _LOGGER.warning("Could not connect to the fireplace: %s", err)
                errors["base"] = "cannot_connect"
            else:
                return self._finish(*pairing)
            finally:
                await client.async_disconnect()

        self._set_confirm_only()
        return self.async_show_form(
            step_id="confirm",
            description_placeholders={"name": self._name},
            errors=errors,
        )

    async def async_step_pair(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pair with a fireplace that is in pairing mode."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                secret = await self._client(self._app_id, None).async_pair()
            except FaberNotPairedError:
                errors["base"] = "not_in_pairing_mode"
            except FaberConnectionError as err:
                _LOGGER.warning("Could not pair with the fireplace: %s", err)
                errors["base"] = "cannot_connect"
            else:
                return self._finish(self._app_id, secret)

        return self.async_show_form(
            step_id="pair",
            data_schema=vol.Schema({}),
            description_placeholders={"name": self._name},
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Pair again when the fireplace no longer recognises Home Assistant."""
        self._address = entry_data[CONF_ADDRESS]
        self._name = self._get_reauth_entry().title
        return await self.async_step_pair()

    def async_get_options_flow(self, config_entry: ConfigEntry) -> OptionsFlow:
        """Return the options flow for this integration."""
        return FaberOptionsFlow(config_entry)

    def _finish(self, app_id: str, secret: str) -> ConfigFlowResult:
        data = {
            CONF_ADDRESS: self._address,
            CONF_APP_ID: app_id,
            CONF_CONTROL_SECRET: secret,
        }
        if self.source == SOURCE_REAUTH:
            return self.async_update_reload_and_abort(
                self._get_reauth_entry(), data_updates=data
            )
        return self.async_create_entry(title=self._name, data=data)


class FaberOptionsFlow(OptionsFlow):
    """Options flow for the Faber fireplace integration."""

    def __init__(self, config_entry: ConfigEntry | None = None) -> None:
        """Initialize the options flow."""
        super().__init__()
        self._given_config_entry = config_entry

    @property
    def _current_entry(self) -> ConfigEntry | None:
        return getattr(self, "_config_entry", None) or self._given_config_entry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Let the user configure the poll interval."""
        if user_input is not None:
            return self.async_create_entry(
                title="",
                data={CONF_SCAN_INTERVAL: int(user_input[CONF_SCAN_INTERVAL])},
            )
        current = DEFAULT_SCAN_INTERVAL
        if (entry := self._current_entry) is not None:
            try:
                current = int(entry.options.get(CONF_SCAN_INTERVAL, current))
            except (TypeError, ValueError):
                current = DEFAULT_SCAN_INTERVAL
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_SCAN_INTERVAL, default=current): vol.All(
                        vol.Coerce(int),
                        vol.Range(min=MIN_SCAN_INTERVAL, max=MAX_SCAN_INTERVAL),
                    )
                }
            ),
        )
