"""Wire protocol of the Faber ITC fireplace controller.

Pure functions only: no Bluetooth and no Home Assistant imports.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
import re
import secrets
import struct


def _uuid(short: str) -> str:
    return f"4661{short}-6265-5769-7454-726f6e696373"


CHAR_ENCRYPTION = _uuid("0001")
CHAR_IDENTIFICATION = _uuid("0201")
CHAR_CLOCK = _uuid("0203")
CHAR_ERRORS = _uuid("0206")
CHAR_MAINTENANCE = _uuid("0502")
CHAR_ENERGY_SAVING = _uuid("0504")
CHAR_FIRE_CONTROL = _uuid("0601")
CHAR_FLAME_STATUS = _uuid("0602")
CHAR_SCHEDULE = _uuid("0603")
CHAR_CLIMATE = _uuid("0701")
CHAR_CALIBRATION = _uuid("0702")
CHAR_ROOM_LIMIT = _uuid("0703")
CHAR_EFFECT_CONTROL = _uuid("0801")
CHAR_COMM_CHANNEL = _uuid("8001")

DEFAULT_KEY = 0x12345678
PRIVATE_KEY = 0xFABEEBAF
_MASK32 = 0xFFFFFFFF

CMD_SESSION = 0x4430
CMD_PAIR = 0x4432

MODE_OFF = 0
MODE_STANDBY = 1
MODE_MANUAL = 2
MODE_PATTERN = 3
MODE_THERMOSTAT = 4
MODE_SIMULATE = 5
MODE_RESET = 63

MODE_NAMES = {
    MODE_OFF: "off",
    MODE_STANDBY: "standby",
    MODE_MANUAL: "manual",
    MODE_PATTERN: "pattern",
    MODE_THERMOSTAT: "thermostat",
    MODE_SIMULATE: "simulate",
}
SELECTABLE_MODES = {
    "off": MODE_OFF,
    "standby": MODE_STANDBY,
    "manual": MODE_MANUAL,
    "pattern": MODE_PATTERN,
    "thermostat": MODE_THERMOSTAT,
}

PATTERN_NAMES = {
    0: "constant",
    1: "campfire",
    2: "eco",
    3: "relaxed",
    4: "party",
}
PATTERN_IDS = {name: pid for pid, name in PATTERN_NAMES.items()}

# Electric fireplace (e-MatriX) heater stages, written to 0601 byte 4
# (StepValue) in manual mode: 0 = uit, 1 = min, 2 = max.
HEATER_LEVELS = {"off": 0, "low": 1, "high": 2}
HEATER_NAMES = {level: name for name, level in HEATER_LEVELS.items()}

# Preset mood themes (Sfeerthemas) selectable via characteristic 0801.
# RGB set when LED strips / flame RGB are connected, yellow set otherwise.
MOOD_RGB_IDS = [200002, 200003, 200004, 200015, 200031, 200034, 200042, 200043, 200048]
MOOD_YELLOW_IDS = [200032, 200003, 200033, 200005, 200049]

# Names of the RGB mood themes as shown in the Faber app, keyed by mood ID.
# The yellow themes have no known names except 200003, so they keep the
# generic theme_1..theme_5 labels in the select entity.
MOOD_THEME_NAMES = {
    200002: "woud",
    200003: "kampvuur",
    200004: "strand",
    200015: "relax",
    200031: "kustlijn",
    200034: "woestijn",
    200042: "party",
    200043: "grafiti",
    200048: "mindful",
}

# Virtual comm channel (8001) command IDs used by the electric mood lighting.
CMD_BELEVING_GLOBALSETTING = 3632
CMD_BELEVING_CONFIG = 3664
CMD_BELEVING_STRIP1 = 3652
CMD_BELEVING_STRIP2 = 3654
CMD_BELEVING_STRIP3 = 3656
CMD_BELEVING_STRIP4 = 3658
CMD_BELEVING_FIRELED = 3680

# Virtual comm channel command IDs for the electric fireplace settings.
CMD_FPCONFIG_SETTING = 24624
CMD_FPCONFIG_TRANSDUCER = 24626

# Firmware 0028 added the heating timer and the water hardness.
FIRMWARE_HEATING_TIMER = 40
DEFAULT_HEATING_TIMER = 9
DEFAULT_MAX_ROOM_TEMPERATURE = 31.0

# Single settings in EH_FPCONFIG_SETTING: name -> (write mask, byte index)
FP_SETTINGS = {
    "fog_height": (0x01, 2),
    "heating_follows_flame": (0x10, 5),
    "water_hardness": (0x80, 9),
}

# Weekly schedule (0603): four points a day, starting on Sunday.
SCHEDULE_LENGTH = 116
SCHEDULE_POINTS = 4
WEEKDAYS = (
    "sunday",
    "monday",
    "tuesday",
    "wednesday",
    "thursday",
    "friday",
    "saturday",
)
TRANSDUCER_MASTER = 0
TRANSDUCER_SLAVE = 1

# Heating level used when heating is switched on with the remote control.
RC_HEAT_LEVELS = {"low": 1, "high": 2}

# Custom moods ("My mood") have both top bits set; presets do not.
CUSTOM_MOOD_FLAGS = 0xC0000000
CUSTOM_MOOD_RANGE = 536870896

# Personaliseren zones: name -> (VCC command, pixel count, global setting field)
ZONE_STRIP_COMMANDS = {
    "bottom": (CMD_BELEVING_STRIP1, 24, "strip1"),
    "top": (CMD_BELEVING_STRIP2, 24, "strip2"),
    "ground": (CMD_BELEVING_STRIP3, 24, "strip3"),
    "aux": (CMD_BELEVING_STRIP4, 24, "strip4"),
    "flame": (CMD_BELEVING_FIRELED, 12, None),
}

FLAME_STATE_NAMES = {
    0: "off",
    1: "standby",
    2: "starting",
    3: "on",
    4: "stopping",
    5: "flushing",
    6: "cool_down",
}

RUNNING_MODE_NAMES = {
    0: "not_supported",
    3: "run",
    4: "alarm",
    7: "diagnose",
    8: "sw_loading",
    255: "test",
}

CONTROL_LENGTH = 22
ENERGY_SAVING_LENGTH = 6
SECRET_LENGTH = 8
EMPTY_SECRET = bytes(SECRET_LENGTH)


class ProtocolError(Exception):
    """The fireplace sent something that does not match the protocol."""


@dataclass(frozen=True, slots=True)
class FireplaceState:
    """Decoded contents of the fireplace control characteristic (0601)."""

    raw: bytes

    @property
    def mode(self) -> int:
        """Return the numeric fireplace mode."""
        return self.raw[0] & 0x3F

    @property
    def mode_name(self) -> str | None:
        """Return the mode name, or None for an unknown mode."""
        return MODE_NAMES.get(self.mode)

    @property
    def is_on(self) -> bool:
        """Return True when the fireplace is burning in any mode."""
        return self.mode not in (MODE_OFF, MODE_STANDBY)

    @property
    def control_disabled(self) -> bool:
        """Return True when the fireplace currently refuses control."""
        return bool(self.raw[0] & 0xC0)

    @property
    def sub_mode(self) -> int:
        """Return the sub-mode byte."""
        return self.raw[1]

    @property
    def volume(self) -> int | None:
        """Return the flame volume (0-100) when in manual mode."""
        if self.mode != MODE_MANUAL:
            return None
        return self.raw[5]

    @property
    def step_value(self) -> int | None:
        """Return the raw step burner value when in manual mode."""
        if self.mode != MODE_MANUAL:
            return None
        return self.raw[4]

    @property
    def heater_name(self) -> str | None:
        """Return the electric heater stage name (off/low/high)."""
        if self.mode == MODE_OFF:
            return "off"
        if self.step_value is None:
            return None
        return HEATER_NAMES.get(self.step_value)

    @property
    def thermostat_setpoint(self) -> float | None:
        """Return the thermostat target temperature in °C when in thermostat mode."""
        if self.mode != MODE_THERMOSTAT:
            return None
        return round(struct.unpack_from(">h", self.raw, 4)[0] * 0.01, 2)

    @property
    def thermostat_program_enabled(self) -> bool | None:
        """Return whether the clock thermostat program is active in thermostat mode."""
        if self.mode != MODE_THERMOSTAT:
            return None
        return bool(self.raw[1] & 0x01)

    @property
    def flame_shape(self) -> int:
        """Return the flame shape byte."""
        return self.raw[6]

    @property
    def pattern_id(self) -> int:
        """Return the numeric flame pattern ID."""
        return self.raw[7]

    @property
    def pattern_name(self) -> str | None:
        """Return the flame pattern name, or None if unknown."""
        return PATTERN_NAMES.get(self.pattern_id)

    @property
    def running_mode(self) -> int:
        """Return the controller running mode."""
        return self.raw[14]

    @property
    def running_mode_name(self) -> str | None:
        """Return the controller running mode name."""
        return RUNNING_MODE_NAMES.get(self.running_mode)

    @property
    def flame_width_steps(self) -> int:
        """Return the flame width steps byte."""
        return self.raw[17]


@dataclass(frozen=True, slots=True)
class FlameStatusState:
    """Decoded contents of the flame status characteristic (0602)."""

    flame_state: int
    status_flags: int

    @property
    def flame_state_name(self) -> str | None:
        """Return the flame state name."""
        return FLAME_STATE_NAMES.get(self.flame_state)

    @property
    def flame(self) -> bool:
        """Return True if a flame is detected."""
        return bool(self.status_flags & (1 << 0))

    @property
    def maintenance_expired(self) -> bool:
        """Return True if maintenance is due."""
        return bool(self.status_flags & (1 << 4))

    @property
    def warning(self) -> bool:
        """Return True if a warning is active."""
        return bool(self.status_flags & (1 << 5))

    @property
    def no_start_warning(self) -> bool:
        """Return True if a no-start warning is active."""
        return bool(self.status_flags & (1 << 6))

    @property
    def error(self) -> bool:
        """Return True if an error is active."""
        return bool(self.status_flags & (1 << 7))


@dataclass(frozen=True, slots=True)
class ClimateState:
    """Decoded contents of the room climate characteristic (0701)."""

    temperature: float | None
    humidity: float | None
    pressure: float | None
    air_quality: int | None


@dataclass(frozen=True, slots=True)
class MaintenanceState:
    """Decoded contents of the maintenance characteristic (0502)."""

    maintenance_date: date | None
    burning_hours: int | None


@dataclass(frozen=True, slots=True)
class EnergySavingState:
    """Decoded contents of the energy saving settings characteristic (0504)."""

    raw: bytes

    @property
    def presence_timeout(self) -> int:
        """Return presence timeout in hours (0 means disabled)."""
        return self.raw[0]

    @property
    def presence_detection(self) -> bool:
        """Return True if presence detection is enabled."""
        return self.raw[0] != 0

    @property
    def interaction_timeout(self) -> int:
        """Return interaction timeout in hours (0 means disabled)."""
        return self.raw[1]

    @property
    def open_window_detection(self) -> bool:
        """Return True if open window detection is enabled."""
        return bool(self.raw[2] & 0x01)

    @property
    def open_window_temp_drop(self) -> float:
        """Return open window trigger temperature drop in °C."""
        return round(struct.unpack_from(">h", self.raw, 3)[0] * 0.01, 2)

    @property
    def open_window_drop_time(self) -> int:
        """Return open window trigger drop time in minutes."""
        return self.raw[5] & 0x7F

    @property
    def heating_timer(self) -> int:
        """Return the electric heating switch-off time in hours (0 = disabled)."""
        return self.raw[2] >> 2


@dataclass(frozen=True, slots=True)
class ErrorState:
    """Decoded contents of the active and history errors characteristic (0206)."""

    active_errors: tuple[int, ...]
    history_errors: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class EffectControlState:
    """Decoded contents of the effect control characteristic (0801)."""

    raw: bytes
    detected_effects: int
    mood_id: int
    mood_enabled: bool
    mood_intensity: int
    mood_intensity_steps: int
    auto_start: bool
    mood_name: str

    @property
    def bed_basic_connected(self) -> bool:
        """Return True if the ash bed basic lighting is connected."""
        return bool(self.detected_effects & 0x10)

    @property
    def spot_basic_connected(self) -> bool:
        """Return True if the spot basic lighting is connected."""
        return bool(self.detected_effects & 0x20)

    @property
    def strip1_connected(self) -> bool:
        """Return True if strip 1 (bottom light) is connected."""
        return bool(self.detected_effects & 0x40)

    @property
    def strip2_connected(self) -> bool:
        """Return True if strip 2 (top light) is connected."""
        return bool(self.detected_effects & 0x80)

    @property
    def strip3_connected(self) -> bool:
        """Return True if strip 3 (ground light) is connected."""
        return bool(self.detected_effects & 0x100)

    @property
    def strip4_connected(self) -> bool:
        """Return True if strip 4 (aux light) is connected."""
        return bool(self.detected_effects & 0x200)

    @property
    def audio_connected(self) -> bool:
        """Return True if the audio (crackling sound) module is connected."""
        return bool(self.detected_effects & 0x400)

    @property
    def fire_led_connected(self) -> bool:
        """Return True if the RGB flame LED is connected."""
        return bool(self.detected_effects & 0x800)

    @property
    def has_beleving_hardware(self) -> bool:
        """Return True if any mood lighting / audio hardware is present."""
        return bool(self.detected_effects & 0xFF0)


@dataclass(frozen=True, slots=True)
class BelevingConfigState:
    """Decoded CMD_CTRL_BELEVING_CONFIG response (virtual comm channel)."""

    configured_effects: int
    fp_type: int

    @property
    def model(self) -> str | None:
        """Return the electric fireplace model (800/1050/1300)."""
        return {0: "1050", 1: "1300", 2: "800"}.get(self.fp_type)

    @property
    def strip1_used(self) -> bool:
        """Return True if strip 1 is configured."""
        return bool(self.configured_effects & 0x01)

    @property
    def strip2_used(self) -> bool:
        """Return True if strip 2 is configured."""
        return bool(self.configured_effects & 0x02)

    @property
    def strip3_used(self) -> bool:
        """Return True if strip 3 is configured."""
        return bool(self.configured_effects & 0x04)

    @property
    def strip4_used(self) -> bool:
        """Return True if strip 4 is configured."""
        return bool(self.configured_effects & 0x08)

    @property
    def audio_used(self) -> bool:
        """Return True if audio is configured."""
        return bool(self.configured_effects & 0x10)


@dataclass(frozen=True, slots=True)
class GlobalSettingState:
    """Decoded CMD_CTRL_BELEVING_GLOBALSETTING response (0-100 intensities)."""

    bed_basic: int
    spot_basic: int
    strip1: int
    strip2: int
    strip3: int
    strip4: int
    audio_volume: int


@dataclass(frozen=True, slots=True)
class FpConfigState:
    """Decoded EH_FPCONFIG_SETTING response (electric fireplace settings)."""

    fog_height: int
    rc_heat_high: bool
    transducers_max: bool
    heating_follows_flame: bool
    water_hardness: int


@dataclass(frozen=True, slots=True)
class RoomLimitState:
    """Decoded contents of the maximum room temperature characteristic (0703)."""

    enabled: bool
    temperature: float


@dataclass(frozen=True, slots=True)
class CalibrationState:
    """Decoded contents of the room sensor calibration characteristic (0702)."""

    raw: bytes

    @property
    def temperature_offset(self) -> float:
        """Return the room temperature offset in °C."""
        return struct.unpack_from(">h", self.raw, 0)[0] / 100

    @property
    def humidity_offset(self) -> float:
        """Return the humidity offset in percentage points."""
        return struct.unpack_from(">h", self.raw, 2)[0] / 100


@dataclass(frozen=True, slots=True)
class ScheduleState:
    """Decoded contents of the clock thermostat characteristic (0603)."""

    raw: bytes

    @property
    def thermostat_allowed(self) -> bool:
        """Return True when thermostat mode is released."""
        return self.raw[0] in (1, 2)

    @property
    def schedule_allowed(self) -> bool:
        """Return True when the clock thermostat is released."""
        return self.raw[0] == 2

    def day(self, day: int) -> str:
        """Return the points of a day (0 = Sunday) as '07:00 20.5, ...'."""
        points = []
        for index in range(SCHEDULE_POINTS):
            offset = 4 + 4 * (day * SCHEDULE_POINTS + index)
            setpoint, hour, minute = struct.unpack_from(">HBB", self.raw, offset)
            points.append(f"{hour:02d}:{minute:02d} {setpoint / 100:g}")
        return ", ".join(points)


@dataclass(frozen=True, slots=True)
class FaberData:
    """Aggregated state read from all fireplace characteristics."""

    control: FireplaceState
    flame_status: FlameStatusState | None = None
    climate: ClimateState | None = None
    maintenance: MaintenanceState | None = None
    energy_saving: EnergySavingState | None = None
    errors: ErrorState | None = None
    effect: EffectControlState | None = None
    beleving_config: BelevingConfigState | None = None
    global_setting: GlobalSettingState | None = None
    fp_config: FpConfigState | None = None
    fog_balance: int | None = None
    firmware: int | None = None
    room_limit: RoomLimitState | None = None
    calibration: CalibrationState | None = None
    schedule: ScheduleState | None = None

    @property
    def has_heating_timer(self) -> bool:
        """Return True if the firmware has the heating timer and water hardness."""
        return (
            self.fp_config is not None
            and self.firmware is not None
            and self.firmware >= FIRMWARE_HEATING_TIMER
        )

    @property
    def is_electric_model(self) -> bool:
        """Return True when the fireplace answered as an electric model."""
        return self.beleving_config is not None and self.beleving_config.model is not None


# Cipher -------------------------------------------------------------------


def _rotr(value: int, count: int) -> int:
    count &= 31
    value &= _MASK32
    return ((value >> count) | (value << (32 - count))) & _MASK32


def _xor(data: bytes) -> int:
    result = 0
    for byte in data:
        result ^= byte
    return result


def _crypt(data: bytes, private_key: int, public_key: int, random_byte: int) -> bytes:
    """Apply the symmetric stream cipher; the same call encrypts and decrypts."""
    mask = public_key ^ (random_byte * 0x01010101)
    step = (mask & 0x1F) or 1
    key = _rotr(private_key, step)
    out = bytearray(data)
    for index in range(len(out)):
        lane = index & 3
        if index and lane == 0:
            key = _rotr(key, step)
        shift = (3 - lane) * 8
        out[index] ^= ((key ^ mask) >> shift) & 0xFF
    return bytes(out)


def encrypt_packet(plain: bytes, key: int) -> bytes:
    """Frame and encrypt a packet: 0x00, random byte, encrypted(data + checksum)."""
    random_byte = secrets.randbelow(256)
    checksum = random_byte ^ _xor(plain)
    body = _crypt(plain + bytes([checksum]), PRIVATE_KEY, key, random_byte)
    return bytes([0, random_byte]) + body


def decrypt_packet(packet: bytes, key: int) -> bytes:
    """Decrypt a packet and verify its checksum."""
    if len(packet) < 3:
        raise ProtocolError(f"packet too short: {len(packet)} bytes")
    body = _crypt(packet[2:], PRIVATE_KEY, key, packet[1])
    if body[-1] != packet[0] ^ packet[1] ^ _xor(body[:-1]):
        raise ProtocolError("packet checksum mismatch")
    return body[:-1]


def _encrypt_key(random: int, key: int) -> int:
    return _rotr(key, (random & 0x1F) or 1) ^ random


def _decrypt_key(random: int, key: int) -> int:
    return _rotr(key ^ random, 32 - ((random & 0x1F) or 1))


def _encrypt_secret(random: int, secret: bytes) -> bytes:
    return struct.pack(
        ">II", *(_encrypt_key(random, part) for part in struct.unpack(">II", secret))
    )


def _decrypt_secret(random: int, secret: bytes) -> bytes:
    return struct.pack(
        ">II", *(_decrypt_key(random, part) for part in struct.unpack(">II", secret))
    )


# Handshake ----------------------------------------------------------------


def _check_response(response: bytes, command: int, length: int) -> None:
    if len(response) < length:
        raise ProtocolError(f"response too short: {len(response)} bytes")
    received = struct.unpack_from(">H", response)[0]
    if received != command + 1:
        raise ProtocolError(f"unexpected response 0x{received:04X}")


def session_request(app_id: bytes, secret: bytes, random: int, name: str) -> bytes:
    """Build the request that opens a session."""
    encrypted_id = _crypt(app_id[:6], *struct.unpack_from(">II", app_id, 6), 0)
    # The stored secret is wrapped with key 0, exactly as the official app does.
    wrapped = _encrypt_secret(random, _decrypt_secret(0, secret))
    return (
        struct.pack(">HIBB", CMD_SESSION, random, 1, 0)
        + encrypted_id
        + wrapped
        + name.encode()[:32]
    )


def parse_session_response(response: bytes, random: int) -> tuple[bool, int]:
    """Return whether this client is paired, and the session key."""
    _check_response(response, CMD_SESSION, 8)
    session_key = _decrypt_key(random, struct.unpack_from(">I", response, 4)[0])
    return bool(response[3] & 1), session_key


def pair_request(random: int) -> bytes:
    """Build the request that enrolls this client."""
    return struct.pack(">HI", CMD_PAIR, random)


def parse_pair_response(response: bytes, random: int) -> bytes | None:
    """Return the control secret to store, or None if pairing was refused."""
    _check_response(response, CMD_PAIR, 4)
    if not response[3] & 1:
        return None
    _check_response(response, CMD_PAIR, 4 + SECRET_LENGTH)
    secret = _decrypt_secret(random, response[4 : 4 + SECRET_LENGTH])
    return _encrypt_secret(0, secret)


# Decoders -----------------------------------------------------------------


def parse_control(data: bytes) -> FireplaceState:
    """Decode the fireplace control characteristic (0601)."""
    if len(data) < CONTROL_LENGTH:
        raise ProtocolError(f"control data too short: {len(data)} bytes")
    return FireplaceState(bytes(data))


def parse_flame_status(data: bytes) -> FlameStatusState:
    """Decode the flame status characteristic (0602)."""
    if len(data) < 2:
        raise ProtocolError(f"flame status data too short: {len(data)} bytes")
    return FlameStatusState(flame_state=data[0], status_flags=data[1])


def parse_climate(data: bytes) -> ClimateState:
    """Decode the room climate characteristic (0701)."""
    if len(data) < 9:
        raise ProtocolError(f"climate data too short: {len(data)} bytes")
    flags = data[0]
    temp_raw, hum_raw, press_raw, aq_raw = struct.unpack_from(">hhhh", data, 1)
    return ClimateState(
        temperature=round(temp_raw * 0.01, 2) if (flags & 1) else None,
        humidity=round(hum_raw * 0.01, 2) if (flags & 2) else None,
        pressure=round(press_raw * 0.1, 1) if (flags & 4) else None,
        air_quality=aq_raw if (flags & 8) else None,
    )


def parse_maintenance(data: bytes) -> MaintenanceState:
    """Decode the maintenance characteristic (0502)."""
    if len(data) < 6:
        raise ProtocolError(f"maintenance data too short: {len(data)} bytes")
    year, month, day, hours = struct.unpack_from(">hBBH", data, 0)
    try:
        maint_date = date(year, month, day) if year > 0 else None
    except ValueError:
        maint_date = None
    return MaintenanceState(
        maintenance_date=maint_date,
        burning_hours=hours if hours > 0 else None,
    )


def parse_energy_saving(data: bytes) -> EnergySavingState:
    """Decode the energy saving settings characteristic (0504)."""
    if len(data) < ENERGY_SAVING_LENGTH:
        raise ProtocolError(f"energy saving data too short: {len(data)} bytes")
    return EnergySavingState(bytes(data))


def parse_errors(data: bytes) -> ErrorState:
    """Decode the active and history errors characteristic (0206)."""
    if len(data) < 122:
        raise ProtocolError(f"error list data too short: {len(data)} bytes")
    history = tuple(
        code
        for code in struct.unpack_from(">60H", data, 2)
        if code != 0
    )
    active_count = max(0, (len(data) - 122) // 2)
    active = tuple(
        code
        for code in struct.unpack_from(f">{active_count}H", data, 122)
        if code != 0
    )
    return ErrorState(active_errors=active, history_errors=history)


# Command builders ---------------------------------------------------------


def build_control_command(
    current: FireplaceState,
    *,
    mode: int | None = None,
    volume: int | None = None,
    step_value: int | None = None,
    thermostat_setpoint: float | None = None,
    thermostat_program_enabled: bool | None = None,
    pattern_id: int | None = None,
    flame_shape: int | None = None,
    flame_width_steps: int | None = None,
) -> bytes:
    """Build a 22-byte fireplace control command for characteristic 0601."""
    target_mode = current.mode if mode is None else mode
    command = bytearray(CONTROL_LENGTH)
    command[0] = target_mode & 0x3F

    if target_mode == MODE_MANUAL:
        has_level = volume is not None or step_value is not None
        if has_level:
            # Bytes 4 and 5 only hold the heater stage and flame height in
            # manual mode; in other modes they mean something else.
            if current.mode != MODE_MANUAL and (volume is None or step_value is None):
                raise ProtocolError("flame level is only known in manual mode")
            command[1] = 0
            command[4] = (
                step_value if step_value is not None else current.raw[4]
            ) & 0xFF
            command[5] = (
                max(0, min(100, volume)) if volume is not None else current.raw[5]
            )
        else:
            command[1] = 0xFF  # no explicit flame level requested
    elif target_mode == MODE_THERMOSTAT:
        has_thermostat = (
            thermostat_setpoint is not None or thermostat_program_enabled is not None
        )
        if has_thermostat:
            prog = (
                thermostat_program_enabled
                if thermostat_program_enabled is not None
                else bool(current.thermostat_program_enabled)
            )
            command[1] = 1 if prog else 0
            sp = (
                thermostat_setpoint
                if thermostat_setpoint is not None
                else current.thermostat_setpoint
            )
            if sp is not None and sp >= 0:
                struct.pack_into(">I", command, 2, int(round(sp * 100)))
            else:
                command[2:6] = b"\xff\xff\xff\xff"
        else:
            command[1] = 0xFF
            command[2:6] = b"\xff\xff\xff\xff"

    command[6] = (current.flame_shape if flame_shape is None else flame_shape) & 0xFF
    command[7] = (current.pattern_id if pattern_id is None else pattern_id) & 0xFF
    command[15] = current.raw[15]  # remote configuration
    command[16] = 4  # flame volume steps, fixed in the app
    command[17] = (
        current.flame_width_steps if flame_width_steps is None else flame_width_steps
    ) & 0xFF
    return bytes(command)


def power_command(current: FireplaceState, on: bool) -> bytes:
    """Build the on/off command, carrying over the settings the app carries over."""
    return build_control_command(current, mode=MODE_MANUAL if on else MODE_OFF)


def energy_saving_command(
    current: EnergySavingState,
    *,
    open_window_detection: bool | None = None,
    presence_detection: bool | None = None,
    presence_timeout: int | None = None,
    interaction_timeout: int | None = None,
    open_window_temp_drop: float | None = None,
    open_window_drop_time: int | None = None,
    heating_timer: int | None = None,
) -> bytes:
    """Build a 6-byte energy saving settings command for characteristic 0504."""
    ow_enabled = (
        current.open_window_detection
        if open_window_detection is None
        else open_window_detection
    )
    ow_settings_changed = (
        open_window_temp_drop is not None or open_window_drop_time is not None
    )
    flags = (1 if ow_enabled else 0) | (2 if ow_settings_changed else 0)
    # The upper bits hold the electric heating switch-off time.
    timer = current.heating_timer if heating_timer is None else heating_timer
    flags |= max(0, min(31 if heating_timer is not None else 63, timer)) << 2

    pres_enabled = (
        current.presence_detection
        if presence_detection is None
        else presence_detection
    )
    pres_timeout = (
        (current.presence_timeout or 16)
        if presence_timeout is None
        else max(1, min(24, presence_timeout))
    )
    inter_timeout = (
        current.interaction_timeout
        if interaction_timeout is None
        else max(0, min(24, interaction_timeout))
    )
    temp_drop = (
        current.open_window_temp_drop
        if open_window_temp_drop is None
        else open_window_temp_drop
    )
    drop_time = (
        current.open_window_drop_time
        if open_window_drop_time is None
        else max(1, min(30, open_window_drop_time))
    )

    command = bytearray(ENERGY_SAVING_LENGTH)
    command[0] = pres_timeout if pres_enabled else 0
    command[1] = inter_timeout
    command[2] = flags
    struct.pack_into(">h", command, 3, int(round(temp_drop * 100)))
    command[5] = drop_time
    return bytes(command)


# Effect control (0801) ----------------------------------------------------


def decode_mood_id(data: bytes) -> int:
    """Decode the packed mood ID from bytes 5-8 of characteristic 0801."""
    raw = struct.unpack(">I", bytes(data[:4]))[0] if len(data) >= 4 else 0
    value = (raw >> 1) & 0x1FFFFFFF
    if data and data[0] & 0x80:
        value |= 0x80000000
    if data and data[0] & 0x40:
        value |= 0x40000000
    return value


def encode_mood_id(mood_id: int) -> bytes:
    """Encode a mood ID into the packed bytes 5-8 of characteristic 0801."""
    value = mood_id & 0xFFFFFFFF
    byte5 = (
        (0x80 if value & 0x80000000 else 0)
        | (0x40 if value & 0x40000000 else 0)
        | ((value >> 23) & 0x3F)
    )
    return bytes(
        [
            byte5,
            (value >> 15) & 0xFF,
            (value >> 7) & 0xFF,
            (value << 1) & 0xFE,
        ]
    )


def parse_effect_control(data: bytes) -> EffectControlState:
    """Decode the effect control characteristic (0801)."""
    if len(data) < 12:
        raise ProtocolError(f"effect control data too short: {len(data)} bytes")
    mood_name = ""
    if len(data) >= 40:
        mood_name = data[20:40].split(b"\x00")[0].decode("utf-8", errors="ignore")
    return EffectControlState(
        raw=bytes(data),
        detected_effects=struct.unpack_from(">H", data, 2)[0],
        mood_id=decode_mood_id(data[5:9]),
        mood_enabled=bool(data[8] & 0x01),
        mood_intensity=data[9] & 0x7F,
        mood_intensity_steps=data[10] & 0x7F,
        auto_start=bool(data[11] & 0x01),
        mood_name=mood_name,
    )


def build_effect_control_command(
    current_raw: bytes,
    *,
    mood_id: int | None = None,
    enabled: bool | None = None,
    mood_intensity: int | None = None,
    auto_start: bool | None = None,
    mood_name: str | None = None,
) -> bytes:
    """Build an effect control command for characteristic 0801.

    Bytes 1-4 (detected effects etc.) are carried over from the current
    state, exactly as the official app does. Electric models use the
    40-byte layout; shorter reads keep their original length.
    """
    length = 40 if len(current_raw) >= 40 else max(12, len(current_raw))
    command = bytearray(length)
    command[: min(length, len(current_raw))] = current_raw[:length]
    command[0] = 255  # write flags

    current = parse_effect_control(bytes(command))
    packed = bytearray(
        encode_mood_id(current.mood_id if mood_id is None else mood_id)
    )
    effective_enabled = current.mood_enabled if enabled is None else enabled
    packed[3] = (packed[3] & 0xFE) | (1 if effective_enabled else 0)
    command[5:9] = packed

    intensity = (
        current.mood_intensity if mood_intensity is None else mood_intensity
    )
    command[9] = max(0, min(100, intensity)) & 0x7F
    if not command[10] & 0x7F:
        command[10] = 4  # default mood intensity steps
    effective_auto_start = current.auto_start if auto_start is None else auto_start
    command[11] = (command[11] & 0xFE) | (1 if effective_auto_start else 0)

    if mood_name is not None and length >= 40:
        encoded = mood_name.encode()[:20]
        command[20:40] = encoded.ljust(20, b"\x00")
    return bytes(command)


# Virtual comm channel (8001) ----------------------------------------------


def build_vcc_frame(command_id: int, payload: bytes) -> bytes:
    """Build a virtual comm channel frame: uint16 command ID + payload."""
    return struct.pack(">H", command_id) + bytes(payload)


def parse_vcc_frame(data: bytes) -> tuple[int, bytes]:
    """Split a virtual comm channel frame into (command ID, payload)."""
    if len(data) < 2:
        raise ProtocolError(f"VCC frame too short: {len(data)} bytes")
    return struct.unpack_from(">H", data)[0], bytes(data[2:])


def parse_beleving_config(payload: bytes) -> BelevingConfigState:
    """Decode a CMD_CTRL_BELEVING_CONFIG response payload."""
    if len(payload) < 5:
        raise ProtocolError(f"beleving config too short: {len(payload)} bytes")
    return BelevingConfigState(
        configured_effects=payload[2], fp_type=payload[4]
    )


GLOBAL_SETTING_FIELDS = {
    "bed_basic": (0x01, 3),
    "spot_basic": (0x02, 5),
    "strip1": (0x04, 7),
    "strip2": (0x08, 9),
    "strip3": (0x10, 11),
    "strip4": (0x20, 13),
    "audio_volume": (0x40, 15),
}


def parse_global_setting(payload: bytes) -> GlobalSettingState:
    """Decode a CMD_CTRL_BELEVING_GLOBALSETTING response payload."""
    if len(payload) < 16:
        raise ProtocolError(f"global setting too short: {len(payload)} bytes")
    return GlobalSettingState(
        bed_basic=payload[3] & 0x7F,
        spot_basic=payload[5] & 0x7F,
        strip1=payload[7] & 0x7F,
        strip2=payload[9] & 0x7F,
        strip3=payload[11] & 0x7F,
        strip4=payload[13] & 0x7F,
        audio_volume=payload[15] & 0x7F,
    )


def build_global_setting_command(field: str, value: int) -> bytes:
    """Build a 16-byte global setting write payload for one field."""
    mask, index = GLOBAL_SETTING_FIELDS[field]
    command = bytearray(16)
    command[0] = mask
    command[index] = max(0, min(100, value)) & 0x7F
    return bytes(command)


def pack_color(red: int, green: int, blue: int) -> int:
    """Pack an RGB color into the strip's 3-3-2 color byte."""
    return (red & 0xE0) | ((green >> 3) & 0x1C) | ((blue >> 6) & 0x03)


