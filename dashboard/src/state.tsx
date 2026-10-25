import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, ApiError, type Format, type MatchSetup, type Meta, type Params, type Pitch, type PlayerCard } from "./api";

export interface TeamDraft { name: string; snapshotId: string; team: string; players: PlayerCard[]; keeper: string | null }
export interface MatchDraft {
  format: Format; a: TeamDraft | null; b: TeamDraft | null; pitch: Pitch;
  toss: "random" | "a-bat" | "a-field" | "b-bat" | "b-field";
}

const DEFAULT_PRESETS: Record<Format, [string, string, string, string]> = {
  T20: ["t20wc-2024", "India", "t20wc-2024", "Australia"],
  ODI: ["odiwc-2023", "India", "odiwc-2023", "Australia"],
};

const store = {
  read<T>(key: string, fallback: T): T {
    try { const v = localStorage.getItem(key); return v ? (JSON.parse(v) as T) : fallback; } catch { return fallback; }
  },
  write(key: string, value: unknown) { try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* ignore */ } },
};

export async function loadPreset(snapshotId: string, team: string, format: Format): Promise<TeamDraft> {
  const squads = await api.squads(snapshotId, format);
  const sq = squads.find((s) => s.team === team) ?? squads[0];
  const year = snapshotId.match(/\d{4}/)?.[0];
  const name = snapshotId === "all-time" ? `${sq.team} all-time` : `${sq.team} ${year ?? ""}`.trim();
  return { name, snapshotId, team: sq.team, players: sq.xi, keeper: sq.keeper };
}

export function toSetup(d: MatchDraft): MatchSetup | null {
  if (!d.a || !d.b) return null;
  const toss = d.toss === "random" ? {} : { toss_winner: d.toss[0] as "a" | "b", toss_decision: d.toss.slice(2) as "bat" | "field" };
  return {
    format: d.format, pitch: d.pitch, ...toss,
    team_a: { name: d.a.name, players: d.a.players.map((p) => p.id), keeper: d.a.keeper },
    team_b: { name: d.b.name, players: d.b.players.map((p) => p.id), keeper: d.b.keeper },
  };
}

interface LabState {
  meta: Meta | null; metaError: string | null; needsKey: boolean;
  params: Params; defaults: Params; changedParams: string[];
  setParam: (name: string, value: number) => void; resetParams: () => void; replaceParams: (p: Params) => void;
  draft: MatchDraft; setDraft: (fn: (d: MatchDraft) => MatchDraft) => void; setFormat: (f: Format) => Promise<void>;
  author: string; setAuthor: (a: string) => void;
  toast: (msg: string) => void;
}

const Ctx = createContext<LabState | null>(null);

export function LabProvider({ children }: { children: ReactNode }) {
  const [meta, setMeta] = useState<Meta | null>(null);
  const [metaError, setMetaError] = useState<string | null>(null);
  const [needsKey, setNeedsKey] = useState(false);
  const [params, setParams] = useState<Params>(() => store.read("lab-params", {}));
  const [draft, setDraftState] = useState<MatchDraft>(() =>
    store.read("lab-draft-v2", { format: "T20", a: null, b: null, pitch: "balanced", toss: "random" }));
  const [author, setAuthorState] = useState<string>(() => store.read("lab-author", ""));
  const [toastMsg, setToastMsg] = useState<string | null>(null);
  const toastTimer = useRef<number>();

  useEffect(() => {
    api.meta().then(setMeta).catch((e: Error) => {
      if (e instanceof ApiError && e.status === 401) setNeedsKey(true);
      else setMetaError(e.message);
    });
  }, []);

  const defaults = useMemo(() => Object.fromEntries((meta?.params ?? []).map((p) => [p.name, p.default])), [meta]);
  const effective = useMemo(() => ({ ...defaults, ...params }), [defaults, params]);
  const changedParams = useMemo(
    () => Object.keys(params).filter((k) => k in defaults && Math.abs(params[k] - defaults[k]) > 1e-9), [params, defaults]);

  useEffect(() => { store.write("lab-params", params); }, [params]);
  useEffect(() => { store.write("lab-draft-v2", draft); }, [draft]);

  const setFormat = useCallback(async (format: Format) => {
    const [sa, ta, sb, tb] = DEFAULT_PRESETS[format];
    const [a, b] = await Promise.all([loadPreset(sa, ta, format), loadPreset(sb, tb, format)]);
    setDraftState((d) => ({ ...d, format, a, b }));
  }, []);

  useEffect(() => {
    if (meta && (!draft.a || !draft.b)) void setFormat(draft.format);
  }, [meta, draft.a, draft.b, draft.format, setFormat]);

  const toast = useCallback((msg: string) => {
    setToastMsg(msg);
    window.clearTimeout(toastTimer.current);
    toastTimer.current = window.setTimeout(() => setToastMsg(null), 2600);
  }, []);

  const value: LabState = {
    meta, metaError, needsKey, params: effective, defaults, changedParams,
    setParam: (name, v) => setParams((p) => ({ ...p, [name]: v })),
    resetParams: () => setParams({}),
    replaceParams: (p) => setParams(p),
    draft, setDraft: (fn) => setDraftState(fn), setFormat,
    author, setAuthor: (a) => { setAuthorState(a); store.write("lab-author", a); },
    toast,
  };
  return (
    <Ctx.Provider value={value}>
      {children}
      {toastMsg && <div className="toast" role="status">{toastMsg}</div>}
    </Ctx.Provider>
  );
}

export function useLab(): LabState {
  const v = useContext(Ctx);
  if (!v) throw new Error("useLab outside LabProvider");
  return v;
}

export function useRoute(): [string, (r: string) => void] {
  const read = () => window.location.hash.replace(/^#\/?/, "") || "match";
  const [route, setRoute] = useState(read);
  useEffect(() => {
    const on = () => setRoute(read());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return [route, (r) => { window.location.hash = `/${r}`; }];
}
