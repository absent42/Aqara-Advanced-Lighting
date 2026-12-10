import { describe, it, expect } from 'vitest';
import {
  normalizeCardConfig,
  isGridLayout,
  setCardLayout,
  withCardTarget,
  validateCardConfig,
  cardStopServiceData,
  type AqaraFavoritesCardConfig,
} from './card-config';

describe('normalizeCardConfig', () => {
  it('returns the original reference when no migration is needed', () => {
    const config: AqaraFavoritesCardConfig = { type: 'aqara-card', target: { entity_id: ['light.x'] } };
    expect(normalizeCardConfig(config)).toBe(config);
  });

  it('returns the original reference when compact is false', () => {
    const config: AqaraFavoritesCardConfig = { type: 'aqara-card', target: { entity_id: ['light.x'] }, compact: false };
    expect(normalizeCardConfig(config)).toBe(config);
  });

  it('migrates compact: true (no layout) to layout: compact-grid', () => {
    const config: AqaraFavoritesCardConfig = { type: 'aqara-card', entity: 'light.x', compact: true };
    const result = normalizeCardConfig(config);
    expect(result).not.toBe(config); // new object
    expect(result.layout).toBe('compact-grid');
    expect(result.compact).toBe(true); // input still has it; not stripped here
  });

  it('does not migrate when layout is explicitly set even with compact: true', () => {
    const config: AqaraFavoritesCardConfig = { type: 'aqara-card', target: { entity_id: ['light.x'] }, compact: true, layout: 'list' };
    expect(normalizeCardConfig(config)).toBe(config);
    expect(config.layout).toBe('list');
  });

  it('preserves unknown fields (forward compatibility)', () => {
    const config = { type: 'aqara-card', entity: 'light.x', compact: true, custom_future_field: 42 } as any;
    const result = normalizeCardConfig(config);
    expect((result as any).custom_future_field).toBe(42);
  });
});

describe('isGridLayout', () => {
  it('returns true for undefined (default)', () => {
    expect(isGridLayout(undefined)).toBe(true);
  });

  it('returns true for grid and compact-grid', () => {
    expect(isGridLayout('grid')).toBe(true);
    expect(isGridLayout('compact-grid')).toBe(true);
  });

  it('returns false for non-grid layouts', () => {
    expect(isGridLayout('list')).toBe(false);
    expect(isGridLayout('hero')).toBe(false);
    expect(isGridLayout('carousel')).toBe(false);
  });
});

describe('setCardLayout', () => {
  it('sets layout and drops compact', () => {
    const config: AqaraFavoritesCardConfig = { type: 'aqara-card', entity: 'light.x', compact: true };
    const result = setCardLayout(config, 'list');
    expect(result.layout).toBe('list');
    expect(result.compact).toBeUndefined();
    expect(result).not.toBe(config); // non-mutating
  });

  it('clears layout when undefined', () => {
    const config: AqaraFavoritesCardConfig = { type: 'aqara-card', entity: 'light.x', layout: 'list' };
    const result = setCardLayout(config, undefined);
    expect(result.layout).toBeUndefined();
  });

  it('preserves other fields', () => {
    const config: AqaraFavoritesCardConfig = { type: 'aqara-card', entity: 'light.x', title: 'My Card', preset_ids: ['a', 'b'] };
    const result = setCardLayout(config, 'hero');
    expect(result.title).toBe('My Card');
    expect(result.preset_ids).toEqual(['a', 'b']);
  });
});

describe('normalizeCardConfig target mapping', () => {
  it('maps a legacy entity to target', () => {
    expect(normalizeCardConfig({ type: 'c', entity: 'light.x' }).target).toEqual({ entity_id: ['light.x'] });
  });
  it('maps legacy entities to target', () => {
    expect(normalizeCardConfig({ type: 'c', entities: ['light.a', 'light.b'] }).target)
      .toEqual({ entity_id: ['light.a', 'light.b'] });
  });
  it('keeps target when both are present', () => {
    const config = { type: 'c', entities: ['light.old'], target: { area_id: ['a'] } };
    expect(normalizeCardConfig(config).target).toEqual({ area_id: ['a'] });
  });
  it('treats a null target as absent', () => {
    const config = { type: 'c', entity: 'light.x', target: null } as any;
    expect(normalizeCardConfig(config).target).toEqual({ entity_id: ['light.x'] });
  });
  it('maps legacy entities over an empty stub target', () => {
    const config = { type: 'c', target: {}, entities: ['light.a'] };
    expect(normalizeCardConfig(config).target).toEqual({ entity_id: ['light.a'] });
    expect(validateCardConfig(config, 'err').target).toEqual({ entity_id: ['light.a'] });
  });
  it('maps a legacy entity over an empty stub target', () => {
    const config = { type: 'c', target: {}, entity: 'light.a' };
    expect(normalizeCardConfig(config).target).toEqual({ entity_id: ['light.a'] });
  });
  it('returns the original reference for an empty target with no legacy fields', () => {
    const config = { type: 'c', target: {}, entities: [] };
    expect(normalizeCardConfig(config)).toBe(config);
  });
  it('returns the original reference for a populated target with legacy fields', () => {
    const config = { type: 'c', target: { entity_id: ['light.a'] }, entities: ['light.a'] };
    expect(normalizeCardConfig(config)).toBe(config);
  });
  it('returns the original reference for a null target with no legacy fields', () => {
    const config = { type: 'c', target: null } as any;
    expect(normalizeCardConfig(config)).toBe(config);
  });
});

describe('validateCardConfig', () => {
  it('accepts a legacy entity and rejects an empty or exclude-only target', () => {
    expect(validateCardConfig({ type: 'c', entity: 'light.x' }, 'err').target).toEqual({ entity_id: ['light.x'] });
    expect(() => validateCardConfig({ type: 'c', target: {} }, 'err')).toThrow('err');
    expect(() => validateCardConfig({ type: 'c', target: { exclude: { entity_id: ['light.a'] } } }, 'err')).toThrow('err');
  });
});

describe('cardStopServiceData', () => {
  it('sends target fields, not a resolved list', () => {
    expect(cardStopServiceData({ area_id: ['a'] }, 'effect')).toEqual({ area_id: ['a'], restore_state: true });
    expect(cardStopServiceData({ area_id: ['a'] }, 'segment_sequence')).toEqual({ area_id: ['a'] });
  });
});

describe('withCardTarget', () => {
  it('writes entities for entity-only targets and clears entity', () => {
    const next = withCardTarget({ type: 'c', entity: 'light.x' }, { entity_id: ['light.a'] });
    expect(next.target).toEqual({ entity_id: ['light.a'] });
    expect(next.entities).toEqual(['light.a']);
    expect('entity' in next).toBe(false);
  });
  it('clears entities for other targets', () => {
    const next = withCardTarget({ type: 'c', entities: ['light.a'] }, { area_id: ['x'] });
    expect('entities' in next).toBe(false);
    expect(next.target).toEqual({ area_id: ['x'] });
  });
  it('normalizes a string entity_id', () => {
    const next = withCardTarget({ type: 'c' }, { entity_id: 'light.a' } as any);
    expect(next.target).toEqual({ entity_id: ['light.a'] });
    expect(next.entities).toEqual(['light.a']);
  });
});
