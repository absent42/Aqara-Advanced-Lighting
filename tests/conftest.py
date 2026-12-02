"""Common fixtures for Aqara Advanced Lighting tests."""

from collections.abc import Generator
from unittest.mock import AsyncMock, patch

import pytest


@pytest.fixture
def mock_mqtt_client() -> Generator[AsyncMock]:
    """Mock MQTT client."""
    with patch(
        "homeassistant.components.mqtt.async_subscribe"
    ) as mock_subscribe:
        yield mock_subscribe


@pytest.fixture
def mock_setup_entry() -> Generator[AsyncMock]:
    """Mock setup entry."""
    with patch(
        "custom_components.aqara_advanced_lighting.async_setup_entry",
        return_value=True,
    ) as mock_setup:
        yield mock_setup


@pytest.fixture
def mock_z2m_validation() -> Generator[AsyncMock]:
    """Mock Z2M base topic validation to always succeed."""
    with patch(
        "custom_components.aqara_advanced_lighting.config_flow.AqaraAdvancedLightingConfigFlow._validate_z2m_base_topic",
        return_value=True,
    ) as mock_validate:
        yield mock_validate
