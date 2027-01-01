/**
 * LiveBackendSource - joins the world-service WebSocket (:8001/ws) and the
 * integrity-service WebSocket (:8002/ws) into a single merged Snapshot stream.
 *
 * The world snapshot is the primary stream. When an integrity frame arrives
 * it is merged with the last world frame using the same logic as joinFrames()
 * in backendTapes.ts (trust overlay + integrity KPIs + flagged_tx + ledger).
 *
 * Commands:
 * - The world service takes controls and injects over its WebSocket.
 * - The integrity service's WebSocket only sends; it takes controls and injects
 *   over REST with an `X-Role: planner` header. Every control is mirrored to it
 *   so both simulations stay on the same tick, and integrity-owned injects
 *   (fraud_burst, ledger_tamper) are routed to it instead of the world service.
 */
import type { Block, EntityBase, PolicyName, Snapshot, TapeMeta } from '../../api/types';
import { backendConfig } from '../../config/backend.config';
import { LiveSource, type LiveSourceOptions } from './LiveSource';
import type {
  ControlCommand,
  ErrorListener,
  FrameListener,
  SnapshotSource,
  SourceError,
  SourceStatus,
  StatusListener,
} from './types';

/** Inject types owned by the integrity service; everything else goes to the world service. */
export const INTEGRITY_EVENTS: ReadonlySet<string> = new Set(['fraud_burst', 'ledger_tamper']);

/** Scenario length used until the world service reports `ticks_total`. */
const DEFAULT_TOTAL_TICKS = 288;

/** Keep at most this many live frames for the timeline sparkline and trust history. */
const MAX_BUFFERED_FRAMES = 1000;

function isRecord(v: unknown): v is Record<string, unknown> {
  return typeof v === 'object' && v !== null && !Array.isArray(v);
}

function asNumber(v: unknown): number {
  return typeof v === 'number' ? v : 0;
}

export function normalizeWorldFrame(raw: unknown): Snapshot {
  if (!isRecord(raw)) return raw as Snapshot;

  // Zero-fill missing integrity KPIs so the frame always has the full contract shape.
  const rawKpis = isRecord(raw.kpis) ? raw.kpis : {};
  const kpis = {
    ...rawKpis,
    fraud_loss: rawKpis.fraud_loss ?? 0,
    flagged: rawKpis.flagged ?? 0,
    blocked: rawKpis.blocked ?? 0,
    escrow_held: rawKpis.escrow_held ?? 0,
    escrow_released: rawKpis.escrow_released ?? 0,
    escrow_frozen: rawKpis.escrow_frozen ?? 0,
  };

  // Pydantic serialises the `from` alias as `from_` in some modes.
  const shipments = Array.isArray(raw.shipments)
    ? raw.shipments.map((s) => {
        if (!isRecord(s)) return s;
        if ('from_' in s && !('from' in s)) {
          return { ...s, from: s['from_'] };
        }
        return s;
      })
    : [];

  // World frames don't carry integrity fields: add defaults so the store accepts them.
  return {
    ...(raw as Record<string, unknown>),
    kpis,
    shipments,
    flagged_tx: Array.isArray(raw.flagged_tx) ? raw.flagged_tx : [],
    ledger_head: isRecord(raw.ledger_head)
      ? raw.ledger_head
      : { index: 0, hash: 'live', ok: true, first_bad: null },
    chain: Array.isArray(raw.chain) ? raw.chain : [],
  } as unknown as Snapshot;
}

