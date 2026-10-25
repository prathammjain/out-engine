// Typed client for the Out Engine HTTP API (v1). The dashboard only talks to the engine
// through these calls, exactly like the game frontend will.

const BASE = (import.meta.env.VITE_API_URL as string | undefined)?.replace(/\/$/, "") ?? "";

export type Format = "T20" | "ODI";
export type Pitch = "balanced" | "flat" | "green" | "dry";

export interface ParamMeta { name: string; default: number; min: number; max: number; description: string }
export interface Meta {
  engine_version: string; bundle_version: string; bundle_generated_at: string; attribution: string;
  formats: Record<Format, { overs: number; max_overs_per_bowler: number }>;
  pitches: Pitch[]; params: ParamMeta[]; lab_enabled: boolean; lab_auth_required: boolean;
  limits: { max_batch_matches: number };
}
export type CollectionKind = "team_year" | "year" | "world_cup" | "legends" | "all_time";
export interface Snapshot {
  id: string; kind: CollectionKind; source_format: Format | null; name: string; year: number | null;
  teams: string[]; native: boolean;
}
export interface Ratings { overall: number; batting: number; bowling: number | null; manual_adjustment?: number }
export interface PlayerCard {
  id: string; player_id: string; name: string; full_name: string | null; team: string; snapshot_id: string;
  version_label: string; format: Format; source_format: Format; converted: boolean; origin: "cricsheet" | "curated";
  is_peak: boolean; role: string; bowling_type: string | null; is_keeper: boolean; ratings: Ratings;
  sample: { bat_quality: string; bowl_quality: string; bat_balls_weighted: number | null; bowl_balls_weighted: number | null };
}
export interface StatsBlock {
  matches: number; bat_innings?: number; runs: number | null; balls?: number; outs?: number; average: number | null;
  strike_rate: number | null; fours?: number; sixes?: number; fifties?: number; hundreds?: number; high_score?: number | null;
  bowl_balls?: number; runs_conceded?: number; wickets: number | null; economy: number | null; bowl_average: number | null;
  bowl_strike_rate: number | null;
}
export interface PlayerProfile extends PlayerCard {
  skill: { projected_strike_rate: number; projected_average: number | null; projected_economy: number;
           projected_bowl_strike_rate: number | null };
  observed: Record<string, StatsBlock>;
  observed_labels: Record<string, string>;
  sim: { bat_group: string; bowl_group: string; batting_position: number; phase_share: number[]; balls_per_match: number };
  provenance: { method: string; window_start?: string; window_end?: string; half_life_days?: number; source?: string;
                converted_from?: string; conversion?: string; era?: Record<string, number> };
  bowling_type_source: string | null;
  other_versions: { id: string; format: Format; snapshot_id: string; version_label: string; overall: number;
                    converted: boolean; is_peak: boolean }[];
}
export interface Squad { team: string; format: Format; keeper: string | null; xi: PlayerCard[]; squad: string[]; average_overall: number }

export interface TeamSetup { name?: string | null; players: string[]; keeper?: string | null }
export interface MatchSetup {
  format: Format; team_a: TeamSetup; team_b: TeamSetup; pitch: Pitch;
  toss_winner?: "a" | "b" | null; toss_decision?: "bat" | "field" | null;
}
export type Params = Record<string, number>;

export interface Delivery {
  innings: number; over: number; ball: number; seq: number; label: string; bowler: string; batter: string;
  non_striker: string; intent: "defend" | "rotate" | "attack"; outcome: string; runs: number; batter_runs: number;
  extras: { type: string; runs: number } | null;
  wicket: { kind: string; player_out: string; fielder: string | null; text: string } | null;
  free_hit: boolean; score: number; wickets: number; commentary: string;
  debug?: { situation_z: number; intent_probs: Record<string, number>; p_wide: number; p_noball: number;
            settle_band: number; probs: Record<string, number> | null };
}
export interface Innings {
  number: number; batting_team: string; batting_key: "a" | "b"; bowling_team: string; runs: number; wickets: number;
  legal_balls: number; overs: string; run_rate: number; target: number | null;
  extras: { byes: number; legbyes: number; wides: number; noballs: number; total: number };
  fours: number; sixes: number; dots: number;
  batting: { profile_id: string; name: string; runs: number; balls: number; fours: number; sixes: number;
             strike_rate: number | null; how_out: string; not_out: boolean; did_not_bat: boolean }[];
  bowling: { profile_id: string; name: string; overs: string; maidens: number; runs: number; wickets: number;
             economy: number | null; wides: number; noballs: number; dots: number }[];
  fall_of_wickets: { wicket: number; score: number; over: string; name: string }[];
  overs_summary: { over: number; runs: number; wickets: number; bowler: string; score: number; wickets_total: number }[];
  phases: Record<string, { runs: number; balls: number; wickets: number }>;
  deliveries?: Delivery[];
}
export interface MatchResult {
  engine_version: string; bundle_version: string; seed: number; format: Format; pitch: Pitch; conditions: number; params: Params;
  teams: { key: "a" | "b"; name: string; keeper: string | null;
           players: { profile_id: string; name: string; role: string; form: { bat: number; bowl: number } }[] }[];
  toss: { winner: string; winner_key: "a" | "b"; decision: string };
  innings: [Innings, Innings];
  result: { winner: string | null; winner_key: "a" | "b" | null; type: string; margin: number; text: string };
  player_of_match: { name: string; team: string; runs: number; wickets: number } | null;
}
export interface PerformerRow {
  profile_id: string; name: string; team: string; runs_per_match: number; average: number | null;
  strike_rate: number | null; fifty_rate: number; wickets_per_match: number; economy: number | null;
}
export interface BatchResult {
  matches: number; seed: number; elapsed_ms: number; win_rate: Record<string, number>; chasing_win_rate: number;
  toss_winner_win_rate: number; tie_rate: number; first_innings_runs_mean: number; first_innings_runs_sd: number;
  first_innings_runs_p10_p50_p90: number[]; first_innings_wickets_mean: number; first_innings_all_out_rate: number;
  second_innings_runs_mean: number; fours_per_innings: number; sixes_per_innings: number; extras_per_innings: number;
  dot_ball_rate: number; run_rate_by_phase_first_innings: Record<string, number>; dismissal_kinds: Record<string, number>;
  first_innings_runs_histogram: { bin_width: number; start: number; counts: number[] };
  top_batters: PerformerRow[]; top_bowlers: PerformerRow[];
}
export interface CalibrationRow {
  metric: string; simulated: number; historical: number; delta: number; delta_kind: "rel" | "abs"; status: "ok" | "off";
}
export interface CalibrationResult {
  format: Format; matches: number; seed: number; params: Params; historical_years: number[]; historical_matches: number;
  rows: CalibrationRow[]; ok: number; off: number; elapsed_ms: number;
  histograms: { simulated: { bin_width: number; start: number; counts: number[] };
                historical: { bin_width: number; counts: number[] } };
}
export type ExperimentKind = "single" | "batch" | "calibration";
export interface Experiment {
  id: string; created_at: string; title: string; kind: ExperimentKind; author: string | null;
  engine_version: string; bundle_version: string; request: Record<string, unknown>; params: Params;
  summary: Record<string, unknown>; tags: string[];
}
export type NoteKind = "observation" | "challenge" | "idea" | "decision";
export interface Note {
  id: number; created_at: string; updated_at: string; author: string | null; kind: NoteKind; title: string;
  body: string; status: "open" | "resolved"; tags: string[]; experiment_id: string | null;
}

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string,
              public issues: { field: string; message: string }[] = []) {
    super(message);
  }
}

