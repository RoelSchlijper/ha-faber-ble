"""Integration tests for setting up the Faber BLE entry in Home Assistant."""

import json
from pathlib import Path
from unittest.mock import patch

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_ADDRESS, CONF_SCAN_INTERVAL
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.translation import async_get_translations
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.faber_ble.client import FaberConnectionError
from custom_components.faber_ble.const import (
    CONF_APP_ID,
    CONF_CONTROL_SECRET,
    DOMAIN,
)
from custom_components.faber_ble.diagnostics import async_get_config_entry_diagnostics
from custom_components.faber_ble.protocol import FaberData, parse_control

ADDRESS = "AA:BB:CC:DD:EE:FF"
TRANSLATIONS = (
    Path(__file__).resolve().parents[1]
    / "custom_components"
    / "faber_ble"
    / "translations"
)


class FakeClient:
    """Stand-in for FaberClient that returns a fixed off state."""

    def __init__(self, *_args, **_kwargs) -> None:
        self.data = FaberData(control=parse_control(bytes(22)))
        self.error: Exception | None = None
        self.polls = 0

    async def async_get_data(self) -> FaberData:
        self.polls += 1
        if self.error is not None:
            raise self.error
        return self.data

    async def async_refresh_fields(self, *_fields: str) -> FaberData:
        return await self.async_get_data()

    async def async_disconnect(self) -> None:
        return None

    def diagnostics_info(self) -> dict[str, object]:
        return {"scanner_name": "hci0 (11:22:33:44:55:66)"}


@pytest.fixture(autouse=True)
def fake_client():
    """Never talk to a real fireplace."""
    with patch("custom_components.faber_ble.coordinator.FaberClient", FakeClient):
        yield


async def _setup(hass) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Faber Fireplace",
        data={
            CONF_ADDRESS: ADDRESS,
            CONF_APP_ID: "00" * 16,
            CONF_CONTROL_SECRET: "00" * 8,
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    return entry


async def test_setup_and_unload(hass) -> None:
    entry = await _setup(hass)
    assert hass.states.get("climate.faber_fireplace") is not None
    assert hass.states.get("switch.faber_fireplace") is not None
    assert hass.states.get("sensor.faber_fireplace_mode") is not None

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_options_flow_updates_scan_interval(hass) -> None:
    entry = await _setup(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_SCAN_INTERVAL: 30}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options[CONF_SCAN_INTERVAL] == 30
    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data.update_interval.total_seconds() == 30


@pytest.mark.parametrize("language", ["en", "nl", "de", "fr"])
async def test_repair_issue_is_translated(hass, language) -> None:
    await _setup(hass)
    texts = await async_get_translations(hass, language, "issues", [DOMAIN])
    source = json.loads((TRANSLATIONS / f"{language}.json").read_text("utf-8"))
    for key in ("title", "description"):
        full_key = f"component.{DOMAIN}.issues.unsafe_connection_timing.{key}"
        assert texts[full_key] == source["issues"]["unsafe_connection_timing"][key]


async def test_refreshes_once_when_fireplace_returns(hass) -> None:
    """A returning fireplace is polled at once; other advertisements are ignored."""
    with (
        patch.object(
            bluetooth, "async_register_callback", autospec=True
        ) as register,
        patch.object(bluetooth, "async_track_unavailable", autospec=True) as track,
    ):
        entry = await _setup(hass)
    coordinator = entry.runtime_data
    client = coordinator._client
    advertisement = register.call_args.args[1]
    unavailable = track.call_args.args[1]

    async def advertise() -> int:
        before = client.polls
        advertisement(None, bluetooth.BluetoothChange.ADVERTISEMENT)
        await hass.async_block_till_done()
        return client.polls - before

    assert await advertise() == 0  # everything works

    client.error = FaberConnectionError("out of range")
    await coordinator.async_refresh()
    assert not coordinator.last_update_success
    assert await advertise() == 0  # never left: normal polling retries

    unavailable(None)
    client.error = None
    assert await advertise() == 1
    assert coordinator.last_update_success
    assert await advertise() == 0

    assert await hass.config_entries.async_unload(entry.entry_id)
    register.return_value.assert_called_once()
    track.return_value.assert_called_once()


async def test_diagnostics_redacts_unique_id_and_records_poll_time(hass) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Faber Fireplace",
        unique_id=ADDRESS,
        data={
            CONF_ADDRESS: ADDRESS,
            CONF_APP_ID: "00" * 16,
            CONF_CONTROL_SECRET: "00" * 8,
        },
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert diagnostics["last_update_success"] is True
    assert diagnostics["last_update_success_time"] is not None
    assert diagnostics["entry"]["unique_id"] == "**REDACTED**"
    assert diagnostics["entry"]["data"][CONF_ADDRESS] == "**REDACTED**"
    assert diagnostics["client"]["scanner_name"] == "hci0 (**REDACTED**)"

