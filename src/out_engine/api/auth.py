"""Access control for the engine endpoints.

When `OUT_ENGINE_API_KEY` is set, every /v1 engine and game route needs
`Authorization: Bearer <key>`. The game backend holds the API key; founders using the Engine Lab
can send the lab token instead, which opens the lab endpoints as well. /health, the docs and the
dashboard's static files stay open. With no key set (local development) everything is open.
"""

import secrets
from typing import Annotated

from fastapi import Header, Request

from out_engine.api.errors import ApiError


def require_api_key(request: Request, authorization: Annotated[str | None, Header()] = None) -> None:
    settings = request.app.state.settings
    if not settings.api_key:
        return
    supplied = (authorization or "").removeprefix("Bearer ").strip()
    secrets_ok = (settings.api_key, settings.lab_token)
    if not any(secret and secrets.compare_digest(supplied, secret) for secret in secrets_ok):
        raise ApiError(401, "unauthorized", "API key missing or invalid")
