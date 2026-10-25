"""Bowling captain: picks the bowler for each over within the format's rules.

Rules enforced: a bowler cannot bowl consecutive overs and has a per-innings quota. The pick
must keep the rest of the innings coverable. Among feasible options the captain prefers
better bowlers and bowlers whose historical usage fits the phase (powerplay/middle/death),
with some randomness (captain_temperature).
"""

import math
import random

from out_engine.sim.constants import CAPTAIN_GROUP_PENALTY, CAPTAIN_PHASE_FIT_WEIGHT
from out_engine.sim.model import SimPlayer
from out_engine.sim.rules import FormatRules


def feasible(remaining_overs: int, quotas: dict[str, int], last: str | None) -> bool:
    """Can `remaining_overs` be bowled with these quotas and no consecutive overs?"""
    if remaining_overs <= 0:
        return True
    capacity = 0
    for pid, q in quotas.items():
        cap = math.ceil(remaining_overs / 2) if pid != last else remaining_overs // 2
        capacity += min(q, cap)
    return capacity >= remaining_overs


class Captain:
    def __init__(self, bowlers: list[SimPlayer], rules: FormatRules, rng: random.Random, temperature: float):
        self.rules = rules
        self.rng = rng
        self.temperature = temperature
        self.bowlers = bowlers
        self.quotas = {b.profile_id: rules.max_overs_per_bowler for b in bowlers}
        n = rules.overs
        self.expected_share = [
            rules.powerplay_overs / n,
            (rules.death_start - rules.powerplay_overs) / n,
            (n - rules.death_start) / n,
        ]
        # Bowling rating on the game scale: 76 is a median regular bowler, about 8 points per sd.
        self.quality = {
            b.profile_id: (b.bowl_rating - 76.0) / 8.0 + CAPTAIN_GROUP_PENALTY[b.bowl_group] for b in bowlers
        }

    def _phase_index(self, over: int) -> int:
        if over < self.rules.powerplay_overs:
            return 0
        return 2 if over >= self.rules.death_start else 1

    def choose(self, over: int, last: str | None) -> SimPlayer:
        phase = self._phase_index(over)
        remaining_after = self.rules.overs - over - 1
        options, scores = [], []
        for b in self.bowlers:
            pid = b.profile_id
            if pid == last or self.quotas[pid] <= 0:
                continue
            quotas_after = dict(self.quotas)
            quotas_after[pid] -= 1
            if not feasible(remaining_after, quotas_after, pid):
                continue
            fit = math.log(max(b.phase_share[phase], 1e-3) / self.expected_share[phase])
            fit = min(max(fit, -1.5), 1.0)
            options.append(b)
            scores.append(self.quality[pid] + CAPTAIN_PHASE_FIT_WEIGHT * fit)
        if not options:  # cannot happen with 11 players and standard quotas; be safe anyway
            options = [b for b in self.bowlers if b.profile_id != last and self.quotas[b.profile_id] > 0]
            scores = [self.quality[b.profile_id] for b in options]
        top = max(scores)
        weights = [math.exp((s - top) / self.temperature) for s in scores]
        u = self.rng.random() * sum(weights)
        acc = 0.0
        choice = options[-1]
        for b, w in zip(options, weights, strict=True):
            acc += w
            if u < acc:
                choice = b
                break
        self.quotas[choice.profile_id] -= 1
        return choice
