"""Unit tests for the pure Faber BLE wire protocol."""

from __future__ import annotations

import importlib.util
import struct
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

_PROTOCOL_PATH = (
    Path(__file__).resolve().parents[1]
    / "custom_components"
    / "faber_ble"
    / "protocol.py"
)
_SPEC = importlib.util.spec_from_file_location("faber_ble_protocol", _PROTOCOL_PATH)
assert _SPEC and _SPEC.loader
protocol = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = protocol
_SPEC.loader.exec_module(protocol)


class TestCipherAndHandshake(unittest.TestCase):
    """Test packet encryption, checksum validation, and handshake framing."""

    def test_encrypt_decrypt_roundtrip(self) -> None:
        payload = bytes(range(32))
        packet = protocol.encrypt_packet(payload, protocol.DEFAULT_KEY)
        self.assertEqual(packet[0], 0)
        self.assertEqual(protocol.decrypt_packet(packet, protocol.DEFAULT_KEY), payload)

    def test_decrypt_rejects_short_or_corrupt_packet(self) -> None:
        with self.assertRaises(protocol.ProtocolError):
            protocol.decrypt_packet(b"\x00\x01", protocol.DEFAULT_KEY)
        packet = bytearray(protocol.encrypt_packet(b"hello", protocol.DEFAULT_KEY))
        packet[-1] ^= 0x01
        with self.assertRaises(protocol.ProtocolError):
            protocol.decrypt_packet(bytes(packet), protocol.DEFAULT_KEY)

    def test_session_request_and_response(self) -> None:
        app_id = bytes(range(16))
        random_val = 0x11223344
        req = protocol.session_request(app_id, protocol.EMPTY_SECRET, random_val, "HA")
        self.assertEqual(
            struct.unpack_from(">HI", req, 0), (protocol.CMD_SESSION, random_val)
        )
        self.assertTrue(req.endswith(b"HA"))

        expected_key = 0xCAFEBABE
        enc_key = protocol._encrypt_key(random_val, expected_key)
        resp = struct.pack(">HBBI", protocol.CMD_SESSION + 1, 0, 1, enc_key)
        paired, key = protocol.parse_session_response(resp, random_val)
        self.assertTrue(paired)
        self.assertEqual(key, expected_key)

    def test_pair_response_refused_and_accepted(self) -> None:
        random_val = 0x01020304
        refused = struct.pack(">HBB", protocol.CMD_PAIR + 1, 0, 0)
        self.assertIsNone(protocol.parse_pair_response(refused, random_val))

        raw_secret = b"\x10\x20\x30\x40\x50\x60\x70\x80"
        enc_secret = protocol._encrypt_secret(random_val, raw_secret)
        accepted = struct.pack(">HBB", protocol.CMD_PAIR + 1, 0, 1) + enc_secret
        stored = protocol.parse_pair_response(accepted, random_val)
        self.assertIsNotNone(stored)
        assert stored is not None
        self.assertEqual(protocol._decrypt_secret(0, stored), raw_secret)


