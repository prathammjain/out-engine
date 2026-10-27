"""FastAPI application factory for the Out Engine service.

Run locally:  uv run out-engine serve   (API docs at /docs, Engine Lab at /lab/ when built)
"""

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from out_engine import ENGINE_VERSION, __version__
from out_engine.api import game, lab, routes
from out_engine.api.errors import install_error_handlers
from out_engine.catalog import Catalog
from out_engine.external import ExternalProfileResolver
from out_engine.settings import Settings, get_settings
from out_engine.sim import Engine

log = logging.getLogger("out_engine")
KEEP_AWAKE_EVERY_SECONDS = 600  # Render's free plan sleeps after ~15 minutes without inbound requests


async def _keep_awake(url: str) -> None:
    """Ping our own public /health every 10 minutes so a free-plan host never puts the service to sleep."""
    async with httpx.AsyncClient(timeout=30) as client:
        while True:
            await asyncio.sleep(KEEP_AWAKE_EVERY_SECONDS)
            try:
                await client.get(url)
            except httpx.HTTPError as exc:  # a missed ping only means the next one tries again
                log.warning("keep-awake ping failed: %s", exc)


@asynccontextmanager
async def _lifespan(app: FastAPI):
    task = None
    if app.state.settings.keep_awake:
        public = os.environ.get("RENDER_EXTERNAL_URL", "")  # set by Render on every web service
        if public:
            task = asyncio.create_task(_keep_awake(f"{public.rstrip('/')}/health"))
            log.info("keep-awake: pinging %s/health every %ss", public, KEEP_AWAKE_EVERY_SECONDS)
        else:
            log.warning("keep-awake is on but RENDER_EXTERNAL_URL is not set; nothing to ping")
    yield
    if task:
        task.cancel()


def create_app(settings: Settings | None = None, catalog: Catalog | None = None) -> FastAPI:
    settings = settings or get_settings()
    catalog = catalog or Catalog.from_path(settings.bundle_path)
    app = FastAPI(
        title="Out Engine API",
        version=__version__,
        description="Ball-by-ball cricket simulation engine with historical player profiles. "
        "Data: Cricsheet (ODC-BY 1.0).",
        lifespan=_lifespan,
        docs_url="/docs" if settings.docs_enabled else None,
        redoc_url="/redoc" if settings.docs_enabled else None,
        openapi_url="/openapi.json" if settings.docs_enabled else None,
    )
    app.state.settings = settings
    app.state.catalog = catalog
    app.state.engine = Engine(catalog)
    app.state.external_profile_resolver = ExternalProfileResolver(catalog)
    origins = [o.strip() for o in settings.cors_origins.split(",") if o.strip()]
    if origins:
        app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["*"], allow_headers=["*"])

    @app.middleware("http")
    async def _security_headers(request, call_next):  # browsers: no MIME sniffing, no framing, no referrer leaks
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    # Compress answers over 1 KB: a ball-by-ball T20 shrinks from ~100 KB to ~15 KB on the wire.
    app.add_middleware(GZipMiddleware, minimum_size=1024)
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
