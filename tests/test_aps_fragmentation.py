"""Tests for host-side APS fragmentation on bellows (aps_fragmentation)."""

import asyncio
import contextlib
from types import SimpleNamespace

import bellows.types as bt
import pytest

from custom_components.aqara_advanced_lighting import aps_fragmentation as frag

NWK = 0x1234


class FakeEzsp:
    """Records unicasts and acknowledges them like bellows' messageSentHandler."""

    def __init__(self, app: "FakeApp") -> None:
        self.app = app
        self.sent: list[tuple[int, int, int, bytes]] = []  # (groupId, sequence, tag, data)
        self.enqueue_status = bt.sl_Status.OK
        self.delivery_status = bt.sl_Status.OK
        self.ack = True
        self.in_flight = 0
        self.max_in_flight = 0

    async def send_unicast(self, nwk, aps_frame, message_tag, data):
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        self.sent.append((int(aps_frame.groupId), int(aps_frame.sequence), int(message_tag), data))
        assert aps_frame.options & bt.EmberApsOption.APS_OPTION_FRAGMENT
        if self.enqueue_status != bt.sl_Status.OK:
            self.in_flight -= 1
            return self.enqueue_status, 0
        future = self.app._pending_requests[(nwk, message_tag)]
        if self.ack:
            asyncio.get_running_loop().call_soon(
                self._ack, future, self.delivery_status
            )
        return bt.sl_Status.OK, 77  # APS sequence the radio assigned

    def _ack(self, future, status) -> None:
        self.in_flight -= 1
        if not future.done():
            future.set_result((status, "message send"))


class FakeApp:
    def __init__(self) -> None:
        self._pending_requests: dict = {}
        self._req_lock = asyncio.Lock()
        self._ezsp = FakeEzsp(self)
        self._tag = 0
        self.concurrency_entered = 0

    def get_sequence(self) -> int:
        self._tag = (self._tag + 1) % 256
        return self._tag

    @contextlib.asynccontextmanager
    async def _limit_concurrency(self, *, priority=None):
        self.concurrency_entered += 1
        yield


async def _send(app: FakeApp, data: bytes, **kw) -> None:
    await frag.send_fragmented(
        app, NWK, profile_id=0x0104, cluster_id=0xFC0F, src_ep=1, dst_ep=1, data=data, **kw
    )


async def test_blocks_carry_index_count_and_reuse_sequence() -> None:
    app = FakeApp()
    data = bytes(range(256)) * 2  # 512 bytes -> 11 blocks of 48
    await _send(app, data)
    sent = app._ezsp.sent
    assert len(sent) == 11
    assert b"".join(block for *_, block in sent) == data
    assert [g & 0xFF for g, *_ in sent] == list(range(11))
    assert sent[0][0] >> 8 == 11  # block count on block 0
    assert [seq for _, seq, _, _ in sent[1:]] == [77] * 10  # NCP's sequence reused
    assert app._pending_requests == {}
    assert app.concurrency_entered == 1
    assert app._ezsp.max_in_flight == 1  # one block in flight


async def test_pending_bellows_request_is_never_overwritten() -> None:
    app = FakeApp()
    other = asyncio.get_running_loop().create_future()
    app._pending_requests[(NWK, 1)] = other  # bellows request using the next tag
    await _send(app, b"x" * 60)
    assert app._pending_requests == {(NWK, 1): other}
    assert not other.done()
    assert 1 not in [tag for _, _, tag, _ in app._ezsp.sent]


async def test_tag_wraparound() -> None:
    app = FakeApp()
    app._tag = 254
    await _send(app, b"y" * 150)
    assert [tag for _, _, tag, _ in app._ezsp.sent] == [255, 0, 1, 2]


async def test_refused_block_cleans_up() -> None:
    app = FakeApp()
    app._ezsp.enqueue_status = bt.sl_Status.MESSAGE_TOO_LONG
    with pytest.raises(frag.FragmentationError):
        await _send(app, b"z" * 100)
    assert app._pending_requests == {}


async def test_undelivered_block_stops_the_send() -> None:
    app = FakeApp()
    app._ezsp.delivery_status = bt.sl_Status.FAIL
    with pytest.raises(frag.FragmentationError, match="block 0 not delivered"):
        await _send(app, b"z" * 100)
    assert len(app._ezsp.sent) == 1
    assert app._pending_requests == {}


async def test_missing_acknowledgement_times_out(monkeypatch) -> None:
    monkeypatch.setattr(frag, "BLOCK_TIMEOUT", 0.05)
    app = FakeApp()
    app._ezsp.ack = False
    with pytest.raises(frag.FragmentationError, match="not acknowledged"):
        await _send(app, b"z" * 100)
    assert app._pending_requests == {}


async def test_cancellation_cleans_up() -> None:
    app = FakeApp()
    app._ezsp.ack = False
    task = asyncio.create_task(_send(app, b"z" * 100))
    await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert app._pending_requests == {}


async def test_unsupported_stacks_are_refused() -> None:
    znp_like = SimpleNamespace(get_sequence=lambda: 1)
    assert not frag.is_supported(znp_like)
    with pytest.raises(frag.FragmentationUnsupported):
        await _send(znp_like, b"z" * 100)  # type: ignore[arg-type]


async def test_changed_bellows_signature_is_unsupported() -> None:
    app = FakeApp()

    async def old_signature(nwk, aps_frame, data):  # no message_tag keyword
        return bt.sl_Status.OK, 0

    app._ezsp.send_unicast = old_signature
    with pytest.raises(frag.FragmentationUnsupported):
        await _send(app, b"z" * 100)
    assert app._pending_requests == {}
