"""Native player versions from ball-by-ball data: one per player per active calendar year.

A *version* is a player as they were in one year of one format (e.g. "Virat Kohli, T20Is 2016").
It is computed from their internationals of that format in the 24 months up to the end of
that year, weighted toward recent matches (half-life one year). A player gets a version for a
year when they were active enough that year (see VERSION_RULES) or played a World Cup that year.
World Cup editions are kept as collections of ready-made squads that point at these versions.

Outcome ratios are relative to what an average player would produce in the same
situation: same over, same era, same balls-faced band and same opposition strength.
Shrinkage is two-level ("class + form"): the player's long-run record up to the tournament is
shrunk toward the average for their team tier and batting slot / bowling role, and the recent
window is then shrunk toward that long-run estimate. Prior strengths are empirical-Bayes
estimates from whole careers.

This module produces format-neutral intermediate records ("versions"). Ratings, format
conversion, legends and squads are added in pipeline/bundle.py.
"""

from collections import Counter

import numpy as np
import pandas as pd
from sqlalchemy import text
from sqlalchemy.orm import Session

from out_engine.pipeline import baselines as B
from out_engine.pipeline.frames import REFERENCE_TEAMS, load_deliveries
from out_engine.sim.outcomes import N_OUTCOMES, SKILL_OUTCOMES, WICKET
from out_engine.sim.rules import FORMATS, FormatRules

PROFILE_METHOD = "profile-v1"
WINDOW_DAYS = 730
HALF_LIFE_DAYS = 365
# Long-run ("class") estimate: all matches up to the snapshot, with a longer half-life.
CAREER_HALF_LIFE_DAYS = 1095
# How strongly a year's form is pulled toward the player's long-run level, relative to the
# between-player prior strength. Below 1 because the long-run level is already player-specific;
# lower values make each year version more distinct (a big year looks like a big year).
FORM_STRENGTH = 0.5
WC_EVENTS = {
    "T20": ("ICC World Twenty20", "World T20", "ICC Men's T20 World Cup"),
    "ODI": ("ICC World Cup", "World Cup", "ICC Cricket World Cup", "ICC Men's Cricket World Cup"),
}
SNAPSHOT_NAMES = {"T20": "T20 World Cup", "ODI": "ODI World Cup"}
# Pseudo-balls used for shrinkage toward group priors.
PSEUDO = {
    "T20": {"extras": 400, "matchup": 100, "phase": 60},
    "ODI": {"extras": 600, "matchup": 200, "phase": 120},
}
FRONTLINE_BALLS_PER_MATCH = {"T20": 12, "ODI": 30}
# Opposition-quality weighting (designer choice): balls against much weaker opposition count
# for less, because the strength correction for them is an extrapolation. Strength 1.0 is an
# average full member; weight ramps from MIN at strength <= LOW up to 1 at strength >= HIGH.
OPP_WEIGHT_LOW, OPP_WEIGHT_HIGH, OPP_WEIGHT_MIN = 0.55, 0.9, 0.15
# Designer assumption (not data-derived): players who never bowl in the window are assumed
# worse than an average part-timer. Applied to the part-time prior for the simulator only.
NON_BOWLER_PENALTY = {"scoring": 1.15, "wicket": 0.7}
SKILL_MASK = np.isin(np.arange(N_OUTCOMES), SKILL_OUTCOMES)


# ----------------------------------------------------------------------------- loading


def _load_events(session: Session, fmt: str) -> pd.DataFrame:
    sql = text("""
        SELECT m.id AS match_id, m.start_date, m.event_name, m.event_stage
        FROM matches m WHERE m.match_type = :mt AND m.gender = 'male' AND m.event_name = ANY(:events)
    """)
    df = pd.read_sql(sql, session.connection(), params={"mt": fmt, "events": list(WC_EVENTS[fmt])})
    df["start_date"] = pd.to_datetime(df["start_date"])
    return df


