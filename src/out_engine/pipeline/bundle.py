"""Assemble the profile bundle the engine loads: versions, ratings, conversions, squads.

Steps
  1. Native year versions for each format (pipeline/profiles.py).
  2. A rating scale per format, fitted on regular full-member players (pipeline/ratings.py).
  3. Legends from curated career records (pipeline/legends.py).
  4. Every version made playable in both formats (pipeline/universal.py).
  5. Team-years: one card per person-year per playing format (pipeline/team_years.py). These, plus
     curated legend records, are the game cards: peaks, all-time XIs and legend teams use them.
  6. Ratings for every playable profile, manual adjustments, peak flags.
  7. Collections and preset squads: team-years, each format's years, World Cups, legend teams.
"""

import csv
import gzip
import hashlib
import json
import re
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
from sqlalchemy.orm import Session

from out_engine import ENGINE_VERSION
from out_engine.catalog import GAME_PREFIXES
from out_engine.draft import arrange, best_xi
from out_engine.pipeline.bowler_types import infer_bowler_types
from out_engine.pipeline.download import latest_download
from out_engine.pipeline.frames import REFERENCE_TEAMS
from out_engine.pipeline.legends import build_legends
from out_engine.pipeline.profiles import PROFILE_METHOD, _keeper_counts, _player_names, build_format
from out_engine.pipeline.ratings import FLOOR, TOP, RatingScale, projections
from out_engine.pipeline.team_years import build_team_years
from out_engine.pipeline.universal import convert, population_stats
from out_engine.settings import get_settings

FORMATS = ("T20", "ODI")


def is_game_card(p: dict) -> bool:
    """Team-year cards and curated legend records: what the game drafts from."""
    return p["snapshot_id"].startswith(GAME_PREFIXES)


def _r(v, nd: int = 4) -> list[float]:
    return [round(float(x), nd) for x in v]


def _aliases(raw_dir: Path) -> dict[str, list[str]]:
    entry = latest_download(raw_dir, "names")
    if not entry:
        return {}
    out: dict[str, list[str]] = defaultdict(list)
    with Path(entry["path"]).open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if row["name"] not in out[row["identifier"]]:
                out[row["identifier"]].append(row["name"])
    return out


def _full_name(aliases: list[str]) -> str | None:
    """The first alias that looks like a full name ("Virat Kohli", not "V Kohli")."""
    for a in aliases:
        parts = a.split()
        if len(parts) >= 2 and re.match(r"^[A-Z][a-z]{2,}", parts[0]):
            return a
    return None


def _profile(v: dict, play: str, tables: dict, scale: RatingScale, names: dict, aliases: dict) -> dict:
    skill = projections(v["r_bat"], v["r_bowl"], v["wide"], v["noball"], tables)
    ratings, role = scale.rate(skill, v["bat_group"], v["bowl_group"], v["is_keeper"])
    person = v["person"]
    al = aliases.get(person, [])
    name = v.get("name") or names.get(person, person)
    full = v.get("full_name") or _full_name(al)
    provenance = dict(v["provenance"])
    if play != v["source_format"]:
        provenance["converted_from"] = v["source_format"]
        provenance["conversion"] = "rating-preserving (see docs/engine-model.md)"
    return {
        "id": f"{play.lower()}:{v['version_id']}:{person}",
        "player_id": person,
        "name": name,
        "full_name": full,
        "aliases": [a for a in al if a not in (name, full)][:4],
        "team": v["team"],
        "snapshot_id": v["version_id"],
        "version_label": v["version_label"],
        "format": play,
        "source_format": v["source_format"],
        "converted": play != v["source_format"],
        "origin": v["origin"],
        "role": role,
        "is_keeper": v["is_keeper"],
        "is_peak": False,
        "bowling_type": v["bowling_type"],
        "bowling_type_source": v["bowling_type_source"],
        "ratings": ratings,
        "skill": skill,
        "sim": {
            "bat": _r(v["r_bat"]),
            "bat_vs_pace": _r(v["matchup"]["pace"]),
            "bat_vs_spin": _r(v["matchup"]["spin"]),
            "bowl": _r(v["r_bowl"]),
            "wide": round(v["wide"], 4),
            "noball": round(v["noball"], 4),
            "phase_share": _r(v["phase_share"], 3),
            "balls_per_match": round(v["balls_per_match"], 2),
            "batting_position": round(v["batting_position"], 2),
            "bat_group": v["bat_group"],
            "bowl_group": v["bowl_group"],
        },
        "observed": v["observed"],
        "observed_labels": v["observed_labels"],
        "sample": v["sample"],
        "provenance": provenance,
    }


