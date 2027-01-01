import { useState } from 'react';
import { copy } from '../../../config/copy';
import { keymapConfig } from '../../../config/keymap.config';
import type { PanelComponentProps } from '../../../ui/panels/PlaceholderPanel';
import { TopBar } from '../../../ui/panels/core/top-bar/TopBar';
import { RoleSwitch } from '../../../ui/panels/extra/role-switch/RoleSwitch';
import { PresentationToggle } from '../../../ui/panels/extra/presentation-toggle/PresentationToggle';
import { Chip, Kbd } from '../../../ui/primitives';
import { shellCopy } from '../../../config/copy/shell.en';
import { connectRuntime } from '../../runtime';
import { mapTopBarProps } from './mappers';

export function TopBarAdapter({ panelId, tick, role }: PanelComponentProps) {
  const clock = connectRuntime.store.useStore((s) => s.clock);
  const policy = connectRuntime.store.useStore((s) => s.policy.active);
  const activeRole = connectRuntime.store.useStore((s) => s.role.active);
  const presentationMode = connectRuntime.store.useStore((s) => s.flags.presentationMode);
  const impactOpen = connectRuntime.store.useStore((s) => s.flags.impactOpen);
  const [policyError, setPolicyError] = useState<string | null>(null);

  const frame = connectRuntime.store.getFrame();
  const isMock = connectRuntime.isActiveTapeMock();
  const mapped = mapTopBarProps(frame, clock, policy, frame ? activeRole : role, tick, isMock);

  const impactKey = keymapConfig.find((entry) => entry.action === 'toggleImpact')?.key ?? 'I';

  const sourceKind = connectRuntime.getSourceKind();
  const sourceNotice = connectRuntime.getSourceNotice();
  const isLive = sourceKind === 'live';
  const badgeText = isLive
    ? shellCopy.header.liveBadge
    : sourceKind === 'mock'
      ? shellCopy.header.mockBadge
      : sourceNotice
        ? shellCopy.header.offlineBadge
        : shellCopy.header.tapeBadge;
  const badgeStyle = isLive
    ? { background: 'var(--semantic-surface-status-nominal)', border: '1px solid var(--semantic-status-nominal)', color: 'var(--semantic-status-nominal)' }
    : sourceNotice
      ? { background: 'var(--semantic-surface-status-warning)', border: '1px solid var(--semantic-status-warning)', color: 'var(--semantic-status-warning)' }
      : { background: 'var(--semantic-surface-chrome)', border: '1px solid var(--semantic-accent-interactive)', color: 'var(--semantic-text-secondary)' };

  const actionsSlot = (
    <div className="flex items-center gap-1.5">
      {/* Source badge: LIVE (green), REPLAY (muted) or REPLAY · LIVE OFFLINE (amber, click to retry) */}
      <button
        type="button"
        data-testid="source-badge"
        disabled={!sourceNotice}
        title={sourceNotice ? shellCopy.header.retryLiveTitle : isLive ? shellCopy.header.liveTitle : shellCopy.header.replayTitle}
        onClick={() => { void connectRuntime.retryLive(); }}
        className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded px-2 py-0.5 font-mono text-xs disabled:cursor-default"
        style={badgeStyle}
      >
        <span>{shellCopy.header.sourceLabel}</span>
        <span>{badgeText}</span>
      </button>
      <RoleSwitch
        value={activeRole}
        onChange={(nextRole) => connectRuntime.store.useStore.getState().setRole(nextRole)}
        showDemoNotice={false}
        compact
        className="hidden lg:flex"
      />
      <PresentationToggle
        compact
        active={presentationMode}
        onToggle={(next) => connectRuntime.store.useStore.getState().setFlag('presentationMode', next)}
      />
      <Chip
        active={impactOpen}
        tone="trust"
        onClick={() => connectRuntime.store.useStore.getState().toggleFlag('impactOpen')}
        className="whitespace-nowrap px-2 py-0.5"
      >
        <span>{copy.panels.impact}</span>
        <Kbd size="sm">{impactKey}</Kbd>
      </Chip>
      {import.meta.env.DEV && (
        <div className="hidden items-center gap-1.5 2xl:flex">
          <a
            href="/kit"
            className="rounded border border-line bg-surface-2 px-2 py-0.5 font-mono text-xs text-text transition-colors duration-fast hover:border-spice hover:text-spice"
          >
            {copy.app.kitLinkLabel}
          </a>
          <a
            href="/lab"
            className="rounded border border-line bg-surface-2 px-2 py-0.5 font-mono text-xs text-text transition-colors duration-fast hover:border-water hover:text-water"
          >
            {copy.app.labLinkLabel}
          </a>
        </div>
      )}
    </div>
  );

  return (
    <TopBar
      testId={`panel-${panelId}`}
      tickTestId="mock-tick"
      {...mapped}
      error={policyError}
      onRetry={() => {
        setPolicyError(null);
        void connectRuntime.loadPolicyTape('sentinel_full');
      }}
      onTogglePlay={() => connectRuntime.store.useStore.getState().togglePlay()}
      onSpeedChange={(speed) => connectRuntime.store.useStore.getState().setSpeed(speed)}
      onPolicyChange={(nextPolicy) => {
        setPolicyError(null);
        void connectRuntime.loadPolicyTape(nextPolicy).catch((err) => {
          setPolicyError(err instanceof Error ? err.message : String(err));
        });
      }}
      actionsSlot={actionsSlot}
    />
  );
}