const TOKEN_KEY = "out-engine-lab-token";
export const labToken = {
  get: () => { try { return localStorage.getItem(TOKEN_KEY) ?? ""; } catch { return ""; } },
  set: (v: string) => { try { localStorage.setItem(TOKEN_KEY, v); } catch { /* storage unavailable */ } },
};

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = { "Content-Type": "application/json" };
  const token = labToken.get();
  if (token) headers.Authorization = `Bearer ${token}`;
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, { ...init, headers: { ...headers, ...(init.headers as object) } });
  } catch {
    throw new ApiError(0, "unreachable", "Can't reach the engine. Start it with `uv run out-engine serve`.");
  }
  if (res.status === 204) return undefined as T;
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    const e = body?.error ?? {};
    throw new ApiError(res.status, e.code ?? "error", e.message ?? res.statusText, e.issues ?? []);
  }
  return body as T;
}

const post = <T>(path: string, data: unknown) => request<T>(path, { method: "POST", body: JSON.stringify(data) });

export const api = {
  meta: () => request<Meta>("/v1/meta"),
  snapshots: (format?: Format) => request<Snapshot[]>(`/v1/snapshots${format ? `?format=${format}` : ""}`),
  squads: (snapshot: string, format: Format) => request<Squad[]>(`/v1/snapshots/${snapshot}/squads?format=${format}`),
  players: (q: Record<string, string | number | boolean | undefined>) => {
    const qs = new URLSearchParams(Object.entries(q).filter(([, v]) => v !== undefined && v !== "" && v !== false)
      .map(([k, v]) => [k, String(v)]));
    return request<{ total: number; items: PlayerCard[] }>(`/v1/players?${qs}`);
  },
  player: (id: string) => request<PlayerProfile>(`/v1/players/${encodeURIComponent(id)}`),
  simulate: (match: MatchSetup, params: Params, seed: number | null, debug: boolean) =>
    post<MatchResult>("/v1/matches/simulate", { match, params, seed, include_deliveries: true, debug }),
  batch: (match: MatchSetup, params: Params, n: number, seed: number | null) =>
    post<BatchResult>("/v1/matches/batch", { match, params, n, seed }),
  calibration: (format: Format, params: Params, n: number, seed: number | null) =>
    post<CalibrationResult>("/v1/calibration", { format, params, n, seed }),
  experiments: (kind?: string) => request<Experiment[]>(`/v1/lab/experiments${kind ? `?kind=${kind}` : ""}`),
  saveExperiment: (e: Omit<Experiment, "id" | "created_at" | "engine_version" | "bundle_version">) =>
    post<Experiment>("/v1/lab/experiments", e),
  deleteExperiment: (id: string) => request<void>(`/v1/lab/experiments/${id}`, { method: "DELETE" }),
  notes: (q: Record<string, string | undefined> = {}) => {
    const qs = new URLSearchParams(Object.entries(q).filter(([, v]) => v) as [string, string][]);
    return request<Note[]>(`/v1/lab/notes?${qs}`);
  },
  createNote: (n: Partial<Note>) => post<Note>("/v1/lab/notes", n),
  updateNote: (id: number, n: Partial<Note>) =>
    request<Note>(`/v1/lab/notes/${id}`, { method: "PATCH", body: JSON.stringify(n) }),
  deleteNote: (id: number) => request<void>(`/v1/lab/notes/${id}`, { method: "DELETE" }),
};
