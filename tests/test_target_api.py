"""Target resolution for the panel and card APIs."""

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    area_registry as ar,
    entity_registry as er,
    floor_registry as fr,
    label_registry as lr,
)

from custom_components.aqara_advanced_lighting.const import (
    DATA_FAVORITES_STORE,
    DATA_USER_PREFERENCES_STORE,
    DOMAIN,
)
from custom_components.aqara_advanced_lighting.favorites_store import FavoritesStore
from custom_components.aqara_advanced_lighting.panel import (
    FavoritesView,
    FavoriteView,
    ResolveTargetView,
    UserPreferencesView,
)
from custom_components.aqara_advanced_lighting.services._helpers import (
    EXCLUDE_SUPPORTED,
)
from custom_components.aqara_advanced_lighting.target_resolution import (
    TargetValidationError,
    resolve_for_display,
    validate_preferences_target,
    validate_target,
)
from custom_components.aqara_advanced_lighting.user_preferences_store import (
    UserPreferencesStore,
)


class TestValidateTarget:
    def test_lists_normalized(self) -> None:
        assert validate_target({"area_id": "lounge"}) == {"area_id": ["lounge"]}

    def test_empty_allowed_unless_required(self) -> None:
        assert validate_target({}) == {}
        with pytest.raises(TargetValidationError) as excinfo:
            validate_target({}, require_target=True)
        assert excinfo.value.code == "invalid_target"

    def test_exclude_only_counts_as_no_target(self) -> None:
        with pytest.raises(TargetValidationError) as excinfo:
            validate_target(
                {"exclude": {"entity_id": ["light.a"]}}, require_target=True
            )
        assert excinfo.value.code == (
            "invalid_target" if EXCLUDE_SUPPORTED else "exclude_unsupported"
        )

    def test_invalid_rejected(self) -> None:
        for bad in ({"bogus": 1}, {"entity_id": "notanentity"}, "x"):
            with pytest.raises(TargetValidationError) as excinfo:
                validate_target(bad)
            assert excinfo.value.code == "invalid_target"

    def test_exclude_unsupported(self) -> None:
        with (
            patch(
                "custom_components.aqara_advanced_lighting.target_resolution.EXCLUDE_SUPPORTED",
                False,
            ),
            pytest.raises(TargetValidationError) as excinfo,
        ):
            validate_target({"area_id": "a", "exclude": {"entity_id": "light.a"}})
        assert excinfo.value.code == "exclude_unsupported"
        assert excinfo.value.message

    @pytest.mark.parametrize("key", ["entity_id", "device_id", "area_id", "floor_id", "label_id"])
    def test_list_size_cap(self, key: str) -> None:
        ids = [f"light.l{i}" if key == "entity_id" else f"id{i}" for i in range(251)]
        assert len(validate_target({key: ids[:250]})[key]) == 250
        with pytest.raises(TargetValidationError) as excinfo:
            validate_target({key: ids})
        assert excinfo.value.code == "invalid_target"
        assert excinfo.value.message

    def test_comma_string_counted_after_split(self) -> None:
        with pytest.raises(TargetValidationError) as excinfo:
            validate_target({"entity_id": ",".join(f"light.l{i}" for i in range(251))})
        assert excinfo.value.code == "invalid_target"

    @pytest.mark.skipif(not EXCLUDE_SUPPORTED, reason="exclude needs HA 2026.11")
    def test_exclude_list_size_cap(self) -> None:
        ids = [f"light.l{i}" for i in range(251)]
        validate_target({"area_id": "a", "exclude": {"entity_id": ids[:250]}})
        with pytest.raises(TargetValidationError) as excinfo:
            validate_target({"area_id": "a", "exclude": {"entity_id": ids}})
        assert excinfo.value.code == "invalid_target"

    @pytest.mark.parametrize("key", ["entity_id", "device_id", "area_id", "floor_id", "label_id"])
    def test_preferences_list_size_cap(self, key: str) -> None:
        ids = [f"light.l{i}" if key == "entity_id" else f"id{i}" for i in range(251)]
        assert len(validate_preferences_target({key: ids[:250]})[key]) == 250
        for bad in ({key: ids}, {"area_id": "a", "exclude": {key: ids}}):
            with pytest.raises(TargetValidationError) as excinfo:
                validate_preferences_target(bad)
            assert excinfo.value.code == "invalid_target"

    def test_preferences_accept_exclude_on_any_core(self) -> None:
        with patch(
            "custom_components.aqara_advanced_lighting.target_resolution.EXCLUDE_SUPPORTED",
            False,
        ):
            assert validate_preferences_target(
                {"area_id": "a", "exclude": {"entity_id": "light.a"}}
            ) == {"area_id": ["a"], "exclude": {"entity_id": ["light.a"]}}

    @pytest.mark.parametrize(
        "bad",
        [
            {"area_id": 5},
            {"area_id": [5]},
            ["x"],
            {"exclude": {"exclude": {}}},
            {"exclude": "x"},
        ],
    )
    def test_preferences_reject_invalid(self, bad: object) -> None:
        with pytest.raises(TargetValidationError) as excinfo:
            validate_preferences_target(bad)
        assert excinfo.value.code == "invalid_target"


