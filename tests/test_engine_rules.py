"""Cricket-rule and state-consistency tests for the simulator (uses the committed bundle)."""

from collections import Counter

import pytest

from out_engine.sim import EngineParams, MatchSetup, SetupError, TeamSetup
from out_engine.sim.model import OutcomeModel
from out_engine.sim.outcomes import N_OUTCOMES
from out_engine.sim.rules import FORMATS


def _setup(catalog, fmt="T20", a=("t20wc-2024", "India"), b=("t20wc-2024", "England"), **kw):
    sa, sb = catalog.squad(*a, format=fmt), catalog.squad(*b, format=fmt)
    return MatchSetup(
        format=fmt,
        team_a=TeamSetup(players=sa["xi"], keeper=sa["keeper"]),
        team_b=TeamSetup(players=sb["xi"], keeper=sb["keeper"]),
        **kw,
    )


@pytest.fixture(scope="module")
def matches(engine, catalog):
    setup = _setup(catalog)
    return [engine.simulate(setup, seed=s) for s in range(40)]


def test_seeded_simulation_is_reproducible(engine, catalog):
    setup = _setup(catalog)
    assert engine.simulate(setup, seed=123) == engine.simulate(setup, seed=123)
    assert engine.simulate(setup, seed=123)["innings"] != engine.simulate(setup, seed=124)["innings"]


def test_innings_totals_are_consistent(matches):
    for m in matches:
        for inn in m["innings"]:
            bat_runs = sum(b["runs"] for b in inn["batting"])
            assert bat_runs + inn["extras"]["total"] == inn["runs"]
            assert sum(d["runs"] for d in inn["deliveries"]) == inn["runs"]
            dismissed = sum(1 for b in inn["batting"] if not b["not_out"] and not b["did_not_bat"])
            assert dismissed == inn["wickets"] == len(inn["fall_of_wickets"])
            assert sum(1 for b in inn["batting"] if b["not_out"]) == (2 if inn["wickets"] < 10 else 1)
            bowled = sum(b["runs"] for b in inn["bowling"])
            assert bowled == inn["runs"] - inn["extras"]["byes"] - inn["extras"]["legbyes"]
            assert sum(b["wickets"] for b in inn["bowling"]) == inn["wickets"] - inn["dismissals"].get("run out", 0)


def test_overs_quota_and_no_consecutive_overs(matches):
    rules = FORMATS["T20"]
    for m in matches:
        for inn in m["innings"]:
            legal_per_over = Counter(d["over"] for d in inn["deliveries"] if d["outcome"] not in ("WIDE", "NOBALL"))
            last_over = max(legal_per_over)
            for over, n in legal_per_over.items():
                assert n == 6 or over == last_over
            assert inn["legal_balls"] <= rules.overs * 6
            for b in inn["bowling"]:
                assert b["balls"] <= rules.max_overs_per_bowler * 6
            bowlers = [o["bowler"] for o in inn["overs_summary"]]
            assert all(x != y for x, y in zip(bowlers, bowlers[1:], strict=False))


def test_innings_ends_correctly_and_result_matches_scores(matches):
    for m in matches:
        first, second = m["innings"]
        assert second["target"] == first["runs"] + 1
        for inn in m["innings"]:
            assert (
                inn["wickets"] == 10
                or inn["legal_balls"] == 120
                or (inn["target"] is not None and inn["runs"] >= inn["target"])
            )
        assert second["runs"] <= first["runs"] + 6  # a chase cannot overshoot by more than one six
        res = m["result"]
        if second["runs"] > first["runs"]:
            assert res["winner"] == second["batting_team"] and res["margin"] == 10 - second["wickets"]
        elif first["runs"] > second["runs"]:
            assert res["winner"] == first["batting_team"] and res["margin"] == first["runs"] - second["runs"]
        else:
            assert res["type"] == "tie"


def test_strike_rotation(matches):
    for m in matches:
        for inn in m["innings"]:
            ds = inn["deliveries"]
            for prev, nxt in zip(ds, ds[1:], strict=False):
                if prev["wicket"] or prev["over"] != nxt["over"]:
                    continue
                # Odd runs actually run (not boundary extras) swap ends within an over.
                ran = (
                    prev["batter_runs"]
                    if prev["outcome"] not in ("WIDE", "BYES")
                    else prev["runs"] - (prev["outcome"] == "WIDE")
                )
                if prev["outcome"] in ("FOUR", "SIX"):
                    ran = 0
                if prev["outcome"] == "BYES" and prev["runs"] == 4:
                    ran = 0
                if prev["outcome"] == "WIDE" and prev["runs"] == 5:
                    ran = 0
                expected_striker = prev["non_striker"] if ran % 2 == 1 else prev["batter"]
                assert nxt["batter"] == expected_striker
            # The end of each completed over swaps strike.
            by_over: dict[int, list[dict]] = {}
            for d in ds:
                by_over.setdefault(d["over"], []).append(d)
            for over, balls in by_over.items():
                last = balls[-1]
                nxt = by_over.get(over + 1)
                if not nxt or last["wicket"] or last["outcome"] in ("FOUR", "SIX", "BYES", "WIDE", "NOBALL"):
                    continue
                if last["outcome"] in ("DOT", "TWO"):
                    assert nxt[0]["batter"] == last["non_striker"]


