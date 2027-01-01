export type RegionId = 'top' | 'left' | 'right' | 'bottom' | 'floating' | 'overlay';

export type PanelId =
  // Original + main lane additions
  | 'top-bar'
  | 'threat-oracle'
  | 'water-ledger'
  | 'integrity'
  | 'timeline'
  | 'event-dock'
  | 'entity-card'
  | 'impact'
  | 'field-unit'
  | 'action-log'
  | 'tour-bar'
  | 'layers-panel'
  | 'water-reserves'
  | 'asset-integrity'
  | 'solari-reserve'
  | 'map-nav'
  | 'map-key'
  // ui lane additions
  | 'water-forecast'
  | 'policy-impact'
  | 'policy-frontier'
  | 'rescue-dispatch'
  | 'ledger-editor';

export interface PanelPlacement {
  id: PanelId;
  order: number;
  widthPx?: number;
  heightPx?: number;
  heightFraction?: number;
}

export interface RegionConfig {
  id: RegionId;
  widthPx?: number;
  heightPx?: number;
  visible: boolean;
  /** Floating region only: pin to the top or bottom of the scene area (default bottom). */
  anchor?: 'top' | 'bottom';
  panels: readonly PanelPlacement[];
}

export interface LayoutConfig {
  referenceWidthPx: number;
  referenceHeightPx: number;
  /** When set, layouts below this viewport width use a mobile stacking arrangement. */
  mobileBreakpointPx?: number;
  regions: Record<RegionId, RegionConfig>;
}

/**
 * 1920x1080 default layout. All panel placement is data (AGENTS.md F2).
 */
export const layoutConfig: LayoutConfig = {
  referenceWidthPx: 1920,
  referenceHeightPx: 1080,
  regions: {
    top: {
      id: 'top',
      heightPx: 52,
      visible: true,
      panels: [{ id: 'top-bar', order: 0, heightPx: 52 }],
    },
    left: {
      id: 'left',
      widthPx: 320,
      visible: true,
      panels: [
        { id: 'threat-oracle', order: 0, heightFraction: 0.44 },
        { id: 'integrity',     order: 1, heightFraction: 0.34 },
        { id: 'layers-panel',  order: 2, heightFraction: 0.22 },
      ],
    },
    right: {
      id: 'right',
      widthPx: 320,
      visible: true,
      panels: [
        { id: 'water-ledger',    order: 0, heightFraction: 0.5 },
        { id: 'asset-integrity', order: 1, heightFraction: 0.27 },
        { id: 'solari-reserve',  order: 2, heightFraction: 0.23 },
      ],
    },
    bottom: {
      id: 'bottom',
      heightPx: 140,
      visible: true,
      panels: [
        { id: 'map-key',  order: 0, heightPx: 40 },
        { id: 'timeline', order: 1, heightPx: 120 },
      ],
    },
    floating: {
      id: 'floating',
      visible: true,
      anchor: 'top',
      panels: [{ id: 'event-dock', order: 0, widthPx: 520 }],
    },
    overlay: {
      id: 'overlay',
      visible: false,
      panels: [
        { id: 'impact',           order: 0, widthPx: 860 },
        { id: 'tour-bar',         order: 1, widthPx: 560 },
      ],
    },
  },
};
