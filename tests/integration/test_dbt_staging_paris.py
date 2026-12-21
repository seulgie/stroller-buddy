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


@pytest.fixture(scope="module")
def cool(test_db):
    from stroller_buddy import db

    with db.connect(test_db) as conn:
        fixtures.load(conn, "paris_cool_islands", fixtures.paris_cool_islands())
    assert transform.run(["build", "--select", "stg_paris__cool_islands+"])


def test_cool_islands(cool, conn):
    rows = _rows(
        conn,
        "SELECT cool_island_id, green_space_id, opens_longer_in_heatwave, hours "
        "FROM staging.stg_paris__cool_islands ORDER BY 1",
    )
    assert rows[0][:3] == ("paris:cool/IF-001", "paris:green/101", True)
    assert rows[0][3]["mon"] == "07:00 - 21:30"
    assert rows[1][1] is None  # no nsq_espace_vert: no link, not 'paris:green/'
    assert rows[1][2] is None  # unknown heatwave rule stays unknown
    assert rows[1][3] == {"sat": "08:30 - 18:00"}  # days without hours are omitted


def test_a_split_cool_island_is_merged(cool, conn):
    source_rows, parts, share = _rows(
        conn,
        "SELECT source_rows, ST_NumGeometries(geom), round(high_vegetation_share::numeric, 2) "
        "FROM staging.stg_paris__cool_islands WHERE cool_island_id = 'paris:cool/IF-001'",
    )[0]
    assert (source_rows, parts) == (2, 2)
    # area-weighted: the big part (0.6) is 9x the small one (0.2) -> 0.56
    assert float(share) == 0.56


def test_unrelated_places_sharing_an_id_stay_apart(cool, conn):
    rows = _rows(
        conn,
        "SELECT cool_island_id, source_id, source_id_is_shared, name "
        "FROM staging.stg_paris__cool_islands WHERE source_id = 'IF-003' ORDER BY name",
    )
    assert len(rows) == 2
    assert all(r[0].startswith("paris:cool/IF-003-") and r[2] for r in rows)
    assert rows[0][0] != rows[1][0]
    # an id that is not shared keeps its plain form
    plain = _rows(
        conn,
        "SELECT source_id_is_shared FROM staging.stg_paris__cool_islands "
        "WHERE cool_island_id = 'paris:cool/IF-001'",
    )
    assert plain == [(False,)]


def test_conflicting_duplicates_fail_the_build(test_db):
    from stroller_buddy import db

    with db.connect(test_db) as c:
        fixtures.load(c, "paris_cool_islands", fixtures.paris_cool_islands(conflict=True))
    try:
        assert transform.run(["build", "--select", "stg_paris__cool_islands+"]) is False
    finally:
        with db.connect(test_db) as c:
            fixtures.load(c, "paris_cool_islands", fixtures.paris_cool_islands())
        transform.run(["build", "--select", "stg_paris__cool_islands+"])


def test_green_spaces_outside_the_area_are_filtered(test_db, conn):
    from shapely.affinity import translate

    from stroller_buddy import db

    outside = fixtures.paris_green_spaces()
    outside.loc[1, "geometry"] = translate(outside.loc[1, "geometry"], yoff=-0.12)  # ~Thiais
    with db.connect(test_db) as c:
        fixtures.load(c, "paris_green_spaces", outside)
    try:
        assert transform.run(["build", "--select", "stg_paris__green_spaces+"])
        ids = {
            r[0] for r in _rows(conn, "SELECT green_space_id FROM staging.stg_paris__green_spaces")
        }
        assert "paris:green/102" not in ids
    finally:
        with db.connect(test_db) as c:
            fixtures.load(c, "paris_green_spaces", fixtures.paris_green_spaces())
        transform.run(["build", "--select", "stg_paris__green_spaces+"])
