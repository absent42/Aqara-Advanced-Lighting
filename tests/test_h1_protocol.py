"""Tests for the H1 Outdoor Lights Lighting-cluster encoding (h1_protocol)."""

import pytest

from custom_components.aqara_advanced_lighting import h1_protocol as p


# Payloads captured from a real H1 (firmware 0x23) with GetEffectData.
BUILT_IN_0 = bytes.fromhex("00000c000100a300000218320319011e")
BUILT_IN_9 = bytes.fromhex(
    "000931000100a50001070308181e13051485a1041aa3d6547ba1041a6857544d"
    "a1041a55945b46a1041a4f8b5f25a1041a4d938915"
)


def test_cbor_round_trip() -> None:
    value = {0: 1, 7: 3, 8: 30, 14: False, 20: [{4: 0xA3D6547B}], 22: 300, 23: -5}
    assert p.cbor_decode(p.cbor_encode(value)) == value


def test_cbor_matches_spec_example() -> None:
    # Aqara Data Model, EffectData Example 2 (Colorful, 3 colours)
    effect = {0: 1, 7: 3, 8: 50, 19: 3, 20: [{4: 2660909638}, {4: 1310044852}, {4: 616043336}]}
    expected = bytes.fromhex(
        "0100a50001070308183213031483a1041a9e9a4246a1041a4e15b2b4a1041a24b81348"
    )
    assert p.encode_effect_data(effect) == expected


def test_cbor_rejects_trailing_bytes() -> None:
    with pytest.raises(p.H1ProtocolError):
        p.cbor_decode(b"\x01\x02")


def test_parse_built_in_white_preset() -> None:
    status, effect_id, data = p.parse_get_effect_data_response(BUILT_IN_0)
    assert (status, effect_id) == (p.STATUS_SUCCESS, 0)
    assert p.decode_effect_data(data) == {0: 0, 2: 50, 3: 286}


def test_parse_built_in_dynamic_preset() -> None:
    _, effect_id, data = p.parse_get_effect_data_response(BUILT_IN_9)
    effect = p.decode_effect_data(data)
    assert effect_id == 9
    assert effect[p.KEY_ACTION_TYPE] == p.ACTION_DYNAMIC
    assert effect[p.KEY_DYNAMIC_EFFECT_ID] == 3  # Colorful
    assert effect[p.KEY_COLOR_COUNT] == len(effect[p.KEY_COLOR_LIST]) == 5
    x, y = p.unpack_xy(effect[p.KEY_COLOR_LIST][0][p.KEY_COLOR_XY])
    assert x == pytest.approx(0.64, abs=0.001)
    assert y == pytest.approx(0.33, abs=0.001)


def test_get_effect_not_found() -> None:
    assert p.parse_get_effect_data_response(bytes.fromhex("04350000")) == (4, 0x35, b"")


def test_build_dynamic_effect() -> None:
    colors = [p.pack_xy(0.49, 0.41), p.pack_xy(0.64, 0.34)]
    effect = p.build_dynamic_effect("starry", 20, colors)
    assert effect == {0: 1, 7: 15, 8: 20, 19: 2, 20: [{4: colors[0]}, {4: colors[1]}]}


def test_build_dynamic_effect_validation() -> None:
    with pytest.raises(p.H1ProtocolError):
        p.build_dynamic_effect("rainbow1", 50, [1])
    with pytest.raises(p.H1ProtocolError):
        p.build_dynamic_effect("starry", 50, [])
    with pytest.raises(p.H1ProtocolError):
        p.build_dynamic_effect("starry", 50, [1] * 9)


def test_speed_and_level_are_clamped() -> None:
    assert p.build_dynamic_effect("chase", 0, [1])[p.KEY_SPEED] == 1
    assert p.build_dynamic_effect("chase", 250, [1])[p.KEY_SPEED] == 100
    assert p.build_static_effect(0, color_temp_mired=300)[p.KEY_LEVEL] == 1


def test_h1_effects_exclude_unsupported() -> None:
    assert "blink" not in p.H1_EFFECTS
    assert "firefly" not in p.H1_EFFECTS
    assert len(p.H1_EFFECTS) == 17


