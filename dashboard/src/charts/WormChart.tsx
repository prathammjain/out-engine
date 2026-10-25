import { useState } from "react";
import type { Innings } from "../api";
import { niceTicks, Tooltip, useWidth } from "./common";

const COLOR = { a: "var(--series-a)", b: "var(--series-b)" };

export function WormChart({ innings, overs }: { innings: Innings[]; overs: number }) {
  const [ref, width] = useWidth<HTMLDivElement>();
  const [hover, setHover] = useState<number | null>(null);
  const height = 260;
  const m = { l: 40, r: 58, t: 14, b: 30 };
  const maxRuns = Math.max(...innings.map((i) => i.runs), innings[1]?.target ?? 0, 50);
  const yTicks = niceTicks(maxRuns * 1.05);
  const yMax = yTicks[yTicks.length - 1];
  const x = (o: number) => m.l + (o / overs) * (width - m.l - m.r);
  const y = (r: number) => m.t + (1 - r / yMax) * (height - m.t - m.b);
  const xTicks = Array.from({ length: Math.floor(overs / (overs > 20 ? 10 : 5)) + 1 }, (_, i) => i * (overs > 20 ? 10 : 5));

  const series = innings.map((inn) => {
    const pts: [number, number][] = [[0, 0], ...inn.overs_summary.map((o) => {
      const partial = o.over === inn.overs_summary.length && inn.legal_balls % 6 !== 0 ? (inn.legal_balls % 6) / 6 : 1;
      return [o.over - 1 + partial, o.score] as [number, number];
    })];
    const wickets = inn.fall_of_wickets.map((w) => {
      const [ov, b] = w.over.split(".").map(Number);
      return { x: ov + b / 6, y: w.score, name: w.name };
    });
    return { inn, pts, wickets, color: COLOR[inn.batting_key] };
  });

  // Direct end labels only when they don't collide; otherwise the legend and tooltip carry them.
  const ends = series.map((s) => y(s.pts[s.pts.length - 1][1]));
  const showEndLabels = ends.length < 2 || Math.abs(ends[0] - ends[1]) >= 16;

  return (
    <div className="chart" ref={ref}>
      <div style={{ marginBottom: 6 }}>
        {series.map((s) => (
          <span className="legend-key" key={s.inn.number}><i style={{ background: s.color }} />{s.inn.batting_team}</span>
        ))}
        <span className="legend-key"><svg width="10" height="10" aria-hidden><circle cx="5" cy="5" r="4" fill="var(--ink-2)" /></svg>wicket</span>
      </div>
      <svg width={width} height={height} role="img" aria-label="Cumulative runs by over for both innings"
           onMouseLeave={() => setHover(null)}
           onMouseMove={(e) => {
             const rect = (e.currentTarget as SVGSVGElement).getBoundingClientRect();
             const o = Math.round(((e.clientX - rect.left - m.l) / (width - m.l - m.r)) * overs);
             setHover(o >= 1 && o <= overs ? o : null);
           }}>
        <g className="grid">{yTicks.map((t) => <line key={t} x1={m.l} x2={width - m.r} y1={y(t)} y2={y(t)} />)}</g>
        <g className="axis">
          {yTicks.map((t) => <text key={t} x={m.l - 8} y={y(t) + 4} textAnchor="end">{t}</text>)}
          {xTicks.map((t) => <text key={t} x={x(t)} y={height - 10} textAnchor="middle">{t}</text>)}
          <line className="base" x1={m.l} x2={width - m.r} y1={y(0)} y2={y(0)} />
        </g>
        {innings[1]?.target && (
          <g>
            <line x1={m.l} x2={width - m.r} y1={y(innings[1].target)} y2={y(innings[1].target)} stroke="var(--ink-3)" strokeWidth={1} />
            <text className="label" x={m.l + 4} y={y(innings[1].target) - 5}>Target {innings[1].target}</text>
          </g>
        )}
        {series.map((s) => (
          <g key={s.inn.number}>
            <polyline points={s.pts.map(([a, b]) => `${x(a)},${y(b)}`).join(" ")} fill="none" stroke={s.color}
                      strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
            {s.wickets.map((w, i) => (
              <circle key={i} cx={x(w.x)} cy={y(w.y)} r={4.5} fill={s.color} stroke="var(--surface)" strokeWidth={2} />
            ))}
            {showEndLabels && <text className="label" x={x(s.pts[s.pts.length - 1][0]) + 8}
                  y={y(s.pts[s.pts.length - 1][1]) + 4}>{s.inn.runs}/{s.inn.wickets}</text>}
          </g>
        ))}
        {hover !== null && <line x1={x(hover)} x2={x(hover)} y1={m.t} y2={height - m.b} stroke="var(--baseline)" />}
      </svg>
      {hover !== null && (
        <Tooltip x={x(hover)} y={m.t} width={width}>
          <strong>After {hover} overs</strong>
          {series.map((s) => {
            const o = s.inn.overs_summary.find((r) => r.over === hover);
            return <div key={s.inn.number}>{s.inn.batting_team}: {o ? `${o.score}/${o.wickets_total} (${o.runs} this over)` : "—"}</div>;
          })}
        </Tooltip>
      )}
    </div>
  );
}
