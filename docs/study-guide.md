# Out Engine: the study guide

This guide explains the whole engine, from the raw cricket data to the answer your game gets back, in plain
language. Every technical word is explained the first time it appears. Read Part 0 first; after that the parts can be
read in any order.

| Part | Question it answers |
|---|---|
| [0. The whole thing on one page](#part-0-the-whole-thing-on-one-page) | What is this, in five minutes? |
| [1. How the data works](#part-1-how-the-data-works) | Where does the cricket data come from, and how is it stored and checked? |
| [2. How the data becomes players](#part-2-how-the-data-becomes-players) | How do ball-by-ball records turn into "Virat Kohli 2016, rated 87"? |
| [3. How a match is played](#part-3-how-a-match-is-played) | What happens, ball by ball, when the game asks for a match? |
| [4. The API](#part-4-the-api) | What can the game ask, and what does each endpoint do? |
| [5. The Engine Lab](#part-5-the-engine-lab) | How does the founders' dashboard work? |
| [6. Is this AI? Models and architecture](#part-6-is-this-ai-models-and-architecture) | Which models are used, how they are "trained", and why |
| [7. Working on it safely](#part-7-working-on-it-safely) | Tests, CI, deployment, and how to change things |
| [8. What if it breaks](#part-8-what-if-it-breaks) | Symptoms, causes and fixes |
| [Appendix: every file](#appendix-every-file) | One line per file |

Other documents go deeper on single topics: [engine-model.md](engine-model.md) (the ball formula and every tuning
knob), [data-pipeline.md](data-pipeline.md) (the data steps in more detail), [integration.md](integration.md) (how
the game backend calls the engine), [deployment.md](deployment.md) (Render and settings).

---

## Part 0. The whole thing on one page

**Out Engine is a cricket simulator with a memory of every international player since 1975.** You give it two
teams of eleven players. It plays the match one ball at a time, using what each player really did in real cricket,
and returns the full match: every ball, scorecards, the result and the player of the match.

It has two halves that never run at the same time:

```
 OFFLINE "KITCHEN" (runs on a founder's laptop, once in a while)          ONLINE "COUNTER" (runs on Render, all day)

 Cricsheet ──download──▶ data/raw ──ingest──▶ PostgreSQL warehouse
 (ball-by-ball files)    (zip files)         (matches, balls, wickets)
                                                     │
 data/curation ─────────────────────────────────────┤ build-bundle
 (hand-made files: pre-2003 players,                 │ (statistics: the "training")
  bowling types, rating fixes)                       ▼
                                   artifacts/profile_bundle.json.gz ──────▶ loaded into memory at start-up
                                   (every player card + the engine's                  │
                                    tables, one 9 MB file)                            ▼
                                                                       FastAPI service  /v1/…  ◀── game backend
                                                                       (catalog + simulator)   ◀── Engine Lab /lab/
```

Think of a restaurant. The **kitchen** (offline) does the slow work in advance: it reads 6,223 real matches
(2.19 million balls), works out what an "average" ball looks like in every situation, and measures how much better
or worse each player was than average, year by year. All of that is written into one file, the **bundle**. The
**counter** (online) only reads that file into memory and plays matches with it. Playing a T20 match takes about
2 milliseconds, because all the hard thinking was done in the kitchen.

### The numbers that matter

| | |
|---|---|
| Real matches read | 3,627 men's T20Is and 2,596 men's ODIs (Cricsheet, 2002 onwards), 2.19 million balls |
| Pre-2003 players | 438 players from the big-8 World Cup squads of 1975 to 1999, from curated career records |
| Player cards | 36,032 in total. 16,228 are the "game cards" the draft uses: 8,071 person-years, each playable as T20 and as ODI, plus legend career cards |
| Team-years the dice can land on | 408 (310 full-member, 98 associate), plus 8 big-8 legend teams |
| Memory used by the running engine | about 450 MB (full), about 270 MB (lite, the free online version) |
| Speed | about 2 ms per T20 match (9 ms when every ball is sent back) |
| Realism check (calibration) | 19 of 19 measures within tolerance in both formats, e.g. average T20 first-innings total 173.5 simulated against 172.8 real |
| Automated tests | 43 |

### Words used everywhere

| Word | Meaning |
|---|---|
| **Ball / delivery** | One bowl by a bowler. Wides and no-balls are deliveries but not "legal balls". |
| **Outcome** | What a legal ball turns into. There are nine: dot, 1, 2, 3, 4, 6, wicket (bowler's), run out, byes. |
| **Rate / probability** | How often something happens, e.g. a six on 8% of balls. |
| **Ratio** | How a player compares with average in the same situation. A six ratio of 1.5 means 50% more sixes than an average player would hit in exactly the same overs, against the same opposition, in the same era. Ratios are the heart of the engine. |
| **Version** | A player in one year of one format from ball-by-ball data, e.g. "Virat Kohli, T20Is 2016". |
| **Card (profile)** | One playable player-year in one playing format, with its own ratios and ratings. Id example: `t20:year-2016:ba607b88`. |
| **Person (`player_id`)** | The human. All of Kohli's cards share `ba607b88`. The "one person per room" rule uses it. |
| **Team-year** | A team in a year ("India 2012"), the thing the dice lands on. |
| **Bundle** | The single file holding every card and every table the engine needs. |
| **Warehouse** | The PostgreSQL database holding the raw matches, ball by ball. Only the kitchen uses it. |
| **Seed** | A number that fixes the random dice inside the simulator. Same seed + same teams = same match. |
| **Reference teams** | The 11 ICC full members present in the data. "Average" always means average in matches between them. |

---

## Part 1. How the data works

### 1.1 Where the data comes from

**Cricsheet** (cricsheet.org) publishes every international match ball by ball as a JSON file, free, under the
Open Data Commons Attribution licence (we must credit them, which the API does in `/v1/meta`). JSON is just
structured text. One ball looks like this:

```json
{"batter": "V Kohli", "bowler": "MA Starc", "non_striker": "RG Sharma",
 "runs": {"batter": 4, "extras": 0, "total": 4}}
```

A wicket adds `"wickets": [{"player_out": "V Kohli", "kind": "caught", "fielders": [{"name": "DA Warner"}]}]`.
Each file also has an `info` block: teams, date, venue, toss, result, the players of each side, and a **registry**
that gives every player a permanent id (`"V Kohli": "ba607b88"`). Names change; ids never do.

Two extra Cricsheet files are used:

- `people.csv`: the master list of player ids with a link to ESPNcricinfo.
- `names.csv`: other names for the same person ("Virat Kohli" for "V Kohli"), so search by full name works.

Cricsheet's ball-by-ball coverage starts in 2002, and it does not publish matches involving Afghanistan men, so
Afghanistan players are missing.

Everything before 2003 comes from the **curation folder** (`data/curation/`), files maintained by hand:

| File | What it holds |
|---|---|
| `classic_players.csv` | 438 pre-2003 players: career ODI figures (from Wikipedia), batting slot, pace or spin, keeper, and whether they are one of the 43 "legends" |
| `classic_team_years.csv` | Which of them were in which team-year (the big-8 World Cup squads of 1975-1999) |
| `era_baselines.csv` | How runs were scored in each year before 2002 (needed to judge an old strike rate fairly) |
| `bowling_types.csv` | Hand corrections of pace or spin |
| `rating_adjustments.csv` | Hand corrections of a displayed rating (never touches the simulation) |

### 1.2 Step 1: download (`pipeline/sources.py`, `pipeline/download.py`)

`uv run out-engine data download`

- **What it does.** `sources.py` lists the two archives we use (men's T20Is and men's ODIs) and the two registers.
  `download.py` fetches each one into `data/raw/<dataset>/<timestamp>/` and never changes it afterwards.
- **Provenance.** For every download it records in `data/raw/manifest.json` the URL, the time, the size and a
  **SHA-256 hash**: a 64-character fingerprint of the file's exact bytes. If even one byte changes, the fingerprint
  changes. It proves later exactly which data a bundle was built from.
- **Key functions.** `download_dataset`, `download_people_register`, `download_names_register` fetch;
  `latest_download` finds the newest copy of a dataset for the next steps.
- **Value.** We can always rebuild from the exact same files, and we can prove where data came from.
- **If it breaks.** Cricsheet down or the URL moved: the download fails loudly and nothing else changes. The old
  files are still there, so `data refresh --skip-download` still works. `data/raw` is not in git (47 MB, and
  re-downloadable).

### 1.3 Step 2: ingest into the warehouse (`pipeline/ingest.py`)

`uv run out-engine data ingest`

**Ingesting** means reading each match file and writing it into database tables, after checking it.

- **`parse_match`** reads one file and checks it. It refuses files that are missing basic information, name an
  unknown team, use a player who is not in the registry, or whose run totals do not add up (`total` must equal
  batter runs plus extras, and the extras breakdown must add up too). It is a "pure function": it only reads its
  input and returns a result, so it is easy to test.
- **Idempotency** means "running it twice changes nothing the second time". Each match is stored with the
  fingerprint of its source file. On the next run, a match with the same id and the same fingerprint is skipped; a
  different fingerprint means Cricsheet corrected the match, so the old copy is replaced; a new id is inserted.
- **Savepoints.** Each match is written inside its own small transaction. A transaction is all-or-nothing: if a match
  fails halfway, only that match is undone and the rest of the run carries on.
- **Errors are never silently dropped.** A failed file is written to the `ingestion_errors` table with the reason.
  Each run is recorded in `ingestion_runs` with counts (seen, inserted, replaced, unchanged, skipped, failed).
- **`_Lookups`** is a small in-memory cache of teams, venues and players, so we do not ask the database "does
  India exist?" a million times. After a failed match it is rebuilt, because the undo may have removed rows it
  remembered.
- **If it breaks.** A Cricsheet format change makes `parse_match` refuse files: they show up in `ingestion_errors`
  and the counts, and the match is simply missing until fixed. The database is never left half-written.

### 1.4 The warehouse tables (`warehouse/models.py`, `migrations/`)

The warehouse is a **PostgreSQL** database: a program that stores tables and answers questions about them in
**SQL** (the standard query language). The table definitions live in `warehouse/models.py`, written with
**SQLAlchemy** (a Python library that turns Python classes into tables). **Alembic** creates or updates the
tables from `migrations/versions/0001_warehouse_and_lab_schema.py` (`uv run alembic upgrade head`).

| Table | One row is | Example |
|---|---|---|
| `matches` | A match | India v Australia, 2023-11-19, ODI, Australia won by 6 wickets |
| `teams`, `venues` | A team, a ground | India; Narendra Modi Stadium, Ahmedabad |
| `players` | A person | `ba607b88`, V Kohli, his ESPNcricinfo id |
| `match_players` | A player listed in a match's XI | Kohli played for India in that final |
| `innings` | An innings | India batting first, target info, super over or not |
| `deliveries` | A ball | Over 9 ball 3: Kohli on strike, Cummins bowling, 1 run |
| `wickets` | A dismissal | Kohli, bowled, credited to the bowler |
| `player_match_stats` | One player's scorecard line in one match | 54 off 63, 4 fours; 0 overs bowled |
| `ingestion_runs`, `ingestion_errors` | One import run, one failed file | Bookkeeping |
| `lab_experiments`, `lab_notes` | A saved lab run, a founder's note | Used by the Engine Lab |

### 1.5 Step 3: derived stats (`ingest.py`, the `stats` command)

`uv run out-engine data stats`

- `refresh_player_names` sets each player's display name to the one used in his latest match.
- `apply_people_register` adds Cricsheet's `unique_name` and ESPNcricinfo id to each player.
- `rebuild_player_match_stats` recomputes `player_match_stats` from the balls with one large SQL query: runs, balls
  faced, fours, sixes, whether out, balls bowled, runs conceded, wickets, and the batting position (worked out from
  the order in which batters first appear). Super overs are left out.
- **If it breaks.** Year-by-year stats shown on player cards and the eligibility of player-years depend on this
  table. It is rebuilt from scratch every time, so re-running the command fixes a bad state.

### 1.6 Step 4: validation (`pipeline/validate.py`)

`uv run out-engine data validate`

- **Reconciliation.** For a sample of matches (or all of them in `refresh`), it re-reads the original file and
  checks that the database has the same number of innings, balls, runs and wickets. The last full check: 6,223
  matches, 0 mismatches.
- **Integrity checks.** No ball by a player missing from the team lists, no innings by a team not in the match, no
  extras that do not add up.
- **Information only.** Coverage per year, World Cup editions found, unusual dismissal kinds, overs with an odd
  number of legal balls. These are shown but never fail the check.
- **If it breaks.** The command exits with an error, and `data refresh` stops before building a bundle, so bad data
  never reaches the game.

### 1.7 One command for everything

`uv run out-engine data refresh` runs download → ingest → stats → validate → build-bundle in that order (about 6
minutes) and stops at the first failure.

---

## Part 2. How the data becomes players

`uv run out-engine data build-bundle` (about one minute). This is where the statistics happen.

### 2.0 The one idea to understand first

A raw strike rate is misleading. 40 runs off 30 balls in the first over of an ODI is extraordinary; in the last over
of a T20 it is slow. So the engine never judges a player by raw numbers. For every ball a player faced, it asks:

> "What would an **average** player have done on this exact ball: this over, this era, this many balls into his
> innings, against this opposition?"

That gives an **expected** count for each outcome. Comparing what really happened (**observed**) with what was
expected gives the player's **ratio** for each outcome:

```
six ratio = sixes he actually hit ÷ sixes an average player would have hit on the same balls
```

A ratio of 1 is average, 2 is twice as many, 0.5 is half. Every player card stores nine batting ratios and nine
bowling ratios (one per outcome). The simulator later multiplies them back in.

### 2.1 Every ball gets its context (`pipeline/frames.py`)

`load_deliveries` reads every ball of a format from the warehouse into a **pandas DataFrame** (a big in-memory
table, like a spreadsheet that Python can compute on). `add_context` then adds, for each ball:

- its **outcome category** (one of the nine), or -1 for wides and no-balls;
- `reference`: both teams are full members (`REFERENCE_TEAMS`);
- `full_length`: a full 20 or 50-over match with a normal result, so rain-shortened games do not distort "what over
  18 looks like";
- the score, wickets and legal balls **before** this ball, and how many balls the batter had faced so far;
- the **settle band**: how set the batter is (T20 bands start at 0, 5, 10, 20 and 30 balls faced; ODI at 0, 5, 10,
  20 and 40).

### 2.2 The "average world" (`pipeline/baselines.py`)

Everything here describes average cricket in matches between full members.

| Function | What it finds | Example (T20) |
|---|---|---|
| `base_tables`, `joint_base_and_settle` | For each over, how often each outcome happens, and how much being new or set changes that | In the 18th over an average ball is a six 7.9% of the time and a wicket 7.2%. A batter who has faced 30+ balls hits 34% more sixes than average; a brand-new batter 43% fewer. |
| `era_factors` | How each year differed from the modern baseline | Sixes were rarer in 2008 than in 2024 |
| `team_factors` | How strong each team's batting and bowling was each year | So a hundred against a weak attack counts for less |
| `resource_model` | How many runs a side still expects from its balls and wickets left | 120 balls, no wickets down: about 175 runs to come. 30 balls, 3 down: about 45 |
| `extras_distributions` | How many runs a wide, a bye or a run-out ball brings | |
| `historical_targets` | Real match averages to test the simulator against | First-innings totals, chasing win rate, sixes per innings… |
| `era_aggregates` | Each year's average strike rate, average, economy | Used to judge pre-2003 players' records fairly |

Four details deserve a closer look:

- **Base and settle are fitted together.** In the first over nearly every batter is new, so "over 1" already
  contains "new batter" behaviour. Fitting the over effect and the settled effect separately would count it twice. The
  function alternates between the two 20 times until they agree (an *iterative fit*). The base uses only first
  innings of full-length games in recent years (T20 2023-26, ODI 2019-26): chasing sides speed up, and the engine
  models that separately with "chase pressure" (Part 3).
- **Era factors are shrunk.** A year with few matches is pulled toward "normal" (as if it had 3,000 extra average
  balls), so a few odd games cannot make a whole year look strange.
- **Team strength is a ridge regression.** *Regression* means finding the numbers that best explain the data. Here:
  "runs on a ball ≈ expected × batting-team strength × bowling-team strength", solved for every team at once
  (`_solve_team_effects`), for runs and for wickets, over a two-year window. *Ridge* adds a gentle pull toward a
  typical value so teams with few games do not get extreme numbers. Associate teams are pulled toward an estimated
  associate level, not the full-member level. Full members average exactly 1.
- **The resource curve** is `R(balls left, wickets lost) = Z(w) · (1 − e^(−b(w) · balls))`: a curve that rises
  quickly and then flattens, one per number of wickets lost. `Z` and `b` are found by trying 400 values of `b` and
  solving for the best `Z` each time (a *grid search*). The same step also measures **par wickets** (how many
  wickets an average side has lost by each over) and the **run value of a wicket**.

### 2.3 Pace or spin (`pipeline/bowler_types.py`)

Cricsheet does not say who bowls pace and who bowls spin, but the engine needs it (some batters struggle against
spin, pitches favour one type, stumpings only happen off spinners). The kitchen works it out from four clues per
bowler:

- **leg-byes**: far more common against pace;
- **wides**: pace bowlers bowl more;
- **stumpings**: keepers stand up to spinners, so stumpings nearly only happen off spin;
- **powerplay share**: pacers bowl more of the first overs.

A **Gaussian mixture model** (`_gmm_spin_posterior`) looks at all bowlers' clues together and finds the two natural
groups, without being told which bowler is which (this is *unsupervised learning*). The group with more stumpings is
labelled spin. Each bowler gets a probability of being a spinner. Bowlers with little data are pulled toward the
average, so they get an uncertain answer instead of a wild one. Checked against 75 well-known bowlers, it got 74
right; `bowling_types.csv` holds hand corrections, which always win.

### 2.4 Year versions (`pipeline/profiles.py`)

This is the biggest step. `build_format` runs once per format and produces one **version** per player per
calendar year.

**Who gets a version.** A full-member player with at least 3 internationals of that format in the year; an associate
player with at least 5 (only for teams that have played that World Cup); and anyone who played a World Cup that
year (`VERSION_RULES`). 9,902 versions in all (4,675 T20, 5,227 ODI).

**Observed versus expected, adjusted for opposition.** For every ball, the expected outcome is the average-world
probability (base × era × settle) adjusted by the opposition's strength (`team_factors`). A batter's expectation
uses the bowling side's strength, a bowler's uses the batting side's. Summing over a player's balls gives his
observed and expected counts.

**Opposition weighting.** Balls against very weak opposition count for less (`opp_weight`: down to 15% for the
weakest sides), because correcting for a huge strength gap is guesswork.

**Class and form, with shrinkage.** This is the important statistical idea of the whole engine.

- A player with 30 balls of data and two sixes has a six ratio that could be luck. A player with 3,000 balls has a
  reliable one. **Shrinkage** means: start from what a typical player of the same kind would do (the **prior**:
  same tier, same batting slot or bowling role), and move toward the player's own numbers only as far as his amount
  of data justifies. In formula form: `ratio = (observed + strength × prior) / (expected + strength)`. With little
  data the prior dominates; with lots of data the player's own record dominates.
- **How strong should the pull be?** It is not guessed. `_career_shrinkage_strength` looks at whole careers, where
  samples are large, and measures how much players truly differ from each other on each outcome, after removing the
  part explained by luck. If players genuinely differ a lot (sixes), the pull is weak; if most of the visible
  difference is luck (threes), the pull is strong. This is called **empirical Bayes**: the data itself sets how
  sceptical to be.
- **Class** is the long-run level: every match up to the end of the year, with recent years counting more (a
  match three years old counts half as much, `CAREER_HALF_LIFE_DAYS = 1095`), shrunk toward the prior.
- **Form** is the year itself: the 24 months up to the end of that year, with a one-year half-life, shrunk toward
  the player's own **class** (with half the strength, `FORM_STRENGTH = 0.5`, so a big year shows up as a big year).
  That is why Kohli 2016 (87) differs from Kohli 2022 (84) while both stay recognisably Kohli.

**The other things each version gets:**

| Field | Meaning |
|---|---|
| `matchup` (vs pace, vs spin) | How the batter does against each bowling type compared with his own average, shrunk (100 pseudo-balls in T20) |
| `wide`, `noball` | The bowler's tendency to bowl extras, as ratios |
| `phase_share` | Share of his overs in the powerplay, middle and death. The captain uses it. |
| `batting_position`, `bat_group` | Usual slot, grouped as top (1-3), middle (≤5.5), lower (≤7.5) or tail |
| `bowl_group` | `frontline` (bowls at least 2 overs a T20 or 5 an ODI on average), `part` (occasionally) or `none` |
| `is_keeper` | Has made a stumping in the data (`_keeper_counts`) |
| `observed` | The real stats of the year and the 24-month window (runs, average, strike rate, wickets, economy…), shown on the card |
| `sample` | How much data stands behind it: low, medium or high |

`NON_BOWLER_PENALTY` is a designer assumption: a player who never bowls is treated as worse than a typical
part-timer if he is ever made to bowl.

### 2.5 Ratings: the numbers fans see (`pipeline/ratings.py`)

The simulator never looks at ratings; it uses ratios. Ratings exist so people can choose players.

1. **`projections`** turns a card's ratios into four familiar numbers under modern average conditions: strike rate,
   batting average, economy and balls per wicket. Example: Bumrah 2019 projects to a very low economy.
2. Each number is compared with the field: how many standard deviations above average it is (a *z-score*). Strike
   rate and average are blended for batting (ODI 65/35, T20 50/50), economy and balls per wicket for bowling (ODI
   50/50, T20 60/40). Extreme values are capped (`COMPONENT_CAP`), so one freak number cannot carry a player.
3. The blend becomes a **percentile** among regular full-member player-years, and percentiles map onto a game scale
   (`ANCHORS`): the median player is 74, the top 10% are 87+, the top 3% 91+, the top 0.5% 95+, approaching 99 only
   beyond almost everyone.
4. **Roles and overall.** All-rounder if both skills are 72+ and he bowls regularly and bats above the tail;
   otherwise Bowler, WK-Batter or Batter. Overall is the main skill, plus a small bonus for genuine all-rounders.

The scale is fitted per format on real data (`RatingScale.fit`), so "87" means the same thing every time the data is
rebuilt. `rating_adjustments.csv` can nudge a displayed rating by hand; it never changes the simulation.

### 2.6 Playing the other format (`pipeline/universal.py`)

The game lets anyone play either format: Viv Richards in a T20, a T20 specialist in an ODI. `convert` keeps each
player's **standing among his peers**: a batter two standard deviations above the ODI field at hitting sixes becomes
two standard deviations above the T20 field. It does this for every outcome separately, using the spread of real
players in each format (`population_stats`). There is deliberately no "never played it" penalty: that is a game
design choice, so legends play at their calibre.

### 2.7 Players before 2003 (`pipeline/legends.py`)

For pre-2003 players there are no balls to learn from, only career figures: matches, runs, average, strike rate,
wickets, bowling average and economy. `build_legends` turns them into a card in five steps:

1. **Put the figures in their era** (`EraTable`): divide by the average of the years he played. A strike rate of 90
   in the 1980s is about 1.4 times the average batter of the time.
2. **Distrust short careers** (`_toward`): a record counts fully from about 300 balls; shorter records are pulled
   toward a typical player in the same slot or role.
3. **Turn two numbers into nine** (`fit_shape`): from real players with similar "scoring rate" and "dismissal rate",
   learn what their full nine-outcome profile looks like (a *least-squares fit*: the line that best fits the real
   players). Viv's two numbers become a full profile: more fours and sixes, fewer dots, fewer dismissals.
4. **Match the scoring rate exactly** (`ratios_from_targets`): adjust the scoring outcomes until the profile scores
   at exactly his era-adjusted rate (a *bisection*: repeatedly halving the search range, 60 times).
5. **Bowling works the same way**, from economy and balls per wicket.

Each player gets one card per team-year he belonged to, all from the same career record (the sources give careers,
not seasons), plus a career card if he is one of the 43 legends. Players who also played after 2002 are linked to
their Cricsheet identity by name and team, so Sachin 1996 and Sachin 2008 are the same person.

### 2.8 Team-years: the game cards (`pipeline/team_years.py`)

The game's dice lands on "India 2012" whatever the room's format. A team-year is everyone who played for that team
that year in either format, and each person-year gets one card per playing format (`blend`):

- plenty of data in the room's format that year (300 weighted balls): that format alone;
- none: the other format's version, converted (2.6);
- in between: a weighted mix, `own share = n_own / (n_own + n_other × (1 − n_own / 300))`, batting and bowling
  weighed separately.

So Suryakumar Yadav 2023 in a T20 room is purely his T20 self (93), while Michael Hussey 2007, who barely played T20s
that year, leans on his ODIs (83). Each card stores its mix in `sample.own_format_share`.

### 2.9 Putting it together (`pipeline/bundle.py`)

`build_bundle` runs everything in order:

1. year versions for both formats (2.4);
2. a rating scale per format (2.5);
3. classic players (2.7);
4. conversions to the other format (2.6) and team-year cards (2.8);
5. ratings for every card, hand adjustments, and **peaks**: each person's best card in each format, preferring cards
   built mostly from that format's own data (`_mark_peaks`);
6. collections and squads:
   - **team-year squads** (`_team_years`): the full pool and the XI an AI would draft (`draft.best_xi`), for teams
     with at least 11 players;
   - **legend teams** (`_all_time_xis`, `_legend_pool`): for each country, the 18 best players across history at
     their peak, chosen by **legacy score** (the average of a player's best five years, with missing years counted as
     65), with the same role mix for every country: 2 keepers, 6 frontline bowlers, 2 all-rounders, then the best of
     the rest;
   - year and World Cup squads per format (`_preset_squads`) for the lab and for calibration.
7. Write everything into `artifacts/profile_bundle.json.gz` (JSON, compressed with gzip), with a **version** made of
   the date and a fingerprint of the content, e.g. `20261024-362ff37a`.
8. Write the **lite bundle**, `artifacts/profile_bundle_lite.json.gz` (`lite_bundle`): only the 16,228 game cards and
   their squads. The cards are copied unchanged, so a lite engine plays exactly the same matches while using about
   270 MB of memory instead of 450 MB. It is what runs online on Render's free plan; the lab-only parts (per-format
   versions, World Cup and per-format collections, calibration) stay in the full bundle on the founders' laptops.

The bundle also stores the engine's tables per format (base, settle, extras, resource curve, par wickets, dismissal
mix, historical targets, rating scale) and the sources and licences.

### 2.10 If something in Part 2 breaks

| Symptom | Likely cause | Where to look |
|---|---|---|
| `build-bundle` crashes | A curated CSV has a typo (missing column, text in a number column) | The error names the file; `data/curation/README.md` lists the columns |
| A player is rated far too high or low | Little data, an unusual season, or a wrong curated figure | His card's `sample` and `provenance`; `rating_adjustments.csv` for a display fix |
| A famous bowler is labelled pace instead of spin | The mixture model guessed wrong | Add him to `bowling_types.csv` |
| The same person appears twice in a room | A classic player not linked to his Cricsheet identity | `cricsheet_name` in `classic_players.csv`; the bundle summary lists unlinked names |
| Tests fail after a rebuild | The new data changed something the tests rely on | Read the failing test: it says what changed |

---

## Part 3. How a match is played

### 3.1 Loading the bundle (`catalog.py`)

At start-up, `Catalog.from_path` reads the bundle into memory once (about a second). The `Catalog` is the engine's
library of cards:

- `profiles`: every card by id;
- `versions_of`: every card of a person (for player pages);
- `team_years`: every dice face with its squads per format;
- `search(...)`: name search ("virat kohli" matches "V Kohli"; `_name_matches` handles initials), filters by format,
  collection, team, role, peak-only, exclusions (`exclude_players`) and game cards only.

Nothing is ever written back; the catalog is read-only, which is why the engine needs no database to play matches.

### 3.2 A match from start to finish (`sim/engine.py`)

`Engine.simulate(setup, params, seed)`:

1. **Check the request** (`validate`): two teams of exactly 11 known cards of the right format, nobody twice in a
   team, nobody in both teams in any version, the keeper in his own team. Problems come back as a list of issues.
2. **Fix the dice.** `random.Random(seed)` creates the random number generator. Every random choice in the match
   comes from it, in a fixed order, so the same seed replays the same match.
3. **Players for this match** (`build_player`): each card's ratios are combined with the tuning knobs, the pitch and a
   random **form** for the day (each player is a little better or worse today; spread 0.15 on a log scale).
4. **Match-day conditions** (`OutcomeModel.start_match`): one random draw shared by both sides. A hard day raises
   dismissals and lowers scoring for everyone; it produces collapses and big-scoring days like real cricket.
5. **Toss**, then **two innings** (`_innings`). The second innings has a target.
6. **Result** (`_result`): runs or wickets margin. A tie goes to a **super over** (`_super_overs`, ICC rules): the
   side that batted second bats first, each side sends its three best batters (two wickets end it) and its best
   bowler, batters attack every ball, in the conditions of the match's last over. Tied again: another super over,
   order swapped, no batter dismissed earlier and not the previous bowler, up to five. `super_over: false` in the
   request keeps a plain tie. **Player of the match**
   (`_player_of_match`): the winning side's best `runs + 20 × wickets` (25 in ODIs).

The answer contains both innings with scorecards, fall of wickets, an over-by-over summary and, if asked, every ball
with a one-line commentary (`_commentary`).

### 3.3 One ball, step by step (`sim/model.py`)

Real example from the shipped data: Virat Kohli (2016 card) on strike, set on 30+ balls, Jasprit Bumrah (2019 card)
bowling the 18th over of a T20.

**Step 1: how urgent is the situation?** (`situation_z`). A number `z` where 0 is "par":

- first innings: `0.35 × (par wickets for this over − wickets lost) × (0.5 + over/overs)`. Fewer wickets down than
  usual late in the innings means attack;
- chase: `1.5 × ln(runs needed ÷ runs expected from the balls and wickets left)`, using the resource curve. Needing
  more than expected means attack.

**Step 2: the batter's intent** (`intent_probs`). At par he defends 25% of balls, rotates 50% and attacks 25%. As `z`
rises, attack takes over: at `z = 1` the split is 7% / 39% / 53%; at `z = 2` it is 1% / 21% / 78%. One intent is
drawn at random with those chances.

**Step 3: wide or no-ball?** (`extras_probs`). In the 18th over about 4.9% of deliveries are wides and 0.5% no-balls,
times the bowler's own tendency. If neither, it is a legal ball.

**Step 4: the probability of each outcome** (`legal_distribution`):

```
chance ∝ base[over 18] × settle[30+ balls] × Kohli's ratios × Kohli vs pace × Bumrah's ratios × today's conditions
```

("∝" means "in proportion to": multiply everything, then divide by the total so the chances add up to 100%.)

| Outcome | Average batter, set, over 18 | Kohli v Bumrah |
|---|---|---|
| Dot | 15.3% | 19.1% |
| 1 | 37.3% | 42.5% |
| 2 | 11.6% | 14.2% |
| 4 | 15.1% | 17.3% |
| 6 | 10.8% | 1.1% |
| Wicket | 8.1% | 3.6% |
| Expected runs per ball | 1.86 | 1.48 |

Kohli 2016 rarely gets out (wicket ratio 0.55) but did not hit many sixes (0.48), and Bumrah 2019 almost never
conceded them (0.22). So this ball is likely to be a single or a four, rarely a six or a wicket. This is the
classic "log5" approach to sports simulation: multiply each side's strength relative to average.

**Step 5: intent changes the risk** (`_intent_multipliers`). Attacking multiplies sixes by 1.9 and wickets by 1.5;
defending multiplies sixes by 0.46 and wickets by 0.67. The dot ball absorbs the difference. The multipliers are
balanced so that at the par mix of intents the average is unchanged: intent decides *when* risks are taken, not the
overall level.

**Step 6: free hit.** After a no-ball, the next legal ball cannot be a bowler's wicket (only a run out).

**Step 7: pick the outcome** (`sample`): draw a random number between 0 and 1 and see which slice it lands in.

All of this is a handful of multiplications on lists of nine numbers, which is why a match takes milliseconds.
Pairs of batter and bowler are cached for the match (`pair`).

### 3.4 Applying the laws of cricket (`Engine._innings`)

After the outcome is drawn, the engine updates the match like a scorer:

- runs to the batter and bowler; odd runs swap the strike; the strike also swaps at the end of each over;
- **wides** add 1 plus any extra runs; **no-balls** add 1, the bat can score, and the next legal ball is a free hit;
- **byes and leg-byes** come from real distributions;
- **wickets**: the kind (caught, bowled, lbw…) comes from the real mix for pace or spin (pace: caught 76.5%, bowled
  16.7%, lbw 4.5%…). Catches go to the keeper 25% of the time off pace and 10% off spin; stumpings need a keeper. A
  new batter comes in on strike;
- **run outs** pick which end from real data;
- the innings ends at 10 wickets, at the end of the overs, or as soon as the chase is complete;
- maidens, dots, boundaries, phase totals and fall of wickets are counted as it goes.

### 3.5 The captain (`sim/captain.py`)

Before each over, `Captain.choose` picks a bowler:

- **Rules first.** Nobody bowls two overs in a row or more than his quota (4 in T20, 10 in ODI). `feasible` checks that
  after this choice the remaining overs can still be covered legally (with `n` overs left, nobody can usefully bowl
  more than half of them).
- **Then preference.** A score: bowling rating (76 is a median bowler), plus how well his usual phase fits this over
  (death specialists at the death), minus a penalty for part-timers (−1) and non-bowlers (−3).
- **Then some randomness.** The choice is random with weights `exp(score ÷ temperature)`: usually the best option,
  sometimes not, like a real captain.

### 3.6 Rules, constants, knobs and requests

| File | Holds |
|---|---|
| `sim/outcomes.py` | The nine outcomes and runs per outcome |
| `sim/rules.py` | Format rules: overs, quotas, powerplay and death overs, settle bands, free hits |
| `sim/constants.py` | Designer choices: intent mix and multipliers, chase pressure, pitch effects, keeper catch share, captain weights, player-of-match formula |
| `sim/params.py` | `EngineParams`: the tuning knobs in the lab (skill weights, matchups, settling, intent, pitch, form spread, conditions spread, boundary/wicket/extras scales, captain randomness). Every one defaults to the calibrated value. |
| `sim/setup.py` | `MatchSetup`, `TeamSetup`: what a request must contain |

Knobs are mostly *weights*: an exponent on a multiplier. 0 switches an effect off, 1 uses it as estimated from data,
2 doubles it.

### 3.7 Randomness and seeds

The simulator is a **Monte Carlo simulation**: it uses random draws to play out one possible match. Every random
draw comes from one generator started with the seed. If you do not send a seed, a random one is chosen and returned.
Store it to replay the match. The same seed gives the same match only with the same engine version and the same
bundle version; both are in every response.

### 3.8 Measuring the engine (`sim/batch.py`, `sim/calibration.py`)

- **Batch** (`run_batch`, `BatchStats`): plays the same fixture many times and reports win rates, average totals,
  score spread, boundaries, dot-ball rate, dismissal mix and top performers. Example: India 2024 beats Sri Lanka 2024
  about 68 times in 100 T20s.
- **Calibration** (`run_calibration`): plays 1,000 matches between real modern XIs (each full member's most-used XI
  per year) on a mix of pitches, then compares 19 measures with real matches from the same years
  (`historical_targets`), each with a tolerance (first-innings average within 5%, chasing win rate within 6 points…).
  This is how we know the engine behaves like real cricket. Today: 19 of 19 in both formats.

### 3.9 AI drafting (`draft.py`)

- `auto_pick`: the best-rated option, plus a bonus for each gap it fills (a keeper +15, bowlers +10, batters +6,
  growing as the draft runs out of picks). Once the remaining picks are all needed for gaps, only gap-fillers qualify.
  Why: in batch tests eleven star batters beat a balanced side only 13% of the time.
- `arrange`: batting order by each player's usual slot, and the best-batting keeper.
- `best_xi`: eleven `auto_pick`s from one pool. The bundle uses it for team-year XIs.
- `draft_slot`: the game's draft label for every card (OP, BAT, WK, AR, PACE, SPIN), added when the catalog
  loads: keepers are WK, all-rounders AR, bowlers PACE or SPIN by type, batters OP if their usual position is 1-2,
  otherwise BAT.

### 3.10 If something in Part 3 breaks

| Symptom | Likely cause | Where to look |
|---|---|---|
| `422 invalid_match` | The request breaks a rule (10 players, a T20 card in an ODI, Kohli in both teams) | `issues` in the response names the field and player |
| Scores suddenly too high or low everywhere | A knob was changed, or a new bundle changed the base tables | Run Calibration in the lab; compare with the last saved run |
| A match differs from a stored replay | Different engine or bundle version | `engine_version` and `bundle_version` in both |
| The same bowler bowls oddly often | Few real bowlers in the XI; part-timers are penalised but still used | The XI's `bowl_group`s; the auto-pick needs-based rules |

---

## Part 4. The API

### 4.1 What FastAPI does for us

**FastAPI** is the Python web framework the service is built on. It turns Python functions into web endpoints, checks
every request against a schema before our code runs (using **Pydantic** models), turns answers into JSON, and writes
interactive documentation automatically at `/docs`. **Uvicorn** is the web server that runs it.

### 4.2 The app (`api/app.py`)

When `OUT_ENGINE_KEEP_AWAKE` is on, `_keep_awake` calls the service's own public `/health` every 10 minutes, so
Render's free plan never puts it to sleep.

`create_app` builds the service (and compresses every answer over 1 KB with gzip): it loads settings and the catalog, creates the `Engine`, adds CORS rules (which
websites may call it from a browser), installs the uniform error format, mounts the routers (`routes`, `game`, and
`lab` if enabled), adds `/health`, and serves the built dashboard at `/lab/`.

### 4.3 Access control (`api/auth.py`, `api/lab.py`)

- `require_api_key`: when `OUT_ENGINE_API_KEY` is set, every `/v1` engine call needs
  `Authorization: Bearer <key>`. The lab token is accepted too, so founders can use the lab. Keys are compared with
  `secrets.compare_digest`, which takes the same time whatever the input, so an attacker cannot guess the key
  letter by letter from response times.
- `require_token` (in `lab.py`): the `/v1/lab/*` endpoints need the lab token, or the API key if no lab token is set.
  They are open only when neither secret is set (local development). This "fail closed" rule means forgetting the
  lab token never leaves the lab notes open on a deployed engine.
- `/health` and the dashboard's files stay open; they contain no player data. `/docs` and `/openapi.json` can be
  switched off (`OUT_ENGINE_DOCS_ENABLED=false`), as they are online.
- Always on: request size caps, browser safety headers (`nosniff`, no framing, no referrer), and a container that
  runs as an unprivileged user.

### 4.4 Errors (`api/errors.py`)

Every error has one shape: `{"error": {"code", "message", "issues": [{"field", "message"}]}}`. `ApiError` is raised
by our code; FastAPI's own validation errors and 404s are converted to the same shape. The game backend only needs to
handle one format.

### 4.5 Every endpoint

**Service**

| Endpoint | Purpose | Used by |
|---|---|---|
| `GET /health` | "I am alive", with versions. No key needed. | Render's health check |
| `GET /v1/meta` | Versions, sources and licences, formats, pitches, every tuning knob with its range, limits | Lab start-up |

**Game** (`api/game.py`)

| Endpoint | Purpose |
|---|---|
| `GET /v1/team-years` | Every dice face: id, label, team, year, kind (year or legends), tier, pool size, players still available given `exclude_players`, strength (best XI's average) |
| `GET /v1/team-years/{id}` | One team-year's pool, best first, each card marked `available` |
| `POST /v1/draft/auto-pick` | The card an AI drafter would take from `options`, and why |
| `POST /v1/draft/arrange` | Batting order and keeper for an XI |

**Players and collections** (`api/routes.py`)

| Endpoint | Purpose |
|---|---|
| `GET /v1/players` | Search cards: name (`q`), `format`, `snapshot` (collection), `team`, `role`, `peak_only`, `origin` (ball-by-ball or curated), `exclude_players`, `game_cards`, `sort`, paging |
| `GET /v1/players/{id}` | A full card: real stats, projected skills, simulation ratios, provenance (how it was built), and every other card of the same person |
| `GET /v1/snapshots` | Collections to browse: team-years, legend teams, years by format, World Cups, legends |
| `GET /v1/snapshots/{id}/squads` | Preset XIs in a collection for one format |

**Matches**

| Endpoint | Purpose |
|---|---|
| `POST /v1/matches/simulate` | One match, ball by ball (Part 3) |
| `POST /v1/matches/batch` | The same match up to 2,000 times, aggregated (3.8) |
| `POST /v1/calibration` | The realism check (3.8) |

**Engine Lab** (`api/lab.py`; only when the lab is enabled)

| Endpoint | Purpose |
|---|---|
| `POST/GET /v1/lab/experiments`, `GET/DELETE /v1/lab/experiments/{id}` | Save, list, open and delete lab runs, stamped with engine and bundle versions |
| `POST/GET /v1/lab/notes`, `PATCH/DELETE /v1/lab/notes/{id}` | Founders' notes: observation, challenge, idea or decision; open or resolved; tags; optionally linked to an experiment |

The step-by-step game flow, with example requests and responses, is in [integration.md](integration.md).

### 4.6 Request and response shapes (`api/schemas.py`, `sim/setup.py`, `sim/params.py`)

Pydantic models describe every request: `SimulateRequest` (match, params, seed, include_deliveries, debug),
`BatchRequest`, `CalibrationRequest`, `AutoPickRequest`, `ArrangeRequest`, `ExperimentIn`, `NoteIn`, `NotePatch`.
`extra="forbid"` means an unknown field is an error, which catches typos in the game backend early. `PlayerCard`
is the short form of a card returned in lists. `artifacts/openapi.json` (`uv run out-engine openapi`) is the
machine-readable version of all of this; tools can generate client code from it.

### 4.7 Settings and databases (`settings.py`, `db.py`, `lab/models.py`, `migrations/`)

- `Settings` reads environment variables starting with `OUT_ENGINE_` (or a local `.env` file). The full list is in
  [deployment.md](deployment.md).
- `db.py`: `create_db_engine` connects to a database (and switches on foreign keys for SQLite), `session_scope`
  opens a transaction that commits on success and rolls back on error, `normalize_db_url` accepts the
  `postgres://` addresses hosts like Render hand out.
- `lab/models.py`: the two lab tables.
- `migrations/`: Alembic's instructions to create the tables. The Docker image runs them at start-up when the lab is
  enabled.

### 4.8 The command line (`cli.py`)

`uv run out-engine …`

| Command | Does |
|---|---|
| `data download` | Step 1.2 |
| `data ingest` | Step 1.3 |
| `data stats` | Step 1.5 |
| `data validate` | Step 1.6 |
| `data build-bundle` | Part 2 |
| `data refresh` | All of the above, stopping at the first failure |
| `openapi` | Writes `artifacts/openapi.json` |
| `serve` | Runs the API locally (with `--reload` it restarts on code changes) |

### 4.9 If something in Part 4 breaks

| Symptom | Likely cause | Fix |
|---|---|---|
| `401 unauthorized` | Missing or wrong key | Check `OUT_ENGINE_API_KEY` on both sides; header must be `Authorization: Bearer <key>` |
| Service will not start on Render | Lab enabled but the database is unreachable (migrations fail), or out of memory | Render logs; the database link; the plan's memory |
| `422 invalid_request` | The backend sent a wrong field or type | `issues` names the field |
| Browser error "blocked by CORS" | A website is calling the engine directly | Call it from the game backend instead (or add the origin to `OUT_ENGINE_CORS_ORIGINS`) |

---

## Part 5. The Engine Lab

The lab is a **React** web app (React is a library for building interactive pages) written in **TypeScript**
(JavaScript with types) and built with **Vite** into plain files in `dashboard/dist`. The engine serves those files
at `/lab/`, so the lab and the API live at the same address.

| File | Role |
|---|---|
| `dashboard/src/api.ts` | Every call to the engine, with types; sends the stored key |
| `dashboard/src/state.tsx` | Shared state: the current match setup, tuning knobs, metadata; saved in the browser between visits |
| `dashboard/src/App.tsx` | Navigation, the access-key box, and the pages |
| `pages/MatchLab.tsx` | Pick two teams, play one match, inspect every ball and the engine's odds |
| `pages/BatchLab.tsx` | Play a fixture hundreds of times: win bar, score distribution, top performers |
| `pages/Calibration.tsx` | The realism check against real cricket |
| `pages/Players.tsx` | Search every card, open a player's page with his rating year by year |
| `pages/Notebook.tsx` | Saved experiments and founders' notes |
| `components/` | Team editor (with search and swap), knobs panel, scorecards, ball ledger, save bar |
| `charts/` | Run chart (worm), histograms, win bar, rating history |

If the lab breaks, the game is not affected: the game backend never uses it. Build errors show up in CI
(`npm run build` type-checks everything).

---

## Part 6. Is this AI? Models and architecture

### 6.1 The short answer

There is **no neural network** and **no AI model running during a match**. The engine is a **statistical simulation
model**: in the kitchen, a few classic statistics and machine-learning techniques are *fitted* to real data (that is
the "training"); at the counter, the simulator only multiplies the fitted numbers and rolls dice. This is how most
serious sports simulators work, and it has three big advantages for a game:

- **Explainable.** For every ball you can see why it happened (the lab shows the exact probabilities).
- **Fast and cheap.** Milliseconds per match on one small server, no GPU.
- **Controllable.** Every effect can be switched off or scaled with a knob, and "Kohli 2016" really is Kohli 2016.

### 6.2 The architecture

- **Offline batch pipeline + read-only service.** The slow, data-heavy work happens once, offline, and produces a
  file. The service only reads the file. This makes the service simple to run (no database needed to play), fast,
  and safe to restart or copy.
- **Stateless service.** Each request is answered from the request plus the in-memory catalog; nothing is remembered
  between requests (except lab notes). Several copies can run side by side.
- **Two sizes, one code base.** The same image runs the lite bundle (game cards only, free hosting) or the full one
  (everything, with the online lab). Only the setting `OUT_ENGINE_BUNDLE_PATH` differs.
- **Versioned everything.** Engine code (`ENGINE_VERSION`), data (`bundle_version`), API (`/v1`). A stored match
  can always be traced to the exact code and data that produced it.

### 6.3 Every model and technique used

| Technique | Plain meaning | What it learns | From | Code |
|---|---|---|---|---|
| Multiplicative rate model ("log5") | Chance of an outcome = average chance × batter's ratio × bowler's ratio × context | The whole ball model | Everything below | `sim/model.py` |
| Frequency tables with smoothing | Count how often each outcome happens per over, add a tiny constant so nothing is impossible | Base outcome mix per over, wides, no-balls, extras | Modern full-member first innings | `baselines.base_tables`, `extras_distributions` |
| Iterative proportional fitting | Adjust two sets of factors alternately until they explain the data together | Over effect and settled-batter effect | Same | `baselines.joint_base_and_settle` |
| Ridge regression (log-linear) | Best-fitting team strengths, gently pulled toward typical values | Team batting and bowling strength per year | All international balls | `baselines._solve_team_effects`, `team_factors` |
| Non-linear curve fit (grid search + least squares) | Find the curve that best fits "runs still to come" | Resource curve, par wickets, wicket value | Completed first innings | `baselines.resource_model` |
| Empirical Bayes shrinkage | Trust a player's record in proportion to how much of it there is; the data sets how much | Every player's ratios (class and form) | Each player's balls, and whole careers for the strength | `profiles._career_shrinkage_strength`, `shrink` |
| Exponential time weighting | Recent matches count more (half-lives of 1 and 3 years) | Form and class | Same | `profiles.build_format` |
| Gaussian mixture model (unsupervised clustering) | Find two natural groups of bowlers from four clues | Pace or spin | Every bowler's balls | `bowler_types._gmm_spin_posterior` |
| Least-squares regression + bisection | Learn the full outcome shape from two numbers | Pre-2003 players' profiles | Modern players with similar numbers | `legends.fit_shape`, `ratios_from_targets` |
| Z-score mapping between distributions | Keep standing among peers when changing format | Cross-format cards | Spread of real players per format | `universal.convert` |
| Percentile scale | Rank against the field, map onto 25-99 | Visible ratings | Regular full-member player-years | `ratings.RatingScale` |
| Monte Carlo simulation | Play the match with random draws | Matches, batches, calibration | The bundle | `sim/engine.py`, `sim/batch.py` |

### 6.4 What "training" means here, and how to retrain

"Training" is the `build-bundle` step: about one minute, on a laptop, from the warehouse. It is **deterministic**:
the same warehouse and curation files always give the same bundle (and the same bundle version). To retrain on new
matches: `uv run out-engine data refresh`, run the tests, commit the new bundle, push. Render redeploys. There are no
model weights to tune by hand and no training runs to babysit.

### 6.5 Why not a neural network

The vision document rules out live machine-learning inference per ball, and the reasons still hold: a neural network
would be a black box (no "why did this ball happen"), would need far more data per player than exists for most
player-years, could not easily represent "Kohli in 2016 specifically", and would be slower and harder to control.
The multiplicative model is a hand-built version of what a multinomial logistic model would learn. If one day the
founders want a fitted model, the same features can train one offline and export its numbers into the bundle; the
ball loop would stay the same.

### 6.6 What is learned and what is designed

Learned from data: base rates per over, settled-batter effects, era factors, team strengths, every player ratio,
matchups, extras tendencies, phase usage, pace or spin, the resource curve, par wickets, dismissal mixes, rating
scales. Designed by hand (few and modest, each one a knob or documented): the intent mix and multipliers, chase
pressure strength, pitch effects (±5-15%), keeper catch share, captain preferences, the player-of-match formula, the
non-bowler penalty, the AI draft bonuses, and the rating taste choices (blend weights, caps, scale anchors).
[engine-model.md](engine-model.md) has the full table.

### 6.7 How we know it works

- **Calibration** (3.8): 19 of 19 real-cricket measures within tolerance in both formats.
- **Validation** (1.6): every imported match reconciles exactly with its source file.
- **Tests** (Part 7): 43 automated checks, including a full AI draft that ends in a legal match.
- **Batch sense checks**: strong sides win more often (India 2024 beats Papua New Guinea 2021 95% of the time) but
  upsets happen; balanced sides beat lopsided ones.

---

## Part 7. Working on it safely

### 7.1 The repository

```
src/out_engine/          the Python package
  api/                   FastAPI app, endpoints, auth, errors, schemas
  sim/                   the simulator: engine, model, captain, rules, knobs, batch, calibration
  pipeline/              the kitchen: download, ingest, validate, frames, baselines, profiles, ratings,
                         bowler types, universal, legends (classic players), team-years, bundle
  warehouse/, lab/       database tables
  catalog.py, draft.py   the in-memory card library; AI drafting
  cli.py, settings.py, db.py
migrations/              database table creation (Alembic)
data/curation/           hand-made inputs (committed)
data/raw/                downloads (not committed; re-downloadable)
artifacts/               the bundle and the OpenAPI schema (committed)
dashboard/               the Engine Lab (React)
tests/                   automated tests and five real fixture matches
docs/                    these guides
Dockerfile, render.yaml  how the service is packaged and deployed
.github/workflows/ci.yml the checks that run on every push
```

### 7.2 Tests (`tests/`)

Run `uv run pytest -q`.

| File | Checks |
|---|---|
| `test_ingest.py` | Import of five real Cricsheet matches into a throw-away SQLite database: totals match the source files, re-import changes nothing, revisions replace, super overs and extras, per-match stats add up, broken files are recorded, inconsistent runs are refused |
| `test_engine_rules.py` | Laws of cricket: totals add up, quotas, no consecutive overs, strike rotation, free hits, how innings end, valid probabilities, the same seed replays exactly, the same person in both teams is rejected |
| `test_engine_behaviour.py` | Behaviour: stronger teams win more but not always, better batters score more, skill weight 0 makes teams even, dry pitches help spin and flat ones help batting, chase pressure makes batters attack |
| `test_bundle.py` | The bundle: structure, ids, ratings in range, every card playable in both formats, legend teams' make-up, team-year cards' format mix, fans' ordering (Kohli, Rohit, Sachin above Afridi in ODIs) |
| `test_api.py` | Every endpoint: search, player pages, simulate, batch, calibration, lab notes, lab token, API key, team-years, a full AI draft that becomes a legal match |

### 7.3 Continuous integration (`.github/workflows/ci.yml`)

On every push and pull request, GitHub runs three jobs: lint, type checks and tests for the engine (`ruff`, `mypy`,
`pytest`); type check and build of the dashboard; and a build of the Docker image, which is started and asked for
`/health` and a protected endpoint. A red cross on GitHub means something broke before it reached Render.

### 7.4 Deployment

[deployment.md](deployment.md): Render Blueprint, settings, updating the data, scaling.

### 7.5 Recipes

- **Change a tuning knob's default.** Try it in the lab, run Calibration and a batch, save both with a note. If it
  is better, change the default in `sim/params.py`, update `docs/engine-model.md`, run the tests.
- **Fix a player's pace/spin label.** Add a row to `data/curation/bowling_types.csv`, rebuild the bundle.
- **Add or correct a pre-2003 player.** Edit `classic_players.csv` (and `classic_team_years.csv` for squads),
  rebuild, check his card in the lab.
- **New matches from Cricsheet.** `uv run out-engine data refresh`, `uv run pytest -q`, commit the bundle, push.
- **Add an endpoint.** Add a function to the right router in `api/`, a Pydantic model for its request, a test in
  `tests/test_api.py`, then `uv run out-engine openapi` and commit the new schema.

Before every commit: `uv run ruff check src tests migrations && uv run mypy src && uv run pytest -q`.

---

## Part 8. What if it breaks

| What you see | What it means | What to do |
|---|---|---|
| The first call after a quiet spell takes about a minute | The free plan put the service to sleep (the keep-awake ping stops while it restarts) | Normal after a restart on the free plan; keep a long timeout. Check `OUT_ENGINE_KEEP_AWAKE=true` in Render |
| Render shows the service "unhealthy" | `/health` does not answer: the app failed to start | Render logs. Usually the lab database (migrations) or memory. With `OUT_ENGINE_ENABLE_LAB=false` the engine starts without any database. |
| Memory warnings or restarts | The plan is too small for ~450 MB of cards | Use a plan with at least 1 GB (Standard on Render) |
| Game gets `401` | Key mismatch | Copy `OUT_ENGINE_API_KEY` from Render into the backend again |
| Game gets `422 invalid_match` | The backend sent an illegal team | Read `issues`; usually a person drafted twice or a card of the wrong format |
| Game gets `404` for a team-year | Unknown id, or a team-year missing from a new bundle | Re-read `GET /v1/team-years` after each data update |
| Lab shows "Access key needed" | Lab or API key set on the server | Paste the lab token |
| Lab notes do not save | Lab database unreachable | Render database status; `OUT_ENGINE_LAB_DATABASE_URL` |
| CI red on "Engine" | A test, lint or type error | Open the run on GitHub; the failing line is shown |
| CI red on "Docker image" | The image does not build or start | Same; Render would fail the same way, so fix before merging |
| `data refresh` stops at validate | Imported data does not match its source | The report lists mismatching matches; nothing was published |
| Ratings look wrong after a refresh | New seasons changed the scale or a player's sample | Compare with the old bundle in the lab; adjust curated files if needed |
| Matches feel too predictable or too random | Skill weights, form and conditions spread | Lab knobs + Calibration + Batch, then a note |

The engine is built so that the worst failures are loud and early: bad data stops the pipeline, bad requests get
clear errors, bad code fails CI, and the running service only ever reads a file that passed all checks.

---

## Appendix: every file

**API (`src/out_engine/api/`)**

| File | Purpose |
|---|---|
| `app.py` | Builds the FastAPI app: settings, catalog, engine, CORS, errors, routers, health, dashboard |
| `auth.py` | API key check for `/v1` |
| `errors.py` | One error format for every failure |
| `game.py` | Team-years, pools, AI auto-pick, arrange |
| `lab.py` | Lab notes and experiments, lab token check |
| `routes.py` | Meta, collections, squads, player search and pages, simulate, batch, calibration |
| `schemas.py` | Request and response models |

**Simulator (`src/out_engine/sim/`)**

| File | Purpose |
|---|---|
| `engine.py` | Validates a match and plays it ball by ball; scorecards, result, player of the match, commentary |
| `model.py` | The ball model: per-match players, intent, extras, outcome probabilities, sampling |
| `captain.py` | Picks the bowler for each over within the rules |
| `rules.py` | T20 and ODI rules |
| `constants.py` | Designer constants |
| `params.py` | Tuning knobs |
| `setup.py` | Match request models |
| `outcomes.py` | The nine outcomes |
| `batch.py` | Many matches, aggregated |
| `calibration.py` | Realism check against real cricket |

**Kitchen (`src/out_engine/pipeline/`)**

| File | Purpose |
|---|---|
| `sources.py` | Which Cricsheet files we use |
| `download.py` | Fetch and fingerprint downloads |
| `ingest.py` | Check and import matches; player names, register, per-match stats |
| `validate.py` | Reconcile with source files; integrity checks |
| `frames.py` | Every ball with its context; reference teams |
| `baselines.py` | The average world: base, settle, era, team strength, resources, extras, real targets |
| `bowler_types.py` | Pace or spin from four clues |
| `profiles.py` | Year versions with opposition adjustment and class/form shrinkage |
| `ratings.py` | Visible ratings and roles |
| `universal.py` | Conversion between formats |
| `legends.py` | Pre-2003 players from career records |
| `team_years.py` | Format-free team-year cards |
| `bundle.py` | Assembles everything into the bundle |

**Other Python**

| File | Purpose |
|---|---|
| `catalog.py` | The in-memory card library and search |
| `draft.py` | AI drafting and batting order |
| `cli.py` | The `out-engine` command |
| `settings.py` | Environment settings |
| `db.py` | Database connections and transactions |
| `warehouse/models.py`, `lab/models.py` | Table definitions |
| `migrations/` | Table creation |

**Data and deployment**

| Path | Purpose |
|---|---|
| `data/curation/*.csv` | Hand-made inputs (see 1.1) |
| `artifacts/profile_bundle.json.gz` | The bundle the engine loads |
| `artifacts/openapi.json` | The API schema |
| `Dockerfile` | Builds the dashboard and the service into one image |
| `render.yaml` | Render Blueprint: service and lab database |
| `.github/workflows/ci.yml` | Checks on every push |
| `pyproject.toml`, `uv.lock` | Python package and exact dependency versions |
| `dashboard/` | The Engine Lab |
