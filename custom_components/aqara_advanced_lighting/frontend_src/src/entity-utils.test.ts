import { describe, it, expect } from 'vitest';
import { getEntityDeviceType, makeTargetPickerFilters, type SupportedEntityMap } from './entity-utils';

const light = (attributes: Record<string, unknown>) => ({ entity_id: 'x', state: 'on', attributes });

function hass(states: Record<string, unknown>, entities: Record<string, { device_id?: string }> = {}) {
  return {
    states,
    entities: Object.fromEntries(Object.entries(entities).map(([id, e]) => [id, { entity_id: id, ...e }])),
  } as any;
}

const supported: SupportedEntityMap = new Map([
  ['light.t2', { device_type: 't2_bulb', model_id: 'm', z2m_friendly_name: 'T2' }],
  ['light.mystery', { device_type: 'unknown', model_id: 'm', z2m_friendly_name: 'M' }],
  ['light.grp', { device_type: 'mixed', model_id: 'light_group', z2m_friendly_name: 'G', is_group: true }],
]);

describe('getEntityDeviceType', () => {
  const states = {
    'light.t2': light({ supported_color_modes: ['xy'] }),
    'light.mystery': light({ supported_color_modes: ['color_temp'], effect_list: ['candlelight'] }),
    'light.grp': light({ supported_color_modes: ['xy'] }),
    'light.hue': light({ supported_color_modes: ['xy'] }),
    'light.ikea': light({ supported_color_modes: ['color_temp'], color_temp_kelvin: 3000 }),
    'light.plain': light({ supported_color_modes: ['onoff'] }),
  };
  const h = hass(states);

  it('returns null for a missing entity', () => {
    expect(getEntityDeviceType(h, 'light.none', supported, true)).toBeNull();
  });
  it('uses the supported type, including groups', () => {
    expect(getEntityDeviceType(h, 'light.t2', supported, true)).toBe('t2_bulb');
    expect(getEntityDeviceType(h, 'light.grp', supported, true)).toBe('mixed');
  });
  it('classifies non-Aqara lights as generic once loaded, even when the list is empty', () => {
    expect(getEntityDeviceType(h, 'light.hue', supported, true)).toBe('generic_rgb');
    expect(getEntityDeviceType(h, 'light.ikea', supported, true)).toBe('generic_cct');
    expect(getEntityDeviceType(h, 'light.ikea', new Map(), true)).toBe('generic_cct');
    expect(getEntityDeviceType(h, 'light.plain', supported, true)).toBeNull();
  });
  it('returns null for an effect-only light once loaded, heuristics before', () => {
    const hh = hass({ 'light.fx': light({ supported_color_modes: ['onoff'], effect_list: ['candlelight'] }) });
    expect(getEntityDeviceType(hh, 'light.fx', supported, true)).toBeNull();
    expect(getEntityDeviceType(hh, 'light.fx', supported, false)).toBe('t2_bulb');
  });
  it('treats an unknown supported type as generic once loaded', () => {
    expect(getEntityDeviceType(h, 'light.mystery', supported, true)).toBe('generic_cct');
  });
  it('falls back to heuristics when not loaded', () => {
    expect(getEntityDeviceType(h, 'light.mystery', supported, false)).toBe('t2_bulb');
    expect(getEntityDeviceType(h, 'light.ikea', new Map(), false)).toBe('t2_cct');
  });
});

describe('makeTargetPickerFilters', () => {
  const h = hass({}, { 'light.t2': { device_id: 'dev1' }, 'light.hue': { device_id: 'dev2' } });

  it('filters to supported lights and their devices when off and loaded', () => {
    const f = makeTargetPickerFilters(h, supported, true, false);
    expect(f.entityFilter!({ entity_id: 'light.t2' })).toBe(true);
    expect(f.entityFilter!({ entity_id: 'light.hue' })).toBe(false);
    expect(f.deviceFilter!({ id: 'dev1' })).toBe(true);
    expect(f.deviceFilter!({ id: 'dev2' })).toBe(false);
  });
  it('offers nothing for an empty loaded list', () => {
    const f = makeTargetPickerFilters(h, new Map(), true, false);
    expect(f.entityFilter!({ entity_id: 'light.hue' })).toBe(false);
  });
  it('rejects every device without throwing when hass.entities is undefined', () => {
    const f = makeTargetPickerFilters({ states: {} } as any, supported, true, false);
    expect(f.entityFilter!({ entity_id: 'light.t2' })).toBe(true);
    expect(f.deviceFilter!({ id: 'dev1' })).toBe(false);
  });
  it('does not filter when on or not loaded', () => {
    expect(makeTargetPickerFilters(h, supported, true, true)).toEqual({});
    expect(makeTargetPickerFilters(h, supported, false, false)).toEqual({});
  });
});
