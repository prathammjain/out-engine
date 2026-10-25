"""Engine baselines derived from historical deliveries.

Everything here is computed from the reference population (matches between ICC full
members) unless stated otherwise. The multiplicative model the engine uses is

    P(outcome | ball) ∝ base[over] · settle[band] · batter_ratio · bowler_ratio · ...

so this module produces the context terms (base, era, settle, team factors) and the
pipeline's profile step estimates the player ratios relative to them.
"""

from dataclasses import dataclass

import numpy as np
import pandas as pd

from out_engine.sim.outcomes import BAT_RUNS, N_OUTCOMES, RUN_OUT, SCORING, WICKET
from out_engine.sim.rules import FormatRules

# Years used for the engine's default base distribution ("modern" international cricket).
BASELINE_YEARS = {"T20": (2023, 2026), "ODI": (2019, 2026)}
RUNS_VEC = np.array(BAT_RUNS, dtype=float)


@dataclass
class Baselines:
    base_legal: np.ndarray  # (overs, 9) legal-ball outcome distribution per over
    base_wide: np.ndarray  # (overs,) P(wide) per delivery
    base_noball: np.ndarray  # (overs,) P(no-ball) per delivery
    era: dict[int, np.ndarray]  # year -> (11,) factors for 9 outcomes + wide + no-ball
    settle: np.ndarray  # (bands, 9)
    extras: dict
    resources: dict
    par_wickets: list[float]
    wicket_value: float
    historical: dict
    dismissal_mix: dict | None = None


def _legal(df: pd.DataFrame) -> pd.DataFrame:
    return df[df["outcome"] >= 0]


def _onehot(outcomes: np.ndarray) -> np.ndarray:
    m = np.zeros((len(outcomes), N_OUTCOMES))
    m[np.arange(len(outcomes)), outcomes] = 1.0
    return m


def base_tables(df: pd.DataFrame, rules: FormatRules) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    lo, hi = BASELINE_YEARS[rules.name]
    # First innings of full-length matches: "neutral" batting. Chase acceleration comes from the
    # engine's chase-pressure intent model instead of being baked into the per-over base.
    ref = df[df["reference"] & df["year"].between(lo, hi) & df["full_length"] & (df["innings_number"] == 1)]
    legal = _legal(ref)
    counts = np.zeros((rules.overs, N_OUTCOMES))
    np.add.at(counts, (legal["over_number"].to_numpy(), legal["outcome"].to_numpy()), 1.0)
    counts += 0.5  # tiny smoothing so no outcome is impossible in any over
    base_legal = counts / counts.sum(axis=1, keepdims=True)
    per_over = ref.groupby("over_number").agg(wide=("is_wide", "mean"), noball=("is_noball", "mean"))
    per_over = per_over.reindex(range(rules.overs)).ffill()
    return base_legal, per_over["wide"].to_numpy(), per_over["noball"].to_numpy()


def expected_legal(
    df: pd.DataFrame, base: np.ndarray, era: dict[int, np.ndarray] | None = None, settle: np.ndarray | None = None
) -> np.ndarray:
    """Expected outcome distribution for each legal ball in df (rows already filtered)."""
    q = base[df["over_number"].to_numpy()].copy()
    if era is not None:
        q *= np.stack([era[y][:N_OUTCOMES] for y in df["year"].to_numpy()])
    if settle is not None:
        q *= settle[df["settle_band"].to_numpy()]
    return q / q.sum(axis=1, keepdims=True)


def era_factors(
    df: pd.DataFrame,
    base_legal: np.ndarray,
    base_wide: np.ndarray,
    base_noball: np.ndarray,
    settle: np.ndarray,
    pseudo_balls: float = 3000.0,
) -> dict[int, np.ndarray]:
    """Per-year outcome rate relative to the baseline, from reference matches (shrunk to 1)."""
    ref = df[df["reference"]]
    out: dict[int, np.ndarray] = {}
    legal = _legal(ref)
    exp = expected_legal(legal, base_legal, settle=settle)
    obs = _onehot(legal["outcome"].to_numpy())
    years = legal["year"].to_numpy()
    for y in sorted(df["year"].unique()):
        mask = years == y
        o, e = obs[mask].sum(axis=0), exp[mask].sum(axis=0)
        k = pseudo_balls * (e / max(mask.sum(), 1)) if mask.any() else np.ones(N_OUTCOMES)
        f = (o + k) / (e + k)
        allr = ref[ref["year"] == y]
        ew = base_wide[allr["over_number"].to_numpy()].sum()
        en = base_noball[allr["over_number"].to_numpy()].sum()
        kw = pseudo_balls * base_wide.mean()
        kn = pseudo_balls * base_noball.mean()
        wide = (allr["is_wide"].sum() + kw) / (ew + kw)
        noball = (allr["is_noball"].sum() + kn) / (en + kn)
        out[int(y)] = np.concatenate([f, [wide, noball]])
    # Years without reference matches (should not happen for supported formats) use 1.0.
    return out


