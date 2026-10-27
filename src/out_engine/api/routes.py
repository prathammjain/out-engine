"""Catalog and simulation endpoints (v1)."""

from typing import Annotated, Literal

import orjson
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from out_engine import ENGINE_VERSION, __version__
from out_engine.api.auth import require_api_key
from out_engine.api.errors import ApiError
from out_engine.api.schemas import (
    BatchRequest,
    CalibrationRequest,
    ExternalSimulateRequest,
    PlayerCard,
    PlayerList,
    SimulateRequest,
)
from out_engine.catalog import Catalog
from out_engine.external import ExternalProfileResolver
from out_engine.sim import Engine, SetupError
from out_engine.sim.batch import run_batch
from out_engine.sim.calibration import run_calibration
from out_engine.sim.constants import PITCHES
from out_engine.sim.params import EngineParams
from out_engine.sim.rules import FORMATS
from out_engine.sim.setup import MatchSetup, TeamSetup

router = APIRouter(prefix="/v1", dependencies=[Depends(require_api_key)])


def get_catalog(request: Request) -> Catalog:
    return request.app.state.catalog


def get_engine(request: Request) -> Engine:
    return request.app.state.engine


def get_external_resolver(request: Request) -> ExternalProfileResolver:
    return request.app.state.external_profile_resolver


CatalogDep = Annotated[Catalog, Depends(get_catalog)]
EngineDep = Annotated[Engine, Depends(get_engine)]
ExternalResolverDep = Annotated[ExternalProfileResolver, Depends(get_external_resolver)]


def _card(p: dict) -> dict:
    return {k: p[k] for k in PlayerCard.model_fields}


def fast_json(content: object) -> Response:
    """Large answers skip FastAPI's generic encoder: orjson writes them several times faster."""
    return Response(orjson.dumps(content), media_type="application/json")


@router.get("/meta", summary="Engine, data and parameter metadata")
def meta(request: Request, catalog: CatalogDep) -> dict:
    schema = EngineParams.model_json_schema()["properties"]
    return {
        "service_version": __version__,
        "engine_version": ENGINE_VERSION,
        "bundle_version": catalog.version,
        "bundle_generated_at": catalog.bundle.get("generated_at"),
        "attribution": catalog.bundle.get("attribution"),
        "sources": catalog.bundle.get("sources"),
        "formats": {
            name: {
                "overs": r.overs,
                "max_overs_per_bowler": r.max_overs_per_bowler,
                "powerplay_overs": r.powerplay_overs,
                "death_start": r.death_start,
            }
            for name, r in FORMATS.items()
            if name in catalog.formats
        },
        "pitches": list(PITCHES),
        "params": [
            {
                "name": k,
                "default": v.get("default"),
                "min": v.get("minimum"),
                "max": v.get("maximum"),
                "description": v.get("description"),
            }
            for k, v in schema.items()
        ],
        "lab_enabled": request.app.state.settings.enable_lab,
        "lab_auth_required": bool(request.app.state.settings.lab_token or request.app.state.settings.api_key),
        "limits": {"max_batch_matches": request.app.state.settings.max_batch_matches},
        "lite": catalog.lite,
    }


@router.get("/snapshots", summary="Collections to browse: years, World Cups, legends, all-time XIs")
def snapshots(catalog: CatalogDep, format: Literal["T20", "ODI"] | None = None) -> list[dict]:
    """Every collection is playable in both formats. With `format`, collections whose data comes
    from that format are listed first and marked `native: true`."""
    return catalog.collections(format)


@router.get("/snapshots/{snapshot_id}/squads", summary="Preset XIs in a collection, for one playing format")
def squads(snapshot_id: str, catalog: CatalogDep, format: Literal["T20", "ODI"] | None = None) -> Response:
    coll = catalog.snapshots_by_id.get(snapshot_id)
    if coll is None:
        raise ApiError(404, "not_found", f"unknown collection {snapshot_id!r}")
    play = format or coll.get("source_format") or "T20"
    out = []
    for s in catalog.squads:
        if s["snapshot_id"] != snapshot_id or s["format"] != play:
            continue
        xi = [_card(catalog.profiles[pid]) for pid in s["xi"]]
        out.append(
            {
                "team": s["team"],
                "format": play,
                "keeper": s["keeper"],
                "xi": xi,
                "squad": s["squad"],
                "average_overall": round(sum(c["ratings"]["overall"] for c in xi) / len(xi), 1),
            }
        )
    return fast_json(sorted(out, key=lambda s: -s["average_overall"]))


@router.get("/players", response_model=PlayerList, summary="Search player profiles")
def players(
    catalog: CatalogDep,
    format: Literal["T20", "ODI"] | None = None,
    snapshot: str | None = Query(None, description="Collection id, e.g. t20-2019, t20wc-2024, legends, all-time"),
    team: str | None = None,
    role: str | None = None,
    q: str | None = Query(None, max_length=60, description="Name search: 'virat kohli', 'kohli', 'viv richards'"),
    sort: Literal["overall", "batting", "bowling", "name", "year"] = "overall",
    peak_only: bool = Query(False, description="Only each player's best version"),
    origin: Literal["cricsheet", "curated"] | None = None,
    exclude_players: str | None = Query(
        None,
        max_length=5000,
        description="Comma-separated player_ids already taken in the room; all their versions are hidden",
    ),
    game_cards: bool = Query(
        False, description="Only the cards the game drafts: team-years ('India 2018') and legend records"
    ),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
) -> dict:
    excluded = frozenset(x for x in (exclude_players or "").split(",") if x)
    total, items = catalog.search(
        format=format,
        snapshot_id=snapshot,
        team=team,
        role=role,
        q=q,
        sort=sort,
        limit=limit,
        offset=offset,
        peak_only=peak_only,
        origin=origin,
        exclude_players=excluded,
        game_cards=game_cards,
    )
    return {"total": total, "items": [_card(p) for p in items]}


