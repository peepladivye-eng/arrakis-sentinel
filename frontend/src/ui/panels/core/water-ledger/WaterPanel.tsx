import { scaleLinear } from 'd3-scale';
import { area as d3Area, line as d3Line } from 'd3-shape';
import { coreCopy } from '../../../../config/copy/core.en';
import { Badge, Panel, Stat } from '../../../primitives';
import { PanelEmptyState, PanelErrorState } from '../shared/state';

/** One outpost: tank and capacity in kL, forecast quantiles as fractions of capacity. */
export interface OutpostWaterRow {
  id: string;
  label: string;
  tankKl: number;
  capacityKl: number;
  p10: number;
  p50: number;
  p90: number;
  shortage: boolean;
}

export interface ForecastPoint {
  offsetH: number;
  p10: number;
  p50: number;
  p90: number;
}

/** Per-outpost rows (lowest forecast first) and selection. */
export interface WaterPanelCompatProps {
  outposts?: readonly OutpostWaterRow[];
  selectedOutpostId?: string | null;
  onSelectOutpost?: (id: string) => void;
}

export interface WaterForecastProps extends WaterPanelCompatProps {
  reserveKl?: number;
  reserveStatus?: 'stable' | 'low' | 'critical';
  forecastPoints?: readonly ForecastPoint[];
  watchKl?: number;
  floorKl?: number;
  horizonHours?: number;
  /** Water already on its way to outposts. */
  inTransitKl?: number;
  shipmentsCount?: number;
  isMock?: boolean;
  error?: string | null;
  onRetry?: () => void;
  testId?: string;
}

/** @deprecated */
export type WaterPanelProps = WaterForecastProps;

const CHART_W = 420;
const CHART_H = 130;
const MARGIN = { top: 12, right: 16, bottom: 32, left: 44 };

function statusTone(s: 'stable' | 'low' | 'critical'): 'trust' | 'warn' | 'threat' {
  if (s === 'stable') return 'trust';
  if (s === 'low') return 'warn';
  return 'threat';
}

function statusLabel(s: 'stable' | 'low' | 'critical'): string {
  if (s === 'stable') return coreCopy.core.water.stable;
  if (s === 'low') return coreCopy.core.water.low;
  return coreCopy.core.water.critical;
}

function statusIcon(s: 'stable' | 'low' | 'critical'): 'shield-check' | 'alert-triangle' | 'shield-x' {
  if (s === 'stable') return 'shield-check';
  if (s === 'low') return 'alert-triangle';
  return 'shield-x';
}