export function mergeIntegrity(
  world: Snapshot,
  integrity: Record<string, unknown> | null,
): Snapshot {
  if (!integrity) return world;

  // Overlay trust/status from integrity entities.
  const overlayMap = new Map<string, { trust: number; status: EntityBase['status'] }>();
  if (Array.isArray(integrity.entities)) {
    for (const e of integrity.entities) {
      if (isRecord(e) && typeof e.id === 'string') {
        overlayMap.set(e.id, {
          trust: asNumber(e.trust),
          status: (e.status as EntityBase['status']) ?? 'ok',
        });
      }
    }
  }

  const entities: EntityBase[] = world.entities.map((entity) => {
    const overlay = overlayMap.get(entity.id);
    if (!overlay) return entity;
    if (entity.status === 'lost' || entity.status === 'offline') return entity;
    return { ...entity, trust: overlay.trust, status: overlay.status };
  });

  const integrityKpis = isRecord(integrity.kpis)
    ? {
        fraud_loss: asNumber(integrity.kpis.fraud_loss),
        flagged: asNumber(integrity.kpis.flagged),
        blocked: asNumber(integrity.kpis.blocked),
        escrow_held: asNumber(integrity.kpis.escrow_held),
        escrow_released: asNumber(integrity.kpis.escrow_released),
        escrow_frozen: asNumber(integrity.kpis.escrow_frozen),
      }
    : {};

  // Integrity alerts first, dedup by id.
  const seenIds = new Set<string>();
  const integrityAlerts = Array.isArray(integrity.alerts)
    ? (integrity.alerts as Snapshot['alerts'])
    : [];
  const alerts = [...integrityAlerts, ...world.alerts].filter((a) => {
    if (seenIds.has(a.id)) return false;
    seenIds.add(a.id);
    return true;
  });

  return {
    ...world,
    entities,
    kpis: { ...world.kpis, ...integrityKpis },
    alerts,
    flagged_tx: Array.isArray(integrity.flagged_tx)
      ? (integrity.flagged_tx as Snapshot['flagged_tx'])
      : world.flagged_tx,
    ledger_head: isRecord(integrity.ledger_head)
      ? (integrity.ledger_head as unknown as Snapshot['ledger_head'])
      : world.ledger_head,
    chain: Array.isArray(integrity.chain) ? (integrity.chain as Block[]) : world.chain,
  };
}

/** Maps a frontend control to the action both backends understand (they share one vocabulary). */
export function toBackendControl(
  command: ControlCommand,
  currentTick: number,
): { action: string; value?: number | string } {
  if (command.action === 'step_back') {
    return { action: 'seek', value: Math.max(0, currentTick - 1) };
  }
  if (command.action === 'scrub') {
    return { action: 'seek', value: command.value ?? currentTick };
  }
  return { action: command.action, ...(command.value !== undefined ? { value: command.value } : {}) };
}

export interface LiveBackendSourceOptions {
  worldWsUrl?: string;
  integrityWsUrl?: string;
  integrityRestUrl?: string;
  fetchImpl?: typeof fetch;
  liveSourceOptions?: Partial<LiveSourceOptions>;
}

/**
 * Joins world WS + integrity WS into one merged SnapshotSource.
 * The world stream drives frames; integrity overlays are applied best-effort.
 */
export class LiveBackendSource implements SnapshotSource {
  readonly mode = 'live' as const;

  private readonly worldSource: LiveSource;
  private readonly integritySource: LiveSource;
  private readonly integrityRestUrl: string;
  private readonly fetchImpl: typeof fetch;

  private lastIntegrityFrame: Record<string, unknown> | null = null;
  private lastWorldFrame: Snapshot | null = null;
  private worldStatic: Record<string, unknown> | null = null;
  /** Frames indexed by tick; ticks before this client connected are holes. */
  private frameBuffer: Snapshot[] = [];

  private readonly frameListeners = new Set<FrameListener>();
  private readonly statusListeners = new Set<StatusListener>();
  private readonly errorListeners = new Set<ErrorListener>();

  private worldStatus: SourceStatus = 'idle';
  private worldError: SourceError | null = null;
  private integrityReachable = false;

  constructor(options: LiveBackendSourceOptions = {}) {
    const wsOpts = options.liveSourceOptions ?? {};
    this.integrityRestUrl = options.integrityRestUrl ?? backendConfig.integrityRestUrl;
    this.fetchImpl = options.fetchImpl ?? ((input, init) => fetch(input, init));

    this.worldSource = new LiveSource({
      ...wsOpts,
      url: options.worldWsUrl ?? backendConfig.worldWsUrl,
      skipValidation: true,
      onStatus: (s, e) => {
        this.worldStatus = s;
        this.worldError = e;
        for (const l of this.statusListeners) l(s, e);
      },
    });

    this.integritySource = new LiveSource({
      ...wsOpts,
      url: options.integrityWsUrl ?? backendConfig.integrityWsUrl,
      skipValidation: true,
      // Integrity connection failures are non-fatal: the world stream still works.
      onStatus: (s) => {
        this.integrityReachable = s === 'ready';
      },
    });

    this.worldSource.onFrame((raw) => {
      const snapshot = normalizeWorldFrame(raw);
      this.lastWorldFrame = snapshot;
      this.emit(mergeIntegrity(snapshot, this.lastIntegrityFrame), true);
    });

    this.integritySource.onFrame((raw) => {
      this.lastIntegrityFrame = raw as unknown as Record<string, unknown>;
      if (this.lastWorldFrame) {
        this.emit(mergeIntegrity(this.lastWorldFrame, this.lastIntegrityFrame), false);
      }
    });

    this.worldSource.onError((e) => {
      for (const l of this.errorListeners) l(e);
    });
  }

