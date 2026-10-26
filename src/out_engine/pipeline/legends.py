"""Classic players: everyone from before the ball-by-ball era, built from curated career records.

Cricsheet's ball-by-ball data starts in 2002, so players such as Viv Richards have no deliveries
to learn from. `data/curation/classic_players.csv` holds their ODI career aggregates (average,
strike rate, wickets, economy...) and `classic_team_years.csv` says which team-years they belong
to (the big-8 World Cup squads of 1975-1999, e.g. West Indies 1983). Each record becomes a
simulation profile in five steps:

1. Put the aggregates in context: divide by the average for the years they played
   (`data/curation/era_baselines.csv` before 2002, Cricsheet itself afterwards). A strike rate
   of 90 in the 1980s is about 1.4x the batting average of the time. A missing strike rate is
   taken as typical for the player's batting slot.
2. Pull short records toward a typical player in the same slot or role: a record counts fully
   from about RECORD_TRUST_BALLS balls, so three ODIs at an average of 80 do not make a star.
3. Turn the two numbers (relative scoring rate, relative dismissal rate) into a full outcome
   profile (dots, 1s ... 6s, wickets) using the shape that real players with similar numbers
   have in the ball-by-ball data (a least-squares fit on native versions).
4. Rescale scoring outcomes so the relative scoring rate is matched exactly.
5. Bowling works the same way from economy and balls per wicket.

A player gets one card per team-year he was in (all built from the same career record: the
sources give careers, not seasons) and, when marked `legend`, a career card for the Legends
collection. Players who also appear in Cricsheet (e.g. Sachin Tendulkar after 2002) are linked by
name, so their classic cards and their ball-by-ball year versions count as the same person.
"""

import csv
from pathlib import Path

import numpy as np

from out_engine.sim.outcomes import BAT_RUNS, DOT, FOUR, ONE, SIX, THREE, TWO, WICKET

RUNS = np.array(BAT_RUNS, dtype=float)
SHAPE_OUTCOMES = (DOT, ONE, TWO, THREE, FOUR, SIX)
SCORING = (ONE, TWO, THREE, FOUR, SIX)
LEGEND_METHOD = "legend-v2"
RECORD_FORMAT = "ODI"
RECORD_TRUST_BALLS = 300.0
FRONTLINE_BALLS_PER_MATCH = {"T20": 12, "ODI": 30}
MIN_DATA_YEAR_BALLS = 10_000


def _num(row: dict, key: str) -> float | None:
    v = (row.get(key) or "").strip()
    return float(v) if v else None


def _read_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as fh:
        return [r for r in csv.DictReader(fh) if not next(iter(r.values()), "").startswith("#")]


def read_classic(curation_dir: Path) -> tuple[list[dict], dict[str, list[tuple[int, str]]]]:
    players = [r for r in _read_csv(curation_dir / "classic_players.csv") if r.get("key")]
    rosters: dict[str, list[tuple[int, str]]] = {}
    for r in _read_csv(curation_dir / "classic_team_years.csv"):
        rosters.setdefault(r["key"], []).append((int(r["year"]), r["team"]))
    return players, rosters


def _read_era_rows(curation_dir: Path) -> list[dict]:
    path = curation_dir / "era_baselines.csv"
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


class EraTable:
    """Scoring context per year: Cricsheet where it has enough data, curated rows before that."""

    KEYS = ("bat_strike_rate", "bat_average", "bowl_economy", "bowl_strike_rate")

    def __init__(self, fmt: str, data_era: dict[str, dict], curated: list[dict]):
        self.data = {int(y): v for y, v in data_era.items() if v["balls"] >= MIN_DATA_YEAR_BALLS}
        self.curated = [r for r in curated if r["format"] == fmt]

    def year(self, y: int) -> tuple[dict, str]:
        if y in self.data:
            return self.data[y], "cricsheet"
        for r in self.curated:
            if int(r["from_year"]) <= y <= int(r["to_year"]):
                return {k: float(r[k]) for k in self.KEYS}, "curated"
        nearest = min(self.data, key=lambda d: abs(d - y))
        return self.data[nearest], "cricsheet-nearest"

    def span(self, y0: int, y1: int) -> tuple[dict, set[str]]:
        rows = [self.year(y) for y in range(y0, y1 + 1)]
        return {k: float(np.mean([r[k] for r, _ in rows])) for k in self.KEYS}, {s for _, s in rows}


def _run_ratio(r: np.ndarray, qbar: np.ndarray) -> float:
    p = qbar * r
    p = p / p.sum()
    return float(p @ RUNS) / float((qbar / qbar.sum()) @ RUNS)