class TestResolveForDisplay:
    async def test_area(self, hass: HomeAssistant, lounge: str) -> None:
        result = resolve_for_display(hass, {"area_id": [lounge]})
        assert result.entity_ids == ["light.ceiling", "light.lounge_lamp"]
        assert result.missing == {}

    async def test_empty_target(self, hass: HomeAssistant) -> None:
        result = resolve_for_display(hass, {})
        assert result.entity_ids == []
        assert result.missing == {}

    async def test_deleted_direct_entity_reported(self, hass: HomeAssistant) -> None:
        result = resolve_for_display(hass, {"entity_id": ["light.gone"]})
        assert result.entity_ids == []
        assert result.missing == {"entity_id": ["light.gone"]}

    async def test_deleted_direct_non_light_reported(
        self, hass: HomeAssistant
    ) -> None:
        hass.states.async_set("light.a", "on")
        result = resolve_for_display(hass, {"entity_id": ["switch.ghost", "light.a"]})
        assert result.entity_ids == ["light.a"]
        assert result.missing == {"entity_id": ["switch.ghost"]}

    async def test_registered_light_without_state_not_missing(
        self, hass: HomeAssistant
    ) -> None:
        er.async_get(hass).async_get_or_create(
            "light", "test", "later", suggested_object_id="later"
        )
        result = resolve_for_display(hass, {"entity_id": ["light.later"]})
        assert result.entity_ids == []
        assert result.missing == {}

    async def test_non_light_direct_entity_dropped(self, hass: HomeAssistant) -> None:
        hass.states.async_set("switch.plug", "on")
        hass.states.async_set("light.a", "on")
        result = resolve_for_display(hass, {"entity_id": ["switch.plug", "light.a"]})
        assert result.entity_ids == ["light.a"]
        assert result.missing == {}

    async def test_direct_group_kept(self, hass: HomeAssistant) -> None:
        hass.states.async_set("light.a", "on")
        hass.states.async_set("light.group", "on", {"entity_id": ["light.a"]})
        assert resolve_for_display(hass, {"entity_id": ["light.group"]}).entity_ids == [
            "light.group"
        ]

    async def test_device_floor_label_resolve(
        self, hass: HomeAssistant, lounge: str
    ) -> None:
        floor = fr.async_get(hass).async_create("Ground")
        ar.async_get(hass).async_update(lounge, floor_id=floor.floor_id)
        label = lr.async_get(hass).async_create("Party")
        ent_reg = er.async_get(hass)
        ent_reg.async_update_entity("light.hall", labels={label.label_id})
        device_id = ent_reg.async_get("light.lounge_lamp").device_id
        assert resolve_for_display(hass, {"device_id": [device_id]}).entity_ids == [
            "light.lounge_lamp"
        ]
        assert resolve_for_display(hass, {"floor_id": [floor.floor_id]}).entity_ids == [
            "light.ceiling",
            "light.lounge_lamp",
        ]
        assert resolve_for_display(hass, {"label_id": [label.label_id]}).entity_ids == [
            "light.hall"
        ]

    async def test_area_reached_group_expanded(
        self, hass: HomeAssistant, lounge: str
    ) -> None:
        ent_reg = er.async_get(hass)
        group = ent_reg.async_get_or_create(
            "light", "group", "g", suggested_object_id="lounge_group"
        )
        ent_reg.async_update_entity(group.entity_id, area_id=lounge)
        hass.states.async_set("light.member", "on")
        hass.states.async_set("light.lounge_group", "on", {"entity_id": ["light.member"]})
        assert resolve_for_display(hass, {"area_id": [lounge]}).entity_ids == [
            "light.ceiling",
            "light.member",
            "light.lounge_lamp",
        ]

    async def test_missing_area_reported(self, hass: HomeAssistant) -> None:
        result = resolve_for_display(hass, {"area_id": ["old_area"]})
        assert result.missing == {"area_id": ["old_area"]}

    @pytest.mark.skipif(not EXCLUDE_SUPPORTED, reason="exclude needs HA 2026.11")
    async def test_exclude(self, hass: HomeAssistant, lounge: str) -> None:
        target = validate_target(
            {"area_id": [lounge], "exclude": {"entity_id": ["light.ceiling"]}}
        )
        assert resolve_for_display(hass, target).entity_ids == ["light.lounge_lamp"]

    @pytest.mark.skipif(not EXCLUDE_SUPPORTED, reason="exclude needs HA 2026.11")
    async def test_excluded_deleted_entity_not_missing(
        self, hass: HomeAssistant
    ) -> None:
        hass.states.async_set("light.a", "on")
        target = validate_target(
            {
                "entity_id": ["light.a", "light.gone"],
                "exclude": {"entity_id": ["light.gone"]},
            }
        )
        result = resolve_for_display(hass, target)
        assert result.entity_ids == ["light.a"]
        assert result.missing == {}


