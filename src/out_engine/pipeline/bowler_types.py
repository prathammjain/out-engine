"""Infer pace vs spin for every bowler, because Cricsheet does not record bowling style.

Method: an unsupervised two-component Gaussian mixture over four per-bowler signals that
differ physically between pace and spin bowling:
  * leg-bye rate (balls hitting the pad/body are far more common against pace),
  * wide rate,
  * stumping rate (keepers stand up to spin, so stumpings almost only happen off spinners),
  * share of balls bowled in the powerplay (relative to the format average).
Signals are shrunk toward the population mean for low-volume bowlers, so those get an
uncertain posterior. The component with the higher stumping rate is labelled "spin".
Curated overrides in data/curation/bowling_types.csv always win.
"""

import csv
from pathlib import Path

import numpy as np
import pandas as pd
from sqlalchemy import text
from sqlalchemy.orm import Session

_FEATURES_SQL = """
SELECT d.bowler_id AS player_id, m.match_type,
       COUNT(*) AS deliveries,
       SUM(CASE WHEN d.is_legal THEN 1 ELSE 0 END) AS legal,
       SUM(CASE WHEN d.extras_legbyes > 0 THEN 1 ELSE 0 END) AS legbyes,
       SUM(CASE WHEN d.extras_wides > 0 THEN 1 ELSE 0 END) AS wides,
       SUM(CASE WHEN EXISTS (SELECT 1 FROM wickets w WHERE w.delivery_id = d.id AND w.kind = 'stumped')
           THEN 1 ELSE 0 END) AS stumpings,
       SUM(CASE WHEN d.is_legal AND d.over_number < CASE WHEN m.match_type = 'T20' THEN 6 ELSE 10 END
           THEN 1 ELSE 0 END) AS powerplay
FROM deliveries d JOIN innings i ON i.id = d.innings_id JOIN matches m ON m.id = i.match_id
WHERE NOT i.is_super_over AND m.gender = 'male'
GROUP BY d.bowler_id, m.match_type
"""


def bowler_features(session: Session) -> pd.DataFrame:
    raw = pd.read_sql(text(_FEATURES_SQL), session.connection())
    for _fmt, g in raw.groupby("match_type"):
        share = g["powerplay"] / g["legal"].clip(lower=1)
        mean = g["powerplay"].sum() / g["legal"].sum()
        sd = np.sqrt(np.average((share - mean) ** 2, weights=g["legal"]))
        raw.loc[g.index, "pp_z_num"] = (g["powerplay"] - mean * g["legal"]) / sd
    agg = raw.groupby("player_id").agg(
        deliveries=("deliveries", "sum"),
        legal=("legal", "sum"),
        legbyes=("legbyes", "sum"),
        wides=("wides", "sum"),
        stumpings=("stumpings", "sum"),
        pp_z_num=("pp_z_num", "sum"),
    )
    k = 300.0  # pseudo-deliveries pulling small samples toward the population mean
    pop = agg.sum()
    agg["lb"] = np.log((agg["legbyes"] + k * pop["legbyes"] / pop["deliveries"]) / (agg["deliveries"] + k))
    agg["wd"] = np.log((agg["wides"] + k * pop["wides"] / pop["deliveries"]) / (agg["deliveries"] + k))
    agg["st"] = np.sqrt(1000 * (agg["stumpings"] + k * pop["stumpings"] / pop["legal"]) / (agg["legal"] + k))
    agg["pp"] = agg["pp_z_num"] / (agg["legal"] + k)
    return agg


def _gmm_spin_posterior(x: np.ndarray, weights: np.ndarray, spin_init: np.ndarray, iters: int = 200) -> np.ndarray:
    """Two-component diagonal GMM with sample weights; returns P(spin component) per row."""
    mu = np.stack([x[~spin_init].mean(axis=0), x[spin_init].mean(axis=0)])
    var = np.stack([x[~spin_init].var(axis=0), x[spin_init].var(axis=0)]) + 1e-3
    pi = np.array([0.5, 0.5])
    for _ in range(iters):
        logp = np.stack(
            [
                np.log(pi[c]) - 0.5 * (((x - mu[c]) ** 2) / var[c] + np.log(2 * np.pi * var[c])).sum(axis=1)
                for c in range(2)
            ],
            axis=1,
        )
        logp -= logp.max(axis=1, keepdims=True)
        resp = np.exp(logp)
        resp /= resp.sum(axis=1, keepdims=True)
        rw = resp * weights[:, None]
        nk = rw.sum(axis=0)
        pi = nk / nk.sum()
        mu = (rw.T @ x) / nk[:, None]
        var = np.stack([(rw[:, c, None] * (x - mu[c]) ** 2).sum(axis=0) / nk[c] for c in range(2)]) + 1e-3
    spin_component = int(np.argmax(mu[:, 2]))  # higher stumping signal
    return resp[:, spin_component]


def infer_bowler_types(session: Session, curation_dir: Path) -> dict[str, dict]:
    feats = bowler_features(session)
    cols = ["lb", "wd", "st", "pp"]
    x = feats[cols].to_numpy()
    x = (x - x.mean(axis=0)) / x.std(axis=0)
    weights = np.minimum(feats["legal"].to_numpy(float), 3000.0)
    spin_init = (feats["stumpings"] > 0).to_numpy() & (feats["legal"] > 300).to_numpy()
    p_spin = _gmm_spin_posterior(x, weights, spin_init)
    out = {
        pid: {"type": "spin" if p >= 0.5 else "pace", "p_spin": round(float(p), 3), "source": "inferred"}
        for pid, p in zip(feats.index, p_spin, strict=True)
    }
    for row in read_curated_bowling_types(curation_dir):
        out[row["player_id"]] = {
            "type": row["bowling_type"],
            "p_spin": 1.0 if row["bowling_type"] == "spin" else 0.0,
            "source": "curated",
        }
    return out


def read_curated_bowling_types(curation_dir: Path) -> list[dict]:
    path = curation_dir / "bowling_types.csv"
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as fh:
        rows = [r for r in csv.DictReader(fh) if r.get("player_id") and not r["player_id"].startswith("#")]
    for r in rows:
        if r["bowling_type"] not in ("pace", "spin"):
            raise ValueError(f"bowling_types.csv: invalid bowling_type {r['bowling_type']!r} for {r['player_id']}")
    return rows
