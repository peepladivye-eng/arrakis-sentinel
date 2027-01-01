import { extraCopy } from '../../../../config/copy/extra.en';
import { Badge, Panel } from '../../../primitives';

export type EvidencePolicyId = 'baseline' | 'sentinel_no_trust' | 'sentinel_full';

export interface EvidenceDiff {
  readonly mean: number;
  readonly lo: number;
  readonly hi: number;
  readonly significant: boolean;
}

export interface EvidenceRow {
  readonly id: string;
  readonly unit: string;
  readonly betterWhen: 'higher' | 'lower';
  readonly decimals: number;
  /** Means for baseline, sentinel_no_trust, sentinel_full (null when not measured). */
  readonly values: readonly [number | null, number | null, number | null];
  /** Sentinel + Trust minus baseline, paired over the same seeds. */
  readonly diff: EvidenceDiff | null;
}

export interface EvidenceRunItem {
  readonly id: string;
  readonly label: string;
  readonly value: string;
}

export interface EvidencePanelProps {
  readonly state: 'loading' | 'ready' | 'unavailable';
  readonly rows: readonly EvidenceRow[];
  readonly seeds?: { readonly first: number; readonly last: number; readonly count: number };
  readonly simDays?: number;
  readonly activePolicyId: EvidencePolicyId;
  readonly policyLabels: Readonly<Record<EvidencePolicyId, string>>;
  readonly thisRun?: { readonly tick: number; readonly items: readonly EvidenceRunItem[] };
  readonly className?: string;
}

const copy = extraCopy.extra.evidence;
const POLICIES: readonly EvidencePolicyId[] = ['baseline', 'sentinel_no_trust', 'sentinel_full'];

function fmt(value: number, decimals: number): string {
  return value.toLocaleString('en-US', { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
}

function signed(value: number, decimals: number): string {
  const s = fmt(Math.abs(value), decimals);
  if (Math.abs(value) < 10 ** -decimals / 2) return fmt(0, decimals);
  return value > 0 ? `+${s}` : `-${s}`;
}

function diffTone(row: EvidenceRow): 'trust' | 'threat' | 'muted' {
  if (!row.diff || !row.diff.significant) return 'muted';
  const better = row.betterWhen === 'higher' ? row.diff.mean > 0 : row.diff.mean < 0;
  return better ? 'trust' : 'threat';
}

const TONE_CLASS: Record<'trust' | 'threat' | 'muted', string> = {
  trust: 'text-trust',
  threat: 'text-threat',
  muted: 'text-text-dim',
};

export function EvidencePanel({
  state,
  rows,
  seeds,
  simDays,
  activePolicyId,
  policyLabels,
  thisRun,
  className = '',
}: EvidencePanelProps) {
  const action = (
    <Badge tone={state === 'ready' ? 'trust' : 'warn'} icon={state === 'ready' ? 'shield-check' : 'alert-triangle'}>
      {state === 'ready' ? extraCopy.extra.badges.measured : extraCopy.extra.badges.mock}
    </Badge>
  );
  const hasFraud = rows.some((r) => r.id === 'fraud_loss');

  return (
    <Panel title={copy.title} action={action} data-testid="panel-evidence" className={className}>
      <div className="flex flex-col gap-3">
        {state === 'ready' && seeds && (
          <p className="font-mono text-xs text-text-dim" data-testid="evidence-subtitle">
            {copy.subtitle(seeds.count, seeds.first, seeds.last, simDays ?? 7)}
          </p>
        )}
        {state !== 'ready' ? (
          <p className="font-sans text-sm text-text-dim" data-testid="evidence-state">
            {state === 'loading' ? copy.loading : copy.unavailable}
          </p>
        ) : (
          <div className="overflow-x-auto rounded border border-line">
            <table className="w-full border-collapse text-left font-mono text-xs" data-testid="evidence-table">
              <thead className="bg-surface-2 text-text-dim">
                <tr>
                  <th className="border-b border-line px-2 py-1.5 font-medium">{copy.kpiCol}</th>
                  {POLICIES.map((p) => (
                    <th
                      key={p}
                      className={`border-b border-line px-2 py-1.5 text-right font-medium ${p === activePolicyId ? 'text-trust' : ''}`}
                    >
                      {policyLabels[p]}
                    </th>
                  ))}
                  <th className="border-b border-line px-2 py-1.5 text-right font-medium">{copy.diffCol}</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => (
                  <tr key={row.id} data-testid={`evidence-row-${row.id}`} className="border-b border-line/50 last:border-b-0">
                    <td className="whitespace-nowrap px-2 py-1.5 text-text">
                      {copy.rows[row.id] ?? row.id}
                      {row.unit && <span className="text-text-dim"> ({row.unit})</span>}
                    </td>
                    {row.values.map((v, i) => (
                      <td
                        key={POLICIES[i]}
                        className={`px-2 py-1.5 text-right tabular-nums ${POLICIES[i] === activePolicyId ? 'bg-trust/8 text-text' : 'text-text'}`}
                      >
                        {v === null ? '—' : fmt(v, row.decimals)}
                      </td>
                    ))}
                    <td className={`whitespace-nowrap px-2 py-1.5 text-right tabular-nums ${TONE_CLASS[diffTone(row)]}`}>
                      {row.diff ? (
                        <span title={row.diff.significant ? copy.significant : copy.notSignificant}>
                          {signed(row.diff.mean, row.decimals)}{' '}
                          <span className="text-text-dim">
                            [{signed(row.diff.lo, row.decimals)}, {signed(row.diff.hi, row.decimals)}]
                          </span>
                        </span>
                      ) : (
                        '—'
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {thisRun && thisRun.items.length > 0 && (
          <div className="rounded border border-line bg-surface-2/40 px-3 py-2" data-testid="evidence-this-run">
            <div className="mb-1 font-mono text-xs text-text-dim">
              {copy.thisRun} · {policyLabels[activePolicyId]} · {copy.thisRunTick(thisRun.tick)}
            </div>
            <div className="flex flex-wrap gap-x-5 gap-y-1">
              {thisRun.items.map((item) => (
                <div key={item.id} className="flex items-baseline gap-1.5 font-mono text-xs">
                  <span className="text-text-dim">{item.label}</span>
                  <span className="tabular-nums text-text">{item.value}</span>
                </div>
              ))}
            </div>
          </div>
        )}
        <p className="font-sans text-xs text-text-dim">
          {copy.note}
          {hasFraud ? ` ${copy.fraudNote}` : ''}
        </p>
      </div>
    </Panel>
  );
}
