"""dbt staging for GTFS and weather, on the same fixtures as the loader tests."""

import pytest

from stroller_buddy import transform

from . import fixtures

pytestmark = pytest.mark.db


@pytest.fixture(scope="module")
def built(test_db, tmp_path_factory):
    from stroller_buddy import db

    with db.connect(test_db) as conn:
        fixtures.load_gtfs(conn)
        fixtures.load_weather(conn, tmp_path_factory.mktemp("weather"))
    assert transform.run(["build", "--select", "staging.gtfs", "staging.weather"])


def _rows(conn, query):
    return conn.execute(query).fetchall()


def test_stops_are_typed(built, conn):
    rows = _rows(
        conn,
        "SELECT stop_id, location_type, parent_station, wheelchair_boarding, ST_X(geom) "
        "FROM staging.stg_gtfs__stops ORDER BY stop_id",
    )
    assert rows == [
        ("0123", 0, "IDFM:71940", 1, 2.3712),  # leading zero kept
        ("IDFM:71940", 1, None, 0, 2.371),
    ]


def test_route_mode(built, conn):
    assert _rows(conn, "SELECT route_id, mode FROM staging.stg_gtfs__routes") == [("R7B", "metro")]


def test_weather_keeps_the_newest_forecast_per_hour(built, conn):
    rows = _rows(
        conn,
        "SELECT count(*), count(DISTINCT ts), min(temp_c) FROM staging.stg_weather__hourly",
    )
    # 24 hours, once each; every hour comes from the 09:00 fetch (temp starts at 9.0)
    assert rows == [(24, 24, 9.0)]
