"""Tests for the H1 Lighting-cluster client (framing, replies, fragmentation path)."""

import asyncio
import struct
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from zigpy.device import ResponseKey
from zigpy.zcl import foundation

from custom_components.aqara_advanced_lighting import h1_client as hc
from custom_components.aqara_advanced_lighting import h1_protocol as p

IEEE = "00:11:22:33:44:55:66:77"


class FakeDevice:
    def __init__(self) -> None:
        self.nwk = 0x4321
        self._requests: dict = {}
        self._tsn = 0
        self.request = AsyncMock(return_value=b"\x00\x81")

    def get_sequence(self) -> int:
        self._tsn = (self._tsn + 1) % 256
        return self._tsn


def _client(device: FakeDevice) -> hc.H1Client:
    client = hc.H1Client(SimpleNamespace())
    client._zigpy_device = lambda ieee: device  # type: ignore[method-assign]
    client._gateway = lambda: SimpleNamespace(application_controller=SimpleNamespace())  # type: ignore[method-assign]
    return client


async def test_short_request_uses_zigpy_request() -> None:
    device = FakeDevice()
    rsp = await _client(device).command(IEEE, p.CMD_START_EFFECT, b"\x81")
    assert rsp == b"\x00\x81"
    args = device.request.await_args.args
    assert args[:5] == (p.PROFILE_ID, p.CLUSTER_ID, 1, 1, 1)
    # cluster-specific, manufacturer-specific, client->server; mfr 0x115F; tsn; cmd; payload
    assert args[5] == b"\x05\x5f\x11\x01\x00\x81"


async def test_long_request_is_fragmented_and_matched() -> None:
    device = FakeDevice()
    client = _client(device)
    payload = bytes(300)

    async def fake_send(app, nwk, *, data, **kw):
        assert nwk == device.nwk
        assert data[3] == 1 and data[4] == p.CMD_PREVIEW_EFFECT and data[5:] == payload
        (key,) = device._requests
        assert key == ResponseKey(
            endpoint_id=1,
            cluster_id=p.CLUSTER_ID,
            direction=foundation.Direction.Server_to_Client,
            tsn=1,
        )
        device._requests[key].set_result(b"\x00")

    with patch.object(hc, "send_fragmented", side_effect=fake_send):
        assert await client.command(IEEE, p.CMD_PREVIEW_EFFECT, payload) == b"\x00"
    device.request.assert_not_awaited()
    assert device._requests == {}


async def test_fragmentation_failure_becomes_h1_error() -> None:
    device = FakeDevice()
    with (
        patch.object(
            hc, "send_fragmented", side_effect=hc.FragmentationError("unsupported radio")
        ),
        pytest.raises(hc.H1Error, match="unsupported radio"),
    ):
        await _client(device).command(IEEE, p.CMD_PREVIEW_EFFECT, bytes(300))
    assert device._requests == {}


async def test_reply_timeout(monkeypatch) -> None:
    monkeypatch.setattr(hc, "REQUEST_TIMEOUT", 0.05)
    device = FakeDevice()
    with (
        patch.object(hc, "send_fragmented", AsyncMock()),
        pytest.raises(hc.H1Error, match="no response"),
    ):
        await _client(device).command(IEEE, p.CMD_PREVIEW_EFFECT, bytes(300))
    assert device._requests == {}


async def test_requests_to_one_light_are_serialised() -> None:
    device = FakeDevice()
    client = _client(device)
    active = 0
    peak = 0

    async def slow_request(*args, **kw):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.01)
        active -= 1
        return b"\x00\x80"

    device.request.side_effect = slow_request
    await asyncio.gather(*(client.command(IEEE, 0, b"\x80") for _ in range(3)))
    assert peak == 1


async def test_zcl_status_response_is_an_error() -> None:
    device = FakeDevice()
    device.request.return_value = SimpleNamespace(status=foundation.Status.UNSUP_CLUSTER_COMMAND)
    with pytest.raises(hc.H1Error, match="rejected"):
        await _client(device).command(IEEE, p.CMD_START_EFFECT, b"\x01")


async def test_read_attribute_unwraps_zigpy_values() -> None:
    device = FakeDevice()
    tv = foundation.TypeValue
    record = SimpleNamespace(attrid=p.ATTR_EFFECT_OPERATION_STATE, status=0, value=tv(0x30, 2))
    device.request.return_value = SimpleNamespace(status_records=[record])
    assert await _client(device).read_attribute(IEEE, p.ATTR_EFFECT_OPERATION_STATE) == 2
    frame = device.request.await_args.args[5]
    assert frame[4] == 0x00 and frame[5:] == struct.pack("<H", p.ATTR_EFFECT_OPERATION_STATE)
