"""Tests for the segment zones REST endpoints."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from homeassistant.core import HomeAssistant

from custom_components.aqara_advanced_lighting.const import (
    DATA_SEGMENT_ZONE_STORE,
    DOMAIN,
)
from custom_components.aqara_advanced_lighting.panel import (
    SegmentZonesView,
    SegmentZoneView,
)
from custom_components.aqara_advanced_lighting.segment_zone_store import (
    SegmentZoneStore,
)

Z2M_IEEE = "0x54ef441000a8e295"
ZHA_IEEE = "54:ef:44:10:00:a8:e2:95"

INVALID_IEEE = [
    "54ef441000a8e295",
    "0x54ef441000a8e29",
    "0x54ef441000a8e2951",
    "0x54ef441000a8e29g",
    "54:ef:44:10:00:a8:e2",
    "54:ef:44:10:00:a8:e2:95:00",
    "54-ef-44-10-00-a8-e2-95",
    "54:ef:44:10:00:a8:e2:9g",
    f"{Z2M_IEEE}\n",
    f"{ZHA_IEEE}\n",
    "",
]


@pytest.fixture
async def zone_store(hass: HomeAssistant) -> SegmentZoneStore:
    """Provide a loaded zone store registered in hass.data."""
    store = SegmentZoneStore(hass)
    await store.async_load()
    hass.data.setdefault(DOMAIN, {})[DATA_SEGMENT_ZONE_STORE] = store
    return store


def _request(hass: HomeAssistant, body: dict | None = None) -> MagicMock:
    request = MagicMock()
    request.app = {"hass": hass}
    request.json = AsyncMock(return_value=body)
    return request


@pytest.mark.parametrize("ieee", [Z2M_IEEE, ZHA_IEEE])
async def test_put_get_delete_round_trip(
    hass: HomeAssistant, zone_store: SegmentZoneStore, ieee: str
) -> None:
    """Both Z2M and ZHA address formats are accepted and keyed as given."""
    put = await SegmentZonesView().put(
        _request(hass, {"zones": {"TV": "1-6"}}), ieee
    )
    assert put.status == 200
    assert zone_store.get_zones_for_resolution(ieee) == {"tv": "1-6"}

    get = await SegmentZonesView().get(_request(hass), ieee)
    assert get.status == 200
    assert b'"TV": "1-6"' in get.body

    delete = await SegmentZoneView().delete(_request(hass), ieee, "TV")
    assert delete.status == 204
    assert zone_store.get_zones(ieee) == {}


@pytest.mark.parametrize("ieee", INVALID_IEEE)
async def test_invalid_address_rejected(
    hass: HomeAssistant, zone_store: SegmentZoneStore, ieee: str
) -> None:
    """Malformed addresses are rejected on every method."""
    get = await SegmentZonesView().get(_request(hass), ieee)
    put = await SegmentZonesView().put(
        _request(hass, {"zones": {"TV": "1-6"}}), ieee
    )
    delete = await SegmentZoneView().delete(_request(hass), ieee, "TV")

    assert get.status == 400
    assert put.status == 400
    assert delete.status == 400
    assert zone_store._data == {}