def _apply_rating_adjustments(profiles: list[dict], curation_dir: Path) -> int:
    path = curation_dir / "rating_adjustments.csv"
    if not path.exists():
        return 0
    by_id = {p["id"]: p for p in profiles}
    applied = 0
    with path.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            if not row.get("profile_id") or row["profile_id"].startswith("#"):
                continue
            p = by_id.get(row["profile_id"])
            if p is None:
                raise ValueError(f"rating_adjustments.csv: unknown profile {row['profile_id']}")
            adj = int(row["adjustment"])
            p["ratings"]["manual_adjustment"] = adj
            p["ratings"]["manual_reason"] = row.get("reason", "")
            p["ratings"]["overall"] = int(np.clip(p["ratings"]["derived_overall"] + adj, FLOOR, TOP))
            applied += 1
    return applied


def _mostly_own_format(p: dict) -> bool:
    share = p["sample"].get("own_format_share")
    return not p["converted"] if share is None else max(share.values()) >= 0.5


def _mark_peaks(profiles: list[dict]) -> None:
    """Peak = a player's best game card in a format, among cards built mostly from that format's
    own data when he has any (Kohli's T20 peak is a T20 year, not an ODI year converted), else
    among all his cards (Muralitharan barely played T20Is: his ODI years count)."""
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for p in profiles:
        if is_game_card(p):
            groups[(p["player_id"], p["format"])].append(p)
    for group in groups.values():
        pool = [p for p in group if _mostly_own_format(p)] or group
        max(pool, key=lambda p: p["ratings"]["overall"])["is_peak"] = True


LEGACY_YEARS = 5
LEGACY_PAD = 65.0  # an ordinary international year, used when a player has fewer than five


def _legacy_scores(profiles: list[dict], play: str) -> dict[str, float]:
    """Average overall of a player's best five years in a format, padding missing years.

    Rewards sustained excellence: one brilliant season is not an all-time career. A curated
    career record (legend) already averages a whole career, so it counts as five full years.
    """
    groups: dict[str, list[dict]] = defaultdict(list)
    for p in profiles:
        if p["format"] == play and is_game_card(p):
            groups[p["player_id"]].append(p)
    out = {}
    for person, group in groups.items():
        values = []
        for p in [p for p in group if _mostly_own_format(p)] or group:
            copies = LEGACY_YEARS if p["origin"] == "curated" else 1
            values += [p["ratings"]["overall"]] * copies
        best = sorted(values, reverse=True)[:LEGACY_YEARS]
        best += [LEGACY_PAD] * (LEGACY_YEARS - len(best))
        out[person] = sum(best) / LEGACY_YEARS
    return out


def _order_xi(xi: list[dict], pos: dict[str, float | None]) -> list[dict]:
    def key(p: dict) -> float:
        known = pos.get(p["id"])
        return known if known is not None else 12 + p["sim"]["batting_position"] / 100

    return sorted(xi, key=key)


def _preset_squads(specs: list[dict], collections: dict, by_id: dict) -> list[dict]:
    """Most-used XI per team in each year / World Cup collection, for both playing formats."""
    squads = []
    for spec in specs:
        coll = collections[spec["collection_id"]]
        for play in FORMATS:
            members = []
            for m in spec["members"]:
                pid = f"{play.lower()}:{coll['version_id']}:{m['person']}"
                if pid in by_id:
                    members.append((m, by_id[pid]))
            if len(members) < 11:
                continue
            members.sort(key=lambda mp: (-mp[0]["apps"], -mp[1]["ratings"]["overall"]))
            pos = {p["id"]: m["pos"] for m, p in members}
            xi = _order_xi([p for _, p in members[:11]], pos)
            keeper = next((p["id"] for p in xi if p["is_keeper"]), None)
            squads.append(
                {
                    "snapshot_id": coll["id"],
                    "team": spec["team"],
                    "format": play,
                    "xi": [p["id"] for p in xi],
                    "squad": [p["id"] for _, p in members],
                    "keeper": keeper,
                }
            )
    return squads


