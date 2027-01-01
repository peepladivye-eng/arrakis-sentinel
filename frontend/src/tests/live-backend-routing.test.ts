// @vitest-environment node
import { describe, expect, it, vi } from 'vitest';
import { makeMockTapeData } from '../../scripts/fakeServer';
import { LiveBackendSource, toBackendControl } from '../app/source/LiveBackendSource';
import { mapWaterPanelProps } from '../connect/panels/core/mappers';
import { mapRescueDispatchProps } from '../connect/panels/extra/mappers';

class FakeSocket {
  readyState = 0;
  onopen: ((ev: Event) => void) | null = null;
  onmessage: ((ev: MessageEvent) => void) | null = null;
  onerror: ((ev: Event) => void) | null = null;
  onclose: ((ev: CloseEvent) => void) | null = null;
  readonly sent: string[] = [];
  constructor(readonly url: string) {}
  send(data: string): void {
    this.sent.push(data);
  }
  close(): void {
    this.readyState = 3;
    this.onclose?.({} as CloseEvent);
  }
  open(): void {
    this.readyState = 1;
    this.onopen?.({} as Event);
  }
}

async function connectedSource() {
  const sockets: FakeSocket[] = [];
  const fetchImpl = vi.fn<(input: RequestInfo | URL, init?: RequestInit) => Promise<Response>>(
    async () => new Response('{}', { status: 200 }),
  );
  const source = new LiveBackendSource({
    worldWsUrl: 'ws://world/ws',
    integrityWsUrl: 'ws://integrity/ws',
    integrityRestUrl: 'http://integrity',
    fetchImpl: fetchImpl as unknown as typeof fetch,
    liveSourceOptions: {
      reconnect: false,
      webSocketFactory: (url) => {
        const s = new FakeSocket(url);
        sockets.push(s);
        queueMicrotask(() => s.open());
        return s as unknown as WebSocket;
      },
    },
  });
  await source.connect();
  const world = sockets.find((s) => s.url.includes('world'));
  if (!world) throw new Error('world socket not opened');
  return { source, world, fetchImpl };
}

describe('live backend routing', () => {
  it('maps scrub and step-back to seek', () => {
    expect(toBackendControl({ action: 'scrub', value: 40 }, 100)).toEqual({ action: 'seek', value: 40 });
    expect(toBackendControl({ action: 'step_back' }, 0)).toEqual({ action: 'seek', value: 0 });
    expect(toBackendControl({ action: 'speed', value: 4 }, 5)).toEqual({ action: 'speed', value: 4 });
  });

  it('sends controls to both services, integrity with the planner role', async () => {
    const { source, world, fetchImpl } = await connectedSource();
    source.control({ action: 'play' });
    expect(JSON.parse(world.sent.at(-1) ?? '{}')).toEqual({ type: 'control', action: 'play' });
    const call = fetchImpl.mock.calls.find((c) => String(c[0]).endsWith('/api/control')) as unknown as
      | [string, RequestInit]
      | undefined;
    expect(call).toBeDefined();
    expect((call?.[1].headers as Record<string, string>)['X-Role']).toBe('planner');
    source.close();
  });

  it('routes fraud and tamper injects to integrity, world events to the world socket', async () => {
    const { source, world, fetchImpl } = await connectedSource();
    source.inject('fraud_burst', {});
    expect(fetchImpl.mock.calls.some((c) => String(c[0]).endsWith('/api/inject'))).toBe(true);
    expect(world.sent.some((m) => m.includes('fraud_burst'))).toBe(false);
    source.inject('storm_front', { intensity: 0.8 });
    expect(JSON.parse(world.sent.at(-1) ?? '{}')).toMatchObject({ type: 'inject', event: 'storm_front' });
    source.close();
  });
});

describe('panel mappers use real units', () => {
  const frame = makeMockTapeData({ ticks: 4 }).frames[3];
  if (!frame) throw new Error('fixture frame missing');

  it('reports water in kL and forecasts from capacity fractions', () => {
    const props = mapWaterPanelProps(frame, null, true);
    const outposts = frame.entities.filter((e) => e.kind === 'outpost');
    const tankKl = outposts.reduce((s, e) => s + (e.tank_l ?? 0), 0) / 1000;
    expect(props.reserveKl).toBeCloseTo(tankKl, 6);
    expect(props.forecastPoints?.[0]?.p50).toBeCloseTo(tankKl, 6);
    for (const o of props.outposts ?? []) expect(o.p10).toBeLessThanOrEqual(1);
  });

  it('shows no rescue target when the planner has none', () => {
    const quiet = { ...frame, rescue: { assignments: [], unsaved: [] } };
    expect(mapRescueDispatchProps(quiet, false).targetUnit).toBeNull();
    const busy = {
      ...frame,
      tick: 10,
      rescue: { assignments: [{ rescuer_id: 'R1', harvester_id: 'H1', eta: 6, tick: 8 }], unsaved: [] },
    };
    const props = mapRescueDispatchProps(busy, false);
    expect(props.dispatchStatus).toBe('en_route');
    expect(props.targetUnit?.etaMinutes).toBe(4 * 15);
  });
});
