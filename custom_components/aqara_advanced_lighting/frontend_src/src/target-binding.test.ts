import { describe, it, expect, vi, afterEach } from 'vitest';
import { TargetBinding, registryChanged, registrySnapshot, selectionEffects } from './target-binding';
import type { LightTarget } from './types';

function setup(opts: { target?: LightTarget; pickerElement?: string; withRegistryCallback?: boolean } = {}) {
  const host = { addController: vi.fn(), requestUpdate: vi.fn() } as any;
  let target: LightTarget = opts.target ?? { area_id: ['a'] };
  const fetch = vi.fn().mockResolvedValue({ entity_ids: ['light.a'], missing: {} });
  const onResolved = vi.fn();
  const onRegistryChanged = vi.fn();
  const binding = new TargetBinding(host, {
    fetch,
    getTarget: () => target,
    onResolved,
    onRegistryChanged: opts.withRegistryCallback === false ? undefined : onRegistryChanged,
    pickerElement: opts.pickerElement,
  });
  return { host, binding, fetch, onResolved, onRegistryChanged, setTarget: (t: LightTarget) => { target = t; } };
}

const hassWith = (registries: Partial<Record<'entities' | 'devices' | 'areas' | 'floors', object>>) =>
  ({ entities: {}, devices: {}, areas: {}, floors: {}, ...registries }) as any;

describe('registryChanged', () => {
  it('is false on the first snapshot and for identical objects', () => {
    const hass = hassWith({});
    expect(registryChanged(undefined, registrySnapshot(hass))).toBe(false);
    expect(registryChanged(registrySnapshot(hass), registrySnapshot(hass))).toBe(false);
  });
  it('is true when any registry object is replaced', () => {
    const hass = hassWith({});
    for (const key of ['entities', 'devices', 'areas', 'floors'] as const) {
      expect(registryChanged(registrySnapshot(hass), registrySnapshot({ ...hass, [key]: {} }))).toBe(true);
    }
  });
});

describe('selectionEffects', () => {
  const ok = { entityIds: ['light.a'], missing: {}, error: null, resolving: false };
  it('updates entities only when the list changed', () => {
    expect(selectionEffects(ok, 'load', ['light.a']).updateEntities).toBe(false);
    expect(selectionEffects(ok, 'load', []).updateEntities).toBe(true);
  });
  it('never updates entities after a failed resolve', () => {
    expect(selectionEffects({ ...ok, entityIds: [], error: 'failed' }, 'load', ['light.a']).updateEntities).toBe(false);
    expect(selectionEffects({ ...ok, entityIds: ['light.b'] }, 'registry', ['light.a']).updateEntities).toBe(true);
  });
  it('clears drafts only for a successful picker resolve', () => {
    expect(selectionEffects(ok, 'picker', []).clearDrafts).toBe(true);
    expect(selectionEffects(ok, 'favorite', []).clearDrafts).toBe(false);
    expect(selectionEffects(ok, 'registry', []).clearDrafts).toBe(false);
    expect(selectionEffects({ ...ok, error: 'failed' }, 'picker', []).clearDrafts).toBe(false);
  });
});