def fit_shape(versions: list[dict], key: str, quality: str, qbar: np.ndarray) -> np.ndarray:
    """Least squares: log r[o] ~ 1 + log(run ratio) + log(wicket ratio), for the shape outcomes."""
    sel = [v for v in versions if v["origin"] == "cricsheet" and v["sample"][quality] != "low"]
    if key == "r_bowl":
        sel = [v for v in sel if v["bowl_group"] == "frontline"]
    x = np.array([[1.0, np.log(_run_ratio(v[key], qbar)), np.log(v[key][WICKET])] for v in sel])
    y = np.log(np.array([[v[key][o] for o in SHAPE_OUTCOMES] for v in sel]))
    coef, *_ = np.linalg.lstsq(x, y, rcond=None)
    return coef  # shape (3, len(SHAPE_OUTCOMES))


def ratios_from_targets(run_ratio: float, wicket_ratio: float, coef: np.ndarray, qbar: np.ndarray) -> np.ndarray:
    r = np.ones(9)
    pred = np.exp(np.array([1.0, np.log(run_ratio), np.log(wicket_ratio)]) @ coef)
    for j, o in enumerate(SHAPE_OUTCOMES):
        r[o] = pred[j]
    r[WICKET] = wicket_ratio
    lo, hi = 0.2, 5.0
    for _ in range(60):  # bisection on a common factor for the scoring outcomes
        f = (lo + hi) / 2
        trial = r.copy()
        trial[list(SCORING)] *= f
        if _run_ratio(trial, qbar) < run_ratio:
            lo = f
        else:
            hi = f
    r[list(SCORING)] *= (lo + hi) / 2
    return np.clip(r, 0.2, 5.0)


def batting_targets(sr: float, avg: float, era: dict) -> tuple[float, float]:
    """(scoring rate, dismissal rate) relative to the era's average batter."""
    run_ratio = sr / era["bat_strike_rate"]
    wicket_ratio = (sr / avg) / (era["bat_strike_rate"] / era["bat_average"])
    return run_ratio, wicket_ratio


def bowling_targets(economy: float, bowl_sr: float, era: dict) -> tuple[float, float]:
    return economy / era["bowl_economy"], era["bowl_strike_rate"] / bowl_sr


def _batting_group(pos: float) -> str:
    return "top" if pos <= 3 else "middle" if pos <= 5.5 else "lower" if pos <= 7.5 else "tail"


def _toward(value: float, prior: float, balls: float) -> float:
    """Geometric pull of a relative rate toward its prior; a record counts fully from ~300 balls."""
    w = balls / (balls + RECORD_TRUST_BALLS)
    return float(np.exp(w * np.log(value) + (1 - w) * np.log(prior)))


