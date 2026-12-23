"""Tests for MQTTBackend stale device removal."""

import datetime
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from homeassistant.config_entries import SOURCE_IGNORE, ConfigEntryDisabler
from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)
from homeassistant.util.dt import utcnow

from custom_components.aqara_advanced_lighting.const import (
    CONF_Z2M_BASE_TOPIC,
    DOMAIN,
)

from pytest_homeassistant.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

# A supported Aqara model
MODEL_T2 = "lumi.light.agl003"  # MODEL_T2_BULB_E27

# IEEE addresses used across tests
IEEE_A = "0xaaaaaaaaaaaaaaa1"
IEEE_B = "0xbbbbbbbbbbbbbb2"


@pytest.fixture
def mock_config_entry() -> MockConfigEntry:
    """Create a mock config entry at current version (v1.3)."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="Aqara Lighting (zigbee2mqtt)",
        data={CONF_Z2M_BASE_TOPIC: "zigbee2mqtt"},
        unique_id="zigbee2mqtt",
        version=1,
        minor_version=3,
    )


@pytest.fixture
def mock_state_manager():
    """Mock StateManager."""
    with patch(
        "custom_components.aqara_advanced_lighting.StateManager"
    ) as mock_manager_class:
        mock_manager = MagicMock()
        mock_manager.async_load = AsyncMock()
        mock_manager_class.return_value = mock_manager
        yield mock_manager


@pytest.fixture
def mock_cct_sequence_manager():
    """Mock CCTSequenceManager."""
    with patch(
        "custom_components.aqara_advanced_lighting.CCTSequenceManager"
    ) as mock_manager_class:
        mock_manager = MagicMock()
        mock_manager.stop_all_sequences = AsyncMock()
        mock_manager.cleanup = MagicMock()
        mock_manager_class.return_value = mock_manager
        yield mock_manager


@pytest.fixture
def mock_segment_sequence_manager():
    """Mock SegmentSequenceManager."""
    with patch(
        "custom_components.aqara_advanced_lighting.SegmentSequenceManager"
    ) as mock_manager_class:
        mock_manager = MagicMock()
        mock_manager.stop_all_sequences = AsyncMock()
        mock_manager.cleanup = MagicMock()
        mock_manager_class.return_value = mock_manager
        yield mock_manager


@pytest.fixture
def mock_mqtt_wait():
    """Mock mqtt.async_wait_for_mqtt_client."""
    with patch(
        "custom_components.aqara_advanced_lighting.mqtt.async_wait_for_mqtt_client"
    ) as mock_wait:
        mock_wait.return_value = None
        yield mock_wait


def _make_bridge_devices_payload(
    *ieee_addresses: str, software_build_id: object | None = None
) -> str:
    """Build a bridge/devices JSON payload for the given IEEE addresses."""
    devices = []
    for i, ieee in enumerate(ieee_addresses):
        device: dict[str, object] = {
            "ieee_address": ieee,
            "friendly_name": f"device_{i}",
            "model_id": MODEL_T2,
            "manufacturer": "Aqara",
        }
        if software_build_id is not None:
            device["software_build_id"] = software_build_id
        devices.append(device)
    return json.dumps(devices)


async def _setup_entry_with_real_backend(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_state_manager,
    mock_cct_sequence_manager,
    mock_segment_sequence_manager,
    mock_mqtt_wait,
) -> tuple[MockConfigEntry, list]:
    """Set up the integration with a real MQTTBackend, capturing MQTT subscriptions.

    Returns (entry, subscribe_calls) where subscribe_calls is the list of
    (topic, callback) pairs captured from mqtt.async_subscribe calls.
    """
    subscribe_calls = []

    async def fake_subscribe(hass, topic, callback, **kwargs):
        subscribe_calls.append((topic, callback))
        # Return a callable "unsubscribe" handle
        return MagicMock()

    with patch(
        "homeassistant.components.mqtt.async_subscribe",
        side_effect=fake_subscribe,
    ), patch(
        "homeassistant.components.mqtt.async_publish",
        new_callable=AsyncMock,
    ):
        mock_config_entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
        await hass.async_block_till_done()

    return mock_config_entry, subscribe_calls


def _fire_bridge_devices(subscribe_calls: list, payload: str) -> None:
    """Fire the bridge/devices callback with the given payload."""
    bridge_topic = "zigbee2mqtt/bridge/devices"
    for topic, callback in subscribe_calls:
        if topic == bridge_topic:
            msg = MagicMock()
            msg.payload = payload
            callback(msg)
            return
    raise AssertionError(f"No subscription found for topic {bridge_topic!r}. Got: {[t for t, _ in subscribe_calls]}")


async def test_stale_device_removed_when_missing_from_bridge_devices(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_state_manager,
    mock_cct_sequence_manager,
    mock_segment_sequence_manager,
    mock_mqtt_wait,
) -> None:
    """Device absent from second bridge/devices message is removed from registry.

    Setup: two devices (A and B) registered via first bridge/devices message.
    Action: second message containing only device A.
    Assert: device B is fully removed; device A remains.
    """
    entry, subscribe_calls = await _setup_entry_with_real_backend(
        hass, mock_config_entry, mock_state_manager,
        mock_cct_sequence_manager, mock_segment_sequence_manager, mock_mqtt_wait,
    )

    # First bridge/devices message — registers both A and B
    first_payload = _make_bridge_devices_payload(IEEE_A, IEEE_B)
    _fire_bridge_devices(subscribe_calls, first_payload)
    await hass.async_block_till_done()

    dr_instance = dr.async_get(hass)
    devices_after_first = dr.async_entries_for_config_entry(dr_instance, entry.entry_id)
    ieee_set = {
        ident_val
        for dev in devices_after_first
        for ident_dom, ident_val in dev.identifiers
        if ident_dom == DOMAIN
    }
    assert IEEE_A in ieee_set, "device A should be registered after first message"
    assert IEEE_B in ieee_set, "device B should be registered after first message"

    runtime = entry.runtime_data
    assert IEEE_A in runtime.devices
    assert IEEE_B in runtime.devices

    # Second bridge/devices message — only device A
    second_payload = _make_bridge_devices_payload(IEEE_A)
    _fire_bridge_devices(subscribe_calls, second_payload)
    await hass.async_block_till_done()

    devices_after_second = dr.async_entries_for_config_entry(dr_instance, entry.entry_id)
    ieee_set_after = {
        ident_val
        for dev in devices_after_second
        for ident_dom, ident_val in dev.identifiers
        if ident_dom == DOMAIN
    }

    # Device B must be gone
    assert IEEE_B not in ieee_set_after, "device B should be removed after second message"
    # Device A must still be present
    assert IEEE_A in ieee_set_after, "device A should remain after second message"

    # Runtime data must also be cleaned up
    assert IEEE_B not in runtime.devices, "device B must be removed from runtime_data.devices"
    assert "device_1" not in runtime.devices_by_name, "device B friendly name must be removed from runtime_data.devices_by_name"
    assert IEEE_B not in runtime.aqara_devices, "device B must be removed from runtime_data.aqara_devices"


async def test_non_stale_devices_unchanged(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_state_manager,
    mock_cct_sequence_manager,
    mock_segment_sequence_manager,
    mock_mqtt_wait,
) -> None:
    """Devices present in both messages are untouched.

    When both A and B appear in the second bridge/devices message,
    neither should be removed from the device registry or runtime data.
    """
    entry, subscribe_calls = await _setup_entry_with_real_backend(
        hass, mock_config_entry, mock_state_manager,
        mock_cct_sequence_manager, mock_segment_sequence_manager, mock_mqtt_wait,
    )

    # First bridge/devices message — registers both A and B
    first_payload = _make_bridge_devices_payload(IEEE_A, IEEE_B)
    _fire_bridge_devices(subscribe_calls, first_payload)
    await hass.async_block_till_done()

    dr_instance = dr.async_get(hass)
    devices_after_first = dr.async_entries_for_config_entry(dr_instance, entry.entry_id)
    assert len(devices_after_first) == 2

    # Second bridge/devices message — same two devices
    second_payload = _make_bridge_devices_payload(IEEE_A, IEEE_B)
    _fire_bridge_devices(subscribe_calls, second_payload)
    await hass.async_block_till_done()

    devices_after_second = dr.async_entries_for_config_entry(dr_instance, entry.entry_id)
    ieee_set = {
        ident_val
        for dev in devices_after_second
        for ident_dom, ident_val in dev.identifiers
        if ident_dom == DOMAIN
    }

    assert IEEE_A in ieee_set, "device A should remain unchanged"
    assert IEEE_B in ieee_set, "device B should remain unchanged"
    assert len(devices_after_second) == 2, "no devices should have been removed"

    runtime = entry.runtime_data
    assert IEEE_A in runtime.devices
    assert IEEE_B in runtime.devices
    assert IEEE_A in runtime.aqara_devices
    assert IEEE_B in runtime.aqara_devices


async def test_repair_issue_created_when_bridge_not_responding(
    hass: HomeAssistant,
    mock_config_entry,
    mock_state_manager,
    mock_cct_sequence_manager,
    mock_segment_sequence_manager,
    mock_mqtt_wait,
):
    """If no bridge/devices message arrives within 120s, a repair issue is created."""
    await _setup_entry_with_real_backend(
        hass, mock_config_entry, mock_state_manager,
        mock_cct_sequence_manager, mock_segment_sequence_manager, mock_mqtt_wait,
    )

    # Advance time by 120 seconds — timer fires
    async_fire_time_changed(hass, utcnow() + datetime.timedelta(seconds=121))
    await hass.async_block_till_done()

    issue_reg = ir.async_get(hass)
    issue = issue_reg.async_get_issue(DOMAIN, "z2m_bridge_not_responding")
    assert issue is not None, "repair issue should be created after 120s with no bridge response"
    assert issue.severity == ir.IssueSeverity.WARNING


async def test_repair_issue_not_created_when_bridge_responds_in_time(
    hass: HomeAssistant,
    mock_config_entry,
    mock_state_manager,
    mock_cct_sequence_manager,
    mock_segment_sequence_manager,
    mock_mqtt_wait,
):
    """If bridge responds before 120s, no repair issue is created."""
    entry, subscribe_calls = await _setup_entry_with_real_backend(
        hass, mock_config_entry, mock_state_manager,
        mock_cct_sequence_manager, mock_segment_sequence_manager, mock_mqtt_wait,
    )

    # Bridge responds before timer fires
    payload = _make_bridge_devices_payload(IEEE_A)
    _fire_bridge_devices(subscribe_calls, payload)
    await hass.async_block_till_done()

    # Advance past 120s
    async_fire_time_changed(hass, utcnow() + datetime.timedelta(seconds=121))
    await hass.async_block_till_done()

    issue_reg = ir.async_get(hass)
    issue = issue_reg.async_get_issue(DOMAIN, "z2m_bridge_not_responding")
    assert issue is None, "no repair issue should be created if bridge responded in time"


async def test_repair_issue_clears_when_bridge_responds_late(
    hass: HomeAssistant,
    mock_config_entry,
    mock_state_manager,
    mock_cct_sequence_manager,
    mock_segment_sequence_manager,
    mock_mqtt_wait,
):
    """If repair issue was created, it clears when bridge finally responds."""
    entry, subscribe_calls = await _setup_entry_with_real_backend(
        hass, mock_config_entry, mock_state_manager,
        mock_cct_sequence_manager, mock_segment_sequence_manager, mock_mqtt_wait,
    )

    # Timer fires — issue created
    async_fire_time_changed(hass, utcnow() + datetime.timedelta(seconds=121))
    await hass.async_block_till_done()

    issue_reg = ir.async_get(hass)
    assert issue_reg.async_get_issue(DOMAIN, "z2m_bridge_not_responding") is not None

    # Bridge responds late
    payload = _make_bridge_devices_payload(IEEE_A)
    _fire_bridge_devices(subscribe_calls, payload)
    await hass.async_block_till_done()

    assert issue_reg.async_get_issue(DOMAIN, "z2m_bridge_not_responding") is None, \
        "repair issue should clear when bridge finally responds"


async def test_repair_timer_cancelled_on_teardown(
    hass: HomeAssistant,
    mock_config_entry,
    mock_state_manager,
    mock_cct_sequence_manager,
    mock_segment_sequence_manager,
    mock_mqtt_wait,
):
    """Unloading the integration cancels the 120s timer and clears any issue."""
    entry, _ = await _setup_entry_with_real_backend(
        hass, mock_config_entry, mock_state_manager,
        mock_cct_sequence_manager, mock_segment_sequence_manager, mock_mqtt_wait,
    )

    # Unload — should cancel timer and clean up
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()

    # Timer should no longer fire an issue
    async_fire_time_changed(hass, utcnow() + datetime.timedelta(seconds=121))
    await hass.async_block_till_done()

    issue_reg = ir.async_get(hass)
    assert issue_reg.async_get_issue(DOMAIN, "z2m_bridge_not_responding") is None, \
        "no repair issue should appear after unload cancels the timer"


async def test_device_survives_config_entry_reload(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_state_manager,
    mock_cct_sequence_manager,
    mock_segment_sequence_manager,
    mock_mqtt_wait,
) -> None:
    """Setting up the entry again must not delete devices we already own.

    Regression: setup used to prune every device whose sole config entry was
    ours. From HA 2026.8 a device belongs to exactly one config entry, so that
    check matched all of our devices and deleted them on every reload, losing
    area/name customisation and regenerating device IDs.
    """
    entry, subscribe_calls = await _setup_entry_with_real_backend(
        hass, mock_config_entry, mock_state_manager,
        mock_cct_sequence_manager, mock_segment_sequence_manager, mock_mqtt_wait,
    )

    _fire_bridge_devices(subscribe_calls, _make_bridge_devices_payload(IEEE_A))
    await hass.async_block_till_done()

    dr_instance = dr.async_get(hass)
    device_before = dr_instance.async_get_device_by_identifier((DOMAIN, IEEE_A), entry.entry_id)
    assert device_before is not None, "device A should be registered"
    device_id_before = device_before.id

    # Give it a user customisation that a delete/recreate cycle would lose
    dr_instance.async_update_device(device_id_before, name_by_user="Kitchen Bulb")

    with patch(
        "homeassistant.components.mqtt.async_subscribe",
        side_effect=AsyncMock(return_value=MagicMock()),
    ), patch(
        "homeassistant.components.mqtt.async_publish",
        new_callable=AsyncMock,
    ):
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()

    device_after = dr_instance.async_get_device_by_identifier((DOMAIN, IEEE_A), entry.entry_id)
    assert device_after is not None, "device must survive an entry reload"
    assert device_after.id == device_id_before, (
        "device ID must be stable across reloads so device automations and "
        "the pre-migration composite link keep resolving"
    )
    assert device_after.name_by_user == "Kitchen Bulb", (
        "user customisation must survive an entry reload"
    )


async def test_single_config_entry_registry_keeps_our_identifier(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_state_manager,
    mock_cct_sequence_manager,
    mock_segment_sequence_manager,
    mock_mqtt_wait,
) -> None:
    """On HA 2026.8+ we register our own device with both identifiers.

    Regression: the pre-2026.8 merge path passed only the mqtt identifier to
    async_get_or_create and added (DOMAIN, ieee) in a second
    async_update_device(merge_identifiers=...) call. On 2026.8+ the first
    re-registration REPLACES the identifiers copied from a split composite
    device, and merge_identifiers against a synthesized composite is silently
    dropped -- so (DOMAIN, ieee) disappeared and every device trigger and
    condition stopped resolving.

    Asserts on the registry calls we make rather than on resulting registry
    state, so the test pins our behaviour rather than the registry's.
    """
    mqtt_config_entry = MockConfigEntry(
        domain="mqtt", title="MQTT", data={}, unique_id="mqtt_test",
    )
    mqtt_config_entry.add_to_hass(hass)

    entry, subscribe_calls = await _setup_entry_with_real_backend(
        hass, mock_config_entry, mock_state_manager,
        mock_cct_sequence_manager, mock_segment_sequence_manager, mock_mqtt_wait,
    )

    # The MQTT integration already owns a device for this bulb
    dr_instance = dr.async_get(hass)
    mqtt_identifier = ("mqtt", f"zigbee2mqtt_{IEEE_A}")
    dr_instance.async_get_or_create(
        config_entry_id=mqtt_config_entry.entry_id,
        identifiers={mqtt_identifier},
        name="MQTT Light",
    )

    registry_cls = type(dr_instance)
    with patch.object(
        registry_cls, "async_get_or_create", autospec=True,
        side_effect=registry_cls.async_get_or_create,
    ) as spy_create, patch.object(
        registry_cls, "async_update_device", autospec=True,
        side_effect=registry_cls.async_update_device,
    ) as spy_update:
        _fire_bridge_devices(subscribe_calls, _make_bridge_devices_payload(IEEE_A))
        await hass.async_block_till_done()

    our_creates = [
        call for call in spy_create.call_args_list
        if call.kwargs.get("config_entry_id") == entry.entry_id
    ]
    assert our_creates, "we must register a device under our own config entry"
    identifiers = our_creates[-1].kwargs["identifiers"]

    assert (DOMAIN, IEEE_A) in identifiers, (
        "our device must carry (DOMAIN, ieee) or device triggers and "
        "conditions cannot resolve it"
    )
    assert mqtt_identifier in identifiers, (
        "our device must keep the mqtt identifier so the frontend "
        "'Linked Devices' element cross-links it with the MQTT light; "
        "linking is by shared identifier or connection"
    )

    # We must not reach into the MQTT integration's device
    assert not [
        call for call in spy_update.call_args_list
        if "merge_identifiers" in call.kwargs
    ], (
        "helper integrations must not mutate another integration's device "
        "on HA 2026.8+; merge_identifiers against a synthesized composite "
        "is silently dropped anyway"
    )


async def test_firmware_version_reported_and_inherited_value_cleared(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_state_manager,
    mock_cct_sequence_manager,
    mock_segment_sequence_manager,
    mock_mqtt_wait,
) -> None:
    """We set sw_version from Z2M and clear firmware we do not own.

    A device split from a pre-migration composite is a copy of it, so it
    inherits the MQTT device's sw_version/hw_version and identifier
    reconciliation never touches them. Passing both explicitly - including
    None - replaces or clears the inherited strings instead of leaving a
    stale snapshot of another integration's data on our device page.
    """
    entry, subscribe_calls = await _setup_entry_with_real_backend(
        hass, mock_config_entry, mock_state_manager,
        mock_cct_sequence_manager, mock_segment_sequence_manager, mock_mqtt_wait,
    )

    # Stand in for a device carrying firmware strings inherited from a split
    dr_instance = dr.async_get(hass)
    stale = dr_instance.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, IEEE_A)},
        name="device_0",
        sw_version="inherited-from-mqtt",
        hw_version="inherited-hw",
    )
    assert stale.sw_version == "inherited-from-mqtt"

    _fire_bridge_devices(
        subscribe_calls,
        _make_bridge_devices_payload(IEEE_A, software_build_id="0122052017"),
    )
    await hass.async_block_till_done()

    device = dr_instance.async_get_device_by_identifier((DOMAIN, IEEE_A), entry.entry_id)
    assert device is not None
    assert device.sw_version == "0122052017", (
        "sw_version must come from the Z2M software_build_id, replacing any "
        "value inherited from a composite split"
    )
    assert device.hw_version is None, (
        "we have no hardware version, so an inherited one must be cleared "
        "rather than left showing another integration's data"
    )


async def test_firmware_version_absent_from_payload_clears_inherited(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_state_manager,
    mock_cct_sequence_manager,
    mock_segment_sequence_manager,
    mock_mqtt_wait,
) -> None:
    """Z2M omitting software_build_id must clear, not keep, inherited firmware."""
    entry, subscribe_calls = await _setup_entry_with_real_backend(
        hass, mock_config_entry, mock_state_manager,
        mock_cct_sequence_manager, mock_segment_sequence_manager, mock_mqtt_wait,
    )

    dr_instance = dr.async_get(hass)
    dr_instance.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, IEEE_A)},
        name="device_0",
        sw_version="inherited-from-mqtt",
    )

    # No software_build_id in the payload
    _fire_bridge_devices(subscribe_calls, _make_bridge_devices_payload(IEEE_A))
    await hass.async_block_till_done()

    device = dr_instance.async_get_device_by_identifier((DOMAIN, IEEE_A), entry.entry_id)
    assert device is not None
    assert device.sw_version is None, (
        "an absent software_build_id must clear the inherited value, not "
        "leave another integration's firmware string in place"
    )


async def test_device_links_to_mqtt_device_via_device_id(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_state_manager,
    mock_cct_sequence_manager,
    mock_segment_sequence_manager,
    mock_mqtt_wait,
) -> None:
    """Our device declares the MQTT light as its via device.

    Since 2026.8 our device is a separate card from the light's. Pointing
    via_device_id at the MQTT device gives it a "Connected via" link back to
    the light, which reads better than two unrelated sibling cards.
    """
    mqtt_config_entry = MockConfigEntry(
        domain="mqtt", title="MQTT", data={}, unique_id="mqtt_test",
    )
    mqtt_config_entry.add_to_hass(hass)

    entry, subscribe_calls = await _setup_entry_with_real_backend(
        hass, mock_config_entry, mock_state_manager,
        mock_cct_sequence_manager, mock_segment_sequence_manager, mock_mqtt_wait,
    )

    dr_instance = dr.async_get(hass)
    mqtt_identifier = ("mqtt", f"zigbee2mqtt_{IEEE_A}")
    mqtt_device = dr_instance.async_get_or_create(
        config_entry_id=mqtt_config_entry.entry_id,
        identifiers={mqtt_identifier},
        name="MQTT Light",
    )

    _fire_bridge_devices(subscribe_calls, _make_bridge_devices_payload(IEEE_A))
    await hass.async_block_till_done()

    our_device = dr_instance.async_get_device_by_identifier(
        (DOMAIN, IEEE_A), entry.entry_id
    )
    assert our_device is not None, "we must register our own device"
    assert our_device.via_device_id == mqtt_device.id, (
        "our device must point at the MQTT light as its via device"
    )



@pytest.mark.parametrize(
    ("kind", "entry_kwargs"),
    [
        ("ignored", {"source": SOURCE_IGNORE}),
        ("disabled", {"disabled_by": ConfigEntryDisabler.USER}),
    ],
)
async def test_stale_mqtt_entry_listed_first_does_not_hide_the_via_device(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_state_manager,
    mock_cct_sequence_manager,
    mock_segment_sequence_manager,
    mock_mqtt_wait,
    kind: str,
    entry_kwargs: dict,
) -> None:
    """The via link must resolve the MQTT device under the loaded MQTT entry.

    A dismissed Mosquitto discovery leaves an ignored MQTT config entry,
    created before the real one and therefore listed first. Identifier
    lookups are scoped to a config entry, so asking the stale entry finds
    nothing and our device card loses its "Connected via" link.
    """
    stale = MockConfigEntry(
        domain="mqtt", title=f"MQTT ({kind})", data={}, unique_id=f"mqtt_{kind}",
        **entry_kwargs,
    )
    stale.add_to_hass(hass)
    mqtt_config_entry = MockConfigEntry(
        domain="mqtt", title="MQTT", data={}, unique_id="mqtt_test",
    )
    mqtt_config_entry.add_to_hass(hass)

    entry, subscribe_calls = await _setup_entry_with_real_backend(
        hass, mock_config_entry, mock_state_manager,
        mock_cct_sequence_manager, mock_segment_sequence_manager, mock_mqtt_wait,
    )

    dr_instance = dr.async_get(hass)
    mqtt_identifier = ("mqtt", f"zigbee2mqtt_{IEEE_A}")
    mqtt_device = dr_instance.async_get_or_create(
        config_entry_id=mqtt_config_entry.entry_id,
        identifiers={mqtt_identifier},
        name="MQTT Light",
    )

    _fire_bridge_devices(subscribe_calls, _make_bridge_devices_payload(IEEE_A))
    await hass.async_block_till_done()

    our_device = dr_instance.async_get_device_by_identifier(
        (DOMAIN, IEEE_A), entry.entry_id
    )
    assert our_device is not None, "we must register our own device"
    assert our_device.via_device_id == mqtt_device.id, (
        "the via link must resolve the MQTT device under the loaded entry"
    )

async def test_device_registers_when_mqtt_device_not_yet_known(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_state_manager,
    mock_cct_sequence_manager,
    mock_segment_sequence_manager,
    mock_mqtt_wait,
) -> None:
    """Registration must survive the MQTT device not existing yet.

    Z2M's retained bridge/devices message can arrive before MQTT discovery
    has created the light's device. async_get_or_create raises DeviceInfoError
    for a via_device_id that is not a registered device, so the link has to be
    skipped rather than guessed.
    """
    entry, subscribe_calls = await _setup_entry_with_real_backend(
        hass, mock_config_entry, mock_state_manager,
        mock_cct_sequence_manager, mock_segment_sequence_manager, mock_mqtt_wait,
    )

    _fire_bridge_devices(subscribe_calls, _make_bridge_devices_payload(IEEE_A))
    await hass.async_block_till_done()

    dr_instance = dr.async_get(hass)
    our_device = dr_instance.async_get_device_by_identifier(
        (DOMAIN, IEEE_A), entry.entry_id
    )
    assert our_device is not None, (
        "a missing MQTT device must not stop us registering ours"
    )
    assert our_device.via_device_id is None, "there is no via device to link to"


def _get_backend(hass: HomeAssistant, entry: MockConfigEntry):
    """Return the live MQTTBackend instance for a config entry."""
    return hass.data[DOMAIN]["entries"][entry.entry_id]["backend"]


def _register_z2m_light(hass: HomeAssistant, ieee: str) -> str:
    """Register a light entity carrying the IEEE address in its unique id.

    Mirrors what the MQTT integration creates for a Z2M light, which our
    mapping matches on with its unique_id strategy.
    """
    ent_reg = er.async_get(hass)
    entry = ent_reg.async_get_or_create(
        domain="light",
        platform="mqtt",
        unique_id=f"{ieee}_light_zigbee2mqtt",
    )
    return entry.entity_id


async def test_entity_mapping_not_ready_without_light_entities(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_state_manager,
    mock_cct_sequence_manager,
    mock_segment_sequence_manager,
    mock_mqtt_wait,
) -> None:
    """Mapping nothing must not report the integration as ready.

    Z2M's retained bridge/devices message can arrive before the MQTT
    integration has registered the lights. Reporting ready then makes the
    panel show setup as complete while no light is usable and nothing says
    why. The ZHA backend already reports not-ready in this situation.
    """
    entry, subscribe_calls = await _setup_entry_with_real_backend(
        hass, mock_config_entry, mock_state_manager,
        mock_cct_sequence_manager, mock_segment_sequence_manager, mock_mqtt_wait,
    )

    with patch.object(
        type(_get_backend(hass, entry)),
        "_async_retry_entity_mapping",
        new_callable=AsyncMock,
    ):
        _fire_bridge_devices(subscribe_calls, _make_bridge_devices_payload(IEEE_A))
        await hass.async_block_till_done()

    assert entry.runtime_data.entity_mapping_ready is False, (
        "a device list with no matching light entities is not a ready mapping"
    )


async def test_entity_mapping_ready_when_no_devices_discovered(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_state_manager,
    mock_cct_sequence_manager,
    mock_segment_sequence_manager,
    mock_mqtt_wait,
) -> None:
    """An empty Z2M device list is a complete mapping, not a pending one.

    There is nothing to wait for, so the panel must not sit on a loading
    state for a user who has no supported bulbs.
    """
    entry, subscribe_calls = await _setup_entry_with_real_backend(
        hass, mock_config_entry, mock_state_manager,
        mock_cct_sequence_manager, mock_segment_sequence_manager, mock_mqtt_wait,
    )

    _fire_bridge_devices(subscribe_calls, _make_bridge_devices_payload())
    await hass.async_block_till_done()

    assert entry.runtime_data.entity_mapping_ready is True, (
        "no devices means there is nothing left to map"
    )


async def test_entity_mapping_retry_maps_entities_that_appear_late(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_state_manager,
    mock_cct_sequence_manager,
    mock_segment_sequence_manager,
    mock_mqtt_wait,
) -> None:
    """The retry picks up light entities registered after the device list.

    Z2M only republishes bridge/devices on a join or leave, so without a
    retry the mapping would stay empty until then or until a restart.
    """
    entry, subscribe_calls = await _setup_entry_with_real_backend(
        hass, mock_config_entry, mock_state_manager,
        mock_cct_sequence_manager, mock_segment_sequence_manager, mock_mqtt_wait,
    )
    backend = _get_backend(hass, entry)

    with patch.object(
        type(backend), "_async_retry_entity_mapping", new_callable=AsyncMock,
    ):
        _fire_bridge_devices(subscribe_calls, _make_bridge_devices_payload(IEEE_A))
        await hass.async_block_till_done()

    assert entry.runtime_data.entity_mapping_ready is False

    # MQTT discovery registers the light only now
    entity_id = _register_z2m_light(hass, IEEE_A)

    with patch(
        "custom_components.aqara_advanced_lighting.mqtt_backend."
        "_MAPPING_RETRY_INTERVAL",
        0,
    ):
        await backend._async_retry_entity_mapping()

    assert entry.runtime_data.entity_mapping_ready is True, (
        "the retry must mark the mapping ready once entities exist"
    )
    assert entity_id in entry.runtime_data.entity_to_z2m_map, (
        "the late entity must actually be mapped, not just declared ready"
    )


async def test_entity_mapping_retry_gives_up_and_reports_ready(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_state_manager,
    mock_cct_sequence_manager,
    mock_segment_sequence_manager,
    mock_mqtt_wait,
) -> None:
    """Exhausting the retries must still release the panel's loading state.

    Staying not-ready forever would leave the panel loading with no way out.
    """
    entry, subscribe_calls = await _setup_entry_with_real_backend(
        hass, mock_config_entry, mock_state_manager,
        mock_cct_sequence_manager, mock_segment_sequence_manager, mock_mqtt_wait,
    )
    backend = _get_backend(hass, entry)

    with patch.object(
        type(backend), "_async_retry_entity_mapping", new_callable=AsyncMock,
    ):
        _fire_bridge_devices(subscribe_calls, _make_bridge_devices_payload(IEEE_A))
        await hass.async_block_till_done()

    # No light entity is ever registered
    with patch(
        "custom_components.aqara_advanced_lighting.mqtt_backend."
        "_MAPPING_RETRY_INTERVAL",
        0,
    ), patch(
        "custom_components.aqara_advanced_lighting.mqtt_backend."
        "_MAPPING_RETRY_ATTEMPTS",
        2,
    ):
        await backend._async_retry_entity_mapping()

    assert entry.runtime_data.entity_mapping_ready is True, (
        "giving up must release the loading state rather than hang the panel"
    )
    assert not entry.runtime_data.entity_to_z2m_map, (
        "nothing was mappable, so nothing must be claimed as mapped"
    )


async def test_via_device_link_backfilled_when_mqtt_device_appears_late(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_state_manager,
    mock_cct_sequence_manager,
    mock_segment_sequence_manager,
    mock_mqtt_wait,
) -> None:
    """The retry links our device once MQTT registers the light's device.

    The via link is set when we register a device, which can happen before
    MQTT discovery. Z2M only republishes bridge/devices on a join or leave,
    so the link needs backfilling rather than waiting for a restart.
    """
    mqtt_config_entry = MockConfigEntry(
        domain="mqtt", title="MQTT", data={}, unique_id="mqtt_test",
    )
    mqtt_config_entry.add_to_hass(hass)

    entry, subscribe_calls = await _setup_entry_with_real_backend(
        hass, mock_config_entry, mock_state_manager,
        mock_cct_sequence_manager, mock_segment_sequence_manager, mock_mqtt_wait,
    )
    backend = _get_backend(hass, entry)

    with patch.object(
        type(backend), "_async_retry_entity_mapping", new_callable=AsyncMock,
    ):
        _fire_bridge_devices(subscribe_calls, _make_bridge_devices_payload(IEEE_A))
        await hass.async_block_till_done()

    dr_instance = dr.async_get(hass)
    our_device = dr_instance.async_get_device_by_identifier(
        (DOMAIN, IEEE_A), entry.entry_id
    )
    assert our_device.via_device_id is None, "nothing to link to yet"

    # MQTT discovery registers the light's device only now
    mqtt_device = dr_instance.async_get_or_create(
        config_entry_id=mqtt_config_entry.entry_id,
        identifiers={("mqtt", f"zigbee2mqtt_{IEEE_A}")},
        name="MQTT Light",
    )
    _register_z2m_light(hass, IEEE_A)

    with patch(
        "custom_components.aqara_advanced_lighting.mqtt_backend."
        "_MAPPING_RETRY_INTERVAL",
        0,
    ):
        await backend._async_retry_entity_mapping()

    relinked = dr_instance.async_get_device_by_identifier(
        (DOMAIN, IEEE_A), entry.entry_id
    )
    assert relinked.via_device_id == mqtt_device.id, (
        "the retry must backfill the via link once the MQTT device exists"
    )


async def test_non_string_software_build_id_is_coerced(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_state_manager,
    mock_cct_sequence_manager,
    mock_segment_sequence_manager,
    mock_mqtt_wait,
) -> None:
    """A numeric software_build_id must reach the registry as a string.

    software_build_id comes straight out of Z2M's JSON, so its type is
    whatever the bulb reported. Home Assistant deprecates non-string values
    for device registry fields and stops coercing them in 2026.12, so the
    conversion has to happen here.
    """
    entry, subscribe_calls = await _setup_entry_with_real_backend(
        hass, mock_config_entry, mock_state_manager,
        mock_cct_sequence_manager, mock_segment_sequence_manager, mock_mqtt_wait,
    )

    dr_instance = dr.async_get(hass)
    registry_cls = type(dr_instance)
    with patch.object(
        registry_cls, "async_get_or_create", autospec=True,
        side_effect=registry_cls.async_get_or_create,
    ) as spy_create:
        _fire_bridge_devices(
            subscribe_calls,
            _make_bridge_devices_payload(IEEE_A, software_build_id=20260817),
        )
        await hass.async_block_till_done()

    # Asserts what we hand the registry, not what it does with it. Home
    # Assistant still coerces non-strings today, so checking the stored
    # value would pass either way; it is the deprecated call that matters.
    our_creates = [
        call for call in spy_create.call_args_list
        if call.kwargs.get("config_entry_id") == entry.entry_id
    ]
    assert our_creates, "we must register a device under our own config entry"
    sw_version = our_creates[-1].kwargs["sw_version"]
    assert isinstance(sw_version, str), (
        f"sw_version must reach the registry as a string, got {type(sw_version).__name__}"
    )
    assert sw_version == "20260817", "a numeric build id must be converted, not dropped"


async def test_absent_software_build_id_stays_none(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_state_manager,
    mock_cct_sequence_manager,
    mock_segment_sequence_manager,
    mock_mqtt_wait,
) -> None:
    """A bulb that reports no build id must not gain the string "None"."""
    entry, subscribe_calls = await _setup_entry_with_real_backend(
        hass, mock_config_entry, mock_state_manager,
        mock_cct_sequence_manager, mock_segment_sequence_manager, mock_mqtt_wait,
    )

    _fire_bridge_devices(subscribe_calls, _make_bridge_devices_payload(IEEE_A))
    await hass.async_block_till_done()

    device = dr.async_get(hass).async_get_device_by_identifier(
        (DOMAIN, IEEE_A), entry.entry_id
    )
    assert device is not None
    assert device.sw_version is None, "absent firmware must stay absent"


@pytest.mark.parametrize(
    ("exposes", "supported"),
    [([], False), ([{"property": "t2_strip_control"}], True)],
)
async def test_t2_strip_requires_converter(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_state_manager,
    mock_cct_sequence_manager,
    mock_segment_sequence_manager,
    mock_mqtt_wait,
    exposes,
    supported,
) -> None:
    """Only discover advanced support when the converter advertises the control."""
    entry, subscriptions = await _setup_entry_with_real_backend(
        hass, mock_config_entry, mock_state_manager, mock_cct_sequence_manager,
        mock_segment_sequence_manager, mock_mqtt_wait,
    )
    devices = json.loads(_make_bridge_devices_payload(IEEE_A))
    devices[0].update(model_id="lumi.models.4447_6212", definition={"exposes": exposes})
    _fire_bridge_devices(subscriptions, json.dumps(devices))
    await hass.async_block_till_done()
    assert (IEEE_A in entry.runtime_data.aqara_devices) is supported

    devices[0]["definition"] = {"exposes": []}
    _fire_bridge_devices(subscriptions, json.dumps(devices))
    await hass.async_block_till_done()
    assert IEEE_A not in entry.runtime_data.aqara_devices


async def test_t2_strip_actions_wait_for_converter_reply(
    hass: HomeAssistant,
    mock_config_entry: MockConfigEntry,
    mock_state_manager,
    mock_cct_sequence_manager,
    mock_segment_sequence_manager,
    mock_mqtt_wait,
) -> None:
    """Route the real actions to the T2 and ignore replies to earlier requests."""
    from homeassistant.exceptions import HomeAssistantError
    from custom_components.aqara_advanced_lighting.panel import SupportedEntitiesView

    mock_state_manager.is_effect_active.return_value = False
    mock_state_manager.get_device_state.return_value = None
    mock_state_manager.has_stored_state.return_value = False
    mock_state_manager.async_restore_entity_state = AsyncMock()
    mock_cct_sequence_manager.is_sequence_running.return_value = False
    mock_segment_sequence_manager.is_sequence_running.return_value = False

    entry, subscriptions = await _setup_entry_with_real_backend(
        hass, mock_config_entry, mock_state_manager, mock_cct_sequence_manager,
        mock_segment_sequence_manager, mock_mqtt_wait,
    )
    light = er.async_get(hass).async_get_or_create("light", "mqtt", f"{IEEE_A}_light")
    hass.states.async_set(light.entity_id, "on")
    devices = json.loads(_make_bridge_devices_payload(IEEE_A))
    devices[0].update(model_id="lumi.models.4447_6212", definition={"exposes": [{"property": "t2_strip_control"}]})
    _fire_bridge_devices(subscriptions, json.dumps(devices))
    await hass.async_block_till_done()
    assert entry.runtime_data.entity_to_z2m_map[light.entity_id] == "device_0"

    requests = []
    power_requests = []

    async def turn_on(call):
        power_requests.append(call.data["entity_id"])
        hass.states.async_set(light.entity_id, "on")

    hass.services.async_register("light", "turn_on", turn_on)
    unsubscribe = MagicMock()
    reject_operation = None

    async def subscribe(_hass, topic, handler):
        assert topic == "zigbee2mqtt/device_0"
        subscriptions.append((topic, handler))
        return unsubscribe

    async def publish(_hass, topic, payload):
        assert topic == "zigbee2mqtt/device_0/set"
        request = json.loads(payload)["t2_strip_control"]
        requests.append(request)
        handler = subscriptions[-1][1]
        handler(MagicMock(payload='{"t2_strip_result":{"id":"old","ok":false}}'))
        reply = {"id": request["id"], "ok": request["operation"] != reject_operation, "count": 18}
        if not reply["ok"]:
            reply["error"] = "device rejected the preview"
        handler(MagicMock(payload=json.dumps({"t2_strip_result": reply})))

    async def call(action, **data):
        await hass.services.async_call(
            DOMAIN, action, {"entity_id": light.entity_id, **data}, blocking=True,
        )

    with (
        patch("homeassistant.components.mqtt.async_subscribe", side_effect=subscribe),
        patch("homeassistant.components.mqtt.async_publish", side_effect=publish),
    ):
        response = await SupportedEntitiesView().get(MagicMock(app={"hass": hass}))
        entity = next(
            row for row in json.loads(response.text)["entities"]
            if row["entity_id"] == light.entity_id
        )
        assert entity["device_type"] == "t2_strip"
        assert entity["segment_count"] == 18
        await call("set_dynamic_effect", effect="color_wipe", speed=30, color_1=[255, 0, 0])
        await call("set_segment_pattern", segment_colors=[
            {"segment": "1-9", "color": {"r": 255, "g": 0, "b": 0}},
            {"segment": "10-18", "color": {"r": 0, "g": 0, "b": 255}},
        ])
        await call("stop_effect", restore_state=False)
        hass.states.async_set(light.entity_id, "off")
        await call("set_music_sync", enabled=True, audio_effect="t2_alternating")
        assert power_requests == [light.entity_id]
        await call("set_music_sync", enabled=False)
        reject_operation = "effect"
        with pytest.raises(HomeAssistantError, match="device rejected the preview"):
            await call("set_dynamic_effect", effect="breathing", speed=30, color_1=[255, 0, 0])

    assert [request["operation"] for request in requests] == [
        "count", "effect", "count", "segments", "stop", "music", "music", "effect",
    ]
    assert requests[1]["effect"] == "color_wipe"
    assert [item["segment"] for item in requests[3]["segments"]] == list(range(1, 19))
    assert requests[5]["enabled"] is True
    assert requests[5]["effect"] == "t2_alternating"
    assert requests[6]["enabled"] is False
    assert unsubscribe.call_count == len(requests)
