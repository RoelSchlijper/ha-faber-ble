"""Bluetooth client for the Faber fireplace."""

from __future__ import annotations

import asyncio
import logging
import secrets
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from datetime import datetime
from typing import Any, TypeVar

from bleak.backends.characteristic import BleakGATTCharacteristic
from bleak.backends.device import BLEDevice
from bleak_retry_connector import BLEAK_RETRY_EXCEPTIONS, establish_connection
from habluetooth import BaseHaScanner, HaBleakClientWrapper, get_manager

from . import protocol
from .const import CLIENT_NAME

_LOGGER = logging.getLogger(__name__)
_T = TypeVar("_T")

RESPONSE_TIMEOUT = 6
# After a write, read back until the fireplace reports the change (at most 1.5 s
# of waiting). A reset cannot be confirmed that way and gets a fixed pause.
SETTLE_INTERVAL = 0.3
SETTLE_ATTEMPTS = 5
RESET_SETTLE_TIME = 1

# Connection timing: 30-50 ms interval (1.25 ms units), 5 s timeout (10 ms units).
MIN_INTERVAL = 24
MAX_INTERVAL = 40
LATENCY = 0
SUPERVISION_TIMEOUT = 500


class FaberError(Exception):
    """Base error for the fireplace."""


class FaberConnectionError(FaberError):
    """The fireplace could not be reached or did not answer properly."""


class FaberNotPairedError(FaberError):
    """The fireplace does not accept this client as paired."""


class FaberControlDisabledError(FaberError):
    """The fireplace currently refuses to be controlled."""


def _matches(state: object, expected: dict[str, Any]) -> bool:
    """Return True when the state has all expected values (None = not requested)."""
    return all(
        value is None
        or ((actual := getattr(state, name)) is not None and abs(actual - value) < 0.01)
        for name, value in expected.items()
    )


class _CalmBleakClient(HaBleakClientWrapper):
    """Home Assistant's Bluetooth client with slower connection timing.

    Home Assistant normally connects with a 7.5 ms interval and changes it right
    after connecting. After such connections the fireplace stopped responding to
    Bluetooth and to its own remote until its power was cut.
    """

    def _load_conn_params(
        self, scanner: BaseHaScanner, device: BLEDevice, *_args: object
    ) -> None:
        """Replace the timing that is set before and after connecting."""
        if self.is_connected:
            return
        self.scanner_name = getattr(scanner, "name", None)
        self.adapter_idx = scanner.adapter_idx
        if scanner.adapter_idx is None:
            self.slow_timing_applied = False
            _LOGGER.warning(
                "Cannot apply slow Bluetooth connection timing for %s on scanner %s "
                "(e.g. ESPHome proxy); fast timing may lock up some fireplaces",
                device.address,
                scanner.name,
            )
            return
        if (mgmt_ctl := get_manager().get_bluez_mgmt_ctl()) is None:
            self.slow_timing_applied = False
            _LOGGER.warning(
                "BlueZ management control unavailable for %s; slow Bluetooth "
                "connection timing could not be applied",
                device.address,
            )
            return
        self.slow_timing_applied = True
        random_address = device.details.get("props", {}).get("AddressType") == "random"
        mgmt_ctl.load_conn_params_explicit(
            scanner.adapter_idx,
            device.address,
            2 if random_address else 1,
            MIN_INTERVAL,
            MAX_INTERVAL,
            LATENCY,
            SUPERVISION_TIMEOUT,
        )


