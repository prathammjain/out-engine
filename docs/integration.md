# Connecting the game to the engine

This is the guide for whoever builds the game backend. It explains which engine calls the game makes, in what order,
and what comes back. The full schema of every request and response is in `artifacts/openapi.json` and at `/docs` on
any running engine.

## Who talks to whom

```
Game frontend (browser / app)
      │  your own game API: rooms, turns, chat, accounts…
      ▼
Game backend  ── keeps rooms, players, who drafted whom, re-rolls left, tournament brackets
      │  HTTPS + "Authorization: Bearer <OUT_ENGINE_API_KEY>"
      ▼
Out Engine    ── knows every player card, every team-year, and plays matches ball by ball
```

The frontend never calls the engine. The engine's key must stay secret, and the room rules (who has drafted whom,
whose turn it is) live in the backend. The backend asks the engine questions and forwards what the players should see.

## The basics

- **Base URL:** `https://<your-engine>.onrender.com` in production, `http://127.0.0.1:8000` locally (no key needed
  locally unless you set one).
- **Free hosting:** the engine keeps itself awake on Render's free plan by pinging itself every 10 minutes. If it
  ever does sleep (after a restart), the first call takes about a minute, so use a 90-second timeout.
- **Auth:** every `/v1` call sends `Authorization: Bearer <OUT_ENGINE_API_KEY>`. A missing or wrong key gives `401`.
- **Compression:** send `Accept-Encoding: gzip` (most HTTP clients, including `fetch` and `httpx`, do it and unzip
  automatically). A ball-by-ball T20 is about 8 KB compressed instead of 96 KB.
- **Format:** JSON in, JSON out. Every room plays one format, `T20` or `ODI`, and passes it as `format`.
- **Versioning:** paths start with `/v1`. Breaking changes would come as `/v2`. Every match result carries
  `engine_version` (the simulation code) and `bundle_version` (the player data).

### The ids you will see

| Id | Example | Meaning |
|---|---|---|
| Team-year id | `india-2012`, `west-indies-1983`, `india-legends` | What the dice lands on. |
| Profile id (card) | `t20:year-2012:ba607b88` | One player-year playing one format: format, version, person. This is what goes into a match. |
| `player_id` (person) | `ba607b88`, `legend-viv-richards` | The human being. Every card of Virat Kohli shares it. Use it for the "one person per room" rule. |

A card id always starts with the room's format (`t20:` or `odi:`). Cards from a T20 room cannot be used in an ODI
match.

## The game, call by call

### 1. Room starts: get the dice faces

```
GET /v1/team-years?format=T20
```

Returns every team the dice can land on (408 team-years and 8 legend teams):

```json
[{"id": "india-2012", "label": "India 2012", "team": "India", "year": 2012, "kind": "year", "tier": "full",
  "pool_size": 20, "available": 20, "strength": 81.0}, ...]
```

- `kind`: `year` for normal rolls, `legends` for the legend roll. Filter with `?kind=legends` or `?kind=year`.
- `tier`: `full` or `associate`. Add `&tier=full` if associate teams should never come up.
- `strength`: the average rating of the best XI this team could field on its own. Useful for showing how lucky a roll
  was, or for weighting the dice.
- The list changes only when the engine's data changes (`bundle_version`), so the backend can cache it.

Rolling the dice is the backend's job: pick a random entry from this list, following your own rules (legend roll
frequency, tiers…).

### 2. A player rolls: show the pool

```
GET /v1/team-years/india-2012?format=T20&exclude_players=ba607b88,462411b3
```

`exclude_players` is a comma-separated list of the `player_id`s already drafted by anyone in the room. The response
lists every player of that team-year, best first, each with `"available": true/false`:

```json
{"id": "india-2012", "label": "India 2012", "format": "T20", "pool_size": 20, "available": 18, "strength": 81.0,
 "players": [{"id": "t20:year-2012:ba607b88", "player_id": "ba607b88", "name": "V Kohli",
              "full_name": "Virat Kohli", "team": "India", "version_label": "2012", "role": "Batter",
              "draft_slot": "BAT", "batting_position": 3.1, "bowling_type": null, "is_keeper": false,
              "ratings": {"overall": 77, "batting": 77, "bowling": null},
              "converted": false, "available": false, ...}, ...]}
```

Show taken players greyed out (`available: false`) so the room can see who is gone. If `available` is 0, roll again.

