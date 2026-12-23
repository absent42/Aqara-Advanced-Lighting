import * as lumiModule from 'zigbee-herdsman-converters/devices/lumi';
import * as exposesModule from 'zigbee-herdsman-converters/lib/exposes';
import * as modernExtendModule from 'zigbee-herdsman-converters/lib/modernExtend';
import {Zcl} from 'zigbee-herdsman';

const m = modernExtendModule.deviceAddCustomCluster ? modernExtendModule : modernExtendModule.default;
const {presets: e, access: ea} = exposesModule.presets ? exposesModule : exposesModule.default;
const definitions = [lumiModule.definitions, lumiModule.default?.definitions, lumiModule.default].find(Array.isArray);
const device = definitions.find((entry) => entry.zigbeeModel?.includes('lumi.models.4447_6212'));
const clusterName = 'aqaraStripT2Test';
const options = {manufacturerCode: 0x115f};
const effects = {effect_1: 1, flash: 2, running: 3, alternating: 4, white_flash: 5};
const activeOptions = {...options, disableDefaultResponse: true, timeout: 3500, disableRecovery: true};
const cborUint = (value) => value < 24 ? [value] : [0x18, value];
const color = (x, y) => {
    const xy = Buffer.alloc(4);
    xy.writeUInt16BE(Math.round(x * 65535));
    xy.writeUInt16BE(Math.round(y * 65535), 2);
    return [0x04, 0x1a, ...xy];
};
const red = color(0.64, 0.33);
const blue = color(0.15, 0.06);
const segments = (count) => {
    const first = Math.floor(count / 2);
    return Buffer.from([
        1, 0, 0xa4, 0, 3, 1, 4, 0x0f, 2, 0x10, 0x82,
        0xa2, ...red, 9, ...cborUint(first),
        0xa2, ...blue, 9, ...cborUint(count - first),
    ]);
};
const breathing = Buffer.from([
    1, 0, 0xa5, 0, 1, 7, 1, 8, ...cborUint(30), 0x13, 2, 0x14, 0x82,
    0xa1, ...red, 0xa1, ...blue,
]);
const attributes = {music: 'musicEnabled', music_effect: 'musicEffect'};

const cluster = {
    name: clusterName,
            ID: 0xfc0f,
            ...options,
            attributes: {
                installedSegments: {name: 'installedSegments', ID: 0x12, type: Zcl.DataType.OCTET_STR},
                activeScene: {name: 'activeScene', ID: 0x06, type: Zcl.DataType.UINT8},
                musicEnabled: {name: 'musicEnabled', write: true, ID: 0x13, type: Zcl.DataType.BOOLEAN},
                musicEffect: {name: 'musicEffect', write: true, ID: 0x15, type: Zcl.DataType.ENUM8},
            },
            commands: {
                recallScene: {name: 'recallScene', ID: 0x00, response: 0x01, parameters: [{name: 'sceneId', type: Zcl.DataType.UINT8}]},
                stopPreview: {name: 'stopPreview', ID: 0x0c, response: 0x0d, parameters: []},
                previewScene: {name: 'previewScene', ID: 0x0a, response: 0x0b, parameters: [{name: 'scene', type: Zcl.DataType.LONG_OCTET_STR}]},
            },
            commandsResponse: {
                recallSceneResponse: {name: 'recallSceneResponse', ID: 0x01, parameters: [
                    {name: 'status', type: Zcl.DataType.UINT8},
                    {name: 'sceneId', type: Zcl.DataType.UINT8},
                ]},
                previewSceneResponse: {name: 'previewSceneResponse', ID: 0x0b, parameters: [
                    {name: 'status', type: Zcl.DataType.UINT8},
                ]},
                stopPreviewResponse: {name: 'stopPreviewResponse', ID: 0x0d, parameters: [
                    {name: 'status', type: Zcl.DataType.UINT8},
                ]},
            },
};

export default {
    ...device,
    extend: [
        ...device.extend,
        m.deviceAddCustomCluster(clusterName, cluster),
        {
            isModernExtend: true,
            exposes: [
                e.binary('music', ea.ALL, 'ON', 'OFF').withDescription('Built-in microphone mode'),
                e.enum('music_effect', ea.ALL, Object.keys(effects)).withDescription('Music mode pattern'),
            ],
            fromZigbee: [{
                cluster: clusterName,
                type: ['readResponse', 'attributeReport'],
                convert: (model, {data}) => {
                    const result = {};
                    if (data.musicEnabled !== undefined) result.music = data.musicEnabled ? 'ON' : 'OFF';
                    if (data.musicEffect !== undefined) {
                        result.music_effect = Object.keys(effects).find((effect) => effects[effect] === data.musicEffect);
                    }
                    return result;
                },
            }],
            toZigbee: [{
                key: ['t2_scene_test'],
                convertSet: async (entity, key, value, {device}) => {
                    device.addCustomCluster(clusterName, cluster);
                    if (value === 'probe') {
                        const basic = await entity.read('genBasic', ['appVersion']);
                        const scene = await entity.read(clusterName, ['installedSegments', 'activeScene'], options);
                        const mask = Buffer.from(scene.installedSegments);
                        const count = Array.from(mask).reduce((sum, byte) => sum + byte.toString(2).replace(/0/g, '').length, 0);
                        return {state: {t2_scene_test: {firmware: basic.appVersion, count, active_scene: scene.activeScene}}};
                    }
                    let response;
                    if (value === 'stop') {
                        response = await entity.command(clusterName, 'stopPreview', {}, activeOptions);
                    } else if (value === 'preset') {
                        response = await entity.command(clusterName, 'recallScene', {sceneId: 0}, activeOptions);
                    } else if (value === 'segments' || value === 'effect') {
                        let scene = breathing;
                        if (value === 'segments') {
                            const result = await entity.read(clusterName, ['installedSegments'], options);
                            const count = Array.from(Buffer.from(result.installedSegments)).reduce(
                                (sum, byte) => sum + byte.toString(2).replace(/0/g, '').length, 0);
                            if (count < 2 || count > 128) throw new Error('Unexpected installed segment count');
                            scene = segments(count);
                        }
                        response = await entity.command(clusterName, 'previewScene', {scene}, activeOptions);
                    } else {
                        throw new Error('Unsupported test');
                    }
                    return {state: {t2_scene_test: {test: value, response}}};
                },
            }, {
                key: Object.keys(attributes),
                convertSet: async (entity, key, value, {device}) => {
                    device.addCustomCluster(clusterName, cluster);
                    const encoded = key === 'music' ? {ON: 1, OFF: 0}[value] : effects[value];
                    if (encoded === undefined) throw new Error('Invalid T2 music setting');
                    await entity.write(clusterName, {[attributes[key]]: encoded}, options);
                    const result = await entity.read(clusterName, [attributes[key]], options);
                    const readback = result[attributes[key]] ?? result[cluster.attributes[attributes[key]].ID];
                    if (Number(readback) !== encoded) throw new Error('T2 music setting did not read back as written');
                    return {state: {[key]: value}};
                },
                convertGet: async (entity, key, {device}) => {
                    device.addCustomCluster(clusterName, cluster);
                    await entity.read(clusterName, [attributes[key]], options);
                },
            }],
        },
    ],
};