class _Session:
    """One open connection with an established session key."""

    def __init__(
        self,
        client: _CalmBleakClient,
        on_data: Callable[[protocol.FaberData], None] | None = None,
    ) -> None:
        self._client = client
        self._on_data = on_data
        self._responses: asyncio.Queue[bytes] = asyncio.Queue()
        self._vcc_notifications: asyncio.Queue[bytes] = asyncio.Queue()
        self._control_notified = asyncio.Event()
        self.notifications_subscribed = False
        self.last_settle_field: str | None = None
        self.last_settle_attempts: int | None = None
        self.last_settle_confirmed: bool | None = None
        self._key = 0
        self._vcc_supported: set[int] = set()
        self._vcc_unsupported: set[int] = set()
        self._firmware: int | None = None
        self._beleving_config: protocol.BelevingConfigState | None = None
        self._data: protocol.FaberData | None = None
        self.paired = False

    def _publish(self) -> None:
        if self._on_data is None or self._data is None:
            return
        try:
            self._on_data(self._data)
        except Exception as err:  # noqa: BLE001 - callbacks must not break BLE handling
            _LOGGER.debug("Error publishing notified state: %s", err)

    def _on_notify(self, _char: BleakGATTCharacteristic, data: bytearray) -> None:
        self._responses.put_nowait(bytes(data))

    def _on_vcc_notify(self, _char: BleakGATTCharacteristic, data: bytearray) -> None:
        self._vcc_notifications.put_nowait(bytes(data))

    def _parse_notification(
        self, data: bytearray, parser: Callable[[bytes], _T], plain_length: int
    ) -> _T:
        raw = bytes(data)
        try:
            return parser(protocol.decrypt_packet(raw, self._key))
        except protocol.ProtocolError:
            if len(raw) != plain_length:
                raise
            return parser(raw)

    def _on_control_notify(
        self, _char: BleakGATTCharacteristic, data: bytearray
    ) -> None:
        self._control_notified.set()
        try:
            state = self._parse_notification(
                data, protocol.parse_control, protocol.CONTROL_LENGTH
            )
        except protocol.ProtocolError as err:
            _LOGGER.debug("Undecodable control notification: %s", err)
            return
        if self._data is not None:
            self._data = replace(self._data, control=state)
            self._publish()

    def _on_flame_status_notify(
        self, _char: BleakGATTCharacteristic, data: bytearray
    ) -> None:
        try:
            state = self._parse_notification(data, protocol.parse_flame_status, 2)
        except protocol.ProtocolError as err:
            _LOGGER.debug("Undecodable flame status notification: %s", err)
            return
        if self._data is not None:
            self._data = replace(self._data, flame_status=state)
            self._publish()

    async def _command(self, request: bytes) -> bytes:
        while not self._responses.empty():
            self._responses.get_nowait()
        packet = protocol.encrypt_packet(request, protocol.DEFAULT_KEY)
        await self._client.write_gatt_char(
            protocol.CHAR_ENCRYPTION, packet, response=True
        )
        async with asyncio.timeout(RESPONSE_TIMEOUT):
            response = await self._responses.get()
        return protocol.decrypt_packet(response, protocol.DEFAULT_KEY)

    async def open(self, app_id: bytes, secret: bytes) -> None:
        """Subscribe to responses and negotiate the session key."""
        await self._client.start_notify(protocol.CHAR_ENCRYPTION, self._on_notify)
        try:
            await self._client.start_notify(
                protocol.CHAR_COMM_CHANNEL, self._on_vcc_notify
            )
        except BLEAK_RETRY_EXCEPTIONS as err:
            # Mood lighting commands will be unavailable, the rest still works.
            _LOGGER.debug("Could not subscribe to comm channel: %s", err)
        random = secrets.randbits(32)
        response = await self._command(
            protocol.session_request(app_id, secret, random, CLIENT_NAME)
        )
        self.paired, self._key = protocol.parse_session_response(response, random)
        # 0601/0602 support notifications (see PROTOCOL.md). They are only a
        # wake-up/confirmation aid here; polling remains the fallback.
        for char_uuid, handler in (
            (protocol.CHAR_FIRE_CONTROL, self._on_control_notify),
            (protocol.CHAR_FLAME_STATUS, self._on_flame_status_notify),
        ):
            try:
                await self._client.start_notify(char_uuid, handler)
                if char_uuid == protocol.CHAR_FIRE_CONTROL:
                    self.notifications_subscribed = True
            except BLEAK_RETRY_EXCEPTIONS as err:
                _LOGGER.debug("Could not subscribe to %s: %s", char_uuid, err)

    @property
    def is_connected(self) -> bool:
        """Return True while the Bluetooth connection is up."""
        return self._client.is_connected

    async def disconnect(self) -> None:
        """Close the Bluetooth connection."""
        await self._client.disconnect()

    async def pair(self) -> bytes | None:
        """Ask the fireplace to enroll this client."""
        random = secrets.randbits(32)
        response = await self._command(protocol.pair_request(random))
        return protocol.parse_pair_response(response, random)

    async def _read_encrypted(self, char_uuid: str) -> bytes:
        data = await self._client.read_gatt_char(char_uuid)
        return protocol.decrypt_packet(bytes(data), self._key)

    async def _write_encrypted(self, char_uuid: str, payload: bytes) -> None:
        packet = protocol.encrypt_packet(payload, self._key)
        await self._client.write_gatt_char(char_uuid, packet, response=True)

    async def _read_optional(
        self, char_uuid: str, parser: Callable[[bytes], _T]
    ) -> _T | None:
        try:
            return parser(await self._read_encrypted(char_uuid))
        except (*BLEAK_RETRY_EXCEPTIONS, protocol.ProtocolError) as err:
            _LOGGER.debug("Optional read %s skipped: %s", char_uuid, err)
            return None

    async def read_state(self) -> protocol.FireplaceState:
        """Read the current fireplace control state (0601)."""
        return protocol.parse_control(
            await self._read_encrypted(protocol.CHAR_FIRE_CONTROL)
        )

    async def vcc_request(self, command_id: int, payload: bytes) -> bytes:
        """Send a virtual comm channel request and return the response payload.

        Mirrors the official app: write the frame to 8001, wait for the
        notification (first byte 2), then read the response frame from 8001.
        """
        while not self._vcc_notifications.empty():
            self._vcc_notifications.get_nowait()
        frame = protocol.build_vcc_frame(command_id, payload)
        await self._write_encrypted(protocol.CHAR_COMM_CHANNEL, frame)
        async with asyncio.timeout(RESPONSE_TIMEOUT):
            while True:
                notification = await self._vcc_notifications.get()
                # Type 2 = Notification (data ready); type 3 = Interrupt
                # (unsolicited gateway events) -- keep waiting for type 2.
                if notification and notification[0] == 2:
                    break
        data = await self._read_encrypted(protocol.CHAR_COMM_CHANNEL)
        response_command, response_payload = protocol.parse_vcc_frame(data)
        if response_command != command_id + 1:
            raise protocol.ProtocolError(
                f"unexpected VCC response {response_command} for command {command_id}"
            )
        return response_payload

    async def _vcc_optional(
        self, command_id: int, payload: bytes, parser: Callable[[bytes], _T]
    ) -> _T | None:
        if command_id in self._vcc_unsupported:
            return None
        try:
            response = await self.vcc_request(command_id, payload)
            self._vcc_supported.add(command_id)
            return parser(response)
        except (*BLEAK_RETRY_EXCEPTIONS, protocol.ProtocolError, TimeoutError) as err:
            _LOGGER.debug("Optional VCC command %s skipped: %s", command_id, err)
            if isinstance(err, TimeoutError) and command_id not in self._vcc_supported:
                # Do not wait for it again on every poll of this connection.
                self._vcc_unsupported.add(command_id)
            return None

    async def _read_transducer(self, sub_id: int) -> int | None:
        return await self._vcc_optional(
            protocol.CMD_FPCONFIG_TRANSDUCER,
            protocol.build_transducer_read(sub_id),
            lambda payload: protocol.parse_transducer(payload, sub_id),
        )

    async def read_fp_config(self) -> protocol.FpConfigState:
        """Read the electric fireplace settings."""
        return protocol.parse_fp_config(
            await self.vcc_request(protocol.CMD_FPCONFIG_SETTING, bytes(16))
        )

    async def _read_global_setting(
        self, effect: protocol.EffectControlState | None
    ) -> protocol.GlobalSettingState | None:
        if effect is None or not effect.has_beleving_hardware:
            return None
        return await self._vcc_optional(
            protocol.CMD_BELEVING_GLOBALSETTING,
            bytes(16),
            protocol.parse_global_setting,
        )

    async def _read_fog_balance(
        self, fp_config: protocol.FpConfigState | None
    ) -> int | None:
        if fp_config is None:
            return None
        master = await self._read_transducer(protocol.TRANSDUCER_MASTER)
        slave = await self._read_transducer(protocol.TRANSDUCER_SLAVE)
        if master is None or slave is None:
            return None
        return protocol.decode_fog_balance(master, slave)

    async def _read_field(self, field: str, data: protocol.FaberData) -> Any:
        """Read one field of FaberData; data holds the fields read before it."""
        if field == "control":
            return await self.read_state()
        if field == "global_setting":
            return await self._read_global_setting(data.effect)
        if field == "fp_config":
            return await self._vcc_optional(
                protocol.CMD_FPCONFIG_SETTING, bytes(16), protocol.parse_fp_config
            )
        if field == "fog_balance":
            return await self._read_fog_balance(data.fp_config)
        # The model and firmware cannot change while connected.
        if field == "beleving_config":
            if self._beleving_config is None:
                self._beleving_config = await self._vcc_optional(
                    protocol.CMD_BELEVING_CONFIG,
                    bytes(5),
                    protocol.parse_beleving_config,
                )
            return self._beleving_config
        if field == "firmware":
            if self._firmware is None:
                self._firmware = await self._read_optional(
                    protocol.CHAR_IDENTIFICATION, protocol.parse_firmware
                )
            return self._firmware
        return await self._read_optional(*_OPTIONAL_READS[field])

    async def read_all(self) -> protocol.FaberData:
        """Read control state and all optional characteristics."""
        previous = self._data
        data = protocol.FaberData(control=await self.read_state())
        for field in _OPTIONAL_FIELDS:
            value = await self._read_field(field, data)
            if value is None and previous is not None:
                # A failed optional read on this connection is almost certainly
                # transient; keep the last known value instead of blanking it.
                value = getattr(previous, field)
            data = replace(data, **{field: value})
        self._data = data
        return data

    async def refresh(self, *fields: str) -> protocol.FaberData:
        """Read only these fields again; the others keep their last known value."""
        if self._data is None:
            return await self.read_all()
        for field in fields:
            value = await self._read_field(field, self._data)
            if value is None:
                value = getattr(self._data, field)
            self._data = replace(self._data, **{field: value})
        return self._data

    async def settle(
        self, field: str, confirm: Callable[[Any], bool], *others: str
    ) -> protocol.FaberData:
        """Wait until a written field shows the change, then refresh the others.

        Only a value read after the write counts: the cached one can be older
        than the last change made with the remote or the app.
        """
        self.last_settle_field = field
        self.last_settle_attempts = None
        self.last_settle_confirmed = False
        for attempt in range(SETTLE_ATTEMPTS):
            self.last_settle_attempts = attempt + 1
            if attempt == 0 and field == "control":
                # A notification can only shorten the first wait, so a series of
                # them cannot use up all attempts at once.
                try:
                    await asyncio.wait_for(
                        self._control_notified.wait(), SETTLE_INTERVAL
                    )
                except TimeoutError:
                    pass
            else:
                await asyncio.sleep(SETTLE_INTERVAL)
            value = getattr(await self.refresh(field), field)
            if value is None or confirm(value):
                self.last_settle_confirmed = True
                break
        else:
            _LOGGER.debug("The fireplace did not confirm the change of %s", field)
        return await self.refresh(*others)

    async def read(self, char_uuid: str, parser: Callable[[bytes], _T]) -> _T:
        """Read and decode a characteristic."""
        return parser(await self._read_encrypted(char_uuid))

    async def write(self, char_uuid: str, command: bytes) -> None:
        """Write a characteristic."""
        await self._write_encrypted(char_uuid, command)

    async def write_control(self, command: bytes) -> None:
        """Write a fireplace control command (0601)."""
        self._control_notified.clear()  # only notifications after this count
        await self._write_encrypted(protocol.CHAR_FIRE_CONTROL, command)

    async def read_energy_saving(self) -> protocol.EnergySavingState:
        """Read the energy saving settings characteristic (0504)."""
        return protocol.parse_energy_saving(
            await self._read_encrypted(protocol.CHAR_ENERGY_SAVING)
        )

    async def write_energy_saving(self, command: bytes) -> None:
        """Write the energy saving settings characteristic (0504)."""
        await self._write_encrypted(protocol.CHAR_ENERGY_SAVING, command)

    async def read_effect_control(self) -> protocol.EffectControlState:
        """Read the effect control characteristic (0801)."""
        return protocol.parse_effect_control(
            await self._read_encrypted(protocol.CHAR_EFFECT_CONTROL)
        )

    async def write_effect_control(self, command: bytes) -> None:
        """Write the effect control characteristic (0801)."""
        await self._write_encrypted(protocol.CHAR_EFFECT_CONTROL, command)


