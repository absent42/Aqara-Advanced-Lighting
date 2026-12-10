"""Service call target resolution: entities, devices, areas, floors, labels and exclude."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.target import TargetSelection

from custom_components.aqara_advanced_lighting.const import DOMAIN
from custom_components.aqara_advanced_lighting.services._helpers import (
    _resolve_target,
    _resolve_target_entity_ids,
)
from custom_components.aqara_advanced_lighting.services._schemas import (
    SERVICE_SET_DYNAMIC_EFFECT_SCHEMA,
    SERVICE_STOP_DYNAMIC_SCENE_SCHEMA,
    SERVICE_STOP_EFFECT_SCHEMA,
)
from custom_components.aqara_advanced_lighting.services.dynamic_scene import (
    handle_stop_dynamic_scene,
)

EXCLUDE_SUPPORTED = "exclude" in TargetSelection.__slots__


class TestResolveTarget:
    async def test_entity_ids_keep_order_and_unknown_entities(
        self, hass: HomeAssistant
    ) -> None:
        data = {"entity_id": ["light.b", "light.a", "light.missing"]}
        assert _resolve_target_entity_ids(hass, data) == [
            "light.b",
            "light.a",
            "light.missing",
        ]

    async def test_direct_light_group_expanded(self, hass: HomeAssistant) -> None:
        hass.states.async_set("light.a", "on")
        hass.states.async_set("light.b", "on")
        hass.states.async_set("light.group", "on", {"entity_id": ["light.a", "light.b"]})
        assert _resolve_target_entity_ids(hass, {"entity_id": ["light.group"]}) == [
            "light.a",
            "light.b",
        ]

    async def test_area_resolves_lights_only(
        self, hass: HomeAssistant, lounge: str
    ) -> None:
        assert _resolve_target_entity_ids(hass, {"area_id": [lounge]}) == [
            "light.ceiling",
            "light.lounge_lamp",
        ]

    async def test_device_resolves_its_lights(
        self, hass: HomeAssistant, lounge: str
    ) -> None:
        device_id = er.async_get(hass).async_get("light.lounge_lamp").device_id
        assert _resolve_target_entity_ids(hass, {"device_id": [device_id]}) == [
            "light.lounge_lamp"
        ]

    async def test_indirect_filter_applies_to_area_lights_only(
        self, hass: HomeAssistant, lounge: str
    ) -> None:
        data = {"entity_id": ["light.hall"], "area_id": [lounge]}
        assert _resolve_target_entity_ids(
            hass, data, lambda entity_id: entity_id != "light.ceiling"
        ) == ["light.hall", "light.lounge_lamp"]

    async def test_direct_entities_bypass_indirect_filter(
        self, hass: HomeAssistant
    ) -> None:
        assert _resolve_target_entity_ids(
            hass, {"entity_id": ["light.hall"]}, lambda _entity_id: False
        ) == ["light.hall"]

    async def test_direct_and_area_deduplicated(
        self, hass: HomeAssistant, lounge: str
    ) -> None:
        data = {"entity_id": ["light.ceiling"], "area_id": [lounge]}
        assert _resolve_target_entity_ids(hass, data) == [
            "light.ceiling",
            "light.lounge_lamp",
        ]

    @pytest.mark.skipif(not EXCLUDE_SUPPORTED, reason="exclude needs HA 2026.11")
    async def test_exclude_removes_entities(
        self, hass: HomeAssistant, lounge: str
    ) -> None:
        data = {"area_id": [lounge], "exclude": {"entity_id": ["light.ceiling"]}}
        assert _resolve_target_entity_ids(hass, data) == ["light.lounge_lamp"]

    async def test_no_target_raises(self, hass: HomeAssistant) -> None:
        with pytest.raises(ServiceValidationError) as excinfo:
            _resolve_target_entity_ids(hass, {})
        assert excinfo.value.translation_key == "no_target"

    async def test_target_without_lights_raises(
        self, hass: HomeAssistant, lounge: str
    ) -> None:
        with pytest.raises(ServiceValidationError) as excinfo:
            _resolve_target_entity_ids(
                hass, {"area_id": [lounge]}, lambda _entity_id: False
            )
        assert excinfo.value.translation_key == "no_target_lights"


class TestTargetSchemas:
    def test_area_only_target_accepted(self) -> None:
        assert SERVICE_STOP_EFFECT_SCHEMA({"area_id": "lounge"})["area_id"] == ["lounge"]

    def test_device_floor_label_accepted(self) -> None:
        result = SERVICE_STOP_EFFECT_SCHEMA(
            {"device_id": "abc", "floor_id": "ground", "label_id": "party"}
        )
        assert result["device_id"] == ["abc"]
        assert result["floor_id"] == ["ground"]
        assert result["label_id"] == ["party"]

    def test_comma_separated_entity_ids_still_accepted(self) -> None:
        result = SERVICE_SET_DYNAMIC_EFFECT_SCHEMA(
            {"entity_id": "light.a, light.b", "preset": "p"}
        )
        assert result["entity_id"] == ["light.a", "light.b"]

    @pytest.mark.skipif(not EXCLUDE_SUPPORTED, reason="exclude needs HA 2026.11")
    def test_exclude_accepted(self) -> None:
        result = SERVICE_STOP_EFFECT_SCHEMA(
            {"area_id": "lounge", "exclude": {"entity_id": "light.a"}}
        )
        assert result["exclude"]["entity_id"] == ["light.a"]

    def test_stop_dynamic_scene_target_optional(self) -> None:
        assert SERVICE_STOP_DYNAMIC_SCENE_SCHEMA({}) == {}


async def test_stop_dynamic_scene_without_target_stops_all() -> None:
    hass = MagicMock()
    hass.data = {DOMAIN: {}}
    manager = MagicMock()
    manager.get_active_scenes.return_value = {}
    manager.stop_scene = AsyncMock()
    call = MagicMock()
    call.data = {}
    with patch(
        "custom_components.aqara_advanced_lighting.services.dynamic_scene._get_dynamic_scene_manager",
        return_value=manager,
    ):
        await handle_stop_dynamic_scene(hass, call)
    manager.stop_scene.assert_awaited_once_with(entity_ids=None, restore_override=None)


class TestResolveTargetCore:
    async def test_no_target(self, hass: HomeAssistant) -> None:
        result = _resolve_target(hass, {})
        assert result.has_target is False
        assert result.entity_ids == []
        assert result.missing == {}

    async def test_lightless_target_does_not_raise(
        self, hass: HomeAssistant, lounge: str
    ) -> None:
        result = _resolve_target(hass, {"area_id": [lounge]}, lambda _e: False)
        assert result.has_target is True
        assert result.entity_ids == []

    async def test_missing_registry_ids_reported(self, hass: HomeAssistant) -> None:
        result = _resolve_target(
            hass,
            {
                "device_id": ["no_device"],
                "area_id": ["no_area"],
                "floor_id": ["no_floor"],
                "label_id": ["no_label"],
            },
        )
        assert result.missing == {
            "device_id": ["no_device"],
            "area_id": ["no_area"],
            "floor_id": ["no_floor"],
            "label_id": ["no_label"],
        }

    async def test_direct_group_kept_when_not_expanding(
        self, hass: HomeAssistant
    ) -> None:
        hass.states.async_set("light.a", "on")
        hass.states.async_set("light.b", "on")
        hass.states.async_set("light.group", "on", {"entity_id": ["light.a", "light.b"]})
        data = {"entity_id": ["light.group"]}
        assert _resolve_target(hass, data, expand_direct_groups=False).entity_ids == [
            "light.group"
        ]
        assert _resolve_target(hass, data).entity_ids == ["light.a", "light.b"]
