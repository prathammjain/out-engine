import { useEffect, useState } from "react";
import { api, type BatchResult, type PerformerRow } from "../api";
import { Histogram } from "../charts/Histogram";
import { WinBar } from "../charts/WinBar";
import { ErrorBox } from "../components/ErrorBox";
import { MatchSetupPanel } from "../components/MatchSetupPanel";
import { ParamsPanel } from "../components/ParamsPanel";
import { parseSeed, RunPanel, SeedInput } from "../components/RunControls";
import { SaveBar } from "../components/SaveBar";
import { toSetup, useLab } from "../state";
import { takePendingSeed } from "./MatchLab";

const pct = (v: number) => `${(100 * v).toFixed(1)}%`;

function Performers({ rows, kind }: { rows: PerformerRow[]; kind: "bat" | "bowl" }) {
  return (
    <div className="table-wrap">
      <table>
        <thead>{kind === "bat"
          ? <tr><th>Batter</th><th>Team</th><th className="num">Runs a match</th><th className="num">Avg</th><th className="num">SR</th><th className="num">50+ rate</th></tr>
          : <tr><th>Bowler</th><th>Team</th><th className="num">Wickets a match</th><th className="num">Econ</th></tr>}
        </thead>
        <tbody>
          {rows.map((r) => kind === "bat" ? (
            <tr key={r.profile_id}><td>{r.name}</td><td className="muted">{r.team}</td><td className="num">{r.runs_per_match}</td>
              <td className="num">{r.average ?? "–"}</td><td className="num">{r.strike_rate ?? "–"}</td><td className="num">{pct(r.fifty_rate)}</td></tr>
          ) : (
            <tr key={r.profile_id}><td>{r.name}</td><td className="muted">{r.team}</td><td className="num">{r.wickets_per_match}</td>
              <td className="num">{r.economy ?? "–"}</td></tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function BatchLab() {
  const { draft, params, meta } = useLab();
  const [n, setN] = useState(500);
  const [seed, setSeed] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [result, setResult] = useState<BatchResult | null>(null);
  useEffect(() => { const s = takePendingSeed("batch"); if (s) setSeed(s); }, []);
  const max = meta?.limits.max_batch_matches ?? 2000;
  const nameA = draft.a?.name ?? "Team A", nameB = draft.b?.name ?? "Team B";

  const run = async () => {
    const setup = toSetup(draft);
    if (!setup) return;
    setBusy(true); setError(null);
    try { const r = await api.batch(setup, params, n, parseSeed(seed)); setResult(r); setSeed(String(r.seed)); }
    catch (e) { setError(e); } finally { setBusy(false); }
  };

  return (
    <div className="lab-grid">
      <div className="stack"><MatchSetupPanel /><ParamsPanel /></div>
      <div className="stack">
        <RunPanel onRun={run} busy={busy || !draft.a || !draft.b} label={`Play ${n} matches`}>
          <label className="field">Matches
            <select value={n} onChange={(e) => setN(Number(e.target.value))}>
              {[100, 250, 500, 1000, 2000].filter((v) => v <= max).map((v) => <option key={v} value={v}>{v}</option>)}
            </select>
          </label>
          <SeedInput seed={seed} setSeed={setSeed} />
        </RunPanel>
        <ErrorBox error={error} />
        {!result && !error && <div className="panel empty">Play the same fixture hundreds of times to see how often each side wins and what a typical innings looks like.</div>}
        {result && (
          <>
            <div className="panel">
              <div className="row spread"><h2>Who wins, and how often</h2><span className="muted small">{result.matches} matches in {(result.elapsed_ms / 1000).toFixed(1)}s, seed {result.seed}</span></div>
              <div className="section-gap"><WinBar a={result.win_rate.a ?? 0} b={result.win_rate.b ?? 0} tie={result.tie_rate} nameA={nameA} nameB={nameB} /></div>
              <div className="tiles section-gap">
                <div className="tile"><div className="tile-label">Average first innings</div><div className="tile-value">{result.first_innings_runs_mean.toFixed(0)}</div>
                  <div className="tile-note">middle 80%: {result.first_innings_runs_p10_p50_p90[0]}–{result.first_innings_runs_p10_p50_p90[2]}</div></div>
                <div className="tile"><div className="tile-label">Chasing side wins</div><div className="tile-value">{pct(result.chasing_win_rate)}</div>
                  <div className="tile-note">toss winner wins {pct(result.toss_winner_win_rate)}</div></div>
                <div className="tile"><div className="tile-label">Fours an innings</div><div className="tile-value">{result.fours_per_innings.toFixed(1)}</div>
                  <div className="tile-note">first innings</div></div>
                <div className="tile"><div className="tile-label">Sixes an innings</div><div className="tile-value">{result.sixes_per_innings.toFixed(1)}</div>
                  <div className="tile-note">first innings</div></div>
                <div className="tile"><div className="tile-label">Wickets, first innings</div><div className="tile-value">{result.first_innings_wickets_mean}</div>
                  <div className="tile-note">bowled out {pct(result.first_innings_all_out_rate)}</div></div>
              </div>
            </div>
            <div className="panel">
              <h2>First-innings totals</h2>
              <p className="hint">Share of matches by first-innings score, in bands of {result.first_innings_runs_histogram.bin_width} runs.</p>
              <Histogram start={result.first_innings_runs_histogram.start} binWidth={result.first_innings_runs_histogram.bin_width}
                         counts={result.first_innings_runs_histogram.counts} label="First-innings totals" />
              <table className="section-gap">
                <thead><tr><th>Phase (first innings)</th><th className="num">Run rate</th></tr></thead>
                <tbody>{Object.entries(result.run_rate_by_phase_first_innings).map(([k, v]) => (
                  <tr key={k}><td>{k[0].toUpperCase() + k.slice(1)}</td><td className="num">{v}</td></tr>))}</tbody>
              </table>
            </div>
            <div className="panel"><h2>Top batters</h2><Performers rows={result.top_batters} kind="bat" /></div>
            <div className="panel"><h2>Top bowlers</h2><Performers rows={result.top_bowlers} kind="bowl" /></div>
            <div className="panel">
              <h2>Keep a record</h2>
              <SaveBar key={`${result.seed}-${result.matches}`} kind="batch"
                defaultTitle={`${nameA} v ${nameB} × ${result.matches}: ${nameA} win ${pct(result.win_rate.a ?? 0)}`}
                request={{ page: "batch", match: toSetup(draft), draft, seed: result.seed, n: result.matches }}
                summary={{ win_rate: result.win_rate, chasing_win_rate: result.chasing_win_rate,
                           first_innings_runs_mean: result.first_innings_runs_mean, first_innings_runs_sd: result.first_innings_runs_sd,
                           sixes_per_innings: result.sixes_per_innings, fours_per_innings: result.fours_per_innings }} />
            </div>
          </>
        )}
      </div>
    </div>
  );
}