# Fields of FaberData in reading order; some depend on the ones before them.
_OPTIONAL_FIELDS = (
    "flame_status",
    "climate",
    "maintenance",
    "energy_saving",
    "errors",
    "effect",
    "beleving_config",
    "global_setting",
    "fp_config",
    "fog_balance",
    "firmware",
    "room_limit",
    "calibration",
    "schedule",
)
_OPTIONAL_READS: dict[str, tuple[str, Callable[[bytes], Any]]] = {
    "flame_status": (protocol.CHAR_FLAME_STATUS, protocol.parse_flame_status),
    "climate": (protocol.CHAR_CLIMATE, protocol.parse_climate),
    "maintenance": (protocol.CHAR_MAINTENANCE, protocol.parse_maintenance),
    "energy_saving": (protocol.CHAR_ENERGY_SAVING, protocol.parse_energy_saving),
    "errors": (protocol.CHAR_ERRORS, protocol.parse_errors),
    "effect": (protocol.CHAR_EFFECT_CONTROL, protocol.parse_effect_control),
    "room_limit": (protocol.CHAR_ROOM_LIMIT, protocol.parse_room_limit),
    "calibration": (protocol.CHAR_CALIBRATION, protocol.parse_calibration),
    "schedule": (protocol.CHAR_SCHEDULE, protocol.parse_schedule),
}


