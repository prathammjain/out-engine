"""Load warehouse deliveries into a pandas frame with the per-ball context the ETL needs."""

import numpy as np
import pandas as pd
from sqlalchemy import text
from sqlalchemy.orm import Session

from out_engine.sim.outcomes import BYES, DOT, FOUR, ONE, RUN_OUT, SIX, THREE, TWO, WICKET
from out_engine.sim.rules import FORMATS

# ICC full members present in Cricsheet data. Afghanistan men's matches are withheld by
# Cricsheet, so Afghanistan is absent. Matches between these teams define the reference
# level that baselines and ratings are expressed against.
REFERENCE_TEAMS = frozenset(
    {
        "Australia",
        "Bangladesh",
        "England",
        "India",
        "Ireland",
        "New Zealand",
        "Pakistan",
        "South Africa",
        "Sri Lanka",
        "West Indies",
        "Zimbabwe",
    }
)

_QUERY = """
SELECT d.id, i.match_id, m.start_date, i.innings_number, i.id AS innings_id,
       bt.name AS batting_team, wt.name AS bowling_team,
       i.target_runs, m.scheduled_overs, m.win_method, m.result, win.name AS winner,
       d.over_number, d.batter_id, d.non_striker_id, d.bowler_id,
       d.runs_batter, d.runs_extras, d.runs_total, d.non_boundary,
       d.extras_wides, d.extras_noballs, d.extras_byes, d.extras_legbyes, d.is_legal,
       w.kind AS wicket_kind, w.player_out_id, COALESCE(w.bowler_credited, FALSE) AS bowler_credited
FROM deliveries d
JOIN innings i ON i.id = d.innings_id
JOIN matches m ON m.id = i.match_id
JOIN teams bt ON bt.id = i.batting_team_id
JOIN teams wt ON wt.id = i.bowling_team_id
LEFT JOIN teams win ON win.id = m.winner_id
LEFT JOIN LATERAL (
    SELECT kind, player_out_id, bowler_credited FROM wickets
    WHERE delivery_id = d.id AND kind NOT IN ('retired hurt', 'retired not out')
    ORDER BY bowler_credited DESC LIMIT 1
) w ON TRUE
WHERE m.match_type = :match_type AND m.gender = 'male' AND NOT i.is_super_over
ORDER BY d.id
"""


def load_deliveries(session: Session, match_type: str) -> pd.DataFrame:
    df = pd.read_sql(text(_QUERY), session.connection(), params={"match_type": match_type})
    return add_context(df, match_type)


def add_context(df: pd.DataFrame, match_type: str) -> pd.DataFrame:
    rules = FORMATS[match_type]
    for col in (
        "batter_id",
        "non_striker_id",
        "bowler_id",
        "player_out_id",
        "batting_team",
        "bowling_team",
        "wicket_kind",
        "win_method",
        "result",
        "winner",
    ):
        df[col] = df[col].astype("category")
    df["start_date"] = pd.to_datetime(df["start_date"])
    df["year"] = df["start_date"].dt.year
    df["is_wide"] = df["extras_wides"] > 0
    df["is_noball"] = df["extras_noballs"] > 0
    df["is_wicket"] = df["wicket_kind"].notna().to_numpy()
    df["reference"] = (df["batting_team"].isin(REFERENCE_TEAMS) & df["bowling_team"].isin(REFERENCE_TEAMS)).to_numpy()
    df["over_number"] = df["over_number"].clip(upper=rules.overs - 1)
    # Full-length matches with a normal result: rain-shortened (D/L) games compress the innings,
    # so their "over 25" behaves like a death over and would distort per-over baselines.
    df["full_length"] = (
        (df["scheduled_overs"] == rules.overs) & df["win_method"].isna() & df["result"].isin(["win", "tie"])
    ).to_numpy()

    # Legal-ball outcome category (-1 for wides and no-balls).
    rb = df["runs_batter"]
    outcome = np.select(
        [
            df["is_wicket"] & df["bowler_credited"],
            (df["wicket_kind"] == "run out").to_numpy(),
            (df["extras_byes"] + df["extras_legbyes"]) > 0,
            rb == 0,
            rb == 1,
            rb == 2,
            rb == 3,
            rb.isin([4, 5]),
            rb >= 6,
        ],
        [WICKET, RUN_OUT, BYES, DOT, ONE, TWO, THREE, FOUR, SIX],
        default=DOT,
    )
    df["outcome"] = np.where(df["is_legal"], outcome, -1)

    inn = df.groupby("innings_id", sort=False)
    df["legal_before"] = inn["is_legal"].cumsum() - df["is_legal"].astype(int)
    df["runs_before"] = inn["runs_total"].cumsum() - df["runs_total"]
    df["wickets_before"] = inn["is_wicket"].cumsum() - df["is_wicket"].astype(int)
    df["_faced"] = (~df["is_wide"]).astype(int)
    df["balls_faced_before"] = (
        df.groupby(["innings_id", "batter_id"], sort=False, observed=True)["_faced"].cumsum() - df["_faced"]
    )
    df.drop(columns="_faced", inplace=True)
    bands = np.array(rules.settle_bands)
    df["settle_band"] = np.searchsorted(bands, df["balls_faced_before"].to_numpy(), side="right") - 1
    return df
