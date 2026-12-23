import { afterEach, expect, it } from 'vitest';
import './pattern-editor';
import type { PatternEditor } from './pattern-editor';
import translations from '../translations/panel.en.json';

afterEach(() => document.body.replaceChildren());

it('shows the detected T2 strip size and uses it for the pattern grid', async () => {
  const editor = document.createElement('pattern-editor') as PatternEditor;
  editor.translations = translations;
  editor.t2StripSegmentCount = 18;
  editor.deviceContext = { deviceType: 't2_strip', hasSelection: true, zones: [] };
  document.body.append(editor);
  await editor.updateComplete;

  const picker = editor.shadowRoot!.querySelector('.form-field:last-child ha-selector') as HTMLElement & {
    selector: { select: { options: { value: string; label: string }[] } };
  };
  expect(picker.selector.select.options).toContainEqual({ value: 't2_strip', label: 'T2 Strip (18 segments)' });
  picker.dispatchEvent(new CustomEvent('value-changed', { detail: { value: 't2_strip' } }));
  await editor.updateComplete;

  const grid = editor.shadowRoot!.querySelector('segment-selector') as unknown as {
    maxSegments: number; turnOffUnspecified: boolean; requireTurnOffUnspecified: boolean;
  };
  expect(grid.maxSegments).toBe(18);
  expect(grid.turnOffUnspecified).toBe(true);
  expect(grid.requireTurnOffUnspecified).toBe(true);
});
