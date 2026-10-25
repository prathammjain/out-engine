import { useEffect, useState } from "react";
import { api, type Format, type PlayerCard, type PlayerProfile, type Snapshot, type StatsBlock } from "../api";
import { RatingHistory } from "../charts/RatingHistory";
import { ErrorBox } from "../components/ErrorBox";
import { versionTag } from "../components/TeamEditor";

const ROLES = ["Batter", "WK-Batter", "All-rounder", "Bowler"];
const KIND_LABEL: Record<string, string> = {
  team_year: "Team-years (game)", all_time: "Legend teams", legends: "Legends", world_cup: "World Cups", year: "Years by format",
};
const isGameCard = (snapshotId: string) => snapshotId.startsWith("year-") || snapshotId.startsWith("legend-");

function Stats({ s, title }: { s: StatsBlock; title: string }) {
  const overs = s.bowl_balls ? `${Math.floor(s.bowl_balls / 6)}.${s.bowl_balls % 6} overs, ` : "";
  return (
    <div>
      <h3>{title}</h3>
      <dl className="kv">
        <dt>Matches</dt><dd>{s.matches}</dd>
        <dt>Batting</dt><dd>{s.runs ?? "–"} runs{s.balls ? ` off ${s.balls} balls` : ""}, average {s.average ?? "–"}, strike rate {s.strike_rate ?? "–"}</dd>
        {s.fours !== undefined && <><dt>Boundaries</dt><dd>{s.fours} fours, {s.sixes} sixes, {s.fifties} fifties, {s.hundreds} hundreds</dd></>}
        <dt>Bowling</dt><dd>{s.wickets ? `${s.wickets} wicket${s.wickets === 1 ? "" : "s"}, ${overs}economy ${s.economy ?? "–"}, average ${s.bowl_average ?? "–"}` : "no wickets recorded"}</dd>
      </dl>
    </div>
  );
}

function ProfileSheet({ id, onClose, onOpen }: { id: string; onClose: () => void; onOpen: (id: string) => void }) {
  const [p, setP] = useState<PlayerProfile | null>(null);
  const [error, setError] = useState<unknown>(null);
  useEffect(() => { setP(null); api.player(id).then(setP).catch(setError); }, [id]);
  const sameFormat = (p?.other_versions ?? []).filter((v) => v.format === p?.format && isGameCard(v.snapshot_id));
  const history = sameFormat.filter((v) => v.snapshot_id.startsWith("year-"));
  return (
    <>
      <div className="sheet-backdrop" onClick={onClose} />
      <aside className="sheet" role="dialog" aria-label="Player profile">
        <div className="row spread"><h2>{p ? p.full_name ?? p.name : "Loading…"}</h2><button className="btn btn-quiet" onClick={onClose}>Close</button></div>
        <ErrorBox error={error} />
        {p && (
          <>
            <div className="muted">{p.team}, {p.version_label}, playing {p.format}, {p.role}
              {p.bowling_type && `, ${p.bowling_type} bowler${p.bowling_type_source === "inferred" ? " (inferred)" : ""}`}</div>
            {p.converted && <p className="small" style={{ margin: 0 }}>Built from {p.source_format} data and converted to {p.format} keeping the same standing among peers.</p>}
            {p.origin === "curated" && <p className="small" style={{ margin: 0 }}>From a curated career record ({p.provenance.source}), adjusted for the scoring of its era.</p>}
            <div className="profile-ratings">
              <div><div className="big">{p.ratings.overall}</div><div className="muted small">overall</div></div>
              <div><div className="tile-value">{p.ratings.batting}</div><div className="muted small">batting</div></div>
              <div><div className="tile-value">{p.ratings.bowling ?? "–"}</div><div className="muted small">bowling</div></div>
            </div>
            {!!p.ratings.manual_adjustment && <p className="small">Includes a manual adjustment of {p.ratings.manual_adjustment} points.</p>}
            {history.length > 1 && (
              <div><h3>{p.format} rating year by year</h3>
                <RatingHistory current={p.id} points={history.map((v) => ({ id: v.id, label: v.snapshot_id.match(/\d{4}/)?.[0] ?? v.snapshot_id, value: v.overall }))} />
              </div>
            )}
            <div>
              <h3>Every version, playing {p.format}</h3>
              <div className="chips">
                {sameFormat.map((v) => (
                  <button key={v.id} className="chip" style={{ cursor: "pointer", fontWeight: v.id === p.id ? 600 : 400 }} onClick={() => onOpen(v.id)}>
                    {v.version_label}{v.converted ? " (converted)" : ""}: {v.overall}{v.is_peak ? ", peak" : ""}
                  </button>
                ))}
              </div>
            </div>
            <div>
              <h3>What the engine believes (era- and opposition-adjusted)</h3>
              <dl className="kv">
                <dt>Strike rate</dt><dd>{p.skill.projected_strike_rate}</dd>
                <dt>Batting average</dt><dd>{p.skill.projected_average ?? "–"}</dd>
                <dt>Economy</dt><dd>{p.skill.projected_economy}</dd>
                <dt>Balls per wicket</dt><dd>{p.skill.projected_bowl_strike_rate ?? "–"}</dd>
                <dt>Typical slot</dt><dd>{p.sim.batting_position.toFixed(1)} ({p.sim.bat_group} order)</dd>
                <dt>Overs by phase</dt><dd>{p.sim.phase_share.map((s) => `${(100 * s).toFixed(0)}%`).join(" / ")} (powerplay / middle / death)</dd>
                <dt>Sample</dt><dd>batting {p.sample.bat_quality}, bowling {p.sample.bowl_quality}</dd>
              </dl>
            </div>
            {Object.entries(p.observed).map(([k, block]) => <Stats key={k} s={block} title={`Recorded: ${p.observed_labels[k] ?? k}`} />)}
            <p className="muted small">Profile {p.id}, method {p.provenance.method}.</p>
          </>
        )}
      </aside>
    </>
  );
}

