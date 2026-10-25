"""Normalize Cricsheet match JSON into the warehouse.

Idempotency: each match is keyed by its Cricsheet id and the SHA-256 of its source file.
  * same id, same hash      -> unchanged (skipped)
  * same id, different hash -> replaced (Cricsheet published a revision)
  * new id                  -> inserted
Each match is written inside its own savepoint, so one bad file cannot corrupt others.
"""

import csv
import hashlib
import json
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from zipfile import ZipFile

from sqlalchemy import delete, func, insert, select, text, update
from sqlalchemy.orm import Session

from out_engine.warehouse.models import (
    Delivery,
    IngestionError,
    IngestionRun,
    Innings,
    Match,
    MatchPlayer,
    Player,
    PlayerMatchStats,
    Team,
    Venue,
    Wicket,
)

# Dismissals credited to the bowler. Everything else (run out, retired, obstructing...) is not.
BOWLER_CREDITED = {"bowled", "caught", "caught and bowled", "lbw", "stumped", "hit wicket"}


class ParseError(ValueError):
    pass


@dataclass
class ParsedMatch:
    match_id: int
    sha256: str
    meta: dict
    info: dict
    people: dict[str, str]  # name -> registry id (players only)
    innings: list[dict] = field(default_factory=list)


def parse_match(match_id: int, raw: bytes) -> ParsedMatch:
    """Validate and lightly normalize one Cricsheet JSON document. Pure function."""
    try:
        doc = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ParseError(f"invalid JSON: {exc}") from exc
    info = doc.get("info")
    if not info:
        raise ParseError("missing info block")
    for key in ("teams", "dates", "match_type", "gender", "players", "registry"):
        if key not in info:
            raise ParseError(f"missing info.{key}")
    registry = info["registry"].get("people", {})
    player_names = {n for team in info["players"].values() for n in team}

    innings_out = []
    for number, inn in enumerate(doc.get("innings", []), start=1):
        team = inn.get("team")
        if team not in info["teams"]:
            raise ParseError(f"innings {number}: unknown batting team {team!r}")
        deliveries = []
        for over in inn.get("overs", []):
            for seq, d in enumerate(over["deliveries"], start=1):
                for role in ("batter", "bowler", "non_striker"):
                    if d[role] not in registry:
                        raise ParseError(f"innings {number} over {over['over']}: {d[role]!r} not in registry")
                    player_names.add(d[role])
                extras = d.get("extras", {})
                wickets = []
                for w in d.get("wickets", []):
                    if w["player_out"] not in registry:
                        raise ParseError(f"player_out {w['player_out']!r} not in registry")
                    player_names.add(w["player_out"])
                    fielders = []
                    for f in w.get("fielders", []):
                        name = f.get("name")
                        fid = registry.get(name) if name else None
                        if fid:
                            player_names.add(name)
                        fielders.append({"id": fid, "name": name, "substitute": bool(f.get("substitute"))})
                    wickets.append(
                        {
                            "player_out": registry[w["player_out"]],
                            "kind": w["kind"],
                            "fielders": fielders or None,
                            "bowler_credited": w["kind"] in BOWLER_CREDITED,
                        }
                    )
                runs = d["runs"]
                expected_total = runs["batter"] + runs["extras"]
                if runs["total"] != expected_total:
                    raise ParseError(f"runs.total {runs['total']} != batter+extras {expected_total}")
                if sum(extras.values()) != runs["extras"]:
                    raise ParseError(f"extras breakdown {extras} != runs.extras {runs['extras']}")
                deliveries.append(
                    {
                        "over_number": over["over"],
                        "sequence": seq,
                        "batter_id": registry[d["batter"]],
                        "non_striker_id": registry[d["non_striker"]],
                        "bowler_id": registry[d["bowler"]],
                        "runs_batter": runs["batter"],
                        "runs_extras": runs["extras"],
                        "runs_total": runs["total"],
                        "non_boundary": bool(runs.get("non_boundary", False)),
                        "extras_wides": extras.get("wides", 0),
                        "extras_noballs": extras.get("noballs", 0),
                        "extras_byes": extras.get("byes", 0),
                        "extras_legbyes": extras.get("legbyes", 0),
                        "extras_penalty": extras.get("penalty", 0),
                        "is_legal": not extras.get("wides") and not extras.get("noballs"),
                        "wickets": wickets,
                    }
                )
        target = inn.get("target", {})
        penalty = inn.get("penalty_runs", {})
        innings_out.append(
            {
                "innings_number": number,
                "team": team,
                "is_super_over": bool(inn.get("super_over", False)),
                "target_runs": target.get("runs"),
                "target_overs": target.get("overs"),
                "declared": bool(inn.get("declared", False)),
                "forfeited": bool(inn.get("forfeited", False)),
                "penalty_runs_pre": penalty.get("pre", 0),
                "penalty_runs_post": penalty.get("post", 0),
                "absent_hurt": inn.get("absent_hurt"),
                "deliveries": deliveries,
            }
        )

    people = {}
    for name in player_names:
        if name not in registry:
            raise ParseError(f"player {name!r} not in registry")
        people[name] = registry[name]
    return ParsedMatch(
        match_id=match_id,
        sha256=hashlib.sha256(raw).hexdigest(),
        meta=doc.get("meta", {}),
        info=info,
        people=people,
        innings=innings_out,
    )