def _request(hass: HomeAssistant, body=None, user_id: str | None = "user1") -> MagicMock:
    request = MagicMock()
    request.app = {"hass": hass}
    request.json = AsyncMock(return_value=body)
    user = None
    if user_id is not None:
        user = MagicMock()
        user.id = user_id
    request.__getitem__.side_effect = {"hass_user": user}.__getitem__
    return request


class TestResolveTargetView:
    async def test_area(self, hass: HomeAssistant, lounge: str) -> None:
        resp = await ResolveTargetView().post(_request(hass, {"target": {"area_id": lounge}}))
        assert resp.status == 200
        assert json.loads(resp.body) == {
            "entity_ids": ["light.ceiling", "light.lounge_lamp"],
            "missing": {},
        }

    async def test_device_floor_label_missing(self, hass: HomeAssistant) -> None:
        resp = await ResolveTargetView().post(
            _request(hass, {"target": {"device_id": "d", "floor_id": "f", "label_id": "l"}})
        )
        assert resp.status == 200
        body = json.loads(resp.body)
        assert body["entity_ids"] == []
        assert body["missing"] == {
            "device_id": ["d"],
            "floor_id": ["f"],
            "label_id": ["l"],
        }

    async def test_empty_target(self, hass: HomeAssistant) -> None:
        resp = await ResolveTargetView().post(_request(hass, {"target": {}}))
        assert json.loads(resp.body) == {"entity_ids": [], "missing": {}}

    async def test_invalid_target(self, hass: HomeAssistant) -> None:
        resp = await ResolveTargetView().post(_request(hass, {"target": {"bogus": 1}}))
        assert resp.status == 400
        assert json.loads(resp.body)["error"] == "invalid_target"

    async def test_invalid_json(self, hass: HomeAssistant) -> None:
        request = _request(hass)
        request.json = AsyncMock(side_effect=ValueError)
        resp = await ResolveTargetView().post(request)
        assert resp.status == 400
        assert json.loads(resp.body)["error"] == "invalid_target"

    async def test_non_dict_body(self, hass: HomeAssistant) -> None:
        resp = await ResolveTargetView().post(_request(hass, []))
        assert resp.status == 400
        assert json.loads(resp.body)["error"] == "invalid_target"

    async def test_missing_target_key(self, hass: HomeAssistant) -> None:
        resp = await ResolveTargetView().post(_request(hass, {}))
        assert resp.status == 400
        assert json.loads(resp.body)["error"] == "invalid_target"

    async def test_exclude_unsupported(self, hass: HomeAssistant) -> None:
        with patch(
            "custom_components.aqara_advanced_lighting.target_resolution.EXCLUDE_SUPPORTED",
            False,
        ):
            resp = await ResolveTargetView().post(
                _request(hass, {"target": {"area_id": "a", "exclude": {"entity_id": "light.a"}}})
            )
        assert resp.status == 400
        body = json.loads(resp.body)
        assert body["error"] == "exclude_unsupported"
        assert body["message"]

    async def test_oversized_list_rejected(self, hass: HomeAssistant) -> None:
        resp = await ResolveTargetView().post(
            _request(hass, {"target": {"area_id": [f"a{i}" for i in range(251)]}})
        )
        assert resp.status == 400
        assert json.loads(resp.body)["error"] == "invalid_target"

    async def test_unauthenticated(self, hass: HomeAssistant) -> None:
        resp = await ResolveTargetView().post(_request(hass, {"target": {}}, user_id=None))
        assert resp.status == 401