def joint_base_and_settle(df: pd.DataFrame, rules: FormatRules, iterations: int = 20) -> tuple[np.ndarray, np.ndarray]:
    """Fit the over effect and the batter balls-faced effect jointly (baseline window, reference).

    P(outcome | over, band) ∝ base[over] · settle[band]. Fitting them together matters: in the
    first over nearly every batter is new, so a per-over base already contains "new batter"
    behaviour, and applying a separately estimated settle factor on top would double count it.
    Settle factors are estimated on balls where the batter came in at seven or above (so the
    effect is not confused with tail-enders being weaker) and normalized so the ball-weighted
    average factor is 1 for every outcome.
    """
    lo, hi = BASELINE_YEARS[rules.name]
    first = df["innings_number"] == 1
    ref = _legal(df[df["reference"] & df["year"].between(lo, hi) & df["full_length"] & first])
    overs = ref["over_number"].to_numpy()
    bands = ref["settle_band"].to_numpy()
    obs = _onehot(ref["outcome"].to_numpy())
    top7 = (ref["wickets_before"] <= 6).to_numpy()
    n_bands = len(rules.settle_bands)
    base = np.ones((rules.overs, N_OUTCOMES)) / N_OUTCOMES
    settle = np.ones((n_bands, N_OUTCOMES))
    obs_over = np.zeros((rules.overs, N_OUTCOMES))
    np.add.at(obs_over, overs, obs)
    obs_band = np.zeros((n_bands, N_OUTCOMES))
    np.add.at(obs_band, bands[top7], obs[top7])
    weights = np.bincount(bands[top7], minlength=n_bands).astype(float)
    for _ in range(iterations):
        pred = base[overs] * settle[bands]
        pred /= pred.sum(axis=1, keepdims=True)
        exp_band = np.zeros((n_bands, N_OUTCOMES))
        np.add.at(exp_band, bands[top7], pred[top7])
        settle *= (obs_band + 20) / (exp_band + 20)
        settle /= (settle * weights[:, None]).sum(axis=0) / weights.sum()
        pred = base[overs] * settle[bands]
        pred /= pred.sum(axis=1, keepdims=True)
        exp_over = np.zeros((rules.overs, N_OUTCOMES))
        np.add.at(exp_over, overs, pred)
        base *= (obs_over + 0.5) / (exp_over + 0.5)
        base /= base.sum(axis=1, keepdims=True)
    return base, settle


def _solve_team_effects(
    bi: np.ndarray, wi: np.ndarray, obs: np.ndarray, exp: np.ndarray, is_ref: np.ndarray, ridge: float
) -> tuple[np.ndarray, np.ndarray]:
    """Weighted ridge regression  log(obs/exp) ≈ α[batting team] + β[bowling team].

    Solved directly (not iteratively) so weakly connected groups of teams, e.g. associates
    who rarely meet full members, still get a properly identified level. Non-reference teams
    are shrunk toward a shared, estimated associate mean instead of toward the reference level.
    """
    n = len(is_ref)
    size = 2 * n + 2  # α, β, associate mean for α, associate mean for β
    a = np.zeros((size, size))
    rhs = np.zeros(size)
    y = np.log((obs + 0.5) / (exp + 0.5))
    w = exp
    np.add.at(a, (bi, bi), w)
    np.add.at(a, (n + wi, n + wi), w)
    np.add.at(a, (bi, n + wi), w)
    np.add.at(a, (n + wi, bi), w)
    np.add.at(rhs, bi, w * y)
    np.add.at(rhs, n + wi, w * y)
    for side, mu in ((0, 2 * n), (n, 2 * n + 1)):
        for t in range(n):
            k = side + t
            a[k, k] += ridge
            if not is_ref[t]:
                a[k, mu] -= ridge
                a[mu, k] -= ridge
                a[mu, mu] += ridge
    a[2 * n, 2 * n] += 1e-6
    a[2 * n + 1, 2 * n + 1] += 1e-6
    x = np.linalg.solve(a, rhs)
    alpha, beta = x[:n], x[n : 2 * n]
    exp_bat = np.bincount(bi, w, n)
    exp_bowl = np.bincount(wi, w, n)
    if is_ref.any():
        alpha = alpha - np.average(alpha[is_ref], weights=exp_bat[is_ref] + 1e-9)
        beta = beta - np.average(beta[is_ref], weights=exp_bowl[is_ref] + 1e-9)
    return np.exp(alpha), np.exp(beta)