class _Lookups:
    """In-memory caches for teams, venues and known players during one ingestion run."""

    def __init__(self, session: Session):
        self.session = session
        self.teams = {name: tid for tid, name in session.execute(select(Team.id, Team.name))}
        self.venues = {
            (name, city): vid for vid, name, city in session.execute(select(Venue.id, Venue.name, Venue.city))
        }
        self.players = set(session.scalars(select(Player.id)))

    def team(self, name: str) -> int:
        if name not in self.teams:
            self.teams[name] = self.session.execute(insert(Team).values(name=name).returning(Team.id)).scalar_one()
        return self.teams[name]

    def venue(self, name: str, city: str) -> int:
        key = (name, city)
        if key not in self.venues:
            self.venues[key] = self.session.execute(
                insert(Venue).values(name=name, city=city).returning(Venue.id)
            ).scalar_one()
        return self.venues[key]

    def ensure_players(self, people: dict[str, str]) -> None:
        # The same id can appear under two names within one file only in malformed data; keep the first.
        rows: list[dict] = []
        seen: set[str] = set()
        for name, pid in people.items():
            if pid not in self.players and pid not in seen:
                seen.add(pid)
                rows.append({"id": pid, "name": name})
        if rows:
            self.session.execute(insert(Player), rows)
            self.players.update(r["id"] for r in rows)


def _write_match(session: Session, lk: _Lookups, pm: ParsedMatch, dataset: str) -> None:
    info = pm.info
    lk.ensure_players(pm.people)
    team_ids = {name: lk.team(name) for name in info["teams"]}
    outcome = info.get("outcome", {})
    by = outcome.get("by", {})
    toss = info.get("toss", {})
    event = info.get("event", {})
    if "winner" in outcome:
        result = "win"
    else:
        result = outcome.get("result", "unknown")
    venue_id = lk.venue(info.get("venue", "Unknown"), info.get("city", "") or "")
    session.execute(
        insert(Match).values(
            id=pm.match_id,
            match_type=info["match_type"],
            match_type_number=info.get("match_type_number"),
            gender=info["gender"],
            team_type=info.get("team_type", "unknown"),
            balls_per_over=info.get("balls_per_over", 6),
            scheduled_overs=info.get("overs"),
            start_date=date.fromisoformat(info["dates"][0]),
            season=str(info.get("season", "")),
            event_name=event.get("name"),
            event_stage=event.get("stage"),
            event_group=str(event["group"]) if "group" in event else None,
            event_match_number=event.get("match_number"),
            venue_id=venue_id,
            team1_id=team_ids[info["teams"][0]],
            team2_id=team_ids[info["teams"][1]],
            toss_winner_id=team_ids.get(toss.get("winner")),
            toss_decision=toss.get("decision"),
            result=result,
            winner_id=team_ids.get(outcome.get("winner")),
            win_by_runs=by.get("runs"),
            win_by_wickets=by.get("wickets"),
            win_method=outcome.get("method"),
            eliminator_id=team_ids.get(outcome.get("eliminator")),
            player_of_match=[pm.people.get(n, n) for n in info.get("player_of_match", [])] or None,
            source_dataset=dataset,
            source_sha256=pm.sha256,
            data_version=str(pm.meta.get("data_version", "")),
            revision=pm.meta.get("revision"),
        )
    )
    mp_rows = {}
    for team, names in info["players"].items():
        for name in names:
            pid = pm.people[name]
            mp_rows[pid] = {"match_id": pm.match_id, "player_id": pid, "team_id": team_ids[team], "name_in_match": name}
    session.execute(insert(MatchPlayer), list(mp_rows.values()))

    for inn in pm.innings:
        batting = team_ids[inn["team"]]
        bowling = next(tid for name, tid in team_ids.items() if tid != batting)
        innings_id = session.execute(
            insert(Innings)
            .values(
                match_id=pm.match_id,
                innings_number=inn["innings_number"],
                batting_team_id=batting,
                bowling_team_id=bowling,
                is_super_over=inn["is_super_over"],
                target_runs=inn["target_runs"],
                target_overs=inn["target_overs"],
                declared=inn["declared"],
                forfeited=inn["forfeited"],
                penalty_runs_pre=inn["penalty_runs_pre"],
                penalty_runs_post=inn["penalty_runs_post"],
                absent_hurt=inn["absent_hurt"],
            )
            .returning(Innings.id)
        ).scalar_one()
        if not inn["deliveries"]:
            continue
        rows = [{k: v for k, v in d.items() if k != "wickets"} | {"innings_id": innings_id} for d in inn["deliveries"]]
        ids = (
            session.execute(insert(Delivery).returning(Delivery.id, sort_by_parameter_order=True), rows).scalars().all()
        )
        wicket_rows = [
            {
                "delivery_id": did,
                "player_out_id": w["player_out"],
                "kind": w["kind"],
                "fielders": w["fielders"],
                "bowler_credited": w["bowler_credited"],
            }
            for did, d in zip(ids, inn["deliveries"], strict=True)
            for w in d["wickets"]
        ]
        if wicket_rows:
            session.execute(insert(Wicket), wicket_rows)