Every card carries a **`draft_slot`** for the draft screen, worked out by the engine so both sides agree:

| `draft_slot` | Meaning | Rule |
|---|---|---|
| `OP` | Opener | a batter whose usual position is 1-2 (average 2.5 or lower) |
| `BAT` | Batter | any other batter |
| `WK` | Wicketkeeper | `role` is WK-Batter |
| `AR` | All-rounder | `role` is All-rounder |
| `PACE` / `SPIN` | Bowler | `role` is Bowler, split by `bowling_type` |

`batting_position` is the player's usual position (an average, so 1.2 means "nearly always opens").

### 3. Re-rolls

- **Same team, different year:** `GET /v1/team-years?format=T20&team=India&kind=year`, then pick a different year.
- **Different team:** pick again from the full list in step 1.

The engine does not count re-rolls; the backend does.

### 4. A player picks

The backend records the pick (card id and `player_id`) and adds the `player_id` to the room's taken list. The engine
does not need to be told.

### 5. AI seats pick

```
POST /v1/draft/auto-pick
{"format": "T20", "team": ["t20:year-2009:...", "..."], "options": ["t20:year-2012:...", "..."]}
```

- `team`: the cards the AI already has (0 to 10).
- `options`: the available card ids from step 2.

Returns `{"pick": <card>, "reason": "fills a wicketkeeper and batters"}`. The AI takes the best-rated option but makes
sure its XI ends up with a keeper, five frontline bowlers and five batters. AI seats can use the same dice and re-roll
rules as people; the `strength` field in step 1 is a simple signal for when an AI should re-roll.

### 6. Draft finished: batting order and keeper

```
POST /v1/draft/arrange
{"format": "T20", "players": ["...11 card ids..."]}
```

