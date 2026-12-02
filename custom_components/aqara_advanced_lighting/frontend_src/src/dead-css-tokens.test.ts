/// <reference types="vite/client" />
import { describe, expect, it } from 'vitest';

// CSS custom properties Home Assistant's frontend no longer reads. Setting one
// silently does nothing, so a declaration is dead code and usually means the
// live token is missing. Entries ending in '-' are prefixes. Verified against
// the built frontend bundles (hass_frontend) of core 2027.1.0.dev0.
const DEAD_TOKENS = [
  // Replaced by --ha-icon-button-size in HA 2026.3 (frontend PR #29622)
  '--mdc-icon-button-size',
  // Removed in HA 2026.11; use the --ha-font-* theme variables
  '--mdc-typography-',
  // Removed in HA 2026.11; use --ha-list-* and --ha-row-item-*
  '--md-list-item-',
  // Removed in HA 2026.12; use --ha-list-* and --ha-row-item-*
  '--mdc-list-',
  // Removed in HA 2026.11; use --ha-icon-button-size and
  // --ha-outlined-icon-button-outline-color
  '--md-outlined-icon-button-',
  '--md-sys-color-outline',
  // Removed in HA 2026.11; use the --ha-*-chip-* equivalents
  '--md-sys-color-on-surface',
  '--md-assist-chip-',
  '--md-input-chip-',
  '--md-filter-chip-',
];

// Elements Home Assistant's frontend no longer defines. An undefined element
// renders as an empty inline box, so its content or label silently disappears.
const DEAD_ELEMENTS = [
  // Removed in HA 2025.4; use ha-spinner
  'ha-circular-progress',
  // Removed in HA 2026.11; ha-switch and ha-checkbox label themselves, or
  // wrap the control in a <label>
  'ha-formfield',
  // Removed in HA 2026.11; use ha-list-base with ha-list-item-base or
  // ha-list-item-button
  'ha-md-list',
  'ha-md-list-item',
  // Removed in HA 2026.12; use ha-list-base, ha-list-selectable and friends
  'ha-list',
  'ha-list-item',
  'ha-check-list-item',
  'ha-radio-list-item',
  'mwc-list',
  'mwc-list-item',
];

// Every component source file, read as text at transform time.
const sources = import.meta.glob('./**/*.ts', {
  query: '?raw',
  import: 'default',
  eager: true,
}) as Record<string, string>;

const componentSources = Object.entries(sources).filter(
  ([path]) => !path.endsWith('.test.ts'),
);

describe('dead Home Assistant CSS tokens', () => {
  it('scans the component sources', () => {
    expect(componentSources.length).toBeGreaterThan(0);
  });

  for (const token of DEAD_TOKENS) {
    it(`${token} is not declared anywhere`, () => {
      const offenders = componentSources
        .filter(([, text]) => text.includes(token))
        .map(([path]) => path);
      expect(offenders).toEqual([]);
    });
  }
});

describe('dead Home Assistant elements', () => {
  for (const tag of DEAD_ELEMENTS) {
    // Matches the opening tag only, so ha-list does not flag ha-list-base
    const openingTag = new RegExp(`<${tag}[\\s/>]`);
    it(`<${tag}> is not rendered anywhere`, () => {
      const offenders = componentSources
        .filter(([, text]) => openingTag.test(text))
        .map(([path]) => path);
      expect(offenders).toEqual([]);
    });
  }
});
