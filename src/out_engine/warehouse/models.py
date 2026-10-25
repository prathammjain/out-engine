"""Normalized warehouse schema for Cricsheet ball-by-ball data.

Layering (see docs/data-pipeline.md):
  raw JSON files  ->  these normalized tables  ->  derived player_match_stats  ->  profile bundle

Identifiers:
  * matches.id is the Cricsheet match id (the JSON file name).
  * players.id is the Cricsheet people-register identifier (8 hex chars), which is stable
    across name changes and across matches.
"""

from datetime import date, datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from out_engine.db import Base


class IngestionRun(Base):
    __tablename__ = "ingestion_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    dataset: Mapped[str] = mapped_column(String(100))
    archive_sha256: Mapped[str | None] = mapped_column(String(64))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    files_seen: Mapped[int] = mapped_column(Integer, default=0)
    inserted: Mapped[int] = mapped_column(Integer, default=0)
    replaced: Mapped[int] = mapped_column(Integer, default=0)
    unchanged: Mapped[int] = mapped_column(Integer, default=0)
    skipped: Mapped[int] = mapped_column(Integer, default=0)
    failed: Mapped[int] = mapped_column(Integer, default=0)
    summary: Mapped[dict | None] = mapped_column(JSON)


class IngestionError(Base):
    __tablename__ = "ingestion_errors"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("ingestion_runs.id", ondelete="CASCADE"))
    file_name: Mapped[str] = mapped_column(String(200))
    error: Mapped[str] = mapped_column(Text)


class Player(Base):
    __tablename__ = "players"

    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    unique_name: Mapped[str | None] = mapped_column(String(200))
    key_cricinfo: Mapped[str | None] = mapped_column(String(32))


class Team(Base):
    __tablename__ = "teams"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)


