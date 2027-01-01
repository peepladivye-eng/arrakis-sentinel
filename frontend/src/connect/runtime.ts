import type { PolicyName, Snapshot, TapeMeta } from '../api/types';
import { runtimeConfig } from '../config/runtime.config';
import { backendConfig } from '../config/backend.config';
import { createSentinelStore, type SentinelStoreBundle } from '../app/store';
import {
  buildBackendIntegrityTapeUrl,
  createBackendTapeSource,
  buildBackendWorldTapeUrl,
  createLiveBackendSource,
  TapeSource,
  type SnapshotSource,
} from '../app/source';
import type { Vec3Tuple } from '../scene/camera/cameraPaths.config';
import type { HeightSampler } from '../scene/entities/types';
import { cellToWorld } from '../scene/entities/coords';
import { terrainConfig } from '../config/terrain.config';
import type { TourClock } from '../tour/types';
import {
  createCameraDirectorState,
  getDirectorPath,
  resolveDirectorPathId,
  type CameraDirectorState,
} from './camera/cameraDirectorAdapter';
import { createTourController, type TourController } from './tour/tourController';

export interface CameraFlyRequest {
  position: Vec3Tuple;
  target: Vec3Tuple;
}

/** Where frames come from right now, for the source badge and the event dock. */
export type SourceKind = 'live' | 'replay' | 'mock';

export interface ConnectRuntime {
  store: SentinelStoreBundle;
  /** 'live' while connected to the services; 'replay' for recorded tapes (also after a live fallback). */
  getSourceKind: () => SourceKind;
  /** Set when live mode was requested but the services could not be reached. */
  getSourceNotice: () => string | null;
  /** Try to reconnect to the live services (after a fallback to replay). */
  retryLive: () => Promise<void>;
  getTapeUrl: (policy: PolicyName) => string;
  getActiveSource: () => SnapshotSource | null;
  getWorld: () => Record<string, unknown> | null;
  getMeta: () => TapeMeta | null;
  getFrames: () => readonly Snapshot[];
  isActiveTapeMock: () => boolean;
  loadPolicyTape: (policy: PolicyName) => Promise<void>;
  loadTapeUrl: (url: string, policy?: PolicyName) => Promise<void>;
  subscribeWorld: (listener: () => void) => () => void;
  cameraFocusRef: { current: CameraFlyRequest | null };
  cameraDirectorStateRef: { current: CameraDirectorState };
  shakeRef: { current: number };
  terrainSamplerRef: { current: HeightSampler };
  tour: TourController;
  playEventCamera: (eventTypeOrAlertId: string) => void;
  clearCameraOverride: () => void;
  getFocusedPanel: () => string | null;
  setFocusedPanel: (panelId: string | null) => void;
  subscribeFocusedPanel: (listener: () => void) => () => void;
  triggerShake: (durationSec: number) => void;
  setTerrainSampler: (sampler: HeightSampler) => void;
  focusCell: (cell: [number, number], distance?: number, height?: number) => void;
  focusEntity: (entityId: string) => boolean;
  setActiveSourceForTest: (source: SnapshotSource | null) => void;
  dispose: () => void;
}

export function buildMockTapeUrl(policy: PolicyName): string {
  return backendConfig.mockTapeUrl(policy);
}

export function buildBackendTapeUrls(policy: PolicyName): {
  worldUrl: string;
  integrityUrl: string;
} {
  return {
    worldUrl: buildBackendWorldTapeUrl(policy),
    integrityUrl: buildBackendIntegrityTapeUrl(policy),
  };
}

export function buildBackendTapeUrl(policy: PolicyName): string {
  return buildBackendWorldTapeUrl(policy);
}

export function isSameOriginTapeUrl(rawUrl: string): boolean {
  if (!rawUrl || !rawUrl.startsWith('/')) return false;
  if (rawUrl.startsWith('//')) return false;
  return !rawUrl.includes('..');
}

export interface CreateConnectRuntimeOptions {
  fetchImpl?: typeof fetch;
  initialPolicy?: PolicyName;
  baseTickIntervalMs?: number;
  getTapeUrl?: (policy: PolicyName) => string;
  tourClock?: TourClock;
}

/**
 * Creates the single wiring hub between TapeSource, the zustand store,
 * ref-driven 3D scene layers, camera rig flights, and presentational panels.
 * Policy tapes resolve through the dual-feed backend loader by default; the
 * seeded mock tapes stay reachable via ?tape= overrides and tests.
 */
