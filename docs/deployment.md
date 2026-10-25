# Deploying the engine

The engine is one Docker image: the FastAPI service, the player data (`artifacts/profile_bundle.json.gz`) and the
built Engine Lab. It does not need the data warehouse at runtime. A database is needed only for the lab's notes and
saved experiments.

```
Players' browsers ──▶ game frontend ──▶ game backend ──(Authorization: Bearer API key)──▶ engine (Render)
Founders' browsers ──────────────────────────────────────(lab token)────────────────────▶ engine /lab/
                                                                                            │
                                                                     lab notes ──▶ Render Postgres
```

Only the game backend calls the engine. Browsers of players never do: the backend owns rooms, turns and the API key.

## Render, step by step

The repository contains `render.yaml`, a Render "Blueprint" that creates everything in one go.

1. Push the repository to GitHub (already done: `prathammjain/out-engine`, private).
2. In Render: **New → Blueprint**, connect GitHub, pick `out-engine`. Render reads `render.yaml` and proposes:
   - `out-engine`, a Docker web service on the **Standard** plan (2 GB memory) in Singapore;
   - `out-engine-lab-db`, a small Postgres for lab notes, reachable only from Render services.
3. Click **Apply**. The first build takes a few minutes: it builds the dashboard, installs Python packages and copies
   the player data into the image. When it is live, `https://<your-service>.onrender.com/health` answers
   `{"status":"ok", ...}`.
4. Open the service's **Environment** tab and copy the two generated secrets:
   - `OUT_ENGINE_API_KEY` goes into the game backend's settings. The backend sends it on every call as
     `Authorization: Bearer <key>`.
   - `OUT_ENGINE_LAB_TOKEN` is for founders. Open `https://<your-service>.onrender.com/lab/`, paste it once, and the
     browser remembers it.
5. Every push to `main` redeploys automatically (`autoDeploy: true`). GitHub Actions runs the tests and builds the
   Docker image on every push, so a broken change shows up there first.

### Why these choices

| Choice | Reason |
|---|---|
| Standard plan (2 GB) | The engine keeps all 36,032 player cards in memory: about 450 MB after start-up (measured). The Starter plan's 512 MB would leave almost nothing for simulations and would risk out-of-memory restarts. |
| Singapore region | Closest Render region to India. Put the game backend in the same region: every simulate call then takes a few milliseconds of network time instead of a few hundred. Change both `region:` lines if the backend lives elsewhere. |
| `basic-256mb` Postgres | Lab notes are tiny. Render's free Postgres is deleted after 30 days, so it is not used. |
| `OUT_ENGINE_CORS_ORIGINS` empty | No website calls the engine from a browser. The lab is served by the engine itself, so it needs no CORS. |

Plan names and prices change from time to time; check Render's pricing page. If the plan names in `render.yaml`
are rejected, pick the nearest equivalent in the dashboard (at least 1 GB of memory for the web service).

### Engine without the lab

For a second, game-only deployment, set `OUT_ENGINE_ENABLE_LAB=false`. The lab endpoints disappear, no database is
needed and no migrations run at start-up.

## Settings

All settings are environment variables. Defaults suit local development; see `.env.example`.

| Variable | Default | On Render | Purpose |
|---|---|---|---|
| `OUT_ENGINE_API_KEY` | empty = open | generated | Required on every `/v1` engine call when set. The lab token is accepted too. |
| `OUT_ENGINE_LAB_TOKEN` | empty | generated | Required on `/v1/lab/*`; founders paste it into the lab. If it is not set, the API key guards the lab instead; the lab is open only when neither is set. |
| `OUT_ENGINE_ENABLE_LAB` | `true` | `true` | `false` removes the lab endpoints and the need for a database. |
| `OUT_ENGINE_LAB_DATABASE_URL` | the warehouse URL | from the Render database | Lab notes and experiments. `postgres://` and `postgresql://` URLs are accepted as they come. |
| `OUT_ENGINE_DATABASE_URL` | `postgresql+psycopg://localhost/out_engine` | not set | The warehouse. Only the offline data pipeline uses it. |
| `OUT_ENGINE_CORS_ORIGINS` | `http://localhost:5173` | empty | Browser origins allowed to call the API directly. |
| `OUT_ENGINE_MAX_BATCH_MATCHES` | `2000` | `2000` | Largest batch or calibration run accepted. |
| `OUT_ENGINE_BUNDLE_PATH` | `artifacts/profile_bundle.json.gz` | set by the image | Where the player data is. |
| `PORT` | `8000` | set by Render | The port the container listens on. |

`/health`, `/docs` (interactive API documentation) and the lab's page files stay open without a key; they contain no
player data. Everything under `/v1` needs the key once one is set.

## Updating the player data

The data is built offline on a founder's machine, then shipped as a file in the repository:

```bash
uv run out-engine data refresh          # download Cricsheet → ingest → validate → build-bundle (~6 minutes)
uv run pytest -q                        # the tests check the new bundle too
git add artifacts/profile_bundle.json.gz artifacts/openapi.json
git commit -m "Refresh player data from Cricsheet"
git push                                # Render redeploys with the new data
```

Each bundle has a version such as `20261024-362ff37a` (date + content hash). Every simulation response carries the
engine version and the bundle version, so a stored match can always be traced to the data that produced it.

The bundle is about 9 MB and every refresh adds a new copy to git history. That is fine for years of monthly
refreshes. If the repository ever grows uncomfortable, move the bundle to Git LFS or a release asset.

## Checking a deployment

```bash
curl https://<service>.onrender.com/health
curl -H "Authorization: Bearer $OUT_ENGINE_API_KEY" https://<service>.onrender.com/v1/meta
curl -H "Authorization: Bearer $OUT_ENGINE_API_KEY" "https://<service>.onrender.com/v1/team-years?kind=legends"
```

Render shows logs and memory use per service. Watch memory after the first deploy; it should settle around 450 to
550 MB.

## Other hosts

The image runs anywhere that runs Docker and sets `PORT`:

```bash
docker build -t out-engine .
docker run -p 8000:8000 -e OUT_ENGINE_API_KEY=... -e OUT_ENGINE_LAB_TOKEN=... \
  -e OUT_ENGINE_LAB_DATABASE_URL=postgresql://user:pass@host/out_engine_lab out-engine
```

Railway, Fly.io, Google Cloud Run and a plain VPS all work with the same image. Give the container at least 1 GB of
memory.

## Scaling later

- Measured on a laptop, one process answers a T20 simulate call in about 9 ms with every ball included (a 96 KB
  response), or about 2 ms with `include_deliveries: false` (14 KB): roughly 110 to 500 matches a second. Batch runs
  of thousands of matches are the heavy calls; they are meant for the lab.
- To use more CPU, raise the worker count (`WEB_CONCURRENCY=2`, read by uvicorn). Each worker loads its own copy of
  the data, so memory grows by about 450 MB per worker.
- The engine keeps no state between requests (apart from lab notes in the database), so several instances behind a
  load balancer need no coordination.
