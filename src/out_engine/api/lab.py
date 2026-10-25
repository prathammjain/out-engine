"""Engine Lab endpoints: saved experiments and founder notes (observations, challenges...)."""

import secrets
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from out_engine import ENGINE_VERSION
from out_engine.api.errors import ApiError
from out_engine.api.schemas import ExperimentIn, ExperimentOut, NoteIn, NoteOut, NotePatch
from out_engine.db import session_scope
from out_engine.lab.models import NOTE_KINDS, NOTE_STATUSES, LabExperiment, LabNote


def require_token(request: Request, authorization: Annotated[str | None, Header()] = None) -> None:
    # Fail closed: without a lab token the API key guards the lab too; open only when no secret is set (local use).
    settings = request.app.state.settings
    token = settings.lab_token or settings.api_key
    if not token:
        return
    supplied = (authorization or "").removeprefix("Bearer ").strip()
    if not secrets.compare_digest(supplied, token):
        raise ApiError(401, "unauthorized", "lab token missing or invalid")


router = APIRouter(prefix="/v1/lab", dependencies=[Depends(require_token)], tags=["lab"])


def db(request: Request):
    with session_scope(request.app.state.settings.effective_lab_database_url) as session:
        yield session


DB = Annotated[Session, Depends(db)]


@router.post("/experiments", response_model=ExperimentOut, status_code=201)
def create_experiment(body: ExperimentIn, request: Request, session: DB) -> LabExperiment:
    exp = LabExperiment(
        **body.model_dump(), engine_version=ENGINE_VERSION, bundle_version=request.app.state.catalog.version
    )
    session.add(exp)
    session.flush()
    session.refresh(exp)
    return exp


@router.get("/experiments", response_model=list[ExperimentOut])
def list_experiments(
    session: DB, kind: str | None = None, tag: str | None = None, limit: int = Query(100, ge=1, le=500)
) -> list[LabExperiment]:
    stmt = select(LabExperiment).order_by(LabExperiment.created_at.desc()).limit(limit if not tag else 1000)
    if kind:
        stmt = stmt.where(LabExperiment.kind == kind)
    rows = list(session.scalars(stmt))
    if tag:  # tags are a JSON list; filter in Python to stay portable across databases
        rows = [r for r in rows if tag in (r.tags or [])][:limit]
    return rows


@router.get("/experiments/{experiment_id}", response_model=ExperimentOut)
def get_experiment(experiment_id: str, session: DB) -> LabExperiment:
    exp = session.get(LabExperiment, experiment_id)
    if exp is None:
        raise ApiError(404, "not_found", "experiment not found")
    return exp


@router.delete("/experiments/{experiment_id}", status_code=204)
def delete_experiment(experiment_id: str, session: DB) -> Response:
    exp = session.get(LabExperiment, experiment_id)
    if exp is None:
        raise ApiError(404, "not_found", "experiment not found")
    session.delete(exp)
    return Response(status_code=204)


@router.post("/notes", response_model=NoteOut, status_code=201)
def create_note(body: NoteIn, session: DB) -> LabNote:
    if body.experiment_id and session.get(LabExperiment, body.experiment_id) is None:
        raise ApiError(
            422, "invalid_request", "experiment not found", [{"field": "experiment_id", "message": "unknown"}]
        )
    note = LabNote(**body.model_dump())
    session.add(note)
    session.flush()
    session.refresh(note)
    return note


@router.get("/notes", response_model=list[NoteOut])
def list_notes(
    session: DB,
    kind: Literal[NOTE_KINDS] | None = None,  # type: ignore[valid-type]
    status: Literal[NOTE_STATUSES] | None = None,  # type: ignore[valid-type]
    tag: str | None = None,
    q: str | None = None,
    experiment_id: str | None = None,
    limit: int = Query(200, ge=1, le=1000),
) -> list[LabNote]:
    stmt = select(LabNote).order_by(LabNote.created_at.desc())
    if kind:
        stmt = stmt.where(LabNote.kind == kind)
    if status:
        stmt = stmt.where(LabNote.status == status)
    if experiment_id:
        stmt = stmt.where(LabNote.experiment_id == experiment_id)
    if q:
        like = f"%{q}%"
        stmt = stmt.where(or_(LabNote.title.ilike(like), LabNote.body.ilike(like)))
    rows = list(session.scalars(stmt))
    if tag:
        rows = [r for r in rows if tag in (r.tags or [])]
    return rows[:limit]


@router.patch("/notes/{note_id}", response_model=NoteOut)
def update_note(note_id: int, body: NotePatch, session: DB) -> LabNote:
    note = session.get(LabNote, note_id)
    if note is None:
        raise ApiError(404, "not_found", "note not found")
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(note, key, value)
    session.flush()
    session.refresh(note)
    return note


@router.delete("/notes/{note_id}", status_code=204)
def delete_note(note_id: int, session: DB) -> Response:
    note = session.get(LabNote, note_id)
    if note is None:
        raise ApiError(404, "not_found", "note not found")
    session.delete(note)
    return Response(status_code=204)
