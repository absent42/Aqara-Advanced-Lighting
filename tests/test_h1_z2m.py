"""H1 Outdoor Lights on Zigbee2MQTT.

The converter is zigbee-herdsman-converters PR #13997 (head 8434b44); its
properties and limits are copied here so a change to them before the PR is
merged shows up as a failing test. Nobody has run this against hardware.
"""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er

from custom_components.aqara_advanced_lighting import z2m_h1
from custom_components.aqara_advanced_lighting.const import (
    DOMAIN,
    H1_MUSIC_SYNC_EFFECTS,
    MODEL_H1_OUTDOOR,
)
from custom_components.aqara_advanced_lighting.h1_protocol import (
    DYNAMIC_EFFECT_IDS,
    FLOW_MODES,
    H1_EFFECTS,
)
from custom_components.aqara_advanced_lighting.models import (
    AqaraDevice,
    DynamicEffect,
    EffectType,
    RGBColor,
    SegmentColor,
)
from custom_components.aqara_advanced_lighting.presets import (
    EFFECT_PRESETS,
    SEGMENT_PATTERN_PRESETS,
)
from custom_components.aqara_advanced_lighting.services import (
    segment_sequence,
)
from custom_components.aqara_advanced_lighting.services import (
    segments as segment_services,
)

from .test_mqtt_backend import (  # noqa: F401 - fixtures
    _fire_bridge_devices,
    _setup_entry_with_real_backend,
    mock_cct_sequence_manager,
    mock_config_entry,
    mock_mqtt_wait,
    mock_segment_sequence_manager,
    mock_state_manager,
)

PODS = 35

# stringLightsEffects in src/lib/lumi.ts of the converter PR.
CONVERTER_EFFECTS = {
    1: "breathing", 2: "twinkle", 3: "rainbow_fade", 5: "color_fade", 6: "segment_fade",
    7: "wave", 8: "running_wave", 9: "hard_switch", 10: "marquee", 11: "marquee_2",
    12: "marquee_fast", 13: "marquee_reverse", 15: "alternating_dim", 16: "color_wipe",
    17: "comet", 18: "comet_reverse", 19: "fill",
}
# stringLightsMusicEffects in the converter PR.
CONVERTER_MUSIC_EFFECTS = {"stretch": 1, "pulse": 2, "dash": 3, "flash": 4}
# STRING_LIGHTS_MAX_SCENE_BYTES in the converter PR.
CONVERTER_MAX_SCENE_BYTES = 70

RED, WHITE, BLUE = RGBColor(255, 0, 0), RGBColor(255, 255, 255), RGBColor(0, 0, 255)


def _cbor_uint_len(n: int) -> int:
    return 1 if n < 24 else 2 if n < 0x100 else 3


def _converter_scene_bytes(key: str, value: dict) -> int:
    """Length of the scene the converter encodes (encodeEffect / encodeStaticScene)."""
    count = len(value["colors"])
    if key == z2m_h1.PROP_CUSTOM_EFFECT:
        return 11 + _cbor_uint_len(value["effect"]) + _cbor_uint_len(value["speed"]) + 7 * count
    if value["mode"] == "repeat":
        return 11 + 9 * count
    return 13 + 7 * count


def _pods(colors: list[RGBColor]) -> list[SegmentColor]:
    return [SegmentColor(segment=i + 1, color=c) for i, c in enumerate(colors)]


def _decode(payload: dict[str, str]) -> tuple[str, dict]:
    ((key, text),) = payload.items()
    return key, json.loads(text)


# --- Effects ---


def test_every_h1_effect_maps_to_the_converter_by_id() -> None:
    assert {DYNAMIC_EFFECT_IDS[name] for name in H1_EFFECTS} == set(CONVERTER_EFFECTS)
    for name in H1_EFFECTS:
        effect = DynamicEffect(effect=EffectType(name), effect_speed=40, effect_colors=[RED])
        key, value = _decode(z2m_h1.effect_payload(effect, "Eaves"))
        assert key == "custom_effect"
        assert value == {"effect": DYNAMIC_EFFECT_IDS[name], "speed": 40, "colors": ["#ff0000"]}


