"""Sanity checks on the committed profile bundle (structure, ranges, provenance)."""

from out_engine.sim.outcomes import N_OUTCOMES


def test_bundle_structure(catalog):
    b = catalog.bundle
    assert b["attribution"].startswith("Ball-by-ball data from Cricsheet")
    assert {s["dataset"] for s in b["sources"]} >= {"t20i_male", "odi_male", "people"}
    for fmt, tables in catalog.formats.items():
        rules = tables["rules"]
        assert len(tables["base"]["legal"]) == rules["overs"]
        for row in tables["base"]["legal"]:
            assert len(row) == N_OUTCOMES and abs(sum(row) - 1) < 1e-3
        assert len(tables["settle"]) == len(rules["settle_bands"])
        assert tables["wicket_value"] > 0, fmt


def test_profiles_are_consistent(catalog):
    for p in catalog.profiles.values():
        assert p["id"] == f"{p['format'].lower()}:{p['snapshot_id']}:{p['player_id']}"
        assert 25 <= p["ratings"]["overall"] <= 99
        assert p["ratings"]["bowling"] is None or 25 <= p["ratings"]["bowling"] <= 99
        assert len(p["sim"]["bat"]) == len(p["sim"]["bowl"]) == N_OUTCOMES
        if p["origin"] == "cricsheet":
            assert p["snapshot_id"] in catalog.snapshots_by_id
        if "window_end" in p["provenance"]:
            assert p["provenance"]["window_end"] == catalog.snapshots_by_id[p["snapshot_id"]]["end"]
    for sq in catalog.squads:
        assert len(sq["xi"]) == 11
        assert all(pid in catalog.profiles for pid in sq["squad"])
        assert all(catalog.profiles[pid]["format"] == sq["format"] for pid in sq["xi"])


def test_every_version_is_playable_in_both_formats(catalog):
    ids = set(catalog.profiles)
    for p in catalog.profiles.values():
        other = "odi" if p["format"] == "T20" else "t20"
        assert f"{other}:{p['snapshot_id']}:{p['player_id']}" in ids
    peaks = {(p["player_id"], p["format"]) for p in catalog.profiles.values() if p["is_peak"]}
    assert len(peaks) == len({(p["player_id"], p["format"]) for p in catalog.profiles.values()})


def test_all_time_xis_are_valid(catalog):
    xis = [s for s in catalog.squads if s["snapshot_id"] == "all-time"]
    assert {s["team"] for s in xis} >= {"India", "Australia", "West Indies", "Pakistan"}
    for s in xis:
        people = {catalog.profiles[pid]["player_id"] for pid in s["xi"]}
        assert len(people) == 11 and s["keeper"] in s["xi"]
        bowlers = [pid for pid in s["xi"] if catalog.profiles[pid]["sim"]["bowl_group"] == "frontline"]
        assert len(bowlers) >= 5


def test_ratings_reflect_form_and_quality(catalog):
    native = [p for p in catalog.profiles.values() if not p["converted"]]
    by = {(p["name"], p["snapshot_id"]): p["ratings"]["overall"] for p in native}
    # Vision §3.6: Kohli in 2016 should rate above Kohli in 2022.
    assert by[("V Kohli", "t20-2016")] > by[("V Kohli", "t20-2022")]

    def peak(name, fmt):
        return max(
            p["ratings"]["overall"]
            for p in catalog.profiles.values()
            if p["format"] == fmt and name in (p["name"], p.get("full_name")) and p["is_peak"]
        )

    # Fans' ordering: the great ODI batters above Shahid Afridi.
    for great in ("V Kohli", "RG Sharma", "SR Tendulkar"):
        assert peak(great, "ODI") > peak("Shahid Afridi", "ODI"), great
    # Legends play T20 at their calibre even without T20 data.
    assert peak("Viv Richards", "T20") >= 94

    def team_avg(snapshot, team):
        sq = catalog.squad(snapshot, team, "T20")
        return sum(catalog.profiles[pid]["ratings"]["overall"] for pid in sq["xi"]) / 11

    # Full members should out-rate associates on average.
    assert team_avg("t20wc-2024", "India") > team_avg("t20wc-2024", "Uganda") + 5


def _card(catalog, fmt, snapshot, name):
    _, items = catalog.search(format=fmt, snapshot_id=snapshot, q=name)
    return next(p for p in items if p["snapshot_id"] == snapshot)


def test_team_year_cards_lean_on_the_rooms_format(catalog):
    # Plenty of T20 data that year: the T20 card is the T20 version, untouched by weaker ODIs.
    sky = _card(catalog, "T20", "year-2023", "Suryakumar Yadav")
    assert sky["sample"]["own_format_share"]["bat"] == 1.0
    assert sky["ratings"]["overall"] == _card(catalog, "T20", "t20-2023", "Suryakumar Yadav")["ratings"]["overall"]
    # Few T20s that year: the card leans on his ODIs instead of a near-average T20 estimate.
    hussey = _card(catalog, "T20", "year-2007", "Michael Hussey")
    assert hussey["sample"]["own_format_share"]["bat"] < 0.5
    assert hussey["ratings"]["overall"] > _card(catalog, "T20", "t20-2007", "Michael Hussey")["ratings"]["overall"]
    # No T20s at all that year: converted from the ODIs.
    assert _card(catalog, "T20", "year-2004", "Andrew Flintoff")["converted"]


def test_team_years_and_legend_teams(catalog):
    kinds = {t["kind"] for t in catalog.team_years.values()}
    assert kinds == {"year", "legends"}
    legends = [t for t in catalog.team_years.values() if t["kind"] == "legends"]
    assert {t["team"] for t in legends} == {
        "Australia",
        "England",
        "India",
        "New Zealand",
        "Pakistan",
        "South Africa",
        "Sri Lanka",
        "West Indies",
    }
    for t in legends:
        for fmt, squad in t["squads"].items():
            pool = [catalog.profiles[pid] for pid in squad["squad"]]
            assert len(pool) == 18 and len({p["player_id"] for p in pool}) == 18, (t["id"], fmt)
            assert sum(p["is_keeper"] for p in pool) >= 2
            assert sum(p["sim"]["bowl_group"] == "frontline" for p in pool) >= 6
    india = set(catalog.team_years["india-2012"]["squads"]["T20"]["squad"])
    for name in ("ms dhoni", "virat kohli", "sachin tendulkar"):  # both formats' players
        assert _card(catalog, "T20", "year-2012", name)["id"] in india
