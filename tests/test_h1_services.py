"""Service-level behaviour for the H1: failures, brightness order, music sync effects."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from custom_components.aqara_advanced_lighting.const import (
    DOMAIN,
    EVENT_EFFECT_ACTIVATED,
    MODEL_H1_OUTDOOR,
    MODEL_T1_STRIP,
)
from custom_components.aqara_advanced_lighting.models import AqaraDevice
from custom_components.aqara_advanced_lighting.services import effects, music_sync

H1, STRIP = "light.h1", "light.strip"


def _device(model: str, entity_id: str) -> AqaraDevice:
    return AqaraDevice(
        identifier=entity_id, name=entity_id, model_id=model, manufacturer="Aqara", backend_type="zha"
    )


def _hass() -> MagicMock:
    hass = MagicMock()
    hass.services.async_call = AsyncMock()
    hass.data = {DOMAIN: {"entity_controller": MagicMock(stop_all_for_entity=AsyncMock()), "entries": {}}}
    return hass


def _backend(devices: dict[str, AqaraDevice]) -> MagicMock:
    backend = MagicMock()
    backend.get_device_for_entity.side_effect = devices.get
    backend.async_send_effect = AsyncMock()
    backend.async_send_batch_effects = AsyncMock(return_value={})
    backend.async_send_music_sync = AsyncMock()
    backend.async_stop_effect = AsyncMock()
    return backend


def _patches(module, backend: MagicMock, state_manager: MagicMock):
    return (
        patch.object(module, "_resolve_entity_ids", side_effect=lambda h, ids: list(ids)),
        patch.object(module, "_validate_supported_entities"),
        patch.object(
            module, "_get_instance_components_for_entity",
            return_value=(backend, state_manager, "entry"),
        ),
        patch.object(module, "_get_context_and_record", return_value=None),
    )


async def _set_effect(hass, backend, state_manager, entity_ids, **data) -> None:
    call = SimpleNamespace(
        data={"entity_id": entity_ids, "effect": "starry", "speed": 20, "color_1": [255, 120, 20], **data},
        context=SimpleNamespace(user_id=None),
    )
    p1, p2, p3, p4 = _patches(effects, backend, state_manager)
    with p1, p2, p3, p4, patch.object(effects, "_ensure_light_on", AsyncMock()):
        await effects.handle_set_dynamic_effect(hass, call)  # type: ignore[arg-type]


async def test_failed_effect_is_not_marked_active() -> None:
    hass, state_manager = _hass(), MagicMock()
    backend = _backend({H1: _device(MODEL_H1_OUTDOOR, H1)})
    backend.async_send_effect.side_effect = HomeAssistantError("needs a Silicon Labs coordinator")
    with pytest.raises(HomeAssistantError):
        await _set_effect(hass, backend, state_manager, [H1])
    state_manager.mark_effect_active.assert_not_called()
    fired = [c.args[0] for c in hass.bus.async_fire.call_args_list]
    assert EVENT_EFFECT_ACTIVATED not in fired


async def test_failures_in_a_synchronised_batch_are_reported() -> None:
    hass, state_manager = _hass(), MagicMock()
    devices = {H1: _device(MODEL_H1_OUTDOOR, H1), "light.h1b": _device(MODEL_H1_OUTDOOR, "light.h1b")}
    backend = _backend(devices)
    backend.async_send_batch_effects.return_value = {"light.h1b": "no response"}
    with pytest.raises(HomeAssistantError):
        await _set_effect(hass, backend, state_manager, [H1, "light.h1b"])
    marked = [c.args[0] for c in state_manager.mark_effect_active.call_args_list]
    assert marked == [H1]


async def test_h1_brightness_is_set_before_the_effect() -> None:
    hass, state_manager = _hass(), MagicMock()
    backend = _backend({H1: _device(MODEL_H1_OUTDOOR, H1)})
    order: list[str] = []
    hass.services.async_call.side_effect = lambda *a, **k: order.append("brightness")
    backend.async_send_effect.side_effect = lambda *a, **k: order.append("effect")
    await _set_effect(hass, backend, state_manager, [H1], brightness=40)
    assert order == ["brightness", "effect"]


async def _music(hass, backend, state_manager, entity_ids, **data) -> None:
    call = SimpleNamespace(data={"entity_id": entity_ids, "enabled": True, **data})
    p1, p2, p3, p4 = _patches(music_sync, backend, state_manager)
    with p1, p2, p3, p4:
        await music_sync.handle_set_music_sync(hass, call)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("model", "requested", "sent"),
    [
        (MODEL_H1_OUTDOOR, None, "stretch"),  # per-model default, not "random"
        (MODEL_T1_STRIP, None, "random"),
        (MODEL_H1_OUTDOOR, "blink", "blink"),
    ],
)
async def test_music_sync_effect_defaults(model: str, requested, sent: str) -> None:
    hass, state_manager = _hass(), MagicMock()
    state_manager.has_stored_state.return_value = True
    state_manager.get_device_state.return_value = None
    backend = _backend({H1: _device(model, H1)})
    data = {"audio_effect": requested} if requested else {}
    await _music(hass, backend, state_manager, [H1], **data)
    assert backend.async_send_music_sync.await_args.args[3] == sent
    event = hass.bus.async_fire.call_args.args[1]
    assert event["audio_effect"] == sent


@pytest.mark.parametrize(
    ("model", "effect"), [(MODEL_T1_STRIP, "pulse"), (MODEL_H1_OUTDOOR, "rainbow")]
)
async def test_music_sync_rejects_effects_of_the_other_model(model: str, effect: str) -> None:
    hass, state_manager = _hass(), MagicMock()
    backend = _backend({H1: _device(model, H1), STRIP: _device(MODEL_T1_STRIP, STRIP)})
    with pytest.raises(ServiceValidationError):
        await _music(hass, backend, state_manager, [STRIP, H1], audio_effect=effect)
    backend.async_send_music_sync.assert_not_awaited()
