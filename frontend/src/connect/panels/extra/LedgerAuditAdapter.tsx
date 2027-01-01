import { useEffect, useMemo, useRef, useState } from 'react';
import { IntegrityLedgerClient, type LedgerBlockRecord } from '../../../api/integrityLedger';
import { backendConfig } from '../../../config/backend.config';
import { extraCopy } from '../../../config/copy/extra.en';
import type { PanelComponentProps } from '../../../ui/panels/PlaceholderPanel';
import {
  LedgerAuditPanel,
  type LedgerAuditBlock,
} from '../../../ui/panels/extra/ledger-audit/LedgerAuditPanel';
import { connectRuntime } from '../../runtime';

const VISIBLE_BLOCKS = 8;
const c = extraCopy.extra.ledgerAudit;

function shortHash(hash: string | undefined): string {
  if (!hash) return '\u2014';
  return hash.length > 14 ? `${hash.slice(0, 8)}\u2026${hash.slice(-4)}` : hash;
}

export function LedgerAuditAdapter({ panelId }: PanelComponentProps) {
  connectRuntime.store.useStore((s) => s.clock.tick);
  const frame = connectRuntime.store.getFrame();
  const live = connectRuntime.getSourceKind() === 'live';
  const isMock = connectRuntime.isActiveTapeMock();
  const client = useMemo(() => new IntegrityLedgerClient(backendConfig.integrityRestUrl), []);

  const [records, setRecords] = useState<LedgerBlockRecord[]>([]);
  const [selected, setSelected] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Server answer to the last verify/tamper/restore, valid until the stream moves past that tick.
  const [serverResult, setServerResult] = useState<{ firstBad: number | null; tick: number } | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);
  const inFlight = useRef(false);

  const headIndex = frame?.ledger_head.index ?? null;

  useEffect(() => {
    if (!live || headIndex === null || inFlight.current) return;
    inFlight.current = true;
    client
      .blocks(headIndex - VISIBLE_BLOCKS + 1, VISIBLE_BLOCKS)
      .then((rows) => {
        setRecords(rows);
        setError(null);
      })
      .catch((e: unknown) => setError(e instanceof Error ? e.message : String(e)))
      .finally(() => {
        inFlight.current = false;
      });
  }, [client, live, headIndex, refreshKey]);

  async function run(fn: () => Promise<{ first_bad: number | null }>) {
    setBusy(true);
    try {
      const res = await fn();
      setServerResult({ firstBad: res.first_bad, tick: frame?.tick ?? -1 });
      setMessage(c.verifiedAt(res.first_bad));
      setError(null);
      setRefreshKey((k) => k + 1);
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  const chainByIndex = new Map((frame?.chain ?? []).map((b) => [b.index, b]));
  const streamFirstBad = frame?.ledger_head.first_bad ?? null;
  const override = serverResult !== null && serverResult.tick === (frame?.tick ?? -1);
  const firstBad = override ? serverResult.firstBad : streamFirstBad;

  let blocks: LedgerAuditBlock[];
  if (live && records.length > 0) {
    blocks = records.map((r, i) => {
      const streamed = chainByIndex.get(r.index);
      const nextPrev = records[i + 1]?.prev_hash;
      return {
        index: r.index,
        tick: r.tick,
        hashShort: shortHash(streamed?.hash ?? r.hash ?? nextPrev),
        ok: override || !streamed ? firstBad === null || r.index < firstBad : streamed.ok,
        txs: r.txs.map((tx, txIndex) => ({
          index: txIndex,
          id: tx.id,
          type: tx.type,
          fromId: tx.from_id,
          toId: tx.to_id,
          amountSol: tx.amount_solari,
        })),
      };
    });
  } else {
    blocks = (frame?.chain ?? []).slice(-VISIBLE_BLOCKS).map((b) => ({
      index: b.index,
      tick: null,
      hashShort: shortHash(b.hash),
      ok: override ? firstBad === null || b.index < firstBad : b.ok,
      txs: null,
    }));
  }
  blocks = [...blocks].reverse();

  const canEdit = live && records.length > 0;

  return (
    <LedgerAuditPanel
      testId={`panel-${panelId}`}
      blocks={blocks}
      headIndex={headIndex}
      firstBad={firstBad}
      live={canEdit}
      busy={busy}
      message={message}
      error={live ? error : null}
      selectedIndex={selected ?? (canEdit ? (blocks[0]?.index ?? null) : null)}
      isMock={isMock}
      onSelectBlock={setSelected}
      onTamper={
        canEdit
          ? (block, tx, amount) => void run(() => client.tamper(block, tx, 'amount_solari', amount))
          : undefined
      }
      onVerify={() => void run(() => client.verify())}
      onRestore={() => void run(() => client.restore())}
    />
  );
}
