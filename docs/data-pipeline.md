# Data pipeline

From Cricsheet files to the profile bundle the engine loads. Code references are to `src/out_engine/pipeline/`.

## Layers

| Layer | Where | Rebuildable from |
|---|---|---|
| Raw source | `data/raw/<dataset>/<UTC stamp>/archive.zip`, plus `data/raw/manifest.json` | Cricsheet |
| Normalized warehouse | Postgres tables: `matches`, `innings`, `deliveries`, `wickets`, `players`, `teams`, `venues`, `match_players`, `ingestion_runs`, `ingestion_errors` | raw zips |
| Derived stats | `player_match_stats` | warehouse |
| Profiles, ratings and engine tables | `artifacts/profile_bundle.json.gz` | warehouse + `data/curation/` |

Each layer can be rebuilt from the one before it, and the engine reads only the last. Raw zips are never modified.
The manifest records the URL, SHA-256, size, the server's Last-Modified header and the download time. The bundle
records which downloads it was built from.

## Datasets

| Key | Source | Contents |
|---|---|---|
| `t20i_male` | `cricsheet.org/downloads/t20s_male_json.zip` | All men's T20 internationals (3,627 matches, 2005–2026) |
| `odi_male` | `cricsheet.org/downloads/odis_male_json.zip` | All men's ODIs (2,596 matches, 2002–2026) |
| `people` | `cricsheet.org/register/people.csv` | Player register: stable ids, unique names, ESPNcricinfo keys |
| `names` | `cricsheet.org/register/names.csv` | Alternative names per person, e.g. "Virat Kohli" for "V Kohli", used for search |

World Cup matches are inside these archives and are found by event name. Cricsheet withholds matches involving
Afghanistan men.

To add a dataset, such as IPL or the Champions Trophy, add an entry to `sources.py`. Snapshots are defined in
`profiles.py` (`WC_EVENTS`).

## Ingestion (`ingest.py`)

- **Pure parse first.** `parse_match` validates the file before anything is written. Every name must resolve through
  the match registry, `runs.total` must equal batter plus extras, and the extras breakdown must equal `runs.extras`.
  A failed parse is logged to `ingestion_errors`; it never skips data silently.
- **Idempotent per match.** The key is the Cricsheet match id plus the file's SHA-256. An unchanged file is skipped. A
  revised file is replaced, by deleting with cascade and re-inserting. Each match is written in its own savepoint.
- **Stored as recorded.** Over number, delivery sequence (counting wides and no-balls), all extras by type, the
  non-boundary flag, legal or not, every wicket (kind, player out, fielders, bowler-credited or not), super overs,
  targets, penalty runs, D/L results, ties and no-results.
- **Timings:** first full ingest about 3.5 minutes; a re-run with nothing new about 1 second.

## Validation (`validate.py`, `out-engine data validate`)

1. **Reconciliation.** For every match file, innings, deliveries, total runs and wickets are compared with the
   warehouse. Current result: 6,223 of 6,223 match exactly.
2. **Integrity.** Zero deliveries by players not listed in the match, zero innings by teams not in the match, zero
   extras arithmetic mismatches, and zero ingestion errors.
3. **Informational.** These don't fail validation:
   - Counts of dismissal kinds, including rare ones such as obstructing the field and timed out.
   - 168 non-final overs without exactly six legal balls. These are umpire miscounts recorded faithfully by Cricsheet.
   - 183 no-result matches.
   - Matches per year, and World Cup coverage per edition.
   - 91 same-day, same-teams matches. These are genuine associate double-headers, checked by hand.

## From deliveries to profiles (`baselines.py`, `profiles.py`)

### 1. Reference level

All comparisons are against **matches between ICC full members**, the reference population. That level is what the
engine plays at by default.

### 2. Context terms, from the reference population

- **Base outcome mix per over and settling-in factors per balls-faced band.** These are fitted jointly, because in
  over 1 nearly every batter is new. They use first innings of full-length matches only: rain-shortened games compress
  an innings, and chase acceleration is added by the engine's own chase-pressure model.
- **Era factors per year**, shrunk to 1 in thin years. In 2014, sixes were about 28% rarer than in the modern
  baseline.
- **Team strength per team and year.** Batting and bowling factors for runs and wickets come from a weighted ridge
  regression on a two-year window. Associates are shrunk toward an estimated associate mean, not toward the
  full-member level. A direct solve is used so that weakly connected groups get a properly identified level, for
  example African associates who rarely play full members.

### 3. Expected outcome for every real ball

Each ball's expected outcome is `base × era × settle × opposition`. The opposition term for a batter is the bowling
side's strength, and for a bowler it is the batting side's strength.

