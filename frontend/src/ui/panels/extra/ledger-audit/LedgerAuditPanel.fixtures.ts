import type { LedgerAuditPanelProps } from './LedgerAuditPanel';

/** Seeded fixture for the kit page (not real ledger data). */
export function createLedgerAuditFixture(): LedgerAuditPanelProps {
  const blocks = [205, 206, 207, 208, 209].map((index) => ({
    index,
    tick: index + 1,
    hashShort: `${(index * 7919).toString(16).padStart(6, '0')}\u2026${(index * 104729).toString(16).slice(-4)}`,
    ok: index < 208,
    txs: [
      { index: 0, id: `T${index + 1}-0`, type: 'wage', fromId: 'OUT-05', toId: 'HRV-10', amountSol: 150.07 },
      { index: 1, id: `T${index + 1}-1`, type: 'water_purchase', fromId: 'OUT-05', toId: 'VEN-02', amountSol: 309.6 },
    ],
  }));
  return { blocks, headIndex: 209, firstBad: 208, live: true, selectedIndex: 208, isMock: true };
}
