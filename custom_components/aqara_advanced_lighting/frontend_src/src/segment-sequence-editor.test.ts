import { afterEach, expect, it } from 'vitest';
import './segment-sequence-editor';
import type { SegmentSequenceEditor } from './segment-sequence-editor';
import translations from '../translations/panel.en.json';

afterEach(() => document.body.replaceChildren());

it('offers the detected T2 segment count in the sequence editor', async () => {
  const editor = document.createElement('segment-sequence-editor') as SegmentSequenceEditor;
  editor.translations = translations;
  editor.t2StripSegmentCount = 18;
  editor.deviceContext = { deviceType: 't2_strip', hasSelection: true, zones: [] };
  document.body.append(editor);
  await editor.updateComplete;
  await editor.updateComplete;

  const picker = editor.shadowRoot!.querySelector('.form-field:last-child ha-selector') as HTMLElement & {
    selector: { select: { options: { value: string; label: string }[] } };
    value: string;
  };
  expect(picker.selector.select.options).toContainEqual({ value: 't2_strip', label: 'T2 Strip (18 segments)' });
  expect(picker.value).toBe('t2_strip');
});
