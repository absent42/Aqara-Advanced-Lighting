import { render, type TemplateResult } from 'lit';
import { expect, it, vi } from 'vitest';
import { AqaraPanel } from './aqara-panel';
import type { HomeAssistant } from './types';

it('offers T2 Activate controls through a group without any saved presets', async () => {
  const panel = new AqaraPanel();
  const callService = vi.fn().mockResolvedValue(undefined);
  panel.hass = {
    callService,
    callApi: vi.fn().mockResolvedValue({ operations: [] }),
    states: {
      'light.group': { attributes: { entity_id: ['light.t2', 'light.t1'] } },
      'light.t2': { attributes: {} },
      'light.t1': { attributes: {} },
    },
  } as unknown as HomeAssistant;
  const view = panel as unknown as {
    _prefs: { state: { selectedEntities: string[] } };
    _supportedEntities: Map<string, { device_type: string }>;
    _getSelectedT2Strips(): string[];
    _renderT2StripControls(entities: string[]): TemplateResult;
  };
  view._prefs.state.selectedEntities = ['light.group'];
  view._supportedEntities = new Map([
    ['light.t2', { device_type: 't2_strip' }],
    ['light.t1', { device_type: 't1_strip' }],
  ]);

  const entities = view._getSelectedT2Strips();
  expect(entities).toEqual(['light.t2']);
  const container = document.createElement('div');
  render(view._renderT2StripControls(entities), container);

  function button(label: string) {
    return [...container.querySelectorAll<HTMLElement>('ha-button')].find(
      element => element.textContent?.trim() === label
    )!;
  }

  expect(button('Breathing')).toBeDefined();
  expect(button('Red and blue zones')).toBeDefined();
  button('Start Running').click();
  await vi.waitFor(() => expect(callService).toHaveBeenCalledWith(
    'aqara_advanced_lighting', 'set_music_sync', {
      entity_id: ['light.t2'], enabled: true, audio_effect: 'running',
    }
  ));
});
