"""Aqara Lighting function encoding for the Permanent Outdoor Lights H1.

The H1 (``lumi.models.4447_6206``) does not use the Lumi 0xFCC0 lighting
attributes of the T1 Strip / T1M. Its effects live on manufacturer cluster
0xFC0F, which carries Aqara's published *Lighting* function (Aqara Data Model,
function 0x00FE; Matter cluster 0x115FFC0F):
https://docs.aqara.com/docs/aqara-developer/aqara-data-model-specification/aqara-data-model-tags

Everything the light shows is an *effect*: a CBOR map ("EffectData") that is
started from the light's built-in/user list, or previewed without being saved.
This module is pure: it builds and parses command payloads and EffectData and
has no Home Assistant or zigpy dependency, so it is unit-testable on its own.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Any, Final

from .payload_builder import rgb_to_xy

CLUSTER_ID: Final = 0xFC0F
MANUFACTURER_CODE: Final = 0x115F
PROFILE_ID: Final = 0x0104
ENDPOINT: Final = 1

# Cluster-specific commands, client -> server (response id = command id + 1).
CMD_START_EFFECT: Final = 0x00
CMD_GET_EFFECT_DATA: Final = 0x02
CMD_ADD_USER_EFFECT: Final = 0x04
CMD_UPDATE_USER_EFFECT: Final = 0x06
CMD_REMOVE_USER_EFFECT: Final = 0x08
CMD_PREVIEW_EFFECT: Final = 0x0A
CMD_STOP_PREVIEW: Final = 0x0C
CMD_PREVIEW_TRANSITION: Final = 0x0E
CMD_ENTER_CONFIGURATION_MODE: Final = 0x10
CMD_REMOVE_USER_EFFECTS: Final = 0x12

# Attributes (manufacturer code 0x115F).
ATTR_BUILT_IN_EFFECTS: Final = 0x0005
ATTR_CURRENT_EFFECT_ID: Final = 0x0006
ATTR_MAX_EFFECT_NAME_LENGTH: Final = 0x0007
ATTR_USER_DEFINED_EFFECTS: Final = 0x0008
ATTR_MAX_USER_DEFINED_EFFECTS: Final = 0x0009
ATTR_EFFECT_OPERATION_STATE: Final = 0x000A
ATTR_SUPPORTED_ACTION_TYPES: Final = 0x000B
ATTR_SUPPORTED_DYNAMIC_EFFECT_IDS: Final = 0x000C
ATTR_SUPPORTED_SEGMENT_PATTERNS: Final = 0x000D
ATTR_LIGHT_TYPE: Final = 0x0010
ATTR_ENABLE_FLOW_MODE: Final = 0x0013  # music sync on/off
ATTR_SUPPORTED_FLOW_MODES: Final = 0x0014
ATTR_FLOW_MODE: Final = 0x0015  # music sync effect
ATTR_FLOW_MODE_SENSITIVITY: Final = 0x0016  # music sync sensitivity 0-100
ATTR_SHORTCUT_EFFECTS: Final = 0x001A

# ZCL data types used by the attributes above.
ZCL_BOOL: Final = 0x10
ZCL_UINT8: Final = 0x20
ZCL_ENUM8: Final = 0x30

NO_EFFECT: Final = 0xFF  # CurrentEffectID when the light shows a plain ZCL colour
NAME_UNCHANGED: Final = 0xFF  # char string length 0xFF = "no value"

# Response status bytes observed on the H1.
STATUS_SUCCESS: Final = 0x00
STATUS_FAILURE: Final = 0x01
STATUS_NOT_FOUND: Final = 0x04
STATUS_BUILT_IN: Final = 0x05

# EffectOperationState values.
OPERATION_IDLE: Final = 0
OPERATION_EXECUTING: Final = 1
OPERATION_PREVIEWING: Final = 2

# EffectData CBOR keys.
KEY_ACTION_TYPE: Final = 0
KEY_SEGMENT_PATTERN: Final = 1
KEY_LEVEL: Final = 2
KEY_COLOR_TEMP: Final = 3
KEY_COLOR_XY: Final = 4
KEY_RELATIVE_LEVEL: Final = 6
KEY_DYNAMIC_EFFECT_ID: Final = 7
KEY_SPEED: Final = 8
KEY_LED_GRID_COUNT: Final = 9
KEY_GRADIENT_ENABLED: Final = 14
KEY_SEGMENT_COUNT: Final = 15
KEY_SEGMENT_LIST: Final = 16
KEY_COLOR_COUNT: Final = 19
KEY_COLOR_LIST: Final = 20

ACTION_STATIC: Final = 0
ACTION_DYNAMIC: Final = 1
ACTION_SEQUENCE: Final = 2
ACTION_SEGMENT_STATIC: Final = 3
ACTION_SEGMENT_DYNAMIC: Final = 4

SEGMENT_PATTERN_WHOLE: Final = 0
SEGMENT_PATTERN_UNIT_LOOP: Final = 1
SEGMENT_PATTERN_EVEN: Final = 2
SEGMENT_PATTERN_CUSTOM: Final = 3
SEGMENT_PATTERN_DIY: Final = 4

# EffectData header: ProtocolVersion (version 0, protocol 1 = LightingEffect), Flags 0.
EFFECT_DATA_HEADER: Final = b"\x01\x00"

# DynamicEffectId by integration effect name (AAL EffectType values).
DYNAMIC_EFFECT_IDS: Final[dict[str, int]] = {
    "breathing": 1,
    "candlelight": 2,
    "colorful": 3,
    "blink": 4,
    "gradient": 5,
    "alternate_breathing": 6,
    "forward_flow": 7,
    "reverse_flow": 8,
    "jump": 9,
    "celebration": 10,
    "bidirectional_celebration": 11,
    "chase": 12,
    "reverse_chase": 13,
    "firefly": 14,
    "starry": 15,
    "bounce": 16,
    "meteor": 17,
    "reverse_meteor": 18,
    "stack": 19,
}

# The H1 reports 1-3, 5-13 and 15-19 in SupportedDynamicEffectIds (no Blink, no Firefly).
H1_EFFECTS: Final[tuple[str, ...]] = tuple(
    name for name, effect_id in DYNAMIC_EFFECT_IDS.items() if effect_id not in (4, 14)
)

# Music sync ("flow mode") effects.
FLOW_MODES: Final[dict[str, int]] = {"stretch": 1, "pulse": 2, "running": 3, "blink": 4}

# Default pod count. The H1 reports 35 in attribute 0x001C; not yet confirmed
# against the spec, so it is used as a default rather than read at runtime.
DEFAULT_POD_COUNT: Final = 35
MAX_POD_COUNT: Final = 64

MAX_EFFECT_COLORS: Final = 8
# Colours that still fit a PreviewEffect in one Zigbee frame: 7 colours make a
# 70-byte frame (h1_client.MAX_UNFRAGMENTED_FRAME), 8 colours 77 bytes.
MAX_UNFRAGMENTED_EFFECT_COLORS: Final = 7

# Each pod holds 2 LED grid cells (LED IC chips); LedGridCount (key 9) counts
# cells, so a whole 35-pod string is 70 cells. Confirmed on the lights: patterns
# counting 1 per pod lit only the first half of the string.
CELLS_PER_POD: Final = 2


class H1ProtocolError(ValueError):
    """Raised for malformed H1 payloads or responses."""


# --- CBOR (RFC 8949) subset: unsigned/negative ints, bools, strings, lists, maps ---


def _cbor_head(major: int, value: int) -> bytes:
    """Encode a CBOR major type and argument with the shortest length."""
    if value < 24:
        return bytes([(major << 5) | value])
    if value < 0x100:
        return bytes([(major << 5) | 24, value])
    if value < 0x10000:
        return bytes([(major << 5) | 25]) + struct.pack(">H", value)
    if value < 0x100000000:
        return bytes([(major << 5) | 26]) + struct.pack(">I", value)
    return bytes([(major << 5) | 27]) + struct.pack(">Q", value)


def cbor_encode(value: Any) -> bytes:
    """Encode the CBOR subset used by EffectData (definite lengths only)."""
    if isinstance(value, bool):
        return b"\xf5" if value else b"\xf4"
    if isinstance(value, int):
        if value >= 0:
            return _cbor_head(0, value)
        return _cbor_head(1, -1 - value)
    if isinstance(value, bytes):
        return _cbor_head(2, len(value)) + value
    if isinstance(value, str):
        raw = value.encode()
        return _cbor_head(3, len(raw)) + raw
    if isinstance(value, (list, tuple)):
        return _cbor_head(4, len(value)) + b"".join(cbor_encode(v) for v in value)
    if isinstance(value, dict):
        return _cbor_head(5, len(value)) + b"".join(
            cbor_encode(k) + cbor_encode(v) for k, v in value.items()
        )
    raise H1ProtocolError(f"cannot CBOR-encode {type(value).__name__}")


def _cbor_decode(data: bytes, pos: int) -> tuple[Any, int]:
    """Decode one CBOR item at pos; returns (value, next position)."""
    if pos >= len(data):
        raise H1ProtocolError("truncated CBOR")
    initial = data[pos]
    major, info = initial >> 5, initial & 0x1F
    pos += 1
    if major == 7:
        if info == 20:
            return False, pos
        if info == 21:
            return True, pos
        if info == 22:
            return None, pos
        raise H1ProtocolError(f"unsupported CBOR simple value {info}")
    if info < 24:
        arg = info
    elif info in (24, 25, 26, 27):
        size = 1 << (info - 24)
        if pos + size > len(data):
            raise H1ProtocolError("truncated CBOR")
        arg = int.from_bytes(data[pos : pos + size], "big")
        pos += size
    else:
        raise H1ProtocolError("indefinite-length CBOR is not supported")
    if major == 0:
        return arg, pos
    if major == 1:
        return -1 - arg, pos
    if major in (2, 3):
        if pos + arg > len(data):
            raise H1ProtocolError("truncated CBOR")
        raw = data[pos : pos + arg]
        return (raw if major == 2 else raw.decode()), pos + arg
    if major == 4:
        items = []
        for _ in range(arg):
            item, pos = _cbor_decode(data, pos)
            items.append(item)
        return items, pos
    if major == 5:
        result: dict[Any, Any] = {}
        for _ in range(arg):
            key, pos = _cbor_decode(data, pos)
            result[key], pos = _cbor_decode(data, pos)
        return result, pos
    raise H1ProtocolError(f"unsupported CBOR major type {major}")


def cbor_decode(data: bytes) -> Any:
    """Decode one CBOR item; trailing bytes are an error."""
    value, pos = _cbor_decode(data, 0)
    if pos != len(data):
        raise H1ProtocolError("trailing bytes after CBOR item")
    return value


# --- Colours ---


def pack_xy(x: float, y: float) -> int:
    """Pack CIE xy (0-1) into the uint32 ColorXY format: X << 16 | Y."""
    xi = max(0, min(65535, round(x * 65535)))
    yi = max(0, min(65535, round(y * 65535)))
    return (xi << 16) | yi


def unpack_xy(value: int) -> tuple[float, float]:
    """Inverse of pack_xy."""
    return ((value >> 16) / 65535, (value & 0xFFFF) / 65535)


def pack_rgb(r: int, g: int, b: int) -> int:
    """sRGB 0-255 to packed ColorXY (same conversion as the T1 payload builder)."""
    if r == g == b == 0:
        # Black has no chromaticity; callers turn black pods off via level.
        return pack_xy(0.3127, 0.3290)
    x, y = rgb_to_xy(r, g, b)
    return pack_xy(x, y)


# --- EffectData ---


def crc16_modbus(data: bytes) -> int:
    """CRC-16/MODBUS (poly 0xA001 reflected, init 0xFFFF), as the spec uses for EffectData."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def encode_effect_data(effect: dict[int, Any]) -> bytes:
    """Wrap a CBOR effect map in the EffectData header."""
    return EFFECT_DATA_HEADER + cbor_encode(effect)


