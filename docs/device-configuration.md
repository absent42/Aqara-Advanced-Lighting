# Device configuration

[Back to README](../README.md) | [Visual editors](visual-editors.md)

Configure device-specific settings directly from the Device Config tab in the panel.

![Aqara Advanced Lighting Device Configuration](https://raw.githubusercontent.com/absent42/Aqara-Advanced-Lighting/refs/heads/main/images/devices.png "Aqara Advanced Lighting Device Configuration")

## Multi-device configuration

- **Select multiple devices** to configure them simultaneously
- Push the same settings to all selected devices at once
- Ideal for maintaining consistent settings across multiple lights

## T2 bulb settings

### Transition curve editor

- Interactive canvas graph showing a brightness-over-time curve
- Drag vertically on the graph to adjust the curvature (0.2-6.0)
- Three curve regions with color-coded visual feedback:
  - **Fast then slow** (curvature below 0.95): Brightness changes quickly at the start, then gradually tapers off
  - **Linear** (curvature 0.95-1.05): Even brightness change throughout the transition
  - **Slow then fast** (curvature above 1.05): Brightness changes slowly at first, then accelerates toward the end
- Supports both mouse and touch interaction
- Supports multiple devices simultaneously for synchronized behavior
- Apply button sends settings directly to your selected T2 bulbs

### Initial brightness

- Set startup brightness from 0-50%
- Direct entity control via slider
- Immediate feedback and updates
- Apply to multiple devices simultaneously for synchronized behavior

## Dimming settings (all devices)

- **On-to-off duration**: Fade time when turning light off (0-10 seconds)
- **Off-to-on duration**: Fade time when turning light on (0-10 seconds)
- **Dimming range minimum**: Lowest brightness level (1-99%)
- **Dimming range maximum**: Highest brightness level (2-100%)
- Apply to multiple devices simultaneously for synchronized behavior

## T1, T1M, and T1 Strip settings

### Segment zones

- Create named zones to group segments for quick selection in the pattern and sequence editors
- Each zone maps a name (e.g., "Left Side", "Accent") to a segment range (e.g., `1-8`, `1-5,10,15-20`)
- Zones are saved per device and persist across sessions
- Zone names must be unique per device (case-insensitive) and cannot conflict with built-in keywords (all, odd, even, first-half, second-half)
- Up to 20 zones per device
- **Zone names work in service calls**: Use a zone name directly as the `segments` parameter in service calls and automations. The integration resolves the zone name to its segment range automatically. Zone names are matched case-insensitively.

**Example -- using a zone name in an automation:**

```yaml
service: aqara_advanced_lighting.create_gradient
target:
  entity_id: light.ceiling_light
data:
  color_1: [255, 0, 0]
  color_2: [0, 0, 255]
  segments: "left side"  # Resolves to the segment range defined for this zone
```

## T1 Strip settings

### Strip length configuration

- Set T1 Strip length directly from the panel
- Automatic segment count calculation (5 segments per meter)

## H1 Outdoor Lights

The Aqara Permanent Outdoor Lights H1 (`lumi.models.4447_6206`) are supported with the **ZHA** backend. No quirk is needed and no reconfiguration of the light.

**Zigbee2MQTT:** support is built in, but it needs a Zigbee2MQTT release whose converter covers the light's Aqara Lighting cluster for `lumi.models.4447_6206` (in progress in [zigbee-herdsman-converters #13997](https://github.com/Koenkk/zigbee-herdsman-converters/pull/13997)); it has not been tested on hardware. On Zigbee2MQTT, effects (up to 8 colours), music sync and the Aqara app presets work. Segment patterns, gradients, blocks and segment sequences work only when the converter can show them as one scene: one colour, up to 3 colours repeated pod by pod, or up to 8 equal blocks of colour (on a 35-pod string 1, 5 or 7 blocks). Anything else, such as per-pod patterns, gradients or pods switched off, is refused with an error and needs ZHA.

- **Segments are light pods.** Segment numbers run from 1 to 35 (the length of one string). Segment patterns, gradients, blocks and segment sequences address single pods; a pod set to black is switched off.
- **Effects and patterns are previews.** The integration shows effects and segment patterns without saving them on the light, so trying many looks does not use the light's memory or its 32 preset slots. A preview stays until the next effect, pattern or colour change; brightness changes keep it. A `brightness` given with an effect or pattern is applied before the preview starts, so the level does not jump.
- **Aqara app presets.** The Aqara app's H1 scenes are built in: 29 effects (Christmas, Halloween, Candy Cane, Ocean and others) under the effect presets, and 8 static scenes (4th of July, Thanksgiving, Easter, Winter Snow and others) under the segment patterns. They are taken from the scenes stored on the light, with one colour per pod for the static ones. The app's plain white scenes (Relax, Night, Warm and Focus) are CCT sequence presets with one step that stays on, so they work on any light with colour temperature; Focus uses 9000K like the app, and lights with a lower maximum run it at their maximum.
- **Music sync** (`set_music_sync`) uses the light's built-in microphone with the Stretch, Pulse, Running and Blink effects. Audio-reactive dynamic scenes on the H1 use the scene's audio sensor, like every light except the T1 Strip.
- **Radio requirement.** A per-pod pattern is several hundred bytes, longer than one Zigbee frame. The integration splits it with APS fragmentation, which is implemented for Silicon Labs (EmberZNet / bellows) coordinators such as the Home Assistant Yellow, SkyConnect and ZBT-1. On other coordinators, music sync, short patterns and effects with up to 7 colours work, but a longer pattern or an 8-colour effect fails with an error. The fragmentation code uses bellows internals, because neither zigpy nor bellows has a public API for sending fragmented frames; if a bellows release changes them, long patterns fail the same way and nothing else is affected.

## Generic light settings

CCT sequences and dynamic scenes work with any Home Assistant light entity, not just Aqara devices.

- **Software transitions selector**: Some lights don't fully support smooth hardware based color/brightness transitions, select specific lights to use the integration's cubic-easing transition engine instead. This sends incremental `light.turn_on` commands with smooth easing, which produces better results on lights that have jerky or missing hardware transitions
- The software transitions preference is stored globally and persists across sessions

## Smart features

- Config tab automatically shows only settings relevant to your selected device type
- Automatic entity discovery for configuration parameters
- Clear messaging when entities are not found
- Device type awareness adapts settings based on T2 RGB, T2 CCT, T1M, T1, or T1 Strip selection

---

**Next**: [Services reference](services.md) | [Troubleshooting](troubleshooting.md)