def build_strip_payload(
    rgb: tuple[int, int, int], *, pixel_count: int = 24, live_edit: bool = False
) -> bytes:
    """Build a beleving strip payload (63 bytes, or 39 for the flame LED)."""
    size = 63 if pixel_count == 24 else 39
    command = bytearray(size)
    command[0] = 255  # write flags
    command[1] = 0x01 | (0x02 if live_edit else 0)  # OnOff [+ LiveEdit]
    command[2] = 100  # intensity base (max)
    # Bytes 4-5 are the transition ID; 0 is a solid color.
    packed = pack_color(*rgb)
    yellow_flame = pixel_count != 24 and packed == 240
    for index in range(pixel_count):
        offset = 16 + 2 * index
        if yellow_flame:
            command[offset - 1] = 7  # the flame LED has a separate yellow channel
        else:
            command[offset] = packed
    return bytes(command)


# Electric fireplace settings (virtual comm channel) ------------------------


def parse_fp_config(payload: bytes) -> FpConfigState:
    """Decode an EH_FPCONFIG_SETTING response payload."""
    if len(payload) != 16:
        raise ProtocolError(f"unexpected settings length: {len(payload)} bytes")
    return FpConfigState(
        fog_height=payload[2] & 0x7F,
        rc_heat_high=payload[3] & 0x0F == 2,
        transducers_max=payload[3] >> 4 == 2,
        heating_follows_flame=bool(payload[5] & 0x01),
        water_hardness=payload[9],
    )


