import type { PanelComponentProps } from '../../../ui/panels/PlaceholderPanel';
import { AssetIntegrityPanel } from '../../../ui/panels/core/asset-integrity';
import { connectRuntime } from '../../runtime';
import { mapAssetIntegrityProps } from './mappers';

export function AssetIntegrityAdapter({ panelId }: PanelComponentProps) {
  connectRuntime.store.useStore((s) => s.clock.tick);
  const frame = connectRuntime.store.getFrame();
  return <AssetIntegrityPanel {...mapAssetIntegrityProps(frame)} testId={`panel-${panelId}`} />;
}
