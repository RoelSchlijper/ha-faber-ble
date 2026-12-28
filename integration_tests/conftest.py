"""Pytest fixtures for Home Assistant integration tests."""

import pytest


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Enable custom integrations defined in this repository."""
    return enable_custom_integrations


@pytest.fixture(autouse=True)
def auto_mock_bluetooth(mock_bluetooth):
    """Run Home Assistant's Bluetooth integration without a real adapter."""
    return mock_bluetooth
