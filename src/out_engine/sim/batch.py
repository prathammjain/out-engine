"""Run many simulations and aggregate them: the measurement tool for tuning the engine."""

import random
import statistics
import time
from collections import Counter, defaultdict
from collections.abc import Sequence

from out_engine.sim.engine import Engine
from out_engine.sim.model import OutcomeModel
from out_engine.sim.params import EngineParams
from out_engine.sim.rules import FORMATS
from out_engine.sim.setup import MatchSetup


def _q(values: Sequence[float], qs: tuple[float, ...] = (0.1, 0.5, 0.9)) -> list[float]:
    if not values:
        return []
    s = sorted(values)
    return [float(s[min(len(s) - 1, int(q * len(s)))]) for q in qs]


class BatchStats:
    """Accumulates match results into the metrics shown in the lab and used for calibration."""

    def __init__(self, fmt: str):
        self.fmt = fmt
        self.n = 0
        self.wins: Counter = Counter()
        self.chase_wins = 0
        self.decided = 0
        self.toss_winner_wins = 0
        self.first: list[int] = []
        self.first_wkts: list[int] = []
        self.second: list[int] = []
        self.all_out_first = 0
        self.fours = self.sixes = self.extras = self.dots = self.legal = self.runs_off_legal = 0
        self.innings_count = 0
        self.first_phase = {k: [0, 0] for k in ("powerplay", "middle", "death")}
        self.dismissals: Counter = Counter()
        self.players: dict[str, dict] = defaultdict(lambda: defaultdict(float))
        self.margins: list[str] = []

    def add(self, r: dict) -> None:
        self.n += 1
        res = r["result"]
        self.wins[res["winner_key"] or "tie"] += 1
        inn1, inn2 = r["innings"]
        if res["winner_key"]:
            self.decided += 1
            if res["winner_key"] == inn2["batting_key"]:
                self.chase_wins += 1
            if res["winner_key"] == r["toss"]["winner_key"]:
                self.toss_winner_wins += 1
        self.first.append(inn1["runs"])
        self.first_wkts.append(inn1["wickets"])
        self.second.append(inn2["runs"])
        self.all_out_first += inn1["wickets"] >= 10
        for name, ph in inn1["phases"].items():
            self.first_phase[name][0] += ph["runs"]
            self.first_phase[name][1] += ph["balls"]
        for inn in (inn1,):  # boundary/dot/extras rates measured on first innings, like the history
            self.innings_count += 1
            self.fours += inn["fours"]
            self.sixes += inn["sixes"]
            self.extras += inn["extras"]["total"]
            self.dots += inn["dots"]
            self.legal += inn["legal_balls"]
        for inn in (inn1, inn2):
            self.dismissals.update(inn["dismissals"])
            for b in inn["batting"]:
                st = self.players[b["profile_id"]]
                st["name"] = b["name"]
                st["team"] = inn["batting_team"]
                st["matches"] += 1
                if not b["did_not_bat"]:
                    st["innings"] += 1
                    st["runs"] += b["runs"]
                    st["balls"] += b["balls"]
                    st["outs"] += 0 if b["not_out"] else 1
                    st["fifties"] += b["runs"] >= 50
            for b in inn["bowling"]:
                st = self.players[b["profile_id"]]
                st["wickets"] += b["wickets"]
                st["balls_bowled"] += b["balls"]
                st["runs_conceded"] += b["runs"]

    def summary(self, top: int = 10) -> dict:
        n = max(self.n, 1)
        bowler_dismissals = {k: v for k, v in self.dismissals.items() if k != "run out"}
        bd_total = sum(bowler_dismissals.values()) or 1
        players = []
        for pid, st in self.players.items():
            outs = st["outs"]
            players.append(
                {
                    "profile_id": pid,
                    "name": st["name"],
                    "team": st["team"],
                    "runs_per_match": round(st["runs"] / n, 2),
                    "average": round(st["runs"] / outs, 2) if outs else None,
                    "strike_rate": round(100 * st["runs"] / st["balls"], 1) if st["balls"] else None,
                    "fifty_rate": round(st["fifties"] / n, 3),
                    "wickets_per_match": round(st["wickets"] / n, 3),
                    "economy": round(6 * st["runs_conceded"] / st["balls_bowled"], 2) if st["balls_bowled"] else None,
                }
            )
        return {
            "matches": self.n,
            "win_rate": {k: round(v / n, 4) for k, v in self.wins.items()},
            "chasing_win_rate": round(self.chase_wins / max(self.decided, 1), 4),
            "toss_winner_win_rate": round(self.toss_winner_wins / max(self.decided, 1), 4),
            "tie_rate": round(self.wins.get("tie", 0) / n, 4),
            "first_innings_runs_mean": round(statistics.fmean(self.first), 2) if self.first else None,
            "first_innings_runs_sd": round(statistics.pstdev(self.first), 2) if len(self.first) > 1 else None,
            "first_innings_runs_p10_p50_p90": _q(self.first),
            "first_innings_wickets_mean": round(statistics.fmean(self.first_wkts), 2) if self.first_wkts else None,
            "first_innings_all_out_rate": round(self.all_out_first / n, 4),
            "second_innings_runs_mean": round(statistics.fmean(self.second), 2) if self.second else None,
            "fours_per_innings": round(self.fours / max(self.innings_count, 1), 2),
            "sixes_per_innings": round(self.sixes / max(self.innings_count, 1), 2),
            "extras_per_innings": round(self.extras / max(self.innings_count, 1), 2),
            "dot_ball_rate": round(self.dots / max(self.legal, 1), 4),
            "run_rate_by_phase_first_innings": {
                k: round(6 * r / b, 3) if b else None for k, (r, b) in self.first_phase.items()
            },
            "dismissal_kinds": {
                k: round(v / bd_total, 4) for k, v in sorted(bowler_dismissals.items(), key=lambda kv: -kv[1])
            },
            "run_out_share_of_wickets": round(
                self.dismissals.get("run out", 0) / max(sum(self.dismissals.values()), 1), 4
            ),
            "first_innings_runs_histogram": _histogram(self.first, 10),
            "top_batters": sorted(players, key=lambda p: -p["runs_per_match"])[:top],
            "top_bowlers": sorted(players, key=lambda p: -p["wickets_per_match"])[:top],
        }


def _histogram(values: list[int], width: int) -> dict:
    counts: Counter = Counter(v // width for v in values)
    if not counts:
        return {"bin_width": width, "start": 0, "counts": []}
    lo, hi = min(counts), max(counts)
    return {"bin_width": width, "start": lo * width, "counts": [counts.get(b, 0) for b in range(lo, hi + 1)]}


def run_batch(engine: Engine, setup: MatchSetup, params: EngineParams, n: int, seed: int | None = None) -> dict:
    seed = seed if seed is not None else random.SystemRandom().randrange(2**31)
    model = OutcomeModel(engine.catalog.formats[setup.format], FORMATS[setup.format], params)
    stats = BatchStats(setup.format)
    started = time.perf_counter()
    for i in range(n):
        stats.add(engine.simulate(setup, params, seed=seed + i, record_deliveries=False, model=model))
    out = stats.summary()
    out["seed"] = seed
    out["elapsed_ms"] = round(1000 * (time.perf_counter() - started), 1)
    team_names = {"a": setup.team_a.name, "b": setup.team_b.name}
    out["team_keys"] = team_names
    return out
