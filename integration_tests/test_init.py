"""Integration tests for setting up the Faber BLE entry in Home Assistant."""

from unittest.mock import patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_ADDRESS, CONF_SCAN_INTERVAL
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.faber_ble.const import (
    CONF_APP_ID,
    CONF_CONTROL_SECRET,
    DOMAIN,
)
from custom_components.faber_ble.protocol import FaberData, parse_control


class FakeClient:
    """Stand-in for FaberClient that returns a fixed off state."""

    def __init__(self, *_args, **_kwargs) -> None:
        self.data = FaberData(control=parse_control(bytes(22)))

    async def async_get_data(self) -> FaberData:
        return self.data

    async def async_refresh_fields(self, *_fields: str) -> FaberData:
        return self.data

    async def async_disconnect(self) -> None:
        return None


def _entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title="Faber Fireplace",
        data={
            CONF_ADDRESS: "AA:BB:CC:DD:EE:FF",
            CONF_APP_ID: "00" * 16,
            CONF_CONTROL_SECRET: "00" * 8,
        },
    )


async def test_setup_and_unload(hass) -> None:
    entry = _entry()
    entry.add_to_hass(hass)

    with patch("custom_components.faber_ble.coordinator.FaberClient", FakeClient):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert entry.state is ConfigEntryState.LOADED
        assert hass.states.get("climate.faber_fireplace") is not None
        assert hass.states.get("switch.faber_fireplace") is not None
        assert hass.states.get("sensor.faber_fireplace_mode") is not None

        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_options_flow_updates_scan_interval(hass) -> None:
    entry = _entry()
    entry.add_to_hass(hass)

    with patch("custom_components.faber_ble.coordinator.FaberClient", FakeClient):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert result["type"] is FlowResultType.FORM
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"scan_interval": 30}
        )
        assert result["type"] is FlowResultType.CREATE_ENTRY
        await hass.async_block_till_done()
        assert entry.options[CONF_SCAN_INTERVAL] == 30
        assert entry.state is ConfigEntryState.LOADED