def decode_effect_data(data: bytes) -> dict[int, Any]:
    """Parse EffectData (header + CBOR) into the effect map."""
    if len(data) < 2:
        raise H1ProtocolError("EffectData shorter than its header")
    protocol = data[0] & 0x3F
    flags = data[1]
    if protocol != 1:
        raise H1ProtocolError(f"unknown EffectData protocol {protocol}")
    if flags & 0xFC:
        raise H1ProtocolError(f"unsupported EffectData flags 0x{flags:02x}")
    has_length, has_crc = bool(flags & 0x01), bool(flags & 0x02)
    if has_crc and not has_length:
        raise H1ProtocolError("EffectData CRC without a payload length")
    pos = 2
    payload_end = len(data)
    if has_length:
        if len(data) < 4:
            raise H1ProtocolError("EffectData header truncated")
        (length,) = struct.unpack_from(">H", data, 2)
        pos = 6 if has_crc else 4
        payload_end = pos + length
        if payload_end != len(data):
            raise H1ProtocolError("EffectData payload length does not match")
        if has_crc:
            (crc,) = struct.unpack_from(">H", data, 4)
            if crc16_modbus(data[pos:payload_end]) != crc:
                raise H1ProtocolError("EffectData CRC mismatch")
    effect = cbor_decode(data[pos:payload_end])
    if not isinstance(effect, dict):
        # A top-level array is multi-channel EffectData, which the H1 does not use.
        raise H1ProtocolError("EffectData payload is not a single-channel map")
    return effect


