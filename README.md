# Out Engine

The match engine for Out Engine, an indie cricket strategy game. This repository contains three things:

1. **A data pipeline** that turns Cricsheet ball-by-ball data into a universal player pool. Every
   international player gets a separate card for every year they played. For example, Virat Kohli in 2016 rates 87
   as a T20 player and in 2022 rates 84. Teams are format-free team-years ("India 2018"), the thing the game's dice
   lands on, and include the big-8 World Cup squads of 1975-1999 (e.g. West Indies 1983) built from curated career
   records. Every card is playable in both T20 and ODI.
2. **A ball-by-ball simulation engine** with its own versioned HTTP API, built on FastAPI. It deploys on its own
   and is used by the game's backend and frontend, which live in a separate repository.
3. **The Engine Lab**, a dashboard for the founders to tune the engine, run matches and batches, check calibration
   against real cricket, and keep a notebook of observations and challenges.

```
Cricsheet JSON ──▶ data/raw (archived zips + manifest)
                       │  out-engine data ingest
                       ▼
                 PostgreSQL warehouse (matches, innings, deliveries, wickets, players…)
                       │  out-engine data build-bundle   (+ data/curation: classic players, era table, overrides)
                       ▼
          artifacts/profile_bundle.json.gz   (~36,000 playable profiles, squads, engine tables; ~9 MB)
                       │  loaded once at startup (~0.6 s)
                       ▼
          FastAPI service  (/v1/…)  ──▶  game backend / game frontend / Engine Lab (/lab/)
```

The engine never queries a database or the network while it simulates. A full T20 match takes about 1.5 ms.

## The player pool

| Concept | Meaning |
|---|---|
| **Team-year** | What the dice lands on: a team in a calendar year, whatever the format (`india-2018`, `west-indies-1983`), or a big-8 legend team (`india-legends`). Its pool is the players a user drafts one from. 408 team-years (310 full-member, of which 52 are 1975-1999 World Cup squads; 98 associate) plus 8 legend teams. |
| **Card (game card)** | One person-year playing one format, e.g. `t20:year-2018:ba607b88` is Virat Kohli 2018 playing T20. Built from his 2018 T20 data when he played plenty of T20s that year, from his 2018 ODIs converted to T20 when he played none, and a weighted mix in between (batting and bowling separately). Curated legend records (`legend-career`) are game cards too. |
| **`player_id`** | The person. Every card of Kohli shares it. A person may appear in only one team of a match, whichever card was picked. |
| **Version** | The ingredients behind cards: a player in one year of one format (`t20-2016`, `odi-2011`) from ball-by-ball data. A player gets one if they played at least three internationals that year (five for associates whose team has played a World Cup), or any World Cup that year. The lab's "Years by format" and World Cup collections use them. |
| **Converted** | Built from the other format's data, keeping the player's standing among peers. Viv Richards plays T20 like a 96. |
| **Peak** | Each person's best card in a format, among cards built mostly from that format's own data when he has any. |
| **Legend team** | A big-8 country's best 18 players across history (each at his peak), with the same role mix for every country: 2 keepers, 6 frontline bowlers, 2 all-rounders, the best of the rest. |

## Documentation

| Document | For |
|---|---|
| [docs/study-guide.md](docs/study-guide.md) | Understanding everything: data, models, every file, what breaks and why. Start here. |
| [docs/integration.md](docs/integration.md) | Building the game backend: the call-by-call game flow, ids, errors, example clients |
| [docs/deployment.md](docs/deployment.md) | Running it: Render, settings, updating the data, scaling |
| [docs/engine-model.md](docs/engine-model.md) | The ball formula and every tuning knob |
| [docs/data-pipeline.md](docs/data-pipeline.md) | The data steps, team-years, classic players and ratings in detail |
| [data/curation/README.md](data/curation/README.md) | The hand-maintained data files |
| [CHANGELOG.md](CHANGELOG.md) | What changed in each version |

## Quick start (local)

