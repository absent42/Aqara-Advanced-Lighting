"""Zigbee2MQTT payloads for the Permanent Outdoor Lights H1.

Zigbee2MQTT drives the H1's Lighting cluster (0xFC0F) through its own
converter, so this backend cannot send the raw EffectData that the ZHA
backend builds in h1_protocol.py. It publishes the converter's properties
instead (zigbee-herdsman-converters PR #13997, `lumiStringLights*` extends):

- ``custom_effect``: a JSON text ``{"effect": id, "speed": 1-100,
  "colors": [...]}``. The converter's effect names differ from the
  integration's, so the effect is sent as its DynamicEffectId, which the
  converter accepts in place of a name.
- ``custom_scene``: a JSON text ``{"mode": "stretch" | "gradient" |
  "repeat", "colors": [...]}`` for a static pattern.
- ``music_sync`` (ON/OFF), ``music_sync_effect`` (stretch, pulse, dash,
  flash) and ``music_sync_sensitivity`` (1-100).

The converter cannot send a per-pod pattern. A segment pattern is mapped to
``custom_scene`` only when the scene shows exactly the requested pods:

- ``repeat`` gives each colour one LED cell and repeats the colours along
  the string. An H1 pod holds CELLS_PER_POD cells, so each pod colour is
  sent CELLS_PER_POD times: a pattern whose pods repeat with a period of up
  to MAX_REPEAT_COLORS colours maps to it (the last repetition may be cut
  short by the end of the string).
- ``stretch`` splits the string into as many equal parts as there are
  colours, so a pattern made of up to MAX_STRETCH_COLORS equal blocks of
  whole pods maps to it. On a 35-pod string that is 1, 5 or 7 blocks.
- ``gradient`` is never used: the light blends the colours itself, and
  its blend is not the one the integration computes per pod.

- A built-in H1 pattern preset (the Aqara app's static scenes) recalls the
  scene stored on the light with ``scene_id``: that is the app's own scene,
  and most of them repeat 5-6 colours, more than a ``repeat`` scene takes.

Anything else raises a ServiceValidationError and nothing is published.
This module has no MQTT dependency so the mapping can be tested on its own.
"""

from __future__ import annotations

import json
from typing import Any, Final

from homeassistant.exceptions import ServiceValidationError

from .const import DOMAIN, H1_MUSIC_SYNC_SENSITIVITY
from .h1_protocol import (
    CELLS_PER_POD,
    DEFAULT_POD_COUNT,
    DYNAMIC_EFFECT_IDS,
    H1_EFFECTS,
)
from .models import DynamicEffect, RGBColor, SegmentColor
from .presets import SEGMENT_PATTERN_PRESETS
from .segment_utils import parse_segment_range

# Converter properties.
PROP_CUSTOM_EFFECT: Final = "custom_effect"
PROP_CUSTOM_SCENE: Final = "custom_scene"
PROP_MUSIC_SYNC: Final = "music_sync"
PROP_MUSIC_SYNC_EFFECT: Final = "music_sync_effect"
PROP_MUSIC_SYNC_SENSITIVITY: Final = "music_sync_sensitivity"
PROP_SCENE_ID: Final = "scene_id"

SCENE_MODE_REPEAT: Final = "repeat"
SCENE_MODE_STRETCH: Final = "stretch"

# Colours that still fit the converter's 70-byte scene: an effect or a
# stretch scene takes 7 bytes per colour (8 colours: 69-70 bytes), a repeat
# scene 9 bytes per colour (6 colours: 65 bytes, 7 colours: 74). A repeat
# scene's colours are LED cells, CELLS_PER_POD per pod, so it repeats up to
# 6 // CELLS_PER_POD = 3 pod colours.
MAX_EFFECT_COLORS: Final = 8
MAX_STRETCH_COLORS: Final = 8
_MAX_REPEAT_CELLS: Final = 6
MAX_REPEAT_COLORS: Final = _MAX_REPEAT_CELLS // CELLS_PER_POD

# Pods of each built-in pattern preset that has a scene stored on the light
_PRESET_SCENES: Final[dict[tuple[tuple[int, int, int], ...], int]] = {
    tuple(tuple(c) for c in preset["segments"]): preset["scene_id"]
    for preset in SEGMENT_PATTERN_PRESETS.values()
    if "scene_id" in preset
}

# Music sync effects by the integration's name (h1_protocol.FLOW_MODES ids
# 1-4) -> the converter's name for the same value of attribute 0x0015.
MUSIC_SYNC_EFFECTS: Final[dict[str, str]] = {
    "stretch": "stretch",  # 1
    "pulse": "pulse",  # 2
    "running": "dash",  # 3
    "blink": "flash",  # 4
}

# Black has no chromaticity and the converter refuses it. The ZHA backend
# sends black effect colours as the D65 white point (h1_protocol.pack_rgb),
# which is sRGB white, so the same colour is sent here.
_BLACK_EFFECT_COLOR: Final = "#ffffff"

_Pod = tuple[int, int, int]


def _hex(color: RGBColor) -> str:
    """Colour in the converter's "#rrggbb" form."""
    return f"#{color.r:02x}{color.g:02x}{color.b:02x}"