def build_legends(
    curation_dir: Path, tables: dict, versions: dict, person_by_name: dict[str, list[str]]
) -> tuple[list, dict]:
    rows, rosters = read_classic(curation_dir)
    curated_era = _read_era_rows(curation_dir)
    out: list[dict] = []
    report: dict = {
        "legends": 0,
        "classic_players": len(rows),
        "classic_cards": 0,
        "linked_to_cricsheet": [],
        "unlinked_names": [],
        "era_sources": {},
    }
    shapes: dict = {}
    teams_of: dict[str, set[str]] = {}
    for fmt_versions in versions.values():
        for v in fmt_versions:
            teams_of.setdefault(v["person"], set()).add(v["team"])
    for row in rows:
        fmt = row.get("format") or RECORD_FORMAT
        t = tables[fmt]
        qbar = np.array(t["base"]["legal"]).mean(axis=0)
        if fmt not in shapes:
            shapes[fmt] = (
                fit_shape(versions[fmt], "r_bat", "bat_quality", qbar),
                fit_shape(versions[fmt], "r_bowl", "bowl_quality", qbar),
                EraTable(fmt, t["era"], curated_era),
            )
        bat_coef, bowl_coef, era_table = shapes[fmt]
        y0, y1 = sorted((int(row["from_year"]), int(row["to_year"])))  # sources sometimes swap them
        version = (row.get("version") or "career").strip().lower()
        era, sources = era_table.span(y0, y1)
        pos = float(row["batting_position"])
        bat_group = _batting_group(pos)
        matches = float(row["matches"])
        sr, avg, runs = _num(row, "bat_strike_rate"), _num(row, "bat_average"), _num(row, "runs")
        bat_prior = np.array(t["bat_priors"][f"full/{bat_group}"])
        prior_run, prior_wkt = _run_ratio(bat_prior, qbar), float(bat_prior[WICKET])
        if avg and runs:
            sr = sr or era["bat_strike_rate"] * prior_run  # unknown tempo: typical for the slot
            run_ratio, wicket_ratio = batting_targets(sr, avg, era)
            balls = 100 * runs / sr
            targets = (_toward(run_ratio, prior_run, balls), _toward(wicket_ratio, prior_wkt, balls))
            r_bat = ratios_from_targets(*targets, bat_coef, qbar)
        else:
            r_bat = bat_prior
        wkts, bavg, econ = _num(row, "wickets"), _num(row, "bowl_average"), _num(row, "bowl_economy")
        if wkts and bavg and econ:
            bowl_sr = 6 * bavg / econ
            balls_per_match = wkts * bowl_sr / matches
            bowl_group = "frontline" if balls_per_match >= FRONTLINE_BALLS_PER_MATCH[fmt] else "part"
            bowl_prior = np.array(t["bowl_priors"][f"full/{bowl_group}"])
            econ_ratio, wkt_ratio = bowling_targets(econ, bowl_sr, era)
            balls = wkts * bowl_sr
            targets = (
                _toward(econ_ratio, _run_ratio(bowl_prior, qbar), balls),
                _toward(wkt_ratio, float(bowl_prior[WICKET]), balls),
            )
            r_bowl = ratios_from_targets(*targets, bowl_coef, qbar)
        else:
            bowl_sr, balls_per_match, bowl_group = None, 0.0, "none"
            r_bowl = np.array(t["bowl_priors"]["full/none"])
        if not (np.isfinite(r_bat).all() and np.isfinite(r_bowl).all()):
            raise ValueError(f"classic_players.csv: {row['key']} gives an invalid profile; check its figures and years")
        btype = (row.get("bowling_type") or "").strip() or None
        # Phase usage: average of native frontline bowlers of the same type.
        same_type = [
            v["phase_share"]
            for v in versions[fmt]
            if v["origin"] == "cricsheet" and v["bowl_group"] == "frontline" and v["bowling_type"] == btype
        ]
        phase = np.mean(same_type, axis=0) if same_type else np.array([0.3, 0.45, 0.25])
        cricsheet_name = (row.get("cricsheet_name") or "").strip()
        # Several people can share a scorecard name: take the one who played for the same team.
        row_teams = {row["team"]} | {team for _, team in rosters.get(row["key"], [])}
        candidates = person_by_name.get(cricsheet_name, []) if cricsheet_name else []
        person = next((c for c in candidates if teams_of.get(c, set()) & row_teams), None)
        if person is None and len(candidates) == 1:
            person = candidates[0]
        if cricsheet_name and person is None:
            report["unlinked_names"].append(cricsheet_name)
        if person:
            report["linked_to_cricsheet"].append(row["full_name"])
        report["era_sources"][row["key"]] = sorted(sources)
        record = {
            "person": person or f"legend-{row['key']}",
            "name": row["name"],
            "full_name": row["full_name"],
            "origin": "curated",
            "source_format": fmt,
            "tier": "full",
            "is_keeper": row.get("keeper", "0").strip() == "1",
            "bowling_type": btype if bowl_group != "none" else None,
            "bowling_type_source": "curated" if bowl_group != "none" and btype else None,
            "bat_group": bat_group,
            "bowl_group": bowl_group,
            "batting_position": pos,
            "balls_per_match": balls_per_match,
            "r_bat": r_bat,
            "r_bowl": r_bowl,
            "matchup": {"pace": np.ones(9), "spin": np.ones(9)},
            "wide": 1.0,
            "noball": 1.0,
            "phase_share": phase,
            "observed": {
                "career": {
                    "matches": int(matches),
                    "runs": _num(row, "runs"),
                    "average": avg,
                    "strike_rate": sr,
                    "wickets": wkts,
                    "bowl_average": bavg,
                    "economy": econ,
                    "bowl_strike_rate": round(bowl_sr, 1) if bowl_sr else None,
                }
            },
            "observed_labels": {"career": f"{fmt} career {y0}–{y1} (curated record)"},
            "sample": {
                "bat_balls_weighted": None,
                "bowl_balls_weighted": None,
                "bat_quality": "curated",
                "bowl_quality": "curated",
            },
            "provenance": {
                "method": LEGEND_METHOD,
                "source": row.get("source", ""),
                "from_year": y0,
                "to_year": y1,
                "era": {k: round(v, 2) for k, v in era.items()},
                "era_sources": sorted(sources),
            },
        }
        if row.get("legend", "1").strip() == "1":
            label = f"{version.capitalize()} {y0}–{y1}"
            out.append({**record, "version_id": f"legend-{version}", "version_label": label, "team": row["team"]})
            report["legends"] += 1
        for year, team in sorted(rosters.get(row["key"], [])):
            out.append({**record, "version_id": f"year-{year}", "version_label": str(year), "team": team})
            report["classic_cards"] += 1
    return out, report