def build_static_effect(
    level: int, *, color_temp_mired: int | None = None, color_xy: int | None = None
) -> dict[int, Any]:
    """Whole-light static colour or white."""
    effect: dict[int, Any] = {KEY_ACTION_TYPE: ACTION_STATIC, KEY_LEVEL: _pct(level)}
    if color_temp_mired is not None:
        effect[KEY_COLOR_TEMP] = int(color_temp_mired)
    elif color_xy is not None:
        effect[KEY_COLOR_XY] = int(color_xy)
    else:
        raise H1ProtocolError("static effect needs a colour temperature or an xy colour")
    return effect


def build_dynamic_effect(
    effect_name: str, speed: int, colors_xy: list[int]
) -> dict[int, Any]:
    """Animated effect over the whole light (DynamicEffect)."""
    effect_id = DYNAMIC_EFFECT_IDS.get(effect_name)
    if effect_id is None:
        raise H1ProtocolError(f"unknown H1 effect {effect_name!r}")
    if not 1 <= len(colors_xy) <= MAX_EFFECT_COLORS:
        raise H1ProtocolError(f"an effect needs 1-{MAX_EFFECT_COLORS} colours")
    return {
        KEY_ACTION_TYPE: ACTION_DYNAMIC,
        KEY_DYNAMIC_EFFECT_ID: effect_id,
        KEY_SPEED: _pct(speed),
        KEY_COLOR_COUNT: len(colors_xy),
        KEY_COLOR_LIST: [{KEY_COLOR_XY: int(c)} for c in colors_xy],
    }


