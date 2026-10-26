"""Game endpoints (v1): what the dice can land on, a team's draft pool, and the AI drafter.

Rooms, turns, dice, re-rolls and timers belong to the game backend. The engine answers:
  - which team-years exist (filter by team for "same team, different year" re-rolls),
  - who is in a team-year and who is still available in this room,
  - which player an AI drafter would take, and how a finished XI lines up.
"""

from typing import Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from out_engine.api.auth import require_api_key
from out_engine.api.errors import ApiError
from out_engine.api.routes import CatalogDep, _card, fast_json
from out_engine.api.schemas import PlayerCard
from out_engine.draft import arrange, auto_pick

router = APIRouter(prefix="/v1", tags=["game"], dependencies=[Depends(require_api_key)])
Format = Literal["T20", "ODI"]
EXCLUDE_HELP = "Comma-separated player_ids already drafted in the room; every version of them is unavailable"


def _excluded(raw: str | None) -> frozenset[str]:
    return frozenset(x for x in (raw or "").split(",") if x)


def _summary(ty: dict, squad: dict, profiles: dict, excluded: frozenset[str]) -> dict:
    xi = [profiles[pid] for pid in squad["xi"]]
    return {
        "id": ty["id"],
        "label": ty["label"],
        "team": ty["team"],
        "year": ty["year"],
        "kind": ty["kind"],
        "tier": ty["tier"],
        "pool_size": len(squad["squad"]),
        "available": sum(profiles[pid]["player_id"] not in excluded for pid in squad["squad"]),
        "strength": round(sum(p["ratings"]["overall"] for p in xi) / len(xi), 1),
    }


@router.get("/team-years", summary="Every team the dice can land on, e.g. 'India 2012' or 'India Legends'")
def team_years(
    catalog: CatalogDep,
    format: Format = "T20",
    team: str | None = Query(None, description="Only this team (a 'same team, different year' re-roll)"),
    kind: Literal["year", "legends"] | None = Query(None, description="'legends' for the legend roll"),
    tier: Literal["full", "associate"] | None = None,
    exclude_players: str | None = Query(None, max_length=5000, description=EXCLUDE_HELP),
) -> Response:
    """`strength` is the average rating of the best XI that team-year could field on its own;
    `available` counts players not yet drafted in the room."""
    excluded = _excluded(exclude_players)
    out = []
    for ty in catalog.team_years.values():
        squad = ty["squads"].get(format)
        if squad is None or (team and ty["team"].lower() != team.lower()):
            continue
        if (kind and ty["kind"] != kind) or (tier and ty["tier"] != tier):
            continue
        out.append(_summary(ty, squad, catalog.profiles, excluded))
    return fast_json(sorted(out, key=lambda t: (t["team"], t["kind"] != "legends", -(t["year"] or 0))))


@router.get("/team-years/{team_year_id}", summary="A team-year's players: the pool a user drafts one from")
def team_year(
    team_year_id: str,
    catalog: CatalogDep,
    format: Format = "T20",
    exclude_players: str | None = Query(None, max_length=5000, description=EXCLUDE_HELP),
) -> Response:
    ty = catalog.team_years.get(team_year_id)
    if ty is None or format not in ty["squads"]:
        raise ApiError(404, "not_found", f"unknown team-year {team_year_id!r}")
    excluded = _excluded(exclude_players)
    squad = ty["squads"][format]
    players = [
        {**_card(catalog.profiles[pid]), "available": catalog.profiles[pid]["player_id"] not in excluded}
        for pid in squad["squad"]
    ]
    return fast_json({**_summary(ty, squad, catalog.profiles, excluded), "format": format, "players": players})


class AutoPickRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: Format = "T20"
    team: list[str] = Field(default_factory=list, max_length=10, description="Profile ids drafted so far")
    options: list[str] = Field(..., min_length=1, max_length=100, description="Profile ids the AI may choose from")


class AutoPickResponse(BaseModel):
    pick: PlayerCard
    reason: str


class ArrangeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: Format = "T20"
    players: list[str] = Field(..., min_length=1, max_length=11, description="Profile ids of the XI")


class ArrangeResponse(BaseModel):
    players: list[PlayerCard] = Field(description="In batting order")
    keeper: str | None = Field(description="Profile id of the keeper; null when nobody keeps wicket")


def _cards(catalog, ids: list[str], format: str, field: str) -> list[dict]:
    issues = [
        {"field": f"{field}[{i}]", "message": f"unknown {format} profile {pid!r}"}
        for i, pid in enumerate(ids)
        if pid not in catalog.profiles or catalog.profiles[pid]["format"] != format
    ]
    if issues:
        raise ApiError(422, "invalid_draft", "draft request is invalid", issues)
    return [catalog.profiles[pid] for pid in ids]


@router.post("/draft/auto-pick", response_model=AutoPickResponse, summary="The player an AI drafter would take")
def draft_auto_pick(body: AutoPickRequest, catalog: CatalogDep) -> dict:
    """Best-rated option, with a bonus for filling what the XI still lacks (a keeper, five
    bowlers, five batters). Options whose person is already in the team are ignored."""
    team = _cards(catalog, body.team, body.format, "team")
    taken = {c["player_id"] for c in team}
    options = [c for c in _cards(catalog, body.options, body.format, "options") if c["player_id"] not in taken]
    if not options:
        raise ApiError(422, "invalid_draft", "no option is available", [{"field": "options", "message": "all taken"}])
    pick, reason = auto_pick(team, options)
    return {"pick": _card(pick), "reason": reason}


@router.post("/draft/arrange", response_model=ArrangeResponse, summary="Batting order and keeper for an XI")
def draft_arrange(body: ArrangeRequest, catalog: CatalogDep) -> dict:
    order, keeper = arrange(_cards(catalog, body.players, body.format, "players"))
    return {"players": [_card(c) for c in order], "keeper": keeper["id"] if keeper else None}
