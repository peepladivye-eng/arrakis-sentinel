import { layoutConfig, type LayoutConfig } from './layout.config';

export type RoleName = 'planner' | 'field' | 'auditor';

export const rolesConfig: Record<RoleName, LayoutConfig> = {
  planner: layoutConfig,

  /** Field Crew mobile layout – 390x844 (portrait handset). */
  field: {
    referenceWidthPx: 390,
    referenceHeightPx: 844,
    mobileBreakpointPx: 640,
    regions: {
      top:     { id: 'top',     heightPx: 52, visible: true,  panels: [{ id: 'top-bar', order: 0 }] },
      left:    { id: 'left',    visible: false, panels: [] },
      right:   { id: 'right',   visible: false, panels: [] },
      bottom:  { id: 'bottom',  heightPx: 104, visible: true,  panels: [{ id: 'timeline',       order: 0, heightPx: 104 }] },
      floating:{ id: 'floating',               visible: true, anchor: 'top', panels: [{ id: 'field-unit', order: 0, widthPx: 360 }] },
      overlay: { id: 'overlay',                visible: false, panels: [] },
    },
  },

  /**
   * Auditor workspace – 1920x1080 desktop.
   * Left: integrity (trust, flagged transactions with reason codes, chain strip).
   * Right: ledger audit (live chain blocks, tamper / verify / restore against the integrity service).
   * Bottom: shared timeline. The 3D scene stays visible in the middle.
   */
  auditor: {
    referenceWidthPx: 1920,
    referenceHeightPx: 1080,
    regions: {
      top:     { id: 'top',     heightPx: 52, visible: true,  panels: [{ id: 'top-bar', order: 0, heightPx: 52 }] },
      left:    { id: 'left',    widthPx: 400, visible: true,  panels: [
        { id: 'integrity',          order: 0, heightFraction: 1 },
      ]},
      right:   { id: 'right',   widthPx: 400, visible: true,  panels: [
        { id: 'ledger-editor', order: 0, heightFraction: 1 },
      ]},
      bottom:  { id: 'bottom',  heightPx: 104, visible: true, panels: [
        { id: 'timeline', order: 0, heightPx: 104 },
      ]},
      floating:{ id: 'floating', visible: false, panels: [] },
      overlay: { id: 'overlay',  visible: false, panels: [] },
    },
  },
};