@dataclass(frozen=True, slots=True)
class PodColor:
    """One pod's colour: packed xy and brightness relative to the light (0-100)."""

    color_xy: int
    level: int = 100


def build_pod_pattern(pods: list[PodColor]) -> dict[int, Any]:
    """Per-pod static pattern (SegmentStaticEffect, Custom segments).

    Consecutive pods with the same colour and level are merged into one
    segment (LedGridCount = run length x CELLS_PER_POD), which keeps the
    frame short.
    A level of 0 switches the pod off.
    """
    if not pods:
        raise H1ProtocolError("a pattern needs at least one pod")
    if len(pods) > MAX_POD_COUNT:
        raise H1ProtocolError(f"at most {MAX_POD_COUNT} pods")
    runs: list[list[Any]] = []
    for pod in pods:
        level = max(0, min(100, int(pod.level)))
        if runs and runs[-1][1] == pod.color_xy and runs[-1][2] == level:
            runs[-1][0] += 1
        else:
            runs.append([1, pod.color_xy, level])
    segments = [
        {KEY_LED_GRID_COUNT: count * CELLS_PER_POD, KEY_RELATIVE_LEVEL: level, KEY_COLOR_XY: color}
        for count, color, level in runs
    ]
    return {
        KEY_ACTION_TYPE: ACTION_SEGMENT_STATIC,
        KEY_SEGMENT_PATTERN: SEGMENT_PATTERN_CUSTOM,
        KEY_GRADIENT_ENABLED: False,
        KEY_SEGMENT_COUNT: len(segments),
        KEY_SEGMENT_LIST: segments,
    }


