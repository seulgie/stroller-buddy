"""The API end to end on the fixture worlds (places + matches, then the walk street)."""

import shutil

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from stroller_buddy import api, transform  # noqa: E402

from . import fixtures  # noqa: E402
from .test_dbt_marts_matches import matches  # noqa: E402, F401  (module fixture, reused)
from .test_routing import NODE_11, NODE_41  # noqa: E402

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(shutil.which("osm2pgsql") is None, reason="no osm2pgsql"),
]
pytest.importorskip("osmium")

client = TestClient(api.app)
BOX = "2.36,48.87,2.40,48.89"


@pytest.mark.usefixtures("matches")
def test_places_are_geojson_best_score_first():
    body = client.get(f"/places?bbox={BOX}&category=cafe").json()
    scores = [f["properties"]["stroller_score"] for f in body["features"]]
    assert body["type"] == "FeatureCollection" and len(scores) == 3
    assert scores == sorted(scores, reverse=True)
    assert body["features"][0]["geometry"]["type"] == "Point"


@pytest.mark.usefixtures("matches")
def test_min_score_drops_unknown_and_low():
    body = client.get(f"/places?bbox={BOX}&category=cafe&min_score=90").json()
    assert all(f["properties"]["stroller_score"] >= 90 for f in body["features"])


@pytest.mark.usefixtures("matches")
def test_matches_of_one_intent():
    body = client.get("/matches?intent_id=1").json()
    [m] = body["features"]
    assert (m["properties"]["intent_a"], m["properties"]["intent_b"]) == (1, 2)
    assert m["properties"]["place_category"] == "park"
    assert m["geometry"]["type"] == "Point"  # the meeting place, never a home


@pytest.mark.usefixtures("matches")
def test_matches_of_a_slot():
    body = client.get("/matches?day=2026-12-19&slot=afternoon").json()
    assert [f["properties"]["rain_switch"] for f in body["features"]] == [True]


@pytest.mark.usefixtures("matches")
def test_health():
    assert client.get("/health").json()["status"] == "ok"


@pytest.fixture(scope="module")
def street(test_db, tmp_path_factory):
    from stroller_buddy import db

    with db.connect(test_db) as conn:
        fixtures.load_walk_world(conn, test_db, tmp_path_factory.mktemp("api-walk"))
    assert transform.run(["build", "--select", "+walk_vertices"])


def test_route_compares_both_walks(street):
    start, end = (f"{lon},{lat}" for lon, lat in (NODE_11, NODE_41))
    body = client.get(f"/route?start={start}&end={end}").json()
    assert body["summary"]["steps_avoided"] == 1
    costs = [f["properties"]["cost"] for f in body["routes"]["features"]]
    assert costs == ["shortest", "stroller"]
