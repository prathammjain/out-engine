import { useEffect, useState } from "react";
import { api, type CalibrationResult, type Format } from "../api";
import { DistCompare } from "../charts/Histogram";
import { ErrorBox } from "../components/ErrorBox";
import { ParamsPanel } from "../components/ParamsPanel";
import { parseSeed, RunPanel, SeedInput } from "../components/RunControls";
import { SaveBar } from "../components/SaveBar";
import { useLab } from "../state";
import { takePendingSeed } from "./MatchLab";

const METRIC_LABELS: Record<string, string> = {
  first_innings_runs_mean: "First-innings total, average",
  first_innings_runs_sd: "First-innings total, spread (sd)",
  first_innings_wickets_mean: "First-innings wickets",
  first_innings_all_out_rate: "First innings bowled out",
  second_innings_runs_mean: "Second-innings total, average",
  chasing_win_rate: "Chasing side wins",
  fours_per_innings: "Fours an innings",
  sixes_per_innings: "Sixes an innings",
  extras_per_innings: "Extras an innings",
  dot_ball_rate: "Dot-ball rate",
  run_rate_powerplay: "Run rate, powerplay",
  run_rate_middle: "Run rate, middle overs",
  run_rate_death: "Run rate, death overs",
};
const label = (m: string) => METRIC_LABELS[m] ?? m.replace("dismissal_share_", "Share of dismissals: ").replaceAll("_", " ");
const fmt = (v: number) => (Math.abs(v) < 1 ? `${(100 * v).toFixed(1)}%` : v.toFixed(2));

export function StatusMark({ status }: { status: "ok" | "off" }) {
  return status === "ok" ? (
    <span className="status ok"><svg width="14" height="14" viewBox="0 0 14 14" aria-hidden><path d="M2 7.5l3 3 7-7" stroke="currentColor" strokeWidth="2" fill="none" /></svg>Within range</span>
  ) : (
    <span className="status off"><svg width="14" height="14" viewBox="0 0 14 14" aria-hidden><path d="M7 1.5l6 11H1z" fill="currentColor" /><path d="M7 5.5v3.2M7 10.2v.3" stroke="var(--surface)" strokeWidth="1.6" /></svg>Off</span>
  );
}

export function Calibration() {
  const { params, draft } = useLab();
  const [format, setFormat] = useState<Format>(draft.format);
  const [n, setN] = useState(600);
  const [seed, setSeed] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [result, setResult] = useState<CalibrationResult | null>(null);
  useEffect(() => { const s = takePendingSeed("calibration"); if (s) setSeed(s); }, []);

  const run = async () => {
    setBusy(true); setError(null);
    try { const r = await api.calibration(format, params, n, parseSeed(seed)); setResult(r); setSeed(String(r.seed)); }
    catch (e) { setError(e); } finally { setBusy(false); }
  };

  return (
    <div className="lab-grid">
      <div className="stack">
        <div className="panel">
          <h2>What this checks</h2>
          <p className="hint" style={{ marginBottom: 0 }}>
            The engine plays random fixtures between recent full-member World Cup XIs on a mix of pitches, then compares the
            totals with real matches between the same teams. Use it after changing settings to see what drifted.
          </p>
        </div>
        <ParamsPanel />
      </div>
      <div className="stack">
        <RunPanel onRun={run} busy={busy} label="Run the calibration">
          <div className="segmented" role="group" aria-label="Format">
            {(["T20", "ODI"] as Format[]).map((f) => <button key={f} aria-pressed={format === f} onClick={() => setFormat(f)}>{f}</button>)}
          </div>
          <label className="field">Matches
            <select value={n} onChange={(e) => setN(Number(e.target.value))}>{[200, 600, 1000, 2000].map((v) => <option key={v} value={v}>{v}</option>)}</select>
          </label>
          <SeedInput seed={seed} setSeed={setSeed} />
        </RunPanel>
        <ErrorBox error={error} />
        {!result && !error && <div className="panel empty">Run the calibration to compare the engine with {format} internationals.</div>}
        {result && (
          <>
            <div className="panel">
              <div className="row spread">
                <h2>{result.ok} of {result.ok + result.off} measures within range</h2>
                <span className="muted small">{result.matches} simulated against {result.historical_matches} real matches, {result.historical_years.join("–")}</span>
              </div>
              <div className="section-gap">
                <DistCompare sim={result.histograms.simulated} hist={result.histograms.historical} />
              </div>
            </div>
            <div className="panel">
              <div className="table-wrap">
                <table>
                  <thead><tr><th>Measure</th><th className="num">Engine</th><th className="num">Real</th><th className="num">Difference</th><th>Status</th></tr></thead>
                  <tbody>
                    {result.rows.map((r) => (
                      <tr key={r.metric}>
                        <td>{label(r.metric)}</td><td className="num">{fmt(r.simulated)}</td><td className="num">{fmt(r.historical)}</td>
                        <td className="num">{r.delta >= 0 ? "+" : ""}{r.delta_kind === "rel" ? `${(100 * r.delta).toFixed(1)}%` : `${(100 * r.delta).toFixed(1)} pts`}</td>
                        <td><StatusMark status={r.status} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
            <div className="panel">
              <h2>Keep a record</h2>
              <SaveBar key={`${result.seed}-${result.matches}-${result.format}`} kind="calibration"
                defaultTitle={`${result.format} calibration: ${result.ok}/${result.ok + result.off} within range`}
                request={{ page: "calibration", format: result.format, n: result.matches, seed: result.seed }}
                summary={{ ok: result.ok, off: result.off, rows: result.rows }} />
            </div>
          </>
        )}
      </div>
    </div>
  );
}