def _pct(value: int) -> int:
    """Clamp a percentage to the 1-100 range the light accepts."""
    return max(1, min(100, int(value)))


# --- Command payloads (ZCL encoding of the spec's command fields) ---


def _long_string(data: bytes) -> bytes:
    """ZCL long octet string: u16 length (little-endian) + data."""
    if len(data) > 0xFFFE:
        raise H1ProtocolError("EffectData too long")
    return struct.pack("<H", len(data)) + data


def _char_string(name: str | None) -> bytes:
    """ZCL character string: u8 length + UTF-8; None encodes 'no value' (0xFF)."""
    if name is None:
        return bytes([NAME_UNCHANGED])
    raw = name.encode()
    if len(raw) > 0xFE:
        raise H1ProtocolError("effect name too long")
    return bytes([len(raw)]) + raw


def payload_start_effect(effect_id: int) -> bytes:
    """StartEffect payload: the effect id."""
    return bytes([effect_id & 0xFF])


def payload_get_effect_data(effect_id: int) -> bytes:
    """GetEffectData payload: the effect id."""
    return bytes([effect_id & 0xFF])


def payload_add_user_effect(name: str | None, effect_data: bytes) -> bytes:
    """AddUserDefinedEffect payload: name, then EffectData."""
    return _char_string(name) + _long_string(effect_data)


def payload_update_user_effect(
    effect_id: int, effect_data: bytes, name: str | None = None
) -> bytes:
    """UpdateUserDefinedEffect payload: id, name (None keeps it), EffectData."""
    return bytes([effect_id & 0xFF]) + _char_string(name) + _long_string(effect_data)


def payload_remove_user_effect(effect_id: int) -> bytes:
    """RemoveUserDefinedEffect payload: the effect id."""
    return bytes([effect_id & 0xFF])


def payload_preview_effect(effect_data: bytes) -> bytes:
    """PreviewEffect payload: EffectData as a long octet string."""
    return _long_string(effect_data)


def payload_remove_user_effects(effect_ids: list[int]) -> bytes:
    # list[uint8]: element type byte (ignored by the light) + u16 count + ids
    """RemoveUserDefinedEffects payload: list of effect ids."""
    return b"\x00" + struct.pack("<H", len(effect_ids)) + bytes(i & 0xFF for i in effect_ids)


# --- Responses ---


@dataclass(frozen=True, slots=True)
class StatusResponse:
    """`[status u8][effect id u8]` responses (start, add, update, remove)."""

    status: int
    effect_id: int | None


def parse_status_response(payload: bytes) -> StatusResponse:
    """Parse a `[status][effect id]` response."""
    if not payload:
        raise H1ProtocolError("empty response")
    return StatusResponse(payload[0], payload[1] if len(payload) > 1 else None)


def parse_get_effect_data_response(payload: bytes) -> tuple[int, int, bytes]:
    """`[status][id][len u16][EffectData]` -> (status, id, EffectData)."""
    if len(payload) < 2:
        raise H1ProtocolError("short GetEffectData response")
    status, effect_id = payload[0], payload[1]
    if status != STATUS_SUCCESS:
        return status, effect_id, b""
    if len(payload) < 4:
        raise H1ProtocolError("short GetEffectData response")
    (length,) = struct.unpack_from("<H", payload, 2)
    data = payload[4 : 4 + length]
    if len(data) != length:
        raise H1ProtocolError("truncated EffectData")
    return status, effect_id, data
