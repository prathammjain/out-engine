import pytest
from fastapi.testclient import TestClient

import out_engine.lab.models  # noqa: F401
from out_engine.api.app import create_app
from out_engine.db import Base, create_db_engine, normalize_db_url
from out_engine.settings import Settings, get_settings


@pytest.fixture
def client(catalog, tmp_path):
    url = f"sqlite:///{tmp_path / 'lab.db'}"
    Base.metadata.create_all(create_db_engine(url))
    settings = Settings(database_url=url, dashboard_dist=tmp_path / "none", max_batch_matches=50)
    return TestClient(create_app(settings, catalog))


def _xi(client, snapshot="t20wc-2024", team="India"):
    squads = client.get(f"/v1/snapshots/{snapshot}/squads").json()
    return next(s for s in squads if s["team"] == team)


def test_health_and_meta(client):
    assert client.get("/health").json()["status"] == "ok"
    meta = client.get("/v1/meta").json()
    assert {"engine_version", "bundle_version", "params", "pitches"} <= set(meta)
    assert any(p["name"] == "batting_skill_weight" and p["max"] == 2 for p in meta["params"])


def test_catalog_endpoints(client):
    snaps = client.get("/v1/snapshots", params={"format": "T20"}).json()
    kinds = {s["kind"] for s in snaps}
    assert {"year", "world_cup", "legends", "all_time"} <= kinds
    assert any(s["id"] == "t20-2017" for s in snaps)  # not a World Cup year
    res = client.get("/v1/players", params={"q": "virat kohli", "format": "T20", "limit": 100}).json()
    kohli = {p["snapshot_id"]: p for p in res["items"] if not p["converted"]}
    assert kohli["t20-2016"]["ratings"]["overall"] > kohli["t20-2022"]["ratings"]["overall"]
    assert all(p["player_id"] == kohli["t20-2016"]["player_id"] for p in res["items"])
    full = client.get(f"/v1/players/{kohli['t20-2016']['id']}").json()
    assert {"observed", "skill", "sim", "provenance", "other_versions"} <= set(full)
    assert {v["format"] for v in full["other_versions"]} == {"T20", "ODI"}
    assert client.get("/v1/players/nope").status_code == 404


def test_search_by_full_name_initials_and_legends(client):
    for q, expected in (
        ("virat kohli", "V Kohli"),
        ("ab de villiers", "AB de Villiers"),
        ("mahendra singh dhoni", "MS Dhoni"),
        ("viv richards", "IVA Richards"),
    ):
        items = client.get("/v1/players", params={"q": q, "format": "T20"}).json()["items"]
        assert items and all(p["name"] == expected for p in items), (q, [p["name"] for p in items][:5])


def test_exclude_players_hides_every_version(client):
    first = client.get("/v1/players", params={"q": "kohli", "format": "T20"}).json()["items"][0]
    rest = client.get("/v1/players", params={"q": "virat kohli", "exclude_players": first["player_id"]}).json()
    assert rest["total"] == 0


def test_simulate_returns_renderable_match(client):
    a, b = _xi(client), _xi(client, team="Australia")
    body = {
        "match": {"team_a": {"players": [p["id"] for p in a["xi"]]}, "team_b": {"players": [p["id"] for p in b["xi"]]}},
        "seed": 42,
    }
    r = client.post("/v1/matches/simulate", json=body)
    assert r.status_code == 200
    m = r.json()
    assert m["seed"] == 42 and len(m["innings"]) == 2 and m["result"]["text"]
    assert m["innings"][0]["deliveries"][0]["commentary"]
    assert client.post("/v1/matches/simulate", json=body).json() == m  # reproducible


def test_external_cards_simulate_without_super_overs(client):
    def player(index, side, role, name=None, year=2024):
        return {
            "id": f"{side}-{index}",
            "person_id": f"person-{side}-{index}",
            "name": name or f"Unknown {side} {index}",
            "role": role,
            "rating": 70 + index,
            "team": "India" if side == "a" else "Australia",
            "year": year,
        }

    roles = ["OP", "OP", "BAT", "BAT", "BAT", "AR", "WK", "PACE", "PACE", "SPIN", "SPIN"]
    team_a = [player(i, "a", role) for i, role in enumerate(roles)]
    team_b = [player(i, "b", role) for i, role in enumerate(roles)]
    team_a[0].update(name="RG Sharma", person_id="rohit-sharma", year=2099)
    body = {
        "match": {
            "competition": "ipl",
            "team_a": {"name": "A", "players": team_a},
            "team_b": {"name": "B", "players": team_b},
        },
        "seed": 8,
    }
    response = client.post("/v1/matches/simulate-external", json=body)
    assert response.status_code == 200, response.text
    match = response.json()
    assert match["format"] == "T20" and match["super_overs"] == []
    assert len(match["profile_mappings"]) == 22
    assert {m["source"] for m in match["profile_mappings"]} >= {"engine_nearest", "rating_fallback"}
    assert all(p["profile_id"].startswith("external:t20:") for t in match["teams"] for p in t["players"])
    assert client.post("/v1/matches/simulate-external", json={**body, "super_over": True}).status_code == 422
    forbidden_match = {**body, "match": {**body["match"], "super_over": True}}
    assert client.post("/v1/matches/simulate-external", json=forbidden_match).status_code == 422


