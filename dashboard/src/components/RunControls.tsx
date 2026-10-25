import type { ReactNode } from "react";

export function SeedInput({ seed, setSeed }: { seed: string; setSeed: (s: string) => void }) {
  return (
    <label className="field" style={{ flex: 1, minWidth: 140 }}>Seed (blank = random)
      <span className="row" style={{ flexWrap: "nowrap" }}>
        <input type="number" min={0} value={seed} onChange={(e) => setSeed(e.target.value)} placeholder="random" style={{ flex: 1 }} />
        <button className="btn btn-quiet" type="button" onClick={() => setSeed(String(Math.floor(Math.random() * 1e6)))}
                title="Pick a new seed">New</button>
      </span>
    </label>
  );
}

export function RunPanel({ children, onRun, busy, label }: { children?: ReactNode; onRun: () => void; busy: boolean; label: string }) {
  return (
    <div className="panel">
      <div className="row" style={{ alignItems: "flex-end" }}>{children}</div>
      <div className="section-gap"><button className="btn btn-primary btn-run" onClick={onRun} disabled={busy}>{busy ? "Running…" : label}</button></div>
    </div>
  );
}

export const parseSeed = (s: string): number | null => (s.trim() === "" ? null : Math.max(0, Math.floor(Number(s))));
