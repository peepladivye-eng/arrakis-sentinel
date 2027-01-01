/**
 * Backend connection configuration (AGENTS.md F4).
 *
 * tapeMode:
 *   'live'    – Connect to running world-service (:8001) + integrity-service (:8002) via WebSocket.
 *               If the world service cannot be reached, the app falls back to 'backend' replay.
 *   'backend' – Load the vendored real tapes from /tapes/*.json.gz (offline replay).
 *   'mock'    – Dev-only fallback: load seeded mock tapes from /tapes/mock-*.json.gz.
 *
 * Override per page load with ?source=live|replay|mock, or at build time with VITE_SOURCE.
 */
export type TapeMode = 'backend' | 'mock' | 'live';

const SOURCE_ALIASES: Record<string, TapeMode> = {
  live: 'live',
  replay: 'backend',
  tape: 'backend',
  backend: 'backend',
  mock: 'mock',
};

function resolveTapeMode(): TapeMode {
  const fromUrl =
    typeof window !== 'undefined' ? new URLSearchParams(window.location.search).get('source') : null;
  const requested = (fromUrl ?? import.meta.env.VITE_SOURCE ?? 'live').toLowerCase();
  return SOURCE_ALIASES[requested] ?? 'live';
}

const WORLD_PORT = 8001;
const INTEGRITY_PORT = 8002;
const WS_HOST = import.meta.env.VITE_API_HOST ?? 'localhost';

function trimTrailingSlash(url: string): string {
  return url.replace(/\/+$/, '');
}

function toWsUrl(httpUrl: string): string {
  return `${trimTrailingSlash(httpUrl).replace(/^http/, 'ws')}/ws`;
}

const worldRestUrl = trimTrailingSlash(
  import.meta.env.VITE_WORLD_URL ?? `http://${WS_HOST}:${WORLD_PORT}`,
);
const integrityRestUrl = trimTrailingSlash(
  import.meta.env.VITE_INTEGRITY_URL ?? `http://${WS_HOST}:${INTEGRITY_PORT}`,
);

export const backendConfig = {
  tapeMode: resolveTapeMode(),

  /** Give up on live and play the recorded run if the world service has not answered by then. */
  liveConnectTimeoutMs: 15000,

  // Live WebSocket endpoints
  worldWsUrl: toWsUrl(worldRestUrl),
  integrityWsUrl: toWsUrl(integrityRestUrl),

  // Live REST endpoints
  worldRestUrl,
  integrityRestUrl,

  // Static tape endpoints (backend/mock modes)
  worldTapeUrl: (policy: string): string => `/tapes/world-${policy}.json.gz`,
  integrityTapeUrl: (policy: string): string => `/tapes/integrity-${policy}.json.gz`,
  mockTapeUrl: (policy: string): string => `/tapes/mock-${policy}.json.gz`,
} as const;