def build_fp_setting_command(name: str, value: int) -> bytes:
    """Build the settings payload that changes only one of FP_SETTINGS."""
    mask, index = FP_SETTINGS[name]
    command = bytearray(16)
    command[0] = mask
    command[index] = value
    return bytes(command)


def build_rc_heat_command(current: FpConfigState, level: int) -> bytes:
    """Build the settings payload for the remote control heating level.

    The number of transducers shares the byte, so it is carried over.
    """
    command = bytearray(16)
    command[0] = 0x02
    command[3] = ((2 if current.transducers_max else 1) << 4) | (level & 0x0F)
    return bytes(command)


def build_transducer_read(sub_id: int) -> bytes:
    """Build the payload that reads one fog transducer."""
    return bytes([sub_id]) + bytes(15)


def parse_transducer(payload: bytes, sub_id: int) -> int:
    """Return the calibration (0-100) of one fog transducer."""
    if len(payload) != 16 or payload[0] != sub_id:
        raise ProtocolError("unexpected transducer response")
    return payload[4] & 0x7F


def decode_fog_balance(master: int, slave: int) -> int:
    """Combine both transducer calibrations into one balance (-50..50)."""
    if slave != 100:
        return (100 - slave) // 2
    return -((100 - master) // 2)


def build_fog_balance_commands(balance: int) -> tuple[bytes, bytes]:
    """Build the master and slave payloads for a fog balance (-50..50)."""
    balance = max(-50, min(50, balance))
    commands = []
    for sub_id, calibration in (
        (TRANSDUCER_MASTER, 100 + 2 * min(balance, 0)),
        (TRANSDUCER_SLAVE, 100 - 2 * max(balance, 0)),
    ):
        command = bytearray(16)
        command[0] = sub_id
        command[1] = 2  # write the calibration
        command[4] = calibration
        commands.append(bytes(command))
    return commands[0], commands[1]


# Room settings, schedule and clock -----------------------------------------


def parse_firmware(data: bytes) -> int:
    """Return the controller firmware version from characteristic 0201."""
    if len(data) < 7:
        raise ProtocolError(f"identification too short: {len(data)} bytes")
    return struct.unpack_from(">H", data, 5)[0] & 0x7FFF


def parse_room_limit(data: bytes) -> RoomLimitState:
    """Decode the maximum room temperature (0703)."""
    if len(data) < 3:
        raise ProtocolError(f"room limit too short: {len(data)} bytes")
    return RoomLimitState(
        enabled=bool(data[0] & 0x01),
        temperature=struct.unpack_from(">h", data, 1)[0] / 100,
    )


def room_limit_command(
    current: RoomLimitState,
    *,
    enabled: bool | None = None,
    temperature: float | None = None,
) -> bytes:
    """Build the maximum room temperature write (0703)."""
    if enabled is None:
        enabled = current.enabled
    if temperature is None:
        temperature = current.temperature
        if not 20 <= temperature <= 40:
            temperature = DEFAULT_MAX_ROOM_TEMPERATURE
    return struct.pack(">Bh", enabled, round(temperature * 100))


def parse_calibration(data: bytes) -> CalibrationState:
    """Decode the room sensor calibration (0702)."""
    if len(data) < 8:
        raise ProtocolError(f"calibration too short: {len(data)} bytes")
    return CalibrationState(bytes(data[:8]))


def calibration_command(
    current: CalibrationState,
    *,
    temperature_offset: float | None = None,
    humidity_offset: float | None = None,
) -> bytes:
    """Build the calibration write (0702); other offsets are carried over."""
    command = bytearray(current.raw)
    if temperature_offset is not None:
        struct.pack_into(">h", command, 0, round(temperature_offset * 100))
    if humidity_offset is not None:
        struct.pack_into(">h", command, 2, round(humidity_offset * 100))
    return bytes(command)


def parse_schedule(data: bytes) -> ScheduleState:
    """Decode the clock thermostat (0603)."""
    if len(data) != SCHEDULE_LENGTH:
        raise ProtocolError(f"unexpected schedule length: {len(data)} bytes")
    return ScheduleState(bytes(data))


def parse_schedule_day(text: str) -> bytes:
    """Encode '07:00 20.5, 09:00 17, ...'; raise ValueError if it is not valid."""
    parts = [part.strip() for part in text.split(",")]
    if len(parts) != SCHEDULE_POINTS:
        raise ValueError(f"exactly {SCHEDULE_POINTS} times are needed")
    result = b""
    previous = -1
    for part in parts:
        match = re.fullmatch(r"(\d{1,2}):(\d{2})\s+(\d{1,2}(?:\.\d+)?)", part)
        if match is None:
            raise ValueError(f"'{part}' is not a time and temperature")
        hour, minute, setpoint = int(match[1]), int(match[2]), float(match[3])
        if hour > 23 or minute > 59:
            raise ValueError(f"'{part}' has no valid time")
        if not 5 <= setpoint <= 30:
            raise ValueError(f"'{part}' is not between 5 and 30 degrees")
        if hour * 60 + minute <= previous:
            raise ValueError("the times must be in ascending order")
        previous = hour * 60 + minute
        result += struct.pack(">HBB", round(setpoint * 100), hour, minute)
    return result


def schedule_command(
    current: ScheduleState,
    *,
    privilege: int | None = None,
    day: int | None = None,
    points: bytes = b"",
) -> bytes:
    """Build the clock thermostat write (0603)."""
    command = bytearray(current.raw)
    command[1:4] = bytes(3)
    if privilege is not None:
        command[0] = privilege
    if day is not None:
        size = 4 * SCHEDULE_POINTS
        if len(points) != size:
            raise ProtocolError("a day needs four schedule points")
        command[4 + size * day : 4 + size * (day + 1)] = points
    return bytes(command)


def clock_command(now: datetime) -> bytes:
    """Build the clock write (0203) from a local, timezone-aware time."""
    dst = now.dst() or timedelta()
    standard_offset = (now.utcoffset() or timedelta()) - dst
    return struct.pack(
        ">HBBBBBBbB",
        now.year,
        now.month,
        now.day,
        now.isoweekday() % 7 + 1,  # Sunday is 1
        now.hour,
        now.minute,
        now.second,
        int(standard_offset.total_seconds() / 900),
        bool(dst),
    )
