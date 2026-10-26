"""Draft helpers for the game: what an AI drafter picks, and how a finished XI lines up.

A playable XI needs a wicketkeeper, five frontline bowling options (twenty or fifty overs have to
be bowled by someone) and five recognised batters. The engine punishes sides that ignore this:
in batch tests eleven star batters beat a balanced side of the same overall rating only 13% of
the time. So the AI picks the best-rated player, plus a bonus for each need he fills, and once
the remaining picks are needed for the gaps it only takes players who fill one.
"""

NEEDS = {"keeper": 1, "bowlers": 5, "batters": 5}
NEED_BONUS = {"keeper": 15.0, "bowlers": 10.0, "batters": 6.0}
NEED_LABEL = {"keeper": "a wicketkeeper", "bowlers": "bowlers", "batters": "batters"}
XI = 11
OPENER_MAX_POSITION = 2.5  # usual batting position 1-2 (average up to 2.5) counts as an opener


def draft_slot(card: dict) -> str:
    """The game's draft label for a card: WK, AR, PACE, SPIN, OP (opener) or BAT."""
    role = card["role"]
    if role == "WK-Batter":
        return "WK"
    if role == "All-rounder":
        return "AR"
    if role == "Bowler":
        return "SPIN" if card["bowling_type"] == "spin" else "PACE"
    return "OP" if card["sim"]["batting_position"] <= OPENER_MAX_POSITION else "BAT"


def fills(card: dict, need: str) -> bool:
    if need == "keeper":
        return card["is_keeper"] and card["sim"]["bat_group"] != "tail"
    if need == "bowlers":
        return card["sim"]["bowl_group"] == "frontline"
    return card["role"] in ("Batter", "WK-Batter", "All-rounder")


def missing(team: list[dict]) -> dict[str, int]:
    return {need: max(0, n - sum(fills(c, need) for c in team)) for need, n in NEEDS.items()}


def auto_pick(team: list[dict], options: list[dict]) -> tuple[dict, str]:
    """The option an AI drafter takes, and why."""
    gaps = missing(team)
    left = max(XI - len(team), 1)
    urgency = sum(gaps.values()) / left

    def needs_filled(c: dict) -> list[str]:
        return [k for k, v in gaps.items() if v and fills(c, k)]

    def score(c: dict) -> float:
        filled = needs_filled(c)
        s = c["ratings"]["overall"] + urgency * sum(NEED_BONUS[k] for k in filled)
        return s - 100 if urgency >= 1 and not filled else s

    pick = max(options, key=lambda c: (score(c), c["ratings"]["overall"]))
    filled = needs_filled(pick)
    reason = f"fills {' and '.join(NEED_LABEL[k] for k in filled)}" if filled else "best available"
    return pick, reason


def arrange(cards: list[dict]) -> tuple[list[dict], dict | None]:
    """Batting order by each player's usual slot, and the best-batting recognised keeper."""
    order = sorted(cards, key=lambda c: (c["sim"]["batting_position"], -c["ratings"]["batting"]))
    keepers = [c for c in cards if c["is_keeper"]]
    keeper = max(keepers, key=lambda c: c["ratings"]["batting"]) if keepers else None
    return order, keeper


def best_xi(pool: list[dict]) -> list[dict]:
    """Eleven players chosen from a pool the way the AI would draft them, in batting order."""
    team: list[dict] = []
    options = list(pool)
    while len(team) < XI and options:
        pick, _ = auto_pick(team, options)
        team.append(pick)
        options = [c for c in options if c["player_id"] != pick["player_id"]]
    return arrange(team)[0]
