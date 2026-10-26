"""In-memory catalog of the profile bundle: collections, player profiles and preset squads.

Loaded once at startup. The simulator receives profile dicts from here, so the delivery loop
never touches a database or the network.

Vocabulary
  profile     one playable player version in one format, e.g. "Virat Kohli, T20Is 2019, playing T20"
  player_id   the person: every version of Virat Kohli shares it. A room should let a person
              appear in only one team, whichever version was picked.
  collection  a way to browse versions: a year ("T20Is 2019"), a World Cup, Legends, All-time XIs
  team-year   what the game's dice lands on: a team in a year ("India 2018", format-free) or a
              big-8 legend team ("India Legends"). Its pool is the players a user drafts one from.
"""

import gzip
import re
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

import orjson

from out_engine.draft import draft_slot

_WORD = re.compile(r"[\s\-'.]+")
KIND_ORDER = {"team_year": 0, "all_time": 1, "legends": 2, "world_cup": 3, "year": 4}
# Legend rolls only land on the eight traditional powers, so every legend team is a strong one.
LEGEND_TEAMS = frozenset(
    {"Australia", "England", "India", "New Zealand", "Pakistan", "South Africa", "Sri Lanka", "West Indies"}
)


GAME_PREFIXES = ("year-", "legend-")  # team-year cards and curated legend records


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _names(p: dict) -> list[str]:
    return [n for n in [p["name"], p.get("full_name"), *p.get("aliases", [])] if n]


def _split_name(name: str) -> tuple[list[str], list[str]]:
    words = [w for w in _WORD.split(name) if w]
    return words, [w.lower() for w in words]


def _name_matches(tokens: list[str], words: list[str], lower: list[str]) -> bool:
    """Every query word must match the start of a name word, or (for full first names) an
    initial in an initials word ("virat" matches "V" in "V Kohli"); at least one must be a real
    word match so that "v" alone does not match every initial."""
    word_hit = False
    for t in tokens:
        if any(w.startswith(t) for w in lower):
            word_hit = True
            continue
        if len(t) >= 2 and any(w.isupper() and len(w) <= 4 and t[0].upper() in w for w in words):
            continue
        return False
    return word_hit


class Catalog:
    def __init__(self, bundle: dict):
        self.bundle = bundle
        self.version: str = bundle["bundle_version"]
        self.lite: bool = bundle.get("lite", False)  # game cards only (see pipeline/bundle.lite_bundle)
        self.formats: dict = bundle["formats"]
        self.snapshots: list[dict] = bundle["snapshots"]
        self.snapshots_by_id = {s["id"]: s for s in self.snapshots}
        self.profiles: dict[str, dict] = {p["id"]: p for p in bundle["profiles"]}
        for p in self.profiles.values():  # game-facing labels, derived here so old bundles get them too
            p["draft_slot"] = draft_slot(p)
            p["batting_position"] = round(p["sim"]["batting_position"], 1)
        # Name search index: every card's names split into words once, not on every search.
        self._search_names = {pid: [_split_name(n) for n in _names(p)] for pid, p in self.profiles.items()}
        self.squads: list[dict] = bundle["squads"]
        self.versions_of: dict[str, list[str]] = defaultdict(list)
        for p in self.profiles.values():
            self.versions_of[p["player_id"]].append(p["id"])
        self._members: dict[tuple[str, str], set[str]] = defaultdict(set)
        for s in self.squads:
            self._members[(s["snapshot_id"], s["format"])].update(s["squad"])
        for p in self.profiles.values():
            self._members[(p["snapshot_id"], p["format"])].add(p["id"])
            if p["origin"] == "curated" and p["snapshot_id"].startswith("legend-"):
                self._members[("legends", p["format"])].add(p["id"])
        self.team_years: dict[str, dict] = {}
        ty: dict
        for s in self.squads:
            if s["snapshot_id"].startswith("year-"):
                year = int(s["snapshot_id"][5:])
                ty = {"id": f"{slug(s['team'])}-{year}", "label": f"{s['team']} {year}", "kind": "year", "year": year}
            elif s["snapshot_id"] == "all-time" and s["team"] in LEGEND_TEAMS:
                ty = {
                    "id": f"{slug(s['team'])}-legends",
                    "label": f"{s['team']} Legends",
                    "kind": "legends",
                    "year": None,
                }
            else:
                continue
            entry = self.team_years.setdefault(
                ty["id"], {**ty, "team": s["team"], "tier": s.get("tier", "full"), "squads": {}}
            )
            entry["squads"][s["format"]] = s

    @classmethod
    def from_path(cls, path: Path) -> "Catalog":
        opener = gzip.open if path.suffix == ".gz" else open
        with opener(path, "rb") as fh:
            return cls(orjson.loads(fh.read()))  # orjson: ~2x faster start-up than json

    def collections(self, format: str | None = None) -> list[dict]:
        """All collections, playable in either format; native ones first for the given format."""
        out = []
        for c in self.snapshots:
            native = format is None or c.get("source_format") in (None, format)
            out.append({**c, "native": native})
        return sorted(out, key=lambda c: (KIND_ORDER[c["kind"]], not c["native"], -(c.get("year") or 0)))

    def search(
        self,
        *,
        format: str | None = None,
        snapshot_id: str | None = None,
        team: str | None = None,
        role: str | None = None,
        q: str | None = None,
        sort: str = "overall",
        limit: int = 50,
        offset: int = 0,
        peak_only: bool = False,
        origin: str | None = None,
        exclude_players: frozenset[str] = frozenset(),
        game_cards: bool = False,
    ) -> tuple[int, list[dict]]:
        items: list[dict] = list(self.profiles.values())
        if format:
            items = [p for p in items if p["format"] == format]
        if snapshot_id:
            members = set().union(*(self._members.get((snapshot_id, f), set()) for f in ("T20", "ODI")))
            items = [p for p in items if p["id"] in members]
        if team:
            items = [p for p in items if p["team"].lower() == team.lower()]
        if role:
            items = [p for p in items if p["role"].lower() == role.lower()]
        if peak_only:
            items = [p for p in items if p["is_peak"]]
        if origin:
            items = [p for p in items if p["origin"] == origin]
        if exclude_players:
            items = [p for p in items if p["player_id"] not in exclude_players]
        if game_cards:
            items = [p for p in items if p["snapshot_id"].startswith(GAME_PREFIXES)]
        if q:
            tokens = [t for t in _WORD.split(q.lower().strip()) if t]
            items = [p for p in items if any(_name_matches(tokens, *n) for n in self._search_names[p["id"]])]
        key = {
            "overall": lambda p: -p["ratings"]["overall"],
            "batting": lambda p: -p["ratings"]["batting"],
            "bowling": lambda p: -(p["ratings"]["bowling"] or 0),
            "name": lambda p: p["name"],
            "year": lambda p: p["snapshot_id"],
        }[sort]
        items = sorted(items, key=key)
        return len(items), items[offset : offset + limit]

    def squad(self, snapshot_id: str, team: str, format: str = "T20") -> dict | None:
        for s in self.squads:
            if s["snapshot_id"] == snapshot_id and s["format"] == format and s["team"].lower() == team.lower():
                return s
        return None


@lru_cache
def load_catalog(path: str) -> Catalog:
    return Catalog.from_path(Path(path))