  private emit(frame: Snapshot, fromWorld: boolean): void {
    const tick = Math.max(0, Math.trunc(frame.tick));
    if (tick <= MAX_BUFFERED_FRAMES) {
      if (fromWorld && tick < this.frameBuffer.length - 1) {
        // A seek backwards (reset, scrub, policy replay) starts a new history from here.
        this.frameBuffer = this.frameBuffer.slice(0, tick);
      }
      this.frameBuffer[tick] = frame;
    }
    for (const l of this.frameListeners) l(frame);
  }

  async connect(): Promise<void> {
    // World static data (terrain grids, roster) via REST.
    try {
      const res = await this.fetchImpl(`${backendConfig.worldRestUrl}/api/world`);
      if (res.ok) {
        this.worldStatic = (await res.json()) as Record<string, unknown>;
      }
    } catch {
      // Non-fatal: terrain falls back to seeded grids.
    }

    const [world] = await Promise.allSettled([
      this.worldSource.connect(),
      this.integritySource.connect(),
    ]);
    if (world.status === 'rejected') {
      throw new Error(this.worldError?.message ?? 'World service connection failed');
    }
  }

  onFrame(listener: FrameListener): () => void {
    this.frameListeners.add(listener);
    return () => {
      this.frameListeners.delete(listener);
    };
  }

  onStatus(listener: StatusListener): () => void {
    this.statusListeners.add(listener);
    return () => {
      this.statusListeners.delete(listener);
    };
  }

  onError(listener: ErrorListener): () => void {
    this.errorListeners.add(listener);
    return () => {
      this.errorListeners.delete(listener);
    };
  }

  /** True once the integrity WebSocket has connected (its feed is optional). */
  isIntegrityConnected(): boolean {
    return this.integrityReachable;
  }

  private postIntegrity(path: string, body: Record<string, unknown>): void {
    void this.fetchImpl(`${this.integrityRestUrl}${path}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Role': 'planner' },
      body: JSON.stringify(body),
    }).catch(() => {
      // Integrity is optional; the world stream carries on.
    });
  }

  /** Send a control to both services so they stay on the same tick. */
  control(command: ControlCommand): void {
    const mapped = toBackendControl(command, this.lastWorldFrame?.tick ?? 0);
    this.worldSource.sendRaw({ type: 'control', ...mapped });
    this.postIntegrity('/api/control', mapped);
  }

  /** Route an inject to the service that owns the event type. */
  inject(eventType: string, params: Record<string, unknown>): void {
    if (INTEGRITY_EVENTS.has(eventType)) {
      this.postIntegrity('/api/inject', { type: eventType, params });
      return;
    }
    this.worldSource.sendRaw({ type: 'inject', event: eventType, params });
  }

  getBounds() {
    if (!this.lastWorldFrame) return null;
    const meta = this.getMeta();
    if (!meta) return null;
    const total = this.lastWorldFrame.ticks_total ?? DEFAULT_TOTAL_TICKS;
    return {
      meta,
      totalTicks: total,
      minTick: 0,
      maxTick: total,
      policy: this.lastWorldFrame.policy as PolicyName,
    };
  }

  getMeta(): TapeMeta | null {
    if (!this.lastWorldFrame) return null;
    return {
      seed: this.lastWorldFrame.seed,
      policy: this.lastWorldFrame.policy as PolicyName,
      ticks: this.lastWorldFrame.ticks_total ?? DEFAULT_TOTAL_TICKS,
      tape_hash: 'live',
      service: 'world',
    };
  }

  getWorld(): Record<string, unknown> | null {
    return this.worldStatic;
  }

  /**
   * Frames received so far, indexed by tick like a recorded tape. Live history starts
   * whenever this client connected, so earlier ticks are holes (undefined).
   */
  getFrames(): readonly Snapshot[] {
    return this.frameBuffer;
  }

  getStatus(): SourceStatus {
    return this.worldStatus;
  }

  getError(): SourceError | null {
    return this.worldError;
  }

  close(): void {
    this.worldSource.close();
    this.integritySource.close();
    this.frameListeners.clear();
    this.statusListeners.clear();
    this.errorListeners.clear();
  }
}

/** Factory used by createConnectRuntime. */
export function createLiveBackendSource(options?: LiveBackendSourceOptions): LiveBackendSource {
  return new LiveBackendSource(options);
}