def effect_payload(effect: DynamicEffect, device_name: str) -> dict[str, str]:
    """``custom_effect`` payload for a dynamic effect."""
    name = effect.effect.value
    if name not in H1_EFFECTS:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="effect_not_supported",
            translation_placeholders={
                "effect": name,
                "device": device_name,
                "reason": "not an H1 Outdoor Lights effect",
            },
        )
    colors = [
        _BLACK_EFFECT_COLOR if c.r == c.g == c.b == 0 else _hex(c)
        for c in effect.effect_colors[:MAX_EFFECT_COLORS]
    ]
    value = {
        "effect": DYNAMIC_EFFECT_IDS[name],
        "speed": max(1, min(100, int(effect.effect_speed))),
        "colors": colors,
    }
    return {PROP_CUSTOM_EFFECT: json.dumps(value)}


def pattern_needs_zha(device_name: str) -> ServiceValidationError:
    """The error for a pattern only the ZHA backend can show."""
    return ServiceValidationError(
        translation_domain=DOMAIN,
        translation_key="h1_z2m_pattern_needs_zha",
        translation_placeholders={
            "device": device_name,
            "repeat": str(MAX_REPEAT_COLORS),
            "stretch": str(MAX_STRETCH_COLORS),
        },
    )


def _pods(segments: list[SegmentColor], pod_count: int) -> list[_Pod] | None:
    """Colour of every pod, or None when the pattern is not a plain one.

    None for a pattern that leaves pods out (the converter cannot keep
    their colour), switches pods off (black) or dims single pods: a scene
    only carries colours, at the light's brightness. A later entry for the
    same pod wins, as on ZHA.
    """
    pods: dict[int, _Pod] = {}
    for sc in segments:
        color = sc.color
        if color.r == color.g == color.b == 0:
            return None
        if sc.brightness is not None and round(sc.brightness * 100 / 255) < 100:
            return None
        for number in parse_segment_range(sc.segment, pod_count):
            if 1 <= number <= pod_count:
                pods[number] = (color.r, color.g, color.b)
    if len(pods) != pod_count:
        return None
    return [pods[number] for number in range(1, pod_count + 1)]


def _repeat_colors(pods: list[_Pod]) -> list[_Pod] | None:
    """The colours of a pattern that repeats them pod by pod, if it does."""
    for period in range(1, min(MAX_REPEAT_COLORS, len(pods)) + 1):
        if all(pods[i] == pods[i % period] for i in range(len(pods))):
            return pods[:period]
    return None


def _stretch_colors(pods: list[_Pod]) -> list[_Pod] | None:
    """The colours of a pattern of equal blocks of whole pods, if it is one."""
    count = len(pods)
    for blocks in range(1, min(MAX_STRETCH_COLORS, count) + 1):
        if count % blocks:
            continue
        size = count // blocks
        if all(pods[i] == pods[(i // size) * size] for i in range(count)):
            return [pods[b * size] for b in range(blocks)]
    return None


def scene_payload(
    segments: list[SegmentColor],
    device_name: str,
    pod_count: int = DEFAULT_POD_COUNT,
) -> dict[str, Any]:
    """``custom_scene`` (or ``scene_id``) payload showing the given pod pattern.

    Raises ServiceValidationError (h1_z2m_pattern_needs_zha) when no
    converter scene shows the pattern as asked.
    """
    pods = _pods(segments, pod_count)
    if pods is None:
        raise pattern_needs_zha(device_name)
    scene_id = _PRESET_SCENES.get(tuple(pods))
    if scene_id is not None:
        return {PROP_SCENE_ID: scene_id}
    # One colour is a stretch over the whole string. On a 35-pod string a
    # pattern cannot be both a repeat (period of 2-6 pods) and equal blocks
    # (of 5 or 7 pods), so the order of the checks does not change a result.
    mode = SCENE_MODE_STRETCH
    colors: list[_Pod] | None = pods[:1] if len(set(pods)) == 1 else None
    if colors is None and (colors := _repeat_colors(pods)) is not None:
        mode = SCENE_MODE_REPEAT
        # One entry per LED cell
        colors = [c for c in colors for _ in range(CELLS_PER_POD)]
    if colors is None:
        colors = _stretch_colors(pods)
    if colors is None:
        raise pattern_needs_zha(device_name)
    value: dict[str, Any] = {
        "mode": mode,
        "colors": [_hex(RGBColor(r=r, g=g, b=b)) for r, g, b in colors],
    }
    return {PROP_CUSTOM_SCENE: json.dumps(value)}


def music_sync_payload(
    enabled: bool, sensitivity: str, effect: str, device_name: str
) -> dict[str, Any]:
    """Music sync payload.

    Sensitivity and effect come before ``music_sync`` so they are written
    before the microphone is switched on, in the order the ZHA backend
    writes the attributes. The effect is normally checked by the service
    already (services/music_sync.py).
    """
    if not enabled:
        return {PROP_MUSIC_SYNC: "OFF"}
    if effect not in MUSIC_SYNC_EFFECTS:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="music_sync_effect_not_supported",
            translation_placeholders={
                "effect": effect,
                "device": device_name,
                "effects": ", ".join(sorted(MUSIC_SYNC_EFFECTS)),
            },
        )
    return {
        PROP_MUSIC_SYNC_SENSITIVITY: H1_MUSIC_SYNC_SENSITIVITY.get(sensitivity, 50),
        PROP_MUSIC_SYNC_EFFECT: MUSIC_SYNC_EFFECTS[effect],
        PROP_MUSIC_SYNC: "ON",
    }