export function createConnectRuntime(options: CreateConnectRuntimeOptions = {}): ConnectRuntime {
  // If a fetchImpl is injected (test override), use backend tape mode regardless of config.
  const requestedTapeMode = options.fetchImpl !== undefined ? 'backend' : backendConfig.tapeMode;
  // Live mode falls back to recorded tapes when the services cannot be reached.
  let effectiveTapeMode = requestedTapeMode;
  let sourceNotice: string | null = null;

  const getTapeUrl =
    options.getTapeUrl ??
    (effectiveTapeMode === 'mock'
      ? (policy: PolicyName) => buildMockTapeUrl(policy)
      : (policy: PolicyName) => buildBackendTapeUrl(policy));
  const worldListeners = new Set<() => void>();

  let activeSource: SnapshotSource | null = null;
  let lastWorldRef: Record<string, unknown> | null = null;

  const notifyWorldListeners = () => {
    const nextWorld = activeSource?.getWorld?.() ?? null;
    if (nextWorld !== lastWorldRef) {
      lastWorldRef = nextWorld;
      for (const listener of worldListeners) {
        listener();
      }
    }
  };

  const makeTapeSource = (url: string, initialTick?: number): TapeSource => {
    return new TapeSource({
      url,
      initialTick,
      fetchImpl: options.fetchImpl,
      baseTickIntervalMs: options.baseTickIntervalMs ?? runtimeConfig.mockTickIntervalMs,
    });
  };

  const makeBackendSource = (policy: PolicyName, initialTick?: number): TapeSource => {
    return createBackendTapeSource({
      policy,
      ...(initialTick !== undefined ? { initialTick } : {}),
      ...(options.fetchImpl !== undefined ? { fetchImpl: options.fetchImpl } : {}),
      ...(options.baseTickIntervalMs !== undefined
        ? { baseTickIntervalMs: options.baseTickIntervalMs }
        : {}),
    });
  };

  const makeLiveSource = (): SnapshotSource => {
    return createLiveBackendSource();
  };

  const store = createSentinelStore({
    initialPolicy: options.initialPolicy ?? 'sentinel_full',
    sourceFactory: (policy, targetTick) => {
      let source: SnapshotSource;
      if (effectiveTapeMode === 'live') {
        source = makeLiveSource();
      } else if (effectiveTapeMode === 'mock') {
        source = makeTapeSource(getTapeUrl(policy), targetTick);
      } else {
        source = makeBackendSource(policy, targetTick);
      }
      activeSource = source;
      source.onStatus?.((status) => {
        if (status === 'ready') {
          notifyWorldListeners();
        }
      });
      return source;
    },
  });

  const cameraFocusRef: { current: CameraFlyRequest | null } = { current: null };
  const cameraDirectorStateRef: { current: CameraDirectorState } = {
    current: createCameraDirectorState(),
  };
  const shakeRef: { current: number } = { current: 0 };
  const terrainSamplerRef: { current: HeightSampler } = { current: () => 0 };
  const focusListeners = new Set<() => void>();
  let focusedPanel: string | null = null;

  const setFocusedPanel = (panelId: string | null): void => {
    if (focusedPanel === panelId) return;
    focusedPanel = panelId;
    for (const listener of focusListeners) {
      listener();
    }
  };

  const playEventCamera = (eventTypeOrAlertId: string): void => {
    const path = getDirectorPath(eventTypeOrAlertId);
    cameraDirectorStateRef.current.eventActive = true;
    cameraDirectorStateRef.current.eventPathId = path.id;
    cameraDirectorStateRef.current.eventElapsedSec = 0;
    cameraDirectorStateRef.current.eventDurationSec = path.durationSec;
  };

  const clearCameraOverride = (): void => {
    cameraDirectorStateRef.current.tourActive = false;
    cameraDirectorStateRef.current.tourPathId = null;
    cameraDirectorStateRef.current.tourProgress = 0;
    cameraDirectorStateRef.current.eventActive = false;
    cameraDirectorStateRef.current.eventPathId = null;
    cameraDirectorStateRef.current.eventElapsedSec = 0;
  };

  const tour = createTourController(
    {
      getPolicy: () => store.useStore.getState().policy.active,
      setPolicy: (policy) => store.useStore.getState().setPolicy(policy),
      seekTick: (tick) => store.useStore.getState().seek(tick),
      setTourCamera: (cameraPath, progress) => {
        cameraDirectorStateRef.current.tourActive = true;
        cameraDirectorStateRef.current.tourPathId = resolveDirectorPathId(cameraPath);
        cameraDirectorStateRef.current.tourProgress = progress;
      },
      clearTourCamera: () => {
        cameraDirectorStateRef.current.tourActive = false;
        cameraDirectorStateRef.current.tourPathId = null;
        cameraDirectorStateRef.current.tourProgress = 0;
      },
      setFocusedPanel,
      setImpactOpen: (open) => store.useStore.getState().setFlag('impactOpen', open),
    },
    {
      clock: options.tourClock,
    },
  );

  const focusCell = (cell: [number, number], distance = 16, height = 14): void => {
    const gridSize = terrainConfig.grid.sourceSize;
    const [wx, wy, wz] = cellToWorld(cell[0], cell[1], gridSize, 0, terrainSamplerRef.current);
    cameraFocusRef.current = {
      target: [wx, wy + 0.6, wz],
      position: [wx + distance * 0.65, wy + height, wz + distance],
    };
  };

  const focusEntity = (entityId: string): boolean => {
    const frame = store.getFrame();
    const entity = frame?.entities.find((entry) => entry.id === entityId);
    if (!entity) return false;
    focusCell(entity.pos);
    return true;
  };

  const loadTapeUrl = async (url: string, policy?: PolicyName): Promise<void> => {
    const source = makeTapeSource(url);
    activeSource = source;
    source.onStatus?.((status) => {
      if (status === 'ready') {
        notifyWorldListeners();
      }
    });
    if (policy !== undefined) {
      store.useStore.setState((state) => ({
        policy: { ...state.policy, active: policy, loading: true },
      }));
    }
    try {
      await store.useStore.getState().attachSource(source);
      notifyWorldListeners();
    } finally {
      if (policy !== undefined) {
        store.useStore.setState((state) => ({
          policy: { ...state.policy, loading: false },
        }));
      }
    }
  };

  const setActivePolicy = (policy: PolicyName) => {
    store.useStore.setState((state) => ({
      policy: { ...state.policy, active: policy, loading: false },
    }));
  };

  /**
   * Attach to the shared live session without rewinding it: the services keep their
   * tick, speed and policy, and the store adopts the policy from the first frame.
   * If the world service is unreachable, fall back to the recorded tapes.
   */
  const connectLive = async (fallbackPolicy: PolicyName): Promise<void> => {
    const source = makeLiveSource();
    activeSource = source;
    source.onStatus?.((status) => {
      if (status === 'ready') notifyWorldListeners();
    });
    const unsubscribe = source.onFrame((frame) => {
      unsubscribe();
      setActivePolicy(frame.policy);
      notifyWorldListeners();
    });
    try {
      let timer: ReturnType<typeof setTimeout> | undefined;
      const timeout = new Promise<never>((_, reject) => {
        timer = setTimeout(
          () => reject(new Error('Live connection timed out')),
          backendConfig.liveConnectTimeoutMs,
        );
      });
      try {
        await Promise.race([store.useStore.getState().attachSource(source, { passive: true }), timeout]);
      } finally {
        clearTimeout(timer);
      }
      sourceNotice = null;
      notifyWorldListeners();
    } catch {
      unsubscribe();
      effectiveTapeMode = 'backend';
      sourceNotice = 'Live services unreachable: playing the recorded demo run.';
      store.useStore.getState().clearError();
      await store.useStore.getState().setPolicy(fallbackPolicy);
      notifyWorldListeners();
    }
  };

  const loadPolicyTape = async (policy: PolicyName): Promise<void> => {
    if (effectiveTapeMode === 'live') {
      if (activeSource?.mode === 'live') {
        // Same session, new policy: both services replay the same seed to the same tick.
        activeSource.control({ action: 'set_policy', value: policy });
        setActivePolicy(policy);
        notifyWorldListeners();
        return;
      }
      await connectLive(policy);
      return;
    }
    await store.useStore.getState().setPolicy(policy);
    notifyWorldListeners();
  };

  const retryLive = async (): Promise<void> => {
    if (requestedTapeMode !== 'live') return;
    effectiveTapeMode = 'live';
    await connectLive(store.useStore.getState().policy.active);
  };

  const isActiveTapeMock = (): boolean => {
    if (effectiveTapeMode === 'live') {
      // In live mode, only report non-mock once we actually have a live frame.
      const frame = store.getFrame();
      return frame === null;
    }
    const meta = activeSource?.getMeta?.() ?? null;
    const frame = store.getFrame();
    if (!meta && !frame) return true;
    if (meta?.service === 'mock') return true;
    if (meta?.label === 'MOCK') return true;
    if (meta?.mock === true) return true;
    if (frame?.preset?.name === 'MOCK') return true;
    return false;
  };

  return {
    store,
    getSourceKind: () =>
      effectiveTapeMode === 'live' ? 'live' : effectiveTapeMode === 'mock' ? 'mock' : 'replay',
    getSourceNotice: () => sourceNotice,
    retryLive,
    getTapeUrl,
    getActiveSource: () => activeSource,
    getWorld: () => activeSource?.getWorld?.() ?? null,
    getMeta: () => activeSource?.getMeta?.() ?? null,
    getFrames: () => activeSource?.getFrames?.() ?? [],
    isActiveTapeMock,
    loadPolicyTape,
    loadTapeUrl,
    subscribeWorld: (listener: () => void) => {
      worldListeners.add(listener);
      return () => {
        worldListeners.delete(listener);
      };
    },
    cameraFocusRef,
    cameraDirectorStateRef,
    shakeRef,
    terrainSamplerRef,
    tour,
    playEventCamera,
    clearCameraOverride,
    getFocusedPanel: () => focusedPanel,
    setFocusedPanel,
    subscribeFocusedPanel: (listener: () => void) => {
      focusListeners.add(listener);
      return () => {
        focusListeners.delete(listener);
      };
    },
    triggerShake: (durationSec: number) => {
      shakeRef.current = durationSec;
    },
    setTerrainSampler: (sampler: HeightSampler) => {
      terrainSamplerRef.current = sampler;
    },
    focusCell,
    focusEntity,
    setActiveSourceForTest: (source: SnapshotSource | null) => {
      activeSource = source;
      notifyWorldListeners();
    },
    dispose: () => {
      tour.dispose();
      focusListeners.clear();
      worldListeners.clear();
      store.dispose();
    },
  };
}

export const connectRuntime = createConnectRuntime();


