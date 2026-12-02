import { describe, it, expect } from 'vitest';
import { resolveFavorites } from './preset-resolver';
import type {
  FavoritePresetRef,
  PresetsData,
  UserPresetsData,
  DynamicEffectPreset,
  SegmentPatternPreset,
  CCTSequencePreset,
  SegmentSequencePreset,
  DynamicScenePreset,
  UserEffectPreset,
  UserSegmentPatternPreset,
  UserCCTSequencePreset,
  UserSegmentSequencePreset,
  UserDynamicScenePreset,
} from '../types';

const emptyPresets = (): PresetsData => ({
  dynamic_effects: { t2_bulb: [], t1m: [], t1_strip: [] },
  segment_patterns: [],
  cct_sequences: [],
  segment_sequences: [],
  dynamic_scenes: [],
});

const emptyUserPresets = (): UserPresetsData => ({
  effect_presets: [],
  segment_pattern_presets: [],
  cct_sequence_presets: [],
  segment_sequence_presets: [],
  dynamic_scene_presets: [],
});

describe('resolveFavorites', () => {
  it('resolves a built-in effect for t2_bulb', () => {
    const refs: FavoritePresetRef[] = [{ type: 'effect', id: 'rainbow' }];
    const presets = emptyPresets();
    presets.dynamic_effects.t2_bulb = [
      { id: 'rainbow', name: 'Rainbow' } as DynamicEffectPreset,
    ];
    const resolved = resolveFavorites(refs, presets, emptyUserPresets(), ['t2_bulb']);
    expect(resolved).toHaveLength(1);
    expect(resolved[0].ref.id).toBe('rainbow');
    expect(resolved[0].isUser).toBe(false);
    expect(resolved[0].deviceType).toBe('t2_bulb');
  });

  it('resolves a built-in effect for t1m', () => {
    const refs: FavoritePresetRef[] = [{ type: 'effect', id: 'wave' }];
    const presets = emptyPresets();
    presets.dynamic_effects.t1m = [
      { id: 'wave', name: 'Wave' } as DynamicEffectPreset,
    ];
    const resolved = resolveFavorites(refs, presets, emptyUserPresets(), ['t1m']);
    expect(resolved).toHaveLength(1);
    expect(resolved[0].deviceType).toBe('t1m');
  });

  it('resolves a built-in segment_pattern', () => {
    const refs: FavoritePresetRef[] = [{ type: 'segment_pattern', id: 'p1' }];
    const presets = emptyPresets();
    presets.segment_patterns = [{ id: 'p1', name: 'Pattern 1' } as SegmentPatternPreset];
    const resolved = resolveFavorites(refs, presets, emptyUserPresets(), ['t1m']);
    expect(resolved).toHaveLength(1);
    expect(resolved[0].isUser).toBe(false);
    expect(resolved[0].deviceType).toBeUndefined();
  });

  it('resolves a built-in H1 effect for h1_outdoor', () => {
    const refs: FavoritePresetRef[] = [{ type: 'effect', id: 'h1_christmas' }];
    const presets = emptyPresets();
    presets.dynamic_effects.h1_outdoor = [
      { id: 'h1_christmas', name: 'Christmas' } as DynamicEffectPreset,
    ];
    const resolved = resolveFavorites(refs, presets, emptyUserPresets(), ['h1_outdoor']);
    expect(resolved).toHaveLength(1);
    expect(resolved[0].deviceType).toBe('h1_outdoor');
  });

  it('tags a built-in H1-only segment_pattern with h1_outdoor', () => {
    const refs: FavoritePresetRef[] = [{ type: 'segment_pattern', id: 'h1_easter' }];
    const presets = emptyPresets();
    presets.segment_patterns = [
      { id: 'h1_easter', name: 'Easter', device_types: ['lumi.models.4447_6206'] } as SegmentPatternPreset,
    ];
    expect(resolveFavorites(refs, presets, emptyUserPresets(), ['h1_outdoor'])[0].deviceType).toBe('h1_outdoor');
    expect(resolveFavorites(refs, presets, emptyUserPresets(), ['t1m'])).toHaveLength(0);
  });

  it('resolves a built-in cct_sequence', () => {
    const refs: FavoritePresetRef[] = [{ type: 'cct_sequence', id: 'morning' }];
    const presets = emptyPresets();
    presets.cct_sequences = [{ id: 'morning', name: 'Morning' } as CCTSequencePreset];
    const resolved = resolveFavorites(refs, presets, emptyUserPresets(), ['t2_cct']);
    expect(resolved).toHaveLength(1);
    expect(resolved[0].isUser).toBe(false);
  });

  it('resolves a built-in segment_sequence', () => {
    const refs: FavoritePresetRef[] = [{ type: 'segment_sequence', id: 's1' }];
    const presets = emptyPresets();
    presets.segment_sequences = [{ id: 's1', name: 'Seq 1' } as SegmentSequencePreset];
    const resolved = resolveFavorites(refs, presets, emptyUserPresets(), ['t1m']);
    expect(resolved).toHaveLength(1);
    expect(resolved[0].isUser).toBe(false);
  });

  it('resolves a built-in dynamic_scene', () => {
    const refs: FavoritePresetRef[] = [{ type: 'dynamic_scene', id: 'sunset' }];
    const presets = emptyPresets();
    presets.dynamic_scenes = [{ id: 'sunset', name: 'Sunset' } as DynamicScenePreset];
    const resolved = resolveFavorites(refs, presets, emptyUserPresets(), ['t2_bulb']);
    expect(resolved).toHaveLength(1);
    expect(resolved[0].isUser).toBe(false);
  });

  it('resolves a user effect with deviceType from preset', () => {
    const refs: FavoritePresetRef[] = [{ type: 'effect', id: 'u1' }];
    const userPresets = emptyUserPresets();
    userPresets.effect_presets = [
      { id: 'u1', name: 'My Effect', device_type: 't2_bulb' } as UserEffectPreset,
    ];
    const resolved = resolveFavorites(refs, emptyPresets(), userPresets, ['t2_bulb']);
    expect(resolved).toHaveLength(1);
    expect(resolved[0].isUser).toBe(true);
    expect(resolved[0].deviceType).toBe('t2_bulb');
  });

  it('resolves a user segment_pattern with deviceType', () => {
    const refs: FavoritePresetRef[] = [{ type: 'segment_pattern', id: 'up1' }];
    const userPresets = emptyUserPresets();
    userPresets.segment_pattern_presets = [
      { id: 'up1', name: 'My Pattern', device_type: 't1m' } as UserSegmentPatternPreset,
    ];
    const resolved = resolveFavorites(refs, emptyPresets(), userPresets, ['t1m']);
    expect(resolved).toHaveLength(1);
    expect(resolved[0].isUser).toBe(true);
    expect(resolved[0].deviceType).toBe('t1m');
  });

  it('resolves a user cct_sequence (no deviceType on preset)', () => {
    const refs: FavoritePresetRef[] = [{ type: 'cct_sequence', id: 'uc1' }];
    const userPresets = emptyUserPresets();
    userPresets.cct_sequence_presets = [
      { id: 'uc1', name: 'My CCT' } as UserCCTSequencePreset,
    ];
    const resolved = resolveFavorites(refs, emptyPresets(), userPresets, ['t2_cct']);
    expect(resolved).toHaveLength(1);
    expect(resolved[0].isUser).toBe(true);
    expect(resolved[0].deviceType).toBeUndefined();
  });

  it('resolves a user segment_sequence with deviceType', () => {
    const refs: FavoritePresetRef[] = [{ type: 'segment_sequence', id: 'us1' }];
    const userPresets = emptyUserPresets();
    userPresets.segment_sequence_presets = [
      { id: 'us1', name: 'My Seg', device_type: 't1_strip' } as UserSegmentSequencePreset,
    ];
    const resolved = resolveFavorites(refs, emptyPresets(), userPresets, ['t1_strip']);
    expect(resolved).toHaveLength(1);
    expect(resolved[0].isUser).toBe(true);
    expect(resolved[0].deviceType).toBe('t1_strip');
  });

  it('resolves user h1_outdoor presets for an h1_outdoor selection only', () => {
    const refs: FavoritePresetRef[] = [
      { type: 'effect', id: 'ue_h1' },
      { type: 'segment_pattern', id: 'up_h1' },
      { type: 'segment_sequence', id: 'us_h1' },
    ];
    const userPresets = emptyUserPresets();
    userPresets.effect_presets = [
      { id: 'ue_h1', name: 'H1 Meteor', device_type: 'h1_outdoor' } as UserEffectPreset,
    ];
    userPresets.segment_pattern_presets = [
      { id: 'up_h1', name: 'H1 Pattern', device_type: 'h1_outdoor' } as UserSegmentPatternPreset,
    ];
    userPresets.segment_sequence_presets = [
      { id: 'us_h1', name: 'H1 Seq', device_type: 'h1_outdoor' } as UserSegmentSequencePreset,
    ];
    const resolved = resolveFavorites(refs, emptyPresets(), userPresets, ['h1_outdoor']);
    expect(resolved).toHaveLength(3);
    expect(resolved.every(r => r.deviceType === 'h1_outdoor')).toBe(true);
    expect(resolveFavorites(refs, emptyPresets(), userPresets, ['t1_strip'])).toHaveLength(0);
  });

  it('resolves a user dynamic_scene', () => {
    const refs: FavoritePresetRef[] = [{ type: 'dynamic_scene', id: 'ud1' }];
    const userPresets = emptyUserPresets();
    userPresets.dynamic_scene_presets = [
      { id: 'ud1', name: 'My Scene' } as UserDynamicScenePreset,
    ];
    const resolved = resolveFavorites(refs, emptyPresets(), userPresets, ['t2_bulb']);
    expect(resolved).toHaveLength(1);
    expect(resolved[0].isUser).toBe(true);
  });

  it('drops a ref whose preset cannot be found', () => {
    const refs: FavoritePresetRef[] = [{ type: 'effect', id: 'missing' }];
    const resolved = resolveFavorites(refs, emptyPresets(), emptyUserPresets(), ['t2_bulb']);
    expect(resolved).toHaveLength(0);
  });

  it('drops a ref whose preset is not compatible with deviceTypes', () => {
    // A built-in t2_bulb effect should be dropped when only a t1_strip is selected with no matching preset there
    const refs: FavoritePresetRef[] = [{ type: 'effect', id: 'rainbow' }];
    const presets = emptyPresets();
    presets.dynamic_effects.t2_bulb = [
      { id: 'rainbow', name: 'Rainbow' } as DynamicEffectPreset,
    ];
    // Selected device is t1_strip only; preset's resolved deviceType is t2_bulb -> incompatible
    const resolved = resolveFavorites(refs, presets, emptyUserPresets(), ['t1_strip']);
    expect(resolved).toHaveLength(0);
  });

  it('drops an effect ref when only CCT-only devices are selected', () => {
    const refs: FavoritePresetRef[] = [{ type: 'effect', id: 'rainbow' }];
    const presets = emptyPresets();
    presets.dynamic_effects.t2_bulb = [
      { id: 'rainbow', name: 'Rainbow' } as DynamicEffectPreset,
    ];
    const resolved = resolveFavorites(refs, presets, emptyUserPresets(), ['t2_cct']);
    expect(resolved).toHaveLength(0);
  });

  it('preserves order of favorites in result', () => {
    const refs: FavoritePresetRef[] = [
      { type: 'cct_sequence', id: 'c1' },
      { type: 'dynamic_scene', id: 'd1' },
    ];
    const presets = emptyPresets();
    presets.cct_sequences = [{ id: 'c1', name: 'C1' } as CCTSequencePreset];
    presets.dynamic_scenes = [{ id: 'd1', name: 'D1' } as DynamicScenePreset];
    const resolved = resolveFavorites(refs, presets, emptyUserPresets(), ['t2_bulb']);
    expect(resolved.map(r => r.ref.id)).toEqual(['c1', 'd1']);
  });

  it('with skipCompatibility, returns presets that would normally be filtered out', () => {
    // An effect ref whose preset lives on t2_bulb but the configured device is t1m only.
    // Normally this is filtered out by isPresetCompatible. With skipCompatibility it must pass through.
    const refs: FavoritePresetRef[] = [{ type: 'effect', id: 'rainbow' }];
    const presets = emptyPresets();
    presets.dynamic_effects.t2_bulb = [
      { id: 'rainbow', name: 'Rainbow' } as DynamicEffectPreset,
    ];

    const filtered = resolveFavorites(refs, presets, emptyUserPresets(), ['t1m']);
    expect(filtered).toHaveLength(0);

    const all = resolveFavorites(refs, presets, emptyUserPresets(), ['t1m'], {
      skipCompatibility: true,
    });
    expect(all).toHaveLength(1);
    expect(all[0].ref.id).toBe('rainbow');
    expect(all[0].deviceType).toBe('t2_bulb');
  });

  it('with skipCompatibility and empty deviceTypes, returns all matched preset types', () => {
    const refs: FavoritePresetRef[] = [
      { type: 'effect', id: 'rainbow' },
      { type: 'segment_pattern', id: 'p1' },
      { type: 'cct_sequence', id: 'c1' },
      { type: 'segment_sequence', id: 's1' },
      { type: 'dynamic_scene', id: 'd1' },
    ];
    const presets = emptyPresets();
    presets.dynamic_effects.t2_bulb = [{ id: 'rainbow', name: 'Rainbow' } as DynamicEffectPreset];
    presets.segment_patterns = [{ id: 'p1', name: 'P1' } as SegmentPatternPreset];
    presets.cct_sequences = [{ id: 'c1', name: 'C1' } as CCTSequencePreset];
    presets.segment_sequences = [{ id: 's1', name: 'S1' } as SegmentSequencePreset];
    presets.dynamic_scenes = [{ id: 'd1', name: 'D1' } as DynamicScenePreset];

    // Without skipCompatibility, only universal preset types pass when no device types are present.
    const filtered = resolveFavorites(refs, presets, emptyUserPresets(), []);
    const filteredTypes = filtered.map(r => r.ref.type).sort();
    expect(filteredTypes).toEqual(['cct_sequence', 'dynamic_scene']);

    // With skipCompatibility, every matched preset comes back regardless of deviceTypes.
    const all = resolveFavorites(refs, presets, emptyUserPresets(), [], {
      skipCompatibility: true,
    });
    expect(all).toHaveLength(5);
    expect(all.map(r => r.ref.id)).toEqual(['rainbow', 'p1', 'c1', 's1', 'd1']);
  });
});