def ingest_archive(
    session: Session, archive: Path, dataset: str, match_type: str, archive_sha256: str | None = None
) -> IngestionRun:
    run = IngestionRun(dataset=dataset, archive_sha256=archive_sha256)
    session.add(run)
    session.flush()
    existing = dict(session.execute(select(Match.id, Match.source_sha256)).all())
    lk = _Lookups(session)
    counts = {"files_seen": 0, "inserted": 0, "replaced": 0, "unchanged": 0, "skipped": 0, "failed": 0}
    skipped_reasons: dict[str, int] = {}
    with ZipFile(archive) as zf:
        names = sorted(n for n in zf.namelist() if n.endswith(".json"))
        for i, name in enumerate(names, start=1):
            counts["files_seen"] += 1
            raw = zf.read(name)
            try:
                match_id = int(Path(name).stem)
            except ValueError:
                counts["skipped"] += 1
                skipped_reasons["non-numeric file name"] = skipped_reasons.get("non-numeric file name", 0) + 1
                continue
            sha = hashlib.sha256(raw).hexdigest()
            if existing.get(match_id) == sha:
                counts["unchanged"] += 1
                continue
            try:
                pm = parse_match(match_id, raw)
                if pm.info["match_type"] != match_type or pm.info["gender"] != "male":
                    reason = f"{pm.info['match_type']}/{pm.info['gender']}"
                    skipped_reasons[reason] = skipped_reasons.get(reason, 0) + 1
                    counts["skipped"] += 1
                    continue
                is_revision = match_id in existing
                with session.begin_nested():
                    if is_revision:
                        session.execute(delete(Match).where(Match.id == match_id))
                    _write_match(session, lk, pm, dataset)
                counts["replaced" if is_revision else "inserted"] += 1
                existing[match_id] = sha
            except Exception as exc:  # recorded, never silently dropped
                counts["failed"] += 1
                session.add(IngestionError(run_id=run.id, file_name=name, error=f"{type(exc).__name__}: {exc}"[:2000]))
                lk = _Lookups(session)  # a rolled-back savepoint may have discarded cached rows
            if i % 250 == 0:
                session.commit()
                print(f"  {dataset}: {i}/{len(names)} files processed", flush=True)
    for key, value in counts.items():
        setattr(run, key, value)
    run.summary = {"skipped_reasons": skipped_reasons}
    run.finished_at = datetime.now(UTC)
    session.commit()
    return run


def refresh_player_names(session: Session) -> None:
    """Set players.name to the name used in each player's most recent match."""
    latest = (
        select(
            MatchPlayer.player_id,
            MatchPlayer.name_in_match,
            func.row_number().over(partition_by=MatchPlayer.player_id, order_by=Match.start_date.desc()).label("rn"),
        )
        .join(Match, Match.id == MatchPlayer.match_id)
        .subquery()
    )
    rows = session.execute(select(latest.c.player_id, latest.c.name_in_match).where(latest.c.rn == 1)).all()
    for pid, name in rows:
        session.execute(update(Player).where(Player.id == pid).values(name=name))
    session.commit()


def apply_people_register(session: Session, people_csv: Path) -> int:
    """Enrich players with unique_name and ESPNcricinfo key from Cricsheet's people register."""
    known = set(session.scalars(select(Player.id)))
    updated = 0
    with people_csv.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row["identifier"] in known:
                session.execute(
                    update(Player)
                    .where(Player.id == row["identifier"])
                    .values(unique_name=row.get("unique_name") or None, key_cricinfo=row.get("key_cricinfo") or None)
                )
                updated += 1
    session.commit()
    return updated


