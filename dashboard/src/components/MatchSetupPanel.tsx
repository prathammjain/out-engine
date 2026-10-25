import type { Format, Pitch } from "../api";
import { useLab, type MatchDraft } from "../state";
import { TeamEditor } from "./TeamEditor";

const PITCH_LABELS: Record<Pitch, string> = { balanced: "Balanced", flat: "Flat (batting)", green: "Green (seam)", dry: "Dry (spin)" };

export function MatchSetupPanel({ showToss = true }: { showToss?: boolean }) {
  const { draft, setDraft, setFormat, meta } = useLab();
  const set = (patch: Partial<MatchDraft>) => setDraft((d) => ({ ...d, ...patch }));
  return (
    <div className="stack">
      <div className="panel">
        <div className="row spread">
          <h2>Match</h2>
          <div className="segmented" role="group" aria-label="Format">
            {(["T20", "ODI"] as Format[]).map((f) => (
              <button key={f} aria-pressed={draft.format === f} onClick={() => { if (f !== draft.format) void setFormat(f); }}>{f}</button>
            ))}
          </div>
        </div>
        <div className="row section-gap">
          <label className="field" style={{ flex: 1 }}>Pitch
            <select value={draft.pitch} onChange={(e) => set({ pitch: e.target.value as Pitch })}>
              {(meta?.pitches ?? ["balanced"]).map((p) => <option key={p} value={p}>{PITCH_LABELS[p]}</option>)}
            </select>
          </label>
          {showToss && (
            <label className="field" style={{ flex: 1 }}>Toss
              <select value={draft.toss} onChange={(e) => set({ toss: e.target.value as MatchDraft["toss"] })}>
                <option value="random">Random toss</option>
                <option value="a-bat">{draft.a?.name ?? "Team A"} bat first</option>
                <option value="a-field">{draft.a?.name ?? "Team A"} bowl first</option>
                <option value="b-bat">{draft.b?.name ?? "Team B"} bat first</option>
                <option value="b-field">{draft.b?.name ?? "Team B"} bowl first</option>
              </select>
            </label>
          )}
        </div>
      </div>
      <TeamEditor side="a" color="var(--series-a)" draft={draft.a} onChange={(a) => set({ a })} />
      <TeamEditor side="b" color="var(--series-b)" draft={draft.b} onChange={(b) => set({ b })} />
    </div>
  );
}
