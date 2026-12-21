import pytest

from stroller_buddy import transform

from . import fixtures

pytestmark = pytest.mark.db


def _load(test_db, frame):
    from stroller_buddy import db

    with db.connect(test_db) as conn:
        fixtures.load(conn, "insee_iris_pop", frame)


def test_only_paris_iris_totals_of_babies_under_2(test_db, conn):
    _load(test_db, fixtures.insee_iris_pop())
    assert transform.run(["build", "--select", "staging.insee"])

    rows = conn.execute(
        "SELECT iris_code, commune_code, babies_under_2 FROM staging.stg_insee__iris_babies "
        "ORDER BY iris_code"
    ).fetchall()
    assert rows == [("751197501", "75119", 40.5), ("751197502", "75119", 59.5)]


def test_iris_that_do_not_add_up_fail_the_build(test_db):
    frame = fixtures.insee_iris_pop()
    frame.loc[frame["geo"] == "75119", "obs_value"] = 150.0  # commune says 150, IRIS sum to 100
    _load(test_db, frame)
    try:
        assert transform.run(["build", "--select", "staging.insee"]) is False
    finally:
        _load(test_db, fixtures.insee_iris_pop())