### 4. Year versions

Every player gets a version for every calendar year in which they played at least three internationals of the
format. Associates need five, and only for teams that have played a World Cup. Anyone who played a World Cup that year
always qualifies. That gives 4,675 T20 and 5,227 ODI versions.

Each version uses the player's matches in the 24 months up to the end of that year, with a recency half-life of one
year. Balls against much weaker opposition count for less, down to 15% of a normal ball, because the correction for
them is an extrapolation and shouldn't be trusted fully.

### 5. Ratios, shrunk in two levels ("class + form")

- **Class:** the player's whole record up to the tournament, with a three-year half-life, is shrunk toward the average
  for their team tier and batting slot (top, middle, lower, tail) or bowling role (frontline, part-time).
- **Form:** the 24-month window is then shrunk toward that class estimate, at half the between-player prior
  strength (`FORM_STRENGTH`). That makes a big year look like a big year, so each version is distinct.
- **Shrinkage strength per outcome** is empirical Bayes, from the between-player variance across whole careers.
  Strengths are weak for sixes (players genuinely differ a lot) and strong for twos and threes.

### 6. Pace or spin (`bowler_types.py`)

An unsupervised two-cluster model separates bowlers using four signals:

- leg-bye rate
- wide rate
- stumping rate
- share of powerplay balls

Checked against 75 well-known bowlers, it got 74 right. Overrides live in `data/curation/bowling_types.csv`.

### 7. Keepers

A keeper is any player with a stumping in the data.

## Classic players: before ball-by-ball (`legends.py`)

Cricsheet starts in 2002, so earlier players come from two curated files:

- `data/curation/classic_players.csv`: one row per player with ODI career aggregates (matches, runs, average,
  strike rate, wickets, bowling average, economy), batting slot, pace or spin, keeper, and `legend` (1 = also a
  career card in the Legends collection). 438 players; the 43 legends among them.
- `data/curation/classic_team_years.csv`: which team-years each player belongs to. Today these are the big-8 squads
  of every World Cup from 1975 to 1999 (52 team-years, 731 places), so the dice can land on West Indies 1983.

Each player becomes a simulation profile:

1. The aggregates are divided by the scoring averages of the years the player was active. Those come from
   `data/curation/era_baselines.csv` before 2002 and from Cricsheet afterwards. A strike rate of 90 in the 1980s is
   about 1.4 times the batting average of the time. A missing strike rate is taken as typical for the batting slot.
2. Short records are pulled toward a typical player in the same slot or role, counting fully from about 300 balls
   (the same yardstick as a "high" ball-by-ball sample), so three ODIs at an average of 80 do not make a star.
3. The two relative numbers, scoring rate and dismissal rate, become a full outcome profile (dots, 1s to 6s, wickets).
   The shape comes from a least-squares fit on real players with similar numbers.
4. Scoring is rescaled so the relative scoring rate is matched exactly. Bowling works the same way, from economy and
   balls per wicket.

A player gets one card per team-year, all from the same career record (the sources give careers, not seasons).
Players who also appear in Cricsheet are linked through `cricsheet_name`, choosing the namesake who played for the
same team, so their classic cards and their later year versions are the same person: 66 are linked, including
Sachin Tendulkar, Wasim Akram and Mahela Jayawardene.

Sources and trust: squads and career figures come from Wikipedia (CC BY-SA 4.0). Wikipedia has no strike rates, so
they were typed from memory by the assistant that built this for the 177 players with 700+ ODI runs; the rest use
their slot's typical tempo. Verify before release. The pre-2002 era rows are approximations extrapolated from the
2002–04 Cricsheet averages.

## Playing every version in either format (`universal.py`)

Every version is converted to the other format so it keeps the same standing among peers. For each outcome
separately, batting and bowling alike:

```
log r_target = mean_target + (sd_target / sd_source) · (log r_source − mean_source)
```

A batter two standard deviations above the ODI field at hitting sixes becomes two above the T20 field. This is a
deliberate game-design choice: calibre carries across formats, with no regression to the mean for "never played it".
Converted profiles say so, with `converted: true` and `provenance.converted_from`.

## Team-years: the game's cards (`team_years.py`)

The game's dice lands on a team in a year ("India 2018") whatever format the room plays. A team-year is everyone
who played for the team that year in either format, and each person-year gets one card per playing format
(`t20:year-2018:<person>`):

- Plenty of data in the room's format that year (300 weighted balls, a "high" sample): that format alone.
  Suryakumar Yadav's 2023 T20 card is his T20 version, untouched by his weaker ODIs.
