import { describe, it, expect } from 'vitest';
import {
  normalizeTarget, hasAnyTarget, targetServiceFields, directEntityIds,
  singleNamedTarget, isEntityOnlyTarget, sameIds, defaultFavoriteName,
} from './light-target';

describe('normalizeTarget', () => {
  it('maps a legacy entity list', () => {
    expect(normalizeTarget(['light.a', 'light.b'])).toEqual({ entity_id: ['light.a', 'light.b'] });
  });
  it('coerces strings to lists and drops empty fields', () => {
    expect(normalizeTarget({ area_id: 'lounge', device_id: [], label_id: '' }))
      .toEqual({ area_id: ['lounge'] });
  });
  it('keeps a non-empty exclude and drops an empty one', () => {
    expect(normalizeTarget({ area_id: ['a'], exclude: { entity_id: 'light.x' } }))
      .toEqual({ area_id: ['a'], exclude: { entity_id: ['light.x'] } });
    expect(normalizeTarget({ area_id: ['a'], exclude: {} })).toEqual({ area_id: ['a'] });
  });
  it('returns an empty target for junk', () => {
    expect(normalizeTarget(undefined)).toEqual({});
    expect(normalizeTarget(42)).toEqual({});
    expect(normalizeTarget(null)).toEqual({});
  });
  it('drops non-string items', () => {
    expect(normalizeTarget([1, 'light.a', null])).toEqual({ entity_id: ['light.a'] });
    expect(normalizeTarget({ entity_id: [1, 'light.a', null] })).toEqual({ entity_id: ['light.a'] });
  });
  it('removes duplicates in first-seen order', () => {
    expect(normalizeTarget(['light.b', 'light.a', 'light.b'])).toEqual({ entity_id: ['light.b', 'light.a'] });
    expect(normalizeTarget({ area_id: ['y', 'x', 'y', 'x'] })).toEqual({ area_id: ['y', 'x'] });
  });
  it('drops an array-valued or string-valued exclude', () => {
    expect(normalizeTarget({ area_id: ['a'], exclude: ['light.x'] })).toEqual({ area_id: ['a'] });
    expect(normalizeTarget({ area_id: ['a'], exclude: 'light.x' })).toEqual({ area_id: ['a'] });
  });
  it('drops a nested exclude.exclude', () => {
    expect(normalizeTarget({
      area_id: ['a'],
      exclude: { entity_id: ['light.x'], exclude: { entity_id: ['light.y'] } },
    })).toEqual({ area_id: ['a'], exclude: { entity_id: ['light.x'] } });
  });
});

describe('hasAnyTarget', () => {
  it('ignores exclude', () => {
    expect(hasAnyTarget({ exclude: { entity_id: ['light.a'] } })).toBe(false);
    expect(hasAnyTarget({ floor_id: ['f'] })).toBe(true);
    expect(hasAnyTarget(undefined)).toBe(false);
  });
  it('is false for empty-string ids', () => {
    expect(hasAnyTarget({ entity_id: [''] })).toBe(false);
  });
});

describe('targetServiceFields', () => {
  it('returns the normalized fields including exclude', () => {
    expect(targetServiceFields({ area_id: ['a'], exclude: { entity_id: ['light.x'] } }))
      .toEqual({ area_id: ['a'], exclude: { entity_id: ['light.x'] } });
  });
});

describe('directEntityIds', () => {
  it('returns entity_id or an empty list', () => {
    expect(directEntityIds({ entity_id: ['light.a'], area_id: ['x'] })).toEqual(['light.a']);
    expect(directEntityIds({ area_id: ['x'] })).toEqual([]);
    expect(directEntityIds(undefined)).toEqual([]);
  });
  it('returns a copy, not the stored array', () => {
    const target = { entity_id: ['light.a'] };
    const ids = directEntityIds(target);
    expect(ids).not.toBe(target.entity_id);
    ids.push('light.b');
    expect(target.entity_id).toEqual(['light.a']);
  });
});

describe('singleNamedTarget', () => {
  it('detects one area, floor or label alone', () => {
    expect(singleNamedTarget({ area_id: ['a'] })).toEqual({ kind: 'area', id: 'a' });
    expect(singleNamedTarget({ floor_id: ['f'] })).toEqual({ kind: 'floor', id: 'f' });
    expect(singleNamedTarget({ label_id: ['l'] })).toEqual({ kind: 'label', id: 'l' });
  });
  it('returns null otherwise', () => {
    expect(singleNamedTarget({ area_id: ['a', 'b'] })).toBeNull();
    expect(singleNamedTarget({ area_id: ['a'], entity_id: ['light.x'] })).toBeNull();
    expect(singleNamedTarget({ area_id: ['a'], exclude: { entity_id: ['light.x'] } })).toBeNull();
    expect(singleNamedTarget({ device_id: ['d'] })).toBeNull();
  });
});

describe('isEntityOnlyTarget', () => {
  it('is true only for entity_id alone', () => {
    expect(isEntityOnlyTarget({ entity_id: ['light.a'] })).toBe(true);
    expect(isEntityOnlyTarget({ entity_id: ['light.a'], area_id: ['x'] })).toBe(false);
    expect(isEntityOnlyTarget({})).toBe(false);
    expect(isEntityOnlyTarget({ entity_id: ['light.a'], exclude: { entity_id: ['light.b'] } })).toBe(false);
  });
});

describe('sameIds', () => {
  it('compares in order', () => {
    expect(sameIds(['a', 'b'], ['a', 'b'])).toBe(true);
    expect(sameIds(['a', 'b'], ['b', 'a'])).toBe(false);
    expect(sameIds([], [])).toBe(true);
  });
});

describe('defaultFavoriteName', () => {
  const lookups = {
    entityName: (id: string) => `name:${id}`,
    areaName: (id: string) => (id === 'lounge' ? 'Lounge' : undefined),
    floorName: (id: string) => (id === 'upstairs' ? 'Upstairs' : undefined),
    countLabel: (count: number) => `${count} lights`,
  };

  it('uses the friendly name for one direct entity', () => {
    expect(defaultFavoriteName({ entity_id: ['light.a'] }, 1, lookups)).toBe('name:light.a');
  });

  it('uses the area name for a single area', () => {
    expect(defaultFavoriteName({ area_id: ['lounge'] }, 3, lookups)).toBe('Lounge');
  });

  it('uses the floor name for a single floor', () => {
    expect(defaultFavoriteName({ floor_id: ['upstairs'] }, 5, lookups)).toBe('Upstairs');
  });

  it('uses the count for a label, a device, a mix or an unnamed area', () => {
    expect(defaultFavoriteName({ label_id: ['l'] }, 2, lookups)).toBe('2 lights');
    expect(defaultFavoriteName({ device_id: ['d'] }, 1, lookups)).toBe('1 lights');
    expect(defaultFavoriteName({ entity_id: ['light.a'], area_id: ['lounge'] }, 4, lookups)).toBe('4 lights');
    expect(defaultFavoriteName({ entity_id: ['light.a'], exclude: { entity_id: ['light.b'] } }, 1, lookups)).toBe('1 lights');
    expect(defaultFavoriteName({ entity_id: ['light.a', 'light.b'] }, 2, lookups)).toBe('2 lights');
    expect(defaultFavoriteName({ area_id: ['gone'] }, 0, lookups)).toBe('0 lights');
  });
});
