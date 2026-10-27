"""The ball-by-ball match simulator.

Pipeline per match (vision §5.2): load setup and profiles → build per-match players (skill
weights, pitch, form) → toss → for each innings, for each delivery: evaluate situation →
sample intent → extras check → outcome distribution → sample → apply cricket rules → update
state → emit event → until overs, all out or target reached → result.

Everything runs in memory from the catalog; no I/O happens inside the delivery loop.
"""

import random
from dataclasses import dataclass, field

from out_engine import ENGINE_VERSION
from out_engine.catalog import Catalog
from out_engine.sim.captain import Captain
from out_engine.sim.constants import (
    FREE_HIT_Z,
    INTENTS,
    KEEPER_CATCH_SHARE,
    MAX_SUPER_OVERS,
    POTM_WICKET_VALUE,
    SUPER_OVER_BATTERS,
    SUPER_OVER_Z,
)
from out_engine.sim.model import OutcomeModel, SimPlayer, build_player, sample, sample_dict
from out_engine.sim.outcomes import BAT_RUNS, BYES, LEGAL_OUTCOMES, RUN_OUT, SIX, WICKET
from out_engine.sim.params import EngineParams
from out_engine.sim.rules import FORMATS, FormatRules
from out_engine.sim.setup import MatchSetup, TeamSetup


class SetupError(ValueError):
    """Invalid match setup. `issues` is a list of {"field", "message"} dicts."""

    def __init__(self, issues: list[dict]):
        super().__init__("; ".join(f"{i['field']}: {i['message']}" for i in issues))
        self.issues = issues


@dataclass
class BatCard:
    order: int
    runs: int = 0
    balls: int = 0
    fours: int = 0
    sixes: int = 0
    batted: bool = False
    out: str | None = None


@dataclass
class BowlCard:
    balls: int = 0
    runs: int = 0
    wickets: int = 0
    maidens: int = 0
    wides: int = 0
    noballs: int = 0
    dots: int = 0


@dataclass
class Team:
    key: str  # 'a' | 'b'
    name: str
    players: list[SimPlayer]
    keeper: SimPlayer | None


@dataclass
class InningsResult:
    summary: dict
    bat_cards: dict[str, BatCard] = field(default_factory=dict)
    bowl_cards: dict[str, BowlCard] = field(default_factory=dict)


def _short(name: str) -> str:
    return name


def _overs(balls: int, per_over: int = 6) -> str:
    return f"{balls // per_over}.{balls % per_over}"


