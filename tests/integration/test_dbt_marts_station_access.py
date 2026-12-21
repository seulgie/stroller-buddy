import pytest

from stroller_buddy import transform

from . import fixtures

pytestmark = pytest.mark.db


@pytest.fixture(scope="module")
def built(test_db):
    from stroller_buddy import db

    with db.connect(test_db) as conn:
        fixtures.load_gtfs(conn, fixtures.transit_feed())
    try:
        assert transform.run(["build", "--select", "+station_access"])
        yield
    finally:  # leave the default feed for the other modules
        with db.connect(test_db) as conn:
            fixtures.load_gtfs(conn)


def _access(conn):
    rows = conn.execute(
        "SELECT station_name, mode, platforms, step_free, lines, entrances "
        "FROM marts.station_access ORDER BY station_name, mode"
    ).fetchall()
    return {(name, mode): rest for name, mode, *rest in rows}


def test_access_is_per_station_and_mode(built, conn):
    access = _access(conn)
    assert access[("Jaurès", "metro")][:2] == [2, False]  # not step-free by metro...
    assert access[("Jaurès", "tram")][:2] == [1, True]  # ...but step-free by tram


def test_unknown_platform_makes_the_mode_unknown_not_yes(built, conn):
    access = _access(conn)
    assert access[("Rosa Parks", "bus")][1] is None  # one yes + one unknown = unknown
    assert access[("Rosa Parks", "rail")][1] is True


def test_lines_and_entrances(built, conn):
    access = _access(conn)
    assert access[("Jaurès", "metro")][2] == ["7B"]
    assert access[("Jaurès", "metro")][3] == 1
    assert access[("Rosa Parks", "rail")][3] == 0


def test_stations_outside_paris_are_left_out(built, conn):
    names = {name for name, _ in _access(conn)}
    assert "Versailles" not in names
    assert "Bord" not in names  # platform inside, station point outside