export function Players() {
  const [format, setFormat] = useState<Format>("T20");
  const [collections, setCollections] = useState<Snapshot[]>([]);
  const [collection, setCollection] = useState("");
  const [team, setTeam] = useState("");
  const [role, setRole] = useState("");
  const [origin, setOrigin] = useState("");
  const [peakOnly, setPeakOnly] = useState(true);
  const [q, setQ] = useState("");
  const [sort, setSort] = useState("overall");
  const [data, setData] = useState<{ total: number; items: PlayerCard[] } | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [open, setOpen] = useState<string | null>(null);

  useEffect(() => { api.snapshots(format).then(setCollections).catch(setError); }, [format]);
  useEffect(() => {
    const t = window.setTimeout(() => {
      api.players({ format, snapshot: collection, team, role, origin, q, sort, peak_only: peakOnly, game_cards: !collection, limit: 100 })
        .then(setData).catch(setError);
    }, 150);
    return () => window.clearTimeout(t);
  }, [format, collection, team, role, origin, q, sort, peakOnly]);
  const teams = collections.find((s) => s.id === collection)?.teams ?? [];

  return (
    <div className="panel">
      <div className="filters">
        <div className="segmented" role="group" aria-label="Format">
          {(["T20", "ODI"] as Format[]).map((f) => <button key={f} aria-pressed={format === f} onClick={() => setFormat(f)}>{f}</button>)}
        </div>
        <label className="field">Collection<select value={collection} onChange={(e) => { setCollection(e.target.value); setTeam(""); }}>
          <option value="">Everyone</option>
          {Object.entries(KIND_LABEL).map(([kind, label]) => (
            <optgroup key={kind} label={label}>
              {collections.filter((c) => c.kind === kind).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </optgroup>
          ))}
        </select></label>
        <label className="field">Team<select value={team} onChange={(e) => setTeam(e.target.value)} disabled={!collection}>
          <option value="">All</option>{teams.map((t) => <option key={t}>{t}</option>)}</select></label>
        <label className="field">Role<select value={role} onChange={(e) => setRole(e.target.value)}>
          <option value="">All</option>{ROLES.map((r) => <option key={r}>{r}</option>)}</select></label>
        <label className="field">Data<select value={origin} onChange={(e) => setOrigin(e.target.value)}>
          <option value="">All</option><option value="cricsheet">Ball-by-ball</option><option value="curated">Curated legends</option></select></label>
        <label className="field">Sort by<select value={sort} onChange={(e) => setSort(e.target.value)}>
          <option value="overall">Overall</option><option value="batting">Batting</option><option value="bowling">Bowling</option>
          <option value="name">Name</option><option value="year">Year</option></select></label>
        <label className="field" style={{ flex: 1, minWidth: 160 }}>Search<input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="e.g. virat kohli" /></label>
        <label className="check"><input type="checkbox" checked={peakOnly} onChange={(e) => setPeakOnly(e.target.checked)} />Peak versions only</label>
      </div>
      <ErrorBox error={error} />
      {data && (
        <>
          <p className="hint">{data.total} profiles{data.total > data.items.length ? `, showing the first ${data.items.length}` : ""}. Every player-year is its own profile; pick a row to open it.</p>
          <div className="table-wrap">
            <table>
              <thead><tr><th>Player</th><th>Team</th><th>Version</th><th>Role</th><th className="num">Overall</th><th className="num">Bat</th><th className="num">Bowl</th><th>Bowls</th><th>Data</th></tr></thead>
              <tbody>
                {data.items.map((p) => (
                  <tr key={p.id} className="clickable" onClick={() => setOpen(p.id)} tabIndex={0}
                      onKeyDown={(e) => { if (e.key === "Enter") setOpen(p.id); }}>
                    <td>{p.full_name ?? p.name}{p.is_keeper && <span className="keeper-mark"> †</span>}</td><td className="muted">{p.team}</td>
                    <td className="small">{versionTag(p)}</td><td>{p.role}</td>
                    <td className="num"><span className="rating">{p.ratings.overall}</span></td>
                    <td className="num">{p.ratings.batting}</td><td className="num">{p.ratings.bowling ?? "–"}</td>
                    <td className="muted">{p.bowling_type ?? "–"}</td>
                    <td className="muted small">{p.origin === "curated" ? "curated record" : `${p.sample.bat_quality}/${p.sample.bowl_quality}`}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
      {open && <ProfileSheet id={open} onClose={() => setOpen(null)} onOpen={setOpen} />}
    </div>
  );
}
