"""Common fixtures for Aqara Advanced Lighting tests."""

from collections.abc import Generator
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
)
from pytest_homeassistant.common import MockConfigEntry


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


@pytest.fixture
def lounge(hass: HomeAssistant) -> str:
    """Register a lounge area with two lights and a switch, plus one light elsewhere.

    light.lounge_lamp and switch.lounge_plug belong to a device in the lounge,
    light.ceiling is assigned to the lounge directly, and light.hall has no area.
    """
    entry = MockConfigEntry(domain="test")
    entry.add_to_hass(hass)
    area = ar.async_get(hass).async_create("Lounge")
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("test", "lamp")}
    )
    dr.async_get(hass).async_update_device(device.id, area_id=area.id)
    ent_reg = er.async_get(hass)
    ent_reg.async_get_or_create(
        "light", "test", "lamp", device_id=device.id, suggested_object_id="lounge_lamp"
    )
    ent_reg.async_get_or_create(
        "switch", "test", "plug", device_id=device.id, suggested_object_id="lounge_plug"
    )
    ceiling = ent_reg.async_get_or_create(
        "light", "test", "ceiling", suggested_object_id="ceiling"
    )
    ent_reg.async_update_entity(ceiling.entity_id, area_id=area.id)
    ent_reg.async_get_or_create("light", "test", "hall", suggested_object_id="hall")
    for entity_id in ("light.lounge_lamp", "light.ceiling", "light.hall"):
        hass.states.async_set(entity_id, "on")
    hass.states.async_set("switch.lounge_plug", "on")
    return area.id