def test_external_cards_reject_duplicate_people(client):
    roles = ["OP", "OP", "BAT", "BAT", "BAT", "AR", "WK", "PACE", "PACE", "SPIN", "SPIN"]
    players = [
        {"id": f"a-{i}", "person_id": f"p-{i}", "name": f"P {i}", "role": role, "rating": 80, "team": "A", "year": 2020}
        for i, role in enumerate(roles)
    ]
    other = [{**p, "id": f"b-{i}", "team": "B", "person_id": f"q-{i}"} for i, p in enumerate(players)]
    other[0]["person_id"] = players[0]["person_id"]
    body = {
        "match": {
            "competition": "odi",
            "team_a": {"name": "A", "players": players},
            "team_b": {"name": "B", "players": other},
        }
    }
    response = client.post("/v1/matches/simulate-external", json=body)
    assert response.status_code == 422 and response.json()["error"]["code"] == "invalid_match"


def test_simulate_validation_errors_are_structured(client):
    a = _xi(client)
    bad = {"match": {"team_a": {"players": [p["id"] for p in a["xi"]][:10]}, "team_b": {"players": ["x"] * 11}}}
    r = client.post("/v1/matches/simulate", json=bad)
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "invalid_match"
    assert {i["field"] for i in err["issues"]} >= {"team_a.players", "team_b.players[0]"}
    r = client.post("/v1/matches/simulate", json={"match": {"team_a": {}}, "params": {"wicket_scale": 9}})
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_request"


def test_batch_and_limits(client):
    a, b = _xi(client), _xi(client, team="England")
    match = {"team_a": {"players": [p["id"] for p in a["xi"]]}, "team_b": {"players": [p["id"] for p in b["xi"]]}}
    r = client.post("/v1/matches/batch", json={"match": match, "n": 20, "seed": 1})
    assert r.status_code == 200 and r.json()["matches"] == 20
    assert (
        client.post("/v1/matches/batch", json={"match": match, "n": 51}).json()["error"]["code"] == "too_many_matches"
    )


def test_calibration(client):
    r = client.post("/v1/calibration", json={"format": "T20", "n": 30, "seed": 3})
    assert r.status_code == 200
    rows = {row["metric"] for row in r.json()["rows"]}
    assert "first_innings_runs_mean" in rows


def test_lab_notes_and_experiments(client):
    exp = client.post(
        "/v1/lab/experiments",
        json={
            "title": "India v Eng baseline",
            "kind": "batch",
            "request": {"n": 20},
            "params": {},
            "summary": {"win": 0.6},
            "tags": ["baseline"],
        },
    ).json()
    assert exp["engine_version"] and exp["bundle_version"]
    note = client.post(
        "/v1/lab/notes",
        json={"title": "Chasers too strong", "kind": "challenge", "experiment_id": exp["id"], "tags": ["calibration"]},
    ).json()
    assert note["status"] == "open"
    patched = client.patch(f"/v1/lab/notes/{note['id']}", json={"status": "resolved"}).json()
    assert patched["status"] == "resolved"
    assert [n["id"] for n in client.get("/v1/lab/notes", params={"tag": "calibration"}).json()] == [note["id"]]
    assert client.get("/v1/lab/notes", params={"kind": "idea"}).json() == []
    assert client.get("/v1/lab/experiments", params={"tag": "baseline"}).json()[0]["id"] == exp["id"]
    assert client.delete(f"/v1/lab/notes/{note['id']}").status_code == 204