def _take(chosen: list[dict], cands: list[dict], n: int, key, cap: int = 11) -> None:
    """Add up to n of the best candidates (by key) to `chosen`, stopping at `cap` players."""
    for p in sorted(cands, key=key, reverse=True):
        if len([c for c in chosen if c in cands]) >= n or len(chosen) >= cap:
            return
        if p not in chosen:
            chosen.append(p)


LEGEND_POOL = 18


def _legend_pool(pool: list[dict], score) -> list[dict]:
    """The best LEGEND_POOL players of a country, with the same role mix for every country so
    that a legend roll is equally useful whoever gets it: 2 keepers, 6 frontline bowlers (at
    least 2 spin and 3 pace), 2 all-rounders, then the best of the rest."""
    chosen: list[dict] = []
    bowlers = [p for p in pool if p["sim"]["bowl_group"] == "frontline" and p["role"] != "All-rounder"]
    _take(chosen, [p for p in pool if p["is_keeper"] and p["sim"]["bat_group"] != "tail"], 2, score, LEGEND_POOL)
    _take(chosen, [p for p in bowlers if p["bowling_type"] == "spin"], 2, score, LEGEND_POOL)
    _take(chosen, [p for p in bowlers if p["bowling_type"] == "pace"], 3, score, LEGEND_POOL)
    _take(chosen, bowlers, 6, score, LEGEND_POOL)
    _take(chosen, [p for p in pool if p["role"] == "All-rounder"], 2, score, LEGEND_POOL)
    _take(chosen, pool, LEGEND_POOL, score, LEGEND_POOL)
    return chosen


def _all_time_xis(profiles: list[dict]) -> list[dict]:
    """Legend team per full-member country, per format: an 18-player pool of every player's
    peak card, and the best XI from it.

    Players are ranked by their legacy score (average of their best five years), which rewards
    sustained excellence over one lucky season. Legends have one career version, which is
    already an average over their whole career.
    """
    squads = []
    for play in FORMATS:
        legacy = _legacy_scores(profiles, play)

        def score(p: dict, skill: str = "overall", legacy: dict = legacy) -> tuple[float, float]:
            return legacy[p["player_id"]], p["ratings"][skill] or 0

        for team in sorted(REFERENCE_TEAMS):
            peaks = [p for p in profiles if p["format"] == play and p["team"] == team and p["is_peak"]]
            if len(peaks) < 15:
                continue
            pool = _legend_pool(peaks, score)
            chosen: list[dict] = []
            bowlers = [p for p in pool if p["sim"]["bowl_group"] == "frontline"]
            _take(
                chosen,
                [p for p in pool if p["is_keeper"] and p["sim"]["bat_group"] != "tail"],
                1,
                lambda p: score(p, "batting"),
            )
            _take(chosen, [p for p in bowlers if p["bowling_type"] == "spin"], 1, lambda p: score(p, "bowling"))
            _take(chosen, [p for p in bowlers if p["bowling_type"] == "pace"], 2, lambda p: score(p, "bowling"))
            _take(chosen, [p for p in bowlers if p["role"] == "Bowler"], 4, lambda p: score(p, "bowling"))
            _take(chosen, [p for p in pool if p["role"] == "All-rounder"], 1, score)
            # A side needs five frontline bowling options to get through its overs.
            _take(chosen, bowlers, 5, lambda p: score(p, "bowling"))
            _take(
                chosen,
                [p for p in pool if p["role"] in ("Batter", "WK-Batter", "All-rounder")],
                11,
                lambda p: score(p, "batting"),
            )
            _take(chosen, pool, 11, score)
            xi = _order_xi(chosen[:11], {})
            keeper = next((p["id"] for p in xi if p["is_keeper"]), None)
            ranked = sorted(pool, key=lambda p: (-legacy[p["player_id"]], -p["ratings"]["overall"]))
            squads.append(
                {
                    "snapshot_id": "all-time",
                    "team": team,
                    "format": play,
                    "xi": [p["id"] for p in xi],
                    "squad": [p["id"] for p in ranked],
                    "keeper": keeper,
                }
            )
    return squads


