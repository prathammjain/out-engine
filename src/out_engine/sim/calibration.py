"""Calibration suite: simulate modern full-member XIs against each other and compare the
aggregates with real matches from the same population (computed in the bundle)."""

import random
import time
from typing import Literal, cast

from out_engine.sim.batch import BatchStats
from out_engine.sim.engine import Engine
from out_engine.sim.model import OutcomeModel
from out_engine.sim.params import EngineParams
from out_engine.sim.rules import FORMATS
from out_engine.sim.setup import MatchSetup, Pitch, TeamSetup

# Snapshots whose squads represent the era the baselines were computed on.
# Each team's most-used XI per year over the same years as the real-match baseline: a fair match
# for the real population (which includes every full-member fixture, not just World Cup sides).
CALIBRATION_SNAPSHOTS = {
    "T20": tuple(f"t20-{y}" for y in range(2023, 2027)),
    "ODI": tuple(f"odi-{y}" for y in range(2019, 2027)),
}
# Real fixtures are played on varied surfaces; calibration samples a pitch per match.
PITCH_MIX = {"balanced": 0.5, "flat": 0.2, "green": 0.15, "dry": 0.15}
# Relative tolerance for "ok" status per metric (absolute for rates).
TOLERANCE = {
    "first_innings_runs_mean": ("rel", 0.05),
    "first_innings_runs_sd": ("rel", 0.15),
    "first_innings_wickets_mean": ("rel", 0.08),
    "first_innings_all_out_rate": ("abs", 0.06),
    "second_innings_runs_mean": ("rel", 0.06),
    "chasing_win_rate": ("abs", 0.06),
    "fours_per_innings": ("rel", 0.10),
    "sixes_per_innings": ("rel", 0.12),
    "extras_per_innings": ("rel", 0.15),
    "dot_ball_rate": ("abs", 0.025),
}


def _status(metric: str, sim: float, hist: float) -> tuple[float, str]:
    kind, tol = TOLERANCE.get(metric, ("rel", 0.10))
    if kind == "rel":
        delta = (sim - hist) / hist if hist else 0.0
    else:
        delta = sim - hist
    return delta, "ok" if abs(delta) <= tol else "off"


def run_calibration(
    engine: Engine, fmt: Literal["T20", "ODI"], params: EngineParams, n: int, seed: int | None = None
) -> dict:
    from out_engine.pipeline.frames import REFERENCE_TEAMS  # imported here: pulls in pandas (~35 MB)

    seed = seed if seed is not None else random.SystemRandom().randrange(2**31)
    rng = random.Random(seed)
    squads = [
        s
        for s in engine.catalog.squads
        if s["snapshot_id"] in CALIBRATION_SNAPSHOTS[fmt]
        and s["format"] == fmt
        and s["team"] in REFERENCE_TEAMS
        and len(s["xi"]) == 11
    ]
    people = {id(s): {engine.catalog.profiles[pid]["player_id"] for pid in s["xi"]} for s in squads}
    model = OutcomeModel(engine.catalog.formats[fmt], FORMATS[fmt], params)
    stats = BatchStats(fmt)
    started = time.perf_counter()
    for i in range(n):
        a, b = rng.sample(squads, 2)
        while a["team"] == b["team"] or people[id(a)] & people[id(b)]:
            a, b = rng.sample(squads, 2)
        pitch = cast(Pitch, rng.choices(list(PITCH_MIX), weights=list(PITCH_MIX.values()))[0])
        setup = MatchSetup(
            format=fmt,
            pitch=pitch,
            team_a=TeamSetup(players=a["xi"], keeper=a["keeper"]),
            team_b=TeamSetup(players=b["xi"], keeper=b["keeper"]),
        )
        stats.add(engine.simulate(setup, params, seed=seed + i, record_deliveries=False, model=model))
    sim = stats.summary()
    hist = engine.catalog.formats[fmt]["historical"]
    rows = []
    for metric in TOLERANCE:
        if sim.get(metric) is None or hist.get(metric) is None:
            continue
        delta, status = _status(metric, sim[metric], hist[metric])
        rows.append(
            {
                "metric": metric,
                "simulated": sim[metric],
                "historical": hist[metric],
                "delta": round(delta, 4),
                "delta_kind": TOLERANCE[metric][0],
                "status": status,
            }
        )
    for phase, value in sim["run_rate_by_phase_first_innings"].items():
        h = hist["run_rate_by_phase_first_innings"].get(phase)
        delta, status = _status("phase", value, h)
        rows.append(
            {
                "metric": f"run_rate_{phase}",
                "simulated": value,
                "historical": h,
                "delta": round(delta, 4),
                "delta_kind": "rel",
                "status": status,
            }
        )
    for kind, h in hist["dismissal_kinds"].items():
        s_val = sim["dismissal_kinds"].get(kind, 0.0)
        rows.append(
            {
                "metric": f"dismissal_share_{kind}",
                "simulated": s_val,
                "historical": h,
                "delta": round(s_val - h, 4),
                "delta_kind": "abs",
                "status": "ok" if abs(s_val - h) <= 0.05 else "off",
            }
        )
    return {
        "format": fmt,
        "matches": n,
        "seed": seed,
        "params": params.model_dump(),
        "historical_years": hist["years"],
        "historical_matches": hist["matches"],
        "rows": rows,
        "ok": sum(r["status"] == "ok" for r in rows),
        "off": sum(r["status"] == "off" for r in rows),
        "histograms": {
            "simulated": sim["first_innings_runs_histogram"],
            "historical": hist["first_innings_runs_histogram"],
        },
        "elapsed_ms": round(1000 * (time.perf_counter() - started), 1),
    }
