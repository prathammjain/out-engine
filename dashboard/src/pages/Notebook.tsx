import { useCallback, useEffect, useState } from "react";
import { api, type Experiment, type Note, type NoteKind } from "../api";
import { ErrorBox } from "../components/ErrorBox";
import { NoteSheet } from "../components/SaveBar";
import { useLab, type MatchDraft } from "../state";

const KIND_LABEL: Record<NoteKind, string> = { observation: "Observation", challenge: "Challenge", idea: "Idea", decision: "Decision" };

function summaryLine(e: Experiment): string {
  const s = e.summary as Record<string, unknown>;
  if (e.kind === "single") return String(s.result ?? "");
  if (e.kind === "batch") {
    const w = s.win_rate as Record<string, number> | undefined;
    return w ? `Team A ${(100 * (w.a ?? 0)).toFixed(1)}% · first innings ${Number(s.first_innings_runs_mean).toFixed(0)}` : "";
  }
  return `${s.ok}/${Number(s.ok) + Number(s.off)} measures within range`;
}

export function Notebook({ go }: { go: (route: string) => void }) {
  const { author, setAuthor, setDraft, replaceParams, toast } = useLab();
  const [notes, setNotes] = useState<Note[]>([]);
  const [experiments, setExperiments] = useState<Experiment[]>([]);
  const [kind, setKind] = useState("");
  const [status, setStatus] = useState("open");
  const [q, setQ] = useState("");
  const [editing, setEditing] = useState<Note | "new" | null>(null);
  const [error, setError] = useState<unknown>(null);

  const load = useCallback(() => {
    api.notes({ kind, status, q }).then(setNotes).catch(setError);
    api.experiments().then(setExperiments).catch(setError);
  }, [kind, status, q]);
  useEffect(() => { const t = window.setTimeout(load, 150); return () => window.clearTimeout(t); }, [load]);
  const expById = Object.fromEntries(experiments.map((e) => [e.id, e]));

  const openExperiment = (e: Experiment) => {
    const req = e.request as { page?: string; draft?: MatchDraft; seed?: number };
    if (req.draft) setDraft(() => req.draft as MatchDraft);
    replaceParams(e.params);
    try { if (req.seed !== undefined) sessionStorage.setItem(`lab-pending-seed-${req.page}`, String(req.seed)); } catch { /* ignore */ }
    toast("Setup, settings and seed restored");
    go(req.page ?? "match");
  };

  return (
    <div className="lab-grid" style={{ gridTemplateColumns: "minmax(0, 1.4fr) minmax(300px, 1fr)" }}>
      <div className="panel">
        <div className="row spread"><h2>Notes</h2><button className="btn btn-primary" onClick={() => setEditing("new")}>New note</button></div>
        <div className="filters section-gap">
          <label className="field">Kind<select value={kind} onChange={(e) => setKind(e.target.value)}>
            <option value="">All</option>{Object.entries(KIND_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></label>
          <label className="field">Status<select value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">All</option><option value="open">Open</option><option value="resolved">Resolved</option></select></label>
          <label className="field" style={{ flex: 1, minWidth: 160 }}>Search<input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Words in title or body" /></label>
        </div>
        <ErrorBox error={error} />
        {notes.length === 0 && <p className="empty">No notes yet. Write down what you notice while testing, especially anything that feels wrong.</p>}
        {notes.map((n) => (
          <article className="note" key={n.id}>
            <div className="row spread">
              <span className="note-title">{n.title}</span>
              <span className="row">
                <button className="btn btn-quiet" onClick={async () => { await api.updateNote(n.id, { status: n.status === "open" ? "resolved" : "open" }); load(); }}>
                  {n.status === "open" ? "Mark resolved" : "Reopen"}</button>
                <button className="btn btn-quiet" onClick={() => setEditing(n)}>Edit</button>
                <button className="btn btn-quiet btn-danger" onClick={async () => { if (confirm(`Delete "${n.title}"?`)) { await api.deleteNote(n.id); load(); } }}>Delete</button>
              </span>
            </div>
            {n.body && <p className="note-body">{n.body}</p>}
            <div className="chips">
              <span className={`chip kind-${n.kind}`}>{KIND_LABEL[n.kind]}</span>
              {n.status === "resolved" && <span className="chip resolved">Resolved</span>}
              {n.tags.map((t) => <span className="chip" key={t}>{t}</span>)}
              {n.experiment_id && expById[n.experiment_id] && (
                <button className="chip" style={{ cursor: "pointer" }} onClick={() => openExperiment(expById[n.experiment_id!])}>
                  Linked: {expById[n.experiment_id].title.slice(0, 48)}</button>
              )}
              <span className="muted small">{n.author ? `${n.author}, ` : ""}{new Date(n.created_at).toLocaleString()}</span>
            </div>
          </article>
        ))}
      </div>
      <div className="panel">
        <h2>Saved experiments</h2>
        <p className="hint">Opening one restores its teams, settings and seed, so the run replays exactly (while the engine and data versions match).</p>
        {experiments.length === 0 && <p className="empty">Nothing saved yet. Use "Save experiment" after a run.</p>}
        <div className="table-wrap">
          <table>
            <tbody>
              {experiments.map((e) => (
                <tr key={e.id}>
                  <td>
                    <div><strong>{e.title}</strong></div>
                    <div className="muted small">{e.kind} · {summaryLine(e)} · {new Date(e.created_at).toLocaleDateString()} · data {e.bundle_version}</div>
                  </td>
                  <td className="num" style={{ whiteSpace: "nowrap" }}>
                    <button className="btn btn-quiet" onClick={() => openExperiment(e)}>Open</button>
                    <button className="btn btn-quiet btn-danger" onClick={async () => { if (confirm("Delete this experiment? Linked notes stay.")) { await api.deleteExperiment(e.id); load(); } }}>Delete</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      {editing && (
        <NoteSheet title={editing === "new" ? "Not linked to an experiment" : `Created ${new Date(editing.created_at).toLocaleString()}`}
          initial={editing === "new" ? undefined : { title: editing.title, body: editing.body, kind: editing.kind, tags: editing.tags }}
          author={author} setAuthor={setAuthor} onClose={() => setEditing(null)}
          onSubmit={async (n) => {
            if (editing === "new") await api.createNote(n); else await api.updateNote(editing.id, n);
            setEditing(null); toast("Note saved"); load();
          }} />
      )}
    </div>
  );
}
