"""ZHA transport for the Aqara Lighting cluster (0xFC0F) of the H1 lights.

Requests are raw ZCL frames sent through zigpy, so no quirk is needed and
undefined commands come back as raw bytes. Frames longer than one Zigbee
packet (a per-pod pattern for 35 pods is ~350 bytes) go through
aps_fragmentation, which only Silicon Labs (bellows) coordinators support.
Replies longer than one packet are reassembled by the radio stack.
"""

from __future__ import annotations

import asyncio
import logging
import struct
from typing import TYPE_CHECKING, Any, Final

from . import h1_protocol as p
from .aps_fragmentation import FragmentationError, is_supported, send_fragmented

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

# Largest ZCL frame sent unfragmented. EmberZNet rejects longer unicasts with
# MESSAGE_TOO_LONG at ~82 bytes; source routing eats into that, so stay below.
MAX_UNFRAGMENTED_FRAME: Final = 70
# The H1 can take 5-10 s to answer when busy.
REQUEST_TIMEOUT: Final = 15.0

_FC_CLUSTER_MFR = 0x01 | 0x04  # cluster-specific, manufacturer-specific, client->server
_FC_GLOBAL_MFR = 0x00 | 0x04
_GENERAL_READ_ATTRIBUTES = 0x00
_GENERAL_WRITE_ATTRIBUTES = 0x02
_GENERAL_DEFAULT_RESPONSE = 0x0B


def _unwrap(value: Any) -> Any:
    """zigpy TypeValue / Array -> plain value (lists stay lists)."""
    while hasattr(value, "value") and not isinstance(value, (int, str, bytes, list)):
        value = value.value
    if isinstance(value, list):
        return [_unwrap(v) for v in value]
    return value


class H1Error(Exception):
    """A request to the light failed or was refused."""


