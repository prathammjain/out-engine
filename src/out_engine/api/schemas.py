"""Request/response schemas for the HTTP API (v1)."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from out_engine.lab.models import EXPERIMENT_KINDS, NOTE_KINDS, NOTE_STATUSES
from out_engine.sim.params import EngineParams
from out_engine.sim.setup import MatchSetup


class ErrorBody(BaseModel):
    code: str
    message: str
    issues: list[dict] = []


class ErrorResponse(BaseModel):
    error: ErrorBody


class SimulateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    match: MatchSetup
    params: EngineParams = Field(default_factory=EngineParams)
    seed: int | None = Field(None, ge=0, le=2**31 - 1, description="Same seed + inputs = same match")
    include_deliveries: bool = True
    debug: bool = Field(False, description="Include per-ball probabilities and intent (larger response)")


class ExternalPlayer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(..., min_length=1, max_length=80)
    person_id: str = Field(..., min_length=1, max_length=120)
    name: str = Field(..., min_length=1, max_length=100)
    role: Literal["OP", "BAT", "WK", "AR", "PACE", "SPIN"]
    rating: int = Field(..., ge=1, le=100)
    team: str = Field(..., min_length=1, max_length=80)
    year: int = Field(..., ge=1877, le=2100)


class ExternalTeam(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=60)
    players: list[ExternalPlayer] = Field(..., min_length=11, max_length=11)


class ExternalMatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    competition: Literal["odi", "t20", "ipl"]
    team_a: ExternalTeam
    team_b: ExternalTeam
    pitch: Literal["balanced", "flat", "green", "dry"] = "balanced"
    toss_winner: Literal["a", "b"] | None = None
    toss_decision: Literal["bat", "field"] | None = None


class ExternalSimulateRequest(BaseModel):
    """Game-facing request. There is intentionally no super-over option."""

    model_config = ConfigDict(extra="forbid")

    match: ExternalMatch
    params: EngineParams = Field(default_factory=EngineParams)
    seed: int | None = Field(None, ge=0, le=2**31 - 1)
    include_deliveries: bool = True
    debug: bool = False


class BatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    match: MatchSetup
    params: EngineParams = Field(default_factory=EngineParams)
    n: int = Field(200, ge=1)
    seed: int | None = Field(None, ge=0, le=2**31 - 1)


class CalibrationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: Literal["T20", "ODI"] = "T20"
    params: EngineParams = Field(default_factory=EngineParams)
    n: int = Field(400, ge=20)
    seed: int | None = Field(None, ge=0, le=2**31 - 1)


class PlayerCard(BaseModel):
    id: str
    player_id: str = Field(
        description="The person. Every version of a player shares it; use it to stop one "
        "person appearing in two teams of a room."
    )
    name: str
    full_name: str | None
    team: str
    snapshot_id: str = Field(description="The version, e.g. 't20-2019' or 'legend-career'")
    version_label: str
    format: str = Field(description="The format this profile plays")
    source_format: str = Field(description="The format its data comes from")
    converted: bool = Field(description="True when estimated from the other format's data")
    origin: str = Field(description="'cricsheet' (ball-by-ball data) or 'curated' (career record)")
    is_peak: bool = Field(description="The player's best version in this format")
    role: str
    draft_slot: Literal["OP", "BAT", "WK", "AR", "PACE", "SPIN"] = Field(
        description="Draft label: OP opener, BAT batter, WK keeper, AR all-rounder, PACE or SPIN bowler"
    )
    batting_position: float = Field(description="Usual batting position (average), 1 = opener")
    bowling_type: str | None
    is_keeper: bool
    ratings: dict[str, Any]
    sample: dict[str, Any]


class PlayerList(BaseModel):
    total: int
    items: list[PlayerCard]


class ExperimentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(..., min_length=1, max_length=300)
    kind: Literal[EXPERIMENT_KINDS]  # type: ignore[valid-type]
    author: str | None = Field(None, max_length=100)
    request: dict
    params: dict = Field(default_factory=dict)
    summary: dict
    tags: list[str] = Field(default_factory=list)


class ExperimentOut(ExperimentIn):
    model_config = ConfigDict(from_attributes=True, extra="ignore")

    id: str
    created_at: datetime
    engine_version: str
    bundle_version: str


class NoteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(..., min_length=1, max_length=300)
    body: str = ""
    kind: Literal[NOTE_KINDS] = "observation"  # type: ignore[valid-type]
    status: Literal[NOTE_STATUSES] = "open"  # type: ignore[valid-type]
    author: str | None = Field(None, max_length=100)
    tags: list[str] = Field(default_factory=list)
    experiment_id: str | None = None


class NotePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(None, min_length=1, max_length=300)
    body: str | None = None
    kind: Literal[NOTE_KINDS] | None = None  # type: ignore[valid-type]
    status: Literal[NOTE_STATUSES] | None = None  # type: ignore[valid-type]
    author: str | None = None
    tags: list[str] | None = None
    experiment_id: str | None = None


class NoteOut(NoteIn):
    model_config = ConfigDict(from_attributes=True, extra="ignore")

    id: int
    created_at: datetime
    updated_at: datetime