class TestControlAndDecoders(unittest.TestCase):
    """Test characteristic decoders and command builders."""

    def test_control_manual_and_thermostat(self) -> None:
        raw = bytearray(protocol.CONTROL_LENGTH)
        raw[0] = protocol.MODE_MANUAL
        raw[4] = 2  # high heater
        raw[5] = 65  # flame volume
        raw[7] = 1  # campfire
        raw[14] = 3  # run
        state = protocol.parse_control(bytes(raw))
        self.assertTrue(state.is_on)
        self.assertEqual(state.mode_name, "manual")
        self.assertEqual(state.volume, 65)
        self.assertEqual(state.heater_name, "high")
        self.assertEqual(state.pattern_name, "campfire")
        self.assertEqual(state.running_mode_name, "run")

        cmd = protocol.build_control_command(
            state, mode=protocol.MODE_MANUAL, volume=80
        )
        updated = protocol.parse_control(cmd)
        self.assertEqual(updated.volume, 80)
        self.assertEqual(updated.step_value, 2)

        t_cmd = protocol.build_control_command(
            state,
            mode=protocol.MODE_THERMOSTAT,
            thermostat_setpoint=21.5,
            thermostat_program_enabled=True,
        )
        t_state = protocol.parse_control(t_cmd)
        self.assertEqual(t_state.mode, protocol.MODE_THERMOSTAT)
        self.assertEqual(t_state.thermostat_setpoint, 21.5)
        self.assertTrue(t_state.thermostat_program_enabled)

    def test_build_control_rejects_partial_manual_from_non_manual(self) -> None:
        off_state = protocol.parse_control(bytes(protocol.CONTROL_LENGTH))
        with self.assertRaises(protocol.ProtocolError):
            protocol.build_control_command(
                off_state, mode=protocol.MODE_MANUAL, volume=50
            )

    def test_climate_and_maintenance_decoders(self) -> None:
        climate_raw = struct.pack(">Bhhhh", 0x0F, 2150, 4825, 10132, 42)
        climate = protocol.parse_climate(climate_raw)
        self.assertEqual(climate.temperature, 21.5)
        self.assertEqual(climate.humidity, 48.25)
        self.assertEqual(climate.pressure, 1013.2)
        self.assertEqual(climate.air_quality, 42)

        maint_raw = struct.pack(">hBBH", 2027, 5, 14, 120)
        maint = protocol.parse_maintenance(maint_raw)
        self.assertEqual(maint.maintenance_date, date(2027, 5, 14))
        self.assertEqual(maint.burning_hours, 120)

    def test_mood_id_and_effect_control_roundtrip(self) -> None:
        for mood_id in (200002, 200048, protocol.CUSTOM_MOOD_FLAGS | 12345):
            self.assertEqual(
                protocol.decode_mood_id(protocol.encode_mood_id(mood_id)), mood_id
            )

        raw = bytearray(40)
        struct.pack_into(">H", raw, 2, 0x0FF0)
        cmd = protocol.build_effect_control_command(
            bytes(raw), mood_id=200003, enabled=True, mood_intensity=75, auto_start=True
        )
        parsed = protocol.parse_effect_control(cmd)
        self.assertEqual(parsed.mood_id, 200003)
        self.assertTrue(parsed.mood_enabled)
        self.assertEqual(parsed.mood_intensity, 75)
        self.assertTrue(parsed.auto_start)

    def test_fog_balance_roundtrip(self) -> None:
        for balance in (-50, -15, 0, 20, 50):
            master_cmd, slave_cmd = protocol.build_fog_balance_commands(balance)
            master = protocol.parse_transducer(master_cmd, protocol.TRANSDUCER_MASTER)
            slave = protocol.parse_transducer(slave_cmd, protocol.TRANSDUCER_SLAVE)
            self.assertEqual(protocol.decode_fog_balance(master, slave), balance)

    def test_schedule_parsing_and_clock(self) -> None:
        points = protocol.parse_schedule_day("07:00 20.5, 09:00 17, 17:00 21, 23:00 15")
        self.assertEqual(len(points), 16)
        base = protocol.parse_schedule(bytes(protocol.SCHEDULE_LENGTH))
        updated = protocol.parse_schedule(
            protocol.schedule_command(base, privilege=2, day=1, points=points)
        )
        self.assertTrue(updated.thermostat_allowed)
        self.assertTrue(updated.schedule_allowed)
        self.assertEqual(updated.day(1), "07:00 20.5, 09:00 17, 17:00 21, 23:00 15")

        with self.assertRaises(ValueError):
            protocol.parse_schedule_day("09:00 20, 08:00 18, 17:00 21, 23:00 15")

        tz = timezone(timedelta(hours=1))
        clk = protocol.clock_command(datetime(2026, 12, 28, 11, 30, 45, tzinfo=tz))
        self.assertEqual(
            struct.unpack(">HBBBBBBbB", clk), (2026, 12, 28, 2, 11, 30, 45, 4, 0)
        )


if __name__ == "__main__":
    unittest.main()
