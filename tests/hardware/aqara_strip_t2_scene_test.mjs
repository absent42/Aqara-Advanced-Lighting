import * as lumiModule from 'zigbee-herdsman-converters/devices/lumi';
import * as exposesModule from 'zigbee-herdsman-converters/lib/exposes';
import * as modernExtendModule from 'zigbee-herdsman-converters/lib/modernExtend';
import {Zcl} from 'zigbee-herdsman';

const m = modernExtendModule.deviceAddCustomCluster ? modernExtendModule : modernExtendModule.default;
const {presets: e, access: ea} = exposesModule.presets ? exposesModule : exposesModule.default;
const definitions = [lumiModule.definitions, lumiModule.default?.definitions, lumiModule.default].find(Array.isArray);
const device = definitions?.find((entry) => entry.zigbeeModel?.includes('lumi.models.4447_6212'));
if (!device) throw new Error('The stock Aqara LED Strip T2 definition is missing');

const control = 't2_strip_control';
const result = 't2_strip_result';
const clusterName = 'aqaraStripT2';
const standaloneEffects = new Map([
    ['breathing', 1],
    ['twinkle', 2],
    ['rainbow_fade', 3],
    ['color_fade', 5],
    ['wave', 7],
    ['running_wave', 8],
    ['hard_switch', 9],
    ['marquee', 10],
    ['marquee_fast', 12],
    ['color_wipe', 16],
    ['fill', 19],
]);
const musicEffects = new Map([
    ['t2_default', 1], ['t2_flash', 2], ['running', 3], ['t2_alternating', 4], ['t2_white_flash', 5],
]);
const options = {manufacturerCode: 0x115f};
const commandOptions = {...options, disableDefaultResponse: true, timeout: 3500, disableRecovery: true};
const cluster = {
    name: clusterName,
    ID: 0xfc0f,
    ...options,
    attributes: {
        installedSegments: {name: 'installedSegments', ID: 0x12, type: Zcl.DataType.OCTET_STR},
        musicEnabled: {name: 'musicEnabled', ID: 0x13, type: Zcl.DataType.BOOLEAN, write: true},
        musicEffect: {name: 'musicEffect', ID: 0x15, type: Zcl.DataType.ENUM8, write: true},
    },
    commands: {
        preview: {name: 'preview', ID: 0x0a, response: 0x0b, parameters: [{name: 'scene', type: Zcl.DataType.LONG_OCTET_STR}]},
        stop: {name: 'stop', ID: 0x0c, response: 0x0d, parameters: []},
    },
    commandsResponse: {
        previewResult: {name: 'previewResult', ID: 0x0b, parameters: [{name: 'status', type: Zcl.DataType.UINT8}]},
        stopResult: {name: 'stopResult', ID: 0x0d, parameters: [{name: 'status', type: Zcl.DataType.UINT8}]},
    },
};

const cborUint = (value) => value < 24 ? [value] : [0x18, value];

function colorEntry({r, g, b}) {
    const rgb = [r, g, b];
    if (!rgb.every((value) => Number.isInteger(value) && value >= 0 && value <= 255)) {
        throw new Error('Color components must be integers from 0 to 255');
    }
    if (r + g + b === 0) return [];
    const [red, green, blue] = rgb.map((value) => {
        const level = value / 255;
        return level <= 0.04045 ? level / 12.92 : ((level + 0.055) / 1.055) ** 2.4;
    });
    const x = red * 0.4124564 + green * 0.3575761 + blue * 0.1804375;
    const y = red * 0.2126729 + green * 0.7151522 + blue * 0.0721750;
    const z = red * 0.0193339 + green * 0.1191920 + blue * 0.9503041;
    const xy = Buffer.alloc(4);
    xy.writeUInt16BE(Math.round(x * 65535 / (x + y + z)));
    xy.writeUInt16BE(Math.round(y * 65535 / (x + y + z)), 2);
    return [0x04, 0x1a, ...xy];
}

function segmentScene(segments, count) {
    if (!Array.isArray(segments) || !segments.length) throw new Error('Expected at least one segment');
    const zones = new Array(count).fill(undefined);
    for (const {segment, color} of segments) {
        if (!Number.isInteger(segment) || segment < 1 || segment > count) {
            throw new Error(`Segment must be between 1 and ${count}`);
        }
        zones[segment - 1] = colorEntry(color);
    }
    if (zones.includes(undefined)) throw new Error("Specify all segments or turn off unspecified segments");
    const runs = [];
    // The wire format lists zones in descending segment order.
    for (const color of zones.reverse()) {
        const previous = runs.at(-1);
        if (previous && Buffer.from(previous.color).equals(Buffer.from(color))) {
            previous.count++;
        } else {
            runs.push({color, count: 1});
        }
    }
    // At least two bytes per run means this count cannot fit in one frame.
    if (runs.length >= 24) throw new Error('Too many color runs for one Zigbee frame');
    return Buffer.from([
        1, 0, 0xa4, 0, 3, 1, 4, 0x0f, runs.length, 0x10, 0x80 + runs.length,
        ...runs.flatMap(({color, count}) => [color.length ? 0xa2 : 0xa1, ...color, 9, ...cborUint(count)]),
    ]);
}

