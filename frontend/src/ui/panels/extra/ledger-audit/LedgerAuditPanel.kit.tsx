import { useState } from 'react';
import { LedgerAuditPanel } from './LedgerAuditPanel';
import { createLedgerAuditFixture } from './LedgerAuditPanel.fixtures';

export function LedgerAuditKitEntry() {
  const fixture = createLedgerAuditFixture();
  const [selected, setSelected] = useState<number | null>(fixture.selectedIndex ?? null);
  return (
    <div className="max-w-[400px]">
      <LedgerAuditPanel {...fixture} selectedIndex={selected} onSelectBlock={setSelected} onTamper={() => undefined} />
    </div>
  );
}

export const id = 'extra-ledger-audit';
export const title = 'Extra: LedgerAudit';
export const order = 72;
export const component = LedgerAuditKitEntry;
