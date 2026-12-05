<div align="center">

![Out Engine project banner](assets/project-banner.svg)

# OUT ENGINE

### A deterministic cricket simulation engine, built for speed and reproducibility

**Data pipeline · FastAPI · Simulation · Engine Lab**

A versioned HTTP service and ball-by-ball match simulator, backed by a prebuilt player-profile bundle and an interactive engineering dashboard.

[Architecture](#architecture) · [API](#api-at-a-glance) · [Engine Lab](#engine-lab) · [Run locally](#run-locally)

</div>

---

## Overview

Out Engine separates cricket simulation from the game client. It provides a single service for player discovery, drafting support, match simulation, batch experiments, and calibration.

The runtime loads its profile bundle into memory at startup. **The simulation path does not query a database or make network calls**, keeping match execution predictable and lightweight.

## Architecture

```mermaid
flowchart TD
    A["Ball-by-ball source data"] --> B["Ingestion + validation"]
    B --> C["PostgreSQL warehouse"]
    C --> D["Profile bundle builder"]
    D --> E["Versioned profile bundle"]
    E --> F["FastAPI service"]
    F --> G["Game backend"]
    F --> H["Engine Lab"]
    F --> I["Client integrations"]
```

| Component | Role |
|---|---|
| Data pipeline | Ingest, normalize, validate, and build player profiles |
| Profile bundle | Versioned runtime data loaded into memory |
| Simulation engine | Deterministic ball-by-ball match simulation |
| FastAPI | Versioned HTTP interface for the engine |
| Engine Lab | Dashboard for match experiments, batch runs, calibration, and notes |

## Simulation characteristics

- **Reproducible:** the same inputs, seed, engine version, and bundle version produce the same match
- **Self-contained runtime:** simulation uses the in-memory bundle rather than querying the warehouse
- **Inspectable:** match output includes innings, scorecards, fall of wickets, delivery-level events, and metadata
- **Experimentable:** run batches and compare simulated outcomes with reference matches
- **Versioned:** responses expose engine and data versions for traceability

A locally measured full T20 simulation is approximately **1.5 ms**; actual performance depends on runtime and hardware.

## Engine Lab

The dashboard provides a practical workspace for understanding and tuning the simulator.

- **Match Lab:** configure teams and conditions, simulate a match, and inspect the delivery ledger
- **Batch Runs:** replay fixtures and examine outcome distributions
- **Calibration:** compare simulated aggregates with reference-match behaviour
- **Players:** search profiles and inspect versions, skills, and observed statistics
- **Notebook:** record observations, challenges, ideas, and decisions alongside experiments

## API at a glance

| Endpoint | Purpose |
|---|---|
| `GET /health` | Service health |
| `GET /v1/meta` | Engine metadata and supported configuration |
| `GET /v1/players` | Search player profiles |
| `GET /v1/team-years` | Browse playable team-year pools |
| `POST /v1/draft/auto-pick` | Recommend a draft pick |
| `POST /v1/draft/arrange` | Arrange a team lineup |
| `POST /v1/matches/simulate` | Simulate one match |
| `POST /v1/matches/batch` | Run a batch of simulations |
| `POST /v1/calibration` | Compare simulation aggregates |

Interactive OpenAPI documentation is available at `/docs` when the service is running. See [docs/integration.md](docs/integration.md) for the integration flow.

## Run locally

**Prerequisites:** Python 3.12+, [uv](https://docs.astral.sh/uv/), Node 22, and PostgreSQL. PostgreSQL is needed for the data pipeline and persistent lab notes; the committed profile bundle lets you start the simulation service without rebuilding the warehouse.

```bash
uv sync
cp .env.example .env
createdb out_engine
uv run alembic upgrade head

# Build the Engine Lab
cd dashboard && npm ci && npm run build && cd ..

# Start the API and dashboard
uv run out-engine serve
```

Open `http://127.0.0.1:8000/lab/` for the Engine Lab and `http://127.0.0.1:8000/docs` for the API.

## Project structure

```text
src/out_engine/
  pipeline/     Data ingestion, validation, profile and bundle building
  warehouse/    SQLAlchemy warehouse models
  sim/          Match rules, outcome model, and simulation loop
  api/          FastAPI routes and request/response contracts
  lab/          Experiment and notebook persistence
dashboard/      React + Vite + TypeScript Engine Lab
migrations/     Alembic database migrations
tests/          Pipeline, simulation, API, and bundle tests
docs/           Study guide, integration, deployment, and model notes
artifacts/      Runtime profile bundle and OpenAPI schema
```

## Quality checks

```bash
uv run pytest
uv run ruff check src tests migrations
uv run mypy src
cd dashboard && npm run build
```

GitHub Actions also runs the project checks and Docker build on pushes.

## Documentation

- [Study guide](docs/study-guide.md)
- [Integration guide](docs/integration.md)
- [Deployment](docs/deployment.md)
- [Simulation model](docs/engine-model.md)
- [Data pipeline](docs/data-pipeline.md)
- [Changelog](CHANGELOG.md)

---

<div align="center">

**OUT ENGINE** · FastAPI · Python · PostgreSQL · React · TypeScript

</div>
