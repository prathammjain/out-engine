import { useState } from "react";
import { api, type Experiment, type ExperimentKind, type NoteKind } from "../api";
import { useLab } from "../state";
import { ErrorBox } from "./ErrorBox";

/** Save the current run as an experiment, and/or write a note linked to it. */
export function SaveBar({ kind, defaultTitle, request, summary }: {
  kind: ExperimentKind; defaultTitle: string; request: Record<string, unknown>; summary: Record<string, unknown>;
}) {
  const { params, author, setAuthor, toast } = useLab();
  const [saved, setSaved] = useState<Experiment | null>(null);
  const [noteOpen, setNoteOpen] = useState(false);
  const [error, setError] = useState<unknown>(null);

  const save = async (): Promise<Experiment | null> => {
    if (saved) return saved;
    try {
      const exp = await api.saveExperiment({ title: defaultTitle, kind, author: author || null, request, params, summary, tags: [] });
      setSaved(exp);
      toast("Experiment saved");
      return exp;
    } catch (e) { setError(e); return null; }
  };

  return (
    <>
      <div className="row">
        <button className="btn" onClick={save} disabled={!!saved}>{saved ? "Saved" : "Save experiment"}</button>
        <button className="btn" onClick={() => setNoteOpen(true)}>Write a note</button>
      </div>
      <ErrorBox error={error} />
      {noteOpen && (
        <NoteSheet title={`Note on: ${defaultTitle}`} author={author} setAuthor={setAuthor}
          onClose={() => setNoteOpen(false)}
          onSubmit={async (n) => {
            const exp = await save();
            await api.createNote({ ...n, experiment_id: exp?.id ?? null });
            toast("Note saved");
            setNoteOpen(false);
          }} />
      )}
    </>
  );
}

export function NoteSheet({ title, initial, author, setAuthor, onClose, onSubmit }: {
  title: string; author: string; setAuthor: (a: string) => void; onClose: () => void;
  initial?: { title: string; body: string; kind: NoteKind; tags: string[] };
  onSubmit: (n: { title: string; body: string; kind: NoteKind; tags: string[]; author: string | null }) => Promise<void>;
}) {
  const [noteTitle, setNoteTitle] = useState(initial?.title ?? "");
  const [body, setBody] = useState(initial?.body ?? "");
  const [kind, setKind] = useState<NoteKind>(initial?.kind ?? "observation");
  const [tags, setTags] = useState((initial?.tags ?? []).join(", "));
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  return (
    <>
      <div className="sheet-backdrop" onClick={onClose} />
      <aside className="sheet" role="dialog" aria-label={title}>
        <div className="row spread"><h2>{initial ? "Edit note" : "New note"}</h2><button className="btn btn-quiet" onClick={onClose}>Close</button></div>
        <p className="muted small" style={{ margin: 0 }}>{title}</p>
        <div className="segmented" role="group" aria-label="Kind of note">
          {(["observation", "challenge", "idea", "decision"] as NoteKind[]).map((k) => (
            <button key={k} aria-pressed={kind === k} onClick={() => setKind(k)}>{k[0].toUpperCase() + k.slice(1)}</button>
          ))}
        </div>
        <label className="field">Title<input type="text" value={noteTitle} onChange={(e) => setNoteTitle(e.target.value)}
          placeholder="e.g. Chasing sides win too often at the death" /></label>
        <label className="field">What did you see, and why does it matter?
          <textarea value={body} onChange={(e) => setBody(e.target.value)} rows={8} /></label>
        <label className="field">Tags (comma separated)<input type="text" value={tags} onChange={(e) => setTags(e.target.value)}
          placeholder="calibration, chase, spin" /></label>
        <label className="field">Your name<input type="text" value={author} onChange={(e) => setAuthor(e.target.value)} /></label>
        <ErrorBox error={error} />
        <div className="row">
          <button className="btn btn-primary" disabled={!noteTitle.trim() || busy} onClick={async () => {
            setBusy(true);
            try {
              await onSubmit({ title: noteTitle.trim(), body, kind, author: author || null,
                tags: tags.split(",").map((t) => t.trim()).filter(Boolean) });
            } catch (e) { setError(e); } finally { setBusy(false); }
          }}>Save note</button>
        </div>
      </aside>
    </>
  );
}
