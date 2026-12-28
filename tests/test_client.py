"""Unit tests for command confirmation and caching in the Faber client.

Bluetooth and Home Assistant are replaced with stubs; a fake fireplace answers
the reads and writes of one session.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
import importlib
from pathlib import Path
import struct
import sys
import types
import unittest
from unittest.mock import patch

_PACKAGE = "faber_ble_under_test"
_SOURCE = Path(__file__).resolve().parents[1] / "custom_components" / "faber_ble"


def _load_client() -> types.ModuleType:
    """Import client.py without running the integration's __init__.py."""
    stubs = {
        "bleak": {},
        "bleak.backends": {},
        "bleak.backends.characteristic": {"BleakGATTCharacteristic": object},
        "bleak.backends.device": {"BLEDevice": object},
        "bleak_retry_connector": {
            "BLEAK_RETRY_EXCEPTIONS": (TimeoutError, EOFError),
            "establish_connection": None,
        },
        "habluetooth": {
            "BaseHaScanner": object,
            "HaBleakClientWrapper": object,
            "get_manager": None,
        },
    }
    modules = {}
    for name, attributes in stubs.items():
        modules[name] = types.ModuleType(name)
        vars(modules[name]).update(attributes)
    package = types.ModuleType(_PACKAGE)
    package.__path__ = [str(_SOURCE)]
    sys.modules[_PACKAGE] = package
    with patch.dict(sys.modules, modules):
        client = importlib.import_module(f"{_PACKAGE}.client")
        protocol = sys.modules[f"{_PACKAGE}.protocol"]
    sys.modules[client.__name__] = client
    sys.modules[protocol.__name__] = protocol
    return client


client_module = _load_client()
protocol = client_module.protocol


class FakeSession(client_module._Session):
    """A session with a fireplace that applies control writes after some reads."""

    def __init__(self) -> None:
        super().__init__(None)
        self.paired = True
        effect = bytearray(40)
        struct.pack_into(">H", effect, 2, 0x0FF0)
        self.values = {
            protocol.CHAR_FIRE_CONTROL: bytes(protocol.CONTROL_LENGTH),
            protocol.CHAR_FLAME_STATUS: bytes(2),
            protocol.CHAR_CLIMATE: struct.pack(">Bhhhh", 1, 2000, 0, 0, 0),
            protocol.CHAR_EFFECT_CONTROL: bytes(effect),
            protocol.CHAR_ENERGY_SAVING: bytes(6),
        }
        self.reads: list[object] = []
        self.delay = 0
        self._pending: dict[str, tuple[int, bytes]] = {}
        self.global_setting = bytearray(16)

    async def _read_encrypted(self, char_uuid: str) -> bytes:
        self.reads.append(char_uuid)
        if char_uuid in self._pending:
            left, payload = self._pending[char_uuid]
            if left == 0:
                self.values[char_uuid] = payload
                del self._pending[char_uuid]
            else:
                self._pending[char_uuid] = (left - 1, payload)
        return self.values.get(char_uuid, b"")

    async def _write_encrypted(self, char_uuid: str, payload: bytes) -> None:
        self._pending[char_uuid] = (self.delay, payload)

    async def vcc_request(self, command_id: int, payload: bytes) -> bytes:
        self.reads.append(command_id)
        if command_id == protocol.CMD_BELEVING_CONFIG:
            return bytes([0, 0, 0, 0, 1])
        if command_id == protocol.CMD_BELEVING_GLOBALSETTING:
            for mask, index in protocol.GLOBAL_SETTING_FIELDS.values():
                if payload[0] & mask:
                    self.global_setting[index] = payload[index]
            return bytes(self.global_setting)
        return bytes(16)


