"""Visible ratings: easy-to-read 25-99 numbers built from the skill layer.

Ratings are for people choosing a team, so they follow how cricket fans judge players:
  * batting blends batting average and strike rate, weighted by format (average matters most in
    ODIs, strike rate in T20s); both are era- and opposition-adjusted projections;
  * bowling blends economy and balls per wicket, weighted the same way;
  * extreme values count with diminishing returns (COMPONENT_CAP), so one exceptional number
    cannot carry a player past someone better all round;
  * each blend becomes a percentile among regular full-member player-years of that format, and
    percentiles map onto a game-style scale: median 74, top 10% at 87+, top 3% at 91+, top 0.5%
    at 95+, approaching 99 only for players beyond almost everyone in the data.

The simulator never uses these numbers: it uses the outcome ratios in each profile's `sim` block.
"""

import math
from dataclasses import dataclass

import numpy as np

from out_engine.sim.outcomes import BAT_RUNS, RUN_OUT, WICKET

RUNS = np.array(BAT_RUNS, dtype=float)
BAT_WEIGHTS = {"ODI": (0.65, 0.35), "T20": (0.50, 0.50)}  # (average, strike rate)
BOWL_WEIGHTS = {"ODI": (0.50, 0.50), "T20": (0.60, 0.40)}  # (economy, balls per wicket)
# How many standard deviations above the field each component can count for. Strike rate
# saturates early in ODIs (fans rate a 63 average above a 155 strike rate at average 39) and later
# in T20s, where scoring speed is the main batting skill.
COMPONENT_CAP = {
    "ODI": {"bat": (3.0, 1.5), "bowl": (2.5, 2.5)},
    "T20": {"bat": (2.5, 2.5), "bowl": (2.5, 2.5)},
}
# (percentile, rating) anchors of the game scale.
ANCHORS = (
    (0.0, 50.0),
    (0.10, 60.0),
    (0.25, 67.0),
    (0.50, 74.0),
    (0.75, 81.0),
    (0.90, 87.0),
    (0.97, 91.0),
    (0.995, 95.0),
)
TOP, FLOOR = 99.0, 25.0
ALL_ROUNDER_MIN = 72  # both skills at least this good to count as an all-rounder
ALL_ROUNDER_BASE = 75  # overall = best skill + ALL_ROUNDER_BONUS per point the other skill is above this
ALL_ROUNDER_BONUS = 0.15


def _normalize(v: np.ndarray) -> np.ndarray:
    return v / v.sum()


def projections(r_bat: np.ndarray, r_bowl: np.ndarray, wide: float, noball: float, tables: dict) -> dict:
    """Neutral-context projections under the format's modern baseline (average over all overs)."""
    qbar = np.array(tables["base"]["legal"]).mean(axis=0)
    wide_rate = float(np.mean(tables["base"]["wide"]))
    nb_rate = float(np.mean(tables["base"]["noball"]))
    ext = tables["extras"]
    wide_extra = sum(int(k) * v for k, v in ext["wide_extra_runs"].items())
    nb_runs = sum(int(k) * v for k, v in ext["noball_bat_runs"].items())
    pb = _normalize(qbar * r_bat)
    rpb = float(pb @ RUNS)
    opb = float(pb[WICKET] + 0.5 * pb[RUN_OUT])
    pw = _normalize(qbar * r_bowl)
    rpb_c = float(pw @ RUNS) + wide_rate * wide * (1 + wide_extra) + nb_rate * noball * (1 + nb_runs)
    wpb = float(pw[WICKET])
    return {
        "projected_strike_rate": round(100 * rpb, 1),
        "projected_average": round(rpb / opb, 1) if opb > 0 else None,
        "projected_economy": round(6 * rpb_c, 2),
        "projected_bowl_strike_rate": round(1 / wpb, 1) if wpb > 0 else None,
    }


def _bat_components(skill: dict) -> tuple[float, float]:
    return math.log(max(skill["projected_average"] or 1.0, 1.0)), math.log(skill["projected_strike_rate"])


def _bowl_components(skill: dict) -> tuple[float, float]:
    return -math.log(skill["projected_economy"]), -math.log(skill["projected_bowl_strike_rate"] or 999.0)


