import { describe, it, expect } from 'vitest';
import {
  buildMusicSyncCalls,
  getMusicSyncEffects,
  isMusicSyncDeviceType,
  resolveMusicSyncEffect,
} from './music-sync';

describe('music sync helpers', () => {
  it('recognises music-sync device types', () => {
    expect(isMusicSyncDeviceType('t1_strip')).toBe(true);
    expect(isMusicSyncDeviceType('h1_outdoor')).toBe(true);
    expect(isMusicSyncDeviceType('t1m')).toBe(false);
    expect(isMusicSyncDeviceType(null)).toBe(false);
  });

  it('shows device-specific effects for the selection', () => {
    expect(getMusicSyncEffects(['t1_strip']).map(e => e.id)).toEqual(['random', 'blink', 'rainbow', 'wave']);
    expect(getMusicSyncEffects(['h1_outdoor']).map(e => e.id)).toEqual(['stretch', 'pulse', 'running', 'blink']);
    expect(getMusicSyncEffects(['t2_bulb'])).toEqual([]);
  });

  it('merges and dedupes effects for a mixed selection', () => {
    expect(getMusicSyncEffects(['h1_outdoor', 't1_strip']).map(e => e.id))
      .toEqual(['random', 'blink', 'rainbow', 'wave', 'stretch', 'pulse', 'running']);
  });

  it('falls back to the device default for unsupported effects', () => {
    expect(resolveMusicSyncEffect('h1_outdoor', 'random')).toBe('stretch');
    expect(resolveMusicSyncEffect('h1_outdoor', 'blink')).toBe('blink');
    expect(resolveMusicSyncEffect('t1_strip', 'pulse')).toBe('random');
    expect(resolveMusicSyncEffect('t1_strip', 'wave')).toBe('wave');
  });

  it('splits service calls per device type with a valid effect each', () => {
    const calls = buildMusicSyncCalls([
      { entityId: 'light.strip', deviceType: 't1_strip' },
      { entityId: 'light.h1_a', deviceType: 'h1_outdoor' },
      { entityId: 'light.h1_b', deviceType: 'h1_outdoor' },
      { entityId: 'light.bulb', deviceType: 't2_bulb' },
      { entityId: 'light.unknown', deviceType: null },
    ], 'pulse');
    expect(calls).toEqual([
      { entity_id: ['light.strip'], audio_effect: 'random' },
      { entity_id: ['light.h1_a', 'light.h1_b'], audio_effect: 'pulse' },
    ]);
  });

  it('returns no calls when nothing supports music sync', () => {
    expect(buildMusicSyncCalls([{ entityId: 'light.t1m', deviceType: 't1m' }], 'random')).toEqual([]);
  });
});
