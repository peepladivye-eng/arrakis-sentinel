import type { PanelId, RegionId } from '../../../../layout/layout.config';
import { LedgerAuditAdapter } from '../../../../connect/panels/extra/LedgerAuditAdapter';

export const id: PanelId = 'ledger-editor';
export const component = LedgerAuditAdapter;
export const allowedRegions: readonly RegionId[] = ['right', 'overlay'];
