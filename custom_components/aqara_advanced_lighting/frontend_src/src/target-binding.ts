/**
 * Target wiring shared by the panel and the favorites card, kept out of the
 * elements so it can be unit tested: resolver ownership, registry-change
 * detection, a debounced registry callback, the picker-ready wait and the
 * keyed resolve the card uses.
 */
import type { ReactiveController, ReactiveControllerHost } from 'lit';
import type { HomeAssistant, LightTarget } from './types';
import { TargetResolver, type ResolveReason, type TargetResolverState } from './target-resolver';
import type { TargetResolutionResult } from './data-client/aqara-api';
import { sameIds } from './light-target';

const EMPTY_STATE: TargetResolverState = { entityIds: [], missing: {}, error: null, resolving: false };
const REGISTRY_DEBOUNCE_MS = 500;

export interface RegistrySnapshot {
  entities: unknown;
  devices: unknown;
  areas: unknown;
  floors: unknown;
}

export function registrySnapshot(hass: HomeAssistant): RegistrySnapshot {
  return { entities: hass.entities, devices: hass.devices, areas: hass.areas, floors: hass.floors };
}

/** HA replaces a registry object when it changes; the first snapshot never counts. */
export function registryChanged(previous: RegistrySnapshot | undefined, next: RegistrySnapshot): boolean {
  return previous !== undefined && (
    previous.entities !== next.entities || previous.devices !== next.devices
    || previous.areas !== next.areas || previous.floors !== next.floors
  );
}

/** What the panel does after a resolve completes. */
export function selectionEffects(
  state: TargetResolverState,
  reason: ResolveReason,
  currentEntityIds: readonly string[],
): { updateEntities: boolean; clearDrafts: boolean } {
  return {
    // A failed resolve keeps the current list
    updateEntities: state.error === null && !sameIds(state.entityIds, currentEntityIds),
    // Drafts block device type auto-set; only a successful picker change resets them
    clearDrafts: reason === 'picker' && state.error === null,
  };
}

export interface TargetBindingOptions {
  fetch: (target: LightTarget) => Promise<TargetResolutionResult>;
  getTarget: () => LightTarget;
  onResolved: (state: TargetResolverState, reason: ResolveReason) => void;
  /** Called debounced after a registry change, whether or not a target is selected. */
  onRegistryChanged?: () => void;
  /** Custom element to wait for; pickerReady turns true once it is defined. */
  pickerElement?: string;
}

export class TargetBinding implements ReactiveController {
  pickerReady = false;
  private _resolver?: TargetResolver;
  private _snapshot?: RegistrySnapshot;
  private _registryTimer?: ReturnType<typeof setTimeout>;
  private _requestedKey?: string;
  private _pickerWait?: Promise<void>;

  constructor(
    private readonly _host: ReactiveControllerHost,
    private readonly _options: TargetBindingOptions,
  ) {
    _host.addController(this);
  }

  hostConnected(): void {
    this._resolver = new TargetResolver(this._options.fetch, (state, reason) => {
      try {
        this._options.onResolved(state, reason);
      } finally {
        this._host.requestUpdate();
      }
    });
    // Forget the last request so a reconnect resolves again
    this._requestedKey = undefined;
    const element = this._options.pickerElement;
    if (element && !this._pickerWait) {
      this._pickerWait = customElements.whenDefined(element).then(() => {
        this.pickerReady = true;
        this._host.requestUpdate();
      });
    }
    // Runs willUpdate so the keyed resolve fires after a reconnect
    this._host.requestUpdate();
  }

  hostDisconnected(): void {
    this._resolver?.dispose();
    this._resolver = undefined;
    if (this._registryTimer !== undefined) {
      clearTimeout(this._registryTimer);
      this._registryTimer = undefined;
    }
  }

  get state(): TargetResolverState {
    return this._resolver?.state ?? EMPTY_STATE;
  }

  /** Resolve the current target now. No-op while disconnected. */
  resolve(reason: ResolveReason): void {
    if (!this._resolver) return;
    const target = this._options.getTarget();
    this._requestedKey = JSON.stringify(target);
    this._resolver.resolve(target, reason);
    // The resolver only reports completion; render the resolving flag now
    this._host.requestUpdate();
  }

  /** Resolve only when the target differs from the last one requested. Returns whether it resolved. */
  resolveIfTargetChanged(reason: ResolveReason): boolean {
    if (!this._resolver) return false;
    if (JSON.stringify(this._options.getTarget()) === this._requestedKey) return false;
    this.resolve(reason);
    return true;
  }

  /**
   * Call on every hass update. A registry change re-resolves and fires
   * onRegistryChanged, both debounced. Registry re-resolves do not render at
   * start, so warnings do not flicker. Ignored while disconnected; the
   * snapshot is kept so a change made meanwhile is caught on the next call.
   */
  hassChanged(hass: HomeAssistant | undefined): void {
    if (!hass || !this._resolver) return;
    const next = registrySnapshot(hass);
    const changed = registryChanged(this._snapshot, next);
    this._snapshot = next;
    if (!changed) return;
    this._resolver.resolveDebounced(this._options.getTarget(), 'registry', REGISTRY_DEBOUNCE_MS);
    const onRegistryChanged = this._options.onRegistryChanged;
    if (onRegistryChanged) {
      if (this._registryTimer !== undefined) clearTimeout(this._registryTimer);
      this._registryTimer = setTimeout(() => {
        this._registryTimer = undefined;
        onRegistryChanged();
      }, REGISTRY_DEBOUNCE_MS);
    }
  }
}