def team_factors(
    df: pd.DataFrame, exp: np.ndarray, pseudo_balls: float = 300.0
) -> dict[tuple[str, int], tuple[float, float, float, float]]:
    """Opposition strength per (team, year): (bat_runs, bat_wkts, bowl_runs, bowl_wkts).

    Fits observed ≈ expected · batting_factor(batting team) · bowling_factor(bowling team)
    separately for runs and bowler-credited wickets, on a two-year window (previous year at
    half weight). Reference teams average exactly 1.
    """
    from out_engine.pipeline.frames import REFERENCE_TEAMS

    legal_mask = (df["outcome"] >= 0).to_numpy()
    d = df.loc[legal_mask, ["year", "batting_team", "bowling_team", "outcome"]].copy()
    d["batting_team"] = d["batting_team"].astype(str)
    d["bowling_team"] = d["bowling_team"].astype(str)
    oc = d["outcome"].to_numpy()
    d["r"] = np.where(np.isin(oc, SCORING), RUNS_VEC[oc], 0.0)
    d["er"] = exp @ np.where(np.isin(np.arange(N_OUTCOMES), SCORING), RUNS_VEC, 0.0)
    d["w"] = (oc == WICKET).astype(float)
    d["ew"] = exp[:, WICKET]
    out: dict[tuple[str, int], tuple[float, float, float, float]] = {}
    for y in sorted(d["year"].unique()):
        win = d[d["year"].between(y - 1, y)].copy()
        wt = np.where(win["year"].to_numpy() == y, 1.0, 0.5)
        for col in ("r", "er", "w", "ew"):
            win[col] = win[col].to_numpy() * wt
        g = win.groupby(["batting_team", "bowling_team"], observed=True)[["r", "er", "w", "ew"]].sum().reset_index()
        teams = sorted(set(g["batting_team"]) | set(g["bowling_team"]))
        idx = {t: i for i, t in enumerate(teams)}
        bi = g["batting_team"].map(idx).to_numpy()
        wi = g["bowling_team"].map(idx).to_numpy()
        is_ref = np.array([t in REFERENCE_TEAMS for t in teams])
        per_ball = len(win) or 1
        factors = {}
        for obs_col, exp_col in (("r", "er"), ("w", "ew")):
            ex = g[exp_col].to_numpy()
            ridge = pseudo_balls * ex.sum() / per_ball
            factors[obs_col] = _solve_team_effects(bi, wi, g[obs_col].to_numpy(), ex, is_ref, ridge)
        for t, i in idx.items():
            out[(t, int(y))] = (
                float(factors["r"][0][i]),
                float(factors["w"][0][i]),
                float(factors["r"][1][i]),
                float(factors["w"][1][i]),
            )
    return out


def _first_innings_complete(df: pd.DataFrame, rules: FormatRules) -> pd.DataFrame:
    """Reference first innings from full-length matches with a result (no D/L)."""
    lo, hi = BASELINE_YEARS[rules.name]
    m = (
        df["reference"]
        & df["year"].between(lo, hi)
        & (df["innings_number"] == 1)
        & (df["scheduled_overs"] == rules.overs)
        & df["win_method"].isna()
        & df["result"].isin(["win", "tie"])
    )
    return df[m]


