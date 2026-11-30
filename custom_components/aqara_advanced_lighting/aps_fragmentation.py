"""Outgoing APS fragmentation for Silicon Labs (bellows / EmberZNet) coordinators.

zigpy and bellows reassemble fragmented frames they receive, but they cannot
send one: bellows rejects a unicast longer than one packet with
MESSAGE_TOO_LONG. The H1 Outdoor Lights need longer frames for per-pod
patterns, so this module sends them the way EmberZNet's fragmentation library
does: each block is a unicast with APS_OPTION_FRAGMENT, the APS group id
carries the block index (and, on block 0, the block count in its high byte),
every block after the first reuses the APS sequence the radio assigned to
block 0, and only one block is in flight at a time.

This relies on bellows internals, because neither library has a public API
for it. All of them are confined here and checked before use; when one is
missing (another radio stack, or a bellows release that changed them) the
module refuses with FragmentationUnsupported instead of guessing, and normal
ZHA traffic is not touched. Coordination with bellows' own sends:

- the whole frame is sent inside the application's concurrency limit, and
  each block inside the lock bellows holds around its own sends;
- message tags come from the application's tag counter, skipping any tag that
  a bellows request to the same destination still has pending, and only
  entries this module created are removed again.

The natural long-term home for this is bellows itself.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from typing import Any, Final

_LOGGER = logging.getLogger(__name__)

BLOCK_SIZE: Final = 48
BLOCK_TIMEOUT: Final = 12.0
MAX_BLOCKS: Final = 0xFF


class FragmentationError(Exception):
    """A fragmented send failed."""


class FragmentationUnsupported(FragmentationError):
    """This coordinator stack cannot send fragmented frames."""


def _bellows_parts(app: Any) -> tuple[Any, Any] | None:
    """Return (ezsp, bellows.types) if app exposes everything this module uses."""
    ezsp = getattr(app, "_ezsp", None)
    pending = getattr(app, "_pending_requests", None)
    if (
        ezsp is None
        or not callable(getattr(ezsp, "send_unicast", None))
        or not isinstance(pending, dict)
        or getattr(app, "_req_lock", None) is None
        or not callable(getattr(app, "_limit_concurrency", None))
        or not callable(getattr(app, "get_sequence", None))
    ):
        return None
    try:
        import bellows.types as bt  # noqa: PLC0415 - optional dependency of ZHA
    except ImportError:
        return None
    if not all(
        hasattr(bt, name) for name in ("EmberApsFrame", "EmberApsOption", "sl_Status")
    ) or not hasattr(bt.EmberApsOption, "APS_OPTION_FRAGMENT"):
        return None
    return ezsp, bt


def is_supported(app: Any) -> bool:
    """Whether fragmented sends are available on this application controller."""
    return _bellows_parts(app) is not None


def _reserve_tag(app: Any, nwk: Any) -> tuple[Any, asyncio.Future[Any]]:
    """Take a message tag no pending bellows request to nwk uses."""
    pending: dict = app._pending_requests  # noqa: SLF001
    for _ in range(256):
        tag = app.get_sequence()
        key = (nwk, tag)
        if key not in pending:
            future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
            pending[key] = future
            return key, future
    raise FragmentationError("no free message tag for this destination")


def _release_tag(app: Any, key: Any, future: asyncio.Future[Any]) -> None:
    """Remove the pending entry, only if it is still the one this module created."""
    pending: dict = app._pending_requests  # noqa: SLF001
    if pending.get(key) is future:
        del pending[key]
    if not future.done():
        future.cancel()


async def send_fragmented(
    app: Any,
    nwk: Any,
    *,
    profile_id: int,
    cluster_id: int,
    src_ep: int,
    dst_ep: int,
    data: bytes,
    block_size: int = BLOCK_SIZE,
) -> None:
    """Send data to nwk as an APS-fragmented unicast. Returns once all blocks are acknowledged."""
    parts = _bellows_parts(app)
    if parts is None:
        raise FragmentationUnsupported(
            "sending frames longer than one Zigbee packet needs a Silicon Labs "
            "(EmberZNet) coordinator with a supported bellows version"
        )
    ezsp, bt = parts
    blocks = [data[i : i + block_size] for i in range(0, len(data), block_size)]
    if not blocks or len(blocks) > MAX_BLOCKS:
        raise FragmentationError(f"cannot fragment a {len(data)}-byte frame")

    concurrency = app._limit_concurrency()  # noqa: SLF001
    if not hasattr(concurrency, "__aenter__"):
        concurrency = contextlib.nullcontext()
    async with concurrency:
        sequence: int | None = None
        for index, block in enumerate(blocks):
            aps = bt.EmberApsFrame()
            aps.profileId = bt.uint16_t(profile_id)
            aps.clusterId = bt.uint16_t(cluster_id)
            aps.sourceEndpoint = bt.uint8_t(src_ep)
            aps.destinationEndpoint = bt.uint8_t(dst_ep)
            aps.options = (
                bt.EmberApsOption.APS_OPTION_RETRY
                | bt.EmberApsOption.APS_OPTION_ENABLE_ROUTE_DISCOVERY
                | bt.EmberApsOption.APS_OPTION_FRAGMENT
            )
            aps.groupId = bt.uint16_t((len(blocks) << 8) | index)
            aps.sequence = bt.uint8_t(sequence or 0)
            key, sent = _reserve_tag(app, nwk)
            try:
                async with app._req_lock:  # noqa: SLF001
                    status, assigned = await ezsp.send_unicast(
                        nwk=nwk, aps_frame=aps, message_tag=key[1], data=block
                    )
                if status != bt.sl_Status.OK:
                    raise FragmentationError(f"radio refused block {index}: {status!r}")
                if sequence is None:
                    sequence = int(assigned)
                async with asyncio.timeout(BLOCK_TIMEOUT):
                    sent_status, _ = await sent
                if sent_status != bt.sl_Status.OK:
                    raise FragmentationError(f"block {index} not delivered: {sent_status!r}")
            except TimeoutError as err:
                raise FragmentationError(f"block {index} not acknowledged") from err
            except (AttributeError, TypeError) as err:
                # bellows changed a signature or a type this module relies on
                raise FragmentationUnsupported(
                    f"unsupported bellows version for fragmented sends: {err}"
                ) from err
            finally:
                _release_tag(app, key, sent)
    _LOGGER.debug("Sent %d-byte frame to %s in %d blocks", len(data), nwk, len(blocks))
