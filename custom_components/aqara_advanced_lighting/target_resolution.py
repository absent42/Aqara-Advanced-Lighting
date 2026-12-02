"""Target validation and resolution for the panel and card APIs."""

from dataclasses import dataclass, field
from typing import Any

import voluptuous as vol

from homeassistant.const import (
    ATTR_AREA_ID,
    ATTR_DEVICE_ID,
    ATTR_ENTITY_ID,
    ATTR_FLOOR_ID,
    ATTR_LABEL_ID,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv, entity_registry as er

from .services._helpers import EXCLUDE_SUPPORTED, _has_target, _resolve_target
from .services._schemas import TARGET_FIELDS

_TARGET_SCHEMA = vol.Schema(TARGET_FIELDS)

# Matches the legacy favorites entities limit
MAX_TARGET_IDS = 250

# [str], not [cv.string]: cv.string coerces 5 to "5"; core's TARGET_FIELDS uses str
_ID_LIST = vol.All(cv.ensure_list, [str])
_TARGET_ID_FIELDS = {
    vol.Optional(ATTR_ENTITY_ID): cv.entity_ids,
    vol.Optional(ATTR_DEVICE_ID): _ID_LIST,
    vol.Optional(ATTR_AREA_ID): _ID_LIST,
    vol.Optional(ATTR_FLOOR_ID): _ID_LIST,
    vol.Optional(ATTR_LABEL_ID): _ID_LIST,
}
# Accepts exclude on every core so a target saved on 2026.11+ survives a downgrade.
_PREFS_TARGET_SCHEMA = vol.Schema(
    {**_TARGET_ID_FIELDS, vol.Optional("exclude"): vol.Schema(_TARGET_ID_FIELDS)}
)


class TargetValidationError(Exception):
    """A target failed validation. code is exclude_unsupported or invalid_target."""

    def __init__(self, code: str, message: str = "") -> None:
        super().__init__(message or code)
        self.code = code
        self.message = message


def _check_id_counts(target: dict[str, Any]) -> None:
    """Raise invalid_target if any ID list, including in exclude, is over the cap."""
    for key, value in target.items():
        if key == "exclude" and isinstance(value, dict):
            _check_id_counts(value)
        elif isinstance(value, list) and len(value) > MAX_TARGET_IDS:
            raise TargetValidationError(
                "invalid_target", f"{key} exceeds {MAX_TARGET_IDS} items"
            )


@dataclass
class DisplayResolution:
    """Lights a target reaches now, and the IDs it names that no longer exist."""

    entity_ids: list[str] = field(default_factory=list)
    missing: dict[str, list[str]] = field(default_factory=dict)


def has_any_target(target: dict[str, Any]) -> bool:
    """Return whether the target names an entity, device, area, floor or label."""
    return _has_target(target)


def validate_target(raw: Any, *, require_target: bool = False) -> dict[str, Any]:
    """Validate a target for resolution or for storing on a favorite."""
    if not isinstance(raw, dict):
        raise TargetValidationError("invalid_target", "target must be an object")
    if "exclude" in raw and not EXCLUDE_SUPPORTED:
        raise TargetValidationError(
            "exclude_unsupported", "Exclude requires Home Assistant 2026.11 or later"
        )
    try:
        target: dict[str, Any] = _TARGET_SCHEMA(raw)
    except vol.Invalid as err:
        raise TargetValidationError("invalid_target", str(err)) from err
    _check_id_counts(target)
    if require_target and not has_any_target(target):
        raise TargetValidationError(
            "invalid_target", "target names no entity, device, area, floor or label"
        )
    return target


def validate_preferences_target(raw: Any) -> dict[str, Any]:
    """Validate a stored panel selection; exclude is accepted on every core."""
    if not isinstance(raw, dict):
        raise TargetValidationError("invalid_target", "target must be an object")
    try:
        target: dict[str, Any] = _PREFS_TARGET_SCHEMA(raw)
    except vol.Invalid as err:
        raise TargetValidationError("invalid_target", str(err)) from err
    _check_id_counts(target)
    return target


@callback
def resolve_for_display(hass: HomeAssistant, target: dict[str, Any]) -> DisplayResolution:
    """Resolve a target to the lights it currently reaches.

    Direct light groups stay one entry. Only light entities with a state are
    returned. A direct entity is reported missing only when it has neither a
    state nor an entity registry entry, so lights still loading are not.
    """
    if not has_any_target(target):
        return DisplayResolution()
    resolution = _resolve_target(hass, target, expand_direct_groups=False)
    ent_reg = er.async_get(hass)
    direct = set(cv.ensure_list(target.get(ATTR_ENTITY_ID)))
    entity_ids: list[str] = []
    missing_entities: list[str] = []
    for entity_id in resolution.entity_ids:
        if hass.states.get(entity_id) is not None:
            if entity_id.startswith("light."):
                entity_ids.append(entity_id)
        elif entity_id in direct and ent_reg.async_get(entity_id) is None:
            missing_entities.append(entity_id)
    missing = dict(resolution.missing)
    if missing_entities:
        missing[ATTR_ENTITY_ID] = sorted(missing_entities)
    return DisplayResolution(entity_ids=entity_ids, missing=missing)