class Venue(Base):
    __tablename__ = "venues"
    __table_args__ = (UniqueConstraint("name", "city", name="uq_venue_name_city"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(300))
    city: Mapped[str] = mapped_column(String(200), default="")


class Match(Base):
    __tablename__ = "matches"
    __table_args__ = (
        Index("ix_matches_type_gender_date", "match_type", "gender", "start_date"),
        Index("ix_matches_event", "event_name"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    match_type: Mapped[str] = mapped_column(String(10))
    match_type_number: Mapped[int | None] = mapped_column(Integer)
    gender: Mapped[str] = mapped_column(String(10))
    team_type: Mapped[str] = mapped_column(String(20))
    balls_per_over: Mapped[int] = mapped_column(SmallInteger, default=6)
    scheduled_overs: Mapped[int | None] = mapped_column(SmallInteger)
    start_date: Mapped[date] = mapped_column(Date)
    season: Mapped[str] = mapped_column(String(20))
    event_name: Mapped[str | None] = mapped_column(String(300))
    event_stage: Mapped[str | None] = mapped_column(String(100))
    event_group: Mapped[str | None] = mapped_column(String(20))
    event_match_number: Mapped[int | None] = mapped_column(Integer)
    venue_id: Mapped[int | None] = mapped_column(ForeignKey("venues.id"))
    team1_id: Mapped[int] = mapped_column(ForeignKey("teams.id"))
    team2_id: Mapped[int] = mapped_column(ForeignKey("teams.id"))
    toss_winner_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id"))
    toss_decision: Mapped[str | None] = mapped_column(String(10))
    # 'win' | 'tie' | 'no result' | 'draw'
    result: Mapped[str] = mapped_column(String(20))
    winner_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id"))
    win_by_runs: Mapped[int | None] = mapped_column(SmallInteger)
    win_by_wickets: Mapped[int | None] = mapped_column(SmallInteger)
    win_method: Mapped[str | None] = mapped_column(String(30))
    eliminator_id: Mapped[int | None] = mapped_column(ForeignKey("teams.id"))
    player_of_match: Mapped[list | None] = mapped_column(JSON)
    # Provenance
    source_dataset: Mapped[str] = mapped_column(String(100))
    source_sha256: Mapped[str] = mapped_column(String(64))
    data_version: Mapped[str] = mapped_column(String(20))
    revision: Mapped[int | None] = mapped_column(Integer)
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class MatchPlayer(Base):
    """The players listed for each team in a match (the XI, plus any listed replacements)."""

    __tablename__ = "match_players"

    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id", ondelete="CASCADE"), primary_key=True)
    player_id: Mapped[str] = mapped_column(ForeignKey("players.id"), primary_key=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"))
    # Name as printed in this match's file (names can change over a career).
    name_in_match: Mapped[str] = mapped_column(String(200))


class Innings(Base):
    __tablename__ = "innings"
    __table_args__ = (UniqueConstraint("match_id", "innings_number", name="uq_innings_number"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id", ondelete="CASCADE"), index=True)
    innings_number: Mapped[int] = mapped_column(SmallInteger)
    batting_team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"))
    bowling_team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"))
    is_super_over: Mapped[bool] = mapped_column(Boolean, default=False)
    target_runs: Mapped[int | None] = mapped_column(SmallInteger)
    target_overs: Mapped[float | None] = mapped_column(Float)
    declared: Mapped[bool] = mapped_column(Boolean, default=False)
    forfeited: Mapped[bool] = mapped_column(Boolean, default=False)
    penalty_runs_pre: Mapped[int] = mapped_column(SmallInteger, default=0)
    penalty_runs_post: Mapped[int] = mapped_column(SmallInteger, default=0)
    absent_hurt: Mapped[list | None] = mapped_column(JSON)


class Delivery(Base):
    __tablename__ = "deliveries"
    __table_args__ = (
        UniqueConstraint("innings_id", "over_number", "sequence", name="uq_delivery_position"),
        Index("ix_deliveries_batter", "batter_id"),
        Index("ix_deliveries_bowler", "bowler_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True)
    innings_id: Mapped[int] = mapped_column(ForeignKey("innings.id", ondelete="CASCADE"))
    # 0-based over number as in Cricsheet; sequence is the 1-based index of the delivery
    # within the over, counting wides and no-balls.
    over_number: Mapped[int] = mapped_column(SmallInteger)
    sequence: Mapped[int] = mapped_column(SmallInteger)
    batter_id: Mapped[str] = mapped_column(ForeignKey("players.id"))
    non_striker_id: Mapped[str] = mapped_column(ForeignKey("players.id"))
    bowler_id: Mapped[str] = mapped_column(ForeignKey("players.id"))
    runs_batter: Mapped[int] = mapped_column(SmallInteger)
    runs_extras: Mapped[int] = mapped_column(SmallInteger)
    runs_total: Mapped[int] = mapped_column(SmallInteger)
    non_boundary: Mapped[bool] = mapped_column(Boolean, default=False)
    extras_wides: Mapped[int] = mapped_column(SmallInteger, default=0)
    extras_noballs: Mapped[int] = mapped_column(SmallInteger, default=0)
    extras_byes: Mapped[int] = mapped_column(SmallInteger, default=0)
    extras_legbyes: Mapped[int] = mapped_column(SmallInteger, default=0)
    extras_penalty: Mapped[int] = mapped_column(SmallInteger, default=0)
    # False for wides and no-balls (they do not count towards the over).
    is_legal: Mapped[bool] = mapped_column(Boolean)


class Wicket(Base):
    __tablename__ = "wickets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    delivery_id: Mapped[int] = mapped_column(ForeignKey("deliveries.id", ondelete="CASCADE"), index=True)
    player_out_id: Mapped[str] = mapped_column(ForeignKey("players.id"))
    kind: Mapped[str] = mapped_column(String(40))
    # [{"id": "...", "name": "...", "substitute": bool}]
    fielders: Mapped[list | None] = mapped_column(JSON)
    # True for dismissals credited to the bowler (bowled, caught, lbw, stumped, hit wicket...).
    bowler_credited: Mapped[bool] = mapped_column(Boolean)


class PlayerMatchStats(Base):
    """Derived per-player per-match totals (rebuilt by `out-engine data stats`).

    Excludes super overs. Kept in the warehouse because it makes validation and
    ad-hoc analysis cheap; profiles are built from deliveries directly.
    """

    __tablename__ = "player_match_stats"

    match_id: Mapped[int] = mapped_column(ForeignKey("matches.id", ondelete="CASCADE"), primary_key=True)
    player_id: Mapped[str] = mapped_column(ForeignKey("players.id"), primary_key=True)
    team_id: Mapped[int] = mapped_column(ForeignKey("teams.id"))
    batting_position: Mapped[int | None] = mapped_column(SmallInteger)
    runs: Mapped[int] = mapped_column(SmallInteger, default=0)
    balls_faced: Mapped[int] = mapped_column(SmallInteger, default=0)
    fours: Mapped[int] = mapped_column(SmallInteger, default=0)
    sixes: Mapped[int] = mapped_column(SmallInteger, default=0)
    dismissed: Mapped[bool] = mapped_column(Boolean, default=False)
    dismissal_kind: Mapped[str | None] = mapped_column(String(40))
    balls_bowled: Mapped[int] = mapped_column(SmallInteger, default=0)
    runs_conceded: Mapped[int] = mapped_column(SmallInteger, default=0)
    wickets: Mapped[int] = mapped_column(SmallInteger, default=0)
    wides: Mapped[int] = mapped_column(SmallInteger, default=0)
    noballs: Mapped[int] = mapped_column(SmallInteger, default=0)
    dot_balls: Mapped[int] = mapped_column(SmallInteger, default=0)