@dataclass
class _Component:
    weights: tuple[float, float]
    caps: tuple[float, float]
    mean: tuple[float, float]
    sd: tuple[float, float]
    anchors: list[tuple[float, float]]  # (metric value, rating)

    def metric(self, comps: tuple[float, float]) -> float:
        return sum(
            w * min(cap, max(-cap, (c - m) / s))
            for w, cap, c, m, s in zip(self.weights, self.caps, comps, self.mean, self.sd, strict=True)
        )

    def rating(self, comps: tuple[float, float]) -> int:
        x = self.metric(comps)
        a = self.anchors
        if x <= a[0][0]:
            slope = (a[1][1] - a[0][1]) / max(a[1][0] - a[0][0], 1e-9)
            value = a[0][1] + slope * (x - a[0][0])
        elif x >= a[-1][0]:
            scale = 1.5 * max(a[-1][0] - a[-2][0], 1e-6)
            value = a[-1][1] + (TOP - a[-1][1]) * (1 - math.exp(-(x - a[-1][0]) / scale))
        else:
            value = a[-1][1]
            for (x0, r0), (x1, r1) in zip(a, a[1:], strict=False):
                if x0 <= x <= x1:
                    value = r0 + (r1 - r0) * (x - x0) / max(x1 - x0, 1e-9)
                    break
        return int(round(min(TOP, max(FLOOR, value))))

    @classmethod
    def fit(cls, comps: list[tuple[float, float]], weights: tuple[float, float], caps: tuple[float, float]):
        arr = np.array(comps)
        mean = (float(arr[:, 0].mean()), float(arr[:, 1].mean()))
        sd = (float(arr[:, 0].std()), float(arr[:, 1].std()))
        provisional = cls(weights, caps, mean, sd, [])
        metrics = np.array([provisional.metric((float(c[0]), float(c[1]))) for c in arr])
        anchors = [(float(np.quantile(metrics, q)), r) for q, r in ANCHORS]
        return cls(weights, caps, mean, sd, anchors)

    def to_dict(self) -> dict:
        return {"weights": self.weights, "caps": self.caps, "mean": self.mean, "sd": self.sd, "anchors": self.anchors}


class RatingScale:
    """Fitted per format on regular full-member player-years (native data, at least medium samples)."""

    def __init__(self, fmt: str, bat_ref: list[dict], bowl_ref: list[dict]):
        self.fmt = fmt
        self.bat = _Component.fit([_bat_components(s) for s in bat_ref], BAT_WEIGHTS[fmt], COMPONENT_CAP[fmt]["bat"])
        self.bowl = _Component.fit(
            [_bowl_components(s) for s in bowl_ref], BOWL_WEIGHTS[fmt], COMPONENT_CAP[fmt]["bowl"]
        )
        self.reference_sizes = {"batting": len(bat_ref), "bowling": len(bowl_ref)}

    def rate(self, skill: dict, bat_group: str, bowl_group: str, is_keeper: bool) -> tuple[dict, str]:
        bat = self.bat.rating(_bat_components(skill))
        bowl = self.bowl.rating(_bowl_components(skill)) if bowl_group != "none" else None
        bowls = bowl_group == "frontline"
        bats = bat_group != "tail"
        b = bowl or 0
        if bowls and bats and min(bat, b) >= ALL_ROUNDER_MIN:
            role = "All-rounder"
        elif bowls and b > bat:
            role = "Bowler"
        elif is_keeper:
            role = "WK-Batter"
        elif bats or not bowls:
            role = "Batter"
        else:
            role = "Bowler"
        if role == "All-rounder":
            overall = max(bat, b) + ALL_ROUNDER_BONUS * max(0, min(bat, b) - ALL_ROUNDER_BASE)
        else:
            overall = b if role == "Bowler" else bat
        overall = int(round(min(TOP, overall)))
        ratings = {
            "overall": overall,
            "batting": bat,
            "bowling": bowl,
            "derived_overall": overall,
            "manual_adjustment": 0,
        }
        return ratings, role

    def to_dict(self) -> dict:
        return {
            "batting": self.bat.to_dict(),
            "bowling": self.bowl.to_dict(),
            "reference_sizes": self.reference_sizes,
            "anchors": ANCHORS,
            "all_rounder": {"min": ALL_ROUNDER_MIN, "base": ALL_ROUNDER_BASE, "bonus": ALL_ROUNDER_BONUS},
        }
