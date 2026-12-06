import React from 'react';

export interface SvgLineChartProps {
  readonly labels: readonly string[];
  readonly values: readonly number[];
}

export const SvgLineChart: React.FC<SvgLineChartProps> = ({ labels, values }) => {
  if (values.length === 0) {
    return (
      <div className="h-[240px] flex items-center justify-center font-mono text-xs text-ink-muted">
        暂无趋势数据
      </div>
    );
  }

  const width = 1120;
  const height = 270;
  const padL = 62;
  const padR = 36;
  const padT = 34;
  const padB = 38;
  const plotX0 = padL + 44;
  const plotX1 = width - padR - 24;
  const plotW = plotX1 - plotX0;
  const innerH = height - padT - padB;

  const maxVal = Math.max(...values, 1);
  const rawStep = maxVal / 4;
  const mag = Math.pow(10, Math.floor(Math.log10(Math.max(rawStep, 1))));
  const niceStep = Math.ceil(rawStep / mag) * mag;
  const axisTop = Math.max(niceStep * 4, Math.ceil(maxVal * 1.12));

  const points = values.map((v, idx) => {
    const x =
      values.length === 1
        ? plotX0 + plotW / 2
        : plotX0 + (plotW * idx) / (values.length - 1);
    const y = padT + innerH - (v / axisTop) * innerH;
    return { x, y, v, label: labels[idx] ?? '' };
  });

  const linePath = points
    .map((p, i) => {
      if (i === 0) return `M ${p.x.toFixed(1)} ${p.y.toFixed(1)}`;
      const prev = points[i - 1];
      const cx = ((prev.x + p.x) / 2).toFixed(1);
      return `C ${cx} ${prev.y.toFixed(1)}, ${cx} ${p.y.toFixed(1)}, ${p.x.toFixed(1)} ${p.y.toFixed(1)}`;
    })
    .join(' ');

  const baselineY = (padT + innerH).toFixed(1);
  const areaPath =
    points.length > 0
      ? `${linePath} L ${points[points.length - 1].x.toFixed(1)} ${baselineY} L ${points[0].x.toFixed(1)} ${baselineY} Z`
      : '';

  const peakVal = Math.max(...values);

  return (
    <div className="w-full overflow-x-auto">
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="w-full h-auto min-w-[560px] block"
        role="img"
        aria-label="近七日访问趋势折线图"
      >
        <defs>
          <linearGradient id="sanctumAreaGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#1a6dff" stopOpacity="0.22" />
            <stop offset="100%" stopColor="#38bdf8" stopOpacity="0.01" />
          </linearGradient>
        </defs>

        {/* Horizontal dashed grid lines + Y-axis labels */}
        {[0, 0.25, 0.5, 0.75, 1].map((ratio) => {
          const y = padT + innerH * (1 - ratio);
          const val = Math.round(axisTop * ratio);
          return (
            <g key={ratio}>
              <line
                x1={padL}
                y1={y}
                x2={width - padR}
                y2={y}
                className="stroke-outline-soft dark:stroke-outline/30"
                strokeDasharray={ratio === 0 ? undefined : '4 6'}
                strokeWidth={ratio === 0 ? '1.2' : '1'}
              />
              <text
                x={padL - 12}
                y={y + 4}
                textAnchor="end"
                className="fill-ink-muted font-mono text-[11px]"
              >
                {val.toLocaleString()}
              </text>
            </g>
          );
        })}

        {/* Vertical subtle reference markers per date */}
        {points.map((p) => (
          <line
            key={`v-${p.label}`}
            x1={p.x}
            y1={padT}
            x2={p.x}
            y2={padT + innerH}
            className="stroke-primary/8 dark:stroke-outline/15"
            strokeDasharray="2 5"
            strokeWidth="1"
          />
        ))}

        <path d={areaPath} fill="url(#sanctumAreaGrad)" />
        <path
          d={linePath}
          fill="none"
          className="stroke-primary dark:stroke-secondary-bright"
          strokeWidth="2.6"
          strokeLinecap="round"
        />

        {points.map((p) => {
          const isPeak = p.v === peakVal && peakVal > 0;
          const labelY = Math.max(16, p.y - 14);
          return (
            <g key={p.label}>
              {isPeak ? (
                <circle
                  cx={p.x}
                  cy={p.y}
                  r="10"
                  className="fill-primary/15 dark:fill-secondary-bright/20"
                />
              ) : null}
              <circle
                cx={p.x}
                cy={p.y}
                r={isPeak ? 5 : 4}
                className={
                  isPeak
                    ? 'fill-primary stroke-surface-lowest dark:fill-secondary-bright'
                    : 'fill-surface-lowest stroke-primary dark:fill-obsidian dark:stroke-secondary-bright'
                }
                strokeWidth="2.2"
              />
              <text
                x={p.x}
                y={labelY}
                textAnchor="middle"
                className={`font-mono text-[12px] font-bold ${
                  isPeak ? 'fill-primary dark:fill-secondary-bright' : 'fill-ink dark:fill-surface-lowest'
                }`}
              >
                {p.v.toLocaleString()}
              </text>
              <text
                x={p.x}
                y={height - 12}
                textAnchor="middle"
                className="fill-ink-muted font-mono text-[11px]"
              >
                {p.label}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
};