def test_lab_token(catalog, tmp_path):
    url = f"sqlite:///{tmp_path / 'lab.db'}"
    Base.metadata.create_all(create_db_engine(url))
    app = create_app(Settings(database_url=url, lab_token="s3cret", dashboard_dist=tmp_path), catalog)
    c = TestClient(app)
    assert c.get("/v1/lab/notes").status_code == 401
    assert c.get("/v1/lab/notes", headers={"Authorization": "Bearer s3cret"}).status_code == 200
    assert c.get("/v1/meta").json()["lab_auth_required"] is True


def test_api_key_guards_every_engine_route(catalog, tmp_path):
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'lab.db'}", api_key="k3y", lab_token="lab", dashboard_dist=tmp_path
    )
    c = TestClient(create_app(settings, catalog))
    assert c.get("/health").status_code == 200  # load balancers need no key
    for path in ("/v1/meta", "/v1/players?q=kohli", "/v1/team-years"):
        assert c.get(path).status_code == 401
        assert c.get(path, headers={"Authorization": "Bearer wrong"}).status_code == 401
        assert c.get(path, headers={"Authorization": "Bearer k3y"}).status_code == 200
        assert c.get(path, headers={"Authorization": "Bearer lab"}).status_code == 200  # founders' lab token
    assert c.post("/v1/draft/arrange", json={"players": []}).status_code == 401
    assert c.get("/v1/lab/notes", headers={"Authorization": "Bearer k3y"}).status_code == 401  # game key: no lab


def test_lab_stays_closed_when_only_the_api_key_is_set(catalog, tmp_path):
    url = f"sqlite:///{tmp_path / 'lab.db'}"
    Base.metadata.create_all(create_db_engine(url))
    c = TestClient(create_app(Settings(database_url=url, api_key="k3y", dashboard_dist=tmp_path), catalog))
    assert c.get("/v1/lab/notes").status_code == 401
    assert c.get("/v1/lab/notes", headers={"Authorization": "Bearer k3y"}).status_code == 200


