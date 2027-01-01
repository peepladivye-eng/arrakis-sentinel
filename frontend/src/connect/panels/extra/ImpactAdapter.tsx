import { useEffect, useState } from 'react';
import { connectCopy } from '../../../config/copy/connect.en';
import type { PanelComponentProps } from '../../../ui/panels/PlaceholderPanel';
import {
  EvidencePanel,
  type EvidencePanelProps,
  type EvidencePolicyId,
} from '../../../ui/panels/extra/impact/EvidencePanel';
import { loadImpact, mapThisRun, policyLabels, TICKS_PER_DAY, type ImpactFile } from './impactData';
import { IconButton } from '../../../ui/primitives';
import { connectRuntime } from '../../runtime';

export function ImpactAdapter({ panelId }: PanelComponentProps) {
  connectRuntime.store.useStore((s) => s.clock.tick);
  const activePolicy = connectRuntime.store.useStore((s) => s.policy.active);
  const [data, setData] = useState<ImpactFile | null | undefined>(undefined);

  useEffect(() => {
    let alive = true;
    void loadImpact().then((d) => {
      if (alive) setData(d);
    });
    return () => {
      alive = false;
    };
  }, []);

  const frame = connectRuntime.store.getFrame();
  const state: EvidencePanelProps['state'] = data === undefined ? 'loading' : data === null ? 'unavailable' : 'ready';

  return (
    <div data-testid={`panel-${panelId}`} className="relative h-full w-full">
      <div className="absolute right-3 top-3 z-10">
        <IconButton
          icon="close"
          label={connectCopy.connect.impact.closeLabel}
          variant="ghost"
          size="sm"
          onClick={() => connectRuntime.store.useStore.getState().setFlag('impactOpen', false)}
        />
      </div>
      <EvidencePanel
        state={state}
        rows={data?.rows ?? []}
        {...(data ? { seeds: data.seeds, simDays: Math.round(data.ticksPerRun / TICKS_PER_DAY) } : {})}
        activePolicyId={activePolicy as EvidencePolicyId}
        policyLabels={policyLabels}
        thisRun={mapThisRun(frame)}
        className="h-full w-full overflow-auto"
      />
    </div>
  );
}
