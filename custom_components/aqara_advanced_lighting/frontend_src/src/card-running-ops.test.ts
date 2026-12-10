import { describe, it, expect, vi, beforeEach, afterEach, type MockInstance } from 'vitest';
import { filterActivePresets, SerialGate, SubscriptionBinder, type RunningOperation } from './card-running-ops';

describe('filterActivePresets', () => {
  it('returns empty map for empty/undefined operations', () => {
    expect(filterActivePresets(undefined, ['light.x']).size).toBe(0);
    expect(filterActivePresets([], ['light.x']).size).toBe(0);
  });

  it('matches effect operations via singular entity_id', () => {
    const ops: RunningOperation[] = [
      { type: 'effect', entity_id: 'light.x', preset_id: 'p1' },
    ];
    const m = filterActivePresets(ops, ['light.x']);
    expect(m.get('p1')).toBe('effect');
  });

  it('matches dynamic_scene operations via plural entity_ids', () => {
    const ops: RunningOperation[] = [
      { type: 'dynamic_scene', entity_ids: ['light.x', 'light.y'], preset_id: 'concert' },
    ];
    expect(filterActivePresets(ops, ['light.x']).get('concert')).toBe('dynamic_scene');
    expect(filterActivePresets(ops, ['light.y']).get('concert')).toBe('dynamic_scene');
    expect(filterActivePresets(ops, ['light.z']).has('concert')).toBe(false);
  });

  it('skips operations with no preset_id (e.g. music_sync)', () => {
    const ops: RunningOperation[] = [
      { type: 'music_sync', entity_id: 'light.x', preset_id: undefined } as RunningOperation,
    ];
    expect(filterActivePresets(ops, ['light.x']).size).toBe(0);
  });

  it('handles mixed effect + dynamic_scene operations on the same card', () => {
    const ops: RunningOperation[] = [
      { type: 'effect', entity_id: 'light.x', preset_id: 'rainbow' },
      { type: 'dynamic_scene', entity_ids: ['light.x'], preset_id: 'concert' },
    ];
    const m = filterActivePresets(ops, ['light.x']);
    expect(m.get('rainbow')).toBe('effect');
    expect(m.get('concert')).toBe('dynamic_scene');
    expect(m.size).toBe(2);
  });

  it('non-targeted entities filtered out for both shapes', () => {
    const ops: RunningOperation[] = [
      { type: 'effect', entity_id: 'light.other', preset_id: 'rainbow' },
      { type: 'dynamic_scene', entity_ids: ['light.other'], preset_id: 'concert' },
    ];
    expect(filterActivePresets(ops, ['light.x']).size).toBe(0);
  });
});

describe('SerialGate', () => {
  it('marks a request pending while busy and reports it once', async () => {
    const gate = new SerialGate();
    let release!: () => void;
    const first = gate.run(() => new Promise<void>((r) => { release = r; }));
    expect(gate.busy).toBe(true);
    expect(await gate.run(async () => {})).toBe(false);
    release();
    expect(await first).toBe(true);
    expect(gate.busy).toBe(false);
    expect(gate.takePending()).toBe(true);
    expect(gate.takePending()).toBe(false);
  });
  it('clears busy when the task throws', async () => {
    const gate = new SerialGate();
    await expect(gate.run(async () => { throw new Error('x'); })).rejects.toThrow('x');
    expect(gate.busy).toBe(false);
  });
});

