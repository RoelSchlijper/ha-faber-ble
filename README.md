# Faber Fireplace (Bluetooth) for Home Assistant

[![CI](https://github.com/RoelSchlijper/ha-faber-ble/actions/workflows/validate.yml/badge.svg)](https://github.com/RoelSchlijper/ha-faber-ble/actions/workflows/validate.yml)
[![Latest Release](https://img.shields.io/github/v/release/RoelSchlijper/ha-faber-ble)](https://github.com/RoelSchlijper/ha-faber-ble/releases)
[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz/)
[![License: MIT](https://img.shields.io/github/license/RoelSchlijper/ha-faber-ble)](LICENSE)

Local Bluetooth LE custom integration for Faber fireplaces using the ITC V3 (Honeywell / WiTronics GFP) controller, such as the **Faber e-MatriX** series (800 / 1050 / 1300).

No cloud account or internet connection required — Home Assistant communicates directly with the fireplace over Bluetooth (including ESPHome Bluetooth proxies).

## Features

- **Power & mode control:** on/off switch, operating mode, climate/thermostat entity, electric heater stage (`off` / `low` / `high`), and flame height
- **Mood lighting & effects:** mood lighting on/off, preset mood themes (`Woud`, `Kampvuur`, `Strand`, `Relax`, `Kustlijn`, `Woestijn`, `Party`, `Grafiti`, `Mindful`), overall mood intensity, per-zone RGB lights (bottom, top, ground, aux, flame), ember bed & wood glow intensity, and crackling sound volume
- **Settings:** fog height & balance, heating follow/auto-off, open-window & presence detection, room temperature limit, sensor offsets, water hardness, weekly thermostat schedule, and clock sync
- **Diagnostics:** flame state, controller state, room climate sensors (temperature, humidity, pressure, air quality where supported), error/warning flags, active error codes, maintenance status, and controller reset

## Requirements

- Home Assistant 2025.3 or newer with a working Bluetooth adapter in range of the fireplace (local BlueZ adapters allow slower connection timing; [ESPHome Bluetooth Proxies](https://esphome.io/components/bluetooth_proxy.html) cannot apply custom connection timing, which may cause some fireplaces to stop responding until power-cycled)

## Installation

### Via HACS (recommended)

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=RoelSchlijper&repository=ha-faber-ble&category=integration)

Or manually in HACS:

1. Open **HACS** in Home Assistant.
2. Click the **⋮** menu in the top right → **Custom repositories**.
3. Add `https://github.com/RoelSchlijper/ha-faber-ble` with category **Integration**.
4. Search for **Faber Fireplace (Bluetooth)** and install it.
5. Restart Home Assistant.

### Manual

1. Copy `custom_components/faber_ble` into your Home Assistant `config/custom_components/` directory.
2. Restart Home Assistant.

## Setup & Pairing

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=faber_ble)

1. Go to **Settings → Devices & services → Add integration** and search for **Faber Fireplace (Bluetooth)** (or click the button above / accept automatic Bluetooth discovery).
2. Put the fireplace in **Bluetooth pairing mode** when prompted and submit.

## Protocol Documentation

Technical details of the reverse-engineered BLE protocol are documented in [`custom_components/faber_ble/PROTOCOL.md`](custom_components/faber_ble/PROTOCOL.md).

## Disclaimer

This is an unofficial community integration and is not affiliated with or endorsed by Glen Dimplex / Faber. Use at your own risk — this controls a real fireplace.
