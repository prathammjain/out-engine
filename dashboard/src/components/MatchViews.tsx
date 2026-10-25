import { useMemo, useState } from "react";
import type { Delivery, Innings, MatchResult } from "../api";

const KEY_COLOR = { a: "var(--series-a)", b: "var(--series-b)" };

export function Scoreboard({ m }: { m: MatchResult }) {
  return (
    <div className="board">
      <div className="board-rows">
        {m.innings.map((inn) => (
          <div className="board-row" key={inn.number}>
            <span className="team-key" style={{ background: KEY_COLOR[inn.batting_key] }} aria-hidden />
            <span className="board-team">{inn.batting_team}<small>{inn.number === 1 ? "batted first" : `chasing ${inn.target}`}</small></span>
            <span className="board-score">{inn.runs}/{inn.wickets}<span className="ov">{inn.overs} ov</span></span>
          </div>
        ))}
      </div>
      <div className="board-result">
        <strong>{m.result.text}</strong>
        <span className="board-meta">
          {m.toss.winner} won the toss and chose to {m.toss.decision}
          {m.player_of_match && <> · Player of the match: {m.player_of_match.name}</>}
        </span>
      </div>
    </div>
  );
}

export function ScorecardView({ inn }: { inn: Innings }) {
  const dnb = inn.batting.filter((b) => b.did_not_bat);
  return (
    <div className="stack">
      <div className="table-wrap">
        <table>
          <caption className="muted small" style={{ textAlign: "left", paddingBottom: 6 }}>
            {inn.batting_team} batting: {inn.runs}/{inn.wickets} in {inn.overs} overs (run rate {inn.run_rate})
          </caption>
          <thead><tr><th>Batter</th><th></th><th className="num">R</th><th className="num">B</th><th className="num">4s</th><th className="num">6s</th><th className="num">SR</th></tr></thead>
          <tbody>
            {inn.batting.filter((b) => !b.did_not_bat).map((b) => (
              <tr key={b.profile_id}>
                <td>{b.name}</td><td className="how-out">{b.how_out}</td>
                <td className="num"><strong>{b.runs}</strong></td><td className="num">{b.balls}</td>
                <td className="num">{b.fours}</td><td className="num">{b.sixes}</td>
                <td className="num">{b.strike_rate ?? "–"}</td>
              </tr>
            ))}
            <tr>
              <td>Extras</td>
              <td className="how-out">b {inn.extras.byes}, lb {inn.extras.legbyes}, w {inn.extras.wides}, nb {inn.extras.noballs}</td>
              <td className="num">{inn.extras.total}</td><td colSpan={4} />
            </tr>
          </tbody>
        </table>
      </div>
      {dnb.length > 0 && <p className="small muted" style={{ margin: 0 }}>Did not bat: {dnb.map((b) => b.name).join(", ")}</p>}
      {inn.fall_of_wickets.length > 0 && (
        <p className="small muted" style={{ margin: 0 }}>
          Fall of wickets: {inn.fall_of_wickets.map((w) => `${w.score}-${w.wicket} (${w.name}, ${w.over})`).join(", ")}
        </p>
      )}
      <div className="table-wrap">
        <table>
          <thead><tr><th>Bowler</th><th className="num">O</th><th className="num">M</th><th className="num">R</th><th className="num">W</th><th className="num">Econ</th><th className="num">Dots</th><th className="num">Wd</th><th className="num">Nb</th></tr></thead>
          <tbody>
            {inn.bowling.map((b) => (
              <tr key={b.profile_id}>
                <td>{b.name}</td><td className="num">{b.overs}</td><td className="num">{b.maidens}</td>
                <td className="num">{b.runs}</td><td className="num"><strong>{b.wickets}</strong></td>
                <td className="num">{b.economy ?? "–"}</td><td className="num">{b.dots}</td>
                <td className="num">{b.wides}</td><td className="num">{b.noballs}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function ballText(d: Delivery): [string, string] {
  if (d.wicket) return ["W", "wkt"];
  switch (d.outcome) {
    case "WIDE": return [d.runs > 1 ? `${d.runs}wd` : "wd", "extra"];
    case "NOBALL": return [d.batter_runs ? `nb+${d.batter_runs}` : "nb", "extra"];
    case "BYES": return [`${d.runs}${d.extras?.type === "legbye" ? "lb" : "b"}`, "extra"];
    case "FOUR": return ["4", "four"];
    case "SIX": return ["6", "six"];
    case "DOT": return ["•", "dot"];
    default: return [String(d.runs), ""];
  }
}

export function BallLedger({ inn, names }: { inn: Innings; names: Record<string, string> }) {
  const [selected, setSelected] = useState<Delivery | null>(null);
  const overs = useMemo(() => {
    const by = new Map<number, Delivery[]>();
    for (const d of inn.deliveries ?? []) by.set(d.over, [...(by.get(d.over) ?? []), d]);
    return [...by.entries()];
  }, [inn]);
  if (!inn.deliveries) return <p className="muted">Ball-by-ball data was not requested.</p>;
  return (
    <div>
      {selected ? <BallDetail d={selected} names={names} /> : (
        <p className="hint">Each row is an over. Pick a ball to see the batter's intent and the odds the engine sampled from.</p>
      )}
      <div className="ledger" role="list" aria-label={`${inn.batting_team} ball by ball`}>
        {overs.map(([over, balls]) => {
          const runs = balls.reduce((s, d) => s + d.runs, 0);
          return (
            <div className="ledger-row" role="listitem" key={over}>
              <span className="ledger-over">{over + 1}</span>
              <span className="ledger-balls">
                {balls.map((d) => {
                  const [txt, cls] = ballText(d);
                  return (
                    <button key={d.seq} className={`ball ${cls}${d.free_hit ? " fh" : ""}`} aria-pressed={selected === d}
                            onClick={() => setSelected(selected === d ? null : d)} aria-label={d.commentary}>{txt}</button>
                  );
                })}
              </span>
              <span className="ledger-tot" title="Runs this over (score at end of over)">{runs} ({balls[balls.length - 1].score}/{balls[balls.length - 1].wickets})</span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function BallDetail({ d, names }: { d: Delivery; names: Record<string, string> }) {
  const probs = d.debug?.probs;
  const max = probs ? Math.max(...Object.values(probs)) : 1;
  return (
    <div className="ball-detail">
      <div><strong>{d.label}</strong> {d.commentary}{d.free_hit && " (free hit)"}</div>
      <div className="small muted">
        {names[d.batter]} was looking to <strong>{d.intent}</strong>. Score after the ball: {d.score}/{d.wickets}.
      </div>
      {d.debug ? (
        <>
          <div className="small muted" style={{ marginTop: 4 }}>
            Intent odds: defend {(100 * d.debug.intent_probs.defend).toFixed(0)}%, rotate {(100 * d.debug.intent_probs.rotate).toFixed(0)}%,
            attack {(100 * d.debug.intent_probs.attack).toFixed(0)}% · situation score {d.debug.situation_z} ·
            wide {(100 * d.debug.p_wide).toFixed(1)}%, no-ball {(100 * d.debug.p_noball).toFixed(1)}%
          </div>
          {probs && (
            <div className="prob-bars">
              {Object.entries(probs).map(([k, v]) => (
                <div key={k} style={{ display: "contents" }}>
                  <span>{k.toLowerCase().replace("_", " ")}</span>
                  <span><span className="prob-bar" style={{ display: "block", width: `${(100 * v) / max}%` }} /></span>
                  <span className="num">{(100 * v).toFixed(1)}%</span>
                </div>
              ))}
            </div>
          )}
        </>
      ) : <div className="small muted">Turn on "Show the engine's odds" and run again to see probabilities for each ball.</div>}
    </div>
  );
}
