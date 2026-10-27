"""Resolve the game's historical draft cards to playable engine profiles.

The game deliberately keeps its old, short card IDs. This boundary maps those
cards onto engine profiles without making either service own the other's IDs.
"""

import copy
import re
from collections import defaultdict

from out_engine.catalog import Catalog

_NON_ALNUM = re.compile(r"[^a-z0-9]+")
_YEAR = re.compile(r"(?:19|20)\d{2}")


def _name(value: str) -> str:
    return _NON_ALNUM.sub("", value.lower())


def _year(profile: dict) -> int | None:
    found = _YEAR.search(profile.get("snapshot_id", ""))
    return int(found.group()) if found else None


class ExternalProfileResolver:
    """Resolve external cards by identity, with a transparent template fallback."""

    def __init__(self, catalog: Catalog):
        self.catalog = catalog
        self.by_name: dict[str, list[dict]] = defaultdict(list)
        self.by_slot: dict[tuple[str, str], list[dict]] = defaultdict(list)
        for profile in catalog.profiles.values():
            for value in [profile["name"], profile.get("full_name"), *profile.get("aliases", [])]:
                if value:
                    self.by_name[_name(value)].append(profile)
            self.by_slot[(profile["format"], profile["draft_slot"])].append(profile)

    @staticmethod
    def _distance(profile: dict, card, year: int, *, prefer_team: bool) -> tuple:
        profile_year = _year(profile)
        return (
            0 if profile["draft_slot"] == card.role else 1,
            0 if prefer_team and profile["team"].lower() == card.team.lower() else 1,
            abs((profile_year or year) - year),
            abs(profile["ratings"]["overall"] - card.rating),
            profile["id"],
        )

    def resolve(self, card, format_name: str) -> tuple[dict, dict]:
        # OUT Cricket's person_id is usually a normalized full name, while its
        # visible card may be abbreviated ("S Tendulkar"). Try both forms.
        names = [*self.by_name.get(_name(card.name), []), *self.by_name.get(_name(card.person_id), [])]
        candidates = list({p["id"]: p for p in names if p["format"] == format_name}.values())
        source = "engine_nearest"
        if candidates:
            reference = min(candidates, key=lambda p: self._distance(p, card, card.year, prefer_team=True))
            if _year(reference) == card.year and reference["team"].lower() == card.team.lower():
                source = "engine_exact"
        else:
            templates = self.by_slot.get((format_name, card.role), [])
            if not templates:
                raise ValueError(f"no {format_name} engine templates for role {card.role}")
            reference = min(templates, key=lambda p: self._distance(p, card, card.year, prefer_team=False))
            source = "rating_fallback"

        profile = copy.deepcopy(reference)
        profile_id = f"external:{format_name.lower()}:{card.id}"
        profile.update(
            id=profile_id,
            player_id=f"external:{card.person_id}",
            name=card.name,
            full_name=card.name,
            aliases=[],
            team=card.team,
            snapshot_id=f"external-{card.year}",
            version_label=f"{card.team} {card.year}",
            origin="external",
            is_peak=False,
        )
        profile["ratings"] = {**profile["ratings"], "overall": card.rating}
        return profile, {
            "external_id": card.id,
            "person_id": card.person_id,
            "profile_id": profile_id,
            "reference_profile_id": reference["id"],
            "source": source,
        }

    def resolve_match(self, match, format_name: str) -> tuple[dict[str, dict], list[dict]]:
        profiles: dict[str, dict] = {}
        mappings: list[dict] = []
        for side in (match.team_a, match.team_b):
            for card in side.players:
                profile, mapping = self.resolve(card, format_name)
                profiles[profile["id"]] = profile
                mappings.append(mapping)
        return profiles, mappings
