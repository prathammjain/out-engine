import { useState } from "react";
import { Tooltip, useWidth } from "./common";

export function RatingHistory({ points, current }: { points: { label: string; value: number; id: string }[]; current: string }) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const height = 150;
  const m = { l: 32, r: 14, t: 12, b: 26 };
  const lo = Math.max(25, Math.min(...points.map((p) => p.value)) - 5);
  const hi = Math.min(100, Math.max(...points.map((p) => p.value)) + 5);
  const x = (i: number) => m.l + (points.length === 1 ? 0.5 : i / (points.length - 1)) * (width - m.l - m.r);
  const y = (v: number) => m.t + (1 - (v - lo) / (hi - lo || 1)) * (height - m.t - m.b);
  const ticks = [lo, Math.round((lo + hi) / 2), hi].map(Math.round);
  return (
    <div className="chart" ref={ref}>
      <svg width={width} height={height} role="img" aria-label="Overall rating across World Cups" onMouseLeave={() => setHover(null)}>
        <g className="grid">{ticks.map((t) => <line key={t} x1={m.l} x2={width - m.r} y1={y(t)} y2={y(t)} />)}</g>
        <g className="axis">
          {ticks.map((t) => <text key={t} x={m.l - 6} y={y(t) + 4} textAnchor="end">{t}</text>)}
          {points.map((p, i) => <text key={p.id} x={x(i)} y={height - 8} textAnchor="middle">{p.label}</text>)}
        </g>
        <polyline points={points.map((p, i) => `${x(i)},${y(p.value)}`).join(" ")} fill="none" stroke="var(--series-a)" strokeWidth={2} strokeLinejoin="round" />
        {points.map((p, i) => (
          <g key={p.id} onMouseEnter={() => setHover(i)}>
            <circle cx={x(i)} cy={y(p.value)} r={12} fill="transparent" />
            <circle cx={x(i)} cy={y(p.value)} r={p.id === current ? 6 : 4.5} fill="var(--series-a)" stroke="var(--surface)" strokeWidth={2} />
          </g>
        ))}
      </svg>
      {hover !== null && <Tooltip x={x(hover)} y={y(points[hover].value)} width={width}><strong>{points[hover].label}</strong>: {points[hover].value}</Tooltip>}
    </div>
  );
}
