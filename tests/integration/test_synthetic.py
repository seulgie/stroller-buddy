from datetime import date

import pytest

from stroller_buddy import synthetic, transform

from . import fixtures

pytestmark = pytest.mark.db
h3 = pytest.importorskip("h3")

START = date(2027, 1, 4)


@pytest.fixture(scope="module")
def weights_built(test_db):
    from stroller_buddy import db

    with db.connect(test_db) as conn:
        fixtures.load_synthetic_inputs(conn)
    assert transform.run(["build", "--select", "+int_synthetic__home_weights"])
    yield
    with db.connect(test_db) as conn:  # leave the INSEE fixture as other modules expect it
        fixtures.load(conn, "insee_iris_pop", fixtures.insee_iris_pop())


def test_home_weights_join_census_and_shapes(weights_built, conn):
    rows = conn.execute(
        "SELECT commune_code, babies_under_2 FROM staging.int_synthetic__home_weights "
        "ORDER BY commune_code"
    ).fetchall()
    assert rows == [("75119", 100.0), ("75120", 300.0)]


def test_parents_follow_the_census_and_live_in_cells(weights_built, conn):
    parents, _ = synthetic.generate(conn, 2000, seed=42, start=START)

    share_20e = (parents["commune_code"] == "75120").mean()
    assert 0.70 < share_20e < 0.80  # 300 / 400 babies
    assert parents["home_h3"].map(h3.get_resolution).eq(8).all()
    assert parents["baby_age_months"].between(0, 23).all()
    assert all(langs[0] == "fr" for langs in parents["languages"])
    # no exact home anywhere: only the cell and its centre
    assert set(parents.columns) == {
        "parent_id",
        "commune_code",
        "home_h3",
        "cell_lon",
        "cell_lat",
        "baby_age_months",
        "languages",
    }


def test_same_seed_same_people(weights_built, conn):
    a = synthetic.generate(conn, 300, seed=7, start=START)
    b = synthetic.generate(conn, 300, seed=7, start=START)
    c = synthetic.generate(conn, 300, seed=8, start=START)
    assert a[0].equals(b[0]) and a[1].equals(b[1])
    assert not a[0].equals(c[0])


def test_intents_cover_the_next_days(weights_built, conn):
    _, intents = synthetic.generate(conn, 2000, seed=42, start=START)
    assert set(intents["day"]) == {date(2027, 1, 4), date(2027, 1, 5), date(2027, 1, 6)}
    assert 0.25 < len(intents) / (2000 * 3) < 0.45  # ~35% per parent per day
    kinds = {k for wants in intents["wants"] for k in wants}
    assert kinds <= {"park", "playground", "cafe", "library"}


def test_publish_then_staging_builds(weights_built, conn):
    parents, intents = synthetic.generate(conn, 500, seed=42, start=START)
    synthetic.publish(conn, parents, intents, seed=42, start=START)
    assert transform.run(["build", "--select", "staging.synthetic"])

    n_parents, n_intents, first = conn.execute(
        "SELECT (SELECT count(*) FROM staging.stg_synthetic__parents), "
        "count(*), min(starts_at) AT TIME ZONE 'Europe/Paris' "
        "FROM staging.stg_synthetic__walk_intents"
    ).fetchone()
    assert (n_parents, n_intents) == (500, len(intents))
    assert first.date() == START and first.hour in (9, 10, 11, 14, 15, 16)


def test_cli(weights_built, capsys):
    assert synthetic.main(["--parents", "100", "--start", "2027-01-04"]) == 0
    assert "100 parents in 2 arrondissements" in capsys.readouterr().out
