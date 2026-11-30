/// <reference types="vite/client" />
import { describe, it, expect } from 'vitest';
import {
  ALL_DEVICE_LABELS,
  DEVICE_LABELS,
  H1_EFFECTS,
  effectIconFile,
  h1DeviceLabel,
  normalizeH1SegmentCount,
} from './editor-constants';
import panelTranslations from '../translations/panel.en.json';

// Icon files shipped in frontend/icons, resolved at transform time.
const iconFiles = Object.keys(
  import.meta.glob('../../frontend/icons/*.svg', { query: '?raw', import: 'default' }),
).map(path => path.split('/').pop() ?? path);

describe('H1 Outdoor Lights editor constants', () => {
  it('lists h1_outdoor as a segment device type', () => {
    expect(DEVICE_LABELS.h1_outdoor).toContain('H1 Outdoor Lights');
    expect(ALL_DEVICE_LABELS.h1_outdoor).toBe(DEVICE_LABELS.h1_outdoor);
  });

  it('formats the pod-count label', () => {
    expect(h1DeviceLabel(35)).toBe('H1 Outdoor Lights (35 pods)');
  });

  it('normalises the backend segment_count', () => {
    expect(normalizeH1SegmentCount(undefined)).toBe(35);
    expect(normalizeH1SegmentCount(0)).toBe(35);
    expect(normalizeH1SegmentCount(-3)).toBe(35);
    expect(normalizeH1SegmentCount('20')).toBe(35);
    expect(normalizeH1SegmentCount(20)).toBe(20);
    expect(normalizeH1SegmentCount(20.7)).toBe(20);
    expect(normalizeH1SegmentCount(64)).toBe(64);
    expect(normalizeH1SegmentCount(100)).toBe(64);
  });

  it('has the backend effect values in order', () => {
    expect(H1_EFFECTS).toEqual([
      'breathing', 'candlelight', 'colorful', 'gradient', 'alternate_breathing',
      'forward_flow', 'reverse_flow', 'jump', 'celebration', 'bidirectional_celebration',
      'chase', 'reverse_chase', 'starry', 'bounce', 'meteor', 'reverse_meteor', 'stack',
    ]);
  });

  it('has an English label for every H1 effect', () => {
    const names = panelTranslations.effect_editor.h1_effect_names as Record<string, string>;
    for (const effect of H1_EFFECTS) {
      expect(names[effect], effect).toBeTruthy();
    }
    expect(names.breathing).toBe('Breathe');
    expect(names.candlelight).toBe('Candle');
  });

  it('maps H1 effects to existing icon files', () => {
    const existingIcons = new Set(iconFiles);
    expect(existingIcons.size).toBeGreaterThan(0);
    for (const effect of H1_EFFECTS) {
      expect(existingIcons.has(effectIconFile(effect)), effect).toBe(true);
    }
    // Existing effects keep their own icon
    expect(effectIconFile('rainbow1')).toBe('rainbow1.svg');
    expect(effectIconFile('flow1')).toBe('flow1.svg');
  });
});