@pytest.fixture
async def favorites_store(hass: HomeAssistant) -> FavoritesStore:
    store = FavoritesStore(hass)
    await store.async_load()
    hass.data.setdefault(DOMAIN, {})[DATA_FAVORITES_STORE] = store
    return store


class TestFavoritesTargets:
    async def test_legacy_entities_read_as_target(
        self, hass: HomeAssistant, favorites_store: FavoritesStore
    ) -> None:
        favorites_store._data["user1"] = [
            {"id": "f1", "name": "Old", "entities": ["light.a"]}
        ]
        assert favorites_store.get_favorites("user1")[0]["target"] == {
            "entity_id": ["light.a"]
        }

    async def test_post_target_resolves_entities_server_side(
        self, hass: HomeAssistant, lounge: str, favorites_store: FavoritesStore
    ) -> None:
        resp = await FavoritesView().post(
            _request(
                hass,
                {"target": {"area_id": lounge}, "entities": ["light.ignored"], "name": "Lounge"},
            )
        )
        assert resp.status == 201
        favorite = json.loads(resp.body)["favorite"]
        assert favorite["target"] == {"area_id": [lounge]}
        assert favorite["entities"] == ["light.ceiling", "light.lounge_lamp"]
        stored = favorites_store._data["user1"][0]
        assert stored["entities"] == ["light.ceiling", "light.lounge_lamp"]

    async def test_post_resolves_target_once(
        self, hass: HomeAssistant, lounge: str, favorites_store: FavoritesStore
    ) -> None:
        with patch(
            "custom_components.aqara_advanced_lighting.panel.resolve_for_display",
            wraps=resolve_for_display,
        ) as resolver:
            resp = await FavoritesView().post(
                _request(hass, {"target": {"area_id": lounge}, "name": "Lounge"})
            )
        assert resp.status == 201
        assert resolver.call_count == 1
        favorite = json.loads(resp.body)["favorite"]
        assert set(favorite) == {"id", "name", "entities", "target"}
        assert favorite["entities"] == ["light.ceiling", "light.lounge_lamp"]

    async def test_oversized_target_rejected(
        self, hass: HomeAssistant, favorites_store: FavoritesStore
    ) -> None:
        favorites_store._data["user1"] = [
            {"id": "f1", "name": "L", "entities": ["light.x"], "target": {"entity_id": ["light.x"]}}
        ]
        body = {"target": {"area_id": [f"a{i}" for i in range(251)]}}
        for resp in (
            await FavoritesView().post(_request(hass, body)),
            await FavoriteView().put(_request(hass, body), "f1"),
        ):
            assert resp.status == 400
            assert json.loads(resp.body)["error"] == "invalid_target"
        assert favorites_store._data["user1"][0]["target"] == {"entity_id": ["light.x"]}

    async def test_post_legacy_entities_body(
        self, hass: HomeAssistant, favorites_store: FavoritesStore
    ) -> None:
        hass.states.async_set("light.a", "on")
        resp = await FavoritesView().post(_request(hass, {"entities": ["light.a"]}))
        assert resp.status == 201
        assert json.loads(resp.body)["favorite"]["target"] == {"entity_id": ["light.a"]}

    async def test_post_direct_group_kept_unexpanded(
        self, hass: HomeAssistant, favorites_store: FavoritesStore
    ) -> None:
        hass.states.async_set("light.a", "on")
        hass.states.async_set("light.group", "on", {"entity_id": ["light.a"]})
        resp = await FavoritesView().post(
            _request(hass, {"target": {"entity_id": ["light.group"]}})
        )
        assert resp.status == 201
        assert json.loads(resp.body)["favorite"]["entities"] == ["light.group"]
        assert favorites_store._data["user1"][0]["entities"] == ["light.group"]

    async def test_post_legacy_invalid_entity_rejected(
        self, hass: HomeAssistant, favorites_store: FavoritesStore
    ) -> None:
        favorites_store._data["user1"] = [
            {"id": "f1", "name": "L", "entities": ["light.x"], "target": {"entity_id": ["light.x"]}}
        ]
        for body in ({"entities": ["foo"]}, {"entities": []}, {"entities": [""]}, {}):
            resp = await FavoritesView().post(_request(hass, body))
            assert resp.status == 400
            assert json.loads(resp.body)["error"] == "invalid_target"
        for body in ({"entities": ["foo"]}, {"entities": []}, {"entities": [5]}):
            resp = await FavoriteView().put(_request(hass, body), "f1")
            assert resp.status == 400
            assert json.loads(resp.body)["error"] == "invalid_target"

    async def test_post_empty_or_exclude_only_target_rejected(
        self, hass: HomeAssistant, favorites_store: FavoritesStore
    ) -> None:
        for target in ({}, {"exclude": {"entity_id": ["light.a"]}}):
            resp = await FavoritesView().post(_request(hass, {"target": target}))
            assert resp.status == 400

    async def test_get_returns_fresh_entities(
        self, hass: HomeAssistant, lounge: str, favorites_store: FavoritesStore
    ) -> None:
        favorites_store._data["user1"] = [
            {"id": "f1", "name": "L", "entities": [], "target": {"area_id": [lounge]}}
        ]
        resp = await FavoritesView().get(_request(hass))
        favorite = json.loads(resp.body)["favorites"][0]
        assert favorite["entities"] == ["light.ceiling", "light.lounge_lamp"]
        assert favorites_store._data["user1"][0]["entities"] == []

    async def test_rename_keeps_target_and_entities(
        self, hass: HomeAssistant, lounge: str, favorites_store: FavoritesStore
    ) -> None:
        favorites_store._data["user1"] = [
            {"id": "f1", "name": "L", "entities": ["light.x"], "target": {"area_id": [lounge]}}
        ]
        resp = await FavoriteView().put(_request(hass, {"name": "New"}), "f1")
        assert resp.status == 200
        stored = favorites_store._data["user1"][0]
        assert stored["name"] == "New"
        assert stored["target"] == {"area_id": [lounge]}
        assert stored["entities"] == ["light.x"]
        assert json.loads(resp.body)["favorite"]["entities"] == [
            "light.ceiling",
            "light.lounge_lamp",
        ]

    async def test_put_target_recomputes_entities(
        self, hass: HomeAssistant, lounge: str, favorites_store: FavoritesStore
    ) -> None:
        favorites_store._data["user1"] = [
            {"id": "f1", "name": "L", "entities": ["light.x"], "target": {"entity_id": ["light.x"]}}
        ]
        resp = await FavoriteView().put(
            _request(hass, {"target": {"area_id": lounge}}), "f1"
        )
        assert resp.status == 200
        stored = favorites_store._data["user1"][0]
        assert stored["target"] == {"area_id": [lounge]}
        assert stored["entities"] == ["light.ceiling", "light.lounge_lamp"]

    async def test_put_entities_only_resets_target(
        self, hass: HomeAssistant, lounge: str, favorites_store: FavoritesStore
    ) -> None:
        hass.states.async_set("light.a", "on")
        favorites_store._data["user1"] = [
            {"id": "f1", "name": "L", "entities": [], "target": {"area_id": [lounge]}}
        ]
        resp = await FavoriteView().put(_request(hass, {"entities": ["light.a"]}), "f1")
        assert resp.status == 200
        stored = favorites_store._data["user1"][0]
        assert stored["target"] == {"entity_id": ["light.a"]}
        assert stored["entities"] == ["light.a"]

    async def test_default_name_falls_back_to_direct_entity(
        self, hass: HomeAssistant, favorites_store: FavoritesStore
    ) -> None:
        resp = await FavoritesView().post(
            _request(hass, {"target": {"entity_id": ["light.desk_lamp"]}})
        )
        assert resp.status == 201
        favorite = json.loads(resp.body)["favorite"]
        assert favorite["entities"] == []
        assert favorite["name"] == "Desk Lamp"

    async def test_default_name_counts_resolved_lights(
        self, hass: HomeAssistant, lounge: str, favorites_store: FavoritesStore
    ) -> None:
        resp = await FavoritesView().post(_request(hass, {"target": {"area_id": lounge}}))
        assert json.loads(resp.body)["favorite"]["name"] == "2 lights"

    async def test_put_null_keys_treated_as_absent(
        self, hass: HomeAssistant, lounge: str, favorites_store: FavoritesStore
    ) -> None:
        favorites_store._data["user1"] = [
            {"id": "f1", "name": "L", "entities": ["light.x"], "target": {"area_id": [lounge]}}
        ]
        resp = await FavoriteView().put(
            _request(hass, {"name": "New", "target": None, "entities": None}), "f1"
        )
        assert resp.status == 200
        stored = favorites_store._data["user1"][0]
        assert stored["name"] == "New"
        assert stored["target"] == {"area_id": [lounge]}
        assert stored["entities"] == ["light.x"]

    async def test_get_favorites_returns_copies(
        self, hass: HomeAssistant, favorites_store: FavoritesStore
    ) -> None:
        favorites_store._data["user1"] = [
            {"id": "f1", "name": "Old", "entities": ["light.a"]},
            {
                "id": "f2",
                "name": "New",
                "entities": ["light.b"],
                "target": {"entity_id": ["light.b"]},
            },
        ]
        for favorite in favorites_store.get_favorites("user1"):
            favorite["target"]["entity_id"].append("light.z")
            favorite["target"]["area_id"] = ["x"]
            favorite["entities"].append("light.z")
            favorite["name"] = "Changed"
        assert favorites_store._data["user1"] == [
            {"id": "f1", "name": "Old", "entities": ["light.a"]},
            {
                "id": "f2",
                "name": "New",
                "entities": ["light.b"],
                "target": {"entity_id": ["light.b"]},
            },
        ]

    async def test_put_empty_or_exclude_only_target_rejected(
        self, hass: HomeAssistant, favorites_store: FavoritesStore
    ) -> None:
        favorites_store._data["user1"] = [
            {"id": "f1", "name": "L", "entities": ["light.x"], "target": {"entity_id": ["light.x"]}}
        ]
        cases = (
            ({}, "invalid_target"),
            (
                {"exclude": {"entity_id": ["light.a"]}},
                "invalid_target" if EXCLUDE_SUPPORTED else "exclude_unsupported",
            ),
        )
        for target, code in cases:
            resp = await FavoriteView().put(_request(hass, {"target": target}), "f1")
            assert resp.status == 400
            assert json.loads(resp.body)["error"] == code
        assert favorites_store._data["user1"][0]["target"] == {"entity_id": ["light.x"]}

    async def test_put_unknown_id(
        self, hass: HomeAssistant, favorites_store: FavoritesStore
    ) -> None:
        resp = await FavoriteView().put(_request(hass, {"name": "New"}), "missing")
        assert resp.status == 404

    async def test_get_legacy_record(
        self, hass: HomeAssistant, favorites_store: FavoritesStore
    ) -> None:
        hass.states.async_set("light.a", "on")
        favorites_store._data["user1"] = [
            {"id": "f1", "name": "Old", "entities": ["light.a"]}
        ]
        resp = await FavoritesView().get(_request(hass))
        assert resp.status == 200
        assert json.loads(resp.body)["favorites"] == [
            {
                "id": "f1",
                "name": "Old",
                "entities": ["light.a"],
                "target": {"entity_id": ["light.a"]},
            }
        ]
        assert "target" not in favorites_store._data["user1"][0]

    async def test_rename_legacy_record_keeps_storage_targetless(
        self, hass: HomeAssistant, favorites_store: FavoritesStore
    ) -> None:
        hass.states.async_set("light.a", "on")
        favorites_store._data["user1"] = [
            {"id": "f1", "name": "Old", "entities": ["light.a"]}
        ]
        resp = await FavoriteView().put(_request(hass, {"name": "New"}), "f1")
        assert resp.status == 200
        favorite = json.loads(resp.body)["favorite"]
        assert favorite["target"] == {"entity_id": ["light.a"]}
        assert favorite["entities"] == ["light.a"]
        assert favorites_store._data["user1"][0] == {
            "id": "f1",
            "name": "New",
            "entities": ["light.a"],
        }

    async def test_non_dict_body_rejected(
        self, hass: HomeAssistant, favorites_store: FavoritesStore
    ) -> None:
        favorites_store._data["user1"] = [
            {"id": "f1", "name": "L", "entities": ["light.x"], "target": {"entity_id": ["light.x"]}}
        ]
        for resp in (
            await FavoritesView().post(_request(hass, ["light.a"])),
            await FavoriteView().put(_request(hass, ["light.a"]), "f1"),
        ):
            assert resp.status == 400
            assert json.loads(resp.body)["error"] == "invalid_target"

    @pytest.mark.skipif(not EXCLUDE_SUPPORTED, reason="exclude needs HA 2026.11")
    async def test_post_exclude_target(
        self, hass: HomeAssistant, lounge: str, favorites_store: FavoritesStore
    ) -> None:
        resp = await FavoritesView().post(
            _request(
                hass,
                {
                    "target": {
                        "area_id": lounge,
                        "exclude": {"entity_id": "light.ceiling"},
                    },
                    "name": "Lounge",
                },
            )
        )
        assert resp.status == 201
        stored = favorites_store._data["user1"][0]
        assert stored["entities"] == ["light.lounge_lamp"]
        assert json.loads(resp.body)["favorite"]["entities"] == ["light.lounge_lamp"]

    async def test_other_400s_are_json(
        self, hass: HomeAssistant, favorites_store: FavoritesStore
    ) -> None:
        hass.states.async_set("light.a", "on")
        favorites_store._data["user1"] = [
            {"id": "f1", "name": "L", "entities": ["light.a"], "target": {"entity_id": ["light.a"]}}
        ]
        bad_json = _request(hass)
        bad_json.json = AsyncMock(side_effect=ValueError)
        resp = await FavoritesView().post(bad_json)
        assert resp.status == 400
        assert json.loads(resp.body)["error"] == "invalid_target"
        bad_json_put = _request(hass)
        bad_json_put.json = AsyncMock(side_effect=ValueError)
        resp = await FavoriteView().put(bad_json_put, "f1")
        assert resp.status == 400
        assert json.loads(resp.body)["error"] == "invalid_target"
        for resp in (
            await FavoritesView().post(_request(hass, {"entities": ["light.a"], "name": 5})),
            await FavoriteView().put(_request(hass, {"name": "x" * 201}), "f1"),
        ):
            assert resp.status == 400
            assert json.loads(resp.body)["error"] == "invalid_name"

    async def test_post_name_checked_before_target(
        self, hass: HomeAssistant, favorites_store: FavoritesStore
    ) -> None:
        resp = await FavoritesView().post(
            _request(hass, {"target": {"area_id": 5}, "name": 5})
        )
        assert resp.status == 400
        assert json.loads(resp.body)["error"] == "invalid_name"


