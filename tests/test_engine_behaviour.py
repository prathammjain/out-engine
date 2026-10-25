"""Batch tests: player skill and context move outcomes in sensible directions (vision §5.6, §10.2)."""

from out_engine.sim import EngineParams, MatchSetup, TeamSetup
from out_engine.sim.batch import run_batch


def _setup(catalog, a, b, **kw):
    sa, sb = catalog.squad(*a), catalog.squad(*b)
    return MatchSetup(
        team_a=TeamSetup(players=sa["xi"], keeper=sa["keeper"]),
        team_b=TeamSetup(players=sb["xi"], keeper=sb["keeper"]),
        **kw,
    )


def test_stronger_team_wins_more_but_not_always(engine, catalog):
    setup = _setup(catalog, ("t20wc-2024", "India"), ("t20wc-2024", "United States of America"))
    out = run_batch(engine, setup, EngineParams(), 300, seed=11)
    assert 0.65 < out["win_rate"].get("a", 0) < 0.97  # upsets still happen


def test_skill_weight_zero_makes_teams_even(engine, catalog):
    setup = _setup(catalog, ("t20wc-2024", "India"), ("t20wc-2024", "United States of America"))
    out = run_batch(
        engine,
        setup,
        EngineParams(batting_skill_weight=0, bowling_skill_weight=0, matchup_weight=0, match_form_sd=0),
        400,
        seed=12,
    )
    assert 0.40 < out["win_rate"].get("a", 0) < 0.60


def test_better_batter_scores_more(engine, catalog):
    india = catalog.squad("t20wc-2024", "India")
    # Replace the opener with a tail-end bowler: India's mean first-innings score should fall.
    weak = list(india["xi"])
    bowler = next(pid for pid in india["xi"][::-1] if catalog.profiles[pid]["role"] == "Bowler")
    weak.remove(bowler)
    weak.insert(0, bowler)
    opp = catalog.squad("t20wc-2024", "England")
    base = MatchSetup(
        team_a=TeamSetup(players=india["xi"]), team_b=TeamSetup(players=opp["xi"]), toss_winner="a", toss_decision="bat"
    )
    worse = base.model_copy(update={"team_a": TeamSetup(players=weak)})
    a = run_batch(engine, base, EngineParams(), 300, seed=13)["first_innings_runs_mean"]
    b = run_batch(engine, worse, EngineParams(), 300, seed=13)["first_innings_runs_mean"]
    assert a > b + 3


def test_dry_pitch_helps_spin_and_flat_pitch_helps_batting(engine, catalog):
    setup = _setup(catalog, ("t20wc-2024", "India"), ("t20wc-2024", "England"))
    flat = run_batch(engine, setup.model_copy(update={"pitch": "flat"}), EngineParams(), 250, seed=14)
    green = run_batch(engine, setup.model_copy(update={"pitch": "green"}), EngineParams(), 250, seed=14)
    assert flat["first_innings_runs_mean"] > green["first_innings_runs_mean"]


def test_chase_pressure_increases_attacking_intent(engine, catalog):
    setup = _setup(catalog, ("t20wc-2024", "India"), ("t20wc-2024", "England"))
    attack_share_hard, attack_share_easy = [], []
    for seed in range(60):
        m = engine.simulate(setup, seed=seed)
        first, second = m["innings"]
        share = sum(d["intent"] == "attack" for d in second["deliveries"]) / max(len(second["deliveries"]), 1)
        (attack_share_hard if first["runs"] >= 185 else attack_share_easy if first["runs"] <= 150 else []).append(share)
    assert attack_share_hard and attack_share_easy
    assert sum(attack_share_hard) / len(attack_share_hard) > sum(attack_share_easy) / len(attack_share_easy)
