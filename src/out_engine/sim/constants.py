"""Designer constants: choices made by hand, not estimated from data.

They are deliberately few and modest. Each one is either scaled by an EngineParams weight
or documented in docs/engine-model.md so it can be revisited with batch experiments.
"""

from out_engine.sim.outcomes import BYES, DOT, FOUR, ONE, RUN_OUT, SIX, THREE, TWO, WICKET

INTENTS = ("defend", "rotate", "attack")
# Share of balls on which a batter defends / rotates / attacks in an average ("par") situation.
INTENT_PAR = (0.25, 0.50, 0.25)
# Raw outcome multipliers per intent (DOT absorbs the difference, see sim/model.py).
INTENT_RAW = {
    "defend": {ONE: 0.95, TWO: 0.85, THREE: 0.85, FOUR: 0.65, SIX: 0.45, WICKET: 0.65, RUN_OUT: 0.8, BYES: 1.0},
    "rotate": {ONE: 1.15, TWO: 1.10, THREE: 1.0, FOUR: 0.90, SIX: 0.80, WICKET: 0.90, RUN_OUT: 1.1, BYES: 1.0},
    "attack": {ONE: 0.85, TWO: 1.00, THREE: 1.1, FOUR: 1.40, SIX: 1.90, WICKET: 1.45, RUN_OUT: 1.1, BYES: 1.0},
}
# Intent model: situation score z shifts intent away from par (defend -z, attack +z).
FIRST_INNINGS_WICKET_COEF = 0.35  # per wicket ahead/behind par, scaled by innings progress
CHASE_PRESSURE_COEF = 1.5  # times ln(required runs / expected runs from remaining resources)
INTENT_Z_CLIP = (-2.0, 2.5)
FREE_HIT_Z = 3.0

# Pitch effects on legal-ball outcomes, applied per bowler type, scaled by conditions_weight.
PITCH_EFFECTS = {
    "balanced": {},
    "flat": {
        "pace": {DOT: 0.95, FOUR: 1.10, SIX: 1.12, WICKET: 0.90},
        "spin": {DOT: 0.95, FOUR: 1.10, SIX: 1.12, WICKET: 0.90},
    },
    "green": {"pace": {FOUR: 0.93, SIX: 0.90, WICKET: 1.15}, "spin": {WICKET: 0.95}},
    "dry": {"spin": {DOT: 1.05, FOUR: 0.92, SIX: 0.90, WICKET: 1.15}, "pace": {WICKET: 0.97}},
}
PITCHES = tuple(PITCH_EFFECTS)

# Share of caught dismissals taken by the wicketkeeper.
KEEPER_CATCH_SHARE = {"pace": 0.25, "spin": 0.10}

# Captain: weight on phase fit (historical share of overs in powerplay/middle/death)
# relative to bowling quality, and penalties for occasional / non-bowlers.
CAPTAIN_PHASE_FIT_WEIGHT = 0.8
CAPTAIN_GROUP_PENALTY = {"frontline": 0.0, "part": -1.0, "none": -3.0}

# Super overs (ICC playing conditions): three batters a side, so two wickets end the over; batters attack every
# ball (the top of the intent scale). A tied super over is followed by another, up to this many.
SUPER_OVER_BATTERS = 3
SUPER_OVER_Z = 2.5
MAX_SUPER_OVERS = 5

# Player of the match: runs + this many runs per wicket (simple, documented heuristic).
POTM_WICKET_VALUE = {"T20": 20, "ODI": 25}