def test_free_hit_follows_no_ball_and_protects_batter(engine, catalog):
    setup = _setup(catalog)
    params = EngineParams(extras_scale=2.0)
    seen_free_hit = attacking = 0
    for seed in range(60):
        for inn in engine.simulate(setup, params, seed=seed)["innings"]:
            ds = inn["deliveries"]
            for prev, cur in zip(ds, ds[1:], strict=False):
                if prev["outcome"] == "NOBALL":
                    assert cur["free_hit"]
                if cur["free_hit"]:
                    seen_free_hit += 1
                    attacking += cur["intent"] == "attack"
                    if cur["wicket"]:
                        assert cur["wicket"]["kind"] == "run out"
    assert seen_free_hit > 20
    assert attacking / seen_free_hit > 0.8  # strongly favoured, still probabilistic


def test_probabilities_are_valid(catalog, engine):
    rules = FORMATS["T20"]
    model = OutcomeModel(catalog.formats["T20"], rules, EngineParams())
    from random import Random

    from out_engine.sim.model import build_player

    profs = list(catalog.profiles.values())[:40]
    players = [build_player(p, EngineParams(), "balanced", Random(1)) for p in profs if p["format"] == "T20"]
    for bat in players[:8]:
        for bowl in players[8:16]:
            for over in (0, 10, 19):
                for band in range(len(rules.settle_bands)):
                    for intent in range(3):
                        for free_hit in (False, True):
                            p = model.legal_distribution(over, band, model.pair(bat, bowl), intent, free_hit)
                            assert len(p) == N_OUTCOMES
                            assert all(x >= 0 for x in p)
                            assert abs(sum(p) - 1) < 1e-9
    for z in (-2, 0, 2.5):
        assert abs(sum(model.intent_probs(z)) - 1) < 1e-12


def test_invalid_setups_return_structured_errors(engine, catalog):
    good = catalog.squad("t20wc-2024", "India")["xi"]
    odi = catalog.squad("odiwc-2023", "India", format="ODI")["xi"]
    cases = [
        (good[:10], good, "team_a.players"),
        (["nope"] + good[1:], good, "team_a.players[0]"),
        (good, odi, "team_b.players[0]"),
        ([good[0]] * 11, good, "team_a.players[1]"),
    ]
    for a, b, field in cases:
        with pytest.raises(SetupError) as err:
            engine.simulate(MatchSetup(team_a=TeamSetup(players=a), team_b=TeamSetup(players=b)), seed=1)
        assert any(i["field"] == field for i in err.value.issues), err.value.issues


def test_odi_format_runs(engine, catalog):
    m = engine.simulate(_setup(catalog, "ODI", ("odiwc-2023", "India"), ("odiwc-2023", "Australia")), seed=5)
    for inn in m["innings"]:
        assert inn["legal_balls"] <= 300
        assert all(b["balls"] <= 60 for b in inn["bowling"])


def test_same_person_cannot_play_for_both_teams_in_any_version(engine, catalog):
    india_2024 = catalog.squad("t20wc-2024", "India")["xi"]
    kohli_2016 = next(
        p["id"]
        for p in catalog.profiles.values()
        if p["name"] == "V Kohli" and p["snapshot_id"] == "t20-2016" and p["format"] == "T20"
    )
    other = list(catalog.squad("t20wc-2024", "England")["xi"])
    other[0] = kohli_2016
    with pytest.raises(SetupError) as err:
        engine.simulate(MatchSetup(team_a=TeamSetup(players=india_2024), team_b=TeamSetup(players=other)), seed=1)
    assert any(i["field"] == "team_b.players[0]" and "other team" in i["message"] for i in err.value.issues)


def _first_tie(engine, setup, seeds=range(3000)):
    for seed in seeds:
        if engine.simulate(setup, seed=seed, record_deliveries=False)["super_overs"]:
            return seed
    pytest.fail("no tie found")


def test_ties_are_settled_by_super_overs(engine, catalog):
    sq = {s["team"]: s for s in catalog.squads if s["snapshot_id"] == "t20wc-2024" and s["format"] == "T20"}
    setup = MatchSetup(
        format="T20", team_a=TeamSetup(players=sq["India"]["xi"]), team_b=TeamSetup(players=sq["South Africa"]["xi"])
    )
    seed = _first_tie(engine, setup)
    m = engine.simulate(setup, seed=seed)
    inn1, inn2 = m["innings"]
    assert inn1["runs"] == inn2["runs"] and m["result"]["type"] in ("super_over", "tie")
    for k, (a, b) in enumerate(m["super_overs"]):
        # The side that batted second bats first; the order swaps for each further super over.
        assert a["batting_key"] == (inn2 if k % 2 == 0 else inn1)["batting_key"]
        assert b["target"] == a["runs"] + 1
        for inn in (a, b):
            assert inn["legal_balls"] <= 6 and inn["wickets"] <= 2
            assert len(inn["batting"]) == 3 and len(inn["bowling"]) == 1
    if m["result"]["type"] == "super_over":
        last = m["super_overs"][-1]
        best = max(last, key=lambda i: i["runs"])
        assert m["result"]["winner_key"] == best["batting_key"]
    # Switched off: a plain tie, and the match itself is unchanged.
    off = engine.simulate(setup.model_copy(update={"super_over": False}), seed=seed)
    assert off["result"]["type"] == "tie" and off["super_overs"] == []
    assert off["innings"] == engine.simulate(setup, seed=seed)["innings"]