- None: the other format's version, converted. Jasprit Bumrah 2019 in T20 comes from his 2019 ODIs.
- In between: a weighted mix in log-ratio space, where the room's own format counts for
  `n_own / (n_own + n_other · (1 − n_own/300))`. Michael Hussey 2007 played few T20s, so his T20 card leans on his
  ODIs (83 instead of a near-average 68).

Batting and bowling are weighed separately, and every card records its mix in `sample.own_format_share`. Team-years
under eleven players are left out. Each has a pool and the XI an AI drafter would build from it.

**AI drafting** (`out_engine/draft.py`): the best-rated option plus a bonus for each gap it fills (a keeper, five
frontline bowlers, five batters); once the remaining picks are all needed for gaps, only gap-fillers qualify. Batch
tests show why: eleven star batters beat a balanced side of the same rating only 13% of the time.

## Ratings (`ratings.py`)

The ratings keep four layers apart, as the vision requires (§4.4):

1. **Observed.** The raw stats are stored untouched in `observed`: the calendar year, the 24-month window, the World
   Cup if any, or the curated career record. Each block's label is in `observed_labels`.
2. **Skill.** A neutral-context projection: strike rate, average, economy and balls per wicket under the modern
   baseline. These sit in `skill`.
3. **Visible ratings.** These are built for people choosing a team, so they follow how fans judge players:
   - Batting blends projected average and strike rate: 65/35 in ODIs and 50/50 in T20s.
   - Bowling blends economy and balls per wicket: 50/50 in ODIs and 60/40 in T20s.
   - Extreme values count with diminishing returns. In ODIs strike rate saturates early, so a 155 strike rate at an
     average of 39 rates below a 63 average.
   - Each blend becomes a percentile among regular full-member player-years of the format. Percentiles map onto a game
     scale: median 74, top 10% at 87 or more, top 3% at 91 or more, top 0.5% at 95 or more, approaching 99 only for
     players beyond almost everyone in the data.
   - Overall is batting for batters and bowling for bowlers. All-rounders, who need both skills at 72 or more, get
     their best skill plus 0.15 per point their other skill is above 75.
   - Non-bowlers show no bowling rating.
4. **Simulation parameters.** These sit in `sim`. They are the outcome ratios the engine multiplies in, plus phase
   usage and extras tendencies. Ratings never enter the simulation.

Manual changes to visible ratings go in `data/curation/rating_adjustments.csv`. Each one is recorded in the profile
(`manual_adjustment`, `manual_reason`) and never alters the simulation parameters.

Examples at the shipped settings:

| Player | Rating |
|---|---|
| Virat Kohli, T20Is 2016 | 88 |
| Virat Kohli, T20Is 2022 | 84 |
| Virat Kohli, ODIs 2018 | 96 |
| Viv Richards, ODI career | 96 |
| Sachin Tendulkar, ODI career | 94 |
| Shahid Afridi, ODI peak | 92 |

## Peaks, collections and squads (`bundle.py`)

- **Game cards.** Team-year cards and curated legend records. Peaks, legacy scores and legend teams use only these.
- **Peak.** Each person's best card in a format, among cards built mostly from that format's own data when he has
  any (Kohli's T20 peak is a T20 year), else among all his cards (Muralitharan barely played T20Is).
- **Team-year collections.** One per calendar year: every team's pool and its best XI as an AI would draft it.
- **Year collections (by format).** Each team's most-used XI that year, in typical batting order. Calibration uses
  these.
- **World Cup collections.** Each team's most-used XI at the tournament, using players' versions for that year.
- **Legend teams (all-time)**, for each full member and format; the game's legend roll uses the big 8. Players are
  ranked by legacy score: the average of their best five years, with missing years counted as an ordinary 65.
  Curated records count as five full years, since a career record already averages a career. The pool is 18 players
  with the same role mix for every country (2 keepers, 6 frontline bowlers with at least 2 spin and 3 pace, 2
  all-rounders, then the best of the rest). Its XI has a keeper, at least one spinner and two pacers, five frontline
  bowlers, an all-rounder, and the best remaining batters.

## Refreshing data

```bash
uv run out-engine data refresh     # downloads fresh archives, then everything else
```

After a refresh:

1. Commit the new `artifacts/profile_bundle.json.gz` and `artifacts/openapi.json` if the API changed.
2. Run calibration in the lab, because the base tables move as new matches arrive.
3. Save the run as an experiment.

The bundle version (`YYYYMMDD-<hash>`) changes whenever its content changes. Saved experiments record it, so you can
tell when a replay would differ.