class Engine:
    def __init__(self, catalog: Catalog):
        self.catalog = catalog

    # ------------------------------------------------------------------ validation
    def validate(self, setup: MatchSetup, profiles: dict[str, dict] | None = None) -> None:
        if profiles is None:
            profiles = self.catalog.profiles
        issues: list[dict] = []
        if setup.format not in self.catalog.formats:
            issues.append({"field": "format", "message": f"no profiles available for {setup.format}"})
        people_by_side: dict[str, set[str]] = {}
        for side in ("team_a", "team_b"):
            team: TeamSetup = getattr(setup, side)
            if len(team.players) != 11:
                issues.append({"field": f"{side}.players", "message": f"expected 11 players, got {len(team.players)}"})
            seen_people: set[str] = set()
            for i, pid in enumerate(team.players):
                prof = profiles.get(pid)
                if prof is None:
                    issues.append({"field": f"{side}.players[{i}]", "message": f"unknown profile id {pid!r}"})
                    continue
                if prof["format"] != setup.format:
                    issues.append(
                        {
                            "field": f"{side}.players[{i}]",
                            "message": f"{pid} is a {prof['format']} profile, match is {setup.format}",
                        }
                    )
                if prof["player_id"] in seen_people:
                    issues.append(
                        {"field": f"{side}.players[{i}]", "message": f"{prof['name']} appears twice in the same team"}
                    )
                seen_people.add(prof["player_id"])
            people_by_side[side] = seen_people
            if team.keeper is not None and team.keeper not in team.players:
                issues.append({"field": f"{side}.keeper", "message": "keeper must be one of the team's players"})
        # Every version of a person is the same person: once one team has them, the other can't.
        for i, pid in enumerate(setup.team_b.players):
            prof = profiles.get(pid)
            if prof and prof["player_id"] in people_by_side.get("team_a", set()):
                issues.append(
                    {
                        "field": f"team_b.players[{i}]",
                        "message": f"{prof['name']} is already in the other team (in some version)",
                    }
                )
        if issues:
            raise SetupError(issues)

    # ------------------------------------------------------------------ public API
    def simulate(
        self,
        setup: MatchSetup,
        params: EngineParams | None = None,
        seed: int | None = None,
        record_deliveries: bool = True,
        debug: bool = False,
        model: OutcomeModel | None = None,
        profiles: dict[str, dict] | None = None,
    ) -> dict:
        if profiles is None:
            profiles = self.catalog.profiles
        self.validate(setup, profiles)
        params = params or EngineParams()
        if seed is None:
            seed = random.SystemRandom().randrange(2**31)
        rng = random.Random(seed)
        rules = FORMATS[setup.format]
        tables = self.catalog.formats[setup.format]
        model = model or OutcomeModel(tables, rules, params)
        conditions = model.start_match(rng)  # per-match cache + match-day conditions
        teams = [
            self._team("a", setup.team_a, setup, params, rng, profiles),
            self._team("b", setup.team_b, setup, params, rng, profiles),
        ]

        toss_winner = setup.toss_winner or rng.choice(["a", "b"])
        decision = setup.toss_decision or rng.choice(["bat", "field"])
        tw = teams[0] if toss_winner == "a" else teams[1]
        other = teams[1] if tw is teams[0] else teams[0]
        first, second = (tw, other) if decision == "bat" else (other, tw)

        inn1 = self._innings(rng, model, rules, tables, params, first, second, None, record_deliveries, debug, 1)
        target = inn1.summary["runs"] + 1
        inn2 = self._innings(rng, model, rules, tables, params, second, first, target, record_deliveries, debug, 2)
        super_overs: list[list[InningsResult]] = []
        if inn1.summary["runs"] == inn2.summary["runs"] and setup.super_over:
            super_overs = self._super_overs(rng, model, rules, tables, params, first, second, record_deliveries, debug)
        result = self._result(rules, first, second, inn1, inn2, super_overs)
        return {
            "engine_version": ENGINE_VERSION,
            "bundle_version": self.catalog.version,
            "seed": seed,
            "format": setup.format,
            "pitch": setup.pitch,
            "conditions": round(conditions, 3),
            "params": params.model_dump(),
            "teams": [self._team_summary(t) for t in teams],
            "toss": {"winner": tw.name, "winner_key": tw.key, "decision": decision},
            "innings": [inn1.summary, inn2.summary],
            "super_overs": [[inn.summary for inn in pair] for pair in super_overs],
            "result": result,
            "player_of_match": self._player_of_match(setup.format, teams, [inn1, inn2], result),
        }

    # ------------------------------------------------------------------ helpers
    def _team(
        self,
        key: str,
        team: TeamSetup,
        setup: MatchSetup,
        params: EngineParams,
        rng: random.Random,
        profile_catalog: dict[str, dict],
    ) -> Team:
        profiles = [profile_catalog[pid] for pid in team.players]
        players = [build_player(p, params, setup.pitch, rng) for p in profiles]
        keeper = None
        if team.keeper:
            keeper = next(p for p in players if p.profile_id == team.keeper)
        else:
            keeper = next((p for p in players if p.is_keeper), None)
        teams_named = {p["team"] for p in profiles}
        default_name = profiles[0]["team"] if len(teams_named) == 1 else f"Team {key.upper()}"
        return Team(key=key, name=team.name or default_name, players=players, keeper=keeper)

    @staticmethod
    def _team_summary(t: Team) -> dict:
        return {
            "key": t.key,
            "name": t.name,
            "keeper": t.keeper.profile_id if t.keeper else None,
            "players": [
                {"profile_id": p.profile_id, "name": p.name, "role": p.role, "form": p.form} for p in t.players
            ],
        }

    def _dismissal(
        self, rng: random.Random, tables: dict, bowler: SimPlayer, fielding: Team
    ) -> tuple[str, SimPlayer | None]:
        mix = dict(tables["dismissal_mix"][bowler.bowling_type])
        if fielding.keeper is None:
            mix.pop("stumped", None)
        u = rng.random() * sum(mix.values())
        acc, kind = 0.0, "caught"
        for k, v in mix.items():
            acc += v
            if u < acc:
                kind = k
                break
        fielder = None
        if kind == "caught":
            if (
                fielding.keeper is not None
                and fielding.keeper is not bowler
                and rng.random() < KEEPER_CATCH_SHARE[bowler.bowling_type]
            ):
                fielder = fielding.keeper
            else:
                pool = [p for p in fielding.players if p is not bowler and p is not fielding.keeper] or fielding.players
                fielder = rng.choice(pool)
        elif kind == "stumped":
            fielder = fielding.keeper
        return kind, fielder

    @staticmethod
    def _how_out(kind: str, bowler: SimPlayer, fielder: SimPlayer | None, keeper: SimPlayer | None) -> str:
        b = _short(bowler.name)
        f = _short(fielder.name) if fielder else ""
        if fielder is not None and fielder is keeper:
            f = "†" + f
        return {
            "bowled": f"b {b}",
            "caught": f"c {f} b {b}",
            "caught and bowled": f"c & b {b}",
            "lbw": f"lbw b {b}",
            "stumped": f"st {f} b {b}",
            "hit wicket": f"hit wicket b {b}",
            "run out": f"run out ({f})",
        }.get(kind, kind)

    # ------------------------------------------------------------------ the innings loop
    def _innings(
        self,
        rng: random.Random,
        model: OutcomeModel,
        rules: FormatRules,
        tables: dict,
        params: EngineParams,
        batting: Team,
        bowling: Team,
        target: int | None,
        record: bool,
        debug: bool,
        number: int,
        order: list[SimPlayer] | None = None,
        bowlers: list[SimPlayer] | None = None,
        context_over: int | None = None,
        fixed_z: float | None = None,
    ) -> InningsResult:
        """One innings. A super over passes its three batters (`order`), its bowler, the match over whose
        conditions it is played in (`context_over`) and a fixed all-out-attack intent (`fixed_z`)."""
        extras_dist = tables["extras"]
        order = order or batting.players
        all_out = len(order) - 1  # 10 wickets, or 2 in a super over
        bat_cards = {p.profile_id: BatCard(order=i) for i, p in enumerate(order)}
        bowl_cards: dict[str, BowlCard] = {}
        captain = Captain(bowlers or bowling.players, rules, rng, params.captain_temperature)
        striker, non_striker = order[0], order[1]
        bat_cards[striker.profile_id].batted = True
        bat_cards[non_striker.profile_id].batted = True
        next_in = 2
        score = wickets = legal = 0
        extras = {"byes": 0, "legbyes": 0, "wides": 0, "noballs": 0}
        fours = sixes = dots = 0
        free_hit = False
        fow: list[dict] = []
        overs_summary: list[dict] = []
        deliveries: list[dict] = []
        dismissals: dict[str, int] = {}
        phases = {name: {"runs": 0, "balls": 0, "wickets": 0} for name in ("powerplay", "middle", "death")}
        last_bowler: str | None = None
        done = False
        balls_per_over = rules.balls_per_over

        for over in range(rules.overs):
            bowler = captain.choose(over, last_bowler)
            bc = bowl_cards.setdefault(bowler.profile_id, BowlCard())
            phase = phases[rules.phase(over)]
            ctx = over if context_over is None else context_over  # the over whose base rates apply
            legal_in_over = seq = over_runs = over_conceded = over_wickets = 0
            while legal_in_over < balls_per_over:
                seq += 1
                card = bat_cards[striker.profile_id]
                band = rules.settle_band(card.balls)
                if free_hit:
                    z = FREE_HIT_Z
                elif fixed_z is not None:
                    z = fixed_z
                else:
                    z = model.situation_z(over, wickets, score, legal, target)
                ip = model.intent_probs(z)
                intent = sample(rng, ip)
                p_wide, p_nb = model.extras_probs(ctx, bowler)
                u = rng.random()
                was_free_hit = free_hit
                batter_before, non_striker_before = striker, non_striker
                outcome = "DOT"
                runs = bat_runs = 0
                extra_ev: dict | None = None
                wicket_ev: dict | None = None
                probs: list[float] | None = None

                if u < p_wide:
                    outcome = "WIDE"
                    extra = sample_dict(rng, extras_dist["wide_extra_runs"])
                    runs = 1 + extra
                    extras["wides"] += runs
                    bc.runs += runs
                    bc.wides += 1
                    over_conceded += runs
                    extra_ev = {"type": "wide", "runs": runs}
                    if extra % 2 == 1:
                        striker, non_striker = non_striker, striker
                elif u < p_wide + p_nb:
                    outcome = "NOBALL"
                    probs = model.legal_distribution(ctx, band, model.pair(striker, bowler), intent, True)
                    o = sample(rng, probs)
                    if o > SIX:  # no dismissals / byes modelled off a no-ball
                        o = 0
                    bat_runs = BAT_RUNS[o]
                    runs = 1 + bat_runs
                    extras["noballs"] += 1
                    card.runs += bat_runs
                    card.balls += 1
                    if bat_runs == 4:
                        card.fours += 1
                        fours += 1
                    elif bat_runs == 6:
                        card.sixes += 1
                        sixes += 1
                    bc.runs += runs
                    bc.noballs += 1
                    over_conceded += runs
                    extra_ev = {"type": "noball", "runs": 1}
                    if bat_runs % 2 == 1:
                        striker, non_striker = non_striker, striker
                else:
                    probs = model.legal_distribution(ctx, band, model.pair(striker, bowler), intent, free_hit)
                    o = sample(rng, probs)
                    outcome = LEGAL_OUTCOMES[o]
                    legal += 1
                    legal_in_over += 1
                    phase["balls"] += 1
                    card.balls += 1
                    bc.balls += 1
                    if o <= SIX:
                        bat_runs = runs = BAT_RUNS[o]
                        card.runs += runs
                        bc.runs += runs
                        over_conceded += runs
                        if runs == 0:
                            dots += 1
                            bc.dots += 1
                        elif runs == 4:
                            card.fours += 1
                            fours += 1
                        elif runs == 6:
                            card.sixes += 1
                            sixes += 1
                        if runs % 2 == 1:
                            striker, non_striker = non_striker, striker
                    elif o == BYES:
                        runs = sample_dict(rng, extras_dist["bye_runs"])
                        kind = "legbyes" if rng.random() < extras_dist["legbye_share"] else "byes"
                        extras[kind] += runs
                        bc.dots += 1
                        extra_ev = {"type": kind[:-1], "runs": runs}
                        if runs % 2 == 1:
                            striker, non_striker = non_striker, striker
                    elif o == WICKET:
                        kind, fielder = self._dismissal(rng, tables, bowler, bowling)
                        text = self._how_out(kind, bowler, fielder, bowling.keeper)
                        card.out = text
                        bc.wickets += 1
                        bc.dots += 1
                        dots += 1
                        wickets += 1
                        over_wickets += 1
                        phase["wickets"] += 1
                        dismissals[kind] = dismissals.get(kind, 0) + 1
                        wicket_ev = {
                            "kind": kind,
                            "player_out": striker.profile_id,
                            "fielder": fielder.profile_id if fielder else None,
                            "text": text,
                        }
                        fow.append(
                            {
                                "wicket": wickets,
                                "score": score,
                                "over": _overs(legal, balls_per_over),
                                "player_out": striker.profile_id,
                                "name": striker.name,
                            }
                        )
                        if next_in < len(order):
                            striker = order[next_in]
                            bat_cards[striker.profile_id].batted = True
                            next_in += 1
                    else:  # RUN_OUT
                        runs = bat_runs = sample_dict(rng, extras_dist["run_out_runs"])
                        card.runs += runs
                        bc.runs += runs
                        over_conceded += runs
                        out_player = striker if rng.random() < extras_dist["run_out_striker_share"] else non_striker
                        if runs % 2 == 1:
                            striker, non_striker = non_striker, striker
                        fielder = rng.choice(bowling.players)
                        text = self._how_out("run out", bowler, fielder, bowling.keeper)
                        bat_cards[out_player.profile_id].out = text
                        wickets += 1
                        over_wickets += 1
                        phase["wickets"] += 1
                        dismissals["run out"] = dismissals.get("run out", 0) + 1
                        wicket_ev = {
                            "kind": "run out",
                            "player_out": out_player.profile_id,
                            "fielder": fielder.profile_id,
                            "text": text,
                        }
                        fow.append(
                            {
                                "wicket": wickets,
                                "score": score + runs,
                                "over": _overs(legal, balls_per_over),
                                "player_out": out_player.profile_id,
                                "name": out_player.name,
                            }
                        )
                        if next_in < len(order):
                            incoming = order[next_in]
                            bat_cards[incoming.profile_id].batted = True
                            next_in += 1
                            if out_player is striker:
                                striker = incoming
                            else:
                                non_striker = incoming
                    free_hit = False

                if outcome == "NOBALL" and rules.free_hit_on_no_ball:
                    free_hit = True
                score += runs
                over_runs += runs
                phase["runs"] += runs

                if record:
                    ev = {
                        "innings": number,
                        "over": over,
                        "ball": legal_in_over,
                        "seq": seq,
                        # Scorecard notation: extras are shown against the upcoming legal ball.
                        "label": f"{over}.{legal_in_over if outcome not in ('WIDE', 'NOBALL') else legal_in_over + 1}",
                        "bowler": bowler.profile_id,
                        "batter": batter_before.profile_id,
                        "non_striker": non_striker_before.profile_id,
                        "intent": INTENTS[intent],
                        "outcome": outcome,
                        "runs": runs,
                        "batter_runs": bat_runs,
                        "extras": extra_ev,
                        "wicket": wicket_ev,
                        "free_hit": was_free_hit,
                        "score": score,
                        "wickets": wickets,
                        "commentary": _commentary(bowler, batter_before, outcome, runs, bat_runs, extra_ev, wicket_ev),
                    }
                    if debug:
                        ev["debug"] = {
                            "situation_z": round(z, 3),
                            "intent_probs": {INTENTS[i]: round(x, 3) for i, x in enumerate(ip)},
                            "p_wide": round(p_wide, 4),
                            "p_noball": round(p_nb, 4),
                            "settle_band": band,
                            "probs": {LEGAL_OUTCOMES[i]: round(x, 4) for i, x in enumerate(probs)} if probs else None,
                        }
                    deliveries.append(ev)

                if wickets >= all_out or (target is not None and score >= target):
                    done = True
                    break
            if legal_in_over == balls_per_over and over_conceded == 0:
                bc.maidens += 1
            overs_summary.append(
                {
                    "over": over + 1,
                    "runs": over_runs,
                    "wickets": over_wickets,
                    "bowler": bowler.profile_id,
                    "score": score,
                    "wickets_total": wickets,
                }
            )
            last_bowler = bowler.profile_id
            if done:
                break
            striker, non_striker = non_striker, striker

        total_extras = sum(extras.values())
        summary = {
            "number": number,
            "batting_team": batting.name,
            "batting_key": batting.key,
            "bowling_team": bowling.name,
            "bowling_key": bowling.key,
            "runs": score,
            "wickets": wickets,
            "legal_balls": legal,
            "overs": _overs(legal, balls_per_over),
            "run_rate": round(6 * score / legal, 2) if legal else 0.0,
            "target": target,
            "extras": {**extras, "total": total_extras},
            "fours": fours,
            "sixes": sixes,
            "dots": dots,
            "dismissals": dismissals,
            "phases": phases,
            "batting": [
                {
                    "profile_id": p.profile_id,
                    "name": p.name,
                    "runs": c.runs,
                    "balls": c.balls,
                    "fours": c.fours,
                    "sixes": c.sixes,
                    "strike_rate": round(100 * c.runs / c.balls, 1) if c.balls else None,
                    "how_out": c.out or ("not out" if c.batted else "did not bat"),
                    "not_out": c.batted and c.out is None,
                    "did_not_bat": not c.batted,
                }
                for p in order
                for c in [bat_cards[p.profile_id]]
            ],
            "bowling": [
                {
                    "profile_id": pid,
                    "name": next(p.name for p in bowling.players if p.profile_id == pid),
                    "overs": _overs(c.balls, balls_per_over),
                    "balls": c.balls,
                    "maidens": c.maidens,
                    "runs": c.runs,
                    "wickets": c.wickets,
                    "economy": round(6 * c.runs / c.balls, 2) if c.balls else None,
                    "wides": c.wides,
                    "noballs": c.noballs,
                    "dots": c.dots,
                }
                for pid, c in bowl_cards.items()
            ],
            "fall_of_wickets": fow,
            "overs_summary": overs_summary,
        }
        if record:
            summary["deliveries"] = deliveries
        return InningsResult(summary=summary, bat_cards=bat_cards, bowl_cards=bowl_cards)

    # ------------------------------------------------------------------ super overs
    def _super_overs(
        self,
        rng: random.Random,
        model: OutcomeModel,
        rules: FormatRules,
        tables: dict,
        params: EngineParams,
        first: Team,
        second: Team,
        record: bool,
        debug: bool,
    ) -> list[list[InningsResult]]:
        """ICC super overs for a tied match: one over each, three batters (two wickets end it), the side that
        batted second in the match bats first. Tied again: another super over, with the order swapped, no
        batter dismissed in an earlier super over and not the previous super over's bowler. Played in the
        conditions of the match's last over, with batters attacking every ball."""
        so_rules = FormatRules(
            "Super over",
            overs=1,
            max_overs_per_bowler=1,
            powerplay_overs=0,
            death_start=0,
            settle_bands=rules.settle_bands,
        )
        dismissed: dict[str, set[str]] = {first.key: set(), second.key: set()}
        last_bowler: dict[str, str] = {}
        rounds: list[list[InningsResult]] = []
        for n in range(MAX_SUPER_OVERS):
            bat_first = second if n % 2 == 0 else first
            pair: list[InningsResult] = []
            for batting in (bat_first, first if bat_first is second else second):
                bowling = first if batting is second else second
                target = pair[0].summary["runs"] + 1 if pair else None
                order = self._super_over_batters(batting, dismissed[batting.key])
                bowler = self._super_over_bowler(bowling, last_bowler.get(bowling.key))
                inn = self._innings(
                    rng,
                    model,
                    so_rules,
                    tables,
                    params,
                    batting,
                    bowling,
                    target,
                    record,
                    debug,
                    3 + 2 * n + len(pair),
                    order=order,
                    bowlers=[bowler],
                    context_over=rules.overs - 1,
                    fixed_z=SUPER_OVER_Z,
                )
                dismissed[batting.key] |= {pid for pid, card in inn.bat_cards.items() if card.out}
                last_bowler[bowling.key] = bowler.profile_id
                pair.append(inn)
            rounds.append(pair)
            if pair[0].summary["runs"] != pair[1].summary["runs"]:
                break
        return rounds

    def _super_over_batters(self, team: Team, dismissed: set[str]) -> list[SimPlayer]:
        rating = {p.profile_id: self.catalog.profiles[p.profile_id]["ratings"]["batting"] for p in team.players}
        eligible = [p for p in team.players if p.profile_id not in dismissed] or team.players
        return sorted(eligible, key=lambda p: -rating[p.profile_id])[:SUPER_OVER_BATTERS]

    def _super_over_bowler(self, team: Team, previous: str | None) -> SimPlayer:
        options = [p for p in team.players if p.profile_id != previous] or team.players
        return max(options, key=lambda p: p.bowl_rating)

    # ------------------------------------------------------------------ result
    @staticmethod
    def _result(
        rules: FormatRules,
        first: Team,
        second: Team,
        inn1: InningsResult,
        inn2: InningsResult,
        super_overs: list[list[InningsResult]],
    ) -> dict:
        r1, r2 = inn1.summary["runs"], inn2.summary["runs"]
        if r1 == r2 and super_overs:
            last = super_overs[-1]
            s1, s2 = last[0].summary, last[1].summary
            if s1["runs"] != s2["runs"]:
                won = s1 if s1["runs"] > s2["runs"] else s2
                winner = first if won["batting_key"] == first.key else second
                which = "the super over" if len(super_overs) == 1 else f"super over number {len(super_overs)}"
                return {
                    "winner": winner.name,
                    "winner_key": winner.key,
                    "type": "super_over",
                    "margin": None,
                    "balls_remaining": None,
                    "text": f"Match tied; {winner.name} won {which}",
                }
        if r2 > r1:
            wk = 10 - inn2.summary["wickets"]
            balls_left = rules.overs * rules.balls_per_over - inn2.summary["legal_balls"]
            return {
                "winner": second.name,
                "winner_key": second.key,
                "type": "wickets",
                "margin": wk,
                "balls_remaining": balls_left,
                "text": f"{second.name} won by {wk} wicket{'s' if wk != 1 else ''} ({balls_left} balls left)",
            }
        if r1 > r2:
            margin = r1 - r2
            return {
                "winner": first.name,
                "winner_key": first.key,
                "type": "runs",
                "margin": margin,
                "balls_remaining": None,
                "text": f"{first.name} won by {margin} run{'s' if margin != 1 else ''}",
            }
        return {
            "winner": None,
            "winner_key": None,
            "type": "tie",
            "margin": 0,
            "balls_remaining": None,
            "text": "Match tied",
        }

    @staticmethod
    def _player_of_match(fmt: str, teams: list[Team], innings: list[InningsResult], result: dict) -> dict | None:
        value = POTM_WICKET_VALUE[fmt]
        candidates = [t for t in teams if result["winner_key"] in (None, t.key)]
        best: dict | None = None
        best_impact = -1
        for t in candidates:
            for p in t.players:
                runs = sum(i.bat_cards[p.profile_id].runs for i in innings if p.profile_id in i.bat_cards)
                wkts = sum(i.bowl_cards[p.profile_id].wickets for i in innings if p.profile_id in i.bowl_cards)
                impact = runs + value * wkts
                if impact > best_impact:
                    best_impact = impact
                    best = {
                        "profile_id": p.profile_id,
                        "name": p.name,
                        "team": t.name,
                        "runs": runs,
                        "wickets": wkts,
                        "impact": impact,
                    }
        return best


def _commentary(
    bowler: SimPlayer,
    batter: SimPlayer,
    outcome: str,
    runs: int,
    bat_runs: int,
    extra: dict | None,
    wicket: dict | None,
) -> str:
    lead = f"{bowler.name} to {batter.name}"
    if wicket:
        return f"{lead}, OUT! {wicket['text']}"
    if outcome == "WIDE":
        return f"{lead}, wide" + (f" ({runs} runs)" if runs > 1 else "")
    if outcome == "NOBALL":
        return f"{lead}, no ball" + (f", {bat_runs} off the bat" if bat_runs else "")
    if outcome == "BYES" and extra:
        label = "leg bye" if extra["type"] == "legbye" else "bye"
        return f"{lead}, {runs} {label}{'s' if runs > 1 else ''}"
    return f"{lead}, " + {0: "no run", 1: "1 run", 2: "2 runs", 3: "3 runs", 4: "FOUR", 6: "SIX"}.get(
        runs, f"{runs} runs"
    )


__all__ = ["RUN_OUT", "Engine", "SetupError"]