def _team_years(profiles: list[dict]) -> tuple[list[dict], list[dict]]:
    """A collection per calendar year and a squad per team-year and playing format: the whole
    pool, plus the XI an AI drafter would build from it. Team-years under eleven players are left
    out (too small to be worth a dice roll)."""
    pools: dict[tuple[int, str, str], list[dict]] = defaultdict(list)
    for p in profiles:
        if p["snapshot_id"].startswith("year-"):
            pools[(int(p["snapshot_id"][5:]), p["team"], p["format"])].append(p)
    squads: list[dict] = []
    for (year, team, play), pool in sorted(pools.items()):
        if len(pool) < 11:
            continue
        xi = best_xi(pool)
        keeper = arrange(xi)[1]
        squads.append(
            {
                "snapshot_id": f"year-{year}",
                "team": team,
                "tier": "full" if team in REFERENCE_TEAMS else "associate",
                "format": play,
                "xi": [p["id"] for p in xi],
                "squad": [p["id"] for p in sorted(pool, key=lambda p: -p["ratings"]["overall"])],
                "keeper": keeper["id"] if keeper else None,
            }
        )
    collections = [
        {
            "id": f"year-{year}",
            "kind": "team_year",
            "source_format": None,
            "name": str(year),
            "year": year,
            "version_id": f"year-{year}",
            "teams": sorted({s["team"] for s in squads if s["snapshot_id"] == f"year-{year}"}),
        }
        for year in sorted({y for y, _, _ in pools}, reverse=True)
    ]
    return [c for c in collections if c["teams"]], squads


LITE_COLLECTIONS = ("team_year", "all_time", "legends")


def lite_bundle(body: dict) -> dict:
    """The bundle the free "lite" deployment loads: only the game cards (team-years and legend records) and their
    squads, about a third of the memory. Cards are identical to the full bundle's, so matches are too; what is left
    out serves only the Engine Lab (per-format versions, World Cup and per-format year collections, calibration)."""
    profiles = [p for p in body["profiles"] if is_game_card(p)]
    ids = {p["id"] for p in profiles}
    return {
        **body,
        "lite": True,
        "bundle_version": f"{body['bundle_version']}-lite",
        "profiles": profiles,
        "squads": [s for s in body["squads"] if all(pid in ids for pid in s["squad"])],
        "snapshots": [c for c in body["snapshots"] if c["kind"] in LITE_COLLECTIONS],
    }