Returns the eleven cards in a sensible batting order (each player's usual position) and the best keeper's card id
(`null` if nobody keeps). Let people change the order afterwards if you like; the engine plays whatever order it is
given.

### 7. Play a match

OUT Cricket already owns a larger historical catalog with stable short card IDs. It uses
`POST /v1/matches/simulate-external` instead of translating those IDs in the game database:

```json
{
  "match": {
    "competition": "odi",
    "team_a": {"name": "Pratham XI", "players": [
      {"id": "0-0", "person_id": "vsehwag", "name": "V Sehwag", "role": "OP",
       "rating": 88, "team": "India", "year": 2011}
    ]},
    "team_b": {"name": "Rahul XI", "players": ["...10 more plus the first card..."]}
  },
  "seed": 912345,
  "include_deliveries": true
}
```

Both teams still require eleven cards. The endpoint maps known identities to the closest engine year and uses a
same-format, same-role, nearest-rating profile when a card is outside the engine bundle. `profile_mappings` reports
`engine_exact`, `engine_nearest`, or `rating_fallback` for every card. ODI selects the 50-over model; T20 World Cup
and IPL select the T20 model. The schema deliberately has no `super_over` field and always returns
`"super_overs": []`. The game may keep a league tie or replay the complete match for a knockout.

For clients that use engine profile IDs directly, the standard endpoint remains:

```
POST /v1/matches/simulate
{
  "match": {
    "format": "T20",
    "pitch": "balanced",
    "team_a": {"name": "Pratham XI", "players": ["...11 card ids in batting order..."], "keeper": "<card id>"},
    "team_b": {"name": "Rahul XI",   "players": ["..."], "keeper": "<card id>"}
  },
  "seed": 912345,
  "include_deliveries": true
}
```

- `pitch`: `balanced`, `flat`, `green` or `dry`.
- `toss_winner` (`a`/`b`) and `toss_decision` (`bat`/`field`) are optional; random when left out.
- `super_over`: `true` by default. A tie is settled with ICC super overs played by the engine; `false` returns a
  plain tie.
- `seed`: optional. The same seed with the same teams and the same engine and data versions gives exactly the same
  match. Store it to replay a match later.
- `include_deliveries: false` makes the response about seven times smaller and four times faster. Use it for
  AI-versus-AI matches nobody watches.

The response holds everything a match screen needs:

| Field | Contents |
|---|---|
| `result` | `winner`, `winner_key` (`a`/`b`/null), `type` (`runs`/`wickets`/`super_over`/`tie`), `margin`, `text` such as "Rahul XI won by 6 wickets (34 balls left)" or "Match tied; Rahul XI won the super over" |
| `super_overs` | empty unless the match was tied: a list of super-over pairs, each two innings in the same shape as `innings` (three batters, one bowler, ball by ball if requested) |
| `innings[]` | per innings: total, wickets, overs, extras, batting and bowling scorecards, fall of wickets, an over-by-over summary, phase totals and, if requested, `deliveries` |
| `innings[].deliveries[]` | every ball: over and ball label, bowler, batter, intent (defend/rotate/attack), outcome, runs, extras, wicket details, running score, and a one-line `commentary` |
| `player_of_match` | the winning side's best performer |
| `toss`, `teams`, `conditions`, `seed`, `engine_version`, `bundle_version` | match details and traceability |

To make a match feel live, the frontend can reveal `deliveries` one by one with a short delay. The whole match is
already decided, so the backend can store it and every viewer sees the same thing.

### 8. Tournaments

The engine plays one match at a time. A 4-seat room is two semi-finals and a final, so three simulate calls; an
8-seat room is seven. Each call takes milliseconds.

## Rules the engine enforces

A simulate call is rejected with `422` when:

- a team does not have exactly eleven cards;
- a card id is unknown or belongs to the other format;
- the same person appears twice in one team, or in both teams, in any version (Kohli 2012 and Kohli 2018 are the
  same person);
- the keeper is not one of the team's players.

Rooms with more than two teams must enforce "one person per room" themselves, using `player_id` and
`exclude_players`, because the engine only ever sees two teams at once.

## Errors

Every error has the same shape:

```json
{"error": {"code": "invalid_match", "message": "match setup is invalid",
           "issues": [{"field": "team_b.players[1]", "message": "V Kohli is already in the other team (in some version)"}]}}
```

| Status | `code` | Meaning |
|---|---|---|
| 401 | `unauthorized` | Missing or wrong API key |
| 404 | `not_found` | Unknown team-year, profile or collection |
| 422 | `invalid_request` | The JSON does not match the schema (wrong type, missing field) |
| 422 | `invalid_match` | The match breaks a rule above; `issues` says which player |
| 422 | `invalid_draft` | Unknown card in an auto-pick or arrange call, or no option left |
| 422 | `too_many_matches` | A batch larger than the limit |

## Example client (TypeScript, Node 18+)

```ts
const ENGINE = process.env.OUT_ENGINE_URL!;      // e.g. https://out-engine.onrender.com
const KEY = process.env.OUT_ENGINE_API_KEY!;

async function engine<T>(path: string, body?: unknown): Promise<T> {
  const res = await fetch(`${ENGINE}${path}`, {
    method: body ? "POST" : "GET",
    headers: { Authorization: `Bearer ${KEY}`, "Content-Type": "application/json" },
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json();
  if (!res.ok) throw new Error(`${data.error.code}: ${data.error.message}`);
  return data as T;
}

// A roll, the pool, and an AI pick
const faces = await engine<any[]>("/v1/team-years?format=T20&kind=year");
const roll = faces[Math.floor(Math.random() * faces.length)];
const pool = await engine<any>(`/v1/team-years/${roll.id}?format=T20&exclude_players=${taken.join(",")}`);
const options = pool.players.filter((p: any) => p.available).map((p: any) => p.id);
const { pick } = await engine<any>("/v1/draft/auto-pick", { format: "T20", team: aiTeam, options });
```

To get full TypeScript types for every request and response, generate them from the schema:

```bash
npx openapi-typescript artifacts/openapi.json -o src/engine-types.ts
```

## Example client (Python)

If the game backend is Python, it can call the HTTP API with `httpx`, or import the engine directly
(`from out_engine.sim import Engine`) and skip the network. The HTTP API is the recommended route, because the
engine then deploys and scales on its own.

```python
import httpx

engine = httpx.Client(base_url=ENGINE_URL, headers={"Authorization": f"Bearer {API_KEY}"}, timeout=10)
pool = engine.get("/v1/team-years/india-2012", params={"format": "T20", "exclude_players": ",".join(taken)}).json()
match = engine.post("/v1/matches/simulate", json={"match": setup, "seed": seed}).json()
```

## Storing matches

Store the seed, both team lists, `engine_version` and `bundle_version`, or simply the whole response. A replay with
the same seed and teams is identical as long as the engine and data versions are the same. After a data refresh the
same seed gives a different match, so keep the stored response if old matches must look exactly as they were.
