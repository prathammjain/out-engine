"""Team-years: the teams the game draws from, e.g. "India 2018", whatever format the room plays.

A team-year is everyone who played for a team in a calendar year, in either international format.
Each person-year gets one card per playing format:

- Plenty of data in the room's format that year (FULL_TRUST_BALLS) → that format alone.
- None → the other format, converted so the player keeps their standing among peers.
- In between → a weighted mix: the less data in the room's format, the more the other format counts.

Batting and bowling are weighed separately: a batter can have plenty of T20 batting and no T20
bowling, so his T20 bowling leans on his ODIs.
"""

import numpy as np

from out_engine.pipeline.profiles import _batting_group

FULL_TRUST_BALLS = 300.0  # the "high" sample threshold of a native version
TEAM_YEAR_METHOD = "team-year-v1"


def version_year(v: dict) -> int:
    return int(v["version_id"].rsplit("-", 1)[1])


def own_weight(n_own: float, n_other: float) -> float:
    """Share of the card taken from the room's own format (1 = own format only)."""
    if n_own >= FULL_TRUST_BALLS or n_own + n_other <= 0:
        return 1.0
    pull = n_other * (1 - n_own / FULL_TRUST_BALLS)
    return n_own / (n_own + pull)


def _geo(a, b, w: float):
    return np.exp(w * np.log(np.asarray(a, dtype=float)) + (1 - w) * np.log(np.asarray(b, dtype=float)))


def _quality(n: float) -> str:
    return "high" if n >= 300 else "medium" if n >= 100 else "low"


def blend(own: dict | None, other: dict | None, year: int) -> dict:
    """One person-year card. `own` is the native version in the playing format, `other` the
    other format's version already converted to the playing format; either may be missing."""
    parts = [v for v in (own, other) if v is not None]
    n = {side: [float(v["sample"][f"{side}_balls_weighted"] or 0) for v in parts] for side in ("bat", "bowl")}
    if own is not None and other is not None:
        w_bat, w_bowl = own_weight(n["bat"][0], n["bat"][1]), own_weight(n["bowl"][0], n["bowl"][1])
        position = w_bat * own["batting_position"] + (1 - w_bat) * other["batting_position"]
        phase = w_bowl * np.asarray(own["phase_share"]) + (1 - w_bowl) * np.asarray(other["phase_share"])
        sim = {
            "r_bat": _geo(own["r_bat"], other["r_bat"], w_bat),
            "matchup": {t: _geo(own["matchup"][t], other["matchup"][t], w_bat) for t in ("pace", "spin")},
            "r_bowl": _geo(own["r_bowl"], other["r_bowl"], w_bowl),
            "wide": float(_geo(own["wide"], other["wide"], w_bowl)),
            "noball": float(_geo(own["noball"], other["noball"], w_bowl)),
            "phase_share": phase / phase.sum(),
            "batting_position": float(position),
            "bat_group": _batting_group(position),
        }
        bowl_src = own if w_bowl >= 0.5 else other
    else:
        w_bat = w_bowl = 1.0 if own is not None else 0.0
        only = parts[0]
        sim = {k: only[k] for k in ("r_bat", "matchup", "r_bowl", "wide", "noball", "phase_share")}
        sim |= {"batting_position": only["batting_position"], "bat_group": only["bat_group"]}
        bowl_src = only
    base = own or other
    assert base is not None
    observed, labels = {}, {}
    for v in parts:
        key = v["source_format"].lower()
        observed[key] = v["observed"]["year"]
        labels[key] = v["observed_labels"]["year"]
    return {
        **sim,
        "person": base["person"],
        "version_id": f"year-{year}",
        "version_label": str(year),
        "origin": "cricsheet",
        "source_format": base["source_format"],
        "team": base["team"],
        "tier": base["tier"],
        "is_keeper": any(v["is_keeper"] for v in parts),
        "bowling_type": bowl_src["bowling_type"] or next((v["bowling_type"] for v in parts if v["bowling_type"]), None),
        "bowling_type_source": bowl_src["bowling_type_source"],
        "bowl_group": bowl_src["bowl_group"],
        "balls_per_match": base["balls_per_match"],
        "observed": observed,
        "observed_labels": labels,
        "sample": {
            "bat_balls_weighted": round(sum(n["bat"]), 1),
            "bowl_balls_weighted": round(sum(n["bowl"]), 1),
            "bat_quality": _quality(sum(n["bat"])),
            "bowl_quality": _quality(sum(n["bowl"])),
            "own_format_share": {"bat": round(w_bat, 2), "bowl": round(w_bowl, 2)},
        },
        "provenance": {
            "method": TEAM_YEAR_METHOD,
            "year": year,
            "built_from": [v["version_label"] for v in parts],
            "own_format_share": {"bat": round(w_bat, 3), "bowl": round(w_bowl, 3)},
        },
    }


def build_team_years(native: list[dict], converted_other: list[dict]) -> list[dict]:
    """Cards for every person-year in one playing format.

    `native`: versions from the playing format's own data. `converted_other`: the other format's
    versions, converted to the playing format. Both formats' people end up in the same team-years.
    """
    own = {(v["person"], version_year(v)): v for v in native}
    other = {(v["person"], version_year(v)): v for v in converted_other}
    return [blend(own.get(k), other.get(k), k[1]) for k in sorted(own.keys() | other.keys())]
