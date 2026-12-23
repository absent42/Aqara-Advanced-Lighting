"""Zigbee2MQTT backend implementing the DeviceBackend protocol."""

import asyncio
import json
import logging
import re
from typing import TYPE_CHECKING, Any, Callable
from uuid import uuid4

from homeassistant.components import mqtt
from homeassistant.components.light import DOMAIN as LIGHT_DOMAIN
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er, issue_registry as ir
from homeassistant.helpers.event import async_call_later

from .const import (
    DOMAIN,
    MODEL_FRIENDLY_NAMES,
    MODEL_T1M_20_SEGMENT,
    MODEL_T1M_26_SEGMENT,
    MODEL_T1_STRIP,
    MODEL_T2_STRIP,
    MODEL_T2_BULB_E26,
    MODEL_T2_BULB_E27,
    MODEL_T2_BULB_GU10_110V,
    MODEL_T2_BULB_GU10_230V,
    MODEL_T2_CCT_E26,
    MODEL_T2_CCT_E27,
    MODEL_T2_CCT_GU10_110V,
    MODEL_T2_CCT_GU10_230V,
    PAYLOAD_AUDIO,
    PAYLOAD_AUDIO_EFFECT,
    PAYLOAD_AUDIO_SENSITIVITY,
    PAYLOAD_SEGMENT_COLORS,
    T2_STRIP_CONTROL,
    T2_STRIP_MAX_SEGMENTS,
    T2_STRIP_RESULT,
    TOPIC_Z2M_BRIDGE_DEVICES,
)
from .transition_utils import (
    apply_cct_step,
    make_service_apply_callback,
    turn_off_light,
)
from .models import AqaraDevice, DynamicEffect, SegmentColor, Z2MDevice

if TYPE_CHECKING:
    from homeassistant.components.mqtt import ReceiveMessage

    from .entity_controller import EntityController
    from .models import AqaraLightingConfigEntry

_LOGGER = logging.getLogger(__name__)

# Entity mapping retry. Z2M publishes bridge/devices retained, so it can
# arrive before the MQTT integration has registered the lights it describes,
# and Z2M only republishes on a join or leave.
_MAPPING_RETRY_ATTEMPTS = 6
_MAPPING_RETRY_INTERVAL = 5

# Characters unsafe for MQTT topic construction (wildcards, separator, null)
_UNSAFE_TOPIC_NAME = re.compile(r"[/#+\x00]|\.\.")

# Supported Aqara light models
SUPPORTED_MODELS = {
    MODEL_T1M_20_SEGMENT,
    MODEL_T1M_26_SEGMENT,
    MODEL_T1_STRIP,
    MODEL_T2_BULB_E26,
    MODEL_T2_BULB_E27,
    MODEL_T2_BULB_GU10_110V,
    MODEL_T2_BULB_GU10_230V,
    MODEL_T2_CCT_E26,
    MODEL_T2_CCT_E27,
    MODEL_T2_CCT_GU10_110V,
    MODEL_T2_CCT_GU10_230V,
}