def _load_pms(session: Session, fmt: str) -> pd.DataFrame:
    sql = text("""
        SELECT pms.match_id, m.start_date, pms.player_id, t.name AS team, pms.batting_position,
               pms.runs, pms.balls_faced, pms.fours, pms.sixes, pms.dismissed,
               pms.balls_bowled, pms.runs_conceded, pms.wickets
        FROM player_match_stats pms
        JOIN matches m ON m.id = pms.match_id
        JOIN teams t ON t.id = pms.team_id
        WHERE m.match_type = :mt AND m.gender = 'male'
    """)
    df = pd.read_sql(sql, session.connection(), params={"mt": fmt})
    df["start_date"] = pd.to_datetime(df["start_date"])
    return df


def _keeper_counts(session: Session) -> Counter:
    counts: Counter = Counter()
    for (fielders,) in session.execute(text("SELECT fielders FROM wickets WHERE kind = 'stumped'")):
        for f in fielders or []:
            if f.get("id") and not f.get("substitute"):
                counts[f["id"]] += 1
    return counts


def _player_names(session: Session) -> dict[str, str]:
    return dict(session.execute(text("SELECT id, name FROM players")).all())


# ----------------------------------------------------------------------------- helpers


def _group_sum(codes: np.ndarray, values: np.ndarray, n: int) -> np.ndarray:
    if values.ndim == 1:
        return np.bincount(codes, values, minlength=n)
    return np.stack([np.bincount(codes, values[:, j], minlength=n) for j in range(values.shape[1])], axis=1)


def _normalize(v: np.ndarray) -> np.ndarray:
    return v / v.sum(axis=-1, keepdims=True)


def _batting_group(avg_pos: float) -> str:
    if avg_pos <= 3:
        return "top"
    if avg_pos <= 5.5:
        return "middle"
    if avg_pos <= 7.5:
        return "lower"
    return "tail"


def _stats_block(rows: pd.DataFrame) -> dict:
    bat = rows[(rows["balls_faced"] > 0) | rows["dismissed"]]
    runs, balls, outs = int(bat["runs"].sum()), int(bat["balls_faced"].sum()), int(bat["dismissed"].sum())
    bowl_balls, conceded, wkts = (
        int(rows["balls_bowled"].sum()),
        int(rows["runs_conceded"].sum()),
        int(rows["wickets"].sum()),
    )
    return {
        "matches": int(rows["match_id"].nunique()),
        "bat_innings": int(len(bat)),
        "runs": runs,
        "balls": balls,
        "outs": outs,
        "average": round(runs / outs, 2) if outs else None,
        "strike_rate": round(100 * runs / balls, 2) if balls else None,
        "fours": int(bat["fours"].sum()),
        "sixes": int(bat["sixes"].sum()),
        "fifties": int(((bat["runs"] >= 50) & (bat["runs"] < 100)).sum()),
        "hundreds": int((bat["runs"] >= 100).sum()),
        "high_score": int(bat["runs"].max()) if len(bat) else None,
        "bowl_balls": bowl_balls,
        "runs_conceded": conceded,
        "wickets": wkts,
        "economy": round(6 * conceded / bowl_balls, 2) if bowl_balls else None,
        "bowl_average": round(conceded / wkts, 2) if wkts else None,
        "bowl_strike_rate": round(bowl_balls / wkts, 2) if wkts else None,
    }


def _r(v: np.ndarray, nd: int = 4) -> list[float]:
    return [round(float(x), nd) for x in v]


# ----------------------------------------------------------------------------- snapshots


FORMAT_LABEL = {"T20": "T20Is", "ODI": "ODIs"}
# Minimum matches in a calendar year for a version. Associates qualify only for teams that have
# played a World Cup of the format; anyone who played a World Cup that year always qualifies.
VERSION_RULES = {"full_min_matches": 3, "associate_min_matches": 5}


