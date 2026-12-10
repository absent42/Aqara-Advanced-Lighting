/**
 * Keeps a target's resolved light list current. Only the latest request's
 * result is applied; a picker change stays reported as 'picker' even when a
 * later request supersedes it, so the panel still clears editor drafts.
 * onChange fires only when a request completes; owners that show the
 * resolving flag must request their own render after calling resolve().
 */
import type { LightTarget } from './types';
import { hasAnyTarget } from './light-target';
import { TargetResolveError, type TargetResolutionResult } from './data-client/aqara-api';

export type ResolveReason = 'picker' | 'favorite' | 'load' | 'registry';
export type ResolveErrorCode = 'exclude_unsupported' | 'invalid_target' | 'failed';

export interface TargetResolverState {
  entityIds: string[];
  missing: Record<string, string[]>;
  error: ResolveErrorCode | null;
  resolving: boolean;
}

export class TargetResolver {
  private _state: TargetResolverState = { entityIds: [], missing: {}, error: null, resolving: false };
  private _seq = 0;
  private _pickerPending = false;
  private _timer?: ReturnType<typeof setTimeout>;
  private _disposed = false;

  constructor(
    private readonly _fetch: (target: LightTarget) => Promise<TargetResolutionResult>,
    private readonly _onChange: (state: TargetResolverState, reason: ResolveReason) => void,
  ) {}

  get state(): TargetResolverState {
    return this._state;
  }

  resolve(target: LightTarget, reason: ResolveReason): void {
    this._clearTimer();
    if (this._disposed) return;
    if (reason === 'picker') this._pickerPending = true;
    const seq = ++this._seq;
    if (!hasAnyTarget(target)) {
      this._complete(seq, { entityIds: [], missing: {}, error: null, resolving: false }, reason);
      return;
    }
    this._state = { ...this._state, resolving: true };
    let request: Promise<TargetResolutionResult>;
    try {
      request = this._fetch(target);
    } catch (err) {
      request = Promise.reject(err);
    }
    request.then(
      (result) => this._complete(
        seq,
        { entityIds: result.entity_ids, missing: result.missing ?? {}, error: null, resolving: false },
        reason,
      ),
      (err: unknown) => this._complete(
        seq,
        { ...this._state, error: err instanceof TargetResolveError ? err.code : 'failed', resolving: false },
        reason,
      ),
    );
  }

  resolveDebounced(target: LightTarget, reason: ResolveReason, ms: number): void {
    this._clearTimer();
    if (this._disposed) return;
    this._timer = setTimeout(() => {
      this._timer = undefined;
      this.resolve(target, reason);
    }, ms);
  }

  dispose(): void {
    this._clearTimer();
    this._disposed = true;
  }

  private _complete(seq: number, next: TargetResolverState, reason: ResolveReason): void {
    if (this._disposed || seq !== this._seq) return;
    const effective: ResolveReason = this._pickerPending ? 'picker' : reason;
    this._pickerPending = false;
    this._state = next;
    try {
      this._onChange(next, effective);
    } catch (e) {
      console.error('TargetResolver onChange failed', e);
    }
  }

  private _clearTimer(): void {
    if (this._timer !== undefined) {
      clearTimeout(this._timer);
      this._timer = undefined;
    }
  }
}