@router.get("/players/{profile_id}", summary="Full player profile (observed stats, skills, ratings, provenance)")
def player(profile_id: str, catalog: CatalogDep) -> Response:
    p = catalog.profiles.get(profile_id)
    if p is None:
        raise ApiError(404, "not_found", f"unknown profile {profile_id!r}")
    versions = []
    for vid in catalog.versions_of[p["player_id"]]:
        o = catalog.profiles[vid]
        versions.append(
            {
                "id": o["id"],
                "format": o["format"],
                "snapshot_id": o["snapshot_id"],
                "version_label": o["version_label"],
                "overall": o["ratings"]["overall"],
                "converted": o["converted"],
                "is_peak": o["is_peak"],
            }
        )
    return fast_json({**p, "other_versions": sorted(versions, key=lambda v: (v["format"], v["snapshot_id"]))})


@router.post("/matches/simulate", summary="Simulate one match ball by ball")
def simulate(body: SimulateRequest, engine: EngineDep) -> Response:
    try:
        return fast_json(
            engine.simulate(
                body.match,
                body.params,
                seed=body.seed,
                record_deliveries=body.include_deliveries or body.debug,
                debug=body.debug,
            )
        )
    except SetupError as exc:
        raise ApiError(422, "invalid_match", "match setup is invalid", exc.issues) from exc


@router.post("/matches/simulate-external", summary="Simulate cards owned by the OUT Cricket game")
def simulate_external(body: ExternalSimulateRequest, engine: EngineDep, resolver: ExternalResolverDep) -> Response:
    expected_format = "ODI" if body.match.competition == "odi" else "T20"
    cards = [*body.match.team_a.players, *body.match.team_b.players]
    seen: set[str] = set()
    seen_ids: set[str] = set()
    issues = []
    for index, card in enumerate(cards):
        if card.person_id in seen:
            issues.append({"field": f"match.players[{index}].person_id", "message": f"{card.name} appears twice"})
        if card.id in seen_ids:
            issues.append({"field": f"match.players[{index}].id", "message": f"card id {card.id!r} appears twice"})
        seen.add(card.person_id)
        seen_ids.add(card.id)
    if issues:
        raise ApiError(422, "invalid_match", "match setup is invalid", issues)

    try:
        profiles, mappings = resolver.resolve_match(body.match, expected_format)
    except ValueError as exc:
        raise ApiError(422, "invalid_match", str(exc)) from exc
    setup = MatchSetup(
        format=expected_format,
        team_a=TeamSetup(
            name=body.match.team_a.name,
            players=[f"external:{expected_format.lower()}:{p.id}" for p in body.match.team_a.players],
            keeper=next(
                (f"external:{expected_format.lower()}:{p.id}" for p in body.match.team_a.players if p.role == "WK"),
                None,
            ),
        ),
        team_b=TeamSetup(
            name=body.match.team_b.name,
            players=[f"external:{expected_format.lower()}:{p.id}" for p in body.match.team_b.players],
            keeper=next(
                (f"external:{expected_format.lower()}:{p.id}" for p in body.match.team_b.players if p.role == "WK"),
                None,
            ),
        ),
        pitch=body.match.pitch,
        toss_winner=body.match.toss_winner,
        toss_decision=body.match.toss_decision,
        super_over=False,
    )
    try:
        result = engine.simulate(
            setup,
            body.params,
            seed=body.seed,
            record_deliveries=body.include_deliveries or body.debug,
            debug=body.debug,
            profiles=profiles,
        )
    except SetupError as exc:
        raise ApiError(422, "invalid_match", "match setup is invalid", exc.issues) from exc
    result["profile_mappings"] = mappings
    return fast_json(result)


@router.post("/matches/batch", summary="Simulate many matches and aggregate the results")
def batch(body: BatchRequest, request: Request, engine: EngineDep) -> Response:
    limit = request.app.state.settings.max_batch_matches
    if body.n > limit:
        raise ApiError(422, "too_many_matches", f"n must be <= {limit}", [{"field": "n", "message": f"max {limit}"}])
    try:
        engine.validate(body.match)
    except SetupError as exc:
        raise ApiError(422, "invalid_match", "match setup is invalid", exc.issues) from exc
    out = run_batch(engine, body.match, body.params, body.n, body.seed)
    out["team_names"] = {"a": body.match.team_a.name, "b": body.match.team_b.name}
    return fast_json(out)


@router.post("/calibration", summary="Compare simulated aggregates with real matches")
def calibration(body: CalibrationRequest, request: Request, engine: EngineDep) -> Response:
    limit = request.app.state.settings.max_batch_matches
    if body.n > limit:
        raise ApiError(422, "too_many_matches", f"n must be <= {limit}", [{"field": "n", "message": f"max {limit}"}])
    if body.format not in engine.catalog.formats:
        raise HTTPException(404)
    if engine.catalog.lite:
        raise ApiError(
            404, "not_available", "calibration needs the full bundle; the lite deployment has game cards only"
        )
    return fast_json(run_calibration(engine, body.format, body.params, body.n, body.seed))
