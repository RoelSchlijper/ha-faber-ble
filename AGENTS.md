# AGENTS.md

Guidance for AI coding agents working in `ha-faber-ble`.

## Project Overview

Home Assistant custom integration (`faber_ble`) for Faber fireplaces using the ITC V3 (Honeywell / WiTronics GFP) Bluetooth LE controller (e.g., Faber e-MatriX series). Distributed via HACS, targeting Home Assistant 2025.3+.

## Repository Layout

- `custom_components/faber_ble/` — integration source
  - `protocol.py` — BLE packet framing, encoding/decoding, constants, and data models (pure Python, no HA dependency)
  - `client.py` — Bleak-based BLE session and command client
  - `coordinator.py` — `DataUpdateCoordinator` managing polling and shared state
  - `config_flow.py` — discovery, pairing, and options flow
  - `entity.py` + platform modules (`binary_sensor.py`, `button.py`, `climate.py`, `light.py`, `number.py`, `select.py`, `sensor.py`, `switch.py`, `text.py`)
  - `diagnostics.py` — Home Assistant diagnostics export
  - `translations/{en,de,fr,nl}.json` — UI strings (keep all four locales in sync when editing strings)
  - `PROTOCOL.md` — reverse-engineered BLE protocol documentation
- `tests/` — standalone `unittest` suite for `protocol.py` and `client.py` (no HA runtime required)
- `integration_tests/` — `pytest` suite using `pytest-homeassistant-custom-component`

## Testing & Validation

Run unit tests (fast, no HA dependency):

```bash
python -m unittest discover -s tests -v
```

Run integration tests (requires `pytest-homeassistant-custom-component` and HA Bluetooth deps):

```bash
python -m pytest integration_tests -q
```

Lint, format check, and type check (Ruff/mypy config in `pyproject.toml`, tools pinned in `requirements-dev.txt`):

```bash
python -m ruff check custom_components tests integration_tests
python -m ruff format --check custom_components tests integration_tests
python -m mypy custom_components/faber_ble/protocol.py
```

CI (`.github/workflows/validate.yml`) runs Hassfest, HACS validation, lint/format/type checks, unit tests, and integration tests on Python 3.13.

## Conventions

- Keep `protocol.py` free of Home Assistant imports so unit tests stay lightweight.
- When changing user-facing strings in `translations/en.json`, update `de.json`, `fr.json`, and `nl.json` to match.
- Update `custom_components/faber_ble/PROTOCOL.md` when protocol discoveries or packet layouts change.
- Maintain Hassfest and HACS compliance (`manifest.json`, `hacs.json`, valid translation keys, no unused keys).
