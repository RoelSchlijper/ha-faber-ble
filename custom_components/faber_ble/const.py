"""Constants for the Faber fireplace integration."""

from datetime import timedelta

DOMAIN = "faber_ble"
DEFAULT_NAME = "Faber Fireplace"

CONF_APP_ID = "app_id"
CONF_CONTROL_SECRET = "control_secret"

# Name this client reports to the fireplace when it connects.
CLIENT_NAME = "HomeAssistant"

# Polls reuse one open connection. The Faber app may not connect while it is open.
DEFAULT_SCAN_INTERVAL = 60
MIN_SCAN_INTERVAL = 10
MAX_SCAN_INTERVAL = 300
UPDATE_INTERVAL = timedelta(seconds=DEFAULT_SCAN_INTERVAL)
# Refresh the fast-changing fields on every poll and everything every Nth poll.
FULL_POLL_EVERY = 5
FAST_POLL_FIELDS = ("control", "flame_status", "climate", "effect", "global_setting")

# Pairing made with the standalone test tool; imported once during setup.
LEGACY_STATE_FILE = "faber_state.json"
