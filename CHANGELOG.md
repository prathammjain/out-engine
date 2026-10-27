# Changelog

Versions of the service (`pyproject.toml`). The simulation code has its own version (`ENGINE_VERSION`, in every
match response) and the player data has a bundle version (date + content hash).

## 0.6.0 (2026-10-26)

OUT Cricket integration.

- `POST /v1/matches/simulate-external` accepts the game's stable historical card IDs, maps known identities to the
  closest format/year profile, and transparently reports role/rating fallbacks for cards outside the engine bundle.
- The game-facing schema has no super-over option and always simulates with `super_over=false`; ODI uses 50 overs,
  while T20 World Cup and IPL use 20 overs.
- `Engine.simulate` can receive a request-scoped profile catalog without mutating the shared bundle. Existing profile
  endpoints and simulations keep their previous behavior and engine version.

## 0.5.0 (2026-10-26)

Speed and security.

- **Faster:** answers over 1 KB are gzip-compressed (a ball-by-ball T20: 96 KB → 8 KB); big answers are written
  with orjson; the bundle is read with orjson; player name search uses an index built at start-up; pandas is no
  longer loaded by the running service. Measured on the lite server: a ball-by-ball T20 request 9.1 → 3.8 ms,
  memory 270 → 233 MB.
- **Safer:** request size caps; `X-Content-Type-Options`, `X-Frame-Options` and `Referrer-Policy` headers;
  `OUT_ENGINE_DOCS_ENABLED` (off on Render); the Docker image runs as an unprivileged user; Vite updated to 5.4.21.
  Python dependencies: no known vulnerabilities (pip-audit).
- **Fixed:** Dav Whatmore's 1979 card had NaN ratios (his source years were reversed). Years are now sorted, an
  invalid classic profile stops the build, and the bundle is written with `allow_nan=False`.

## 0.4.0 (2026-10-26)

From the backend integration review.

- **Super overs** (engine `sim-0.2.0`): a tied match is settled ball by ball with ICC super overs (three batters,
  one bowler, repeated with the order swapped if tied again). Responses gain `super_overs`; `result.type` can be
  `super_over`. `super_over: false` in the request keeps a plain tie. Untied matches are unchanged for the same
  seed. Calibration still 19/19 in both formats.
- **Draft slots:** every card carries `draft_slot` (OP, BAT, WK, AR, PACE, SPIN) and `batting_position`.

## 0.3.1 (2026-10-25)

- `OUT_ENGINE_KEEP_AWAKE`: the engine pings its own public `/health` every 10 minutes so Render's free plan never
  puts it to sleep. On in `render.yaml`.

## 0.3.0 (2026-10-25)

Out Engine Lite: free hosting with identical matches.

- `build-bundle` also writes `artifacts/profile_bundle_lite.json.gz`: only the 16,228 game cards (3.5 MB). An
  engine loading it uses about 270 MB of memory (peak 290 MB under load) instead of 450 MB and plays exactly the
  same matches (tested). Calibration and lab-only collections are unavailable in lite; `/v1/meta` reports `lite`.
- `render.yaml` now deploys the lite engine on Render's free plan with the online lab off; the full, paid setup is
  kept in the file, commented, for later.
- pandas is loaded only when calibration runs (35 MB less memory).
- The lab gate fails closed: without a lab token, the API key protects the lab.

## 0.2.0 (2026-10-25)

Game-ready release: the dice-and-draft gameplay, pre-2003 teams, and deployment.

- **Team-years.** Format-free teams for the dice ("India 2012"): everyone who played for a team in a year, one card
  per playing format, leaning on the other format only when the room's format has little data. 408 team-years.
- **Legend teams.** 18-player pools for the big 8 (India Legends…), each player at his peak, same role mix for every
  country.
- **Pre-2003 team-years.** The big-8 squads of every World Cup from 1975 to 1999 (52 team-years, 438 players) from
  curated career records (`data/curation/classic_players.csv`, `classic_team_years.csv`), replacing `legends.csv`.
  Short records are pulled toward typical players; classic players are linked to their Cricsheet identity by name and
  team.
- **Game endpoints.** `GET /v1/team-years`, `GET /v1/team-years/{id}`, `POST /v1/draft/auto-pick`,
  `POST /v1/draft/arrange`; `game_cards` filter on `/v1/players`.
- **Peaks and legacy** use game cards only.
- **Security.** Optional `OUT_ENGINE_API_KEY` guards every `/v1` route; the lab token also works.
- **Deployment.** `render.yaml` (Render Blueprint), conditional migrations in the Docker image, `postgres://` URLs
  accepted, GitHub Actions CI (tests, dashboard, Docker image).
- **Docs.** Study guide, integration guide, deployment guide.
- Engine (`sim-0.1.0`) unchanged; calibration still 19/19 in both formats.

## 0.1.0 (2026-10-24)

First build: Cricsheet pipeline and warehouse, every-year player versions with opposition-adjusted, shrunk ratios,
fans'-taste ratings, universal format conversion, 43 curated legends, the ball-by-ball engine with calibration, the
v1 API and the Engine Lab.
