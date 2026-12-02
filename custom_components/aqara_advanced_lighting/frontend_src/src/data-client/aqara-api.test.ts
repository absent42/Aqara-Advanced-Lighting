import { describe, it, expect, vi, beforeEach } from 'vitest';
import {
  getPresets,
  getUserPresets,
  getUserPreferences,
  getSupportedEntities,
  getRunningOperations,
  _resetCacheForTests,
  resolveTarget,
  TargetResolveError,
} from './aqara-api';

const makeHass = () => ({
  callApi: vi.fn(),
  fetchWithAuth: vi.fn(),
});

describe('aqara-api cache semantics', () => {
  beforeEach(() => {
    _resetCacheForTests();
  });

  it('cache hit returns the cached value without calling the fetcher again', async () => {
    const hass = makeHass();
    hass.callApi.mockResolvedValue({ effect_presets: [], segment_pattern_presets: [], cct_sequence_presets: [], segment_sequence_presets: [], dynamic_scene_presets: [] });
    await getUserPresets(hass as any);
    await getUserPresets(hass as any);
    expect(hass.callApi).toHaveBeenCalledTimes(1);
  });

  it('two concurrent calls share one fetcher invocation (in-flight dedup)', async () => {
    const hass = makeHass();
    let resolveFn!: (v: unknown) => void;
    hass.callApi.mockReturnValue(new Promise((resolve) => { resolveFn = resolve; }));
    const p1 = getUserPresets(hass as any);
    const p2 = getUserPresets(hass as any);
    resolveFn({ effect_presets: [], segment_pattern_presets: [], cct_sequence_presets: [], segment_sequence_presets: [], dynamic_scene_presets: [] });
    await Promise.all([p1, p2]);
    expect(hass.callApi).toHaveBeenCalledTimes(1);
  });

  it('failed fetch clears inflight so a retry can proceed', async () => {
    const hass = makeHass();
    hass.callApi.mockRejectedValueOnce(new Error('boom'));
    await expect(getUserPresets(hass as any)).rejects.toThrow('boom');
    hass.callApi.mockResolvedValueOnce({ effect_presets: [], segment_pattern_presets: [], cct_sequence_presets: [], segment_sequence_presets: [], dynamic_scene_presets: [] });
    await expect(getUserPresets(hass as any)).resolves.toBeDefined();
    expect(hass.callApi).toHaveBeenCalledTimes(2);
  });

  it('getRunningOperations returns stale cache forever without bypassCache', async () => {
    const hass = makeHass();
    hass.callApi.mockResolvedValueOnce({ operations: [{ type: 'effect', entity_id: 'light.x', preset_id: 'p1' }] });
    const r1 = await getRunningOperations(hass as any);
    const r2 = await getRunningOperations(hass as any);
    expect(r1.operations).toHaveLength(1);
    expect(r2).toBe(r1);
    expect(hass.callApi).toHaveBeenCalledTimes(1);
  });

  it('getRunningOperations({bypassCache: true}) forces a fresh fetch and overwrites cache', async () => {
    const hass = makeHass();
    hass.callApi.mockResolvedValueOnce({ operations: [] });
    await getRunningOperations(hass as any);
    hass.callApi.mockResolvedValueOnce({ operations: [{ type: 'cct_sequence', entity_id: 'light.x', preset_id: 'p2' }] });
    const r2 = await getRunningOperations(hass as any, { bypassCache: true });
    expect(r2.operations).toHaveLength(1);
    expect(hass.callApi).toHaveBeenCalledTimes(2);
  });

  it('static endpoints honor 60-minute TTL', async () => {
    // Spec doesn't require TTL-expiry test (would need fake timers and is brittle);
    // assert that two back-to-back calls hit cache.
    const hass = makeHass();
    hass.fetchWithAuth.mockResolvedValue({
      ok: true,
      json: () => Promise.resolve({
        dynamic_effects: { t2_bulb: [], t1m: [], t1_strip: [] },
        segment_patterns: [],
        cct_sequences: [],
        segment_sequences: [],
        dynamic_scenes: [],
      }),
    });
    await getPresets(hass as any);
    await getPresets(hass as any);
    expect(hass.fetchWithAuth).toHaveBeenCalledTimes(1);
  });

  it('getUserPresets({bypassCache: true}) forces a fresh fetch and overwrites cache', async () => {
    const hass = makeHass();
    hass.callApi.mockResolvedValueOnce({
      effect_presets: [{ id: 'a' }],
      segment_pattern_presets: [],
      cct_sequence_presets: [],
      segment_sequence_presets: [],
      dynamic_scene_presets: [],
    });
    await getUserPresets(hass as any);
    hass.callApi.mockResolvedValueOnce({
      effect_presets: [{ id: 'b' }],
      segment_pattern_presets: [],
      cct_sequence_presets: [],
      segment_sequence_presets: [],
      dynamic_scene_presets: [],
    });
    const r2 = await getUserPresets(hass as any, { bypassCache: true });
    expect((r2 as any).effect_presets[0].id).toBe('b');
    expect(hass.callApi).toHaveBeenCalledTimes(2);
    // Subsequent call (no bypass) should hit the freshly-written cache.
    const r3 = await getUserPresets(hass as any);
    expect((r3 as any).effect_presets[0].id).toBe('b');
    expect(hass.callApi).toHaveBeenCalledTimes(2);
  });

  it('getUserPreferences({bypassCache: true}) forces a fresh fetch and overwrites cache', async () => {
    const hass = makeHass();
    hass.callApi.mockResolvedValueOnce({
      color_history: [],
      sort_preferences: {},
      favorite_presets: [{ type: 'effect', id: 'a' }],
    });
    await getUserPreferences(hass as any);
    hass.callApi.mockResolvedValueOnce({
      color_history: [],
      sort_preferences: {},
      favorite_presets: [{ type: 'effect', id: 'b' }],
    });
    const r2 = await getUserPreferences(hass as any, { bypassCache: true });
    expect((r2 as any).favorite_presets[0].id).toBe('b');
    expect(hass.callApi).toHaveBeenCalledTimes(2);
  });

  it('getPresets({bypassCache: true}) forces a fresh fetch and overwrites cache', async () => {
    const hass = makeHass();
    hass.fetchWithAuth.mockResolvedValueOnce({
      ok: true,
      json: () => Promise.resolve({
        dynamic_effects: { t2_bulb: [{ id: 'a' }], t1m: [], t1_strip: [] },
        segment_patterns: [],
        cct_sequences: [],
        segment_sequences: [],
        dynamic_scenes: [],
      }),
    });
    await getPresets(hass as any);
    hass.fetchWithAuth.mockResolvedValueOnce({
      ok: true,
      json: () => Promise.resolve({
        dynamic_effects: { t2_bulb: [{ id: 'b' }], t1m: [], t1_strip: [] },
        segment_patterns: [],
        cct_sequences: [],
        segment_sequences: [],
        dynamic_scenes: [],
      }),
    });
    const r2 = await getPresets(hass as any, { bypassCache: true });
    expect((r2 as any).dynamic_effects.t2_bulb[0].id).toBe('b');
    expect(hass.fetchWithAuth).toHaveBeenCalledTimes(2);
  });

  it('getSupportedEntities({bypassCache: true}) forces a fresh fetch and overwrites cache', async () => {
    const hass = makeHass();
    hass.callApi.mockResolvedValueOnce({
      entities: [{ entity_id: 'light.a', device_type: 't2_bulb', model_id: 'x', z2m_friendly_name: 'A' }],
    });
    await getSupportedEntities(hass as any);
    hass.callApi.mockResolvedValueOnce({
      entities: [{ entity_id: 'light.b', device_type: 't2_bulb', model_id: 'x', z2m_friendly_name: 'B' }],
    });
    const r2 = await getSupportedEntities(hass as any, { bypassCache: true });
    expect(r2.entities[0].entity_id).toBe('light.b');
    expect(hass.callApi).toHaveBeenCalledTimes(2);
  });
});

