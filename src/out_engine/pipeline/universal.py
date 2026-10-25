"""Universal player pool: every version playable in every format.

A player version is estimated from the format they actually played (or, for legends, from
curated career records). To use it in the other format, each outcome ratio is converted so the
player keeps the same standing relative to their peers:

    log r_target = mean_target + (sd_target / sd_source) · (log r_source − mean_source)

computed per outcome (dot, 1, 2, 3, 4, 6, wicket) and separately for batting and bowling, using
the spread of players in each format's own data. A batter two standard deviations above the ODI
field at hitting sixes becomes two standard deviations above the T20 field. This is a deliberate
game-design choice: ratings and calibre carry across formats; there is no regression to the mean
for "never played the format".
"""

import numpy as np

from out_engine.sim.outcomes import SKILL_OUTCOMES
from out_engine.sim.rules import FORMATS

SKILL_MASK = np.isin(np.arange(9), SKILL_OUTCOMES)


def population_stats(versions: list[dict]) -> dict:
    """Mean and sd of log outcome ratios among well-sampled native versions of one format."""
    out = {}
    for side, key, quality in (("bat", "r_bat", "bat_quality"), ("bowl", "r_bowl", "bowl_quality")):
        sel = [v for v in versions if v["origin"] == "cricsheet" and v["sample"][quality] != "low"]
        if side == "bowl":
            sel = [v for v in sel if v["bowl_group"] != "none"]
        logs = np.log(np.array([v[key] for v in sel]))
        out[side] = (logs.mean(axis=0), logs.std(axis=0) + 1e-6)
    return out


def _phase_expected(fmt: str) -> np.ndarray:
    r = FORMATS[fmt]
    return np.array([r.powerplay_overs, r.death_start - r.powerplay_overs, r.overs - r.death_start]) / r.overs


def convert(version: dict, target: str, source_stats: dict, target_stats: dict) -> dict:
    """Copy of `version` with simulation parameters expressed for the `target` format."""
    out = dict(version)
    for side, key in (("bat", "r_bat"), ("bowl", "r_bowl")):
        mu_s, sd_s = source_stats[side]
        mu_t, sd_t = target_stats[side]
        logr = np.log(version[key])
        mapped = np.exp(mu_t + (sd_t / sd_s) * (logr - mu_s))
        out[key] = np.where(SKILL_MASK, np.clip(mapped, 0.2, 5.0), 1.0)
    share = np.asarray(version["phase_share"]) * _phase_expected(target) / _phase_expected(version["source_format"])
    out["phase_share"] = share / share.sum()
    out["converted_from"] = version["source_format"]
    return out
