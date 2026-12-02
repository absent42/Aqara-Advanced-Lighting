# Contributing to Aqara Advanced Lighting

Thank you for your interest in contributing to the Aqara Advanced Lighting integration for Home Assistant. This document provides guidelines for contributing code, submitting presets, and reporting issues.

## Table of Contents

- [Code of Conduct](#code-of-conduct)
- [Getting Started](#getting-started)
- [Development Setup](#development-setup)
- [Code Contributions](#code-contributions)
- [Adding New Device Support](#adding-new-device-support)
- [Contributing Language Translations](#contributing-language-translations)
- [Submitting Custom Presets](#submitting-custom-presets)
- [Pull Request Process](#pull-request-process)
- [Testing](#testing)

## Code of Conduct

- Be respectful and inclusive
- Focus on constructive feedback
- Help others learn and grow
- Follow Home Assistant community guidelines

## Getting Started

1. Fork the repository on GitHub
2. Clone your fork locally
3. Create a new branch from `dev` for your contribution
4. Make your changes
5. Test your changes thoroughly
6. Submit a pull request against the `dev` branch

**All pull requests must target the `dev` branch, not `main`.** `main` is the release branch and is only updated from `dev`.

**Each pull request should contain one feature or fix.** Use a separate branch and pull request for each addition.

## Development Setup

### Prerequisites

- Home Assistant 2026.8.0 or newer
- The Python version your Home Assistant release requires (current core development uses Python 3.14)
- Node.js 20.19 or higher (for frontend build and test tools only)
- A Home Assistant development environment (the core dev container is recommended)
- Git

**Note**: The frontend is built with Lit (TypeScript/web components). Node.js is only used to compile, bundle and test the frontend code. The final output is vanilla JavaScript that runs in the browser.

### Backend Setup

```bash
# Clone your fork and switch to the dev branch
git clone https://github.com/YOUR_USERNAME/Aqara-Advanced-Lighting.git
cd Aqara-Advanced-Lighting
git checkout dev
```

The integration has no Python runtime requirements beyond Home Assistant itself. The tests need the `pytest-homeassistant` plugin:

- **Home Assistant core dev container**: the plugin is already installed. Do not `pip install` into the container; it can replace the development build of Home Assistant with a release and break the environment.
- **Other environments**: in a virtual environment that has Home Assistant installed, run `pip install -r requirements_test.txt`, choosing the `pytest-homeassistant` release that matches your Home Assistant version.

### Frontend Setup

```bash
cd custom_components/aqara_advanced_lighting/frontend_src

# Install dependencies
npm install

# Build the panel and dashboard card
npm run build

# Rebuild the panel on change
npm run watch
```

The build writes `frontend/aqara_panel.js` and `frontend/aqara_preset_favorites_card.js`. Both are committed, so a rebuild is only needed when you change frontend sources or panel translations.

### Running in Home Assistant

To use a released version, install it through [HACS](https://hacs.xyz).

To run your working copy:

1. Link or copy `custom_components/aqara_advanced_lighting` into your Home Assistant `config/custom_components/` directory. A symlink avoids copying after every change:
   ```bash
   ln -s /path/to/Aqara-Advanced-Lighting/custom_components/aqara_advanced_lighting \
     /path/to/config/custom_components/aqara_advanced_lighting
   ```
2. Restart Home Assistant
3. Add the integration through Settings > Devices & Services

Backend changes need a Home Assistant restart. Frontend changes need a rebuild and a browser refresh.

## Code Contributions

### What to Contribute

We welcome contributions for:

- Bug fixes
- New features for supported light models (T1, T1M, T1 Strip, T2 RGB and CCT bulbs)
- Support for new Aqara light models (see [Adding New Device Support](#adding-new-device-support))
- Performance improvements
- Documentation improvements
- Code quality improvements
- Test coverage improvements

### Before You Start

1. Check existing issues and pull requests to avoid duplicates
2. For major changes, open an issue first to discuss the approach
3. Review the existing codebase to understand architecture patterns and code style

### Code Standards

This project follows Home Assistant integration quality standards and best practices.

#### Python Code

- **Python Version**: The version your Home Assistant release requires
- **Type Hints**: Required for all functions and methods
- **Formatting**: Ruff
- **Linting**: Ruff and Pylint
- **Type Checking**: mypy
- **Async**: All I/O operations must be async
- **Error Handling**: Use appropriate Home Assistant exceptions
- **Documentation**: Docstrings required for all public methods
- **Constants**: Model IDs, defaults and other fixed values belong in `const.py`
- **Logging**: Use `_LOGGER`, never `print()`

Example:

```python
"""Module docstring."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Aqara Advanced Lighting from a config entry."""
    return True
```

#### TypeScript/Lit Frontend Code

The frontend is built with **Lit** (lightweight web components library) and TypeScript:

- **Framework**: Lit 3.x for web components
- **Language**: TypeScript with modern ES features
- **Type Safety**: Full TypeScript type checking
- **Formatting**: Follow existing code style
- **Build Output**: Compiles to vanilla JavaScript (no runtime dependencies)
- **Home Assistant Integration**: Follow HA frontend patterns and custom element standards
- **Strings**: No hardcoded user-facing text; add it to `frontend_src/translations/panel.en.json`

Example:

```typescript
import { LitElement, html, css } from 'lit';
import { customElement, property, state } from 'lit/decorators.js';

@customElement('my-element')
export class MyElement extends LitElement {
  @property({ type: String }) public name = '';
  @state() private _count = 0;

  static styles = css`
    :host {
      display: block;
    }
  `;

  protected render() {
    return html`<div>Hello, ${this.name}!</div>`;
  }
}
```

#### Key Rules

- Keep functions focused and single-purpose
- Avoid over-engineering
- Write tests for new functionality
- Follow existing patterns in the codebase
- Keep features at parity between the Zigbee2MQTT and ZHA backends

#### Code Comments

- Keep comments succinct. State what the code does or why a non-obvious constraint exists, in as few words as possible.
- Do not write narratives: no history of how the code came to be, no debugging stories, no "previously this did X" or "we tried Y". That belongs in the commit message or PR description.
- Do not leave commented-out code or comments that restate the code.
- Use plain text only, no emojis or icons.

Good:
```python
# T2 restarts the effect on a speed write, so colors must follow speed.
```

Bad:
```python
# Originally we sent colors first, but after a lot of testing on the T2 we
# found that the bulb resets everything when you change the speed, so now...
```

### Development Commands

Run the backend commands from the repository root, in an environment that has Home Assistant installed.

```bash
# Backend - Lint and format
ruff check custom_components/aqara_advanced_lighting/
ruff format custom_components/aqara_advanced_lighting/
pylint custom_components/aqara_advanced_lighting/

# Backend - Type checking
mypy custom_components/aqara_advanced_lighting/

# Backend - Tests
scripts/run-tests.sh

# Frontend
cd custom_components/aqara_advanced_lighting/frontend_src
npm run build   # Build panel and card
npm test        # Run frontend tests
npm run watch   # Rebuild panel on change
```

## Adding New Device Support

The integration supports two Zigbee backends: Zigbee2MQTT (`mqtt_backend.py`) and ZHA (`zha_backend.py` with the cluster definitions in `quirks.py`). A new device must be supported on both.

### Requirements

- **Both backends**: New device support must cover Zigbee2MQTT and ZHA. Pull requests that add a device to only one backend will not be merged.
- **Feature parity**: Every feature exposed for the device (effects, segment control, music sync, hardware configuration settings, CCT range and so on) must behave the same on both backends. If the hardware cannot do something on one stack, document why in the PR.
- **Converter and quirk first**: A fully working Zigbee2MQTT converter and ZHA quirk must exist, and be tested on real hardware, before any integration code is written. The integration only drives attributes that the converter and quirk already expose; it is not the place to reverse-engineer a device.

### Step 1: Zigbee2MQTT converter

1. Write or extend the device definition in [zigbee-herdsman-converters](https://github.com/Koenkk/zigbee-herdsman-converters).
2. Test it as a Zigbee2MQTT [external converter](https://www.zigbee2mqtt.io/advanced/more/external_converters.html) on the real device. Confirm every attribute the integration needs can be read and written through MQTT, and note the payload key order the device requires.
3. Submit it upstream. Link the upstream PR, or the merged change and the first Zigbee2MQTT release that includes it, in your integration PR.

### Step 2: ZHA quirk

1. Write a ZHA quirk for the device that defines the manufacturer-specific cluster (`0xFCC0`) and every attribute the integration reads or writes, with the correct types and the Aqara manufacturer code.
2. Test it on the real device by loading it from ZHA's `custom_quirks_path`. Confirm the quirk is applied (enable debug logging for `zha.quirks`) and that every attribute reads and writes.
3. Check whether zha-quirks already ships a quirk for the model. If it does, the integration's quirk must take precedence; see `register_quirks()` in `quirks.py`.

zigpy raises `KeyError` when writing an attribute the cluster does not define, so an incomplete quirk fails at runtime rather than silently.

### Step 3: Integration support

Once both stacks are proven on hardware:

1. Add the model IDs and family sets to `const.py`.
2. Add the device capabilities to `light_capabilities.py`.
3. Add the cluster and attributes to `quirks.py`, and the attribute IDs to `zha_backend.py`.
4. Implement the device in both `mqtt_backend.py` and `zha_backend.py`.
5. Add or update frontend `device_type` handling if the device introduces new capabilities.
6. Add tests covering both backends.
7. Update the supported devices table in `README.md` and the device list in `.github/PULL_REQUEST_TEMPLATE.md`.

### What to Include in the PR

- Device name, model ID(s) and firmware version tested
- Link to the Zigbee2MQTT converter (upstream PR or merged commit) and the minimum Zigbee2MQTT version
- The ZHA quirk and confirmation that it was tested via `custom_quirks_path`
- A feature matrix showing each feature tested on Zigbee2MQTT and on ZHA

## Contributing Language Translations

The integration has two separate translation systems:

| | Backend | Frontend panel |
|---|---|---|
| Covers | Config flow, service actions, exceptions, repair issues, device triggers and conditions | Panel and dashboard card UI |
| Location | `custom_components/aqara_advanced_lighting/translations/` | `custom_components/aqara_advanced_lighting/frontend_src/translations/` |
| Reference file | `en.json` | `panel.en.json` |
| Your file | `[lang].json` | `panel.[lang].json` |
| Loaded by | Home Assistant, automatically | Compiled into the JavaScript bundle |

Use the ISO 639-1 language code for `[lang]` (e.g., `de`, `fr`, `es`). English is currently the only language shipped.

Home Assistant's translation API for custom integrations only serves standard sections (config, services, exceptions), so the panel embeds its translations in the compiled JavaScript.

### Backend Translations

1. Copy `translations/en.json` to `translations/[lang].json`.
2. Translate every value. Keep the keys, nesting and placeholders such as `{device}` exactly as they are.
3. Restart Home Assistant, set your user profile language, and check:
   - Settings > Devices & Services > Add Integration (config flow)
   - Developer Tools > Actions, searching for "Aqara" (service actions)
   - Device automation triggers and conditions for an Aqara light

Translate every key present in `en.json` rather than working from a list; missing keys fall back to English.

### Frontend Panel Translations

The panel currently loads English only. `frontend_src/src/panel-translations.ts` imports `panel.en.json` directly and has no locale selection yet, so adding `panel.[lang].json` on its own has no effect. Open an issue before starting a panel translation so locale loading can be added first; `frontend_src/translations/README.md` describes the intended approach.

### Translation Rules

- **Translate**: all text values (strings after the `:`)
- **Do not translate**: JSON keys, placeholders like `{device_name}`, or values like `mdi:icon-name`
- **Preserve structure**: keep the exact same JSON structure and nesting
- **Style**: be concise, use terminology consistent with Home Assistant in your language, write for non-technical users, no emojis or special characters

**Capitalization:**
- **Dialog and section titles**: Title Case, e.g. "Create Effect Preset", "Transition Settings"
- **Field labels and service names**: sentence case, e.g. "Light entity", "Set dynamic effect"
- **Descriptions**: sentence case, e.g. "Select the light device to control"

```json
// Good - field label in sentence case, concise description
"name": "Effect brightness",
"description": "Select the light device to control"

// Bad - field label in Title Case, verbose description
"name": "Effect Brightness",
"description": "This is the field where you need to select which light device you want to control"
```

### Common Issues

- **Translation not appearing**: check the file name uses the ISO 639-1 code, the JSON is valid, your profile language matches, and Home Assistant was restarted after adding the file.
- **Partial translation**: missing keys fall back to English. Compare your file with `en.json`.
- **JSON syntax errors**: look for missing or trailing commas and unescaped quotes. Validate the file before submitting.

### Submitting a Translation

Open a pull request titled "Add [Language Name] translation" that includes:

- The translation file(s)
- The language name and code
- The Home Assistant version you tested with
- Your proficiency in the language

When new services, fields, errors or UI text are added, existing translations need the new keys. If you maintain a translation, check each release for changes to `en.json`.

## Submitting Custom Presets

We welcome community-created presets that showcase creative uses of the lights. High-quality presets may be included as built-in defaults.

### Preset Types

1. **Dynamic Effects** - RGB effects with custom colors and speeds
2. **Segment Patterns** - Individual segment color configurations
3. **CCT Sequences (Standard)** - Timed color temperature and brightness step sequences
4. **CCT Sequences (Solar)** - Color temperature tied to real-time sun elevation
5. **CCT Sequences (Schedule)** - Color temperature at fixed clock times or sunrise/sunset offsets
6. **Segment Sequences** - Animated segment sequences with multiple steps
7. **Dynamic Scenes** - Multi-light color transitions with hold and distribution control

### Preset Submission Guidelines

#### Quality Requirements

- Preset must work reliably on the specified device type(s)
- Should demonstrate a unique or useful lighting pattern
- Must have a clear, descriptive name
- Should include all necessary parameters
- Tested on actual hardware

#### How to Submit Presets

1. Create your preset using the integration UI
2. Export the preset configuration using one of these methods:

**Method 1: Selective Preset Export (Recommended)**
   - Open the Aqara Lighting panel in Home Assistant
   - Navigate to the **My Presets** tab
   - Click the **Select** button at the top of the page to enter selection mode
   - Select the presets you want to submit using the checkboxes
   - Click **Export Selected** to download a JSON file containing only your chosen presets
   - Open the downloaded file in a text editor
   - Your preset data is organized by category:
     - `effect_presets` - Dynamic RGB effects
     - `segment_pattern_presets` - Segment color patterns
     - `cct_sequence_presets` - CCT sequences (standard, solar, and schedule modes)
     - `segment_sequence_presets` - RGB segment sequences
     - `dynamic_scene_presets` - Dynamic scenes
   - Copy the preset data for your submission file

**Method 2: Access Storage File (Advanced)**
   - Navigate to your Home Assistant config directory (usually `/config/` or `~/.homeassistant/`)
   - Open `.storage/aqara_advanced_lighting.presets` in a text editor
   - Find your preset by name in the appropriate section
   - Copy your preset data
   - Note: This method requires direct filesystem access

**Method 3: Use HTTP API (Advanced)**
   - Create a REST API call using curl or Developer Tools:
     ```bash
     curl -H "Authorization: Bearer YOUR_LONG_LIVED_ACCESS_TOKEN" \
       http://YOUR_HA_IP:8123/api/aqara_advanced_lighting/user_presets?type=effect
     ```
   - Replace `type=effect` with your preset type: `effect`, `segment_pattern`, `cct_sequence`, `segment_sequence`, or `dynamic_scene`
   - Find your preset in the JSON response and copy the preset data

3. Create a preset submission file in the `preset_submissions/` directory, starting from the matching `TEMPLATE_*.json` file there:

**File naming**: `preset_type_name.json`

**Examples**: `effect_ocean_waves.json`, `cct_solar_daylight_tracking.json`, `scene_sunset_glow.json`

```json
{
  "preset_type": "effect",
  "name": "Ocean Waves",
  "description": "Gentle blue-green waves reminiscent of ocean water",
  "author": "YourGitHubUsername",
  "device_types": ["t1m"],
  "tested_on": ["T1M"],
  "icon": "mdi:waves",
  "preset_data": {
    "device_type": "t1m",
    "effect": "flow1",
    "effect_speed": 25,
    "effect_brightness": 80,
    "effect_colors": [
      {"x": 0.1610, "y": 0.3549},
      {"x": 0.1566, "y": 0.2854},
      {"x": 0.1532, "y": 0.2458}
    ]
  }
}
```

4. Submit a pull request with:
   - Your preset file(s) in `preset_submissions/`
   - A brief description of the preset
   - Device type(s) tested on

#### Preset File Format

```json
{
  "preset_type": "effect|segment_pattern|cct_sequence|cct_solar|cct_schedule|segment_sequence|dynamic_scene",
  "name": "Preset Name",
  "description": "Detailed description of what the preset does",
  "author": "GitHub username",
  "device_types": ["t2_bulb", "t2_cct", "t1m", "t1_strip"],
  "tested_on": ["T1M", "T2 Bulb"],
  "icon": "mdi:icon-name",
  "preset_data": {
    // Actual preset configuration data
  }
}
```

Device type values:

- `t2_bulb` - T2 RGB bulbs
- `t2_cct` - T2 CCT bulbs
- `t1m` - T1 (20 segment) and T1M (26 segment) ceiling lights, RGB ring
- `t1m_white` - T1 and T1M ceiling lights, white (CCT) light
- `t1_strip` - T1 LED Strip
- `generic_rgb` - Any RGB-capable light
- `generic_cct` - Any CCT-capable light

Older presets may use `t1`, a legacy alias for `t1m`. Use `t1m` in new submissions.

#### CCT Solar and Schedule Presets

CCT sequences support three modes: standard, solar and schedule. Solar and schedule submissions use the `cct_solar` and `cct_schedule` preset types and set `mode` in `preset_data`. They are stored alongside standard sequences under `cct_sequence_presets` in an export.

**Solar mode** - Color temperature tracks the sun's elevation in real time:
```json
{
  "preset_type": "cct_solar",
  "name": "Daylight Tracking",
  "description": "Adjusts color temperature based on the sun's position throughout the day",
  "author": "YourGitHubUsername",
  "device_types": ["t2_bulb", "t2_cct", "t1m", "t1_strip"],
  "tested_on": ["T2 Bulb"],
  "icon": "mdi:white-balance-sunny",
  "preset_data": {
    "name": "Daylight Tracking",
    "icon": "mdi:white-balance-sunny",
    "mode": "solar",
    "steps": [],
    "loop_mode": "continuous",
    "end_behavior": "maintain",
    "solar_steps": [
      {"sun_elevation": -6, "color_temp": 2700, "brightness": 50, "phase": "any"},
      {"sun_elevation": 0, "color_temp": 3200, "brightness": 128, "phase": "any"},
      {"sun_elevation": 20, "color_temp": 4500, "brightness": 200, "phase": "any"},
      {"sun_elevation": 45, "color_temp": 6500, "brightness": 255, "phase": "any"}
    ],
    "auto_resume_delay": 0
  }
}
```

Solar step fields:
- `sun_elevation` - Sun angle in degrees (-90 to 90). Values are interpolated between steps.
- `color_temp` - Color temperature in Kelvin (1000-10000)
- `brightness` - Brightness level (1-255)
- `phase` - When this step applies: `"rising"`, `"setting"`, or `"any"` (both)

**Schedule mode** - Color temperature at fixed clock times or sunrise/sunset offsets:
```json
{
  "preset_type": "cct_schedule",
  "name": "Work Day Rhythm",
  "description": "Warm morning, bright midday, warm evening based on clock time",
  "author": "YourGitHubUsername",
  "device_types": ["t2_bulb", "t2_cct", "t1m", "t1_strip"],
  "tested_on": ["T2 Bulb"],
  "icon": "mdi:clock-outline",
  "preset_data": {
    "name": "Work Day Rhythm",
    "icon": "mdi:clock-outline",
    "mode": "schedule",
    "steps": [],
    "loop_mode": "continuous",
    "end_behavior": "maintain",
    "schedule_steps": [
      {"time": "06:00", "color_temp": 2700, "brightness": 102, "label": "Dawn"},
      {"time": "09:00", "color_temp": 5000, "brightness": 230, "label": "Morning"},
      {"time": "12:00", "color_temp": 6500, "brightness": 255, "label": "Midday"},
      {"time": "sunset-30", "color_temp": 3500, "brightness": 180, "label": "Pre-sunset"},
      {"time": "sunset+90", "color_temp": 2700, "brightness": 102, "label": "Evening"}
    ],
    "auto_resume_delay": 0
  }
}
```

Schedule step fields:
- `time` - Fixed time as `"HH:MM"` or relative to sun as `"sunrise+N"` / `"sunset-N"` (minutes)
- `color_temp` - Color temperature in Kelvin (1000-10000)
- `brightness` - Brightness level (1-255)
- `label` - Display label for the step (optional)

#### Dynamic Scene Presets

Dynamic scenes cycle multiple lights through a set of colors with configurable transitions:

```json
{
  "preset_type": "dynamic_scene",
  "name": "Sunset Glow",
  "description": "Warm sunset colors that slowly rotate across lights",
  "author": "YourGitHubUsername",
  "device_types": ["t2_bulb", "t1m", "t1_strip"],
  "tested_on": ["T2 Bulb"],
  "icon": "mdi:weather-sunset",
  "preset_data": {
    "name": "Sunset Glow",
    "icon": "mdi:weather-sunset",
    "colors": [
      {"x": 0.5916, "y": 0.3824, "brightness_pct": 70},
      {"x": 0.6399, "y": 0.3297, "brightness_pct": 70},
      {"x": 0.5143, "y": 0.4400, "brightness_pct": 70},
      {"x": 0.4112, "y": 0.2598, "brightness_pct": 70}
    ],
    "transition_time": 120.0,
    "hold_time": 180.0,
    "distribution_mode": "shuffle_rotate",
    "offset_delay": 30.0,
    "random_order": false,
    "loop_mode": "continuous",
    "loop_count": null,
    "end_behavior": "restore"
  }
}
```

Dynamic scene fields:
- `colors` - 1-8 colors in CIE 1931 XY with per-color `brightness_pct` (1-100)
- `transition_time` - Seconds to transition between colors
- `hold_time` - Seconds to hold each color before transitioning
- `distribution_mode` - How colors are assigned to lights: `"shuffle_rotate"`, `"synchronized"`, or `"random"`
- `offset_delay` - Seconds between each light starting its transition (0 = all at once)
- `random_order` - Randomize the color order each cycle
- `loop_mode` - `"once"`, `"count"`, or `"continuous"`
- `end_behavior` - What to do when done: `"maintain"`, `"turn_off"`, or `"restore"`

#### Preset Naming Guidelines

- Use clear, descriptive names
- Avoid generic names like "Cool Effect" or "Pattern 1"
- Reference what the preset does or looks like
- Good examples: "Sunset Fade", "Rainbow Chase", "Candlelight Flicker", "Daylight Tracking"
- Bad examples: "My Effect", "Test 1", "Cool Pattern"

#### What Makes a Good Preset

- **Unique**: Offers something different from existing presets
- **Purposeful**: Serves a specific use case or aesthetic
- **Polished**: Well-tested with good parameter choices
- **Documented**: Clear description helps users understand when to use it
- **Universal**: Works well across different room sizes/setups when possible

## Pull Request Process

### Before Submitting

Pull requests must target the `dev` branch. Rebase on the latest `dev` before opening the PR.

**One feature or fix per pull request.** If you have several additions, such as two features, a fix and a preset, or a fix plus an unrelated refactor, open a separate pull request for each. Pull requests that bundle unrelated changes will be asked to split.

1. Ensure all backend and frontend tests pass
2. Run linters and fix any issues
3. Rebuild the frontend if you changed frontend sources or panel translations
4. Update documentation if needed (`README.md`, `docs/`, `CHANGELOG.md`)
5. Add tests for new functionality
6. Follow the commit message guidelines
7. Test with both Z2M & ZHA with real light devices

### Commit Messages

Use [Conventional Commits](https://www.conventionalcommits.org/): `type(scope): summary`.

- **Types**: `feat`, `fix`, `refactor`, `perf`, `test`, `docs`, `chore`
- **Scope**: the area changed, e.g. `services`, `zha`, `mqtt`, `frontend`, `card`, `presets`
- **Summary**: imperative mood, lower case, no trailing period
- **Body** (optional): what changed and why, in short bullet points. No narratives.

```
feat(presets): add ocean waves effect preset

- Tested on T1M (26 segments)
```

```
fix(zha): skip ignored ZHA config entries in device lookup
```

### PR Description

Opening a pull request pre-fills the description from [`.github/PULL_REQUEST_TEMPLATE.md`](.github/PULL_REQUEST_TEMPLATE.md). Complete every section that applies, including the hardware and backends you tested on.

### Review Process

1. Maintainer reviews code/preset
2. Automated validation runs (HACS and hassfest)
3. Feedback provided if changes needed
4. Approval and merge into `dev` when ready

## Testing

### Backend Tests

```bash
# Run all integration tests
scripts/run-tests.sh

# Run with coverage
scripts/run-tests.sh \
  --cov=custom_components.aqara_advanced_lighting \
  --cov-report term-missing \
  --cov-report html

# Run a specific test file, or select by name
scripts/run-tests.sh tests/test_config_flow.py
scripts/run-tests.sh -k device_registry
```

The tests use `pytest-homeassistant`, the test plugin Home Assistant core
publishes from `packages/pytest-homeassistant`. A core dev container already has
it installed. Elsewhere, install the release matching your Home Assistant version
(`pip install -r requirements_test.txt`). Do not install
`pytest-homeassistant-custom-component` alongside it; the script refuses to run
when both are present.

Run it inside whatever environment has Home Assistant installed:

```bash
docker exec <container> /workspaces/integrations/aqara_advanced_lighting/scripts/run-tests.sh
```

### Frontend Tests

```bash
cd custom_components/aqara_advanced_lighting/frontend_src
npm test            # Run once
npm run test:watch  # Re-run on change
```

Frontend tests use Vitest with happy-dom and sit next to the source as `*.test.ts`.

### Manual Testing

1. Install integration in test Home Assistant instance
2. Test on actual Aqara hardware
3. Verify all features work as expected
4. Check for errors in Home Assistant logs
5. Test edge cases and error conditions

### Testing Checklist

- [ ] Feature works as intended
- [ ] No errors in Home Assistant logs
- [ ] UI elements display correctly
- [ ] Works on all supported device types (if applicable)
- [ ] Works on both Zigbee2MQTT and ZHA (if applicable)
- [ ] Error handling works properly
- [ ] Performance is acceptable
- [ ] Tested on actual light devices with both Z2M & ZHA

## Questions or Issues?

- Check existing [issues](https://github.com/absent42/Aqara-Advanced-Lighting/issues)
- Review the [README](README.md) and the user guides in [docs/](docs/) for feature details
- Open a new issue for bugs or feature requests
- Use [Discussions](https://github.com/absent42/Aqara-Advanced-Lighting/discussions) for questions and ideas

## License

By contributing, you agree that your contributions will be licensed under the same license as the project.

Thank you for contributing to Aqara Advanced Lighting!
