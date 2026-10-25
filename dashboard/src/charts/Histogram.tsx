import { useState } from "react";
import { columnPath, niceTicks, Tooltip, useWidth } from "./common";

export function Histogram({ start, binWidth, counts, label }: {
  start: number; binWidth: number; counts: number[]; label: string;
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const height = 220;
  const m = { l: 40, r: 10, t: 10, b: 30 };
  const total = counts.reduce((a, b) => a + b, 0) || 1;
  const shares = counts.map((c) => (100 * c) / total);
  const yTicks = niceTicks(Math.max(...shares, 1) * 1.1, 4);
  const yMax = yTicks[yTicks.length - 1];
  const band = (width - m.l - m.r) / Math.max(counts.length, 1);
  const bw = Math.min(24, band - 2);
  const y = (v: number) => m.t + (1 - v / yMax) * (height - m.t - m.b);
  const every = Math.ceil(counts.length / 10);
  return (
    <div className="chart" ref={ref}>
      <svg width={width} height={height} role="img" aria-label={label} onMouseLeave={() => setHover(null)}>
        <g className="grid">{yTicks.map((t) => <line key={t} x1={m.l} x2={width - m.r} y1={y(t)} y2={y(t)} />)}</g>
        <g className="axis">
          {yTicks.map((t) => <text key={t} x={m.l - 8} y={y(t) + 4} textAnchor="end">{t}%</text>)}
          {counts.map((_, i) => i % every === 0 && (
            <text key={i} x={m.l + i * band + band / 2} y={height - 10} textAnchor="middle">{start + i * binWidth}</text>
          ))}
          <line className="base" x1={m.l} x2={width - m.r} y1={y(0)} y2={y(0)} />
        </g>
        {shares.map((s, i) => {
          const x0 = m.l + i * band + (band - bw) / 2;
          return (
            <g key={i} onMouseEnter={() => setHover(i)}>
              <rect x={m.l + i * band} y={m.t} width={band} height={height - m.t - m.b} fill="transparent" />
              <path d={columnPath(x0, y(s), bw, y(0) - y(s))} fill="var(--series-a)" opacity={hover === null || hover === i ? 1 : 0.55} />
            </g>
          );
        })}
      </svg>
      {hover !== null && (
        <Tooltip x={m.l + hover * band + band / 2} y={y(shares[hover])} width={width}>
          <strong>{start + hover * binWidth}–{start + (hover + 1) * binWidth - 1} runs</strong>
          <div>{counts[hover]} matches ({shares[hover].toFixed(1)}%)</div>
        </Tooltip>
      )}
    </div>
  );
}

/** Two distributions on one axis (share of innings per bin): simulated vs real. */
export function DistCompare({ sim, hist }: {
  sim: { start: number; bin_width: number; counts: number[] }; hist: { bin_width: number; counts: number[] };
}) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const height = 230;
  const m = { l: 40, r: 12, t: 10, b: 30 };
  const w = hist.bin_width;
  // Align both on absolute bins starting at 0.
  const simAbs: number[] = Array(hist.counts.length).fill(0);
  sim.counts.forEach((c, i) => { const b = Math.floor((sim.start + i * sim.bin_width) / w); if (b < simAbs.length) simAbs[b] += c; });
  const share = (arr: number[]) => { const t = arr.reduce((a, b) => a + b, 0) || 1; return arr.map((c) => (100 * c) / t); };
  const S = share(simAbs), H = share(hist.counts);
  const nz = [...S.keys()].filter((i) => S[i] > 0 || H[i] > 0);
  const lo = Math.max(0, Math.min(...nz) - 1), hi = Math.min(S.length - 1, Math.max(...nz) + 1);
  const bins = Array.from({ length: hi - lo + 1 }, (_, k) => lo + k);
  const yTicks = niceTicks(Math.max(...S, ...H, 1) * 1.1, 4);
  const yMax = yTicks[yTicks.length - 1];
  const x = (b: number) => m.l + ((b - lo + 0.5) / bins.length) * (width - m.l - m.r);
  const y = (v: number) => m.t + (1 - v / yMax) * (height - m.t - m.b);
  const line = (arr: number[]) => bins.map((b) => `${x(b)},${y(arr[b])}`).join(" ");
  const every = Math.ceil(bins.length / 10);
  return (
    <div className="chart" ref={ref}>
      <div style={{ marginBottom: 6 }}>
        <span className="legend-key"><i style={{ background: "var(--series-a)" }} />Simulated</span>
        <span className="legend-key"><i style={{ background: "var(--series-b)" }} />Real matches</span>
      </div>
      <svg width={width} height={height} role="img" aria-label="First-innings totals, simulated versus real"
           onMouseLeave={() => setHover(null)}
           onMouseMove={(e) => {
             const rect = (e.currentTarget as SVGSVGElement).getBoundingClientRect();
             const k = Math.floor(((e.clientX - rect.left - m.l) / (width - m.l - m.r)) * bins.length);
             setHover(k >= 0 && k < bins.length ? bins[k] : null);
           }}>
        <g className="grid">{yTicks.map((t) => <line key={t} x1={m.l} x2={width - m.r} y1={y(t)} y2={y(t)} />)}</g>
        <g className="axis">
          {yTicks.map((t) => <text key={t} x={m.l - 8} y={y(t) + 4} textAnchor="end">{t}%</text>)}
          {bins.map((b, k) => k % every === 0 && <text key={b} x={x(b)} y={height - 10} textAnchor="middle">{b * w}</text>)}
          <line className="base" x1={m.l} x2={width - m.r} y1={y(0)} y2={y(0)} />
        </g>
        <polyline points={line(H)} fill="none" stroke="var(--series-b)" strokeWidth={2} strokeLinejoin="round" />
        <polyline points={line(S)} fill="none" stroke="var(--series-a)" strokeWidth={2} strokeLinejoin="round" />
        {hover !== null && <line x1={x(hover)} x2={x(hover)} y1={m.t} y2={height - m.b} stroke="var(--baseline)" />}
        {hover !== null && [[S, "var(--series-a)"], [H, "var(--series-b)"]].map(([arr, c]) => (
          <circle key={c as string} cx={x(hover)} cy={y((arr as number[])[hover])} r={4.5} fill={c as string} stroke="var(--surface)" strokeWidth={2} />
        ))}
      </svg>
      {hover !== null && (
        <Tooltip x={x(hover)} y={m.t} width={width}>
          <strong>{hover * w}–{hover * w + w - 1} runs</strong>
          <div>Simulated: {S[hover].toFixed(1)}%</div>
          <div>Real: {H[hover].toFixed(1)}%</div>
        </Tooltip>
      )}
    </div>
  );
}
