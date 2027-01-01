/**
 * REST client for the integrity service's hash-chained ledger.
 * All verification happens server-side; this only fetches and forwards requests.
 */

export interface LedgerTx {
  id: string;
  tick: number;
  type: string;
  from_id: string | null;
  to_id: string | null;
  quantity: number;
  unit_price: number;
  amount_solari: number;
}

export interface LedgerBlockRecord {
  index: number;
  tick: number;
  prev_hash: string;
  hash?: string;
  tx_digest: string;
  txs: LedgerTx[];
}

export interface LedgerVerifyResult {
  first_bad: number | null;
}

export class IntegrityLedgerClient {
  constructor(
    private readonly baseUrl: string,
    private readonly fetchImpl: typeof fetch = (input, init) => fetch(input, init),
  ) {}

  private async request<T>(path: string, init?: RequestInit): Promise<T> {
    const res = await this.fetchImpl(`${this.baseUrl}${path}`, init);
    if (!res.ok) {
      let detail = `${res.status}`;
      try {
        const body = (await res.json()) as { detail?: unknown };
        if (typeof body.detail === 'string') detail = body.detail;
      } catch {
        // keep the status code
      }
      throw new Error(detail);
    }
    return (await res.json()) as T;
  }

  private post<T>(path: string, body?: unknown): Promise<T> {
    return this.request<T>(path, {
      method: 'POST',
      // Ledger edits are a planner-only demo action on the integrity service.
      headers: { 'Content-Type': 'application/json', 'X-Role': 'planner' },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  }

  blocks(start: number, limit: number): Promise<LedgerBlockRecord[]> {
    return this.request<LedgerBlockRecord[]>(`/api/ledger?start=${Math.max(0, start)}&limit=${limit}`);
  }

  verify(): Promise<LedgerVerifyResult> {
    return this.post<LedgerVerifyResult>('/api/ledger/verify');
  }

  /** Change one field of a recorded transaction, then re-verify. Returns the first broken block. */
  tamper(block: number, tx: number, field: 'amount_solari', value: number): Promise<LedgerVerifyResult> {
    return this.post<LedgerVerifyResult>('/api/ledger/edit', { block, tx, field, value });
  }

  /** Restore every tampered block from the server's sealed copy. */
  restore(): Promise<LedgerVerifyResult> {
    return this.post<LedgerVerifyResult>('/api/ledger/acknowledge');
  }
}