class TestClient(unittest.IsolatedAsyncioTestCase):
    """Test what is read after commands and polls."""

    def setUp(self) -> None:
        self.session = FakeSession()
        self.client = client_module.FaberClient("AA", "00" * 16, None, lambda: None)

        @asynccontextmanager
        async def _session():
            yield self.session

        self.client._session = _session
        patcher = patch.object(client_module, "SETTLE_INTERVAL", 0)
        patcher.start()
        self.addCleanup(patcher.stop)

    async def test_command_reads_only_what_changed(self) -> None:
        await self.client.async_get_data()
        self.session.reads.clear()
        data = await self.client.async_set_power(True)
        self.assertTrue(data.control.is_on)
        self.assertEqual(data.climate.temperature, 20.0)
        self.assertEqual(
            self.session.reads,
            [
                protocol.CHAR_FIRE_CONTROL,  # before the write
                protocol.CHAR_FIRE_CONTROL,  # confirms the write
                protocol.CHAR_FLAME_STATUS,
                protocol.CHAR_EFFECT_CONTROL,
            ],
        )

    async def test_waits_for_a_slow_fireplace(self) -> None:
        await self.client.async_get_data()
        self.session.delay = 2
        data = await self.client.async_set_power(True)
        self.assertTrue(data.control.is_on)

    async def test_reports_actual_state_when_never_confirmed(self) -> None:
        await self.client.async_get_data()
        self.session.delay = 100
        data = await self.client.async_set_power(True)
        self.assertFalse(data.control.is_on)
        self.assertEqual(self.session.last_settle_field, "control")
        self.assertFalse(self.session.last_settle_confirmed)

    async def test_cached_state_does_not_confirm_a_command(self) -> None:
        await self.client.async_get_data()
        await self.client.async_set_power(True)
        # Switched off with the remote; the cache still says on.
        self.session.values[protocol.CHAR_FIRE_CONTROL] = bytes(
            protocol.CONTROL_LENGTH
        )
        self.session.delay = 100
        data = await self.client.async_set_power(True)
        self.assertFalse(data.control.is_on)
        self.assertFalse(self.session.last_settle_confirmed)

    async def test_write_forgets_earlier_notifications(self) -> None:
        self.session._control_notified.set()
        await self.session.write_control(bytes(protocol.CONTROL_LENGTH))
        self.assertFalse(self.session._control_notified.is_set())

    async def test_flame_height_from_off_switches_to_manual_first(self) -> None:
        await self.client.async_get_data()
        self.session.delay = 1
        data = await self.client.async_update_control(
            mode=protocol.MODE_MANUAL, volume=60
        )
        self.assertEqual(data.control.volume, 60)

    async def test_require_on_uses_fresh_state(self) -> None:
        await self.client.async_get_data()
        with self.assertRaises(client_module.FaberError):
            await self.client.async_update_control(
                mode=protocol.MODE_MANUAL, volume=60, require_on=True
            )
        with self.assertRaises(client_module.FaberError):
            await self.client.async_update_control(
                mode=protocol.MODE_THERMOSTAT,
                thermostat_setpoint=21.0,
                require_on=True,
            )
        self.assertEqual(self.session._pending, {})

        await self.client.async_set_power(True)
        data = await self.client.async_update_control(
            mode=protocol.MODE_MANUAL, volume=60, require_on=True
        )
        self.assertEqual(data.control.volume, 60)

    async def test_poll_sees_outside_changes(self) -> None:
        await self.client.async_get_data()
        self.session.values[protocol.CHAR_CLIMATE] = struct.pack(
            ">Bhhhh", 1, 2300, 0, 0, 0
        )
        data = await self.client.async_get_data()
        self.assertEqual(data.climate.temperature, 23.0)

    async def test_poll_preserves_last_known_after_transient_failure(self) -> None:
        await self.client.async_get_data()
        self.session.values[protocol.CHAR_CLIMATE] = b""
        data = await self.client.async_get_data()
        self.assertEqual(data.climate.temperature, 20.0)

        self.session.values[protocol.CHAR_CLIMATE] = struct.pack(
            ">Bhhhh", 1, 2300, 0, 0, 0
        )
        data = await self.client.async_get_data()
        self.assertEqual(data.climate.temperature, 23.0)

    async def test_refresh_preserves_last_known_after_transient_failure(self) -> None:
        await self.client.async_get_data()
        self.session.values[protocol.CHAR_CLIMATE] = b""
        data = await self.session.refresh("climate")
        self.assertEqual(data.climate.temperature, 20.0)

    async def test_control_notification_updates_cache_and_publishes(self) -> None:
        published: list[object] = []
        self.session._on_data = published.append
        await self.client.async_get_data()
        published.clear()

        raw = bytearray(protocol.CONTROL_LENGTH)
        raw[0] = protocol.MODE_MANUAL
        raw[5] = 77
        packet = protocol.encrypt_packet(bytes(raw), self.session._key)
        self.session._on_control_notify(None, bytearray(packet))

        self.assertEqual(self.session._data.control.volume, 77)
        self.assertEqual(published[-1].control.volume, 77)
        self.assertTrue(self.session._control_notified.is_set())

        # A plaintext notification of the expected length is also accepted.
        raw[0] = protocol.MODE_OFF
        raw[5] = 0
        self.session._on_control_notify(None, bytearray(raw))
        self.assertFalse(self.session._data.control.is_on)

    async def test_refresh_fields_reads_only_requested_fields(self) -> None:
        await self.client.async_get_data()
        self.session.reads.clear()
        self.session.values[protocol.CHAR_CLIMATE] = struct.pack(
            ">Bhhhh", 1, 2300, 0, 0, 0
        )
        data = await self.client.async_refresh_fields("climate")
        self.assertEqual(data.climate.temperature, 23.0)
        self.assertEqual(self.session.reads, [protocol.CHAR_CLIMATE])

    async def test_model_is_read_once_per_connection(self) -> None:
        await self.client.async_get_data()
        data = await self.client.async_get_data()
        self.assertEqual(data.beleving_config.model, "1300")
        self.assertEqual(self.session.reads.count(protocol.CMD_BELEVING_CONFIG), 1)

    async def test_command_on_new_connection_reads_everything(self) -> None:
        data = await self.client.async_set_power(True)
        self.assertTrue(data.control.is_on)
        self.assertEqual(data.climate.temperature, 20.0)

    async def test_mood_and_zone_commands(self) -> None:
        await self.client.async_get_data()
        data = await self.client.async_update_effect(mood_id=200003, enabled=True)
        self.assertEqual(data.effect.mood_id, 200003)
        self.assertTrue(data.effect.mood_enabled)
        data = await self.client.async_set_zone_light("top", brightness_pct=40)
        self.assertEqual(data.global_setting.strip2, 40)
        data = await self.client.async_set_zone_light(
            "flame", colors={"flame": (255, 0, 0)}
        )
        self.assertEqual(data.effect.mood_id, self.client._custom_mood_id)

    async def test_energy_saving_command(self) -> None:
        await self.client.async_get_data()
        data = await self.client.async_update_energy_saving(open_window_temp_drop=0.3)
        self.assertEqual(data.energy_saving.open_window_temp_drop, 0.3)


if __name__ == "__main__":
    unittest.main()