def _world_cups(events: pd.DataFrame, fmt: str) -> list[dict]:
    out = []
    for year, g in events.groupby(events["start_date"].dt.year):
        out.append(
            {
                "id": f"{fmt.lower()}wc-{year}",
                "kind": "world_cup",
                "source_format": fmt,
                "name": f"{SNAPSHOT_NAMES[fmt]} {year}",
                "year": int(year),
                "version_id": f"{fmt.lower()}-{year}",
                "start": g["start_date"].min().date().isoformat(),
                "end": g["start_date"].max().date().isoformat(),
                "matches_in_data": int(len(g)),
                "match_ids": sorted(int(x) for x in g["match_id"]),
            }
        )
    return out


def _squad_spec(collection_id: str, rows: pd.DataFrame) -> list[dict]:
    """Per team: members with appearances and average batting position (for preset XIs)."""
    specs = []
    for team, g in rows.groupby("team"):
        agg = g.groupby("player_id").agg(apps=("match_id", "nunique"), pos=("batting_position", "mean"))
        specs.append(
            {
                "collection_id": collection_id,
                "team": team,
                "members": [
                    {"person": pid, "apps": int(r.apps), "pos": None if pd.isna(r.pos) else float(r.pos)}
                    for pid, r in agg.iterrows()
                ],
            }
        )
    return specs


# ----------------------------------------------------------------------------- shrinkage


