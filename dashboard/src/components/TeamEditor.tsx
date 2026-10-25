import { useEffect, useMemo, useState } from "react";
import { api, type CollectionKind, type PlayerCard, type Snapshot, type Squad } from "../api";
import { loadPreset, useLab, type TeamDraft } from "../state";

const GROUPS: { kind: CollectionKind; label: string }[] = [
  { kind: "team_year", label: "Team-years (game)" },
  { kind: "all_time", label: "Legend teams" },
  { kind: "world_cup", label: "World Cups" },
  { kind: "year", label: "Years by format" },
  { kind: "legends", label: "Legends" },
];

export function versionTag(p: PlayerCard): string {
  const parts = [p.version_label];
  if (p.converted) parts.push(`from ${p.source_format} data`);
  if (p.is_peak) parts.push("peak");
  return parts.join(", ");
}

function PlayerSearch({ format, excludePeople, onPick, onClose }: {
  format: string; excludePeople: string[]; onPick: (p: PlayerCard) => void; onClose: () => void;
}) {
  const [q, setQ] = useState("");
  const [peakOnly, setPeakOnly] = useState(false);
  const [items, setItems] = useState<PlayerCard[]>([]);
  const exclude = excludePeople.join(",");
  useEffect(() => {
    const t = window.setTimeout(() => {
      api.players({ format, q, limit: 30, peak_only: peakOnly, exclude_players: exclude, game_cards: true })
        .then((r) => setItems(r.items)).catch(() => setItems([]));
    }, 180);
    return () => window.clearTimeout(t);
  }, [q, format, peakOnly, exclude]);
  return (
    <div className="search-pop">
      <div className="row">
        <input type="search" autoFocus placeholder="Any player, any year, e.g. virat kohli or viv richards" value={q}
               onChange={(e) => setQ(e.target.value)} style={{ flex: 1 }} aria-label="Search players" />
        <button className="btn btn-quiet" onClick={onClose}>Cancel</button>
      </div>
      <label className="check small" style={{ marginTop: 6 }}>
        <input type="checkbox" checked={peakOnly} onChange={(e) => setPeakOnly(e.target.checked)} />Peak versions only
      </label>
      <p className="hint" style={{ margin: "4px 0 0" }}>Players already in either team are hidden, whichever year they were picked from.</p>
      <ul>
        {items.map((p) => (
          <li key={p.id}>
            <button onClick={() => onPick(p)}>
              <span>{p.full_name ?? p.name} <span className="muted small">{p.team}, {versionTag(p)}, {p.role}</span></span>
              <span className="rating">{p.ratings.overall}</span>
            </button>
          </li>
        ))}
        {items.length === 0 && <li className="muted small" style={{ padding: 6 }}>No available players match.</li>}
      </ul>
    </div>
  );
}