def test_effect_payload_with_eight_colours_fits_one_frame() -> None:
    colors = [RGBColor(255, i * 30, 0) for i in range(8)]
    effect = DynamicEffect(effect=EffectType.METEOR, effect_speed=100, effect_colors=colors)
    key, value = _decode(z2m_h1.effect_payload(effect, "Eaves"))
    assert value["effect"] == 17  # comet in the converter
    assert len(value["colors"]) == 8
    assert _converter_scene_bytes(key, value) <= CONVERTER_MAX_SCENE_BYTES


def test_black_effect_colour_is_sent_as_white_like_on_zha() -> None:
    effect = DynamicEffect(
        effect=EffectType.BREATHING, effect_speed=50, effect_colors=[RGBColor(0, 0, 0), BLUE]
    )
    _, value = _decode(z2m_h1.effect_payload(effect, "Eaves"))
    assert value["colors"] == ["#ffffff", "#0000ff"]  # the converter refuses black


def test_effect_of_another_light_is_refused() -> None:
    effect = DynamicEffect(effect=EffectType.FLOW1, effect_speed=50, effect_colors=[RED])
    with pytest.raises(ServiceValidationError):
        z2m_h1.effect_payload(effect, "Eaves")


_H1_EFFECT_PRESETS = {
    key: preset for key, preset in EFFECT_PRESETS.items() if key.startswith("h1_")
}


def test_there_are_29_h1_effect_presets() -> None:
    assert len(_H1_EFFECT_PRESETS) == 29


@pytest.mark.parametrize("key", sorted(_H1_EFFECT_PRESETS))
def test_h1_effect_preset_maps(key: str) -> None:
    preset = _H1_EFFECT_PRESETS[key]
    effect = DynamicEffect(
        effect=preset["effect"],
        effect_speed=preset["speed"],
        effect_colors=[RGBColor(*c) for c in preset["colors"]],
    )
    name, value = _decode(z2m_h1.effect_payload(effect, "Eaves"))
    assert value["effect"] in CONVERTER_EFFECTS
    assert len(value["colors"]) == len(preset["colors"])
    assert _converter_scene_bytes(name, value) <= CONVERTER_MAX_SCENE_BYTES


# --- Static patterns ---


_H1_PATTERN_PRESETS = {
    key: preset for key, preset in SEGMENT_PATTERN_PRESETS.items() if key.startswith("h1_")
}

# The scene stored on the light for each of the Aqara app's static scenes.
_EXPECTED_SCENE_IDS = {
    "h1_4th_of_july": 12,
    "h1_thanksgiving": 13,
    "h1_easter": 28,
    "h1_fathers_day": 30,
    "h1_mothers_day": 31,
    "h1_early_spring": 41,
    "h1_high_summer": 42,
    "h1_winter_snow": 43,
}


def test_every_h1_pattern_preset_has_a_stored_scene() -> None:
    assert set(_H1_PATTERN_PRESETS) == set(_EXPECTED_SCENE_IDS)


@pytest.mark.parametrize("key", sorted(_EXPECTED_SCENE_IDS))
def test_h1_pattern_preset_recalls_its_stored_scene(key: str) -> None:
    pods = [RGBColor(*c) for c in _H1_PATTERN_PRESETS[key]["segments"]]
    payload = z2m_h1.scene_payload(_pods(pods), "Eaves", PODS)
    assert payload == {"scene_id": _EXPECTED_SCENE_IDS[key]}


def test_repeat_sends_each_pod_colour_once_per_led_cell() -> None:
    pods = [[RED, WHITE, BLUE][i % 3] for i in range(PODS)]
    name, value = _decode(z2m_h1.scene_payload(_pods(pods), "Eaves", PODS))
    assert name == "custom_scene"
    assert value == {
        "mode": "repeat",
        "colors": ["#ff0000", "#ff0000", "#ffffff", "#ffffff", "#0000ff", "#0000ff"],
    }
    assert _converter_scene_bytes(name, value) <= CONVERTER_MAX_SCENE_BYTES