def test_pod_pattern_merges_runs() -> None:
    red, blue = p.pack_xy(0.64, 0.33), p.pack_xy(0.15, 0.06)
    pods = [p.PodColor(red)] * 3 + [p.PodColor(blue, 40)] + [p.PodColor(red)]
    effect = p.build_pod_pattern(pods)
    assert effect[p.KEY_ACTION_TYPE] == p.ACTION_SEGMENT_STATIC
    assert effect[p.KEY_SEGMENT_PATTERN] == p.SEGMENT_PATTERN_CUSTOM
    assert effect[p.KEY_SEGMENT_COUNT] == 3
    assert effect[p.KEY_SEGMENT_LIST] == [
        {9: 6, 6: 100, 4: red},  # 2 LED cells per pod
        {9: 2, 6: 40, 4: blue},
        {9: 2, 6: 100, 4: red},
    ]


def test_pod_pattern_limits() -> None:
    with pytest.raises(p.H1ProtocolError):
        p.build_pod_pattern([])
    with pytest.raises(p.H1ProtocolError):
        p.build_pod_pattern([p.PodColor(1)] * (p.MAX_POD_COUNT + 1))


def test_full_pod_pattern_needs_fragmentation() -> None:
    # 35 distinct pods: far beyond one Zigbee frame, which is why h1_client fragments.
    pods = [p.PodColor(p.pack_xy(0.3 + i / 200, 0.3)) for i in range(35)]
    data = p.encode_effect_data(p.build_pod_pattern(pods))
    assert len(p.payload_preview_effect(data)) > 300


def test_pack_rgb() -> None:
    x, y = p.unpack_xy(p.pack_rgb(255, 0, 0))
    assert x == pytest.approx(0.64, abs=0.01)
    assert y == pytest.approx(0.33, abs=0.01)
    # black still encodes (pods are switched off through their level)
    assert p.pack_rgb(0, 0, 0) == p.pack_xy(0.3127, 0.3290)


def test_command_payloads() -> None:
    data = b"\x01\x00\xa0"
    assert p.payload_start_effect(0x80) == b"\x80"
    assert p.payload_add_user_effect("Fall", data) == b"\x04Fall\x03\x00" + data
    assert p.payload_add_user_effect(None, data) == b"\xff\x03\x00" + data
    assert p.payload_update_user_effect(0x81, data) == b"\x81\xff\x03\x00" + data
    assert p.payload_preview_effect(data) == b"\x03\x00" + data
    assert p.payload_remove_user_effects([0x80, 0x81]) == b"\x00\x02\x00\x80\x81"


def test_status_response() -> None:
    rsp = p.parse_status_response(b"\x00\x82")
    assert rsp == p.StatusResponse(p.STATUS_SUCCESS, 0x82)
    with pytest.raises(p.H1ProtocolError):
        p.parse_status_response(b"")


def test_effect_data_optional_header_fields() -> None:
    payload = p.cbor_encode({0: 0, 2: 50, 3: 286})
    with_len = b"\x01\x01" + len(payload).to_bytes(2, "big") + payload
    assert p.decode_effect_data(with_len) == {0: 0, 2: 50, 3: 286}
    crc = p.crc16_modbus(payload).to_bytes(2, "big")
    with_crc = b"\x01\x03" + len(payload).to_bytes(2, "big") + crc + payload
    assert p.decode_effect_data(with_crc) == {0: 0, 2: 50, 3: 286}
    with pytest.raises(p.H1ProtocolError, match="CRC mismatch"):
        p.decode_effect_data(with_crc[:4] + b"\x00\x00" + payload)
    with pytest.raises(p.H1ProtocolError, match="without a payload length"):
        p.decode_effect_data(b"\x01\x02" + payload)
    with pytest.raises(p.H1ProtocolError, match="length does not match"):
        p.decode_effect_data(b"\x01\x01\x00\x01" + payload)


def test_crc16_modbus_reference_value() -> None:
    assert p.crc16_modbus(b"123456789") == 0x4B37
