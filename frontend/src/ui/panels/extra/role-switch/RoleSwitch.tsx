import { extraCopy } from '../../../../config/copy/extra.en';
import { Badge, Chip } from '../../../primitives';

export type ExtraRole = 'planner' | 'field' | 'auditor';

export interface RoleSwitchProps {
  readonly value: ExtraRole;
  readonly onChange: (role: ExtraRole) => void;
  readonly disabled?: boolean;
  readonly showDemoNotice?: boolean;
  /** Hide the visible label and keep everything on one line (top bar use). */
  readonly compact?: boolean;
  readonly className?: string;
}

const copy = extraCopy.extra.roleSwitch;
const badgeCopy = extraCopy.extra.badges;

const ROLES: readonly ExtraRole[] = ['planner', 'field', 'auditor'];

export function RoleSwitch({
  value,
  onChange,
  disabled = false,
  showDemoNotice = true,
  compact = false,
  className = '',
}: RoleSwitchProps) {
  return (
    <div
      data-testid="role-switch"
      className={`flex ${compact ? 'flex-nowrap' : 'flex-wrap'} items-center gap-2 ${className}`.trim()}
    >
      <span className={compact ? 'sr-only' : 'font-mono text-xs uppercase tracking-wider text-text-dim'}>
        {copy.label}
      </span>

      <div
        role="group"
        aria-label={copy.groupLabel}
        className={`flex ${compact ? 'flex-nowrap gap-1' : 'flex-wrap gap-1.5'} items-center`}
      >
        {ROLES.map((role) => {
          const active = value === role;
          return (
            <Chip
              key={role}
              active={active}
              tone={role === 'planner' ? 'spice' : role === 'auditor' ? 'trust' : 'water'}
              disabled={disabled}
              onClick={() => onChange(role)}
            >
              {copy.roles[role]}
            </Chip>
          );
        })}
      </div>

      {showDemoNotice && (
        <Badge tone="neutral" icon="alert-triangle" className="normal-case tracking-normal">
          {badgeCopy.demoOnly}: {copy.demoNotice}
        </Badge>
      )}
    </div>
  );
}
