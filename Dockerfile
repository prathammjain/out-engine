# Out Engine service: simulation API + Engine Lab dashboard + profile bundle in one image.
# The warehouse / data pipeline is NOT needed at runtime; the engine reads the bundle file.
# A database is needed only for the lab's notes and experiments (OUT_ENGINE_ENABLE_LAB=true).
#
#   docker build -t out-engine .
#   docker run -p 8000:8000 -e OUT_ENGINE_API_KEY=... -e OUT_ENGINE_LAB_DATABASE_URL=postgresql://... out-engine
#   docker run -p 8000:8000 -e OUT_ENGINE_API_KEY=... -e OUT_ENGINE_ENABLE_LAB=false out-engine   # engine only
#   add -e OUT_ENGINE_BUNDLE_PATH=/app/artifacts/profile_bundle_lite.json.gz for the lite engine (~290 MB)

FROM node:22-alpine AS dashboard
WORKDIR /dashboard
COPY dashboard/package.json dashboard/package-lock.json ./
RUN npm ci
COPY dashboard/ ./
RUN npm run build

FROM python:3.12-slim AS runtime
COPY --from=ghcr.io/astral-sh/uv:0.9.26 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
COPY alembic.ini ./
COPY migrations ./migrations
COPY artifacts/profile_bundle.json.gz artifacts/profile_bundle_lite.json.gz ./artifacts/
COPY --from=dashboard /dashboard/dist ./dashboard/dist
RUN uv sync --frozen --no-dev
ENV PATH="/app/.venv/bin:$PATH" \
    OUT_ENGINE_BUNDLE_PATH=/app/artifacts/profile_bundle.json.gz \
    OUT_ENGINE_DASHBOARD_DIST=/app/dashboard/dist
# Run as an unprivileged user: a bug in the service cannot write to the image or act as root.
RUN useradd --system --uid 10001 --no-create-home engine
USER engine
EXPOSE 8000
HEALTHCHECK CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')"
# With the lab on, apply its table migrations first (idempotent). Then serve on $PORT (set by hosts like Render).
CMD ["sh", "-c", "if [ \"${OUT_ENGINE_ENABLE_LAB:-true}\" != \"false\" ]; then alembic -x url=${OUT_ENGINE_LAB_DATABASE_URL:-$OUT_ENGINE_DATABASE_URL} upgrade head || exit 1; fi; exec uvicorn out_engine.api.app:create_app --factory --host 0.0.0.0 --port ${PORT:-8000}"]