export function WaterPanel({
  reserveKl = 0,
  reserveStatus = 'stable' as const,
  forecastPoints = [],
  watchKl = 40,
  floorKl = 20,
  horizonHours = 24,
  inTransitKl = 0,
  shipmentsCount = 0,
  outposts = [],
  selectedOutpostId = null,
  onSelectOutpost,
  isMock = false,
  error = null,
  onRetry,
  testId = 'panel-water-forecast',
}: WaterForecastProps) {
  const title = coreCopy.core.water.forecastTitle;

  const action = (
    <div className="flex items-center gap-1.5">
      {isMock && <Badge tone="neutral">{coreCopy.core.common.mockLabel}</Badge>}
      <Badge tone={statusTone(reserveStatus)} icon={statusIcon(reserveStatus)}>
        {statusLabel(reserveStatus)}
      </Badge>
    </div>
  );

  const innerW = CHART_W - MARGIN.left - MARGIN.right;
  const innerH = CHART_H - MARGIN.top - MARGIN.bottom;

  const allKl = forecastPoints.flatMap((p) => [p.p10, p.p50, p.p90, watchKl, floorKl]);
  const minKl = allKl.length > 0 ? Math.min(...allKl) : 0;
  const maxKl = allKl.length > 0 ? Math.max(...allKl) : 100;
  const pad = (maxKl - minKl) * 0.12 || 5;

  const xScale = scaleLinear().domain([0, horizonHours]).range([0, innerW]);
  const yScale = scaleLinear().domain([Math.max(0, minKl - pad), maxKl + pad]).range([innerH, 0]);

  const bandPath =
    forecastPoints.length > 1
      ? (d3Area<ForecastPoint>()
          .x((d) => xScale(d.offsetH))
          .y0((d) => yScale(d.p10))
          .y1((d) => yScale(d.p90))(forecastPoints as ForecastPoint[]) ?? '')
      : '';

  const medianPath =
    forecastPoints.length > 1
      ? (d3Line<ForecastPoint>()
          .x((d) => xScale(d.offsetH))
          .y((d) => yScale(d.p50))(forecastPoints as ForecastPoint[]) ?? '')
      : '';

  const watchY = yScale(watchKl);
  const floorY = yScale(floorKl);

  const xTicks = [0, horizonHours * 0.25, horizonHours * 0.5, horizonHours * 0.75, horizonHours];
  const yTicks = yScale.ticks(4);

  function xLabel(h: number): string {
    if (h === 0) return coreCopy.core.water.nowLabel;
    return `+${Math.round(h)}h`;
  }

  return (
    <Panel title={title} action={action} data-testid={testId} className="h-full w-full">
      {error ? (
        <PanelErrorState message={error} onRetry={onRetry} testId="water-error" />
      ) : (
        <div className="flex flex-col gap-3">
          {/* Reserve headline */}
          <div className="flex items-baseline gap-3">
            <Stat
              label={coreCopy.core.water.reserveLabel}
              value={reserveKl.toFixed(1)}
              unit={coreCopy.core.common.kilolitresSuffix}
              tone={statusTone(reserveStatus)}
              size="lg"
            />
          </div>

          {forecastPoints.length === 0 ? (
            <PanelEmptyState message={coreCopy.core.water.empty} testId="water-empty" />
          ) : (
            <>
              <svg
                role="img"
                aria-label={`${title} chart: reserve forecast with watch and floor lines`}
                data-testid="water-forecast-chart"
                viewBox={`0 0 ${CHART_W} ${CHART_H}`}
                className="w-full"
              >
                <g transform={`translate(${MARGIN.left},${MARGIN.top})`}>
                  {/* Grid lines */}
                  {yTicks.map((v) => (
                    <line
                      key={v}
                      x1={0} x2={innerW}
                      y1={yScale(v)} y2={yScale(v)}
                      stroke="var(--line)" strokeWidth={1}
                    />
                  ))}
                  {/* y-axis labels */}
                  {yTicks.map((v) => (
                    <text
                      key={v}
                      x={-6} y={yScale(v) + 3}
                      textAnchor="end"
                      fill="var(--text-dim)"
                      fontSize={10}
                      fontFamily="var(--font-mono)"
                    >
                      {Math.round(v)}
                    </text>
                  ))}

                  {/* P10–P90 band */}
                  {bandPath && (
                    <path d={bandPath} fill="var(--water)" fillOpacity={0.18} stroke="none" />
                  )}

                  {/* Watch line */}
                  <line
                    x1={0} x2={innerW}
                    y1={watchY} y2={watchY}
                    stroke="var(--warn)" strokeWidth={1} strokeDasharray="4 3"
                    aria-label={coreCopy.core.water.watchLabel}
                  />
                  <text
                    x={innerW + 3} y={watchY + 3}
                    fill="var(--warn)" fontSize={9}
                    fontFamily="var(--font-mono)"
                  >
                    {coreCopy.core.water.watchLabel}
                  </text>

                  {/* Floor line */}
                  <line
                    x1={0} x2={innerW}
                    y1={floorY} y2={floorY}
                    stroke="var(--threat)" strokeWidth={1} strokeDasharray="4 3"
                    aria-label={coreCopy.core.water.floorLabel}
                  />
                  <text
                    x={innerW + 3} y={floorY + 3}
                    fill="var(--threat)" fontSize={9}
                    fontFamily="var(--font-mono)"
                  >
                    {coreCopy.core.water.floorLabel}
                  </text>

                  {/* Median line */}
                  {medianPath && (
                    <path
                      d={medianPath}
                      fill="none"
                      stroke="var(--water)"
                      strokeWidth={2}
                      strokeLinecap="round"
                      strokeLinejoin="round"
                      strokeOpacity={0.85}
                    />
                  )}

                  {/* x-axis labels */}
                  {xTicks.map((h) => (
                    <text
                      key={h}
                      x={xScale(h)}
                      y={innerH + 20}
                      textAnchor="middle"
                      fill="var(--text-dim)"
                      fontSize={10}
                      fontFamily="var(--font-mono)"
                    >
                      {xLabel(h)}
                    </text>
                  ))}
                </g>
              </svg>

              {/* Legend */}
              <div className="flex flex-wrap gap-3 font-mono text-xs text-text-dim">
                <span className="flex items-center gap-1">
                  <span className="inline-block h-0.5 w-4 bg-[color:var(--water)] opacity-85" aria-hidden="true" />
                  {coreCopy.core.water.bandLabel}
                </span>
                <span className="flex items-center gap-1">
                  <span className="inline-block h-0.5 w-4 border-t border-dashed border-[color:var(--warn)]" aria-hidden="true" />
                  {coreCopy.core.water.watchLabel} {watchKl.toFixed(1)} {coreCopy.core.common.kilolitresSuffix}
                </span>
                <span className="flex items-center gap-1">
                  <span className="inline-block h-0.5 w-4 border-t border-dashed border-[color:var(--threat)]" aria-hidden="true" />
                  {coreCopy.core.water.floorLabel} {floorKl.toFixed(1)} {coreCopy.core.common.kilolitresSuffix}
                </span>
              </div>
            </>
          )}

          {shipmentsCount > 0 && (
            <div className="font-mono text-xs text-water" data-testid="water-in-transit">
              {coreCopy.core.water.inTransit(inTransitKl, shipmentsCount)}
            </div>
          )}

          {outposts.length > 0 && (
            <div className="flex flex-col gap-1" data-testid="water-outposts">
              <div className="font-mono text-xs uppercase tracking-wide text-text-dim">
                {coreCopy.core.water.atRiskHeading}
              </div>
              {outposts.map((o) => {
                const nowFrac = o.capacityKl > 0 ? o.tankKl / o.capacityKl : 0;
                const tone = o.shortage || o.p10 < 0.15 ? 'text-threat' : o.p10 < 0.3 ? 'text-warn' : 'text-trust';
                return (
                  <button
                    key={o.id}
                    type="button"
                    onClick={() => onSelectOutpost?.(o.id)}
                    className={`grid grid-cols-[1fr_auto_auto] items-center gap-2 rounded border px-2 py-1 text-left font-mono text-xs transition-colors duration-fast ${
                      selectedOutpostId === o.id ? 'border-water bg-surface-2' : 'border-line bg-surface-1 hover:border-water'
                    }`}
                  >
                    <span className="truncate text-text">{o.label}</span>
                    <span className="tabular-nums text-text-dim">
                      {coreCopy.core.water.nowShort} {Math.round(nowFrac * 100)}%
                    </span>
                    <span className={`tabular-nums ${tone}`}>{Math.round(o.p10 * 100)}%</span>
                  </button>
                );
              })}
            </div>
          )}
        </div>
      )}
    </Panel>
  );
}
