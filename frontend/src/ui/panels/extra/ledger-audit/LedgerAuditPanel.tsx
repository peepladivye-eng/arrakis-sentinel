import { useState } from 'react';
import { extraCopy } from '../../../../config/copy/extra.en';
import { Badge, Panel } from '../../../primitives';

export interface LedgerAuditTx {
  readonly index: number;
  readonly id: string;
  readonly type: string;
  readonly fromId: string | null;
  readonly toId: string | null;
  readonly amountSol: number;
}

export interface LedgerAuditBlock {
  readonly index: number;
  readonly tick: number | null;
  readonly hashShort: string;
  readonly ok: boolean;
  /** null when only block hashes are known (recorded replay). */
  readonly txs: readonly LedgerAuditTx[] | null;
}

export interface LedgerAuditPanelProps {
  readonly blocks: readonly LedgerAuditBlock[];
  readonly headIndex: number | null;
  readonly firstBad: number | null;
  readonly live: boolean;
  readonly busy?: boolean;
  readonly message?: string | null;
  readonly error?: string | null;
  readonly selectedIndex?: number | null;
  readonly isMock?: boolean;
  readonly onSelectBlock?: (index: number) => void;
  readonly onTamper?: (blockIndex: number, txIndex: number, amountSol: number) => void;
  readonly onVerify?: () => void;
  readonly onRestore?: () => void;
  readonly testId?: string;
  readonly className?: string;
}

const c = extraCopy.extra.ledgerAudit;

function TxRow({
  tx,
  editable,
  busy,
  onTamper,
}: {
  tx: LedgerAuditTx;
  editable: boolean;
  busy: boolean;
  onTamper?: (txIndex: number, amountSol: number) => void;
}) {
  const [draft, setDraft] = useState(String(tx.amountSol));
  const changed = Number(draft) !== tx.amountSol && Number.isFinite(Number(draft));
  return (
    <li className="grid grid-cols-[1fr_auto] items-center gap-2 rounded border border-line bg-surface-1 px-2 py-1.5 font-mono text-xs">
      <div className="min-w-0">
        <div className="truncate text-text">
          {tx.id} <span className="text-text-dim">{tx.type}</span>
        </div>
        <div className="truncate text-text-dim">
          {tx.fromId ?? '\u2014'} {'\u2192'} {tx.toId ?? '\u2014'}
        </div>
      </div>
      {editable ? (
        <div className="flex items-center gap-1">
          <input
            aria-label={`${c.amountLabel} ${tx.id}`}
            className="w-20 rounded border border-line bg-surface-2 px-1 py-0.5 text-right tabular-nums text-text"
            value={draft}
            inputMode="decimal"
            onChange={(e) => setDraft(e.target.value)}
          />
          <button
            type="button"
            disabled={!changed || busy}
            onClick={() => onTamper?.(tx.index, Number(draft))}
            className="rounded border border-threat/60 px-1.5 py-0.5 text-threat transition-colors duration-fast hover:bg-threat/20 disabled:cursor-not-allowed disabled:border-line disabled:text-text-dim"
          >
            {c.tamperButton}
          </button>
        </div>
      ) : (
        <span className="tabular-nums text-text">{tx.amountSol.toFixed(2)}</span>
      )}
    </li>
  );
}