describe('SubscriptionBinder', () => {
  let errorSpy: MockInstance<typeof console.error>;

  beforeEach(() => {
    errorSpy = vi.spyOn(console, 'error').mockImplementation(() => {});
  });

  afterEach(() => {
    errorSpy.mockRestore();
  });

  function setup() {
    const s = { ready: false, subscribed: false, subscribedIds: [] as string[], resolvedIds: [] as string[] };
    const subscribe = vi.fn(async () => {
      s.subscribed = true;
      s.subscribedIds = [...s.resolvedIds];
    });
    const binder = new SubscriptionBinder({
      isReady: () => s.ready,
      isSubscribed: () => s.subscribed,
      subscribedIds: () => s.subscribedIds,
      resolvedIds: () => s.resolvedIds,
      subscribe,
    });
    return { s, subscribe, binder };
  }

  it('retries a rebind requested while the first load runs', async () => {
    const { s, subscribe, binder } = setup();
    let finishLoad!: () => void;
    const load = binder.runExclusive(async () => {
      s.ready = true;
      await subscribe(); // subscribes on the still-empty resolved list
      await new Promise<void>((r) => { finishLoad = r; });
    });
    await new Promise((r) => setTimeout(r, 0));
    s.resolvedIds = ['light.a'];
    await binder.rebind(); // busy: recorded as pending
    expect(subscribe).toHaveBeenCalledTimes(1);
    finishLoad();
    await load;
    expect(subscribe).toHaveBeenCalledTimes(2);
    expect(s.subscribedIds).toEqual(['light.a']);
  });

  it('skips when already subscribed to the resolved list', async () => {
    const { s, subscribe, binder } = setup();
    Object.assign(s, { ready: true, subscribed: true, subscribedIds: ['light.a'], resolvedIds: ['light.a'] });
    await binder.rebind();
    expect(subscribe).not.toHaveBeenCalled();
  });

  it('resubscribes after a disconnect even when the list is unchanged', async () => {
    const { s, subscribe, binder } = setup();
    Object.assign(s, { ready: true, subscribed: false, subscribedIds: ['light.a'], resolvedIds: ['light.a'] });
    await binder.rebind();
    expect(subscribe).toHaveBeenCalledTimes(1);
  });

  it('waits for card data before subscribing', async () => {
    const { s, subscribe, binder } = setup();
    s.resolvedIds = ['light.a'];
    await binder.rebind();
    expect(subscribe).not.toHaveBeenCalled();
  });

  it('drains a pending rebind when the exclusive task throws', async () => {
    const { s, subscribe, binder } = setup();
    let failLoad!: () => void;
    const load = binder.runExclusive(async () => {
      s.ready = true;
      await new Promise<void>((r) => { failLoad = r; });
      throw new Error('load failed');
    });
    await new Promise((r) => setTimeout(r, 0));
    s.resolvedIds = ['light.a'];
    await binder.rebind();
    expect(subscribe).not.toHaveBeenCalled();
    failLoad();
    await expect(load).rejects.toThrow('load failed');
    expect(subscribe).toHaveBeenCalledTimes(1);
    expect(s.subscribedIds).toEqual(['light.a']);
    expect(binder.busy).toBe(false);
    expect(errorSpy).not.toHaveBeenCalled();
  });

  it('resolves, logs and drains a pending rebind when subscribe throws', async () => {
    const { s, subscribe, binder } = setup();
    s.ready = true;
    s.resolvedIds = ['light.a'];
    let failSubscribe!: () => void;
    const failure = new Error('subscribe failed');
    subscribe.mockImplementationOnce(async () => {
      await new Promise<void>((r) => { failSubscribe = r; });
      throw failure;
    });
    const first = binder.rebind();
    await new Promise((r) => setTimeout(r, 0));
    s.resolvedIds = ['light.b'];
    await binder.rebind();
    expect(subscribe).toHaveBeenCalledTimes(1);
    failSubscribe();
    await expect(first).resolves.toBeUndefined();
    expect(errorSpy).toHaveBeenCalledWith('SubscriptionBinder rebind failed', failure);
    expect(subscribe).toHaveBeenCalledTimes(2);
    expect(s.subscribedIds).toEqual(['light.b']);
    expect(binder.busy).toBe(false);
  });

  it('keeps the task error when the drained rebind also throws', async () => {
    const { s, subscribe, binder } = setup();
    const rebindFailure = new Error('subscribe failed');
    subscribe.mockImplementationOnce(async () => {
      throw rebindFailure;
    });
    let failLoad!: () => void;
    const load = binder.runExclusive(async () => {
      s.ready = true;
      await new Promise<void>((r) => { failLoad = r; });
      throw new Error('load failed');
    });
    await new Promise((r) => setTimeout(r, 0));
    s.resolvedIds = ['light.a'];
    await binder.rebind();
    failLoad();
    await expect(load).rejects.toThrow('load failed');
    expect(subscribe).toHaveBeenCalledTimes(1);
    expect(errorSpy).toHaveBeenCalledWith('SubscriptionBinder rebind failed', rebindFailure);
    expect(binder.busy).toBe(false);
  });
});