export function TeamEditor({ side, draft, onChange, color }: {
  side: "a" | "b"; draft: TeamDraft | null; onChange: (d: TeamDraft) => void; color: string;
}) {
  const { draft: match } = useLab();
  const [collections, setCollections] = useState<Snapshot[]>([]);
  const [squads, setSquads] = useState<Squad[]>([]);
  const [replacing, setReplacing] = useState<number | null>(null);
  const [collectionId, setCollectionId] = useState(draft?.snapshotId ?? "");

  useEffect(() => { api.snapshots(match.format).then(setCollections).catch(() => setCollections([])); }, [match.format]);
  useEffect(() => { if (draft) setCollectionId(draft.snapshotId); }, [draft]);
  useEffect(() => {
    if (collectionId) api.squads(collectionId, match.format).then(setSquads).catch(() => setSquads([]));
  }, [collectionId, match.format]);
  // Every person already picked by either side, in any version.
  const takenPeople = useMemo(
    () => [...(match.a?.players ?? []), ...(match.b?.players ?? [])].map((p) => p.player_id),
    [match.a, match.b],
  );

  if (!draft) return <div className="panel muted">Loading team…</div>;
  const avg = draft.players.reduce((s, p) => s + p.ratings.overall, 0) / Math.max(draft.players.length, 1);
  const update = (patch: Partial<TeamDraft>) => onChange({ ...draft, ...patch });
  const move = (i: number, dir: -1 | 1) => {
    const j = i + dir;
    if (j < 0 || j >= draft.players.length) return;
    const players = [...draft.players];
    [players[i], players[j]] = [players[j], players[i]];
    update({ players });
  };
  const current = collections.find((c) => c.id === collectionId);

  return (
    <div className="panel">
      <div className="team-head">
        <span className="team-key" style={{ background: color }} aria-hidden />
        <input className="team-name-input" type="text" value={draft.name} aria-label={`Team ${side.toUpperCase()} name`}
               onChange={(e) => update({ name: e.target.value })} />
        <span className="rating" title="Average overall rating">{avg.toFixed(0)}</span>
      </div>
      <div className="row">
        <select aria-label="Collection" value={collectionId} onChange={(e) => setCollectionId(e.target.value)} style={{ flex: 1 }}>
          {GROUPS.map((g) => {
            const items = collections.filter((c) => c.kind === g.kind);
            if (!items.length) return null;
            return (
              <optgroup key={g.kind} label={g.label}>
                {items.map((c) => (
                  <option key={c.id} value={c.id}>{c.name}{c.native ? "" : ` (${c.source_format} data)`}</option>
                ))}
              </optgroup>
            );
          })}
        </select>
        <select aria-label="Load a team" value="" style={{ flex: 1 }} disabled={squads.length === 0}
                onChange={async (e) => { if (e.target.value) onChange(await loadPreset(collectionId, e.target.value, match.format)); }}>
          <option value="">{squads.length ? "Load a team…" : "No preset XIs here"}</option>
          {squads.map((s) => <option key={s.team} value={s.team}>{s.team} ({s.average_overall})</option>)}
        </select>
      </div>
      {current?.kind === "legends" && <p className="hint" style={{ marginTop: 6 }}>Legends have no preset XIs. Use Swap to bring any legend into your side.</p>}
      <ol className="xi">
        {draft.players.map((p, i) => (
          <li key={p.id}>
            <span className="pos">{i + 1}</span>
            <span className="who" title={`${p.full_name ?? p.name}, ${p.team}, ${versionTag(p)}`}>
              {p.name}
              {draft.keeper === p.id && <span className="keeper-mark"> †</span>}
              <small>{p.role}, {p.version_label}{p.converted ? ` (${p.source_format})` : ""}</small>
            </span>
            <span className="rating">{p.ratings.overall}</span>
            <span className="acts">
              <button className="btn btn-quiet" onClick={() => move(i, -1)} aria-label={`Move ${p.name} up`} disabled={i === 0}>↑</button>
              <button className="btn btn-quiet" onClick={() => move(i, 1)} aria-label={`Move ${p.name} down`} disabled={i === 10}>↓</button>
              <button className="btn btn-quiet" onClick={() => setReplacing(replacing === i ? null : i)}>Swap</button>
              <button className="btn btn-quiet" onClick={() => update({ keeper: p.id })} aria-label={`Make ${p.name} keeper`}
                      disabled={draft.keeper === p.id} title="Wicketkeeper">†</button>
            </span>
            {replacing === i && (
              <div style={{ gridColumn: "1 / -1" }}>
                <PlayerSearch format={match.format} excludePeople={takenPeople}
                  onClose={() => setReplacing(null)}
                  onPick={(np) => {
                    const players = [...draft.players];
                    players[i] = np;
                    update({ players, keeper: draft.keeper === p.id ? (np.is_keeper ? np.id : null) : draft.keeper });
                    setReplacing(null);
                  }} />
              </div>
            )}
          </li>
        ))}
      </ol>
      {!draft.keeper && <p className="hint" style={{ marginTop: 8 }}>No wicketkeeper picked: stumpings won't happen.</p>}
    </div>
  );
}
