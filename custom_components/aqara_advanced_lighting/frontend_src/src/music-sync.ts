/**
 * Music sync (on-device audio-reactive mode) helpers.
 *
 * T1 Strip and H1 Outdoor Lights both support the `set_music_sync` service
 * but accept different `audio_effect` values. These pure helpers pick the
 * effect list to show for a selection and split service calls per device
 * type so each device only receives an effect it supports.
 */

export interface MusicSyncEffect {
  id: string;
  /** Icon filename in frontend/icons. */
  icon: string;
}

export const MUSIC_SYNC_EFFECTS: Record<string, MusicSyncEffect[]> = {
  t1_strip: [
    { id: 'random', icon: 'random.svg' },
    { id: 'blink', icon: 'blink.svg' },
    { id: 'rainbow', icon: 'rainbow.svg' },
    { id: 'wave', icon: 'wave.svg' },
  ],
  h1_outdoor: [
    { id: 'stretch', icon: 'random.svg' },
    { id: 'pulse', icon: 'breathing.svg' },
    { id: 'running', icon: 'flow1.svg' },
    { id: 'blink', icon: 'blink.svg' },
  ],
};

/** Device types that support music sync. */
export const MUSIC_SYNC_DEVICE_TYPES = Object.keys(MUSIC_SYNC_EFFECTS);

export function isMusicSyncDeviceType(deviceType: string | null | undefined): boolean {
  return !!deviceType && deviceType in MUSIC_SYNC_EFFECTS;
}

/**
 * Effects to show for the selected device types, in a stable order
 * (T1 Strip first, then H1), deduplicated by id.
 */
export function getMusicSyncEffects(deviceTypes: string[]): MusicSyncEffect[] {
  const seen = new Set<string>();
  const result: MusicSyncEffect[] = [];
  for (const dt of MUSIC_SYNC_DEVICE_TYPES) {
    if (!deviceTypes.includes(dt)) continue;
    for (const effect of MUSIC_SYNC_EFFECTS[dt] ?? []) {
      if (seen.has(effect.id)) continue;
      seen.add(effect.id);
      result.push(effect);
    }
  }
  return result;
}

/**
 * Return `effect` if the device type supports it, otherwise that
 * device type's first (default) music sync effect.
 */
export function resolveMusicSyncEffect(deviceType: string, effect: string): string {
  const effects = MUSIC_SYNC_EFFECTS[deviceType] ?? [];
  if (effects.some(e => e.id === effect)) return effect;
  return effects[0]?.id ?? effect;
}

export interface MusicSyncCall {
  entity_id: string[];
  audio_effect: string;
}

/**
 * Group music-sync-capable entities by device type and resolve the effect
 * per group. Entities of other device types are skipped.
 */
export function buildMusicSyncCalls(
  entities: Array<{ entityId: string; deviceType: string | null }>,
  effect: string,
): MusicSyncCall[] {
  const byType = new Map<string, string[]>();
  for (const { entityId, deviceType } of entities) {
    if (!deviceType || !isMusicSyncDeviceType(deviceType)) continue;
    const list = byType.get(deviceType) ?? [];
    list.push(entityId);
    byType.set(deviceType, list);
  }
  const calls: MusicSyncCall[] = [];
  for (const dt of MUSIC_SYNC_DEVICE_TYPES) {
    const ids = byType.get(dt);
    if (!ids?.length) continue;
    calls.push({ entity_id: ids, audio_effect: resolveMusicSyncEffect(dt, effect) });
  }
  return calls;
}
