import { render, type TemplateResult } from 'lit';
import { expect, it, vi } from 'vitest';
import { AqaraPanel } from './aqara-panel';
import type { HomeAssistant } from './types';

it('routes each strip’s Music Sync controls through a mixed group', async () => {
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
    _getStripEntities(type: 't1_strip' | 't2_strip'): string[];
    _renderMusicSyncSection(type: 't1_strip' | 't2_strip'): TemplateResult;
  };
  view._prefs.state.selectedEntities = ['light.group'];
  view._supportedEntities = new Map([
    ['light.t2', { device_type: 't2_strip' }],
    ['light.t1', { device_type: 't1_strip' }],
  ]);

  expect(view._getStripEntities('t2_strip')).toEqual(['light.t2']);
  expect(view._getStripEntities('t1_strip')).toEqual(['light.t1']);
  const container = document.createElement('div');
  render(view._renderMusicSyncSection('t2_strip'), container);

  const pattern = container.querySelector<HTMLElement>('[aria-label="Alternating"]');
  expect(pattern).not.toBeNull();
  pattern!.click();
  render(view._renderMusicSyncSection('t2_strip'), container);
  const toggle = container.querySelector('ha-switch') as HTMLElement & { checked: boolean };
  toggle.checked = true;
  toggle.dispatchEvent(new Event('change'));
  await vi.waitFor(() => expect(callService).toHaveBeenCalledWith(
    'aqara_advanced_lighting', 'set_music_sync', {
      entity_id: ['light.t2'], enabled: true, audio_effect: 't2_alternating',
    }
  ));
});

it('applies a shared segment preset only to the device type of the clicked section', async () => {
  const panel = new AqaraPanel();
  const callService = vi.fn().mockResolvedValue(undefined);
  panel.hass = {
    callService,
    callApi: vi.fn().mockResolvedValue({ operations: [] }),
    states: { 'light.t2': { attributes: {} }, 'light.t1': { attributes: {} } },
  } as unknown as HomeAssistant;
  const view = panel as unknown as {
    _prefs: { state: { selectedEntities: string[]; selectedTarget: { entity_id: string[] } } };
    _supportedEntities: Map<string, { device_type: string; model_id: string }>;
    _activateSegmentPattern(
      preset: { id: string; name: string; segments: number[][]; device_types: string[] },
      type: string,
    ): Promise<void>;
  };
  const entities = ['light.t1', 'light.t2'];
  view._prefs.state.selectedEntities = entities;
  view._prefs.state.selectedTarget = { entity_id: entities };
  view._supportedEntities = new Map([
    ['light.t1', { device_type: 't1_strip', model_id: 'lumi.light.acn132' }],
    ['light.t2', { device_type: 't2_strip', model_id: 'lumi.models.4447_6212' }],
  ]);
  const preset = {
    id: 'segment_1', name: 'Preset 1', segments: [[255, 205, 213]],
    device_types: ['lumi.light.acn132', 'lumi.models.4447_6212'],
  };
  await view._activateSegmentPattern(preset, 't2_strip');
  expect(callService).toHaveBeenLastCalledWith(
    'aqara_advanced_lighting', 'set_segment_pattern',
    expect.objectContaining({ preset: 'segment_1', entity_id: ['light.t2'] }),
  );
  await view._activateSegmentPattern(preset, 't1_strip');
  expect(callService).toHaveBeenLastCalledWith(
    'aqara_advanced_lighting', 'set_segment_pattern',
    expect.objectContaining({ preset: 'segment_1', entity_id: ['light.t1'] }),
  );
});
