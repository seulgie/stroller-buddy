"""transform release: marts go live only after a full build + tests, in one swap."""

import shutil

import psycopg
import pytest

from stroller_buddy import db, transform

from . import fixtures

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(shutil.which("osm2pgsql") is None, reason="no osm2pgsql"),
]
pytest.importorskip("osmium")


@pytest.fixture(scope="module")
def world(test_db, tmp_path_factory):
    with db.connect(test_db) as conn:
        fixtures.load_places_world(conn, test_db, tmp_path_factory.mktemp("release"))
        fixtures.load(conn, "paris_cool_islands", fixtures.paris_cool_islands())
        fixtures.load(conn, "insee_iris_pop", fixtures.insee_iris_pop())
        fixtures.load_weather(conn, tmp_path_factory.mktemp("weather"))
        fixtures.load_synthetic_world(conn)


def _schemas(conn):
    rows = conn.execute(
        "SELECT nspname FROM pg_namespace WHERE nspname LIKE 'marts%' ORDER BY 1"
    ).fetchall()
    return [r[0] for r in rows]


def test_release_builds_tests_and_swaps(world, conn):
    rows = transform.release()

    assert rows["places"] > 0 and rows["station_access"] > 0
    assert _schemas(conn) == ["marts"]  # no build or old schema left behind


def test_a_failing_test_keeps_the_live_marts(world, test_db, conn):
    transform.release()
    before = conn.execute("SELECT max(built_at) FROM marts.places").fetchone()[0]

    bad = fixtures.paris_cool_islands(conflict=True)  # makes a dbt test fail
    with db.connect(test_db) as c:
        fixtures.load(c, "paris_cool_islands", bad)
    try:
        with pytest.raises(transform.ReleaseError, match="dbt build failed"):
            transform.release()
        after = conn.execute("SELECT max(built_at) FROM marts.places").fetchone()[0]
        assert after == before  # still the previous release
        assert "marts__build" in _schemas(conn)  # kept for inspection
    finally:
        with db.connect(test_db) as c:
            fixtures.load(c, "paris_cool_islands", fixtures.paris_cool_islands())


def test_a_reader_holding_a_lock_makes_publish_give_up_not_hang(world, test_db):
    transform.release()
    with db.connect(test_db) as builder:
        builder.autocommit = True
        builder.execute("DROP SCHEMA IF EXISTS marts__build CASCADE")
        builder.execute("CREATE SCHEMA marts__build")
        for table in transform.REQUIRED_TABLES:
            builder.execute(f"CREATE TABLE marts__build.{table} AS SELECT * FROM marts.{table}")

        reader = psycopg.connect(test_db.conninfo())  # NOT autocommit: like a forgotten notebook
        reader.execute("SELECT count(*) FROM marts.places")  # now idle in transaction
        try:
            with pytest.raises(psycopg.errors.LockNotAvailable):
                transform.publish(builder, lock_timeout="1s")
            assert builder.execute("SELECT count(*) FROM marts.places").fetchone()[0] > 0
        finally:
            reader.close()
        transform.publish(builder)  # the reader is gone: now it goes through


def test_build_in_place_still_works_for_dev(world, conn):
    assert transform.run(["build", "--select", "station_access"])
    assert conn.execute("SELECT count(*) FROM marts.station_access").fetchone()[0] > 0
