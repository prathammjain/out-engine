"""Match setup: what a caller (API, game backend, lab) asks the engine to simulate."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Pitch = Literal["balanced", "flat", "green", "dry"]


class TeamSetup(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(None, max_length=60, description="Display name; defaults to the players' team")
    players: list[str] = Field(..., max_length=20, description="Exactly 11 profile ids, in batting order")
    keeper: str | None = Field(None, description="Profile id of the wicketkeeper (defaults to a recognised keeper)")


class MatchSetup(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: Literal["T20", "ODI"] = "T20"
    team_a: TeamSetup
    team_b: TeamSetup
    pitch: Pitch = "balanced"
    toss_winner: Literal["a", "b"] | None = Field(None, description="None = random")
    toss_decision: Literal["bat", "field"] | None = Field(None, description="None = random")
    super_over: bool = Field(True, description="Settle a tie with super overs (ICC rules); false reports a tie")
