"""dbt staging models for Paris open data, built on fixtures in the test database."""

import pytest

from stroller_buddy import transform

from . import fixtures

pytestmark = pytest.mark.db


@pytest.fixture(scope="module")
def built(test_db):
    from stroller_buddy import db

    with db.connect(test_db) as conn:
        fixtures.load(conn, "paris_toilets", fixtures.paris_toilets())
    assert transform.run(["build", "--select", "stg_paris__toilets+"])


def _rows(conn, query):
    return conn.execute(query).fetchall()


def test_duplicates_are_merged(built, conn):
    assert _rows(conn, "SELECT count(*) FROM staging.stg_paris__toilets") == [(4,)]


def test_oui_non_becomes_boolean_and_unknown_stays_null(built, conn):
    rows = dict(
        _rows(
            conn,
            "SELECT address, wheelchair_accessible FROM staging.stg_paris__toilets",
        )
    )
    assert rows["PARC DES BUTTES CHAUMONT"] is True
    assert rows["PLACE DE LA BATAILLE DE STALINGRAD"] is False
    assert rows["RUE DE CRIMEE"] is True  # " oui " -> trimmed, case-insensitive
    assert rows["AVENUE JEAN JAURES"] is None  # "Inconnu" is unknown, not "no"


def test_points_are_typed_4326(built, conn):
    assert _rows(
        conn,
        "SELECT DISTINCT GeometryType(geom), ST_SRID(geom) FROM staging.stg_paris__toilets",
    ) == [("POINT", 4326)]


def test_a_point_outside_paris_fails_the_build(test_db):
    from stroller_buddy import db

    bad = fixtures.paris_toilets()
    bad.loc[0, "geometry"] = bad.loc[0, "geometry"].__class__(48.88, 2.38)  # lon/lat swapped
    with db.connect(test_db) as conn:
        fixtures.load(conn, "paris_toilets", bad)
    try:
        assert transform.run(["build", "--select", "stg_paris__toilets+"]) is False
    finally:
        with db.connect(test_db) as conn:
            fixtures.load(conn, "paris_toilets", fixtures.paris_toilets())
        transform.run(["build", "--select", "stg_paris__toilets+"])


@pytest.fixture(scope="module")
def green(test_db):
    from stroller_buddy import db

    with db.connect(test_db) as conn:
        fixtures.load(conn, "paris_green_spaces", fixtures.paris_green_spaces())
    assert transform.run(["build", "--select", "stg_paris__green_spaces+"])


def test_green_spaces_are_valid_multipolygons(green, conn):
    rows = _rows(
        conn,
        "SELECT green_space_id, GeometryType(geom), ST_IsValid(geom) "
        "FROM staging.stg_paris__green_spaces ORDER BY 1",
    )
    assert rows == [
        ("paris:green/101", "MULTIPOLYGON", True),
        ("paris:green/102", "MULTIPOLYGON", True),
        ("paris:green/103", "MULTIPOLYGON", True),  # self-crossing polygon repaired
    ]  # 104 is a line: no area, dropped


def test_green_space_flags(green, conn):
    rows = dict(
        _rows(conn, "SELECT green_space_id, is_fenced FROM staging.stg_paris__green_spaces")
    )
    assert rows == {"paris:green/101": True, "paris:green/102": False, "paris:green/103": True}