@pytest.fixture
async def prefs_store(hass: HomeAssistant) -> UserPreferencesStore:
    store = UserPreferencesStore(hass)
    await store.async_load()
    hass.data.setdefault(DOMAIN, {})[DATA_USER_PREFERENCES_STORE] = store
    return store


class TestSelectedTargetPreference:
    async def test_default_empty(self, prefs_store: UserPreferencesStore) -> None:
        assert prefs_store.get_preferences("nobody")["selected_target"] == {}

    async def test_round_trip_only_field(
        self, hass: HomeAssistant, prefs_store: UserPreferencesStore
    ) -> None:
        resp = await UserPreferencesView().put(
            _request(hass, {"selected_target": {"area_id": "lounge"}})
        )
        assert resp.status == 200
        assert prefs_store.get_preferences("user1")["selected_target"] == {
            "area_id": ["lounge"]
        }

    async def test_exclude_stored_without_core_support(
        self, hass: HomeAssistant, prefs_store: UserPreferencesStore
    ) -> None:
        with patch(
            "custom_components.aqara_advanced_lighting.target_resolution.EXCLUDE_SUPPORTED",
            False,
        ):
            resp = await UserPreferencesView().put(
                _request(
                    hass,
                    {"selected_target": {"area_id": "a", "exclude": {"entity_id": "light.a"}}},
                )
            )
        assert resp.status == 200
        assert prefs_store.get_preferences("user1")["selected_target"]["exclude"] == {
            "entity_id": ["light.a"]
        }

    async def test_invalid_rejected(
        self, hass: HomeAssistant, prefs_store: UserPreferencesStore
    ) -> None:
        for target in (
            {"area_id": 5},
            {"area_id": "a", "exclude": {"area_id": [f"a{i}" for i in range(251)]}},
        ):
            resp = await UserPreferencesView().put(
                _request(hass, {"selected_target": target})
            )
            assert resp.status == 400
            assert json.loads(resp.body)["error"] == "invalid_target"

    async def test_empty_target_clears(
        self, hass: HomeAssistant, prefs_store: UserPreferencesStore
    ) -> None:
        view = UserPreferencesView()
        resp = await view.put(_request(hass, {"selected_target": {"area_id": "lounge"}}))
        assert resp.status == 200
        resp = await view.put(_request(hass, {"selected_target": {}}))
        assert resp.status == 200
        assert prefs_store.get_preferences("user1")["selected_target"] == {}

    async def test_legacy_record_without_target(
        self, prefs_store: UserPreferencesStore
    ) -> None:
        prefs_store._data["user1"] = {"selected_entities": ["light.a"]}
        prefs = prefs_store.get_preferences("user1")
        assert prefs["selected_target"] == {}
        assert prefs["selected_entities"] == ["light.a"]
