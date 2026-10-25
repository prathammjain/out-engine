import { useEffect, useMemo, useState } from "react";
import { api, type MatchResult } from "../api";
import { WormChart } from "../charts/WormChart";
import { ErrorBox } from "../components/ErrorBox";
import { MatchSetupPanel } from "../components/MatchSetupPanel";
import { BallLedger, Scoreboard, ScorecardView } from "../components/MatchViews";
import { ParamsPanel } from "../components/ParamsPanel";
import { parseSeed, RunPanel, SeedInput } from "../components/RunControls";
import { SaveBar } from "../components/SaveBar";
import { toSetup, useLab } from "../state";

export function takePendingSeed(page: string): string | null {
  try {
    const raw = sessionStorage.getItem(`lab-pending-seed-${page}`);
    sessionStorage.removeItem(`lab-pending-seed-${page}`);
    return raw;
  } catch { return null; }
}

export function MatchLab() {
  const { draft, params, meta } = useLab();
  const [seed, setSeed] = useState("");
  const [debug, setDebug] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const [result, setResult] = useState<MatchResult | null>(null);
  const [tab, setTab] = useState("card-1");

  useEffect(() => { const s = takePendingSeed("match"); if (s) setSeed(s); }, []);

  const run = async () => {
    const setup = toSetup(draft);
    if (!setup) return;
    setBusy(true); setError(null);
    try {
      const r = await api.simulate(setup, params, parseSeed(seed), debug);
      setResult(r); setSeed(String(r.seed));
    } catch (e) { setError(e); } finally { setBusy(false); }
  };

  const names = useMemo(() => Object.fromEntries(
    (result?.teams ?? []).flatMap((t) => t.players.map((p) => [p.profile_id, p.name]))), [result]);

  return (
    <div className="lab-grid">
      <div className="stack">
        <MatchSetupPanel />
        <ParamsPanel />
      </div>
      <div className="stack">
        <RunPanel onRun={run} busy={busy || !draft.a || !draft.b} label="Play the match">
          <SeedInput seed={seed} setSeed={setSeed} />
          <label className="check"><input type="checkbox" checked={debug} onChange={(e) => setDebug(e.target.checked)} />Show the engine's odds</label>
        </RunPanel>
        <ErrorBox error={error} />
        {!result && !error && <div className="panel empty">Pick two teams and play a match. Same seed and settings always give the same match.</div>}
        {result && (
          <>
            <Scoreboard m={result} />
            <div className="panel">
              <div className="row spread"><h2>How the innings unfolded</h2><span className="muted small">Seed {result.seed}, {result.pitch} pitch, {result.conditions > 0.1 ? "a tough day for batting" : result.conditions < -0.1 ? "a good day for batting" : "an ordinary day"}</span></div>
              <WormChart innings={result.innings} overs={meta?.formats[result.format]?.overs ?? 20} />
            </div>
            <div className="panel">
              <div className="tabs" role="tablist">
                {result.innings.map((inn) => (
                  <button key={`c${inn.number}`} role="tab" aria-selected={tab === `card-${inn.number}`} onClick={() => setTab(`card-${inn.number}`)}>
                    {inn.batting_team} scorecard</button>
                ))}
                {result.innings.map((inn) => (
                  <button key={`b${inn.number}`} role="tab" aria-selected={tab === `balls-${inn.number}`} onClick={() => setTab(`balls-${inn.number}`)}>
                    {inn.batting_team} ball by ball</button>
                ))}
              </div>
              {result.innings.map((inn) => tab === `card-${inn.number}` && <ScorecardView key={inn.number} inn={inn} />)}
              {result.innings.map((inn) => tab === `balls-${inn.number}` && <BallLedger key={inn.number} inn={inn} names={names} />)}
            </div>
            <div className="panel">
              <h2>Keep a record</h2>
              <p className="hint">Saving stores the setup, settings and seed, so anyone can replay this exact match later.</p>
              <SaveBar key={`${result.seed}-${result.result.text}`} kind="single"
                defaultTitle={`${result.innings[0].batting_team} v ${result.innings[1].batting_team}: ${result.result.text}`}
                request={{ page: "match", match: toSetup(draft), draft, seed: result.seed, debug }}
                summary={{ result: result.result.text, scores: result.innings.map((i) => `${i.batting_team} ${i.runs}/${i.wickets} (${i.overs})`),
                           player_of_match: result.player_of_match?.name ?? null }} />
            </div>
          </>
        )}
      </div>
    </div>
  );
}
