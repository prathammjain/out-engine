"""Delivery outcome model: turns players + match context into a probability distribution.

    P(outcome) ∝ base[over] · settle[band]^w · batter(vs bowler type) · bowler · pitch · form

followed by the batter's intent (which moves probability between DOT and the other outcomes
without changing the par average) and free-hit rules. All inputs are precomputed per match,
so evaluating a ball is a handful of multiplications on 9-element lists.
"""

import math
import random
from dataclasses import dataclass, field

from out_engine.sim.constants import (
    CHASE_PRESSURE_COEF,
    FIRST_INNINGS_WICKET_COEF,
    INTENT_PAR,
    INTENT_RAW,
    INTENT_Z_CLIP,
    INTENTS,
    PITCH_EFFECTS,
)
from out_engine.sim.outcomes import (
    BYES,
    DOT,
    FOUR,
    N_OUTCOMES,
    ONE,
    RUN_OUT,
    SIX,
    THREE,
    TWO,
    WICKET,
)
from out_engine.sim.params import EngineParams
from out_engine.sim.rules import FormatRules

SCORING = (ONE, TWO, THREE, FOUR, SIX)


@dataclass
class SimPlayer:
    """A player as the engine sees them for one match (profile + params + pitch + form)."""

    profile_id: str
    player_id: str
    name: str
    role: str
    bowling_type: str  # 'pace' | 'spin' (non-bowlers default to 'pace' for type-based effects)
    is_keeper: bool
    bowl_group: str
    bowl_rating: float
    phase_share: list[float]
    bat_vs: dict[str, list[float]]
    bowl: list[float]
    wide: float
    noball: float
    form: dict[str, float] = field(default_factory=dict)


def _pow(values: list[float], weight: float) -> list[float]:
    return [v**weight for v in values]


def build_player(profile: dict, params: EngineParams, pitch: str, rng: random.Random) -> SimPlayer:
    sim = profile["sim"]
    btype = profile["bowling_type"] or "pace"
    bat = _pow(sim["bat"], params.batting_skill_weight)
    bat_form = rng.gauss(0.0, params.match_form_sd) if params.match_form_sd > 0 else 0.0
    bowl_form = rng.gauss(0.0, params.match_form_sd) if params.match_form_sd > 0 else 0.0
    for o in SCORING:
        bat[o] *= math.exp(bat_form)
    bat[WICKET] *= math.exp(-bat_form)
    bat_vs = {}
    for t in ("pace", "spin"):
        m = _pow(sim[f"bat_vs_{t}"], params.matchup_weight)
        bat_vs[t] = [bat[o] * m[o] for o in range(N_OUTCOMES)]
    bowl = _pow(sim["bowl"], params.bowling_skill_weight)
    for o in SCORING:
        bowl[o] *= math.exp(-bowl_form)
    bowl[WICKET] *= math.exp(bowl_form)
    for o, mult in PITCH_EFFECTS.get(pitch, {}).get(btype, {}).items():
        bowl[o] *= mult**params.conditions_weight
    return SimPlayer(
        profile_id=profile["id"],
        player_id=profile["player_id"],
        name=profile["name"],
        role=profile["role"],
        bowling_type=btype,
        is_keeper=profile["is_keeper"],
        bowl_group=sim["bowl_group"],
        bowl_rating=profile["ratings"]["bowling"] or 40.0,
        phase_share=sim["phase_share"],
        bat_vs=bat_vs,
        bowl=bowl,
        wide=sim["wide"] ** params.bowling_skill_weight,
        noball=sim["noball"] ** params.bowling_skill_weight,
        form={"bat": round(bat_form, 3), "bowl": round(bowl_form, 3)},
    )


