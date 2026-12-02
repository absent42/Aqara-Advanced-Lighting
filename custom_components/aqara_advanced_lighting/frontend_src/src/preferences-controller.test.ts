import { describe, it, expect, vi } from 'vitest';
import { PreferencesController } from './preferences-controller';

function make(prefs: Record<string, unknown>) {
  const host = { addController: vi.fn(), requestUpdate: vi.fn() } as any;
  const controller = new PreferencesController(host);
  const callApi = vi.fn((method: string, path: string) => {
    if (method === 'GET' && path.endsWith('user_preferences')) return Promise.resolve(prefs);
    return Promise.resolve({});
  });
  return { controller, hass: { callApi } as any, callApi };
}

describe('PreferencesController selected target', () => {
  it('loads selected_target and restores the active favorite', async () => {
    const { controller, hass } = make({ selected_target: { area_id: ['a'] }, selected_entities: [], active_favorite_id: 'f1' });
    await controller.load(hass);
    expect(controller.state.selectedTarget).toEqual({ area_id: ['a'] });
    expect(controller.state.activeFavoriteId).toBe('f1');
  });

  it('derives the target from legacy selected_entities', async () => {
    const { controller, hass } = make({ selected_entities: ['light.a'], active_favorite_id: null });
    await controller.load(hass);
    expect(controller.state.selectedTarget).toEqual({ entity_id: ['light.a'] });
    expect(controller.state.selectedEntities).toEqual(['light.a']);
  });

  it('leaves the active favorite unset when target and entities are empty', async () => {
    const { controller, hass } = make({ selected_target: {}, selected_entities: [], active_favorite_id: 'f1' });
    await controller.load(hass);
    expect(controller.state.selectedTarget).toEqual({});
    expect(controller.state.selectedEntities).toEqual([]);
    expect(controller.state.activeFavoriteId).toBeNull();
  });

  it('saves selected_target', async () => {
    const { controller, hass, callApi } = make({});
    controller.state.selectedTarget = { floor_id: ['f'] };
    controller.save(hass, true);
    const body = callApi.mock.calls.find(([m]) => m === 'PUT')![2];
    expect(body.selected_target).toEqual({ floor_id: ['f'] });
  });
});
