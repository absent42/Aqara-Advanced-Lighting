import { describe, it, expect, vi, afterEach } from 'vitest';
import { TargetResolver, type TargetResolverState, type ResolveReason } from './target-resolver';
import { TargetResolveError, type TargetResolutionResult } from './data-client/aqara-api';
import type { LightTarget } from './types';

function deferred<T>() {
  let resolve!: (v: T) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

function setup(onChange?: (s: TargetResolverState, r: ResolveReason) => void) {
  const pending: Array<ReturnType<typeof deferred<TargetResolutionResult>>> = [];
  const fetch = vi.fn((_t: LightTarget) => {
    const d = deferred<TargetResolutionResult>();
    pending.push(d);
    return d.promise;
  });
  const calls: Array<[TargetResolverState, ResolveReason]> = [];
  const resolver = new TargetResolver(fetch, (s, r) => {
    calls.push([s, r]);
    onChange?.(s, r);
  });
  return { fetch, pending, calls, resolver };
}

const flush = () => new Promise((r) => setTimeout(r, 0));

describe('TargetResolver', () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it('applies a result and reports the reason', async () => {
    const { pending, calls, resolver } = setup();
    resolver.resolve({ area_id: ['a'] }, 'load');
    expect(resolver.state.resolving).toBe(true);
    pending[0]!.resolve({ entity_ids: ['light.a'], missing: {} });
    await flush();
    expect(calls).toEqual([[{ entityIds: ['light.a'], missing: {}, error: null, resolving: false }, 'load']]);
  });

  it('ignores a stale response', async () => {
    const { pending, calls, resolver } = setup();
    resolver.resolve({ area_id: ['a'] }, 'load');
    resolver.resolve({ area_id: ['b'] }, 'load');
    pending[1]!.resolve({ entity_ids: ['light.b'], missing: {} });
    pending[0]!.resolve({ entity_ids: ['light.a'], missing: {} });
    await flush();
    expect(calls).toHaveLength(1);
    expect(calls[0]![0].entityIds).toEqual(['light.b']);
  });

  it('keeps the previous list on error and sets the code', async () => {
    const { pending, calls, resolver } = setup();
    resolver.resolve({ area_id: ['a'] }, 'load');
    pending[0]!.resolve({ entity_ids: ['light.a'], missing: {} });
    await flush();
    resolver.resolve({ area_id: ['a'], exclude: { entity_id: ['light.a'] } }, 'picker');
    expect(resolver.state).toEqual({ entityIds: ['light.a'], missing: {}, error: null, resolving: true });
    pending[1]!.reject(new TargetResolveError('exclude_unsupported'));
    await flush();
    expect(calls[1]).toEqual([{ entityIds: ['light.a'], missing: {}, error: 'exclude_unsupported', resolving: false }, 'picker']);
    resolver.resolve({ area_id: ['c'] }, 'load');
    pending[2]!.reject(new Error('down'));
    await flush();
    expect(calls[2]![0]).toEqual({ entityIds: ['light.a'], missing: {}, error: 'failed', resolving: false });
  });

  it('maps invalid_target through', async () => {
    const { pending, calls, resolver } = setup();
    resolver.resolve({ area_id: ['a'] }, 'load');
    pending[0]!.reject(new TargetResolveError('invalid_target', 'bad'));
    await flush();
    expect(calls[0]![0].error).toBe('invalid_target');
  });

  it('reports picker when a picker request is superseded by a failing one', async () => {
    const { pending, calls, resolver } = setup();
    resolver.resolve({ area_id: ['a'] }, 'picker');
    resolver.resolve({ area_id: ['a'] }, 'registry');
    pending[1]!.reject(new Error('down'));
    pending[0]!.resolve({ entity_ids: ['light.a'], missing: {} });
    await flush();
    expect(calls).toEqual([[{ entityIds: [], missing: {}, error: 'failed', resolving: false }, 'picker']]);
  });

  it('reports failed when fetch throws synchronously', async () => {
    const calls: Array<[TargetResolverState, ResolveReason]> = [];
    const resolver = new TargetResolver(
      () => { throw new Error('sync'); },
      (s, r) => calls.push([s, r]),
    );
    expect(() => resolver.resolve({ area_id: ['a'] }, 'load')).not.toThrow();
    await flush();
    expect(calls).toEqual([[{ entityIds: [], missing: {}, error: 'failed', resolving: false }, 'load']]);
    expect(resolver.state.resolving).toBe(false);
  });

  it('catches a throwing onChange and keeps working', async () => {
    const errorSpy = vi.spyOn(console, 'error').mockImplementation(() => {});
    let throwNext = true;
    const { pending, calls, resolver } = setup(() => {
      if (throwNext) {
        throwNext = false;
        throw new Error('owner');
      }
    });
    resolver.resolve({ area_id: ['a'] }, 'load');
    pending[0]!.resolve({ entity_ids: ['light.a'], missing: {} });
    await flush();
    expect(errorSpy).toHaveBeenCalledWith('TargetResolver onChange failed', expect.any(Error));
    expect(resolver.state).toEqual({ entityIds: ['light.a'], missing: {}, error: null, resolving: false });
    expect(() => resolver.resolve({}, 'picker')).not.toThrow();
    resolver.resolve({ area_id: ['b'] }, 'load');
    pending[1]!.resolve({ entity_ids: ['light.b'], missing: {} });
    await flush();
    expect(calls.map(([s]) => s.entityIds)).toEqual([['light.a'], [], ['light.b']]);
  });

  it('resolves an empty target without a request and drops in-flight results', async () => {
    const { fetch, pending, calls, resolver } = setup();
    resolver.resolve({ area_id: ['a'] }, 'load');
    resolver.resolve({ exclude: { entity_id: ['light.a'] } }, 'picker');
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(calls).toEqual([[{ entityIds: [], missing: {}, error: null, resolving: false }, 'picker']]);
    pending[0]!.resolve({ entity_ids: ['light.a'], missing: {} });
    await flush();
    expect(calls).toHaveLength(1);
  });

  it('keeps the picker reason sticky across a superseding request', async () => {
    const { pending, calls, resolver } = setup();
    resolver.resolve({ area_id: ['a'] }, 'picker');
    resolver.resolve({ area_id: ['a'] }, 'registry');
    pending[1]!.resolve({ entity_ids: ['light.a'], missing: {} });
    await flush();
    expect(calls[0]![1]).toBe('picker');
    resolver.resolve({ area_id: ['a'] }, 'registry');
    pending[2]!.resolve({ entity_ids: ['light.a'], missing: {} });
    await flush();
    expect(calls[1]![1]).toBe('registry');
  });

  it('debounces, and resolve() cancels a pending debounce', () => {
    vi.useFakeTimers();
    const { fetch, resolver } = setup();
    resolver.resolveDebounced({ area_id: ['a'] }, 'registry', 500);
    resolver.resolveDebounced({ area_id: ['a'] }, 'registry', 500);
    vi.advanceTimersByTime(499);
    expect(fetch).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(fetch).toHaveBeenCalledTimes(1);
    resolver.resolveDebounced({ area_id: ['b'] }, 'registry', 500);
    resolver.resolve({ area_id: ['c'] }, 'picker');
    vi.advanceTimersByTime(1000);
    expect(fetch).toHaveBeenCalledTimes(2);
    expect(fetch).toHaveBeenLastCalledWith({ area_id: ['c'] });
  });

  it('drops late results after dispose', async () => {
    const { pending, calls, resolver } = setup();
    resolver.resolve({ area_id: ['a'] }, 'load');
    resolver.dispose();
    pending[0]!.resolve({ entity_ids: ['light.a'], missing: {} });
    await flush();
    expect(calls).toHaveLength(0);
  });

  it('cancels a pending debounce on dispose', () => {
    vi.useFakeTimers();
    const { fetch, resolver } = setup();
    resolver.resolveDebounced({ area_id: ['a'] }, 'registry', 500);
    resolver.dispose();
    vi.advanceTimersByTime(1000);
    expect(fetch).not.toHaveBeenCalled();
  });
});
