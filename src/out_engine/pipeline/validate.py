"""Warehouse validation: reconcile against source files and run integrity checks.

The report is printed as JSON by `out-engine data validate`; `ok` is False if any
reconciliation mismatch or integrity problem is found. Informational sections
(coverage, unusual dismissals, odd overs) never fail validation on their own.
"""

import json
import random
from pathlib import Path
from zipfile import ZipFile

from sqlalchemy import text
from sqlalchemy.orm import Session

from out_engine.pipeline.download import latest_download
from out_engine.pipeline.sources import DATASETS

_DB_TOTALS = """
SELECT i.match_id, COUNT(DISTINCT i.id) AS innings, COUNT(d.id) AS deliveries,
       COALESCE(SUM(d.runs_total), 0) AS runs,
       COALESCE(SUM((SELECT COUNT(*) FROM wickets w WHERE w.delivery_id = d.id)), 0) AS wickets
FROM innings i LEFT JOIN deliveries d ON d.innings_id = i.id
WHERE i.match_id = ANY(:ids)
GROUP BY i.match_id
"""


def _source_totals(doc: dict) -> tuple[int, int, int, int]:
    innings = deliveries = runs = wickets = 0
    for inn in doc.get("innings", []):
        innings += 1
        for over in inn.get("overs", []):
            for d in over["deliveries"]:
                deliveries += 1
                runs += d["runs"]["total"]
                wickets += len(d.get("wickets", []))
    return innings, deliveries, runs, wickets


def reconcile(session: Session, raw_dir: Path, sample: int) -> dict:
    mismatches: list[dict] = []
    checked = 0
    missing_in_db = 0
    for key in DATASETS:
        entry = latest_download(raw_dir, key)
        if entry is None:
            continue
        with ZipFile(entry["path"]) as zf:
            names = sorted(n for n in zf.namelist() if n.endswith(".json"))
            if sample and len(names) > sample:
                names = random.Random(42).sample(names, sample)
            source = {int(Path(n).stem): _source_totals(json.loads(zf.read(n))) for n in names}
        if session.get_bind().dialect.name == "postgresql":
            rows = session.execute(text(_DB_TOTALS), {"ids": list(source)}).all()
        else:  # sqlite has no ANY(); fine for small test databases
            rows = session.execute(
                text(_DB_TOTALS.replace("= ANY(:ids)", f"IN ({','.join(map(str, source)) or 'NULL'})"))
            ).all()
        db = {r.match_id: (r.innings, r.deliveries, r.runs, r.wickets) for r in rows}
        for match_id, totals in source.items():
            checked += 1
            if totals[0] == 0:  # abandoned without a ball: no innings rows by design
                continue
            if match_id not in db:
                missing_in_db += 1
                mismatches.append({"match_id": match_id, "problem": "missing in warehouse"})
            elif db[match_id] != totals:
                mismatches.append({"match_id": match_id, "source": totals, "warehouse": db[match_id]})
    return {
        "matches_checked": checked,
        "missing_in_db": missing_in_db,
        "mismatches": mismatches[:50],
        "mismatch_count": len(mismatches),
    }


def _scalar(session: Session, sql: str) -> int:
    return int(session.execute(text(sql)).scalar() or 0)


def integrity(session: Session) -> dict:
    return {
        # Batters/bowlers who are not listed in the match's player lists.
        "deliveries_with_unlisted_players": _scalar(
            session,
            """
            SELECT COUNT(*) FROM deliveries d JOIN innings i ON i.id = d.innings_id
            WHERE NOT EXISTS (SELECT 1 FROM match_players mp
                              WHERE mp.match_id = i.match_id AND mp.player_id = d.batter_id)
               OR NOT EXISTS (SELECT 1 FROM match_players mp
                              WHERE mp.match_id = i.match_id AND mp.player_id = d.bowler_id)
        """,
        ),
        "innings_batting_team_not_in_match": _scalar(
            session,
            """
            SELECT COUNT(*) FROM innings i JOIN matches m ON m.id = i.match_id
            WHERE i.batting_team_id NOT IN (m.team1_id, m.team2_id)
        """,
        ),
        "extras_breakdown_mismatch": _scalar(
            session,
            """
            SELECT COUNT(*) FROM deliveries WHERE runs_extras <>
              extras_wides + extras_noballs + extras_byes + extras_legbyes + extras_penalty
              OR runs_total <> runs_batter + runs_extras
        """,
        ),
        "same_day_same_teams_matches": _scalar(
            session,
            """
            SELECT COUNT(*) FROM (
              SELECT start_date, LEAST(team1_id, team2_id), GREATEST(team1_id, team2_id), COUNT(*) c
              FROM matches GROUP BY 1, 2, 3 HAVING COUNT(*) > 1) x
        """,
        )
        if session.get_bind().dialect.name == "postgresql"
        else None,
        # Informational: associate double-headers are legitimate (checked 2026-10 sample).
        "ingestion_errors": _scalar(session, "SELECT COUNT(*) FROM ingestion_errors"),
    }


def informational(session: Session) -> dict:
    kinds = session.execute(text("SELECT kind, COUNT(*) FROM wickets GROUP BY kind ORDER BY 2 DESC")).all()
    odd_overs = _scalar(
        session,
        """
        SELECT COUNT(*) FROM (
          SELECT d.innings_id, d.over_number, SUM(CASE WHEN d.is_legal THEN 1 ELSE 0 END) legal,
                 MAX(d.over_number) OVER (PARTITION BY d.innings_id) last_over
          FROM deliveries d GROUP BY d.innings_id, d.over_number) x
        WHERE legal <> 6 AND over_number <> last_over
    """,
    )
    coverage = (
        session.execute(
            text("""
        SELECT match_type, EXTRACT(YEAR FROM start_date)::int AS year, COUNT(*) FROM matches
        GROUP BY 1, 2 ORDER BY 1, 2
    """)
        ).all()
        if session.get_bind().dialect.name == "postgresql"
        else []
    )
    world_cups = (
        session.execute(
            text("""
        SELECT match_type, event_name, MIN(start_date), MAX(start_date), COUNT(*)
        FROM matches
        WHERE event_name IN ('ICC World Twenty20', 'World T20', 'ICC Men''s T20 World Cup',
                             'ICC World Cup', 'World Cup', 'ICC Cricket World Cup', 'ICC Men''s Cricket World Cup')
        GROUP BY 1, 2, EXTRACT(YEAR FROM start_date) ORDER BY 3
    """)
        ).all()
        if session.get_bind().dialect.name == "postgresql"
        else []
    )
    no_result = _scalar(session, "SELECT COUNT(*) FROM matches WHERE result = 'no result'")
    return {
        "dismissal_kinds": {k: c for k, c in kinds},
        "non_final_overs_without_six_legal_balls": odd_overs,
        "no_result_matches": no_result,
        "matches_per_year": [f"{t} {y}: {c}" for t, y, c in coverage],
        "world_cup_editions": [f"{t} {e} {a}..{b}: {c} matches" for t, e, a, b, c in world_cups],
    }


def run_validation(session: Session, raw_dir: Path, sample: int = 0) -> dict:
    rec = reconcile(session, raw_dir, sample)
    integ = integrity(session)
    ok = rec["mismatch_count"] == 0 and all(
        (v or 0) == 0 for k, v in integ.items() if k not in ("same_day_same_teams_matches",)
    )
    return {"ok": ok, "reconciliation": rec, "integrity": integ, "info": informational(session)}