def test_hosted_postgres_urls_get_the_psycopg_driver():
    assert normalize_db_url("postgres://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
    assert normalize_db_url("postgresql://u:p@h/db") == "postgresql+psycopg://u:p@h/db"
    assert normalize_db_url("sqlite:///x.db") == "sqlite:///x.db"


def test_team_years_for_the_dice(client):
    all_t20 = client.get("/v1/team-years", params={"format": "T20"}).json()
    assert any(t["id"] == "india-2012" and t["label"] == "India 2012" for t in all_t20)
    legends = client.get("/v1/team-years", params={"kind": "legends"}).json()
    assert len(legends) == 8 and all(t["year"] is None for t in legends)
    india_years = client.get("/v1/team-years", params={"team": "India", "kind": "year"}).json()
    assert len(india_years) > 15 and {t["team"] for t in india_years} == {"India"}

    pool = client.get("/v1/team-years/india-2012", params={"format": "ODI"}).json()
    assert pool["format"] == "ODI" and all(p["format"] == "ODI" for p in pool["players"])
    kohli = next(p for p in pool["players"] if p["full_name"] == "Virat Kohli")
    taken = client.get(
        "/v1/team-years/india-2012", params={"format": "ODI", "exclude_players": kohli["player_id"]}
    ).json()
    assert taken["available"] == pool["available"] - 1
    assert not next(p for p in taken["players"] if p["player_id"] == kohli["player_id"])["available"]
    assert client.get("/v1/team-years/nowhere-1900").status_code == 404


def test_ai_draft_builds_a_playable_xi(client):
    """Eleven AI picks, one from each of eleven team-years, give a side the engine accepts."""
    team: list[str] = []
    for ty in (
        "india-2012",
        "australia-2007",
        "west-indies-legends",
        "pakistan-2009",
        "england-2019",
        "sri-lanka-2014",
        "south-africa-2015",
        "new-zealand-2021",
        "india-2023",
        "australia-2015",
        "pakistan-2022",
    ):
        taken = ",".join(client.get(f"/v1/players/{pid}").json()["player_id"] for pid in team)
        pool = client.get(f"/v1/team-years/{ty}", params={"exclude_players": taken}).json()
        options = [p["id"] for p in pool["players"] if p["available"]]
        res = client.post("/v1/draft/auto-pick", json={"team": team, "options": options}).json()
        assert res["pick"]["id"] in options and res["reason"]
        team.append(res["pick"]["id"])
    lineup = client.post("/v1/draft/arrange", json={"players": team}).json()
    assert len(lineup["players"]) == 11 and lineup["keeper"] in team
    cards = lineup["players"]
    assert sum(p["role"] in ("Bowler", "All-rounder") for p in cards) >= 5
    other = _xi(client)["xi"]
    taken = {p["player_id"] for p in cards}
    if not taken & {p["player_id"] for p in other}:
        match = {
            "team_a": {"players": [p["id"] for p in cards], "keeper": lineup["keeper"]},
            "team_b": {"players": [p["id"] for p in other]},
        }
        assert client.post("/v1/matches/simulate", json={"match": match, "seed": 1}).status_code == 200


def test_draft_validation(client):
    res = client.post("/v1/draft/auto-pick", json={"options": ["odi:odi-2018:nobody"]})
    assert res.status_code == 422 and res.json()["error"]["code"] == "invalid_draft"
    res = client.post("/v1/draft/arrange", json={"players": []})
    assert res.status_code == 422


def test_lite_bundle_plays_the_game_exactly_like_the_full_one(catalog, tmp_path):
    from out_engine.catalog import Catalog

    lite_path = get_settings().bundle_path.with_name("profile_bundle_lite.json.gz")
    if not lite_path.exists():
        pytest.skip("lite bundle not built")
    lite = Catalog.from_path(lite_path)
    assert lite.lite and lite.version == f"{catalog.version}-lite"
    assert lite.team_years.keys() == catalog.team_years.keys()
    for pid, card in lite.profiles.items():
        assert card == catalog.profiles[pid]

    settings = Settings(enable_lab=False, dashboard_dist=tmp_path, max_batch_matches=50)
    full_c, lite_c = TestClient(create_app(settings, catalog)), TestClient(create_app(settings, lite))
    a = full_c.get("/v1/team-years/west-indies-1983").json()["players"]
    b = full_c.get("/v1/team-years/india-2024").json()["players"]
    match = {"team_a": {"players": [p["id"] for p in a[:11]]}, "team_b": {"players": [p["id"] for p in b[:11]]}}
    full_m = full_c.post("/v1/matches/simulate", json={"match": match, "seed": 5}).json()
    lite_m = lite_c.post("/v1/matches/simulate", json={"match": match, "seed": 5}).json()
    assert full_m["innings"] == lite_m["innings"] and full_m["result"] == lite_m["result"]
    assert lite_c.get("/v1/meta").json()["lite"] is True
    assert lite_c.post("/v1/calibration", json={"n": 20}).json()["error"]["code"] == "not_available"


def test_keep_awake_starts_and_stops_cleanly(catalog, tmp_path, monkeypatch):
    for url in ("", "http://127.0.0.1:9"):  # no public URL (warns), and one that is unreachable (pings just fail)
        monkeypatch.setenv("RENDER_EXTERNAL_URL", url)
        app = create_app(Settings(enable_lab=False, keep_awake=True, dashboard_dist=tmp_path), catalog)
        with TestClient(app) as c:  # runs start-up and shutdown
            assert c.get("/health").status_code == 200


def test_every_card_has_a_draft_slot(client, catalog):
    slots = {p["draft_slot"] for p in catalog.profiles.values()}
    assert slots == {"OP", "BAT", "WK", "AR", "PACE", "SPIN"}
    pool = client.get("/v1/team-years/india-2019", params={"format": "T20"}).json()["players"]
    by = {p["full_name"] or p["name"]: p for p in pool}
    assert by["Rohit Sharma"]["draft_slot"] == "OP" and by["Rohit Sharma"]["batting_position"] <= 2.5
    assert by["Virat Kohli"]["draft_slot"] == "BAT"
    assert by["Jasprit Bumrah"]["draft_slot"] == "PACE"
    assert any(p["draft_slot"] == "WK" for p in pool) and any(p["draft_slot"] == "SPIN" for p in pool)


def test_hardening_headers_compression_docs_and_limits(catalog, tmp_path):
    open_app = TestClient(create_app(Settings(enable_lab=False, dashboard_dist=tmp_path), catalog))
    r = open_app.get("/v1/team-years", headers={"Accept-Encoding": "gzip"})
    assert r.headers["content-encoding"] == "gzip" and r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY" and len(r.json()) > 400
    assert open_app.get("/docs").status_code == 200

    locked = TestClient(create_app(Settings(enable_lab=False, docs_enabled=False, dashboard_dist=tmp_path), catalog))
    assert locked.get("/docs").status_code == 404 and locked.get("/openapi.json").status_code == 404

    too_many = {"match": {"team_a": {"players": ["x"] * 500}, "team_b": {"players": []}}}
    assert open_app.post("/v1/matches/simulate", json=too_many).status_code == 422
    assert open_app.get("/v1/team-years", params={"exclude_players": "x" * 6000}).status_code == 422