export function LedgerAuditPanel({
  blocks,
  headIndex,
  firstBad,
  live,
  busy = false,
  message = null,
  error = null,
  selectedIndex = null,
  isMock = false,
  onSelectBlock,
  onTamper,
  onVerify,
  onRestore,
  testId = 'panel-ledger-audit',
  className = 'h-full w-full',
}: LedgerAuditPanelProps) {
  const selected = blocks.find((b) => b.index === selectedIndex) ?? null;
  const action = (
    <div className="flex items-center gap-1.5">
      {isMock && <Badge tone="neutral">{extraCopy.extra.badges.mock}</Badge>}
      <Badge tone={live ? 'water' : 'neutral'}>{live ? c.liveBadge : c.readOnlyBadge}</Badge>
      <Badge
        tone={firstBad === null ? 'trust' : 'threat'}
        icon={firstBad === null ? 'shield-check' : 'shield-x'}
      >
        {firstBad === null ? c.intact : c.broken(firstBad)}
      </Badge>
    </div>
  );

  return (
    <Panel title={c.title} action={action} data-testid={testId} className={className}>
      <div className="flex flex-col gap-3">
        <div className="flex items-center justify-between font-mono text-xs text-text-dim">
          <span>{c.blocksHeading}</span>
          {headIndex !== null && (
            <span>
              {c.headLabel} #{headIndex}
            </span>
          )}
        </div>

        {blocks.length === 0 ? (
          <p className="font-mono text-xs text-text-dim" data-testid="ledger-audit-empty">
            {c.empty}
          </p>
        ) : (
          <ol className="flex flex-col gap-1" data-testid="ledger-audit-blocks">
            {blocks.map((b) => {
              const broken = !b.ok || (firstBad !== null && b.index >= firstBad);
              return (
                <li key={b.index}>
                  <button
                    type="button"
                    onClick={() => onSelectBlock?.(b.index)}
                    data-testid={`ledger-audit-block-${b.index}`}
                    className={`grid w-full grid-cols-[auto_1fr_auto] items-center gap-2 rounded border px-2 py-1 text-left font-mono text-xs transition-colors duration-fast ${
                      selectedIndex === b.index ? 'border-water bg-surface-2' : 'border-line bg-surface-1 hover:border-water'
                    }`}
                  >
                    <span className={broken ? 'text-threat' : 'text-trust'}>#{b.index}</span>
                    <span className="truncate text-text-dim">{b.hashShort}</span>
                    <span className={broken ? 'text-threat' : 'text-trust'}>
                      {broken ? extraCopy.extra.ledgerEditor.badges.tampered : extraCopy.extra.ledgerEditor.badges.valid}
                    </span>
                  </button>
                </li>
              );
            })}
          </ol>
        )}

        {live && (
          <section className="flex flex-col gap-1.5" aria-label={selected ? c.txHeading(selected.index) : c.selectHint}>
            {selected === null ? (
              <p className="font-mono text-xs text-text-dim">{c.selectHint}</p>
            ) : (
              <>
                <h3 className="font-mono text-xs uppercase tracking-wider text-text-dim">{c.txHeading(selected.index)}</h3>
                {selected.txs === null || selected.txs.length === 0 ? (
                  <p className="font-mono text-xs text-text-dim">{c.noTxs}</p>
                ) : (
                  <ul className="flex flex-col gap-1" data-testid="ledger-audit-txs">
                    {selected.txs.map((tx) => (
                      <TxRow
                        key={`${selected.index}-${tx.id}-${tx.amountSol}`}
                        tx={tx}
                        editable={onTamper !== undefined}
                        busy={busy}
                        onTamper={(txIndex, amount) => onTamper?.(selected.index, txIndex, amount)}
                      />
                    ))}
                  </ul>
                )}
              </>
            )}
          </section>
        )}

        {live && (
          <div className="flex gap-2">
            <button
              type="button"
              disabled={busy}
              onClick={onVerify}
              data-testid="ledger-audit-verify"
              className="flex-1 rounded border border-water/60 bg-water/10 px-2 py-1.5 font-mono text-xs text-water transition-colors duration-fast hover:bg-water/20 disabled:cursor-wait disabled:opacity-60"
            >
              {busy ? c.busy : c.verifyButton}
            </button>
            <button
              type="button"
              disabled={busy || firstBad === null}
              onClick={onRestore}
              data-testid="ledger-audit-restore"
              className="flex-1 rounded border border-trust/60 bg-trust/10 px-2 py-1.5 font-mono text-xs text-trust transition-colors duration-fast hover:bg-trust/20 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {c.restoreButton}
            </button>
          </div>
        )}

        {error ? (
          <p className="font-mono text-xs text-threat" role="alert">
            {c.error(error)}
          </p>
        ) : message ? (
          <p className="font-mono text-xs text-text" role="status">
            {message}
          </p>
        ) : null}
        <p className="font-sans text-xs text-text-dim">{live ? c.tamperNote : c.readOnlyNote}</p>
      </div>
    </Panel>
  );
}
