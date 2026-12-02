/**
 * Aqara Preset Favorites — Card configuration types and migrations.
 *
 * This module owns the card config shape and any backward-compatibility
 * shims that translate older configs into the current schema. Both the
 * card element and its editor element import from here so the source of
 * truth lives in one place.
 */

import type { LightTarget } from './types';
import {
  directEntityIds,
  hasAnyTarget,
  isEntityOnlyTarget,
  normalizeTarget,
  targetServiceFields,
} from './light-target';

export type CardLayout = 'grid' | 'compact-grid' | 'list' | 'hero' | 'carousel';

export interface AqaraFavoritesCardConfig {
  type: string;
  target?: LightTarget;
  // Legacy, read when target selects nothing
  entity?: string;
  // Legacy, read when target selects nothing; written for entity-only targets
  entities?: string[];
  title?: string;

  // Phase 2 - curation
  preset_ids?: string[];

  // Phase 2 - layout
  layout?: CardLayout;
  columns?: number;
  show_names?: boolean;
  highlight_user_presets?: boolean;

  // Phase 2 - brightness override
  brightness_override?: boolean;
  brightness_override_position?: 'header' | 'footer';

  // Deprecated - migrated on read
  compact?: boolean;
}

/**
 * Apply backward-compatibility normalizations to a card config.
 * Returns the original object reference if no migration was needed;
 * otherwise returns a new object with the migrated fields. Does not
 * mutate the input.
 *
 * Phase 2 migration: legacy `compact: true` config (without explicit
 * `layout`) is treated as `layout: 'compact-grid'` so existing cards
 * keep working after the layout enum is introduced.
 *
 * Legacy `entity` and `entities` are mapped to `target` when `target` selects
 * nothing, so the stub's `target: {}` does not hide entities added in YAML.
 */
export function normalizeCardConfig(config: AqaraFavoritesCardConfig): AqaraFavoritesCardConfig {
  let result = config;
  if (result.compact === true && result.layout === undefined) {
    result = { ...result, layout: 'compact-grid' };
  }
  if (!hasAnyTarget(result.target) && (result.entity || result.entities?.length)) {
    const ids = result.entities?.length ? result.entities : [result.entity!];
    result = { ...result, target: normalizeTarget(ids) };
  }
  return result;
}

/**
 * Store a target on the config. Entity-only targets also keep `entities` so
 * the card still loads after a downgrade to 1.3.x; target wins when both exist.
 */
export function withCardTarget(
  config: AqaraFavoritesCardConfig,
  target: LightTarget,
): AqaraFavoritesCardConfig {
  const normalized = normalizeTarget(target);
  const next: AqaraFavoritesCardConfig = { ...config, target: normalized };
  delete next.entity;
  if (isEntityOnlyTarget(normalized)) {
    next.entities = directEntityIds(normalized);
  } else {
    delete next.entities;
  }
  return next;
}

/** Normalize and validate a card config; throws when no target is set. */
export function validateCardConfig(
  config: AqaraFavoritesCardConfig,
  errorMessage: string,
): AqaraFavoritesCardConfig {
  const normalized = normalizeCardConfig(config);
  if (!hasAnyTarget(normalized.target)) throw new Error(errorMessage);
  return normalized;
}

/** Service data for stopping a running preset on the card's target. */
export function cardStopServiceData(
  target: LightTarget,
  operationType: string,
): Record<string, unknown> {
  const data: Record<string, unknown> = { ...targetServiceFields(target) };
  // All stop services except segment_sequence support restore_state
  if (operationType !== 'segment_sequence') data.restore_state = true;
  return data;
}

/**
 * Returns true when the configured layout uses the preset grid (so layout-
 * grid-only fields like `columns` apply). Treats `undefined` as grid (the
 * default when no layout is set). Convenience helper for runtime code in
 * Chunk 9.
 */
export function isGridLayout(layout: CardLayout | undefined): boolean {
  return layout === 'grid' || layout === 'compact-grid' || layout === undefined;
}

/**
 * Apply a new layout choice to a card config, also dropping the deprecated
 * `compact` field if present. Used by the editor when the user explicitly
 * picks a layout. Returns a new object; does not mutate the input.
 */
export function setCardLayout(
  config: AqaraFavoritesCardConfig,
  layout: CardLayout | undefined,
): AqaraFavoritesCardConfig {
  const next = { ...config };
  if (layout === undefined) {
    delete (next as Record<string, unknown>).layout;
  } else {
    next.layout = layout;
  }
  if (next.compact !== undefined) {
    delete (next as Record<string, unknown>).compact;
  }
  return next;
}