class OutcomeModel:
    def __init__(self, tables: dict, rules: FormatRules, params: EngineParams):
        self.rules = rules
        self.params = params
        base = tables["base"]["legal"]
        settle = tables["settle"]
        scales = [1.0] * N_OUTCOMES
        scales[FOUR] = scales[SIX] = params.boundary_scale
        scales[WICKET] = scales[RUN_OUT] = params.wicket_scale
        self.context = [
            [
                [base[o][k] * settle[b][k] ** params.settle_weight * scales[k] for k in range(N_OUTCOMES)]
                for b in range(len(settle))
            ]
            for o in range(rules.overs)
        ]
        self.base_wide = [w * params.extras_scale for w in tables["base"]["wide"]]
        self.base_noball = [n * params.extras_scale for n in tables["base"]["noball"]]
        self.intent_mult = self._intent_multipliers(params.intent_effect)
        res = tables["resources"]
        self.res_z, self.res_b = res["Z"], res["b"]
        self.par_wickets = tables["par_wickets"]
        self._pairs: dict[tuple[str, str], list[float]] = {}
        self._conditions = [1.0] * N_OUTCOMES

    def start_match(self, rng: random.Random) -> float:
        """Reset per-match state and draw match-day conditions (shared by both sides).

        A positive draw is a harder day: dismissals up, scoring down. Returns the draw.
        """
        self._pairs.clear()
        c = rng.gauss(0.0, self.params.match_conditions_sd) if self.params.match_conditions_sd > 0 else 0.0
        self._conditions = [1.0] * N_OUTCOMES
        for o in SCORING:
            self._conditions[o] = math.exp(-0.5 * c)
        self._conditions[WICKET] = self._conditions[RUN_OUT] = math.exp(c)
        return c

    @staticmethod
    def _intent_multipliers(effect: float) -> list[list[float]]:
        rows = [[1.0] * N_OUTCOMES for _ in INTENTS]
        for i, name in enumerate(INTENTS):
            for o, m in INTENT_RAW[name].items():
                rows[i][o] = m**effect
        # Normalize so the par mix of intents leaves every outcome unchanged on average.
        for o in range(N_OUTCOMES):
            if o == DOT:
                continue
            avg = sum(INTENT_PAR[i] * rows[i][o] for i in range(len(INTENTS)))
            for i in range(len(INTENTS)):
                rows[i][o] /= avg
        return rows

    # -- situation ---------------------------------------------------------------------------
    def expected_remaining(self, balls_left: int, wickets: int) -> float:
        if wickets >= 10 or balls_left <= 0:
            return 0.0
        return self.res_z[wickets] * (1 - math.exp(-self.res_b[wickets] * balls_left))

    def situation_z(self, over: int, wickets: int, score: int, legal_balls: int, target: int | None) -> float:
        if target is None:
            progress = 0.5 + over / self.rules.overs
            z = FIRST_INNINGS_WICKET_COEF * (self.par_wickets[over] - wickets) * progress
        else:
            balls_left = self.rules.overs * self.rules.balls_per_over - legal_balls
            needed = target - score
            expected = max(self.expected_remaining(balls_left, wickets), 0.5)
            z = CHASE_PRESSURE_COEF * math.log(max(needed, 0.5) / expected)
        z *= self.params.intent_sensitivity
        return min(max(z, INTENT_Z_CLIP[0]), INTENT_Z_CLIP[1])

    @staticmethod
    def intent_probs(z: float) -> list[float]:
        w = [INTENT_PAR[0] * math.exp(-z), INTENT_PAR[1], INTENT_PAR[2] * math.exp(z)]
        s = sum(w)
        return [x / s for x in w]

    # -- distributions -----------------------------------------------------------------------
    def pair(self, batter: SimPlayer, bowler: SimPlayer) -> list[float]:
        key = (batter.profile_id, bowler.profile_id)
        vec = self._pairs.get(key)
        if vec is None:
            bv = batter.bat_vs[bowler.bowling_type]
            cond = self._conditions
            vec = [bv[o] * bowler.bowl[o] * cond[o] for o in range(N_OUTCOMES)]
            self._pairs[key] = vec
        return vec

    def legal_distribution(self, over: int, band: int, pair: list[float], intent: int, free_hit: bool) -> list[float]:
        ctx = self.context[over][band]
        q = [ctx[o] * pair[o] for o in range(N_OUTCOMES)]
        total = sum(q)
        mult = self.intent_mult[intent]
        p = [0.0] * N_OUTCOMES
        non_dot = 0.0
        for o in range(N_OUTCOMES):
            if o != DOT:
                p[o] = q[o] / total * mult[o]
                non_dot += p[o]
        if non_dot > 0.98:  # keep at least a 2% dot ball probability
            scale = 0.98 / non_dot
            p = [x * scale for x in p]
            non_dot = 0.98
        p[DOT] = 1.0 - non_dot
        if free_hit:  # only run outs can dismiss a batter off a free hit
            p[DOT] += p[WICKET]
            p[WICKET] = 0.0
        return p

    def extras_probs(self, over: int, bowler: SimPlayer) -> tuple[float, float]:
        return self.base_wide[over] * bowler.wide, self.base_noball[over] * bowler.noball


def sample(rng: random.Random, probs: list[float]) -> int:
    u = rng.random()
    acc = 0.0
    for i, p in enumerate(probs):
        acc += p
        if u < acc:
            return i
    return len(probs) - 1


def sample_dict(rng: random.Random, dist: dict[str, float]) -> int:
    keys = list(dist)
    total = sum(dist.values())
    u = rng.random() * total
    acc = 0.0
    for k in keys:
        acc += dist[k]
        if u < acc:
            return int(k)
    return int(keys[-1])


__all__ = ["BYES", "OutcomeModel", "SimPlayer", "build_player", "sample", "sample_dict"]