describe('TargetBinding', () => {
  afterEach(() => { vi.useRealTimers(); });

  it('does nothing before the host connects', () => {
    const { binding, fetch } = setup();
    binding.resolve('load');
    expect(binding.resolveIfTargetChanged('load')).toBe(false);
    expect(fetch).not.toHaveBeenCalled();
  });

  it('resolves and reports the reason', async () => {
    const { binding, fetch, onResolved } = setup();
    binding.hostConnected();
    binding.resolve('picker');
    await vi.waitFor(() => expect(onResolved).toHaveBeenCalled());
    expect(fetch).toHaveBeenCalledWith({ area_id: ['a'] });
    expect(onResolved.mock.calls[0]![1]).toBe('picker');
  });

  it('requests a render when a resolve starts and when it completes', async () => {
    const { binding, host, onResolved } = setup();
    binding.hostConnected();
    host.requestUpdate.mockClear();
    binding.resolve('picker');
    expect(binding.state.resolving).toBe(true);
    expect(host.requestUpdate).toHaveBeenCalledTimes(1);
    await vi.waitFor(() => expect(onResolved).toHaveBeenCalled());
    expect(binding.state.resolving).toBe(false);
    expect(host.requestUpdate).toHaveBeenCalledTimes(2);
  });

  it('resolveIfTargetChanged resolves once per target and again after reconnect', () => {
    const { binding, fetch, setTarget } = setup();
    binding.hostConnected();
    expect(binding.resolveIfTargetChanged('load')).toBe(true);
    expect(binding.resolveIfTargetChanged('load')).toBe(false);
    setTarget({ floor_id: ['f'] });
    expect(binding.resolveIfTargetChanged('load')).toBe(true);
    binding.hostDisconnected();
    binding.hostConnected();
    expect(binding.resolveIfTargetChanged('load')).toBe(true);
    expect(fetch).toHaveBeenCalledTimes(3);
  });

  it('re-resolves and refreshes favorites after a registry change, debounced', async () => {
    vi.useFakeTimers();
    const { binding, fetch, onRegistryChanged } = setup();
    binding.hostConnected();
    const hass = hassWith({});
    binding.hassChanged(hass);
    binding.hassChanged({ ...hass });
    expect(fetch).not.toHaveBeenCalled();
    binding.hassChanged({ ...hass, entities: {} });
    binding.hassChanged({ ...hass, areas: {} });
    await vi.advanceTimersByTimeAsync(499);
    expect(fetch).not.toHaveBeenCalled();
    expect(onRegistryChanged).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(1);
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(onRegistryChanged).toHaveBeenCalledTimes(1);
  });

  it('refreshes favorites even with no target selected', async () => {
    vi.useFakeTimers();
    const { binding, fetch, onRegistryChanged } = setup({ target: {} });
    binding.hostConnected();
    const hass = hassWith({});
    binding.hassChanged(hass);
    binding.hassChanged({ ...hass, devices: {} });
    await vi.advanceTimersByTimeAsync(500);
    expect(onRegistryChanged).toHaveBeenCalledTimes(1);
    expect(fetch).not.toHaveBeenCalled();
  });

  it('cancels pending work on disconnect', async () => {
    vi.useFakeTimers();
    const { binding, fetch, onRegistryChanged } = setup();
    binding.hostConnected();
    const hass = hassWith({});
    binding.hassChanged(hass);
    binding.hassChanged({ ...hass, floors: {} });
    binding.hostDisconnected();
    await vi.advanceTimersByTimeAsync(1000);
    expect(fetch).not.toHaveBeenCalled();
    expect(onRegistryChanged).not.toHaveBeenCalled();
  });

  it('hassChanged before connect does nothing', async () => {
    vi.useFakeTimers();
    const { binding, fetch, onRegistryChanged } = setup();
    const hass = hassWith({});
    expect(() => binding.hassChanged(hass)).not.toThrow();
    expect(() => binding.hassChanged({ ...hass, entities: {} })).not.toThrow();
    expect(() => binding.hassChanged(undefined)).not.toThrow();
    await vi.advanceTimersByTimeAsync(1000);
    expect(fetch).not.toHaveBeenCalled();
    expect(onRegistryChanged).not.toHaveBeenCalled();
  });

  it('reports a registry resolve with reason registry', async () => {
    vi.useFakeTimers();
    const { binding, onResolved } = setup();
    binding.hostConnected();
    const hass = hassWith({});
    binding.hassChanged(hass);
    binding.hassChanged({ ...hass, entities: {} });
    await vi.advanceTimersByTimeAsync(500);
    expect(onResolved).toHaveBeenCalledTimes(1);
    expect(onResolved.mock.calls[0]![1]).toBe('registry');
  });

  it('re-resolves after a registry change without onRegistryChanged', async () => {
    vi.useFakeTimers();
    const { binding, fetch, onRegistryChanged } = setup({ withRegistryCallback: false });
    binding.hostConnected();
    const hass = hassWith({});
    binding.hassChanged(hass);
    binding.hassChanged({ ...hass, devices: {} });
    await vi.advanceTimersByTimeAsync(500);
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(onRegistryChanged).not.toHaveBeenCalled();
  });

  it('detects a registry change made while disconnected', async () => {
    vi.useFakeTimers();
    const { binding, onRegistryChanged } = setup();
    binding.hostConnected();
    const hass = hassWith({});
    binding.hassChanged(hass);
    binding.hostDisconnected();
    binding.hostConnected();
    binding.hassChanged({ ...hass, areas: {} });
    await vi.advanceTimersByTimeAsync(499);
    expect(onRegistryChanged).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(1);
    expect(onRegistryChanged).toHaveBeenCalledTimes(1);
  });

  it('requests a render even when onResolved throws', async () => {
    const errorSpy = vi.spyOn(console, 'error').mockImplementation(() => {});
    try {
      const { binding, host, onResolved } = setup();
      onResolved.mockImplementation(() => { throw new Error('owner failed'); });
      binding.hostConnected();
      host.requestUpdate.mockClear();
      binding.resolve('picker');
      await vi.waitFor(() => expect(onResolved).toHaveBeenCalled());
      expect(host.requestUpdate).toHaveBeenCalledTimes(2);
    } finally {
      errorSpy.mockRestore();
    }
  });

  it('flags the picker ready when its element is already defined', async () => {
    const name = `test-picker-${Math.random().toString(36).slice(2)}`;
    customElements.define(name, class extends HTMLElement {});
    const { binding } = setup({ pickerElement: name });
    binding.hostConnected();
    await vi.waitFor(() => expect(binding.pickerReady).toBe(true));
  });

  it('waits for the picker element only once across reconnects', () => {
    const name = `test-picker-${Math.random().toString(36).slice(2)}`;
    const spy = vi.spyOn(customElements, 'whenDefined');
    try {
      const { binding } = setup({ pickerElement: name });
      binding.hostConnected();
      binding.hostDisconnected();
      binding.hostConnected();
      expect(spy.mock.calls.filter(([n]) => n === name)).toHaveLength(1);
    } finally {
      spy.mockRestore();
    }
  });

  it('flags the picker ready once its element is defined', async () => {
    const name = `test-picker-${Math.random().toString(36).slice(2)}`;
    const { binding, host } = setup({ pickerElement: name });
    binding.hostConnected();
    expect(binding.pickerReady).toBe(false);
    customElements.define(name, class extends HTMLElement {});
    await vi.waitFor(() => expect(binding.pickerReady).toBe(true));
    expect(host.requestUpdate).toHaveBeenCalled();
  });
});
