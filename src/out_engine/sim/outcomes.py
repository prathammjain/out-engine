"""Delivery outcome categories shared by the data pipeline and the simulator.

A legal delivery resolves to exactly one of LEGAL_OUTCOMES. Wides and no-balls are
modelled as a separate first step (see sim/model.py).
"""

DOT, ONE, TWO, THREE, FOUR, SIX, WICKET, RUN_OUT, BYES = range(9)
LEGAL_OUTCOMES = ("DOT", "ONE", "TWO", "THREE", "FOUR", "SIX", "WICKET", "RUN_OUT", "BYES")
N_OUTCOMES = len(LEGAL_OUTCOMES)
# Runs scored off the bat for each category (RUN_OUT and BYES runs are sampled separately).
BAT_RUNS = (0, 1, 2, 3, 4, 6, 0, 0, 0)
SCORING = (ONE, TWO, THREE, FOUR, SIX)
# Outcomes a player's skill ratio is estimated for. RUN_OUT and BYES stay at 1.0.
SKILL_OUTCOMES = (DOT, ONE, TWO, THREE, FOUR, SIX, WICKET)

BOWLER_DISMISSALS = ("bowled", "caught", "caught and bowled", "lbw", "stumped", "hit wicket")
