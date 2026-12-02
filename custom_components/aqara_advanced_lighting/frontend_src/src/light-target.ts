/**
 * Pure helpers for HA target values (entities, devices, areas, floors,
 * labels, exclude) stored by the panel, saved favorites and the card.
 */
import type { LightTarget, TargetFields } from './types';

const TARGET_KEYS = ['entity_id', 'device_id', 'area_id', 'floor_id', 'label_id'] as const;

function toList(value: unknown): string[] {
  if (typeof value === 'string') return value ? [value] : [];
  if (Array.isArray(value)) {
    return [...new Set(value.filter((v): v is string => typeof v === 'string' && v.length > 0))];
  }
  return [];
}

function normalizeFields(raw: Record<string, unknown>): TargetFields {
  const out: TargetFields = {};
  for (const key of TARGET_KEYS) {
    const list = toList(raw[key]);
    if (list.length) out[key] = list;
  }
  return out;
}

/** Normalize a picker value, a stored target or a legacy entity list. */
export function normalizeTarget(value: unknown): LightTarget {
  if (Array.isArray(value) || typeof value === 'string') {
    const ids = toList(value);
    return ids.length ? { entity_id: ids } : {};
  }
  if (!value || typeof value !== 'object') return {};
  const raw = value as Record<string, unknown>;
  const target: LightTarget = normalizeFields(raw);
  if (raw.exclude && typeof raw.exclude === 'object') {
    const exclude = normalizeFields(raw.exclude as Record<string, unknown>);
    if (Object.keys(exclude).length) target.exclude = exclude;
  }
  return target;
}

/** True when the target names an entity, device, area, floor or label. Exclude is ignored. */
export function hasAnyTarget(target: LightTarget | null | undefined): boolean {
  const normalized = normalizeTarget(target);
  return TARGET_KEYS.some((key) => (normalized[key]?.length ?? 0) > 0);
}

/** Fields to spread into service call data. */
export function targetServiceFields(target: LightTarget | null | undefined): Record<string, unknown> {
  return { ...normalizeTarget(target) };
}

export function directEntityIds(target: LightTarget | null | undefined): string[] {
  return normalizeTarget(target).entity_id ?? [];
}

export interface NamedTarget {
  kind: 'area' | 'floor' | 'label';
  id: string;
}

const NAMED_KINDS = { area_id: 'area', floor_id: 'floor', label_id: 'label' } as const;

/** The target is exactly one area, floor or label and nothing else. */
export function singleNamedTarget(target: LightTarget | null | undefined): NamedTarget | null {
  const normalized = normalizeTarget(target);
  if (normalized.exclude) return null;
  const keys = Object.keys(normalized);
  if (keys.length !== 1) return null;
  const key = keys[0] as keyof typeof NAMED_KINDS;
  if (!(key in NAMED_KINDS)) return null;
  const ids = normalized[key] ?? [];
  return ids.length === 1 ? { kind: NAMED_KINDS[key], id: ids[0]! } : null;
}

/** The target names only entities, with no device, area, floor, label or exclude. */
export function isEntityOnlyTarget(target: LightTarget | null | undefined): boolean {
  const normalized = normalizeTarget(target);
  const keys = Object.keys(normalized);
  return keys.length === 1 && keys[0] === 'entity_id';
}

export interface FavoriteNameLookups {
  entityName: (entityId: string) => string;
  areaName: (areaId: string) => string | undefined;
  floorName: (floorId: string) => string | undefined;
  countLabel: (count: number) => string;
}

/** Default name for a saved light favorite. */
export function defaultFavoriteName(
  target: LightTarget | null | undefined,
  count: number,
  lookups: FavoriteNameLookups,
): string {
  const direct = directEntityIds(target);
  if (isEntityOnlyTarget(target) && direct.length === 1) return lookups.entityName(direct[0]!);
  const named = singleNamedTarget(target);
  const namedName = named?.kind === 'area' ? lookups.areaName(named.id)
    : named?.kind === 'floor' ? lookups.floorName(named.id) : undefined;
  return namedName || lookups.countLabel(count);
}

/** Ordered equality of two ID lists. */
export function sameIds(a: readonly string[], b: readonly string[]): boolean {
  return a.length === b.length && a.every((id, i) => id === b[i]);
}
