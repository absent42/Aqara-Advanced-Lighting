"""Test T2 strip sequence frames and restoration."""

import asyncio
from itertools import groupby
from unittest.mock import AsyncMock, Mock

import pytest

from homeassistant.exceptions import HomeAssistantError

from custom_components.aqara_advanced_lighting.const import MODEL_T2_STRIP
from custom_components.aqara_advanced_lighting.models import RGBColor, SegmentColor, SegmentSequence, SegmentSequenceStep
from custom_components.aqara_advanced_lighting.presets import SEGMENT_SEQUENCE_PRESETS
from custom_components.aqara_advanced_lighting.segment_sequence_manager import SegmentSequenceManager

ENTITY = "light.strip"
BLACK = RGBColor(0, 0, 0)
RED = RGBColor(255, 0, 0)
BLUE = RGBColor(0, 0, 255)


def step(colors, activation="all"):
    """Build a step from explicit segment assignments."""
    return SegmentSequenceStep(
        segments="all", colors=[RED], mode="individual", duration=0, hold=0,
        activation_pattern=activation, segment_colors=colors,
    )


def setup_manager():
    """Set up a T2 sequence with a simulated three-zone strip."""
    backend = Mock()
    backend.get_device_for_entity.return_value = Mock(model_id=MODEL_T2_STRIP)
    backend.is_entity_supported.return_value = (True, "")
    backend.async_send_segment_pattern = AsyncMock()
    backend.async_stop_effect = AsyncMock()
    state = Mock(async_restore_entity_state=AsyncMock(return_value=True))
    manager = SegmentSequenceManager(Mock(data={}), backend, state_manager=state)
    manager._get_device_segment_count = AsyncMock(return_value=3)
    return manager, backend, state


async def test_t2_sequence_keeps_other_zones_in_ordered_frames():
    """Every write carries all zones, including previously set colors."""
    manager, backend, _ = setup_manager()
    initial = step([SegmentColor(1, RED)])
    ordered = step([SegmentColor("2-3", BLUE)], "sequential_reverse")
    sequence = SegmentSequence(
        steps=[initial, ordered], loop_mode="once", end_behavior="maintain",
    )

    assert await manager._prepare_execution(ENTITY, sequence)
    assert await manager._apply_step(ENTITY, sequence, initial, 0, asyncio.Event())
    assert await manager._apply_step(ENTITY, sequence, ordered, 1, asyncio.Event())

    frames = [
        [zone.color for zone in call.args[1]]
        for call in backend.async_send_segment_pattern.await_args_list
    ]
    assert frames == [[RED, BLACK, BLACK], [RED, BLACK, BLUE], [RED, BLUE, BLUE]]

    manager._cleanup_entity(ENTITY)
    assert await manager._prepare_execution(ENTITY, sequence)
    assert await manager._apply_step(ENTITY, sequence, initial, 0, asyncio.Event())
    assert [zone.color for zone in backend.async_send_segment_pattern.await_args.args[1]] == frames[0]


async def test_t2_sequence_rejection_restores_previous_state():
    """A rejected frame ends the sequence and restores the previous state."""
    manager, backend, state = setup_manager()
    initial = step([SegmentColor(1, RED)])
    sequence = SegmentSequence(
        steps=[initial], loop_mode="once", end_behavior="maintain",
    )
    assert await manager._prepare_execution(ENTITY, sequence)
    backend.async_send_segment_pattern.side_effect = HomeAssistantError("Preview too large")

    with pytest.raises(HomeAssistantError, match="Preview too large"):
        await manager._apply_step(ENTITY, sequence, initial, 0, asyncio.Event())

    backend.async_stop_effect.assert_awaited_once_with(ENTITY)
    state.async_restore_entity_state.assert_awaited_once()


@pytest.mark.parametrize("segment_count", [1, 18, 128])
async def test_t2_builtin_sequence_frames_fit_one_preview(segment_count):
    """Check intermediate frames and the transition between consecutive loops."""
    for name, preset in SEGMENT_SEQUENCE_PRESETS.items():
        if MODEL_T2_STRIP not in preset.get("device_types", []):
            continue
        manager, backend, _ = setup_manager()
        manager._get_device_segment_count.return_value = segment_count
        steps = [
            SegmentSequenceStep(
                segments=step["segments"],
                colors=[RGBColor(*color) for color in step["colors"]],
                mode=step["mode"],
                duration=0,
                hold=0,
                activation_pattern=step["activation_pattern"],
            )
            for step in preset["steps"]
        ]
        sequence = SegmentSequence(
            steps=steps, loop_mode="continuous", end_behavior="maintain",
        )
        assert await manager._prepare_execution(ENTITY, sequence)
        for index, step in enumerate(steps + steps[int(preset.get("skip_first_in_loop", False)):]):
            assert await manager._apply_step(ENTITY, sequence, step, index, asyncio.Event())

        for call in backend.async_send_segment_pattern.await_args_list:
            frame = call.args[1]
            assert len(frame) == segment_count
            # Eleven header bytes, then each CBOR run and its encoded length.
            size = 11 + sum(
                (3 if color == BLACK else 9) + (sum(1 for _ in run) >= 24)
                for color, run in groupby(frame, key=lambda zone: zone.color)
            )
            assert size <= 70, (name, segment_count, size)