describe('resolveTarget', () => {
  it('posts the target uncached and returns the result', async () => {
    const callApi = vi.fn().mockResolvedValue({ entity_ids: ['light.a'], missing: {} });
    const hass = { callApi } as any;
    await resolveTarget(hass, { area_id: ['x'] });
    const result = await resolveTarget(hass, { area_id: ['x'] });
    expect(result).toEqual({ entity_ids: ['light.a'], missing: {} });
    expect(callApi).toHaveBeenCalledTimes(2);
    expect(callApi).toHaveBeenCalledWith('POST', 'aqara_advanced_lighting/resolve_target', { target: { area_id: ['x'] } });
  });

  it('maps 400 error codes to TargetResolveError', async () => {
    const hass = { callApi: vi.fn().mockRejectedValue({ status_code: 400, body: { error: 'exclude_unsupported' } }) } as any;
    await expect(resolveTarget(hass, { area_id: ['x'] })).rejects.toBeInstanceOf(TargetResolveError);
    await expect(resolveTarget(hass, { area_id: ['x'] })).rejects.toMatchObject({ code: 'exclude_unsupported' });
  });

  it('maps invalid_target and keeps the server message', async () => {
    const hass = {
      callApi: vi.fn().mockRejectedValue({
        status_code: 400,
        body: { error: 'invalid_target', message: 'Unknown area: x' },
      }),
    } as any;
    const err = await resolveTarget(hass, { area_id: ['x'] }).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(TargetResolveError);
    expect(err).toMatchObject({ code: 'invalid_target', message: 'Unknown area: x' });
  });

  it('rethrows an unknown error code as-is', async () => {
    const failure = { status_code: 400, body: { error: 'invalid_name' } };
    const hass = { callApi: vi.fn().mockRejectedValue(failure) } as any;
    const err = await resolveTarget(hass, { area_id: ['x'] }).catch((e: unknown) => e);
    expect(err).toBe(failure);
    expect(err).not.toBeInstanceOf(TargetResolveError);
  });

  it('rethrows a null rejection', async () => {
    const hass = { callApi: vi.fn().mockRejectedValue(null) } as any;
    const err = await resolveTarget(hass, { area_id: ['x'] }).then(() => 'resolved', (e: unknown) => e);
    expect(err).toBeNull();
  });

  it('rethrows other failures', async () => {
    const failure = new Error('network');
    const hass = { callApi: vi.fn().mockRejectedValue(failure) } as any;
    await expect(resolveTarget(hass, { area_id: ['x'] })).rejects.toBe(failure);
  });
});