def _career_shrinkage_strength(
    fmt: str,
    pms: pd.DataFrame,
    all_ids: pd.Index,
    bat_code: np.ndarray,
    bowl_code: np.ndarray,
    obs: np.ndarray,
    exp_bat: np.ndarray,
    exp_bowl: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Empirical-Bayes prior strength per outcome (in expected-count units), from careers.

    For each outcome, the between-player variance τ² of the true ratio (relative to the
    player's group prior) is estimated by method of moments over whole careers, where
    samples are large. A Gamma prior with mean P and variance τ² has strength 1/τ², which
    is then used to shrink the (smaller, recency-weighted) snapshot windows.
    """
    n = len(all_ids)
    career = (
        pms.groupby("player_id")
        .agg(
            pos=("batting_position", "mean"),
            matches=("match_id", "nunique"),
            balls_bowled=("balls_bowled", "sum"),
            team=("team", lambda t: t.mode().iat[0]),
        )
        .reindex(all_ids)
    )
    tier = np.where(career["team"].isin(REFERENCE_TEAMS), "full", "associate")
    bat_group = np.array([_batting_group(x) if x == x else "tail" for x in career["pos"]])
    bpm = (career["balls_bowled"] / career["matches"]).fillna(0).to_numpy()
    bowl_group = np.where(bpm >= FRONTLINE_BALLS_PER_MATCH[fmt], "frontline", "part")
    strengths = []
    for code, exp, groups in (
        (bat_code, exp_bat, np.char.add(tier, bat_group)),
        (bowl_code, exp_bowl, np.char.add(tier, bowl_group)),
    ):
        o = _group_sum(code, obs, n)
        e = _group_sum(code, exp, n)
        prior = np.ones_like(o)
        for g in np.unique(groups):
            m = groups == g
            prior[m] = (o[m].sum(axis=0) + 1) / (e[m].sum(axis=0) + 1)
        strength = np.full(N_OUTCOMES, 400.0)
        for j in SKILL_OUTCOMES:
            sel = e[:, j] >= 10  # at least ten expected events of this kind
            if sel.sum() < 30:
                continue
            r = o[sel, j] / e[sel, j] / prior[sel, j]
            w = e[sel, j]
            mean = np.average(r, weights=w)
            total = np.average((r - mean) ** 2, weights=w)
            sampling = np.average(r / e[sel, j], weights=w)
            tau2 = max(total - sampling, 1e-4)
            strength[j] = float(np.clip(1.0 / tau2, 3.0, 400.0))
        strengths.append(strength)
    return strengths[0], strengths[1]


# ----------------------------------------------------------------------------- per format


def build_format(session: Session, fmt: str, bowler_types: dict[str, dict], keepers: Counter) -> dict:
    rules: FormatRules = FORMATS[fmt]
    pseudo = PSEUDO[fmt]
    print(f"[{fmt}] loading deliveries…", flush=True)
    df = load_deliveries(session, fmt)
    pms = _load_pms(session, fmt)
    events = _load_events(session, fmt)
    world_cups = _world_cups(events, fmt)
    pms["year"] = pms["start_date"].dt.year
    wc_match_ids = {mid for wc in world_cups for mid in wc["match_ids"]}
    wc_teams = set(pms.loc[pms["match_id"].isin(wc_match_ids), "team"])
    last_date = pms["start_date"].max()

    print(f"[{fmt}] baselines…", flush=True)
    _, bw, bn = B.base_tables(df, rules)
    bl, settle = B.joint_base_and_settle(df, rules)
    era = B.era_factors(df, bl, bw, bn, settle)
    legal = df[df["outcome"] >= 0].reset_index(drop=True)
    q0 = B.expected_legal(legal, bl, era, settle)
    tf = B.team_factors(df, q0)
    resources, par_wickets, wicket_value = B.resource_model(df, rules)

    # Team-factor-adjusted expectations, from each side's point of view.
    years = legal["year"].to_numpy()
    bowl_side = np.array(
        [tf.get((t, y), (1, 1, 1, 1)) for t, y in zip(legal["bowling_team"].astype(str), years, strict=True)]
    )
    bat_side = np.array(
        [tf.get((t, y), (1, 1, 1, 1)) for t, y in zip(legal["batting_team"].astype(str), years, strict=True)]
    )
    scoring = np.isin(np.arange(N_OUTCOMES), (1, 2, 3, 4, 5)).astype(float)
    wicket = (np.arange(N_OUTCOMES) == WICKET).astype(float)
    other = 1 - scoring - wicket

    def adjust(runs_f: np.ndarray, wkt_f: np.ndarray) -> np.ndarray:
        mult = other + scoring * runs_f[:, None] + wicket * wkt_f[:, None]
        return _normalize(q0 * mult)

    exp_bat = adjust(bowl_side[:, 2], bowl_side[:, 3])  # batter faces bowling team's attack
    exp_bowl = adjust(bat_side[:, 0], bat_side[:, 1])  # bowler faces batting team's line-up

    def opp_weight(strength: np.ndarray) -> np.ndarray:
        ramp = (strength - OPP_WEIGHT_LOW) / (OPP_WEIGHT_HIGH - OPP_WEIGHT_LOW)
        return np.clip(ramp, OPP_WEIGHT_MIN, 1.0)

    # Batter's opposition = bowling attack; bowler's opposition = batting line-up.
    bat_opp_w = opp_weight(np.sqrt(bowl_side[:, 3] / bowl_side[:, 2]))
    bowl_opp_w = opp_weight(np.sqrt(bat_side[:, 0] / bat_side[:, 1]))
    obs = np.zeros_like(q0)
    obs[np.arange(len(legal)), legal["outcome"].to_numpy()] = 1.0

    # Unified player index.
    all_ids = pd.Index(
        sorted(set(legal["batter_id"].astype(str)) | set(legal["bowler_id"].astype(str)) | set(pms["player_id"]))
    )
    n_players = len(all_ids)
    bat_code = all_ids.get_indexer(legal["batter_id"].astype(str))
    bowl_code = all_ids.get_indexer(legal["bowler_id"].astype(str))
    spin_ball = np.array([bowler_types.get(b, {}).get("type") == "spin" for b in legal["bowler_id"].astype(str)])
    phase = np.select(
        [legal["over_number"] < rules.powerplay_overs, legal["over_number"] >= rules.death_start], [0, 2], 1
    )
    dates = legal["start_date"].to_numpy()

    # Extras (all deliveries, bowler perspective).
    allb = df.reset_index(drop=True)
    allb_code = all_ids.get_indexer(allb["bowler_id"].astype(str))
    era_w = np.array([era[y][N_OUTCOMES] for y in allb["year"].to_numpy()])
    era_n = np.array([era[y][N_OUTCOMES + 1] for y in allb["year"].to_numpy()])
    exp_wide = bw[allb["over_number"].to_numpy()] * era_w
    exp_nb = bn[allb["over_number"].to_numpy()] * era_n
    allb_dates = allb["start_date"].to_numpy()

    raw_profiles = []
    collections: list[dict] = []
    squad_specs: list[dict] = []
    for year in sorted(pms["year"].unique()):
        year = int(year)
        end = min(pd.Timestamp(f"{year}-12-31"), last_date)
        start = end - pd.Timedelta(days=WINDOW_DAYS)
        version_id = f"{fmt.lower()}-{year}"
        year_rows = pms[pms["year"] == year]
        wc_here = [wc for wc in world_cups if wc["year"] == year]
        wc_rows = pms[pms["match_id"].isin({m for wc in wc_here for m in wc["match_ids"]})]
        counts = year_rows.groupby("player_id").agg(n=("match_id", "nunique"), team=("team", lambda t: t.mode().iat[0]))
        full = counts["team"].isin(REFERENCE_TEAMS)
        eligible = counts[
            (full & (counts["n"] >= VERSION_RULES["full_min_matches"]))
            | (counts["team"].isin(wc_teams) & (counts["n"] >= VERSION_RULES["associate_min_matches"]))
            | counts.index.isin(set(wc_rows["player_id"]))
        ]
        if eligible.empty:
            continue
        m = (dates >= start.to_datetime64()) & (dates <= end.to_datetime64())
        age = (end.to_datetime64() - dates[m]).astype("timedelta64[D]").astype(float)
        w = 0.5 ** (age / HALF_LIFE_DAYS)
        bc, wc_ = bat_code[m], bowl_code[m]
        wb, ww = w * bat_opp_w[m], w * bowl_opp_w[m]
        agg = {
            "bat_n": _group_sum(bc, wb, n_players),
            "bat_o": _group_sum(bc, obs[m] * wb[:, None], n_players),
            "bat_e": _group_sum(bc, exp_bat[m] * wb[:, None], n_players),
            "bowl_n": _group_sum(wc_, ww, n_players),
            "bowl_o": _group_sum(wc_, obs[m] * ww[:, None], n_players),
            "bowl_e": _group_sum(wc_, exp_bowl[m] * ww[:, None], n_players),
            "phase": np.stack([_group_sum(wc_, w * (phase[m] == p), n_players) for p in range(3)], axis=1),
        }
        # Long-run aggregates (everything up to the end of the year).
        lm = dates <= end.to_datetime64()
        lw = 0.5 ** ((end.to_datetime64() - dates[lm]).astype("timedelta64[D]").astype(float) / CAREER_HALF_LIFE_DAYS)
        lwb, lww = lw * bat_opp_w[lm], lw * bowl_opp_w[lm]
        agg["bat_o_long"] = _group_sum(bat_code[lm], obs[lm] * lwb[:, None], n_players)
        agg["bat_e_long"] = _group_sum(bat_code[lm], exp_bat[lm] * lwb[:, None], n_players)
        agg["bowl_o_long"] = _group_sum(bowl_code[lm], obs[lm] * lww[:, None], n_players)
        agg["bowl_e_long"] = _group_sum(bowl_code[lm], exp_bowl[lm] * lww[:, None], n_players)
        for t, sel in (("spin", spin_ball[m]), ("pace", ~spin_ball[m])):
            agg[f"bat_n_{t}"] = _group_sum(bc[sel], w[sel], n_players)
            agg[f"bat_o_{t}"] = _group_sum(bc[sel], obs[m][sel] * w[sel, None], n_players)
            agg[f"bat_e_{t}"] = _group_sum(bc[sel], exp_bat[m][sel] * w[sel, None], n_players)
        am = (allb_dates >= start.to_datetime64()) & (allb_dates <= end.to_datetime64())
        aw = 0.5 ** ((end.to_datetime64() - allb_dates[am]).astype("timedelta64[D]").astype(float) / HALF_LIFE_DAYS)
        ac = allb_code[am]
        agg["del_n"] = _group_sum(ac, aw, n_players)
        agg["wide_o"] = _group_sum(ac, aw * allb["is_wide"].to_numpy()[am], n_players)
        agg["wide_e"] = _group_sum(ac, aw * exp_wide[am], n_players)
        agg["nb_o"] = _group_sum(ac, aw * allb["is_noball"].to_numpy()[am], n_players)
        agg["nb_e"] = _group_sum(ac, aw * exp_nb[am], n_players)

        window_pms = pms[(pms["start_date"] >= start) & (pms["start_date"] <= end)]
        window_by_player = dict(tuple(window_pms.groupby("player_id")))
        year_by_player = dict(tuple(year_rows.groupby("player_id")))
        wc_by_player = dict(tuple(wc_rows.groupby("player_id"))) if len(wc_rows) else {}
        label = f"{FORMAT_LABEL[fmt]} {year}"
        for pid, row in eligible.iterrows():
            i = all_ids.get_loc(pid)
            wp = window_by_player[pid]
            wpw = 0.5 ** ((end - wp["start_date"]).dt.days / HALF_LIFE_DAYS)
            batted = wp["batting_position"].notna()
            avg_pos = (
                float(np.average(wp.loc[batted, "batting_position"], weights=wpw[batted])) if batted.any() else 11.0
            )
            bpm = wp["balls_bowled"].sum() / max(len(wp), 1)
            observed = {"year": _stats_block(year_by_player[pid]), "window": _stats_block(wp)}
            labels = {"year": f"{label}", "window": f"{fmt} internationals {start.date()} to {end.date()}"}
            if pid in wc_by_player:
                observed["tournament"] = _stats_block(wc_by_player[pid])
                labels["tournament"] = wc_here[0]["name"]
            raw_profiles.append(
                {
                    "version_id": version_id,
                    "version_label": label,
                    "window_start": start.date().isoformat(),
                    "window_end": end.date().isoformat(),
                    "player_id": pid,
                    "i": i,
                    "team": row["team"],
                    "avg_pos": avg_pos,
                    "bat_group": _batting_group(avg_pos),
                    "tier": "full" if row["team"] in REFERENCE_TEAMS else "associate",
                    "bowl_group": "frontline"
                    if bpm >= FRONTLINE_BALLS_PER_MATCH[fmt]
                    else ("part" if wp["balls_bowled"].sum() > 0 else "none"),
                    "balls_per_match": float(bpm),
                    **{k: v[i].copy() for k, v in agg.items()},
                    "observed": observed,
                    "observed_labels": labels,
                }
            )
        # Collections: the year itself, plus any World Cup played that year (both point at these versions).
        eligible_rows = year_rows[year_rows["player_id"].isin(eligible.index)]
        teams = sorted(eligible["team"].unique().tolist())
        collections.append(
            {
                "id": version_id,
                "kind": "year",
                "source_format": fmt,
                "name": label,
                "year": year,
                "version_id": version_id,
                "start": year_rows["start_date"].min().date().isoformat(),
                "end": end.date().isoformat(),
                "matches_in_data": int(year_rows["match_id"].nunique()),
                "teams": teams,
            }
        )
        squad_specs += _squad_spec(version_id, eligible_rows[eligible_rows["team"].isin(teams)])
        for wc in wc_here:
            wc["teams"] = sorted(wc_rows["team"].unique().tolist())
            squad_specs += _squad_spec(wc["id"], wc_rows)
        print(f"[{fmt}] {year}: {len(eligible)} versions", flush=True)

    # Group priors (pooled over all profiles of the format), split by team tier so that
    # associate players with little data are shrunk toward associate-level performance.
    for p in raw_profiles:
        p["bat_key"] = (p["tier"], p["bat_group"])
        p["bowl_key"] = (p["tier"], p["bowl_group"])

    def prior(key_o: str, key_e: str, group_key: str) -> dict:
        out = {}
        for g in {p[group_key] for p in raw_profiles}:
            o = sum(p[key_o] for p in raw_profiles if p[group_key] == g)
            e = sum(p[key_e] for p in raw_profiles if p[group_key] == g)
            out[g] = np.where(SKILL_MASK, (o + 1) / (e + 1), 1.0)
        return out

    bat_prior = prior("bat_o", "bat_e", "bat_key")
    bowl_prior = prior("bowl_o", "bowl_e", "bowl_key")
    for tier in ("full", "associate"):
        part = bowl_prior.get((tier, "part"), np.ones(N_OUTCOMES))
        penalty = np.ones(N_OUTCOMES)
        penalty[list(range(1, 6))] = NON_BOWLER_PENALTY["scoring"]
        penalty[WICKET] = NON_BOWLER_PENALTY["wicket"]
        bowl_prior[(tier, "none")] = part * penalty

    bat_strength, bowl_strength = _career_shrinkage_strength(
        fmt, pms, all_ids, bat_code, bowl_code, obs, exp_bat, exp_bowl
    )
    pop_type = {}
    for t in ("spin", "pace"):
        o = sum(p[f"bat_o_{t}"] for p in raw_profiles)
        e = sum(p[f"bat_e_{t}"] for p in raw_profiles)
        pop_type[t] = np.where(SKILL_MASK, o / e, 1.0)
    pop_phase = _normalize(sum(p["phase"] for p in raw_profiles))
    mean_exp_rate = _normalize(sum(p["bat_e"] for p in raw_profiles))

    def shrink(o: np.ndarray, e: np.ndarray, strength: np.ndarray, prior_ratio: np.ndarray) -> np.ndarray:
        ratio = (o + strength * prior_ratio) / (e + strength)
        return np.where(SKILL_MASK, np.clip(ratio, 0.25, 4.0), 1.0)

    versions = []
    for p in raw_profiles:
        # Class: long-run ratio shrunk to the group prior. Form: window ratio shrunk to class.
        bat_class = shrink(p["bat_o_long"], p["bat_e_long"], bat_strength, bat_prior[p["bat_key"]])
        bowl_class = shrink(p["bowl_o_long"], p["bowl_e_long"], bowl_strength, bowl_prior[p["bowl_key"]])
        r_bat = shrink(p["bat_o"], p["bat_e"], FORM_STRENGTH * bat_strength, bat_class)
        r_bowl = shrink(p["bowl_o"], p["bowl_e"], FORM_STRENGTH * bowl_strength, bowl_class)
        matchup = {}
        for t in ("spin", "pace"):
            n_t, o_t, e_t = p[f"bat_n_{t}"], p[f"bat_o_{t}"], p[f"bat_e_{t}"]
            rate = e_t / n_t if n_t > 0 else mean_exp_rate
            target = pop_type[t] * r_bat
            k2 = pseudo["matchup"]
            mt = (o_t + k2 * rate * target) / ((e_t + k2 * rate) * target)
            matchup[t] = np.where(SKILL_MASK, np.clip(mt, 0.5, 2.0), 1.0)
        k_e = pseudo["extras"]
        wide_rate = p["wide_e"] / p["del_n"] if p["del_n"] > 0 else bw.mean()
        nb_rate = p["nb_e"] / p["del_n"] if p["del_n"] > 0 else bn.mean()
        wide_ratio = (p["wide_o"] + k_e * wide_rate) / (p["wide_e"] + k_e * wide_rate)
        nb_ratio = (p["nb_o"] + k_e * nb_rate) / (p["nb_e"] + k_e * nb_rate)
        phase_share = (p["phase"] + pseudo["phase"] * pop_phase) / (p["bowl_n"] + pseudo["phase"])
        btype = bowler_types.get(p["player_id"])
        n_bat, n_bowl = float(p["bat_n"]), float(p["bowl_n"])
        versions.append(
            {
                "person": p["player_id"],
                "version_id": p["version_id"],
                "version_label": p["version_label"],
                "origin": "cricsheet",
                "source_format": fmt,
                "team": p["team"],
                "tier": p["tier"],
                "is_keeper": keepers.get(p["player_id"], 0) > 0,
                "bowling_type": btype["type"] if btype and p["bowl_group"] != "none" else None,
                "bowling_type_source": btype["source"] if btype and p["bowl_group"] != "none" else None,
                "bat_group": p["bat_group"],
                "bowl_group": p["bowl_group"],
                "batting_position": p["avg_pos"],
                "balls_per_match": p["balls_per_match"],
                "r_bat": r_bat,
                "r_bowl": r_bowl,
                "matchup": matchup,
                "wide": float(wide_ratio),
                "noball": float(nb_ratio),
                "phase_share": phase_share,
                "observed": p["observed"],
                "observed_labels": p["observed_labels"],
                "sample": {
                    "bat_balls_weighted": round(n_bat, 1),
                    "bowl_balls_weighted": round(n_bowl, 1),
                    "bat_quality": "high" if n_bat >= 300 else "medium" if n_bat >= 100 else "low",
                    "bowl_quality": "high" if n_bowl >= 300 else "medium" if n_bowl >= 100 else "low",
                },
                "provenance": {
                    "method": PROFILE_METHOD,
                    "window_start": p["window_start"],
                    "window_end": p["window_end"],
                    "half_life_days": HALF_LIFE_DAYS,
                },
            }
        )

    # Dismissal mix by bowler type (reference, modern era).
    lo, hi = B.BASELINE_YEARS[fmt]
    recent = df[df["reference"] & df["year"].between(lo, hi) & df["bowler_credited"]]
    rtype = np.array(
        ["spin" if bowler_types.get(b, {}).get("type") == "spin" else "pace" for b in recent["bowler_id"].astype(str)]
    )
    dismissal_mix = {}
    for t in ("pace", "spin"):
        vc = recent["wicket_kind"].astype(str)[rtype == t].value_counts(normalize=True)
        dismissal_mix[t] = {k: round(float(v), 4) for k, v in vc.items()}

    tables = {
        "rules": {
            "overs": rules.overs,
            "max_overs_per_bowler": rules.max_overs_per_bowler,
            "powerplay_overs": rules.powerplay_overs,
            "death_start": rules.death_start,
            "settle_bands": list(rules.settle_bands),
        },
        "base": {
            "legal": [_r(row, 5) for row in bl],
            "wide": _r(bw, 5),
            "noball": _r(bn, 5),
            "years": list(B.BASELINE_YEARS[fmt]),
        },
        "settle": [_r(row) for row in settle],
        "extras": B.extras_distributions(df, rules),
        "resources": resources,
        "par_wickets": par_wickets,
        "wicket_value": wicket_value,
        "dismissal_mix": dismissal_mix,
        "historical": B.historical_targets(df, rules),
        "bat_priors": {"/".join(g): _r(v) for g, v in bat_prior.items()},
        "bowl_priors": {"/".join(g): _r(v) for g, v in bowl_prior.items()},
        "shrinkage_strength": {"bat": _r(bat_strength, 1), "bowl": _r(bowl_strength, 1)},
        "non_bowler_penalty": NON_BOWLER_PENALTY,
        "era": {str(y): v for y, v in B.era_aggregates(df).items()},
    }
    for wc in world_cups:
        wc.pop("match_ids")
        wc.setdefault("teams", [])
    return {"tables": tables, "collections": collections + world_cups, "squad_specs": squad_specs, "versions": versions}
