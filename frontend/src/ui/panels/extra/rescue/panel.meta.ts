import type { PanelId, RegionId } from '../../../../layout/layout.config';
import { RescueAdapter } from '../../../../connect/panels/extra/RescueAdapter';

export const id: PanelId = 'rescue-dispatch';
export const component = RescueAdapter;
export const allowedRegions: readonly RegionId[] = ['floating', 'left'];