def build_bundle(session: Session, bundle_path: Path, curation_dir: Path) -> dict:
    settings = get_settings()
    bowler_types = infer_bowler_types(session, curation_dir)
    keepers = _keeper_counts(session)
    names = _player_names(session)
    aliases = _aliases(settings.raw_data_dir)
    native = {fmt: build_format(session, fmt, bowler_types, keepers) for fmt in FORMATS}
    tables = {fmt: native[fmt]["tables"] for fmt in FORMATS}
    versions = {fmt: native[fmt]["versions"] for fmt in FORMATS}

    # Rating scales from regular full-member players in each format's own data.
    scales = {}
    for fmt in FORMATS:
        bat_ref, bowl_ref = [], []
        for v in versions[fmt]:
            if v["tier"] != "full":
                continue
            skill = projections(v["r_bat"], v["r_bowl"], v["wide"], v["noball"], tables[fmt])
            if v["bat_group"] != "tail" and v["sample"]["bat_quality"] != "low":
                bat_ref.append(skill)
            if v["bowl_group"] == "frontline" and v["sample"]["bowl_quality"] != "low":
                bowl_ref.append(skill)
        scales[fmt] = RatingScale(fmt, bat_ref, bowl_ref)
        tables[fmt]["rating_scale"] = scales[fmt].to_dict()

    person_by_name: dict[str, list[str]] = defaultdict(list)  # scorecard names are not unique
    for pid, n in names.items():
        person_by_name[n].append(pid)
    legends, legend_report = build_legends(curation_dir, tables, versions, person_by_name)
    stats = {fmt: population_stats(versions[fmt]) for fmt in FORMATS}
    for fmt in FORMATS:
        tables[fmt]["conversion_stats"] = {side: {"mean": _r(m), "sd": _r(s)} for side, (m, s) in stats[fmt].items()}

    profiles: list[dict] = []
    for play in FORMATS:
        playable = versions[play] + [lg for lg in legends if lg["source_format"] == play]
        converted = []
        for other in FORMATS:
            if other != play:
                converted += [convert(v, play, stats[other], stats[play]) for v in versions[other]]
                converted += [
                    convert(lg, play, stats[other], stats[play]) for lg in legends if lg["source_format"] == other
                ]
        team_years = build_team_years(versions[play], [v for v in converted if v["origin"] == "cricsheet"])
        playable += converted + team_years
        profiles += [_profile(v, play, tables[play], scales[play], names, aliases) for v in playable]
    adjustments = _apply_rating_adjustments(profiles, curation_dir)
    _mark_peaks(profiles)
    by_id = {p["id"]: p for p in profiles}

    collections = {c["id"]: c for fmt in FORMATS for c in native[fmt]["collections"]}
    specs = [s for fmt in FORMATS for s in native[fmt]["squad_specs"]]
    year_collections, year_squads = _team_years(profiles)
    collections |= {c["id"]: c for c in year_collections}
    squads = year_squads + _preset_squads(specs, collections, by_id) + _all_time_xis(profiles)
    legend_teams = sorted({lg["team"] for lg in legends if lg["version_id"].startswith("legend-")})
    extra = [
        {
            "id": "all-time",
            "kind": "all_time",
            "source_format": None,
            "name": "Legend teams (all-time)",
            "year": None,
            "version_id": None,
            "teams": sorted({s["team"] for s in squads if s["snapshot_id"] == "all-time"}),
        },
        {
            "id": "legends",
            "kind": "legends",
            "source_format": "ODI",
            "name": "Legends (career records)",
            "year": None,
            "version_id": "legend-career",
            "teams": legend_teams,
        },
    ]

    sources = []
    for key in ("t20i_male", "odi_male", "people", "names"):
        entry = latest_download(settings.raw_data_dir, key)
        if entry:
            sources.append({k: entry.get(k) for k in ("dataset", "url", "sha256", "last_modified", "downloaded_at")})
    body = {
        "engine_compat": ENGINE_VERSION,
        "profile_method": PROFILE_METHOD,
        "generated_at": datetime.now(UTC).isoformat(),
        "attribution": "Ball-by-ball data from Cricsheet (https://cricsheet.org), ODC-BY 1.0. "
        "Cricsheet withholds matches involving Afghanistan men, so those players are absent. "
        "Players before 2003 come from curated career records (data/curation/classic_players.csv): "
        "career ODI figures and World Cup squads from Wikipedia (CC BY-SA 4.0).",
        "sources": sources,
        "formats": tables,
        "snapshots": list(collections.values()) + extra,
        "profiles": profiles,
        "squads": squads,
        "curation": {
            "bowling_type_overrides": sum(1 for t in bowler_types.values() if t["source"] == "curated"),
            "rating_adjustments": adjustments,
            "legends": legend_report,
        },
    }
    # allow_nan=False: a NaN or infinity anywhere fails the build instead of shipping a broken card.
    payload = json.dumps(body, separators=(",", ":"), sort_keys=True, default=float, allow_nan=False).encode()
    version = f"{datetime.now(UTC):%Y%m%d}-{hashlib.sha256(payload).hexdigest()[:8]}"
    body["bundle_version"] = version
    bundle_path.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(bundle_path, "wt", encoding="utf-8") as fh:
        json.dump(body, fh, separators=(",", ":"), default=float)
    lite_path = bundle_path.with_name(bundle_path.name.replace(".json.gz", "_lite.json.gz"))
    lite = lite_bundle(body)
    with gzip.open(lite_path, "wt", encoding="utf-8") as fh:
        json.dump(lite, fh, separators=(",", ":"), default=float)
    return {
        "bundle_version": version,
        "path": str(bundle_path),
        "bytes": bundle_path.stat().st_size,
        "lite_path": str(lite_path),
        "lite_bytes": lite_path.stat().st_size,
        "lite_profiles": len(lite["profiles"]),
        "collections": len(body["snapshots"]),
        "profiles": len(profiles),
        "native_versions": {fmt: len(versions[fmt]) for fmt in FORMATS},
        "legends": legend_report["legends"],
        "classic_cards": legend_report["classic_cards"],
        "legends_linked": len(legend_report["linked_to_cricsheet"]),
        "legends_unlinked_names": legend_report["unlinked_names"],
        "squads": len(squads),
        "rating_adjustments": adjustments,
    }
