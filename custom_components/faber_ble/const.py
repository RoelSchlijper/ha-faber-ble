"""Constants for the Faber fireplace integration."""

from datetime import timedelta

DOMAIN = "faber_ble"
DEFAULT_NAME = "Faber Fireplace"

CONF_APP_ID = "app_id"
CONF_CONTROL_SECRET = "control_secret"

# Name this client reports to the fireplace when it connects.
CLIENT_NAME = "HomeAssistant"

# Polls reuse one open connection. The Faber app may not connect while it is open.
UPDATE_INTERVAL = timedelta(seconds=60)

# Pairing made with the standalone test tool; imported once during setup.
LEGACY_STATE_FILE = "faber_state.json"
