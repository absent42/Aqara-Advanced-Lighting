# Aqara LED Strip T2 on Zigbee2MQTT

The MQTT backend recognizes the T2 strip (`lumi.models.4447_6212`) when Zigbee2MQTT advertises the `t2_strip_control` property. For local testing, load the [external converter](aqara_strip_t2_scene_test.mjs) using the [Zigbee2MQTT external converter interface](https://www.zigbee2mqtt.io/advanced/more/external_converters.html). The converter extends the stock definition and the integration continues to use the same Home Assistant light entity.

## Home Assistant actions

With the branch installed in a test instance, target the strip in **Developer Tools → Actions**. The MQTT backend waits for a matching converter reply and reports device errors.

- **Set dynamic effect** (`aqara_advanced_lighting.set_dynamic_effect`). Set `effect: breathing`, `speed: 30`, and one or more colors. This uses a standalone preview with music mode off.
- **Set segment pattern** (`aqara_advanced_lighting.set_segment_pattern`). Set `segment_colors` to the following entries. The backend reads the installed segment count from the strip before expanding the ranges.

  ```yaml
  segment_colors:
    - segment: first-half
      color: {r: 255, g: 0, b: 0}
    - segment: second-half
      color: {r: 0, g: 0, b: 255}
  ```

- **Stop effect** (`aqara_advanced_lighting.stop_effect`). Stops the preview and can restore the previous light state.
- **Set music sync** (`aqara_advanced_lighting.set_music_sync`). Set `enabled: true` and choose a T2 music effect. Use `enabled: false` to stop it.

An animation preview supports up to eight non-black palette colors and runs across the whole strip. A segment preview replaces the whole layout. To submit a partial pattern, enable `turn_off_unspecified` so the remaining zones are explicitly switched off. Patterns with too many distinct color runs to fit one Zigbee frame return an error. T2 music sync uses the device’s default sensitivity. The Activate tab uses the standard Music Sync, Dynamic Effects, Segment Patterns, and Segment Sequences sections for T2 targets, and the editors support custom presets for the strip. T2 segment sequences support ordered activation and full-strip frames. Unspecified zones start dark and keep their last sequence color across steps unless the step explicitly clears them. Complex layouts remain subject to the single-frame limit. ZHA support is pending.

## Hardware results

The initial converter prototype was tested on an Aqara LED Strip T2 (LS-L05E), Zigbee application version 36, using Zigbee2MQTT 2.14.4. The strip reported 18 enabled bits in its installed segment mask. The Home Assistant action paths are covered by tests using simulated MQTT replies.

| Check | Zigbee2MQTT | ZHA |
| --- | --- | --- |
| Built-in microphone, running pattern | Enabled and disabled with attribute readback. The strip visibly reacted to sound. | Pending |
| Fixed segment colors | The strip returned status 0 and visibly displayed two red and blue zones. | Pending |
| Standalone breathing effect | The strip returned status 0 and visibly ran the animation with music mode off. | Pending |
| Additional standalone effects | The strip returned status 0 for Twinkle, Rainbow Fade, Color Fade, Wave, Running Wave, Hard Switch, Marquee, Fast Marquee, Color Wipe, and Fill. Their names follow the related Aqara converter. | Pending |
| Rainbow Blocks segment sequence | Home Assistant sent consecutive preview frames and the strip acknowledged both frames and the stop request. | Pending |
| Music sensitivity | Attribute 22 read back 10 and 90 after writes and was restored to 50. A change in response to sound remains unverified. | Pending |
| Stop preview | The strip returned status 0. | Pending |

The hardware test used cluster `0xFC0F` with manufacturer code `0x115F`. Music controls use attributes `0x0013` and `0x0015`. Static runs and the animated effect use command `0x0A` with a length-prefixed scene preview. The device returns its preview status in the cluster-specific reply `0x0B`. Stopping the preview uses command `0x0C` and reply `0x0D`.

Background research: [T2 Zigbee2MQTT investigation](https://github.com/Koenkk/zigbee2mqtt/issues/33907), [Aqara scene support in zigbee-herdsman-converters](https://github.com/Koenkk/zigbee-herdsman-converters/pull/14043), and [related ZHA command definitions](https://github.com/absent42/Aqara-Advanced-Lighting/pull/116).