def resource_model(df: pd.DataFrame, rules: FormatRules) -> tuple[dict, list[float], float]:
    """Expected runs still to come from (balls left, wickets lost): R = Z(w)·(1 − e^(−b(w)·u)).

    Returns the fitted parameters, the average wickets lost at the start of each over,
    and the average run value of a wicket (used to weigh dismissals against runs in ratings).
    """
    first = _first_innings_complete(df, rules)
    totals = first.groupby("innings_id")["runs_total"].sum()
    legal = first[first["is_legal"]].copy()
    total_balls = rules.overs * rules.balls_per_over
    legal["u"] = (total_balls - legal["legal_before"]).clip(lower=1)
    legal["remaining"] = legal["innings_id"].map(totals).to_numpy() - legal["runs_before"].to_numpy()
    cells = legal.groupby(["wickets_before", "u"])["remaining"].agg(["mean", "count"]).reset_index()
    z_par: list[float] = []
    b_par: list[float] = []
    grid = np.linspace(0.002, 0.08, 400)
    for w in range(10):
        c = cells[(cells["wickets_before"] == w) & (cells["count"] >= 5)]
        if len(c) < 3:
            z_par.append(z_par[-1] * 0.6 if z_par else 50.0)
            b_par.append(b_par[-1] if b_par else 0.03)
            continue
        u, mval, cnt = c["u"].to_numpy(float), c["mean"].to_numpy(float), c["count"].to_numpy(float)
        best = (np.inf, 0.0, 0.0)
        for bb in grid:
            f = 1 - np.exp(-bb * u)
            z = (cnt * mval * f).sum() / (cnt * f * f).sum()
            err = (cnt * (mval - z * f) ** 2).sum()
            if err < best[0]:
                best = (err, z, bb)
        z_par.append(float(best[1]))
        b_par.append(float(best[2]))
    # Enforce: more wickets lost never means more expected runs.
    for w in range(1, 10):
        if z_par[w] * (1 - np.exp(-b_par[w] * 60)) > z_par[w - 1] * (1 - np.exp(-b_par[w - 1] * 60)):
            z_par[w], b_par[w] = z_par[w - 1] * 0.95, b_par[w - 1]
    resources = {"Z": [round(z, 3) for z in z_par], "b": [round(b, 5) for b in b_par]}

    def r(u: np.ndarray, w: np.ndarray) -> np.ndarray:
        zz = np.array(z_par + [0.0])[w]
        bb = np.array(b_par + [b_par[-1]])[w]
        return zz * (1 - np.exp(-bb * u))

    u = legal["u"].to_numpy(float)
    w = legal["wickets_before"].clip(upper=9).to_numpy()
    wicket_value = float(np.mean(r(u, w) - r(u, np.minimum(w + 1, 10))))
    starts = first[first["is_legal"] & (first["legal_before"] % rules.balls_per_over == 0)]
    par = starts.groupby("over_number")["wickets_before"].mean().reindex(range(rules.overs)).ffill()
    return resources, [round(float(x), 3) for x in par], round(wicket_value, 3)


def extras_distributions(df: pd.DataFrame, rules: FormatRules) -> dict:
    lo, hi = BASELINE_YEARS[rules.name]
    ref = df[df["reference"] & df["year"].between(lo, hi)]

    def dist(series: pd.Series, allowed: list[int]) -> dict[str, float]:
        s = series[series.isin(allowed)]
        vc = s.value_counts(normalize=True)
        return {str(k): round(float(vc.get(k, 0.0)), 4) for k in allowed}

    wides = ref[ref["is_wide"]]
    noballs = ref[ref["is_noball"]]
    byes = ref[ref["outcome"] == 8]
    run_outs = ref[ref["outcome"] == RUN_OUT]
    striker_out = (run_outs["player_out_id"].astype(str) == run_outs["batter_id"].astype(str)).mean()
    return {
        "wide_extra_runs": dist(wides["extras_wides"] - 1, [0, 1, 2, 3, 4]),
        "noball_bat_runs": dist(noballs["runs_batter"], [0, 1, 2, 3, 4, 6]),
        "bye_runs": dist(byes["extras_byes"] + byes["extras_legbyes"], [1, 2, 3, 4]),
        "legbye_share": round(float((byes["extras_legbyes"] > 0).mean()), 4),
        "run_out_runs": dist(run_outs["runs_batter"] + run_outs["extras_byes"] + run_outs["extras_legbyes"], [0, 1, 2]),
        "run_out_striker_share": round(float(striker_out), 4),
    }


