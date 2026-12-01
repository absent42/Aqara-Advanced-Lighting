"""Tests for the H1 Outdoor Lights built-in presets (the Aqara app's scenes)."""

from custom_components.aqara_advanced_lighting.capability_profile import (
    clamp_color_temp_to_state,
)
from custom_components.aqara_advanced_lighting.const import (
    END_BEHAVIOR_MAINTAIN,
    LOOP_MODE_ONCE,
    MODEL_H1_OUTDOOR,
    MODEL_T1_STRIP,
    PRESET_CCT_FOCUS,
    PRESET_CCT_NIGHT,
    PRESET_CCT_RELAX,
    PRESET_CCT_WARM,
    PRESET_H1_4TH_OF_JULY,
    PRESET_H1_CHRISTMAS,
)
from custom_components.aqara_advanced_lighting.h1_protocol import (
    H1_EFFECTS,
    MAX_UNFRAGMENTED_EFFECT_COLORS,
)
from custom_components.aqara_advanced_lighting.models import CCTSequenceStep
from custom_components.aqara_advanced_lighting.panel import _build_presets_data
from custom_components.aqara_advanced_lighting.presets import (
    CCT_SEQUENCE_PRESETS,
    EFFECT_PRESETS,
    SEGMENT_PATTERN_PRESETS,
)
from custom_components.aqara_advanced_lighting.service_schema_manager import (
    ServiceSchemaManager,
)
from custom_components.aqara_advanced_lighting.services.segments import (
    _preset_allows_model,
)

H1_EFFECT_PRESETS = {
    key: data
    for key, data in EFFECT_PRESETS.items()
    if MODEL_H1_OUTDOOR in data["device_types"]
}
H1_PATTERN_PRESETS = {
    key: data
    for key, data in SEGMENT_PATTERN_PRESETS.items()
    if MODEL_H1_OUTDOOR in data["device_types"]
}


def test_h1_presets_exist() -> None:
    """The Aqara app's H1 effect and static scenes are built in."""
    assert len(H1_EFFECT_PRESETS) == 29
    assert len(H1_PATTERN_PRESETS) == 8
    assert EFFECT_PRESETS[PRESET_H1_CHRISTMAS]["name"] == "Christmas"
    assert SEGMENT_PATTERN_PRESETS[PRESET_H1_4TH_OF_JULY]["name"] == "4th of July"


def test_h1_presets_are_h1_only() -> None:
    """H1 presets target the H1 only, so other lights do not list them."""
    for data in [*H1_EFFECT_PRESETS.values(), *H1_PATTERN_PRESETS.values()]:
        assert data["device_types"] == [MODEL_H1_OUTDOOR]


def test_h1_effect_presets_fit_one_frame() -> None:
    """Each H1 effect preset uses an H1 effect and fits an unfragmented frame."""
    for key, data in H1_EFFECT_PRESETS.items():
        assert str(data["effect"]) in H1_EFFECTS, key
        assert 1 <= len(data["colors"]) <= MAX_UNFRAGMENTED_EFFECT_COLORS, key
        assert 1 <= data["speed"] <= 100, key
        assert "brightness" not in data, key
        for color in data["colors"]:
            assert len(color) == 3
            assert all(0 <= c <= 255 for c in color), key


def test_h1_pattern_presets_cover_one_string() -> None:
    """Static H1 scenes give one colour per pod for a 35-pod string."""
    for key, data in H1_PATTERN_PRESETS.items():
        assert len(data["segments"]) == 35, key
        assert _preset_allows_model(data["device_types"], MODEL_H1_OUTDOOR)
        assert not _preset_allows_model(data["device_types"], MODEL_T1_STRIP)


def test_white_scenes_are_cct_presets() -> None:
    """The app's plain white scenes are one-step CCT presets that stay on."""
    expected = {
        PRESET_CCT_RELAX: ("Relax", 3500, 128),
        PRESET_CCT_NIGHT: ("Night", 2000, 3),
        PRESET_CCT_WARM: ("Warm", 2000, 255),
        PRESET_CCT_FOCUS: ("Focus", 9000, 255),
    }
    for key, (name, kelvin, brightness) in expected.items():
        data = CCT_SEQUENCE_PRESETS[key]
        assert data["name"] == name
        assert data["loop_mode"] == LOOP_MODE_ONCE
        assert data["end_behavior"] == END_BEHAVIOR_MAINTAIN
        (step,) = data["steps"]
        # Builds without error, so the values pass the step validation.
        CCTSequenceStep(**step)
        assert (step["color_temp"], step["brightness"]) == (kelvin, brightness)



def test_cct_steps_above_6500k_follow_each_light() -> None:
    """A 9000K step runs at 9000K on the H1 and at the maximum of other lights."""

    class _State:
        def __init__(self, low: int, high: int) -> None:
            self.attributes = {
                "min_color_temp_kelvin": low,
                "max_color_temp_kelvin": high,
            }

    assert clamp_color_temp_to_state(_State(2000, 9009), 9000) == 9000
    assert clamp_color_temp_to_state(_State(2700, 6500), 9000) == 6500
    assert clamp_color_temp_to_state(_State(2700, 6500), 6500) == 6500
    assert clamp_color_temp_to_state(_State(2700, 6500), 4000) == 4000


def test_panel_lists_h1_effect_presets() -> None:
    """The panel gets the H1 effect presets in their own category."""
    data = _build_presets_data()
    ids = {preset["id"] for preset in data["dynamic_effects"]["h1_outdoor"]}
    assert ids == set(H1_EFFECT_PRESETS)
    for category in ("t2_bulb", "t1m", "t1_strip"):
        assert not ids & {p["id"] for p in data["dynamic_effects"][category]}


def test_service_dropdown_labels_h1_presets() -> None:
    """Service dropdowns prefix H1-only presets like the other models."""
    assert (
        ServiceSchemaManager._get_device_label("Christmas", [MODEL_H1_OUTDOOR])
        == "H1: Christmas"
    )
