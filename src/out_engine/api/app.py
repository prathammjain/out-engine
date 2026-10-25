"""FastAPI application factory for the Out Engine service.

Run locally:  uv run out-engine serve   (API docs at /docs, Engine Lab at /lab/ when built)
"""

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from out_engine import ENGINE_VERSION, __version__
from out_engine.api import game, lab, routes
from out_engine.api.errors import install_error_handlers
from out_engine.catalog import Catalog
from out_engine.settings import Settings, get_settings
from out_engine.sim import Engine


def create_app(settings: Settings | None = None, catalog: Catalog | None = None) -> FastAPI:
    settings = settings or get_settings()
    catalog = catalog or Catalog.from_path(settings.bundle_path)
    app = FastAPI(
        title="Out Engine API",
        version=__version__,
        description="Ball-by-ball cricket simulation engine with historical player profiles. "
        "Data: Cricsheet (ODC-BY 1.0).",
    )
    app.state.settings = settings
    app.state.catalog = catalog
    app.state.engine = Engine(catalog)
    origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
    if origins:
        app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["*"], allow_headers=["*"])
    install_error_handlers(app)

    @app.get("/health", tags=["meta"])
    def health() -> dict:
        return {"status": "ok", "engine_version": ENGINE_VERSION, "bundle_version": catalog.version}

    app.include_router(routes.router, tags=["engine"])
    app.include_router(game.router)
    if settings.enable_lab:
        app.include_router(lab.router)
    _mount_dashboard(app, settings.dashboard_dist)
    return app


def _mount_dashboard(app: FastAPI, dist: Path) -> None:
    """Serve the built Engine Lab (dashboard/dist) at /lab/ when it exists."""
    index = dist / "index.html"
    if not index.exists():

        @app.get("/", include_in_schema=False)
        def _root() -> RedirectResponse:
            return RedirectResponse("/docs")

        return

    app.mount("/lab/assets", StaticFiles(directory=dist / "assets"), name="lab-assets")

    @app.get("/", include_in_schema=False)
    def _root_lab() -> RedirectResponse:
        return RedirectResponse("/lab/")

    @app.get("/lab/{path:path}", include_in_schema=False)
    def _lab(path: str) -> FileResponse:
        candidate = (dist / path).resolve()
        if path and candidate.is_file() and dist.resolve() in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(index)  # SPA fallback
