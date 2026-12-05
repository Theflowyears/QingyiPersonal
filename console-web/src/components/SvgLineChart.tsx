import React from 'react';

export interface SvgLineChartProps {
  readonly labels: readonly string[];
  readonly values: readonly number[];
}

export const SvgLineChart: React.FC<SvgLineChartProps> = ({ labels, values }) => {
  const width = 760;
  const height = 220;
  const padL = 44;
  const padR = 24;
  const padT = 28;
  const padB = 34;
  const innerW = width - padL - padR;
  const innerH = height - padT - padB;
  const maxVal = Math.max(...values, 1);
  const axisTop = Math.ceil((maxVal * 1.15) / 20) * 20;

  const points = values.map((v, idx) => {
    const x = padL + (values.length === 1 ? innerW / 2 : (innerW * idx) / (values.length - 1));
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

  const areaPath =
    points.length > 0
      ? `${linePath} L ${points[points.length - 1].x.toFixed(1)} ${(padT + innerH).toFixed(1)} L ${points[0].x.toFixed(1)} ${(padT + innerH).toFixed(1)} Z`
      : '';

  const peakVal = Math.max(...values);

  return (
    <div className="w-full overflow-x-auto">
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="w-full min-w-[440px] h-[220px]"
        role="img"
        aria-label="近七日访问趋势折线图"
      >
        <defs>
          <linearGradient id="sanctumAreaGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stopColor="#1a6dff" stopOpacity="0.22" />
            <stop offset="100%" stopColor="#38bdf8" stopOpacity="0.01" />
          </linearGradient>
        </defs>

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
                strokeDasharray="3 5"
                strokeWidth="1"
              />
              <text
                x={padL - 8}
                y={y + 3}
                textAnchor="end"
                className="fill-ink-muted font-mono text-[10px]"
              >
                {val}
              </text>
            </g>
          );
        })}

        <path d={areaPath} fill="url(#sanctumAreaGrad)" />
        <path
          d={linePath}
          fill="none"
          className="stroke-primary dark:stroke-secondary-bright"
          strokeWidth="2.4"
          strokeLinecap="round"
        />

        {points.map((p) => {
          const isPeak = p.v === peakVal;
          return (
            <g key={p.label}>
              {isPeak ? (
                <circle
                  cx={p.x}
                  cy={p.y}
                  r="9"
                  className="fill-primary/15 dark:fill-secondary-bright/20"
                />
              ) : null}
              <circle
                cx={p.x}
                cy={p.y}
                r={isPeak ? 4.5 : 3.5}
                className={
                  isPeak
                    ? 'fill-primary stroke-surface-lowest dark:fill-secondary-bright'
                    : 'fill-surface-lowest stroke-primary dark:fill-obsidian dark:stroke-secondary-bright'
                }
                strokeWidth="2"
              />
              <text
                x={p.x}
                y={p.y - 11}
                textAnchor="middle"
                className={`font-mono text-[10.5px] font-semibold ${
                  isPeak ? 'fill-primary dark:fill-secondary-bright' : 'fill-ink dark:fill-surface-lowest'
                }`}
              >
                {p.v}
              </text>
              <text
                x={p.x}
                y={height - 10}
                textAnchor="middle"
                className="fill-ink-muted font-mono text-[10px]"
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