class MQTTBackend:
    """Zigbee2MQTT backend implementing the DeviceBackend protocol."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: AqaraLightingConfigEntry,
        entity_controller: EntityController | None = None,
    ) -> None:
        """Initialize the Z2M MQTT backend."""
        self.hass = hass
        self.entry = entry
        self._entity_controller = entity_controller
        self._t2_strip_locks: dict[str, asyncio.Lock] = {}
        self._subscriptions: list[mqtt.SubscriptionState] = []
        self._bridge_check_cancel: Callable[[], None] | None = None
        self._mapping_retry_task: asyncio.Task | None = None

    async def async_setup(self) -> None:
        """Set up MQTT subscriptions."""
        z2m_base_topic = self.entry.runtime_data.z2m_base_topic

        # Subscribe to Z2M bridge devices for device discovery
        bridge_topic = f"{z2m_base_topic}/{TOPIC_Z2M_BRIDGE_DEVICES}"
        _LOGGER.debug("Subscribing to Z2M bridge devices: %s", bridge_topic)

        subscription = await mqtt.async_subscribe(
            self.hass, bridge_topic, self._handle_bridge_devices
        )
        self._subscriptions.append(subscription)

        # Z2M publishes bridge/devices retained, so subscribing above is
        # enough to get the current list; it republishes on every join or
        # leave. There is no bridge/request/devices topic to ask with.

        # Schedule a repair issue if the bridge doesn't respond within 120s
        self._bridge_check_cancel = async_call_later(
            self.hass, 120, self._check_bridge_responsive
        )

    async def async_teardown(self) -> None:
        """Tear down MQTT subscriptions."""
        if self._mapping_retry_task is not None:
            self._mapping_retry_task.cancel()
            self._mapping_retry_task = None
        if self._bridge_check_cancel:
            self._bridge_check_cancel()
            self._bridge_check_cancel = None
        ir.async_delete_issue(self.hass, DOMAIN, "z2m_bridge_not_responding")
        for subscription in self._subscriptions:
            subscription()
        self._subscriptions.clear()

    @callback
    def _check_bridge_responsive(self, _now: Any) -> None:
        """Fire a repair issue if the bridge has not responded after 120s."""
        if not self.entry.runtime_data.devices:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                "z2m_bridge_not_responding",
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key="z2m_bridge_not_responding",
                translation_placeholders={"base_topic": self.entry.runtime_data.z2m_base_topic},
            )
        self._bridge_check_cancel = None

    @callback
    def _handle_bridge_devices(self, msg: ReceiveMessage) -> None:
        """Handle bridge devices message from Z2M."""
        if self._bridge_check_cancel:
            self._bridge_check_cancel()
            self._bridge_check_cancel = None
        ir.async_delete_issue(self.hass, DOMAIN, "z2m_bridge_not_responding")
        try:
            devices = json.loads(msg.payload)
            _LOGGER.debug("Received Z2M devices: %s", len(devices))

            # Track seen IEEE addresses for stale device removal
            seen_ieee: set[str] = set()

            # Update device registry in runtime data
            for device_data in devices:
                # Extract device information
                ieee_address = device_data.get("ieee_address")
                friendly_name = device_data.get("friendly_name")
                model_id = device_data.get("model_id")
                manufacturer = device_data.get("manufacturer")
                # Zigbee SWBuildID, reported by Z2M as software_build_id.
                # Absent for some devices, in which case None is passed
                # through deliberately - see the registration call below.
                sw_version = device_data.get("software_build_id")
                if sw_version is not None and not isinstance(sw_version, str):
                    # Straight out of Z2M's JSON, so the type is whatever the
                    # bulb reported. HA deprecates non-string device registry
                    # values and stops coercing them in 2026.12.
                    sw_version = str(sw_version)

                if not all([ieee_address, friendly_name, model_id]):
                    continue

                # Track every device Z2M reports (before filters) so that
                # devices with unsafe names or unsupported models are not
                # phantom-removed from the registry.
                seen_ieee.add(ieee_address)

                # Reject friendly names with MQTT-unsafe characters
                if _UNSAFE_TOPIC_NAME.search(friendly_name):
                    _LOGGER.warning(
                        "Skipping device %s: friendly name %r contains"
                        " characters unsafe for MQTT topics",
                        ieee_address,
                        friendly_name,
                    )
                    continue

                # Only store supported Aqara light models
                if model_id == MODEL_T2_STRIP:
                    exposes = (device_data.get("definition") or {}).get("exposes") or []
                    if not any(expose.get("property") == T2_STRIP_CONTROL for expose in exposes):
                        seen_ieee.discard(ieee_address)
                        continue
                elif model_id not in SUPPORTED_MODELS:
                    _LOGGER.debug(
                        "Skipping unsupported device %s (model: %s)",
                        friendly_name,
                        model_id,
                    )
                    continue

                # Create Z2M device object
                z2m_device = Z2MDevice(
                    ieee_address=ieee_address,
                    friendly_name=friendly_name,
                    model_id=model_id,
                    manufacturer=manufacturer or "Unknown",
                )

                # Store in runtime data (keyed by IEEE and by friendly name)
                self.entry.runtime_data.devices[ieee_address] = z2m_device
                self.entry.runtime_data.devices_by_name[friendly_name] = z2m_device

                # Also populate the backend-agnostic aqara_devices dict
                self.entry.runtime_data.aqara_devices[ieee_address] = AqaraDevice(
                    identifier=ieee_address,
                    name=friendly_name,
                    model_id=model_id,
                    manufacturer=manufacturer or "Aqara",
                    backend_type="z2m",
                )

                _LOGGER.debug(
                    "Stored supported Aqara device %s (model: %s)",
                    friendly_name,
                    model_id,
                )

                z2m_base_topic = self.entry.runtime_data.z2m_base_topic
                mqtt_identifier = ("mqtt", f"{z2m_base_topic}_{ieee_address}")
                our_identifier = (DOMAIN, ieee_address)
                device_registry = dr.async_get(self.hass)

                # HA 2026.8+: we cannot share the MQTT integration's
                # device, so register our own. Both identifiers matter:
                #
                # our_identifier - device triggers and conditions resolve
                #   devices by it. For users upgrading across 2026.8 the
                #   previously merged device is split into one device per
                #   config entry, and the first re-registration by the
                #   owning integration REPLACES the identifiers copied
                #   from the pre-migration composite with whatever is
                #   passed here, so omitting it would drop it.
                # mqtt_identifier - the frontend "Linked Devices" element
                #   lists devices sharing an identifier or connection, so
                #   keeping it cross-links our device with the MQTT
                #   light's device page. Safe to hold alongside the MQTT
                #   integration's own copy: identifiers are unique per
                #   config entry, not globally.
                # sw_version/hw_version are passed explicitly, including
                # when None. A device split from a pre-migration composite
                # is a copy of it, so it inherits the MQTT device's
                # firmware strings; identifier reconciliation does not
                # touch them. Passing them here replaces the inherited
                # values with ours, or clears them when we have none.
                device = device_registry.async_get_or_create(
                    config_entry_id=self.entry.entry_id,
                    identifiers={our_identifier, mqtt_identifier},
                    name=friendly_name,
                    manufacturer=manufacturer or "Aqara",
                    model=MODEL_FRIENDLY_NAMES.get(model_id, model_id),
                    model_id=model_id,
                    sw_version=sw_version,
                    hw_version=None,
                    via_device_id=self._mqtt_via_device_id(
                        device_registry, mqtt_identifier
                    ),
                )
                _LOGGER.debug(
                    "Registered device for %s (%s)",
                    friendly_name,
                    device.id,
                )

            # Remove devices that are no longer in the Z2M device list
            self._remove_stale_devices(seen_ieee)

            # Update entity to Z2M mapping
            self._update_entity_mapping()

            # Z2M only republishes bridge/devices on a join or leave, so a
            # mapping that found nothing needs a retry of its own.
            if not self.entry.runtime_data.entity_mapping_ready:
                self._schedule_mapping_retry()

        except (json.JSONDecodeError, KeyError) as ex:
            _LOGGER.error("Failed to parse bridge devices message: %s", ex)

    def _schedule_mapping_retry(self) -> None:
        """Start the mapping retry unless one is already running."""
        if self._mapping_retry_task is not None and not self._mapping_retry_task.done():
            return
        # Background: this must not hold up config entry setup, and the
        # retry can outlive the bridge/devices message that started it.
        self._mapping_retry_task = self.hass.async_create_background_task(
            self._async_retry_entity_mapping(),
            "aqara_advanced_lighting_entity_mapping_retry",
        )

    async def _async_retry_entity_mapping(self) -> None:
        """Retry entity mapping until the MQTT lights show up.

        Z2M's retained bridge/devices message can arrive before the MQTT
        integration has registered the lights it describes, leaving nothing
        to map. Z2M republishes only on a join or leave, so without this the
        mapping would stay empty until then or until a restart.

        Each pass also backfills via device links, which are set during
        registration and so miss the same window.
        """
        for attempt in range(1, _MAPPING_RETRY_ATTEMPTS + 1):
            await asyncio.sleep(_MAPPING_RETRY_INTERVAL)
            self._backfill_via_device_links()
            self._update_entity_mapping()
            if self.entry.runtime_data.entity_mapping_ready:
                _LOGGER.info("Entity mapping succeeded on retry %d", attempt)
                return

        _LOGGER.warning(
            "Entity mapping found no light entities after %d retries "
            "(%d devices discovered). The Zigbee2MQTT lights may not be "
            "exposed to Home Assistant yet -- try reloading the integration",
            _MAPPING_RETRY_ATTEMPTS,
            len(self.entry.runtime_data.devices),
        )
        # Release the frontend's loading state rather than wait forever
        self.entry.runtime_data.entity_mapping_ready = True

    def _backfill_via_device_links(self) -> None:
        """Link our devices to MQTT light devices registered since setup.

        The via link is set when we register a device, which can run before
        MQTT discovery has created the light's device. Nothing re-registers
        our devices until Z2M republishes bridge/devices, so it is filled in
        here instead.
        """
        device_registry = dr.async_get(self.hass)
        z2m_base_topic = self.entry.runtime_data.z2m_base_topic

        for device in list(
            dr.async_entries_for_config_entry(device_registry, self.entry.entry_id)
        ):
            if device.via_device_id is not None:
                continue
            for identifier_domain, identifier_value in device.identifiers:
                if identifier_domain != DOMAIN:
                    continue
                via_device_id = self._mqtt_via_device_id(
                    device_registry,
                    ("mqtt", f"{z2m_base_topic}_{identifier_value}"),
                )
                if via_device_id is not None:
                    device_registry.async_update_device(
                        device.id, via_device_id=via_device_id
                    )
                break

    def _mqtt_via_device_id(
        self, device_registry: dr.DeviceRegistry, mqtt_identifier: tuple[str, str]
    ) -> str | None:
        """Return the device id of the MQTT light we shadow, if it is known.

        Since 2026.8 our device is a card of its own rather than part of the
        light's. Naming the MQTT device as our via device gives our card a
        "Connected via" link back to the light.

        None when MQTT is not set up or has not discovered the light yet:
        async_get_or_create raises DeviceInfoError for a via_device_id that is
        not a registered device, so the link cannot be guessed. Passing None
        also clears a link whose device has gone. Z2M republishes
        bridge/devices whenever a device changes, so a link missed on the
        first message is set on a later one, or on the next restart.
        """
        for entry_id in self._mqtt_config_entry_ids():
            mqtt_device = device_registry.async_get_device_by_identifier(
                mqtt_identifier, entry_id
            )
            if mqtt_device is not None:
                return mqtt_device.id
        return None

    def _mqtt_config_entry_ids(self) -> list[str]:
        """Return the ids of MQTT's usable config entries, loaded ones first.

        Device identifiers are unique per config entry, so a lookup must name
        the entry that owns the device. async_entries() also lists ignored and
        disabled entries, and a dismissed broker discovery leaves an ignored
        one that was created before, and so sorts ahead of, the real entry.
        """
        entries = self.hass.config_entries.async_entries(
            "mqtt", include_ignore=False, include_disabled=False
        )
        entries.sort(key=lambda entry: entry.state is not ConfigEntryState.LOADED)
        return [entry.entry_id for entry in entries]

    def _remove_stale_devices(self, seen_ieee: set[str]) -> None:
        """Remove devices that are no longer in the Z2M device list."""
        device_reg = dr.async_get(self.hass)
        for device in list(dr.async_entries_for_config_entry(device_reg, self.entry.entry_id)):
            for identifier_domain, identifier_value in device.identifiers:
                if identifier_domain == DOMAIN:
                    if identifier_value not in seen_ieee:
                        # The device is ours alone, so drop it.
                        device_reg.async_remove_device(device.id)
                        # Clean up runtime data
                        device_info = self.entry.runtime_data.devices.pop(identifier_value, None)
                        if device_info:
                            self.entry.runtime_data.devices_by_name.pop(device_info.friendly_name, None)
                            self._t2_strip_locks.pop(
                                f"{self._get_base_topic()}/{device_info.friendly_name}", None
                            )
                        self.entry.runtime_data.aqara_devices.pop(identifier_value, None)
                    break

    def _update_entity_mapping(self) -> None:
        """Update mapping between HA entity IDs and Z2M friendly names.

        Uses multiple strategies to find entity-to-device mappings:
        1. IEEE address in entity unique_id
        2. Device registry connections (MAC/IEEE)
        3. Device name matching Z2M friendly name
        4. Entity ID pattern matching friendly name
        """
        from homeassistant.helpers.device_registry import (
            CONNECTION_NETWORK_MAC,
            format_mac,
        )

        ent_reg = er.async_get(self.hass)
        dev_reg = dr.async_get(self.hass)
        runtime_data = self.entry.runtime_data

        # Clear existing mappings
        runtime_data.entity_to_z2m_map.clear()
        runtime_data.entity_mapping_methods.clear()

        # Build lookup tables for alternative matching strategies
        ieee_to_device = runtime_data.devices.copy()

        # Create MAC-based lookup (IEEE address formatted as MAC)
        mac_to_device: dict[str, Z2MDevice] = {}
        for ieee_address, z2m_device in ieee_to_device.items():
            mac = ieee_address.replace("0x", "").lower()
            if len(mac) == 16:
                # Format as MAC and also store without colons
                formatted_mac = ":".join(mac[i : i + 2] for i in range(0, len(mac), 2))
                mac_to_device[format_mac(formatted_mac)] = z2m_device
                mac_to_device[mac] = z2m_device  # Also store raw format

        # Create friendly name lookup (normalized)
        friendly_name_to_device: dict[str, Z2MDevice] = {}
        for z2m_device in ieee_to_device.values():
            # Normalize: lowercase, replace spaces with underscores
            normalized = z2m_device.friendly_name.lower().replace(" ", "_")
            friendly_name_to_device[normalized] = z2m_device
            # Also store original for exact matching
            friendly_name_to_device[z2m_device.friendly_name.lower()] = z2m_device

        # Log available Z2M devices for debugging
        _LOGGER.info(
            "Starting entity mapping with %d Z2M devices: %s",
            len(ieee_to_device),
            [d.friendly_name for d in ieee_to_device.values()],
        )

        # Log all light entities in HA for debugging
        all_light_entities = [
            (e.entity_id, e.unique_id, e.device_id)
            for e in ent_reg.entities.values()
            if e.domain == LIGHT_DOMAIN
        ]
        _LOGGER.debug(
            "All light entities in HA: %s",
            all_light_entities,
        )

        # Iterate through all light entities
        mapped_count = 0
        for entity_entry in ent_reg.entities.values():
            if entity_entry.domain != LIGHT_DOMAIN:
                continue

            matched_device: Z2MDevice | None = None
            match_method: str = ""

            # Strategy 1: IEEE address in unique_id
            if entity_entry.unique_id:
                for ieee_address, z2m_device in ieee_to_device.items():
                    if ieee_address in entity_entry.unique_id:
                        matched_device = z2m_device
                        match_method = "unique_id"
                        break

            # Strategy 2: Device registry connections (MAC/IEEE)
            if matched_device is None and entity_entry.device_id:
                device = dev_reg.async_get(entity_entry.device_id)
                if device and device.connections:
                    for conn_type, conn_value in device.connections:
                        if conn_type == CONNECTION_NETWORK_MAC:
                            normalized_mac = format_mac(conn_value)
                            if normalized_mac in mac_to_device:
                                matched_device = mac_to_device[normalized_mac]
                                match_method = "device_connection"
                                break

            # Strategy 3: Device name matching Z2M friendly name
            if matched_device is None and entity_entry.device_id:
                device = dev_reg.async_get(entity_entry.device_id)
                if device and device.name:
                    normalized_name = device.name.lower().replace(" ", "_")
                    if normalized_name in friendly_name_to_device:
                        matched_device = friendly_name_to_device[normalized_name]
                        match_method = "device_name"
                    elif device.name.lower() in friendly_name_to_device:
                        matched_device = friendly_name_to_device[device.name.lower()]
                        match_method = "device_name"

            # Strategy 4: Entity ID pattern matching friendly name
            # Only use this fallback for entities from MQTT platform (Z2M integration)
            if matched_device is None:
                # Check if entity is from MQTT platform (typical for Z2M)
                is_mqtt_entity = entity_entry.platform == "mqtt"

                if is_mqtt_entity:
                    # Extract name part from entity_id (e.g., "light.living_room" -> "living_room")
                    entity_name = entity_entry.entity_id.split(".", 1)[-1]
                    if entity_name in friendly_name_to_device:
                        matched_device = friendly_name_to_device[entity_name]
                        match_method = "entity_id"
                        _LOGGER.debug(
                            "Strategy 4 match for %s (mqtt platform entity)",
                            entity_entry.entity_id,
                        )
                else:
                    # Log why Strategy 4 was skipped for non-MQTT entities
                    entity_name = entity_entry.entity_id.split(".", 1)[-1]
                    if entity_name in friendly_name_to_device:
                        _LOGGER.debug(
                            "Skipping Strategy 4 match for %s: entity platform is '%s' not 'mqtt'",
                            entity_entry.entity_id,
                            entity_entry.platform,
                        )

            # If we found a match, update the mapping
            if matched_device is not None:
                runtime_data.entity_to_z2m_map[entity_entry.entity_id] = (
                    matched_device.friendly_name
                )
                # Store the mapping method for diagnostics
                runtime_data.entity_mapping_methods[entity_entry.entity_id] = (
                    match_method
                )
                # Also update the global entity routing map for fast instance lookup
                # Must access the actual dict in hass.data, not a copy
                if (
                    DOMAIN in self.hass.data
                    and "entity_routing" in self.hass.data[DOMAIN]
                ):
                    self.hass.data[DOMAIN]["entity_routing"][entity_entry.entity_id] = (
                        self.entry.entry_id
                    )
                mapped_count += 1
                _LOGGER.debug(
                    "Mapped entity %s to Z2M device %s (via %s)",
                    entity_entry.entity_id,
                    matched_device.friendly_name,
                    match_method,
                )
            else:
                # Log unmapped entities for debugging
                _LOGGER.debug(
                    "Could not map light entity %s (unique_id: %s)",
                    entity_entry.entity_id,
                    entity_entry.unique_id,
                )

        _LOGGER.info(
            "Entity mapping complete: mapped %d entities to Z2M devices",
            mapped_count,
        )

        # Log which Z2M devices got mapped and which didn't
        mapped_z2m_names = set(runtime_data.entity_to_z2m_map.values())
        all_z2m_names = set(d.friendly_name for d in ieee_to_device.values())
        unmapped_z2m_devices = all_z2m_names - mapped_z2m_names
        if unmapped_z2m_devices:
            _LOGGER.warning(
                "Z2M devices without matching HA entities: %s",
                list(unmapped_z2m_devices),
            )
        _LOGGER.info(
            "entity_to_z2m_map contents: %s",
            dict(runtime_data.entity_to_z2m_map),
        )

        # Only mark ready once entities are actually mapped, or there is
        # nothing to map. Reporting ready with a device list we could not
        # match leaves the panel claiming setup is complete while no light
        # is usable.
        runtime_data.entity_mapping_ready = bool(
            mapped_count > 0 or not runtime_data.devices
        )

    def get_z2m_friendly_name(self, entity_id: str) -> str | None:
        """Get Z2M friendly name for a Home Assistant entity ID."""
        return self.entry.runtime_data.entity_to_z2m_map.get(entity_id)

    def is_entity_supported(self, entity_id: str) -> tuple[bool, str]:
        """Check if entity is a supported Aqara device.

        Args:
            entity_id: The Home Assistant entity ID

        Returns:
            Tuple of (is_supported, reason_if_not_supported)
        """
        # Check if entity is mapped to Z2M device
        z2m_name = self.get_z2m_friendly_name(entity_id)
        if not z2m_name:
            return False, "not_mapped_to_z2m"

        # Find the device by friendly name
        device = self.entry.runtime_data.devices_by_name.get(z2m_name)
        if not device:
            return False, "z2m_device_not_found"

        # Check if device model is supported
        if device.model_id not in SUPPORTED_MODELS and device.model_id != MODEL_T2_STRIP:
            return False, f"unsupported_model_{device.model_id}"

        return True, ""

    def _get_base_topic(self, z2m_base_topic: str | None = None) -> str:
        """Get the Z2M base topic, using override if provided.

        Args:
            z2m_base_topic: Optional custom Z2M base topic override

        Returns:
            The Z2M base topic to use
        """
        return (
            z2m_base_topic if z2m_base_topic else self.entry.runtime_data.z2m_base_topic
        )

    def _is_t2_strip(self, friendly_name: str) -> bool:
        """Return whether a mapped MQTT device uses T2 strip controls."""
        device = self.entry.runtime_data.devices_by_name.get(friendly_name)
        return device is not None and device.model_id == MODEL_T2_STRIP

    async def _async_t2_strip_command(
        self, topic: str, operation: str, **data: Any
    ) -> dict[str, Any]:
        """Wait for the converter to report the device result for this request."""
        request_id = uuid4().hex
        result: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()

        @callback
        def receive(message: ReceiveMessage) -> None:
            try:
                payload = json.loads(message.payload)
            except (ValueError, TypeError):
                return
            reply = payload.get(T2_STRIP_RESULT) if isinstance(payload, dict) else None
            if isinstance(reply, dict) and reply.get("id") == request_id and not result.done():
                result.set_result(reply)

        lock = self._t2_strip_locks.setdefault(topic, asyncio.Lock())
        async with lock:
            unsubscribe = await mqtt.async_subscribe(self.hass, topic, receive)
            try:
                await mqtt.async_publish(
                    self.hass, f"{topic}/set",
                    json.dumps({T2_STRIP_CONTROL: {"id": request_id, "operation": operation, **data}}),
                )
                async with asyncio.timeout(20):
                    reply = await result
            except TimeoutError as ex:
                raise HomeAssistantError(
                    translation_domain=DOMAIN,
                    translation_key="t2_strip_timeout",
                ) from ex
            finally:
                unsubscribe()

        if reply.get("ok") is not True:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="t2_strip_command_failed",
                translation_placeholders={"error": str(reply.get("error") or "Unknown error")},
            )
        return reply

    async def async_get_t2_strip_segment_count(self, entity_id: str) -> int:
        """Read the installed segment mask through the T2 strip converter."""
        name = self.get_z2m_friendly_name(entity_id)
        if name is None or not self._is_t2_strip(name):
            return 0
        result = await self._async_t2_strip_command(f"{self._get_base_topic()}/{name}", "count")
        count = result.get("count")
        if type(count) is not int or not 1 <= count <= T2_STRIP_MAX_SEGMENTS:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="t2_strip_segment_count")
        return count

    async def async_publish_dynamic_effect(
        self,
        z2m_friendly_name: str,
        effect: DynamicEffect,
        z2m_base_topic: str | None = None,
    ) -> None:
        """Publish dynamic effect to Z2M device.

        Payload key order is device-dependent (T2 requires speed before
        colors, T1M/T1 Strip benefit from colors before speed).

        Note: Brightness should be set using Home Assistant light.turn_on service,
        not via MQTT, as Z2M converters don't accept brightness with effect commands.

        Args:
            z2m_friendly_name: The Z2M device friendly name
            effect: The dynamic effect to publish
            z2m_base_topic: Optional custom Z2M base topic override
        """
        base_topic = self._get_base_topic(z2m_base_topic)
        topic = f"{base_topic}/{z2m_friendly_name}/set"

        if self._is_t2_strip(z2m_friendly_name):
            await self._async_t2_strip_command(
                f"{base_topic}/{z2m_friendly_name}", "effect",
                effect=effect.effect.value, speed=effect.effect_speed,
                colors=[color.to_dict() for color in effect.effect_colors],
            )
            return

        # Look up device model for payload ordering
        device = self.entry.runtime_data.devices_by_name.get(z2m_friendly_name)
        device_model = device.model_id if device else None
        payload = effect.to_mqtt_payload(device_model)

        _LOGGER.debug("Publishing dynamic effect to %s: %s", z2m_friendly_name, payload)

        # Send effect command
        await mqtt.async_publish(self.hass, topic, json.dumps(payload))

    async def async_write_effect_speed(
        self,
        entity_id: str,
        speed: int,
    ) -> None:
        """Write effect_speed independently without restarting the effect.

        Publishes only {"effect_speed": <value>} — no effect type or colors.
        Safe for T1M and T1 Strip (live adjustment, no restart).
        NOT safe for T2 (restarts effect and wipes colors).

        Args:
            entity_id: The HA entity ID (resolved to Z2M friendly name internally)
            speed: Speed value 1-100
        """
        speed = max(1, min(100, speed))
        device = self.get_device_for_entity(entity_id)
        if not device:
            _LOGGER.warning("No device for entity %s, cannot write speed", entity_id)
            return
        base_topic = self._get_base_topic()
        topic = f"{base_topic}/{device.name}/set"
        payload = json.dumps({"effect_speed": speed})
        await mqtt.async_publish(self.hass, topic, payload)

    async def async_publish_segment_pattern(
        self,
        z2m_friendly_name: str,
        segment_colors: list[SegmentColor],
        z2m_base_topic: str | None = None,
    ) -> None:
        """Publish segment pattern to Z2M device.

        Note: Brightness should be set using Home Assistant light.turn_on service,
        not via MQTT. For T1 Strip, brightness is embedded in segment_colors.

        Args:
            z2m_friendly_name: The Z2M device friendly name
            segment_colors: List of segment colors to set
            z2m_base_topic: Optional custom Z2M base topic override
        """
        base_topic = self._get_base_topic(z2m_base_topic)
        topic = f"{base_topic}/{z2m_friendly_name}/set"

        if self._is_t2_strip(z2m_friendly_name):
            await self._async_t2_strip_command(
                f"{base_topic}/{z2m_friendly_name}", "segments",
                segments=[color.to_dict() for color in segment_colors],
            )
            return

        # Build segment_colors payload
        payload = {
            PAYLOAD_SEGMENT_COLORS: [sc.to_dict() for sc in segment_colors],
        }

        _LOGGER.debug(
            "Publishing segment pattern to %s: %s", z2m_friendly_name, payload
        )

        # Send segment pattern command
        await mqtt.async_publish(self.hass, topic, json.dumps(payload))

    async def async_turn_off_effect(
        self,
        z2m_friendly_name: str,
        z2m_base_topic: str | None = None,
    ) -> None:
        """Turn off effect on Z2M device.

        For Aqara RGB lights, effects are stopped by sending a solid RGB color
        to override the dynamic effect. We send a neutral warm white RGB color.

        Args:
            z2m_friendly_name: The Z2M device friendly name
            z2m_base_topic: Optional custom Z2M base topic override
        """
        base_topic = self._get_base_topic(z2m_base_topic)
        topic = f"{base_topic}/{z2m_friendly_name}/set"

        if self._is_t2_strip(z2m_friendly_name):
            await self._async_t2_strip_command(f"{base_topic}/{z2m_friendly_name}", "stop")
            return

        # Send a neutral warm white RGB color to override the effect
        # This stops the dynamic effect and puts the light in solid color mode
        # Using warm white (255, 200, 150) as a neutral default
        payload = {"color": {"r": 255, "g": 200, "b": 150}}

        _LOGGER.debug(
            "Stopping effect on %s by setting solid RGB color", z2m_friendly_name
        )

        await mqtt.async_publish(self.hass, topic, json.dumps(payload))

    async def async_publish_batch_effects(
        self,
        entities_effects: list[tuple[str, DynamicEffect]],
        z2m_base_topic: str | None = None,
    ) -> None:
        """Publish dynamic effects to multiple devices in parallel.

        Args:
            entities_effects: List of (z2m_friendly_name, effect) tuples
            z2m_base_topic: Optional custom Z2M base topic override
        """
        _LOGGER.debug(
            "Publishing effects to %d devices in parallel", len(entities_effects)
        )

        tasks = [
            self.async_publish_dynamic_effect(z2m_name, effect, z2m_base_topic)
            for z2m_name, effect in entities_effects
        ]

        await asyncio.gather(*tasks, return_exceptions=True)

    async def async_publish_batch_segments(
        self,
        entities_segments: list[tuple[str, list[SegmentColor]]],
        z2m_base_topic: str | None = None,
    ) -> None:
        """Publish segment patterns to multiple devices in parallel.

        Args:
            entities_segments: List of (z2m_friendly_name, segment_colors) tuples
            z2m_base_topic: Optional custom Z2M base topic override
        """
        _LOGGER.debug(
            "Publishing segment patterns to %d devices in parallel",
            len(entities_segments),
        )

        tasks = [
            self.async_publish_segment_pattern(z2m_name, segments, z2m_base_topic)
            for z2m_name, segments in entities_segments
        ]

        await asyncio.gather(*tasks, return_exceptions=True)

    async def async_publish_cct_step(
        self,
        entity_id: str,
        color_temp_kelvin: int,
        brightness: int,
        transition: float,
        stop_event: asyncio.Event | None = None,
        z2m_base_topic: str | None = None,  # noqa: ARG002 - kept for API compatibility
    ) -> bool:
        """Apply CCT step using the shared transition algorithm."""
        callback = make_service_apply_callback(self.hass, self._entity_controller)
        return await apply_cct_step(
            self.hass,
            self,
            entity_id,
            color_temp_kelvin,
            brightness,
            transition,
            callback,
            stop_event,
        )

    async def async_set_t2_transition_curve(
        self,
        z2m_friendly_name: str,
        curvature: float = 2.5,
        z2m_base_topic: str | None = None,
    ) -> None:
        """Set transition curve curvature for T2 bulbs.

        T2 bulbs support hardware easing curves for natural-feeling transitions.
        Curvature values: 0.2-1 (fast to slow), 1 (uniform), 1-6 (slow to fast)
        For natural ease-in-out, use 2-3 range.

        Args:
            z2m_friendly_name: Z2M friendly name for the T2 device
            curvature: Transition curve curvature (0.2-6, default 2.5 for natural easing)
            z2m_base_topic: Optional custom Z2M base topic override
        """
        base_topic = self._get_base_topic(z2m_base_topic)
        topic = f"{base_topic}/{z2m_friendly_name}/set"
        payload = {"transition_curve_curvature": curvature}

        _LOGGER.debug(
            "Setting T2 transition curve curvature for %s: %.1f",
            z2m_friendly_name,
            curvature,
        )

        await mqtt.async_publish(self.hass, topic, json.dumps(payload))

    async def async_turn_off_light(self, entity_id: str) -> None:
        """Turn off light using HA light service."""
        await turn_off_light(self.hass, entity_id, self._entity_controller)

    # --- DeviceBackend protocol methods ---
    # These methods accept entity_id and resolve Z2M names internally,
    # matching the DeviceBackend protocol interface.

    async def async_shutdown(self) -> None:
        """Shut down the backend and clean up resources."""
        await self.async_teardown()

    @property
    def entity_mapping_ready(self) -> bool:
        """Whether entity-to-device mapping has completed."""
        return self.entry.runtime_data.entity_mapping_ready

    def get_device_for_entity(self, entity_id: str) -> AqaraDevice | None:
        """Get the Aqara device for a Home Assistant entity.

        Args:
            entity_id: The Home Assistant entity ID

        Returns:
            AqaraDevice if found, None otherwise
        """
        z2m_name = self.get_z2m_friendly_name(entity_id)
        if not z2m_name:
            return None

        z2m_device = self.entry.runtime_data.devices_by_name.get(z2m_name)
        if not z2m_device:
            return None

        return self.entry.runtime_data.aqara_devices.get(z2m_device.ieee_address)

    def get_all_devices(self) -> dict[str, AqaraDevice]:
        """Get all discovered Aqara devices.

        Returns:
            Dictionary of identifier -> AqaraDevice
        """
        return dict(self.entry.runtime_data.aqara_devices)

    async def async_send_effect(
        self,
        entity_id: str,
        effect: DynamicEffect,
    ) -> None:
        """Send a dynamic effect to a device via the protocol interface.

        Resolves entity_id to Z2M friendly name internally.

        Args:
            entity_id: The Home Assistant entity ID
            effect: The dynamic effect to apply
        """
        z2m_name = self.get_z2m_friendly_name(entity_id)
        if not z2m_name:
            _LOGGER.warning("Cannot send effect: entity %s not mapped", entity_id)
            return
        await self.async_publish_dynamic_effect(z2m_name, effect)

    async def async_send_batch_effects(
        self,
        entity_effects: list[tuple[str, DynamicEffect]],
    ) -> None:
        """Send dynamic effects to multiple devices via the protocol interface.

        Resolves entity_ids to Z2M friendly names internally.

        Args:
            entity_effects: List of (entity_id, effect) tuples
        """
        z2m_effects: list[tuple[str, DynamicEffect]] = []
        for entity_id, effect in entity_effects:
            z2m_name = self.get_z2m_friendly_name(entity_id)
            if z2m_name:
                z2m_effects.append((z2m_name, effect))
            else:
                _LOGGER.warning("Skipping effect for unmapped entity %s", entity_id)
        if z2m_effects:
            await self.async_publish_batch_effects(z2m_effects)

    async def async_stop_effect(self, entity_id: str) -> None:
        """Stop the active effect on a device via the protocol interface.

        Args:
            entity_id: The Home Assistant entity ID
        """
        z2m_name = self.get_z2m_friendly_name(entity_id)
        if not z2m_name:
            _LOGGER.warning("Cannot stop effect: entity %s not mapped", entity_id)
            return
        await self.async_turn_off_effect(z2m_name)

    async def async_send_segment_pattern(
        self,
        entity_id: str,
        segments: list[SegmentColor],
    ) -> None:
        """Send a segment color pattern via the protocol interface.

        Resolves entity_id to Z2M friendly name internally.

        Args:
            entity_id: The Home Assistant entity ID
            segments: List of segment color assignments
        """
        z2m_name = self.get_z2m_friendly_name(entity_id)
        if not z2m_name:
            _LOGGER.warning("Cannot send segments: entity %s not mapped", entity_id)
            return
        await self.async_publish_segment_pattern(z2m_name, segments)

    async def async_send_batch_segments(
        self,
        entity_segments: list[tuple[str, list[SegmentColor]]],
    ) -> None:
        """Send segment patterns to multiple devices via the protocol interface.

        Resolves entity_ids to Z2M friendly names internally.

        Args:
            entity_segments: List of (entity_id, segment_colors) tuples
        """
        z2m_segments: list[tuple[str, list[SegmentColor]]] = []
        for entity_id, segs in entity_segments:
            z2m_name = self.get_z2m_friendly_name(entity_id)
            if z2m_name:
                z2m_segments.append((z2m_name, segs))
            else:
                _LOGGER.warning("Skipping segments for unmapped entity %s", entity_id)
        if z2m_segments:
            await self.async_publish_batch_segments(z2m_segments)

    async def async_publish_music_sync(
        self,
        z2m_friendly_name: str,
        enabled: bool,
        sensitivity: str,
        effect: str,
        z2m_base_topic: str | None = None,
    ) -> None:
        """Publish music sync configuration to Z2M device.

        Args:
            z2m_friendly_name: The Z2M device friendly name
            enabled: Whether to enable or disable audio mode
            sensitivity: Audio sensitivity ("low" or "high")
            effect: Audio effect ("random", "blink", "rainbow", "wave")
            z2m_base_topic: Optional custom Z2M base topic override
        """
        base_topic = self._get_base_topic(z2m_base_topic)
        topic = f"{base_topic}/{z2m_friendly_name}/set"

        if self._is_t2_strip(z2m_friendly_name):
            await self._async_t2_strip_command(
                f"{base_topic}/{z2m_friendly_name}", "music", enabled=enabled, effect=effect,
            )
            return

        payload: dict[str, str] = {
            PAYLOAD_AUDIO: "ON" if enabled else "OFF",
        }
        if enabled:
            payload[PAYLOAD_AUDIO_SENSITIVITY] = sensitivity
            payload[PAYLOAD_AUDIO_EFFECT] = effect

        _LOGGER.debug("Publishing music sync to %s: %s", z2m_friendly_name, payload)

        await mqtt.async_publish(self.hass, topic, json.dumps(payload))

    async def async_send_music_sync(
        self,
        entity_id: str,
        enabled: bool,
        sensitivity: str,
        effect: str,
    ) -> None:
        """Send music sync configuration via the protocol interface.

        Args:
            entity_id: The Home Assistant entity ID
            enabled: Whether to enable or disable audio mode
            sensitivity: Audio sensitivity ("low" or "high")
            effect: Audio effect ("random", "blink", "rainbow", "wave")
        """
        z2m_name = self.get_z2m_friendly_name(entity_id)
        if not z2m_name:
            _LOGGER.warning("Cannot send music sync: entity %s not mapped", entity_id)
            return
        await self.async_publish_music_sync(z2m_name, enabled, sensitivity, effect)

    async def async_stop_music_sync(self, entity_id: str) -> None:
        """Stop music sync on a device via the protocol interface.

        Args:
            entity_id: The Home Assistant entity ID
        """
        z2m_name = self.get_z2m_friendly_name(entity_id)
        if not z2m_name:
            _LOGGER.warning("Cannot stop music sync: entity %s not mapped", entity_id)
            return
        await self.async_publish_music_sync(
            z2m_name, enabled=False, sensitivity="low", effect="random"
        )