class FaberClient:
    """Talks to one fireplace over a connection that stays open between calls.

    The official app also keeps its connection open.
    """

    def __init__(
        self,
        address: str,
        app_id: str,
        control_secret: str | None,
        get_device: Callable[[], BLEDevice | None],
        on_data: Callable[[protocol.FaberData], None] | None = None,
    ) -> None:
        """Initialize the client."""
        self._address = address
        self._app_id = bytes.fromhex(app_id)
        self._custom_mood_id = protocol.CUSTOM_MOOD_FLAGS | (
            int.from_bytes(self._app_id[:4], "big") % protocol.CUSTOM_MOOD_RANGE
        )
        self._secret = (
            bytes.fromhex(control_secret) if control_secret else protocol.EMPTY_SECRET
        )
        self._get_device = get_device
        self._on_data = on_data
        self._lock = asyncio.Lock()
        self._current: _Session | None = None
        self._connect_count = 0
        self._slow_timing_applied: bool | None = None
        self._scanner_name: str | None = None
        self._adapter_idx: int | None = None

    async def _connect(self) -> _Session:
        device = self._get_device()
        if device is None:
            raise FaberConnectionError("fireplace is not in Bluetooth range")
        if not hasattr(HaBleakClientWrapper, "_load_conn_params"):
            # Never connect with timing that can lock up the fireplace.
            raise FaberConnectionError(
                "this Home Assistant version does not allow safe connection timing"
            )
        client = await establish_connection(
            _CalmBleakClient,
            device,
            self._address,
            max_attempts=1,  # the next poll tries again
            ble_device_callback=lambda: self._get_device() or device,
        )
        session = _Session(client, self._on_data)
        try:
            await session.open(self._app_id, self._secret)
        except BaseException:
            await client.disconnect()
            raise
        self._connect_count += 1
        self._slow_timing_applied = getattr(client, "slow_timing_applied", None)
        self._scanner_name = getattr(client, "scanner_name", None)
        self._adapter_idx = getattr(client, "adapter_idx", None)
        return session

    async def _close(self) -> None:
        session, self._current = self._current, None
        if session is None:
            return
        try:
            await session.disconnect()
        except BLEAK_RETRY_EXCEPTIONS as err:
            _LOGGER.debug("Error while disconnecting: %s", err)

    async def async_disconnect(self) -> None:
        """Close the connection, if there is one."""
        async with self._lock:
            await self._close()

    def diagnostics_info(self) -> dict[str, Any]:
        """Return connection diagnostics without any secret material."""
        session = self._current
        return {
            "connected": bool(session is not None and session.is_connected),
            "connect_count": self._connect_count,
            "slow_timing_applied": self._slow_timing_applied,
            "scanner_name": self._scanner_name,
            "adapter_idx": self._adapter_idx,
            "notifications_subscribed": bool(
                session is not None and session.notifications_subscribed
            ),
            "last_settle": {
                "field": session.last_settle_field if session else None,
                "attempts": session.last_settle_attempts if session else None,
                "confirmed": session.last_settle_confirmed if session else None,
            },
        }

    @asynccontextmanager
    async def _session(self) -> AsyncIterator[_Session]:
        async with self._lock:
            try:
                if self._current is None or not self._current.is_connected:
                    self._current = None
                    self._current = await self._connect()
                    _LOGGER.debug("Connected to the fireplace")
                yield self._current
            except FaberNotPairedError:
                await self._close()
                raise
            except (*BLEAK_RETRY_EXCEPTIONS, protocol.ProtocolError) as err:
                await self._close()
                raise FaberConnectionError(str(err) or type(err).__name__) from err

    @asynccontextmanager
    async def _paired_session(self) -> AsyncIterator[_Session]:
        async with self._session() as session:
            if not session.paired:
                raise FaberNotPairedError("fireplace does not recognise this client")
            yield session

    async def async_get_data(self) -> protocol.FaberData:
        """Return the current state of all fireplace characteristics."""
        async with self._paired_session() as session:
            return await session.read_all()

    async def async_refresh_fields(self, *fields: str) -> protocol.FaberData:
        """Refresh only these fields, keeping the rest of the cached state."""
        async with self._paired_session() as session:
            return await session.refresh(*fields)

    async def async_update_control(
        self, *, require_on: bool = False, **kwargs: object
    ) -> protocol.FaberData:
        """Update fireplace control settings (0601) and return the new state."""
        async with self._paired_session() as session:
            current = await session.read_state()
            if current.control_disabled and kwargs.get("mode") != protocol.MODE_RESET:
                raise FaberControlDisabledError("fireplace has disabled remote control")
            if require_on and not current.is_on:
                raise FaberError("fireplace is off")
            if (
                kwargs.get("mode") == protocol.MODE_MANUAL
                and current.mode != protocol.MODE_MANUAL
                and (kwargs.get("volume") is None) != (kwargs.get("step_value") is None)
            ):
                # The flame height and heater stage are written together, but are
                # only readable in manual mode. Switch first, then change one.
                await session.write_control(protocol.power_command(current, True))
                data = await session.settle(
                    "control", lambda state: state.mode == protocol.MODE_MANUAL
                )
                current = data.control
                if current.mode != protocol.MODE_MANUAL:
                    raise FaberError("fireplace did not switch to manual mode")
            command = protocol.build_control_command(current, **kwargs)  # type: ignore[arg-type]
            await session.write_control(command)
            if kwargs.get("mode") == protocol.MODE_RESET:
                await asyncio.sleep(RESET_SETTLE_TIME)
                data = await session.read_all()
            else:
                # Starting, stopping or changing mode can also switch the mood.
                data = await session.settle(
                    "control",
                    lambda state: _matches(state, kwargs),
                    "flame_status",
                    "effect",
                )
            _LOGGER.debug(
                "Control updated (%s), fireplace reports %s",
                kwargs,
                data.control.raw.hex(" "),
            )
            return data

    async def async_set_power(self, on: bool) -> protocol.FaberData:
        """Switch the fireplace and return the state it reports afterwards."""
        async with self._paired_session() as session:
            current = await session.read_state()
            if current.control_disabled:
                raise FaberControlDisabledError("fireplace has disabled remote control")
            if current.is_on == on:
                return await session.refresh("control", "flame_status")
            await session.write_control(protocol.power_command(current, on))
            data = await session.settle(
                "control", lambda state: state.is_on == on, "flame_status", "effect"
            )
            _LOGGER.debug(
                "Power %s, fireplace reports %s", on, data.control.raw.hex(" ")
            )
            return data

    async def async_update_energy_saving(self, **kwargs: object) -> protocol.FaberData:
        """Update energy saving settings (0504) and return the new state."""
        async with self._paired_session() as session:
            current = await session.read_energy_saving()
            command = protocol.energy_saving_command(current, **kwargs)  # type: ignore[arg-type]
            await session.write_energy_saving(command)
            return await session.settle(
                "energy_saving", lambda state: _matches(state, kwargs)
            )

    async def async_set_heater(self, level: int) -> protocol.FaberData:
        """Set the electric heater stage (0=uit, 1=min, 2=max) in manual mode."""
        if level == protocol.HEATER_LEVELS["off"]:
            async with self._paired_session() as session:
                data = await session.refresh("control")
            if not data.control.is_on:
                return data  # already off; do not start the fire
        return await self.async_update_control(
            mode=protocol.MODE_MANUAL, step_value=level
        )

    async def async_update_effect(self, **kwargs: object) -> protocol.FaberData:
        """Update effect control settings (0801) and return the new state."""
        async with self._paired_session() as session:
            current = await session.read_effect_control()
            command = protocol.build_effect_control_command(current.raw, **kwargs)  # type: ignore[arg-type]
            await session.write_effect_control(command)
            expected = dict(kwargs)
            if "enabled" in expected:
                expected["mood_enabled"] = expected.pop("enabled")
            # A theme can bring its own zone intensities.
            return await session.settle(
                "effect", lambda state: _matches(state, expected), "global_setting"
            )

    async def async_update_global_setting(
        self, field: str, value: int
    ) -> protocol.FaberData:
        """Update one beleving global setting (audio/strip intensity) via 8001."""
        async with self._paired_session() as session:
            await session.vcc_request(
                protocol.CMD_BELEVING_GLOBALSETTING,
                protocol.build_global_setting_command(field, value),
            )
            return await session.settle(
                "global_setting", lambda state: _matches(state, {field: value})
            )

    async def async_set_zone_light(
        self,
        zone: str,
        *,
        colors: dict[str, tuple[int, int, int]] | None = None,
        brightness_pct: int | None = None,
    ) -> protocol.FaberData:
        """Set a zone intensity and/or the colors of all zones (Personaliseren)."""
        field = protocol.ZONE_STRIP_COMMANDS[zone][2]
        async with self._paired_session() as session:
            if brightness_pct is not None and field is not None:
                await session.vcc_request(
                    protocol.CMD_BELEVING_GLOBALSETTING,
                    protocol.build_global_setting_command(field, brightness_pct),
                )
            for color_zone, rgb in (colors or {}).items():
                command_id, pixel_count, _ = protocol.ZONE_STRIP_COMMANDS[color_zone]
                await session.vcc_request(
                    command_id,
                    protocol.build_strip_payload(rgb, pixel_count=pixel_count),
                )
            current = await session.read_effect_control()
            if colors:
                # Like the app: custom colors only show in a custom mood.
                await session.write_effect_control(
                    protocol.build_effect_control_command(
                        current.raw, mood_id=self._custom_mood_id, enabled=True
                    )
                )
            elif brightness_pct and not current.mood_enabled:
                await session.write_effect_control(
                    protocol.build_effect_control_command(current.raw, enabled=True)
                )
            if colors:
                return await session.settle(
                    "effect",
                    lambda state: (
                        state.mood_enabled and state.mood_id == self._custom_mood_id
                    ),
                    "global_setting",
                )
            if field is not None:
                return await session.settle(
                    "global_setting",
                    lambda state: _matches(state, {field: brightness_pct}),
                    "effect",
                )
            return await session.refresh("effect")

    async def async_set_fp_setting(self, name: str, value: int) -> protocol.FaberData:
        """Change one of the electric fireplace settings in FP_SETTINGS."""
        async with self._paired_session() as session:
            await session.vcc_request(
                protocol.CMD_FPCONFIG_SETTING,
                protocol.build_fp_setting_command(name, value),
            )
            return await session.settle(
                "fp_config", lambda state: _matches(state, {name: value})
            )

    async def async_update_room_limit(self, **kwargs: object) -> protocol.FaberData:
        """Update the maximum room temperature (0703)."""
        async with self._paired_session() as session:
            current = await session.read(
                protocol.CHAR_ROOM_LIMIT, protocol.parse_room_limit
            )
            await session.write(
                protocol.CHAR_ROOM_LIMIT,
                protocol.room_limit_command(current, **kwargs),  # type: ignore[arg-type]
            )
            return await session.settle(
                "room_limit", lambda state: _matches(state, kwargs)
            )

    async def async_update_calibration(self, **kwargs: object) -> protocol.FaberData:
        """Update the room sensor offsets (0702)."""
        async with self._paired_session() as session:
            current = await session.read(
                protocol.CHAR_CALIBRATION, protocol.parse_calibration
            )
            await session.write(
                protocol.CHAR_CALIBRATION,
                protocol.calibration_command(current, **kwargs),  # type: ignore[arg-type]
            )
            return await session.settle(
                "calibration", lambda state: _matches(state, kwargs)
            )

    async def async_set_thermostat_allowed(self, allowed: bool) -> protocol.FaberData:
        """Release or block thermostat mode; blocking also blocks the schedule."""
        async with self._paired_session() as session:
            current = await session.read(
                protocol.CHAR_SCHEDULE, protocol.parse_schedule
            )
            if current.thermostat_allowed != allowed:
                await session.write(
                    protocol.CHAR_SCHEDULE,
                    protocol.schedule_command(current, privilege=int(allowed)),
                )
                # Blocking it can also end the current mode.
                return await session.settle(
                    "schedule",
                    lambda state: state.thermostat_allowed == allowed,
                    "control",
                )
            return await session.refresh("schedule")

    async def async_set_schedule_allowed(self, allowed: bool) -> protocol.FaberData:
        """Release or block the weekly schedule."""
        async with self._paired_session() as session:
            current = await session.read(
                protocol.CHAR_SCHEDULE, protocol.parse_schedule
            )
            if allowed and not current.thermostat_allowed:
                raise FaberError("allow the thermostat first")
            if current.schedule_allowed != allowed:
                await session.write(
                    protocol.CHAR_SCHEDULE,
                    protocol.schedule_command(current, privilege=2 if allowed else 1),
                )
                # Blocking it can also end the current mode.
                return await session.settle(
                    "schedule",
                    lambda state: state.schedule_allowed == allowed,
                    "control",
                )
            return await session.refresh("schedule")

    async def async_set_schedule_day(
        self, day: int, points: bytes
    ) -> protocol.FaberData:
        """Replace the schedule of one day (0 = Sunday)."""
        async with self._paired_session() as session:
            current = await session.read(
                protocol.CHAR_SCHEDULE, protocol.parse_schedule
            )
            await session.write(
                protocol.CHAR_SCHEDULE,
                protocol.schedule_command(current, day=day, points=points),
            )
            expected = protocol.schedule_command(current, day=day, points=points)[4:]
            return await session.settle(
                "schedule", lambda state: state.raw[4:] == expected
            )

    async def async_set_clock(self, now: datetime) -> protocol.FaberData:
        """Set the clock that the weekly schedule runs on."""
        async with self._paired_session() as session:
            await session.write(protocol.CHAR_CLOCK, protocol.clock_command(now))
            return await session.refresh()

    async def async_set_fog_balance(self, value: int) -> protocol.FaberData:
        """Set the fog balance (Mist balans, -50..50)."""
        async with self._paired_session() as session:
            for command in protocol.build_fog_balance_commands(value):
                await session.vcc_request(protocol.CMD_FPCONFIG_TRANSDUCER, command)
            return await session.settle("fog_balance", lambda state: state == value)

    async def async_set_rc_heat(self, level: int) -> protocol.FaberData:
        """Set the heating level used by the remote control (1=low, 2=high)."""
        async with self._paired_session() as session:
            current = await session.read_fp_config()
            await session.vcc_request(
                protocol.CMD_FPCONFIG_SETTING,
                protocol.build_rc_heat_command(current, level),
            )
            return await session.settle(
                "fp_config", lambda state: state.rc_heat_high == (level == 2)
            )

    async def async_pair(self) -> str:
        """Enroll this client; the fireplace must be in pairing mode."""
        async with self._session() as session:
            secret = await session.pair()
            if secret is None:
                raise FaberNotPairedError("fireplace is not in pairing mode")
            self._secret = secret
            await self._close()  # the open session still counts as unpaired
            return secret.hex()
