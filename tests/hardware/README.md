# Aqara LED Strip T2 hardware tests

The [external Zigbee2MQTT test converter](aqara_strip_t2_scene_test.mjs) extends the stock LS-L05E definition for Zigbee model `lumi.models.4447_6212`. It runs independently of Aqara Advanced Lighting.

## Hardware results

Tested on an Aqara LED Strip T2 (LS-L05E), Zigbee application version 36, using Zigbee2MQTT 2.14.4. The strip reported 18 enabled bits in its installed segment mask.

| Check | Zigbee2MQTT | ZHA |
| --- | --- | --- |
| Built-in microphone, running pattern | Enabled and disabled with attribute readback. The strip visibly reacted to sound. | Pending |
| Fixed segment colors | The strip returned status 0 and visibly displayed two red and blue zones. | Pending |
| Standalone breathing effect | The strip returned status 0 and visibly ran the animation with music mode off. | Pending |
| Stop preview | The strip returned status 0. | Pending |

The hardware test used cluster `0xFC0F` with manufacturer code `0x115F`. Music controls use attributes `0x0013` and `0x0015`. Static runs and the animated effect use command `0x0A` with a length-prefixed scene preview. The device returns its preview status in the cluster-specific reply `0x0B`. Stopping the preview uses command `0x0C` and reply `0x0D`.

## Reproduce the Zigbee2MQTT checks

Temporarily load the file using the [Zigbee2MQTT external converter interface](https://www.zigbee2mqtt.io/advanced/more/external_converters.html). Replace `<device>` with the strip's Zigbee2MQTT friendly name and publish to `zigbee2mqtt/<device>/set`:

1. `{"t2_scene_test":"probe"}` reads the application version and segment mask.
2. `{"state":"ON","brightness":35}` establishes a visible baseline.
3. `{"music_effect":"running"}` and then `{"music":"ON"}` enable the microphone-driven pattern. Use `{"music":"OFF"}` to end it.
4. `{"t2_scene_test":"segments"}` previews two fixed red and blue zones across the installed segments.
5. `{"t2_scene_test":"effect"}` previews a red and blue breathing animation.
6. `{"t2_scene_test":"stop"}` stops the preview. Restore the prior light and music settings and remove the test converter.

Background research: [T2 Zigbee2MQTT investigation](https://github.com/Koenkk/zigbee2mqtt/issues/33907), [Aqara scene support in zigbee-herdsman-converters](https://github.com/Koenkk/zigbee-herdsman-converters/pull/14043), and [related ZHA command definitions](https://github.com/absent42/Aqara-Advanced-Lighting/pull/116).
