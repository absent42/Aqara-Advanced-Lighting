"""services.yaml must parse; Home Assistant drops every description if it does not."""

from pathlib import Path

from homeassistant.util.yaml import load_yaml_dict

COMPONENT = Path(__file__).parent.parent / "custom_components" / "aqara_advanced_lighting"


def test_services_yaml_parses() -> None:
    services = load_yaml_dict(str(COMPONENT / "services.yaml"))
    assert "set_dynamic_effect" in services
