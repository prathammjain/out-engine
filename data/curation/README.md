# Curation files (manual, human-maintained)

These files hold **manual** decisions. They are kept separate from statistically derived
values on purpose, and every profile records whether a manual value was applied.

- `bowling_types.csv` — override the inferred pace/spin label for a bowler.
  Columns: `player_id` (Cricsheet registry id), `name` (for readability only),
  `bowling_type` (`pace` or `spin`), `note` (why / source).
- `rating_adjustments.csv` — add or subtract points from a profile's **visible overall
  rating** only (simulation parameters are never changed by this file).
  Columns: `profile_id` (e.g. `t20wc-2016:ba607b88`), `adjustment` (integer), `reason`.

- `classic_players.csv` — players from before the ball-by-ball era (Cricsheet starts in 2002), as ODI career
  aggregates. Columns: `key` (slug; the person id is `legend-<key>` unless linked), `name` (scorecard style),
  `full_name`, `team` (for the legend career card), `cricsheet_name` (links the player to their Cricsheet identity
  when they also played after 2002), `from_year`, `to_year`, `batting_position`, `bowling_type` (`pace`/`spin`/blank),
  `keeper` (1/0), `matches`, `runs`, `bat_average`, `bat_strike_rate`, `wickets`, `bowl_average`, `bowl_economy`,
  `legend` (1 = also a career card in the Legends collection), `source`. Leave a figure blank when unknown: a missing
  strike rate means "typical for the batting slot"; missing bowling means a non-bowler.
  **Counting stats and squads came from Wikipedia (CC BY-SA 4.0); strike rates for players with 700+ runs were typed
  from memory by the assistant that built this repo. Verify before any public release.**
- `classic_team_years.csv` — `year`, `team`, `key`: who was in each pre-2003 team-year (today the big-8 World Cup
  squads of 1975–1999). Add rows to create more team-years; a team-year needs at least eleven players.
- `era_baselines.csv` — scoring context for years before Cricsheet: all-batter strike rate and
  average, bowler economy and balls per wicket. Rows are approximations extrapolated from the
  2002-04 Cricsheet averages; refine them if better figures are available.

Rebuild the bundle after editing: `uv run out-engine data build-bundle`.
