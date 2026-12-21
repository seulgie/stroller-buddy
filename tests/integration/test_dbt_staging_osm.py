"""dbt staging for OSM, on a real osm2pgsql import of a tiny extract."""

import shutil

import pytest

from stroller_buddy import transform

from . import fixtures

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(shutil.which("osm2pgsql") is None, reason="no osm2pgsql"),
]
pytest.importorskip("osmium")


@pytest.fixture(scope="module")
def built(test_db, tmp_path_factory):
    from stroller_buddy import db

    with db.connect(test_db) as conn:
        fixtures.load_osm(conn, test_db, tmp_path_factory.mktemp("osm"))
    assert transform.run(["build", "--select", "staging.osm"])


def _rows(conn, query):
    return conn.execute(query).fetchall()


def test_places(built, conn):
    rows = _rows(
        conn,
        "SELECT place_id, kind, wheelchair, is_area, GeometryType(geom) "
        "FROM staging.stg_osm__places ORDER BY place_id",
    )
    assert rows == [
        ("osm:node/30", "cafe", "yes", False, "POINT"),
        ("osm:relation/100", "park", None, True, "POINT"),
        ("osm:way/14", "park", None, True, "POINT"),
    ]


def test_kerbs_and_crossings(built, conn):
    rows = _rows(
        conn,
        "SELECT node_id, kerb, is_crossing FROM staging.stg_osm__nodes ORDER BY node_id",
    )
    assert rows == [(2, "lowered", False), (3, None, True)]


def test_ways_typed(built, conn):
    rows = {
        way_id: (highway, step_count, length_m)
        for way_id, highway, step_count, length_m in _rows(
            conn, "SELECT way_id, highway, step_count, length_m FROM staging.stg_osm__ways"
        )
    }
    assert rows[11][:2] == ("steps", 12)
    assert rows[10][0] == "footway"
    assert 70 < rows[10][2] < 80  # 0.001 deg of longitude at 48.88 N ~ 73 m