def rebuild_player_match_stats(session: Session) -> int:
    """Recompute the derived player_match_stats table from deliveries (excludes super overs)."""
    session.execute(delete(PlayerMatchStats))
    session.execute(text(_PLAYER_MATCH_STATS_SQL))
    session.commit()
    return session.scalar(select(func.count()).select_from(PlayerMatchStats)) or 0


_PLAYER_MATCH_STATS_SQL = """
WITH d AS (
    SELECT i.match_id, i.batting_team_id, i.bowling_team_id, d.*
    FROM deliveries d JOIN innings i ON i.id = d.innings_id
    WHERE NOT i.is_super_over
),
appear AS (
    SELECT match_id, batting_team_id AS team_id, player_id, MIN(pos) AS first_seen
    FROM (
        SELECT match_id, batting_team_id, batter_id AS player_id, id * 2 AS pos FROM d
        UNION ALL
        SELECT match_id, batting_team_id, non_striker_id AS player_id, id * 2 + 1 AS pos FROM d
    ) x
    GROUP BY match_id, batting_team_id, player_id
),
batting_order AS (
    SELECT match_id, team_id, player_id,
           ROW_NUMBER() OVER (PARTITION BY match_id, team_id ORDER BY first_seen) AS batting_position
    FROM appear
),
bat AS (
    SELECT match_id, batter_id AS player_id,
           SUM(runs_batter) AS runs,
           SUM(CASE WHEN extras_wides = 0 THEN 1 ELSE 0 END) AS balls_faced,
           SUM(CASE WHEN runs_batter = 4 AND NOT non_boundary THEN 1 ELSE 0 END) AS fours,
           SUM(CASE WHEN runs_batter = 6 AND NOT non_boundary THEN 1 ELSE 0 END) AS sixes
    FROM d GROUP BY match_id, batter_id
),
outs AS (
    SELECT d.match_id, w.player_out_id AS player_id, MIN(w.kind) AS kind
    FROM wickets w JOIN d ON d.id = w.delivery_id
    WHERE w.kind NOT IN ('retired hurt', 'retired not out')
    GROUP BY d.match_id, w.player_out_id
),
wk AS (
    SELECT delivery_id, SUM(CASE WHEN bowler_credited THEN 1 ELSE 0 END) AS credited
    FROM wickets GROUP BY delivery_id
),
bowl AS (
    SELECT d.match_id, d.bowler_id AS player_id,
           SUM(CASE WHEN d.is_legal THEN 1 ELSE 0 END) AS balls_bowled,
           SUM(d.runs_batter + d.extras_wides + d.extras_noballs) AS runs_conceded,
           SUM(CASE WHEN d.extras_wides > 0 THEN 1 ELSE 0 END) AS wides,
           SUM(CASE WHEN d.extras_noballs > 0 THEN 1 ELSE 0 END) AS noballs,
           SUM(CASE WHEN d.is_legal AND d.runs_total = 0 THEN 1 ELSE 0 END) AS dot_balls,
           SUM(COALESCE(wk.credited, 0)) AS wickets
    FROM d LEFT JOIN wk ON wk.delivery_id = d.id
    GROUP BY d.match_id, d.bowler_id
)
INSERT INTO player_match_stats (match_id, player_id, team_id, batting_position, runs, balls_faced,
    fours, sixes, dismissed, dismissal_kind, balls_bowled, runs_conceded, wickets, wides, noballs, dot_balls)
SELECT mp.match_id, mp.player_id, mp.team_id, bo.batting_position,
       COALESCE(bat.runs, 0), COALESCE(bat.balls_faced, 0), COALESCE(bat.fours, 0), COALESCE(bat.sixes, 0),
       outs.player_id IS NOT NULL, outs.kind,
       COALESCE(bowl.balls_bowled, 0), COALESCE(bowl.runs_conceded, 0), COALESCE(bowl.wickets, 0),
       COALESCE(bowl.wides, 0), COALESCE(bowl.noballs, 0), COALESCE(bowl.dot_balls, 0)
FROM match_players mp
LEFT JOIN batting_order bo ON bo.match_id = mp.match_id AND bo.player_id = mp.player_id
LEFT JOIN bat ON bat.match_id = mp.match_id AND bat.player_id = mp.player_id
LEFT JOIN outs ON outs.match_id = mp.match_id AND outs.player_id = mp.player_id
LEFT JOIN bowl ON bowl.match_id = mp.match_id AND bowl.player_id = mp.player_id
"""