class H1Client:
    """Sends Lighting-cluster commands to H1 lights through ZHA."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Create a client for this Home Assistant instance's ZHA gateway."""
        self.hass = hass
        self._locks: dict[str, asyncio.Lock] = {}

    # --- device access ---

    def _gateway(self) -> Any:
        """The ZHA gateway (zha.zigbee.gateway.Gateway)."""
        from homeassistant.components.zha.helpers import get_zha_gateway

        return get_zha_gateway(self.hass)

    def _zigpy_device(self, ieee: str) -> Any:
        """The zigpy device for an IEEE address, or H1Error if ZHA does not know it."""
        from zigpy.types import EUI64

        zha_device = self._gateway().devices.get(EUI64.convert(ieee))
        if zha_device is None:
            raise H1Error(f"ZHA device {ieee} not found")
        return zha_device.device

    def _lock(self, ieee: str) -> asyncio.Lock:
        """Per-light lock: the H1 handles one request at a time."""
        return self._locks.setdefault(ieee, asyncio.Lock())

    # --- public commands ---

    def can_fragment(self) -> bool:
        """Whether this coordinator can send frames longer than one Zigbee packet."""
        try:
            return is_supported(self._gateway().application_controller)
        except Exception:  # noqa: BLE001 - no gateway means no fragmentation
            return False

    async def preview_effect(self, ieee: str, effect: dict[int, Any]) -> None:
        """Show an effect without saving it (stays until another effect or ZCL change)."""
        data = p.encode_effect_data(effect)
        await self._command_status(ieee, p.CMD_PREVIEW_EFFECT, p.payload_preview_effect(data))

    async def stop_preview(self, ieee: str) -> None:
        """End the running preview; the light returns to what it showed before."""
        await self._command_status(ieee, p.CMD_STOP_PREVIEW, b"")

    async def start_effect(self, ieee: str, effect_id: int) -> None:
        """Start a built-in or saved effect by id (StartEffect)."""
        rsp = p.parse_status_response(
            await self.command(ieee, p.CMD_START_EFFECT, p.payload_start_effect(effect_id))
        )
        if rsp.status != p.STATUS_SUCCESS:
            raise H1Error(f"start effect {effect_id} failed with status {rsp.status}")

    async def get_effect(self, ieee: str, effect_id: int) -> dict[int, Any]:
        """Read a stored effect's EffectData (GetEffectData) as a CBOR map."""
        status, _, data = p.parse_get_effect_data_response(
            await self.command(ieee, p.CMD_GET_EFFECT_DATA, p.payload_get_effect_data(effect_id))
        )
        if status != p.STATUS_SUCCESS:
            raise H1Error(f"effect {effect_id} not found (status {status})")
        return p.decode_effect_data(data)

    async def add_user_effect(self, ieee: str, name: str, effect: dict[int, Any]) -> int:
        """Save a new user effect on the light; returns the id the light assigned."""
        rsp = p.parse_status_response(
            await self.command(
                ieee,
                p.CMD_ADD_USER_EFFECT,
                p.payload_add_user_effect(name, p.encode_effect_data(effect)),
            )
        )
        if rsp.status != p.STATUS_SUCCESS or rsp.effect_id is None:
            raise H1Error(f"saving effect {name!r} failed with status {rsp.status}")
        return rsp.effect_id

    async def update_user_effect(
        self, ieee: str, effect_id: int, effect: dict[int, Any], name: str | None = None
    ) -> None:
        """Replace a saved user effect's data, and its name if given."""
        rsp = p.parse_status_response(
            await self.command(
                ieee,
                p.CMD_UPDATE_USER_EFFECT,
                p.payload_update_user_effect(effect_id, p.encode_effect_data(effect), name),
            )
        )
        if rsp.status != p.STATUS_SUCCESS:
            raise H1Error(f"updating effect {effect_id} failed with status {rsp.status}")

    async def remove_user_effect(self, ieee: str, effect_id: int) -> None:
        """Delete a saved user effect (built-in effects are protected)."""
        rsp = p.parse_status_response(
            await self.command(
                ieee, p.CMD_REMOVE_USER_EFFECT, p.payload_remove_user_effect(effect_id)
            )
        )
        if rsp.status != p.STATUS_SUCCESS:
            raise H1Error(f"removing effect {effect_id} failed with status {rsp.status}")

    async def read_attribute(self, ieee: str, attr_id: int) -> Any:
        """Read one manufacturer attribute; returns the plain value (lists as lists)."""
        rsp = await self._request(
            ieee,
            general=True,
            command_id=_GENERAL_READ_ATTRIBUTES,
            payload=struct.pack("<H", attr_id),
        )
        for record in getattr(rsp, "status_records", None) or []:
            if int(record.attrid) != attr_id:
                continue
            if int(record.status) != 0:
                raise H1Error(f"reading attribute 0x{attr_id:04x} failed: {record.status!r}")
            return _unwrap(record.value)
        raise H1Error(f"no value for attribute 0x{attr_id:04x}")

    async def write_attribute(self, ieee: str, attr_id: int, zcl_type: int, value: int) -> None:
        """Write one 1-byte manufacturer attribute (bool/uint8/enum8)."""
        payload = struct.pack("<HBB", attr_id, zcl_type, value & 0xFF)
        rsp = await self._request(ieee, general=True, command_id=_GENERAL_WRITE_ATTRIBUTES, payload=payload)
        status_records = getattr(rsp, "status_records", None)
        if status_records:
            failed = [r for r in status_records if int(r.status) != 0]
            if failed:
                raise H1Error(f"write of attribute 0x{attr_id:04x} refused: {failed}")

    async def command(self, ieee: str, command_id: int, payload: bytes) -> bytes:
        """Send a cluster command and return the response payload."""
        rsp = await self._request(ieee, general=False, command_id=command_id, payload=payload)
        if isinstance(rsp, (bytes, bytearray)):
            return bytes(rsp)
        status = getattr(rsp, "status", None)
        if status is not None:
            raise H1Error(
                f"command 0x{command_id:02x} rejected with ZCL status {status!r}"
            )
        raise H1Error(f"unexpected response to 0x{command_id:02x}: {rsp!r}")

    async def _command_status(self, ieee: str, command_id: int, payload: bytes) -> None:
        """Send a command whose reply starts with a status byte; raise unless it is success."""
        rsp = await self.command(ieee, command_id, payload)
        if rsp and rsp[0] != p.STATUS_SUCCESS:
            raise H1Error(f"command 0x{command_id:02x} failed with status {rsp[0]}")

    # --- framing ---

    async def _request(self, ieee: str, *, general: bool, command_id: int, payload: bytes) -> Any:
        """Build the manufacturer-specific ZCL frame and send it, fragmented if it is too long."""
        device = self._zigpy_device(ieee)
        async with self._lock(ieee):
            tsn = device.get_sequence()
            frame_control = _FC_GLOBAL_MFR if general else _FC_CLUSTER_MFR
            frame = (
                bytes([frame_control])
                + struct.pack("<H", p.MANUFACTURER_CODE)
                + bytes([tsn, command_id])
                + payload
            )
            if len(frame) <= MAX_UNFRAGMENTED_FRAME:
                return await device.request(
                    p.PROFILE_ID,
                    p.CLUSTER_ID,
                    p.ENDPOINT,
                    p.ENDPOINT,
                    tsn,
                    frame,
                    expect_reply=True,
                    timeout=REQUEST_TIMEOUT,
                )
            return await self._request_fragmented(device, tsn, frame)

    async def _request_fragmented(self, device: Any, tsn: int, frame: bytes) -> Any:
        """Send a frame longer than one packet and wait for the light's reply.

        The reply is matched through zigpy's own response table, the same way
        Device.request() does it, so zigpy parses it as usual.
        """
        from zigpy.device import ResponseKey
        from zigpy.zcl import foundation

        app = self._gateway().application_controller
        hdr, _ = foundation.ZCLHeader.deserialize(frame)
        rsp_key = ResponseKey(
            endpoint_id=p.ENDPOINT,
            cluster_id=p.CLUSTER_ID,
            direction=hdr.frame_control.direction.flip(),
            tsn=tsn,
        )
        requests: dict = device._requests  # zigpy response matching
        if rsp_key in requests:
            raise H1Error(f"a request with sequence {tsn} is already pending")
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        requests[rsp_key] = future
        try:
            await send_fragmented(
                app,
                device.nwk,
                profile_id=p.PROFILE_ID,
                cluster_id=p.CLUSTER_ID,
                src_ep=p.ENDPOINT,
                dst_ep=p.ENDPOINT,
                data=frame,
            )
            async with asyncio.timeout(REQUEST_TIMEOUT):
                return await future
        except FragmentationError as err:
            raise H1Error(str(err)) from err
        except TimeoutError as err:
            raise H1Error("no response from the light") from err
        finally:
            if requests.get(rsp_key) is future:
                del requests[rsp_key]
            if not future.done():
                future.cancel()
