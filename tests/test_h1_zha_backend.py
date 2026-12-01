"""Tests for the H1 Outdoor Lights paths of the ZHA backend."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.aqara_advanced_lighting import h1_protocol as p
from custom_components.aqara_advanced_lighting.const import MODEL_H1_OUTDOOR
from custom_components.aqara_advanced_lighting.light_capabilities import (
    get_device_capabilities,
    supports_effect_segments,
    supports_segment_addressing,
)
from custom_components.aqara_advanced_lighting.models import (
    AqaraDevice,
    DynamicEffect,
    EffectType,
    RGBColor,
    SegmentColor,
)
from custom_components.aqara_advanced_lighting.panel import _classify_device_type
from custom_components.aqara_advanced_lighting.services.segments import (
    _preset_allows_model,
)
from custom_components.aqara_advanced_lighting.zha_backend import (
    SUPPORTED_MODELS,
    ZHABackend,
    _get_device_family,
    find_devices_without_aqara_quirk,
)

IEEE = "00:11:22:33:44:55:66:77"
ENTITY = "light.outdoor_lights"


def _backend(state_xy: tuple[float, float] | None = None) -> ZHABackend:
    hass = MagicMock()
    if state_xy is None:
        hass.states.get.return_value = None
    else:
        hass.states.get.return_value = SimpleNamespace(
            state="on", attributes={"xy_color": list(state_xy)}
        )
    entry = MagicMock()
    entry.runtime_data.aqara_devices = {
        IEEE: AqaraDevice(
            identifier=IEEE, name="Outdoor", model_id=MODEL_H1_OUTDOOR,
            manufacturer="Aqara", backend_type="zha",
        )
    }
    backend = ZHABackend(hass, entry)
    backend._entity_to_ieee[ENTITY] = IEEE
    backend._h1 = MagicMock()
    backend._h1.preview_effect = AsyncMock()
    backend._h1.write_attribute = AsyncMock()
    backend._h1.can_fragment = MagicMock(return_value=True)
    # EffectOperationState: our last pattern is still being previewed
    backend._h1.read_attribute = AsyncMock(return_value=p.OPERATION_PREVIEWING)
    return backend


def test_h1_is_a_supported_model_on_both_backends() -> None:
    from custom_components.aqara_advanced_lighting.mqtt_backend import (
        SUPPORTED_MODELS as Z2M_MODELS,
    )

    assert MODEL_H1_OUTDOOR in SUPPORTED_MODELS
    assert MODEL_H1_OUTDOOR in Z2M_MODELS  # through the converter (z2m_h1.py)
    assert _get_device_family(MODEL_H1_OUTDOOR) == "h1"
    assert _classify_device_type(MODEL_H1_OUTDOOR) == "h1_outdoor"


def test_h1_capabilities() -> None:
    caps = get_device_capabilities(MODEL_H1_OUTDOOR)
    assert caps is not None
    assert caps.segment_count == p.DEFAULT_POD_COUNT
    assert EffectType.STARRY in caps.supported_effects
    assert EffectType.CANDLELIGHT in caps.supported_effects
    assert EffectType.RAINBOW1 not in caps.supported_effects
    assert supports_segment_addressing(MODEL_H1_OUTDOOR)
    assert not supports_effect_segments(MODEL_H1_OUTDOOR)


def test_h1_needs_no_quirk() -> None:
    device = MagicMock()
    device.model = MODEL_H1_OUTDOOR
    device.device.model = MODEL_H1_OUTDOOR
    device.device.endpoints = {1: MagicMock(in_clusters={})}
    gateway = MagicMock(devices={IEEE: device})
    assert find_devices_without_aqara_quirk(gateway) == []


def test_t1_strip_presets_fit_h1() -> None:
    assert _preset_allows_model(["lumi.light.acn132"], MODEL_H1_OUTDOOR)
    assert not _preset_allows_model(["lumi.light.acn031"], MODEL_H1_OUTDOOR)
    assert not _preset_allows_model([MODEL_H1_OUTDOOR], "lumi.light.acn132")


async def test_effect_is_previewed() -> None:
    backend = _backend()
    effect = DynamicEffect(
        effect=EffectType.STARRY, effect_speed=20,
        effect_colors=[RGBColor(255, 120, 0), RGBColor(255, 200, 150)],
    )
    await backend.async_send_effect(ENTITY, effect)
    backend._h1.preview_effect.assert_awaited_once()
    ieee, payload = backend._h1.preview_effect.await_args.args
    assert ieee == IEEE
    assert payload[p.KEY_ACTION_TYPE] == p.ACTION_DYNAMIC
    assert payload[p.KEY_DYNAMIC_EFFECT_ID] == 15
    assert payload[p.KEY_SPEED] == 20
    assert payload[p.KEY_COLOR_COUNT] == 2


async def test_speed_change_resends_effect() -> None:
    backend = _backend()
    effect = DynamicEffect(
        effect=EffectType.CHASE, effect_speed=20, effect_colors=[RGBColor(255, 0, 0)]
    )
    await backend.async_send_effect(ENTITY, effect)
    await backend.async_write_effect_speed(ENTITY, 70)
    assert backend._h1.preview_effect.await_count == 2
    assert backend._h1.preview_effect.await_args.args[1][p.KEY_SPEED] == 70


async def test_segments_merge_into_remembered_pattern() -> None:
    backend = _backend(state_xy=(0.5, 0.4))
    await backend.async_send_segment_pattern(
        ENTITY, [SegmentColor(segment="1-2", color=RGBColor(255, 0, 0))]
    )
    await backend.async_send_segment_pattern(
        ENTITY,
        [
            SegmentColor(segment=35, color=RGBColor(0, 0, 255), brightness=127),
            SegmentColor(segment=3, color=RGBColor(0, 0, 0)),
        ],
    )
    pattern = backend._h1.preview_effect.await_args.args[1]
    segments = pattern[p.KEY_SEGMENT_LIST]
    assert sum(s[p.KEY_LED_GRID_COUNT] for s in segments) == p.DEFAULT_POD_COUNT * p.CELLS_PER_POD
    red = p.pack_rgb(255, 0, 0)
    start = p.pack_xy(0.5, 0.4)
    assert segments[0] == {9: 4, 6: 100, 4: red}  # pods 1-2 kept from the first call
    assert segments[1][p.KEY_RELATIVE_LEVEL] == 0  # pod 3 off
    assert segments[2] == {9: 62, 6: 100, 4: start}  # untouched pods keep the light's colour
    assert segments[3][p.KEY_RELATIVE_LEVEL] == 50  # pod 35 at half brightness


@pytest.mark.parametrize(("effect", "expected_mode"), [("pulse", 2), ("blink", 4)])
async def test_music_sync(effect: str, expected_mode: int) -> None:
    backend = _backend()
    await backend.async_send_music_sync(ENTITY, True, "high", effect)
    calls = [c.args[1:] for c in backend._h1.write_attribute.await_args_list]
    assert calls == [
        (p.ATTR_FLOW_MODE_SENSITIVITY, p.ZCL_UINT8, 80),
        (p.ATTR_FLOW_MODE, p.ZCL_ENUM8, expected_mode),
        (p.ATTR_ENABLE_FLOW_MODE, p.ZCL_BOOL, 1),
    ]
    backend._h1.write_attribute.reset_mock()
    await backend.async_stop_music_sync(ENTITY)
    assert [c.args[1:] for c in backend._h1.write_attribute.await_args_list] == [
        (p.ATTR_ENABLE_FLOW_MODE, p.ZCL_BOOL, 0)
    ]


async def test_pattern_is_not_reused_after_an_effect() -> None:
    backend = _backend(state_xy=(0.5, 0.4))
    red = p.pack_rgb(255, 0, 0)
    await backend.async_send_segment_pattern(
        ENTITY, [SegmentColor(segment="1-35", color=RGBColor(255, 0, 0))]
    )
    await backend.async_send_effect(
        ENTITY,
        DynamicEffect(effect=EffectType.CHASE, effect_speed=20, effect_colors=[RGBColor(0, 0, 255)]),
    )
    await backend.async_send_segment_pattern(
        ENTITY, [SegmentColor(segment=1, color=RGBColor(0, 255, 0))]
    )
    segments = backend._h1.preview_effect.await_args.args[1][p.KEY_SEGMENT_LIST]
    assert all(seg[p.KEY_COLOR_XY] != red for seg in segments[1:])  # no stale red pods
    assert segments[-1][p.KEY_COLOR_XY] == p.pack_xy(0.5, 0.4)


async def test_pattern_is_not_reused_once_the_preview_ended() -> None:
    backend = _backend(state_xy=(0.5, 0.4))
    await backend.async_send_segment_pattern(
        ENTITY, [SegmentColor(segment="1-35", color=RGBColor(255, 0, 0))]
    )
    backend._h1.read_attribute.return_value = p.OPERATION_IDLE  # e.g. a plain colour was set
    await backend.async_send_segment_pattern(
        ENTITY, [SegmentColor(segment=1, color=RGBColor(0, 255, 0))]
    )
    segments = backend._h1.preview_effect.await_args.args[1][p.KEY_SEGMENT_LIST]
    assert segments[-1] == {9: 68, 6: 100, 4: p.pack_xy(0.5, 0.4)}


async def test_full_pattern_skips_the_state_read() -> None:
    backend = _backend()
    await backend.async_send_segment_pattern(
        ENTITY, [SegmentColor(segment="1-35", color=RGBColor(255, 0, 0))]
    )
    backend._h1.read_attribute.assert_not_awaited()


@pytest.mark.parametrize("operation", ["effect", "pattern", "music"])
async def test_failures_are_raised(operation: str) -> None:
    from homeassistant.exceptions import HomeAssistantError

    from custom_components.aqara_advanced_lighting.h1_client import H1Error

    backend = _backend()
    backend._h1.preview_effect.side_effect = H1Error("needs a Silicon Labs coordinator")
    backend._h1.write_attribute.side_effect = H1Error("no response")
    with pytest.raises(HomeAssistantError):
        if operation == "effect":
            await backend.async_send_effect(
                ENTITY,
                DynamicEffect(effect=EffectType.STARRY, effect_speed=5, effect_colors=[RGBColor(1, 2, 3)]),
            )
        elif operation == "pattern":
            await backend.async_send_segment_pattern(
                ENTITY, [SegmentColor(segment="1-35", color=RGBColor(255, 0, 0))]
            )
        else:
            await backend.async_send_music_sync(ENTITY, True, "low", "pulse")
    assert backend._h1_pods == {} and backend._h1_effects == {}



async def test_music_sync_never_substitutes_an_effect() -> None:
    from homeassistant.exceptions import HomeAssistantError

    backend = _backend()
    with pytest.raises(HomeAssistantError):
        await backend.async_send_music_sync(ENTITY, True, "low", "random")
    backend._h1.write_attribute.assert_not_awaited()


async def test_failed_pattern_keeps_the_remembered_one() -> None:
    from homeassistant.exceptions import HomeAssistantError

    from custom_components.aqara_advanced_lighting.h1_client import H1Error

    backend = _backend()
    await backend.async_send_segment_pattern(
        ENTITY, [SegmentColor(segment="1-35", color=RGBColor(255, 0, 0))]
    )
    remembered = list(backend._h1_pods[IEEE])
    backend._h1.preview_effect.side_effect = H1Error("no response")
    with pytest.raises(HomeAssistantError):
        await backend.async_send_segment_pattern(
            ENTITY, [SegmentColor(segment=1, color=RGBColor(0, 255, 0))]
        )
    assert backend._h1_pods[IEEE] == remembered


async def test_zigbee_delivery_errors_are_reported() -> None:
    from homeassistant.exceptions import HomeAssistantError
    from zigpy.exceptions import DeliveryError

    backend = _backend()
    backend._h1.preview_effect.side_effect = DeliveryError("Failed to deliver message")
    with pytest.raises(HomeAssistantError) as err:
        await backend.async_send_segment_pattern(
            ENTITY, [SegmentColor(segment="1-35", color=RGBColor(255, 0, 0))]
        )
    assert err.value.translation_key == "h1_command_failed"
    assert "deliver" in err.value.translation_placeholders["error"]


async def test_state_read_errors_fall_back_to_a_rebuild() -> None:
    from zigpy.exceptions import DeliveryError

    backend = _backend(state_xy=(0.5, 0.4))
    await backend.async_send_segment_pattern(
        ENTITY, [SegmentColor(segment="1-35", color=RGBColor(255, 0, 0))]
    )
    backend._h1.read_attribute.side_effect = DeliveryError("Failed to deliver message")
    await backend.async_send_segment_pattern(
        ENTITY, [SegmentColor(segment=1, color=RGBColor(0, 255, 0))]
    )
    segments = backend._h1.preview_effect.await_args.args[1][p.KEY_SEGMENT_LIST]
    assert segments[-1][p.KEY_COLOR_XY] == p.pack_xy(0.5, 0.4)


async def test_overlapping_partial_updates_both_land() -> None:
    import asyncio

    backend = _backend()
    await backend.async_send_segment_pattern(
        ENTITY, [SegmentColor(segment="1-35", color=RGBColor(255, 0, 0))]
    )

    async def slow_preview(*args, **kwargs):
        await asyncio.sleep(0.01)

    backend._h1.preview_effect.side_effect = slow_preview
    await asyncio.gather(
        backend.async_send_segment_pattern(ENTITY, [SegmentColor(segment=1, color=RGBColor(0, 255, 0))]),
        backend.async_send_segment_pattern(ENTITY, [SegmentColor(segment=35, color=RGBColor(0, 0, 255))]),
    )
    pods = backend._h1_pods[IEEE]
    assert pods[0].color_xy == p.pack_rgb(0, 255, 0)
    assert pods[34].color_xy == p.pack_rgb(0, 0, 255)


async def test_eight_colours_need_fragmentation() -> None:
    from homeassistant.exceptions import HomeAssistantError

    backend = _backend()
    backend._h1.can_fragment.return_value = False
    eight = [RGBColor(255, i * 30, 0) for i in range(8)]
    with pytest.raises(HomeAssistantError):
        await backend.async_send_effect(
            ENTITY, DynamicEffect(effect=EffectType.STARRY, effect_speed=20, effect_colors=eight)
        )
    backend._h1.preview_effect.assert_not_awaited()
    await backend.async_send_effect(
        ENTITY, DynamicEffect(effect=EffectType.STARRY, effect_speed=20, effect_colors=eight[:7])
    )
    backend._h1.preview_effect.assert_awaited_once()


def test_seven_colour_effect_fits_one_frame() -> None:
    from custom_components.aqara_advanced_lighting.h1_client import MAX_UNFRAGMENTED_FRAME

    most = [p.pack_rgb(255, i * 30, 0) for i in range(p.MAX_UNFRAGMENTED_EFFECT_COLORS)]
    data = p.encode_effect_data(p.build_dynamic_effect("starry", 100, most))
    assert 5 + len(p.payload_preview_effect(data)) <= MAX_UNFRAGMENTED_FRAME
    one_more = most + [p.pack_rgb(1, 2, 3)]
    data = p.encode_effect_data(p.build_dynamic_effect("starry", 100, one_more))
    assert 5 + len(p.payload_preview_effect(data)) > MAX_UNFRAGMENTED_FRAME