function effectScene(effect, speed, colors) {
    const effectId = standaloneEffects.get(effect);
    if (effectId === undefined) throw new Error('Unknown T2 standalone effect');
    if (!Number.isInteger(speed) || speed < 1 || speed > 100) throw new Error('Speed must be between 1 and 100');
    if (!Array.isArray(colors) || !colors.length || colors.length > 8) throw new Error('Expected 1–8 colors');
    const entries = colors.map(colorEntry);
    if (entries.some((entry) => !entry.length)) throw new Error('Effect colors must be non-black');
    return Buffer.from([
        1, 0, 0xa5, 0, 1, 7, effectId, 8, ...cborUint(speed), 0x13, entries.length, 0x14, 0x80 + entries.length,
        ...entries.flatMap((entry) => [0xa1, ...entry]),
    ]);
}

async function segmentCount(entity) {
    const {installedSegments} = await entity.read(clusterName, ['installedSegments'], options);
    const mask = Buffer.from(installedSegments);
    const count = [...mask].reduce((sum, byte) => sum + byte.toString(2).replace(/0/g, '').length, 0);
    if (!count || count > 128) throw new Error('Invalid installed segment mask');
    return count;
}

async function writeMusic(entity, enabled, effect = 'running') {
    const effectId = musicEffects.get(effect);
    if (enabled) {
        if (effectId === undefined) throw new Error('Unknown T2 music effect');
        await entity.write(clusterName, {musicEffect: effectId}, options);
    }
    await entity.write(clusterName, {musicEnabled: Number(enabled)}, options);
    const state = await entity.read(clusterName, enabled ? ['musicEnabled', 'musicEffect'] : ['musicEnabled'], options);
    if (Number(state.musicEnabled) !== Number(enabled) || (enabled && state.musicEffect !== effectId)) {
        throw new Error('Music mode did not read back as written');
    }
}

async function execute(entity, request) {
    switch (request.operation) {
        case 'count':
            return {count: await segmentCount(entity)};
        case 'music':
            if (typeof request.enabled !== 'boolean') throw new Error('Expected a boolean music mode');
            await writeMusic(entity, request.enabled, request.effect);
            return {};
        case 'stop':
        case 'segments':
        case 'effect': {
            let scene;
            if (request.operation === 'segments') {
                scene = segmentScene(request.segments, await segmentCount(entity));
            } else if (request.operation === 'effect') {
                scene = effectScene(request.effect, request.speed, request.colors);
            }
            if (scene && scene.length > 70) throw new Error('Preview exceeds one Zigbee frame');
            if (scene) {
                const {musicEnabled} = await entity.read(clusterName, ['musicEnabled'], options);
                if (musicEnabled) await writeMusic(entity, false);
            }
            const response = await entity.command(
                clusterName, scene ? 'preview' : 'stop', scene ? {scene} : {}, commandOptions,
            );
            if (response?.status !== 0) throw new Error(`Scene command failed with status ${response?.status ?? 'missing'}`);
            return {};
        }
        default:
            throw new Error('Unknown T2 strip operation');
    }
}

export default {
    ...device,
    extend: [
        ...device.extend,
        m.deviceAddCustomCluster(clusterName, cluster),
        {
            isModernExtend: true,
            exposes: [e.text(control, ea.SET).withDescription('Aqara Advanced Lighting request as JSON')],
            toZigbee: [{
                key: [control],
                convertSet: async (entity, key, value, {device}) => {
                    const request = typeof value === 'string' ? JSON.parse(value) : value;
                    if (typeof request?.id !== 'string' || !request.id) throw new Error('Expected a request ID');
                    try {
                        device.addCustomCluster(clusterName, cluster);
                        const reply = await execute(entity, request);
                        return {state: {[result]: {id: request.id, ok: true, ...reply}}};
                    } catch (error) {
                        return {state: {[result]: {id: request.id, ok: false, error: error.message}}};
                    }
                },
            }],
        },
    ],
};