def historical_targets(df: pd.DataFrame, rules: FormatRules) -> dict:
    """Aggregate match statistics the simulator is calibrated against (reference, modern era)."""
    lo, hi = BASELINE_YEARS[rules.name]
    base = df[
        df["reference"]
        & df["year"].between(lo, hi)
        & (df["scheduled_overs"] == rules.overs)
        & df["win_method"].isna()
        & df["result"].isin(["win", "tie"])
    ]
    inn = base.groupby("innings_id").agg(
        match_id=("match_id", "first"),
        number=("innings_number", "first"),
        batting_team=("batting_team", "first"),
        winner=("winner", "first"),
        runs=("runs_total", "sum"),
        wickets=("is_wicket", "sum"),
        fours=("outcome", lambda s: int((s == 4).sum())),
        sixes=("outcome", lambda s: int((s == 5).sum())),
        legal=("is_legal", "sum"),
        extras=("runs_extras", "sum"),
    )
    first = inn[inn["number"] == 1]
    second = inn[inn["number"] == 2]
    legal = base[base["is_legal"]]
    # Phase run rates count every run (extras included) per legal ball, as the engine reports them.
    fi = base[base["innings_number"] == 1]
    fl = legal[legal["innings_number"] == 1]
    runs_by_phase = fi.groupby(fi["over_number"].map(rules.phase))["runs_total"].sum()
    balls_by_phase = fl.groupby(fl["over_number"].map(rules.phase)).size()
    phase_rr = (runs_by_phase / balls_by_phase * 6).round(3).to_dict()
    chase_wins = (second["batting_team"].astype(str) == second["winner"].astype(str)).mean()
    kinds = base[base["bowler_credited"]]["wicket_kind"].astype(str).value_counts(normalize=True).round(4)
    hist, edges = np.histogram(first["runs"], bins=np.arange(0, 451, 10))
    return {
        "years": [lo, hi],
        "matches": int(first["match_id"].nunique()),
        "first_innings_runs_mean": round(float(first["runs"].mean()), 2),
        "first_innings_runs_sd": round(float(first["runs"].std()), 2),
        "first_innings_runs_p10_p50_p90": [float(x) for x in first["runs"].quantile([0.1, 0.5, 0.9])],
        "first_innings_wickets_mean": round(float(first["wickets"].mean()), 2),
        "first_innings_all_out_rate": round(float((first["wickets"] >= 10).mean()), 3),
        "second_innings_runs_mean": round(float(second["runs"].mean()), 2),
        "chasing_win_rate": round(float(chase_wins), 3),
        "fours_per_innings": round(float(first["fours"].mean()), 2),
        "sixes_per_innings": round(float(first["sixes"].mean()), 2),
        "extras_per_innings": round(float(first["extras"].mean()), 2),
        "dot_ball_rate": round(float((legal["runs_total"] == 0).mean()), 4),
        "boundary_ball_rate": round(float(legal["outcome"].isin([4, 5]).mean()), 4),
        "run_rate_by_phase_first_innings": phase_rr,
        "dismissal_kinds": kinds.to_dict(),
        "first_innings_runs_histogram": {"bin_width": 10, "counts": hist.tolist()},
    }


def era_aggregates(df: pd.DataFrame) -> dict[int, dict[str, float]]:
    """Per-year scoring context in reference matches, in scorecard terms.

    Used to put career aggregates of players outside the ball-by-ball data (legends) on the
    same footing as everyone else: a strike rate of 90 means more in 1985 than in 2025.
    """
    ref = df[df["reference"]]
    out: dict[int, dict[str, float]] = {}
    for year, g in ref.groupby("year"):
        faced = int((~g["is_wide"]).sum())
        dismissals = int(g["is_wicket"].sum())
        legal = int(g["is_legal"].sum())
        bowler_wkts = int(g["bowler_credited"].sum())
        conceded = int((g["runs_batter"] + g["extras_wides"] + g["extras_noballs"]).sum())
        if not faced or not dismissals or not bowler_wkts:
            continue
        out[int(year)] = {
            "bat_strike_rate": round(100 * g["runs_batter"].sum() / faced, 2),
            "bat_average": round(g["runs_batter"].sum() / dismissals, 2),
            "bowl_economy": round(6 * conceded / legal, 3),
            "bowl_strike_rate": round(legal / bowler_wkts, 2),
            "balls": legal,
        }
    return out
