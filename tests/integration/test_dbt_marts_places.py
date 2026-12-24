"""marts.places and stroller_score on a hand-computed fixture (see fixtures.py)."""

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
        fixtures.load_places_world(conn, test_db, tmp_path_factory.mktemp("places"))
    assert transform.run(["build", "--select", "+places"])


def _place(conn, name):
    return conn.execute(
        "SELECT stroller_score, score_confidence, score_reasons FROM marts.places WHERE name = %s",
        (name,),
    ).fetchone()


def test_known_good_cafe_scores_100(built, conn):
    score, confidence, reasons = _place(conn, "Café A")
    assert (score, float(confidence)) == (100, 0.85)
    assert reasons["step_free_entry"] == "yes"
    assert reasons["changing_table"] == "unknown"
    assert reasons["nearest_step_free_station"]["name"] == "Jaurès"


def test_steps_and_no_entry_lower_the_score(built, conn):
    score, confidence, reasons = _place(conn, "Café B")
    assert reasons["steps_within_50m"] == 1
    assert (score, float(confidence)) == (46, 0.85)


def test_unknown_entry_is_left_out_not_zero(built, conn):
    score, confidence, reasons = _place(conn, "Café C")
    assert reasons["step_free_entry"] == "unknown"
    assert reasons["changing_table_source"] == "toilet within 150 m"
    assert score == 100  # unknown entry does not drag the score down...
    assert float(confidence) == 0.60  # ...it lowers the confidence instead


def test_osm_toilet_next_to_a_paris_toilet_is_the_same_toilet(built, conn):
    rows = conn.execute(
        "SELECT source, count(*) FROM marts.places WHERE category = 'toilet' GROUP BY 1 ORDER BY 1"
    ).fetchall()
    assert rows == [("osm", 1), ("paris", 1)]


def test_parks_come_from_paris(built, conn):
    rows = conn.execute(
        "SELECT DISTINCT source FROM marts.places WHERE category = 'park'"
    ).fetchall()
    assert rows == [("paris",)]


def test_only_open_green_spaces_are_parks(built, conn):
    # 103 is a green wall (Murs végétalisés): green, but nowhere to walk a stroller
    rows = conn.execute(
        "SELECT place_id FROM marts.places WHERE category = 'park' ORDER BY 1"
    ).fetchall()
    assert rows == [("paris:green/101",), ("paris:green/102",)]


def test_rank_score_pulls_thin_evidence_toward_50(built, conn):
    rows = conn.execute(
        "SELECT stroller_score, score_confidence::float, rank_score FROM marts.places"
    ).fetchall()
    for score, confidence, rank in rows:
        expected = 50 if score is None else round(50 + (score - 50) * confidence)
        assert abs(rank - expected) <= 1  # confidence is rounded to 2 decimals
