import type { Snapshot } from '../../../api/types';
import { extraCopy } from '../../../config/copy/extra.en';
import type {
  EvidencePanelProps,
  EvidencePolicyId,
  EvidenceRow,
  EvidenceRunItem,
} from '../../../ui/panels/extra/impact/EvidencePanel';

/** Shape of public/eval/impact.json (written by scripts/build-impact.ts). */
export interface ImpactFile {
  seeds: { first: number; last: number; count: number };
  ticksPerRun: number;
  rows: EvidenceRow[];
}

export const IMPACT_URL = '/eval/impact.json';
export const TICKS_PER_DAY = 96;

let cache: Promise<ImpactFile | null> | null = null;

export function loadImpact(): Promise<ImpactFile | null> {
  cache ??= fetch(IMPACT_URL)
    .then((res) => (res.ok ? (res.json() as Promise<ImpactFile>) : null))
    .then((data) => (data && Array.isArray(data.rows) ? data : null))
    .catch(() => null);
  return cache;
}

export const policyLabels = extraCopy.extra.impact.policies as Record<EvidencePolicyId, string>;
const m = extraCopy.extra.impact.metrics;

function fmtInt(v: number): string {
  return Math.round(v).toLocaleString('en-US');
}

export function mapThisRun(frame: Snapshot | null): EvidencePanelProps['thisRun'] {
  if (!frame) return undefined;
  const items: EvidenceRunItem[] = [
    { id: 'net', label: m.netProfit, value: `${fmtInt(frame.kpis_solari.net_profit)} SOL` },
    { id: 'spice', label: extraCopy.extra.evidence.rows.spice_delivered_t ?? 'Spice', value: `${fmtInt(frame.kpis.spice_delivered_t)} t` },
    { id: 'lost', label: m.harvestersLost, value: String(frame.kpis.harvesters_lost) },
    { id: 'short', label: extraCopy.extra.evidence.rows.water_shortage_hours ?? 'Shortage hours', value: frame.kpis.water_shortage_hours.toFixed(1) },
    { id: 'fraud', label: m.fraudLoss, value: `${fmtInt(frame.kpis.fraud_loss)} SOL` },
  ];
  return { tick: frame.tick, items };
}

