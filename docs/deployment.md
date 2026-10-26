# Deploying the engine

The engine is one Docker image: the FastAPI service, the player data and the built Engine Lab. It does not need the
data warehouse at runtime. It comes in two sizes, from the same code:

| | **Lite** (deployed today, free) | **Full** (later, paid) |
|---|---|---|
| Player data | `artifacts/profile_bundle_lite.json.gz`: the 16,228 game cards | `artifacts/profile_bundle.json.gz`: all 36,032 cards |
| Memory | about 270 MB, peak 290 MB under heavy use (measured) | about 450 MB |
| Matches | identical to full (same cards, same seed, same match; tested) | |
| Game endpoints (dice, pools, AI draft, simulate) | yes | yes |
| Engine Lab online, calibration, per-format and World Cup collections | no: run the lab on a laptop | yes |
| Render plan | Free (512 MB) | Standard (2 GB) + a small Postgres |

Both bundles are built together by `uv run out-engine data build-bundle`, so they never drift apart.

```
Players' browsers ──▶ game frontend ──▶ game backend ──(Authorization: Bearer API key)──▶ lite engine (Render, free)
Founders ──▶ full engine + Engine Lab on a laptop (uv run out-engine serve → http://127.0.0.1:8000/lab/)
```

Only the game backend calls the engine. Browsers of players never do: the backend owns rooms, turns and the API key.

## Render (free), step by step

The repository contains `render.yaml`, a Render "Blueprint" that sets everything up.

1. Push the repository to GitHub (already done: `prathammjain/out-engine`, private).
2. In Render: **New → Blueprint**, connect GitHub, pick `out-engine`. Render reads `render.yaml` and proposes one
   service, `out-engine`, a Docker web service on the **Free** plan in Singapore, loading the lite bundle, with the
   online lab switched off (so no database).
3. Click **Apply**. The first build takes a few minutes. When it is live,
   `https://<your-service>.onrender.com/health` answers `{"status":"ok", ...}`.
4. Open the service's **Environment** tab and copy the generated `OUT_ENGINE_API_KEY` into the game backend's
   settings. The backend sends it on every call as `Authorization: Bearer <key>`.
5. Every push to `main` redeploys automatically. GitHub Actions runs the tests and builds and starts the lite image on
   every push, so a broken change shows up there first.

**Free plan limits** (Render's rules at the time of writing; check their pricing page):

- The service would **sleep after about 15 minutes without requests**. To prevent that, `OUT_ENGINE_KEEP_AWAKE`
  makes the engine call its own public `/health` every 10 minutes (`RENDER_EXTERNAL_URL`, set by Render), which
  counts as a visit. If it ever does sleep (for example after Render restarts it), the next request wakes it in
  about a minute, so keep a generous timeout (90 s) on the game backend's calls.
- Free instance hours are limited per account each month (750 at the time of writing). One always-awake service
  uses about 744 in a 31-day month, so **keep only one free service running** in the account.
- A small share of CPU: one T20 match still takes milliseconds, but batch runs are capped at 200 matches
  (`OUT_ENGINE_MAX_BATCH_MATCHES`). Batches are a lab tool anyway.
- A monthly allowance of free running hours per account.

## Moving to the full engine later

When there is money for it: in `render.yaml` set `plan: standard`, point `OUT_ENGINE_BUNDLE_PATH` at
`/app/artifacts/profile_bundle.json.gz`, set `OUT_ENGINE_ENABLE_LAB` to `"true"`, and uncomment the lab token and
database block at the bottom of the file. Push; Render applies it. Then:

- `OUT_ENGINE_LAB_TOKEN` (generated) is for founders: open `https://<your-service>.onrender.com/lab/` and paste it
  once.
- The engine needs at least 1 GB of memory: it keeps all 36,032 cards in memory (about 450 MB measured).
- Keep the engine in the same region as the game backend: a simulate call then costs a few milliseconds of network
  time instead of a few hundred. Singapore is the closest Render region to India.
- Lab notes go into a small Postgres (`basic-256mb`). Render's free Postgres is deleted after 30 days, so it is not
  used.

## Settings

All settings are environment variables. Defaults suit local development; see `.env.example`.

| Variable | Default | On Render | Purpose |
|---|---|---|---|
| `OUT_ENGINE_API_KEY` | empty = open | generated | Required on every `/v1` engine call when set. The lab token is accepted too. |
| `OUT_ENGINE_LAB_TOKEN` | empty | (full only) | Required on `/v1/lab/*`; founders paste it into the lab. If it is not set, the API key guards the lab instead; the lab is open only when neither is set. |
| `OUT_ENGINE_ENABLE_LAB` | `true` | `false` (lite) | `false` removes the lab endpoints and the need for a database. |
| `OUT_ENGINE_LAB_DATABASE_URL` | the warehouse URL | (full only) | Lab notes and experiments. `postgres://` and `postgresql://` URLs are accepted as they come. |
| `OUT_ENGINE_DATABASE_URL` | `postgresql+psycopg://localhost/out_engine` | not set | The warehouse. Only the offline data pipeline uses it. |
| `OUT_ENGINE_CORS_ORIGINS` | `http://localhost:5173` | empty | Browser origins allowed to call the API directly. |
| `OUT_ENGINE_MAX_BATCH_MATCHES` | `2000` | `200` (lite) | Largest batch or calibration run accepted. |
| `OUT_ENGINE_BUNDLE_PATH` | `artifacts/profile_bundle.json.gz` | the lite bundle | Which player data to load: full or lite. |
| `OUT_ENGINE_KEEP_AWAKE` | `false` | `true` | Ping our own public `/health` every 10 minutes so the free plan never sleeps |
| `OUT_ENGINE_DOCS_ENABLED` | `true` | `false` | Interactive docs at `/docs` and the schema at `/openapi.json`. Off online; the schema is in `artifacts/openapi.json`. |
| `PORT` | `8000` | set by Render | The port the container listens on. |

`/health` and the lab's page files stay open without a key; they contain no player data. Everything under `/v1`
needs the key once one is set. Online, `/docs` and `/openapi.json` are switched off (`OUT_ENGINE_DOCS_ENABLED`).

**Other protections, always on:** request sizes are capped (teams of at most 20 ids, 100 auto-pick options, 5,000
characters of `exclude_players`), every answer carries `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`
and `Referrer-Policy: no-referrer`, keys are compared in constant time, and the container runs as an unprivileged
user. The player files are checked at build time: a NaN or infinity anywhere stops the build.

## Updating the player data

The data is built offline on a founder's machine, then shipped as a file in the repository:

```bash
uv run out-engine data refresh          # download Cricsheet → ingest → validate → build-bundle (~6 minutes)
uv run pytest -q                        # the tests check the new bundle too
git add artifacts/                     # both bundles and the API schema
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

Render shows logs and memory use per service. Watch memory after the first deploy: about 270 MB for lite, 450 to
550 MB for full.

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
