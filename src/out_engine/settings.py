"""Runtime configuration, read from environment variables (or a local .env file)."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="OUT_ENGINE_", extra="ignore")

    # Warehouse used by the offline data pipeline (ingest, ETL, profile building).
    database_url: str = "postgresql+psycopg://localhost/out_engine"
    # Database used by the running service for lab experiments and notes.
    # Defaults to the warehouse database; can point at a separate, small database.
    lab_database_url: str | None = None

    raw_data_dir: Path = PROJECT_ROOT / "data" / "raw"
    curation_dir: Path = PROJECT_ROOT / "data" / "curation"
    bundle_path: Path = PROJECT_ROOT / "artifacts" / "profile_bundle.json.gz"

    # Service options
    # Secret the game backend sends as "Authorization: Bearer <key>" on every /v1 call. Empty = open
    # (local development). Always set it on a deployed engine.
    api_key: str = ""
    enable_lab: bool = True
    # Ping our own public URL every 10 minutes so a free-plan host (Render) never sleeps. Needs RENDER_EXTERNAL_URL.
    keep_awake: bool = False
    # Interactive API docs at /docs and the schema at /openapi.json. Turn off on public deployments.
    docs_enabled: bool = True
    # Optional shared secret for the lab endpoints (send as "Authorization: Bearer <token>").
    # Leave empty for local use; set it whenever the service is reachable by others.
    lab_token: str = ""
    cors_origins: str = "http://localhost:5173"
    dashboard_dist: Path = PROJECT_ROOT / "dashboard" / "dist"
    max_batch_matches: int = 2000

    @property
    def effective_lab_database_url(self) -> str:
        return self.lab_database_url or self.database_url


@lru_cache
def get_settings() -> Settings:
    return Settings()