def test_repeat_of_four_pod_colours_is_refused() -> None:
    pods = [[RED, WHITE, BLUE, RGBColor(0, 255, 0)][i % 4] for i in range(PODS)]
    with pytest.raises(ServiceValidationError):
        z2m_h1.scene_payload(_pods(pods), "Eaves", PODS)


def test_one_colour_is_a_stretch_scene() -> None:
    payload = z2m_h1.scene_payload([SegmentColor(segment="1-35", color=BLUE)], "Eaves", PODS)
    assert _decode(payload)[1] == {"mode": "stretch", "colors": ["#0000ff"]}


def test_seven_equal_blocks_are_a_stretch_scene() -> None:
    colors = [RGBColor(10 * i + 1, 0, 0) for i in range(7)]
    pods = [colors[i // 5] for i in range(PODS)]
    _, value = _decode(z2m_h1.scene_payload(_pods(pods), "Eaves", PODS))
    assert value["mode"] == "stretch"
    assert len(value["colors"]) == 7


def test_blocks_of_whole_fifths_are_a_stretch_scene() -> None:
    pods = [RED] * 15 + [WHITE] * 5 + [BLUE] * 15
    _, value = _decode(z2m_h1.scene_payload(_pods(pods), "Eaves", PODS))
    assert value == {"mode": "stretch", "colors": ["#ff0000"] * 3 + ["#ffffff"] + ["#0000ff"] * 3}


def _gradient() -> list[RGBColor]:
    return [RGBColor(255 - i * 7, 0, i * 7) for i in range(PODS)]


@pytest.mark.parametrize(
    "segments",
    [
        pytest.param(_pods(_gradient()), id="gradient"),
        pytest.param(_pods([RED] * 34 + [RGBColor(0, 0, 0)]), id="pod_switched_off"),
        pytest.param(_pods([RED] * 20), id="partial_update"),
        pytest.param([SegmentColor(segment=18, color=RED)], id="single_pod"),
        pytest.param(
            [SegmentColor(segment=i + 1, color=RED, brightness=100) for i in range(PODS)],
            id="dimmed_pods",
        ),
        pytest.param(
            _pods([RGBColor(i * 30 + 1, 0, 0) for i in range(7)] * 5), id="repeat_of_7"
        ),
        pytest.param(_pods([RED] * 17 + [BLUE] * 18), id="unequal_blocks"),
        pytest.param(_pods([RED] * 12 + [WHITE] * 11 + [BLUE] * 12), id="blocks_off_the_grid"),
    ],
)
def test_pattern_that_no_scene_shows_is_refused(segments: list[SegmentColor]) -> None:
    with pytest.raises(ServiceValidationError) as err:
        z2m_h1.scene_payload(segments, "Eaves", PODS)
    assert err.value.translation_key == "h1_z2m_pattern_needs_zha"
    assert err.value.translation_placeholders["device"] == "Eaves"


def test_refusal_message_is_translated() -> None:
    import pathlib

    strings = json.loads(
        (
            pathlib.Path(z2m_h1.__file__).parent / "translations" / "en.json"
        ).read_text()
    )
    message = strings["exceptions"]["h1_z2m_pattern_needs_zha"]["message"]
    for placeholder in ("{device}", "{repeat}", "{stretch}"):
        assert placeholder in message


# --- Music sync ---


def test_music_sync_effects_map_by_attribute_value() -> None:
    assert set(z2m_h1.MUSIC_SYNC_EFFECTS) == set(H1_MUSIC_SYNC_EFFECTS)
    for ours, theirs in z2m_h1.MUSIC_SYNC_EFFECTS.items():
        assert FLOW_MODES[ours] == CONVERTER_MUSIC_EFFECTS[theirs]


def test_music_sync_payload() -> None:
    on = z2m_h1.music_sync_payload(True, "high", "running", "Eaves")
    assert on == {"music_sync_sensitivity": 80, "music_sync_effect": "dash", "music_sync": "ON"}
    assert list(on)[-1] == "music_sync"  # switched on after effect and sensitivity
    assert z2m_h1.music_sync_payload(False, "low", "stretch", "Eaves") == {"music_sync": "OFF"}
    with pytest.raises(ServiceValidationError):
        z2m_h1.music_sync_payload(True, "low", "rainbow", "Eaves")


# --- MQTT backend ---

IEEE_H1 = "0x54ef441000c0ffee"
H1_NAME = "Eaves lights"


def _bridge_devices(*models: tuple[str, str, str]) -> str:
    return json.dumps(
        [
            {"ieee_address": ieee, "friendly_name": name, "model_id": model, "manufacturer": "Aqara"}
            for ieee, name, model in models
        ]
    )


@pytest.fixture
async def h1_backend(
    hass: HomeAssistant,
    mock_config_entry,  # noqa: F811
    mock_state_manager,  # noqa: F811
    mock_cct_sequence_manager,  # noqa: F811
    mock_segment_sequence_manager,  # noqa: F811
    mock_mqtt_wait,  # noqa: F811
):
    """A real MQTTBackend that discovered one H1 with a light entity."""
    entry, subscribe_calls = await _setup_entry_with_real_backend(
        hass, mock_config_entry, mock_state_manager,
        mock_cct_sequence_manager, mock_segment_sequence_manager, mock_mqtt_wait,
    )
    entity_id = er.async_get(hass).async_get_or_create(
        domain="light", platform="mqtt", unique_id=f"{IEEE_H1}_light_zigbee2mqtt"
    ).entity_id
    _fire_bridge_devices(
        subscribe_calls,
        _bridge_devices(
            (IEEE_H1, H1_NAME, MODEL_H1_OUTDOOR),
            ("0x54ef441000c0ff01", "String lights", "lumi.models.4447_6205"),
        ),
    )
    await hass.async_block_till_done()
    backend = hass.data[DOMAIN]["entries"][entry.entry_id]["backend"]
    return SimpleNamespace(backend=backend, entry=entry, entity_id=entity_id)


def _published(publish: AsyncMock) -> list[tuple[str, dict]]:
    return [(c.args[1], json.loads(c.args[2])) for c in publish.await_args_list]


async def test_h1_is_discovered_by_model_id(h1_backend) -> None:
    backend, entry = h1_backend.backend, h1_backend.entry
    assert backend.is_entity_supported(h1_backend.entity_id) == (True, "")
    device = backend.get_device_for_entity(h1_backend.entity_id)
    assert device.model_id == MODEL_H1_OUTDOOR
    assert device.backend_type == "z2m"
    # The String Lights H1 (4447_6205) is not supported yet
    models = {d.model_id for d in entry.runtime_data.devices.values()}
    assert models == {MODEL_H1_OUTDOOR}


async def test_effect_publishes_custom_effect(h1_backend) -> None:
    effect = DynamicEffect(
        effect=EffectType.STARRY, effect_speed=20, effect_colors=[RGBColor(255, 200, 140), BLUE]
    )
    with patch("homeassistant.components.mqtt.async_publish", new_callable=AsyncMock) as pub:
        await h1_backend.backend.async_send_effect(h1_backend.entity_id, effect)
    ((topic, payload),) = _published(pub)
    assert topic == f"zigbee2mqtt/{H1_NAME}/set"
    assert payload == {"custom_effect": '{"effect": 15, "speed": 20, "colors": ["#ffc88c", "#0000ff"]}'}


async def test_speed_change_resends_the_effect(h1_backend) -> None:
    effect = DynamicEffect(effect=EffectType.METEOR, effect_speed=20, effect_colors=[RED])
    with patch("homeassistant.components.mqtt.async_publish", new_callable=AsyncMock) as pub:
        await h1_backend.backend.async_send_effect(h1_backend.entity_id, effect)
        await h1_backend.backend.async_write_effect_speed(h1_backend.entity_id, 70)
    payloads = [json.loads(p["custom_effect"]) for _, p in _published(pub)]
    assert [p["speed"] for p in payloads] == [20, 70]


async def test_app_pattern_preset_publishes_its_stored_scene(h1_backend) -> None:
    pattern = [RGBColor(*c) for c in SEGMENT_PATTERN_PRESETS["h1_thanksgiving"]["segments"]]
    with patch("homeassistant.components.mqtt.async_publish", new_callable=AsyncMock) as pub:
        await h1_backend.backend.async_send_segment_pattern(h1_backend.entity_id, _pods(pattern))
    ((topic, payload),) = _published(pub)
    assert topic == f"zigbee2mqtt/{H1_NAME}/set"
    assert payload == {"scene_id": 13}


async def test_static_pattern_publishes_custom_scene(h1_backend) -> None:
    pattern = [[RED, WHITE][i % 2] for i in range(PODS)]
    with patch("homeassistant.components.mqtt.async_publish", new_callable=AsyncMock) as pub:
        await h1_backend.backend.async_send_segment_pattern(h1_backend.entity_id, _pods(pattern))
    ((topic, payload),) = _published(pub)
    assert topic == f"zigbee2mqtt/{H1_NAME}/set"
    assert json.loads(payload["custom_scene"]) == {
        "mode": "repeat",
        "colors": ["#ff0000", "#ff0000", "#ffffff", "#ffffff"],
    }
    assert "segment_colors" not in payload


async def test_refused_pattern_publishes_nothing(h1_backend) -> None:
    with (
        patch("homeassistant.components.mqtt.async_publish", new_callable=AsyncMock) as pub,
        pytest.raises(ServiceValidationError),
    ):
        await h1_backend.backend.async_send_segment_pattern(
            h1_backend.entity_id, _pods(_gradient())
        )
    pub.assert_not_awaited()


async def test_music_sync_publishes_converter_properties(h1_backend) -> None:
    with patch("homeassistant.components.mqtt.async_publish", new_callable=AsyncMock) as pub:
        await h1_backend.backend.async_send_music_sync(h1_backend.entity_id, True, "low", "blink")
        await h1_backend.backend.async_stop_music_sync(h1_backend.entity_id)
    assert _published(pub) == [
        (
            f"zigbee2mqtt/{H1_NAME}/set",
            {"music_sync_sensitivity": 30, "music_sync_effect": "flash", "music_sync": "ON"},
        ),
        (f"zigbee2mqtt/{H1_NAME}/set", {"music_sync": "OFF"}),
    ]


# --- Services: a refused pattern changes nothing ---

H1 = "light.eaves"


def _z2m_h1() -> AqaraDevice:
    return AqaraDevice(
        identifier=IEEE_H1, name="Eaves", model_id=MODEL_H1_OUTDOOR, manufacturer="Aqara",
        backend_type="z2m",
    )


def _service_mocks():
    hass = MagicMock()
    hass.services.async_call = AsyncMock()
    controller = MagicMock(stop_all_for_entity=AsyncMock())
    hass.data = {DOMAIN: {"entity_controller": controller, "entries": {}}}
    backend = MagicMock()
    backend.get_device_for_entity.return_value = _z2m_h1()
    backend.async_send_segment_pattern = AsyncMock()
    return hass, backend, MagicMock(), controller


def _service_patches(module, backend, state_manager):
    return [
        patch.object(module, "_resolve_entity_ids", side_effect=lambda h, ids: list(ids)),
        patch.object(module, "_validate_supported_entities"),
        patch.object(
            module, "_get_instance_components_for_entity",
            return_value=(backend, state_manager, "entry"),
        ),
        patch.object(module, "_get_context_and_record", return_value=None),
        patch.object(module, "_ensure_light_on", AsyncMock()),
    ]


async def _set_pattern(hass, backend, state_manager, **data) -> None:
    call = SimpleNamespace(data={"entity_id": [H1], "brightness": 50, **data})
    patches = _service_patches(segment_services, backend, state_manager) + [
        patch.object(segment_services, "get_preset_store", return_value=None),
        patch.object(segment_services, "_get_zones_for_device", return_value=None),
    ]
    for p in patches:
        p.start()
    try:
        await segment_services.handle_set_segment_pattern(hass, call)  # type: ignore[arg-type]
    finally:
        for p in patches:
            p.stop()


async def test_service_sends_a_preset_that_maps() -> None:
    hass, backend, state_manager, _ = _service_mocks()
    await _set_pattern(hass, backend, state_manager, preset="h1_4th_of_july")
    backend.async_send_segment_pattern.assert_awaited_once()
    state_manager.mark_effect_active.assert_called_once()


async def test_service_refuses_a_per_pod_pattern_before_changing_anything() -> None:
    hass, backend, state_manager, controller = _service_mocks()
    colors = [{"segment": i + 1, "color": {"r": 255, "g": i * 7, "b": 0}} for i in range(PODS)]
    with pytest.raises(ServiceValidationError) as err:
        await _set_pattern(hass, backend, state_manager, segment_colors=colors)
    assert err.value.translation_key == "h1_z2m_pattern_needs_zha"
    backend.async_send_segment_pattern.assert_not_awaited()
    hass.services.async_call.assert_not_awaited()  # no brightness change either
    state_manager.capture_state.assert_not_called()
    controller.stop_all_for_entity.assert_not_awaited()


async def test_gradient_service_is_refused_before_changing_anything() -> None:
    hass, backend, state_manager, _ = _service_mocks()
    call = SimpleNamespace(
        data={"entity_id": [H1], "brightness": 50, "color_1": [255, 0, 0], "color_2": [0, 0, 255]}
    )
    patches = _service_patches(segment_services, backend, state_manager) + [
        patch.object(segment_services, "_get_zones_for_device", return_value=None),
    ]
    for p in patches:
        p.start()
    try:
        with pytest.raises(ServiceValidationError):
            await segment_services.handle_create_gradient(hass, call)  # type: ignore[arg-type]
    finally:
        for p in patches:
            p.stop()
    backend.async_send_segment_pattern.assert_not_awaited()
    hass.services.async_call.assert_not_awaited()
    state_manager.capture_state.assert_not_called()


async def _start_sequence(hass, backend, state_manager, manager, **data) -> None:
    hass.data[DOMAIN]["entries"] = {"entry": {"segment_sequence_manager": manager}}
    call = SimpleNamespace(
        data={
            "entity_id": [H1],
            "step_1_segments": "all",
            "step_1_mode": "blocks_repeat",
            "step_1_color_1": [255, 0, 0],
            "step_1_color_2": [0, 0, 255],
            **data,
        }
    )
    patches = _service_patches(segment_sequence, backend, state_manager)
    for p in patches:
        p.start()
    try:
        await segment_sequence.handle_start_segment_sequence(hass, call)  # type: ignore[arg-type]
    finally:
        for p in patches:
            p.stop()


def _sequence_manager():
    from custom_components.aqara_advanced_lighting.segment_sequence_manager import (
        SegmentSequenceManager,
    )

    manager = MagicMock()
    manager.start_synchronized_group = AsyncMock(return_value=["id"])
    real = SegmentSequenceManager.__new__(SegmentSequenceManager)
    manager._parse_segment_range = lambda s, total, entity_id=None: list(range(1, total + 1))
    manager._generate_segment_colors = real._generate_segment_colors
    return manager


async def test_sequence_of_whole_string_steps_starts() -> None:
    hass, backend, state_manager, _ = _service_mocks()
    manager = _sequence_manager()
    await _start_sequence(hass, backend, state_manager, manager)
    manager.start_synchronized_group.assert_awaited_once()


@pytest.mark.parametrize(
    "data",
    [
        pytest.param({"step_1_activation_pattern": "sequential_forward"}, id="pod_by_pod"),
        pytest.param({"clear_segments": True}, id="clear_segments"),
        pytest.param({"step_1_mode": "gradient"}, id="gradient_step"),
    ],
)
async def test_sequence_the_light_cannot_show_is_refused(data: dict) -> None:
    hass, backend, state_manager, controller = _service_mocks()
    manager = _sequence_manager()
    with pytest.raises(ServiceValidationError):
        await _start_sequence(hass, backend, state_manager, manager, **data)
    manager.start_synchronized_group.assert_not_awaited()
    state_manager.capture_state.assert_not_called()
    controller.stop_all_for_entity.assert_not_awaited()
