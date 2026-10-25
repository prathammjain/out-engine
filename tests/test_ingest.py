import json
import zipfile
from pathlib import Path

import pytest
from sqlalchemy import func, select

from out_engine.pipeline.ingest import (
    ParseError,
    ingest_archive,
    parse_match,
    rebuild_player_match_stats,
)
from out_engine.warehouse.models import (
    Delivery,
    IngestionError,
    Innings,
    Match,
    PlayerMatchStats,
    Wicket,
)

FIXTURES = Path(__file__).parent / "fixtures" / "cricsheet"


def _source_counts() -> tuple[int, int, int]:
    deliveries = wickets = innings = 0
    for f in FIXTURES.glob("*.json"):
        doc = json.loads(f.read_text())
        for inn in doc.get("innings", []):
            innings += 1
            for over in inn.get("overs", []):
                deliveries += len(over["deliveries"])
                wickets += sum(len(d.get("wickets", [])) for d in over["deliveries"])
    return innings, deliveries, wickets


def test_ingest_reconciles_with_source(db_session, fixture_archive):
    run = ingest_archive(db_session, fixture_archive, "fixture", "T20")
    assert (run.inserted, run.failed) == (5, 0)
    innings, deliveries, wickets = _source_counts()
    assert db_session.scalar(select(func.count()).select_from(Innings)) == innings
    assert db_session.scalar(select(func.count()).select_from(Delivery)) == deliveries
    assert db_session.scalar(select(func.count()).select_from(Wicket)) == wickets


def test_ingest_is_idempotent_and_replaces_revisions(db_session, fixture_archive, tmp_path):
    ingest_archive(db_session, fixture_archive, "fixture", "T20")
    before = db_session.scalar(select(func.count()).select_from(Delivery))
    rerun = ingest_archive(db_session, fixture_archive, "fixture", "T20")
    assert (rerun.inserted, rerun.replaced, rerun.unchanged) == (0, 0, 5)
    assert db_session.scalar(select(func.count()).select_from(Delivery)) == before

    # Simulate Cricsheet publishing a revision of one file.
    doc = json.loads((FIXTURES / "1512773.json").read_text())
    doc["meta"]["revision"] = 2
    revised = tmp_path / "revised.zip"
    with zipfile.ZipFile(revised, "w") as zf:
        zf.writestr("1512773.json", json.dumps(doc))
    run = ingest_archive(db_session, revised, "fixture", "T20")
    assert (run.replaced, run.failed) == (1, 0)
    assert db_session.get(Match, 1512773).revision == 2
    assert db_session.scalar(select(func.count()).select_from(Delivery)) == before


def test_match_details_super_over_and_extras(db_session, fixture_archive):
    ingest_archive(db_session, fixture_archive, "fixture", "T20")
    final = db_session.get(Match, 1512773)
    assert final.event_name == "ICC Men's T20 World Cup" and final.event_stage == "Final"
    assert final.result == "win" and final.win_by_runs == 96
    super_overs = db_session.scalars(select(Innings).where(Innings.match_id == 1531873, Innings.is_super_over)).all()
    assert len(super_overs) >= 2
    no_result = db_session.get(Match, 1554548)
    assert no_result.result == "no result" and no_result.winner_id is None
    # wides/no-balls are not legal deliveries
    illegal = db_session.scalars(
        select(Delivery).where((Delivery.extras_wides > 0) | (Delivery.extras_noballs > 0))
    ).all()
    assert illegal and all(not d.is_legal for d in illegal)


def test_player_match_stats_totals_match_innings(db_session, fixture_archive):
    ingest_archive(db_session, fixture_archive, "fixture", "T20")
    rebuild_player_match_stats(db_session)
    # Sum of batter runs per team == sum of runs_batter in non-super-over innings.
    final_runs = db_session.scalar(select(func.sum(PlayerMatchStats.runs)).where(PlayerMatchStats.match_id == 1512773))
    source = json.loads((FIXTURES / "1512773.json").read_text())
    expected = sum(
        d["runs"]["batter"]
        for inn in source["innings"]
        if not inn.get("super_over")
        for o in inn["overs"]
        for d in o["deliveries"]
    )
    assert final_runs == expected
    openers = db_session.scalars(
        select(PlayerMatchStats.batting_position).where(
            PlayerMatchStats.match_id == 1512773, PlayerMatchStats.batting_position <= 2
        )
    ).all()
    assert sorted(openers) == [1, 1, 2, 2]


def test_parse_errors_are_recorded_not_fatal(db_session, tmp_path):
    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad, "w") as zf:
        zf.writestr("999.json", "{not json")
        zf.write(FIXTURES / "1512773.json", "1512773.json")
    run = ingest_archive(db_session, bad, "fixture", "T20")
    assert (run.inserted, run.failed) == (1, 1)
    err = db_session.scalars(select(IngestionError)).one()
    assert err.file_name == "999.json"


def test_parse_rejects_inconsistent_runs():
    doc = json.loads((FIXTURES / "1512773.json").read_text())
    doc["innings"][0]["overs"][0]["deliveries"][0]["runs"]["total"] = 9
    with pytest.raises(ParseError):
        parse_match(1, json.dumps(doc).encode())
