"""Input checks of the API, without a database (the connection is replaced)."""

import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from stroller_buddy import api  # noqa: E402


@pytest.fixture
def client():
    api.app.dependency_overrides[api.get_conn] = lambda: None  # never reached by bad input
    yield TestClient(api.app)
    api.app.dependency_overrides.clear()


@pytest.mark.parametrize(
    "url",
    [
        "/places?bbox=1,2,3",  # 3 numbers
        "/places?bbox=2.4,48.8,2.3,48.9",  # min > max
        "/places?bbox=2.3,48.8,2.4,48.9&category=bar",
        "/places?bbox=2.3,48.8,2.4,48.9&min_score=101",
        "/route?start=2.35,48.86&end=nope",
        "/route?start=2.35,48.86&end=-0.57,44.84",  # Bordeaux
        "/matches",  # neither intent nor day
        "/matches?day=2026-12-23&slot=night",
        "/matches?intent_id=1&limit=1000",
    ],
)
def test_bad_input_is_a_422(client, url):
    assert client.get(url).status_code == 422


def test_openapi_lists_the_three_endpoints(client):
    paths = client.get("/openapi.json").json()["paths"]
    assert {"/places", "/route", "/matches"} <= set(paths)


def test_root_serves_the_map(client):
    res = client.get("/")
    assert res.status_code == 200 and "maplibre-gl" in res.text