Prerequisites: Python 3.12+ with [uv](https://docs.astral.sh/uv/), Node 22, and PostgreSQL. Postgres is only needed
for the data pipeline and for saving lab notes.

```bash
uv sync                                   # Python dependencies
cp .env.example .env                      # optional; defaults work locally
createdb out_engine                       # once
uv run alembic upgrade head               # create tables (warehouse + lab)

# The profile bundle is committed, so you can run the engine straight away:
(cd dashboard && npm ci && npm run build) # build the Engine Lab
uv run out-engine serve                   # http://127.0.0.1:8000/lab/  ·  API docs at /docs
```

To rebuild everything from Cricsheet (about 6 minutes):

```bash
uv run out-engine data refresh            # download → ingest → stats → validate → build-bundle
```

### Working on the dashboard

```bash
uv run out-engine serve                   # engine on :8000
cd dashboard && npm run dev               # lab on http://localhost:5173/lab/ with hot reload (proxies /v1 to :8000)
```

## Commands

| Command | What it does |
|---|---|
| `uv run out-engine data download` | Fetch the Cricsheet archives plus the people and names registers into `data/raw/`, recording URL, SHA-256 and Last-Modified in `data/raw/manifest.json` |
| `uv run out-engine data ingest` | Normalize the newest downloads into Postgres. Safe to re-run: unchanged files are skipped, revised files are replaced |
| `uv run out-engine data stats` | Refresh player names and register keys, and rebuild `player_match_stats` |
| `uv run out-engine data validate` | Reconcile every match with its source file and run the integrity checks. Exits 1 on problems |
| `uv run out-engine data build-bundle` | Build year versions, team-year cards, classic players, conversions, ratings and squads into `artifacts/profile_bundle.json.gz` (about a minute) |
| `uv run out-engine data refresh` | All of the above, in order. Stops before building the bundle if validation fails |
| `uv run out-engine serve [--port 8000] [--reload]` | Run the FastAPI service and the Engine Lab |
| `uv run out-engine openapi` | Write `artifacts/openapi.json` for client code generation in the game repo |
| `uv run pytest` | Run the tests (ingestion, rules, behaviour, API, bundle) |
| `uv run ruff check src tests migrations && uv run mypy src` | Lint and type-check (CI runs the same) |
| `cd dashboard && npm run build` | Type-check and build the Engine Lab into `dashboard/dist` |

## Repository layout

```
src/out_engine/
  pipeline/      download, ingest, validate, baselines, bowler_types,
                 profiles (year versions), team_years (game cards), legends (classic players), universal, ratings, bundle
  warehouse/     SQLAlchemy models for the normalized warehouse
  sim/           the engine: rules, outcome model, intent, captain, engine loop, batch, calibration
  catalog.py     loads the bundle into memory; search, collections and team-years
  draft.py       AI drafting and batting order
  api/           FastAPI app: catalog, game, simulation and lab routes; API key; uniform errors
  lab/           SQLAlchemy models for experiments and notes
migrations/      Alembic migrations (portable: Postgres and SQLite)
data/curation/   human-maintained inputs: classic players and team-years, era table, bowling-type overrides, rating adjustments
artifacts/       profile_bundle.json.gz (the engine's only data input) and openapi.json
dashboard/       Engine Lab (React + Vite + TypeScript); talks to the engine only through the HTTP API
tests/           pytest suite; tests/fixtures holds five real Cricsheet matches chosen for edge cases
docs/            study guide, integration, deployment, engine model, data pipeline
Dockerfile       one image: dashboard build + API + bundle
render.yaml      Render Blueprint (engine + lab database)
.github/         CI: lint, types, tests, dashboard build, Docker build
```

## Using the engine from the game

The game's backend and frontend should treat this service as the single source of cricket rules. Neither should
recalculate scores, wickets or results. Only the game backend calls the engine, with
`Authorization: Bearer <OUT_ENGINE_API_KEY>`; the full guide is [docs/integration.md](docs/integration.md).

**Over HTTP**, the recommended route:

```bash
# 1. The dice: every team it can land on (kind=legends for the legend roll, team=India for a
#    "same team, different year" re-roll, tier=full to leave out associates)
curl 'http://127.0.0.1:8000/v1/team-years?format=T20'

# 2. The pool for the roll, with everyone already drafted in the room marked unavailable
curl 'http://127.0.0.1:8000/v1/team-years/india-2012?format=T20&exclude_players=ba607b88,462411b3'

# 3. AI seats: the pick an AI drafter makes, and the batting order of a finished XI
curl -X POST http://127.0.0.1:8000/v1/draft/auto-pick -H 'content-type: application/json' \
  -d '{"format": "T20", "team": ["…ids drafted so far"], "options": ["…available ids from step 2"]}'
curl -X POST http://127.0.0.1:8000/v1/draft/arrange -H 'content-type: application/json' \
  -d '{"format": "T20", "players": ["…11 ids"]}'

# 4. Simulate (players are profile ids, listed in batting order)
curl -X POST http://127.0.0.1:8000/v1/matches/simulate -H 'content-type: application/json' -d '{
  "match": {
    "format": "T20", "pitch": "balanced",
    "team_a": {"name": "Room team 1", "players": ["t20:year-2019:ba607b88", "… 10 more"]},
    "team_b": {"name": "Room team 2", "players": ["t20:year-1983:legend-viv-richards", "…"]}
  },
  "seed": 42,
  "include_deliveries": true
}'
```

Rooms, turns, dice, re-rolls, timers and tournaments (2, 4 or 8 seats) belong to the game backend; the engine plays
one match between two teams at a time, fast enough for a whole knockout in milliseconds.

The response holds both innings with full scorecards, fall of wickets, an over-by-over summary and every delivery
(intent, outcome, extras, wicket, running score and a one-line commentary). It also carries the result, the player of
the match, the match-day conditions, the seed, and the engine and data versions. The same seed, inputs, engine version
and bundle version always give the same match, so the game can store just the seed and replay a match later.

**Room rule:** a person can be in only one team. The engine rejects a match where the same `player_id` appears on
both sides in any version. Rooms with more than two teams live in the game backend, which should enforce the same
rule across all its teams using `player_id`, and pass the taken ids to `exclude_players` when showing a pool.

| Endpoint | Purpose |
|---|---|
| `GET /health`, `GET /v1/meta` | Liveness, versions, formats, pitches, tunable parameters and limits |
| `GET /v1/team-years?format=` | Everything the dice can land on: `team`, `kind` (`year`/`legends`), `tier`, `exclude_players`; each with pool size, players still available and strength (its best XI's average rating) |
| `GET /v1/team-years/{id}?format=` | A team-year's pool, each card marked `available` given `exclude_players` |
| `POST /v1/draft/auto-pick` | The option an AI drafter takes, and why (fills a keeper, five bowlers, five batters) |
| `POST /v1/draft/arrange` | Batting order (each player's usual slot) and keeper for an XI |
| `GET /v1/snapshots?format=` | Collections: team-years, legend teams, years by format, World Cups, Legends |
| `GET /v1/snapshots/{id}/squads?format=` | Preset XIs in a collection, for the format being played |
| `GET /v1/players` | Search: `q`, `format`, `snapshot`, `team`, `role`, `peak_only`, `origin`, `exclude_players`, `game_cards`, `sort` |
| `GET /v1/players/{id}` | Full profile with stats, skills, provenance and every other version of the person |
| `POST /v1/matches/simulate` | One match, ball by ball |
| `POST /v1/matches/simulate-external` | Simulate OUT Cricket's existing historical cards; always plain ties, never super overs |
| `POST /v1/matches/batch` | Many matches, aggregated (win rates, score distribution, top performers) |
| `POST /v1/calibration` | Simulated aggregates compared with real matches |
| `/v1/lab/experiments`, `/v1/lab/notes` | Engine Lab storage (can be disabled) |

Errors always look like `{"error": {"code", "message", "issues": [{"field", "message"}]}}`. Invalid teams return 422
with one issue per problem, for example `team_b.players[0]: V Kohli is already in the other team (in some version)`.
The full schema is in `artifacts/openapi.json` and at `/docs` on a running server.

**As a Python library**, if the game backend is Python:

```python
from out_engine.catalog import Catalog
from out_engine.sim import Engine, MatchSetup, TeamSetup

engine = Engine(Catalog.from_path("artifacts/profile_bundle.json.gz"))
result = engine.simulate(MatchSetup(team_a=TeamSetup(players=[...]), team_b=TeamSetup(players=[...])), seed=7)
```

## The Engine Lab

Open `/lab/` on a running engine. It has five sections:

- **Match lab.** Pick a collection (team-years such as 1983, legend teams, a World Cup, legends), load an XI, swap in anyone from
  any year, reorder the batting and choose a pitch and toss, then play a match. Swap search hides people already in
  either team. You get a scoreboard, a worm chart, scorecards and a ball-by-ball ledger in scorebook notation. Pick
  any ball to see the batter's intent and the exact odds the engine sampled from.
- **Batch runs.** Replay a fixture up to 2,000 times. You get win share, the first-innings score distribution, phase
  run rates and the top performers.
- **Calibration.** Compare the engine with real full-member internationals on 19 measures, such as average and spread
  of totals, chasing success, boundaries, dot balls, phase run rates and dismissal types.
- **Players.** Search anyone by full name, filter by collection, role, data source and peak versions, and open a
  profile with its rating year by year, every version, observed stats and provenance.
- **Notebook.** Notes typed as observation, challenge, idea or decision, with tags and an open or resolved status.
  Each note can link to a saved experiment, and opening an experiment restores its teams, settings and seed exactly.

## Deployment

The service is one Docker image (API + player data + Engine Lab) with no runtime dependency on the warehouse. It
runs in two sizes from the same code: **lite** loads only the 16,228 game cards (about 270 MB of memory, identical
matches) and is what `render.yaml` deploys today on Render's free plan; **full** loads everything and adds the
online lab (about 450 MB, paid plan later). Founders run the full engine and the lab on a laptop. GitHub Actions
(`.github/workflows/ci.yml`) runs lint, type checks, tests, the dashboard build and a Docker build on every push.

- **The game backend** sends `Authorization: Bearer <OUT_ENGINE_API_KEY>` on every `/v1` call.
- **Free plan:** Render sleeps idle services after ~15 minutes; the engine pings its own `/health` every 10 minutes
  (`OUT_ENGINE_KEEP_AWAKE`) so it stays awake.

Step by step, every setting, data updates and scaling: [docs/deployment.md](docs/deployment.md).

## Current state and known limitations

What works today, with each item verified by tests or a live run:

- **Data:** 3,627 men's T20Is and 2,596 men's ODIs are ingested, which is 2.19 million deliveries. Every match
  reconciles exactly with its source file, and re-ingesting changes nothing.
- **Player pool:** 8,071 person-years with a game card in each format, from 9,902 ball-by-ball year versions (4,675
  T20 and 5,227 ODI), 438 curated pre-2003 players (731 World Cup squad places, 43 of them also legend career cards).
  36,032 profiles in all. 408 team-years and 8 legend teams for the dice, with a pool and a best XI each.
- **Game flow:** an end-to-end run of a 4-seat room (11 rounds, re-rolls, one legend roll each, AI picks, auto
  batting orders, then a knockout) works through the HTTP API alone; `tests/test_api.py` drafts and plays one.
- **Engine:** both formats run with wides, no-balls, free hits, byes and leg-byes, seven dismissal types, strike
  rotation, bowler quotas, no consecutive overs, all-out, overs and target endings, and ties. Match-day conditions
  shared by both sides create realistic collapses and big-scoring days.
- **Calibration:** both formats land within tolerance on all 19 measures. T20 first innings average 173.5 simulated
  against 172.8 real. ODI runs about 4% high on totals and 11% high on sixes, which is the first thing to refine in
  the lab.

Known limitations:

- **Pre-2003 players are career records, not seasons.** `data/curation/classic_players.csv` holds career ODI
  figures and World Cup squads from Wikipedia; strike rates (not on Wikipedia) were typed from memory by the
  assistant that built this and players under ~700 runs use the typical tempo for their batting slot. So Viv Richards
  plays the same in West Indies 1979 and 1983. The pre-2002 rows of `era_baselines.csv` are approximations. Verify
  against a trusted source before release; per-season figures need a licensed source.
- **Only big-8 World Cup years before 2003.** 1975, 1979, 1983, 1987, 1992, 1996 and 1999; no associates and no
  non-World-Cup years (add rows to `classic_team_years.csv` to extend).
- **Legend teams differ a little in strength.** In T20, Sri Lanka Legends' best XI averages about 86 against 89-92
  for the others.
- **Conversion between formats is a game-design choice.** A player converted to the other format keeps the same
  standing among peers. That is why Viv Richards plays T20 like a 96, and why Kohli's best ODI years also rate highly
  when converted to T20. Real cross-format skill is less perfectly correlated.
- **Afghanistan is missing.** Cricsheet withholds matches involving Afghanistan men.
- **Bowling styles and batting hands are not in Cricsheet.** Pace or spin is inferred and correct for 74 of 75
  well-known bowlers checked, with overrides in `data/curation/bowling_types.csv`. Left- and right-handed matchups are
  not modelled.
- **Associate players can still rate high.** Some associate bowlers who rack up wickets against very weak teams rate
  higher than they should, though team averages are sensible.
- **Scope gaps:** no super overs (ties are reported as ties), no rain rules, and no captaincy tactics beyond automatic
  bowling changes.
- **Ratings are a taste.** The rating blend (average versus strike rate per format), the top of the scale and the
  all-time XI rule (best five years) are product decisions, and each is one constant in `pipeline/ratings.py` or
  `pipeline/bundle.py`. The simulator does not use ratings, only each profile's outcome ratios.

**Licensing:** Cricsheet data is released under the Open Data Commons Attribution License. Any public redistribution
of the raw data or of derived data, including the bundle, must credit Cricsheet. The pre-2003 squads and career
figures come from Wikipedia (CC BY-SA 4.0), which asks for attribution and share-alike. Check the current terms
before a public release.

Details: [docs/engine-model.md](docs/engine-model.md) (how a ball is decided, and what is data versus design) and
[docs/data-pipeline.md](docs/data-pipeline.md) (layers, provenance, validation, versions, team-years, classic
players and ratings).
