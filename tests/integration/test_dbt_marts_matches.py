"""walk_matches on the places world (cafés around 2.372,48.882; Buttes-Chaumont at 2.382,48.880).

Homes (H3 res-8 cell centres):
  cell X 881fb4660bfffff (2.378243, 48.884798): park ~600 m, Café A ~520 m
  cell Y 881fb46603fffff (2.381901, 48.876935): park ~340 m, Café A ~950 m
Weather: 2026-12-19, 10:00 Paris = 09:00 UTC dry (1%), 15:00 Paris = 14:00 UTC set to 80%.
"""

import shutil
from datetime import UTC

import pandas as pd
import pytest

from stroller_buddy import transform

from . import fixtures

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(shutil.which("osm2pgsql") is None, reason="no osm2pgsql"),
]
pytest.importorskip("osmium")

X = ("881fb4660bfffff", 2.378243, 48.884798)
Y = ("881fb46603fffff", 2.381901, 48.876935)

PARENTS = [  # id, cell, age (months), languages
    (1, X, 9, ["fr", "ko"]),
    (2, Y, 11, ["fr", "ko"]),
    (3, X, 20, ["fr"]),  # baby too old for 1 and 2
    (4, X, 10, ["fr"]),
]
INTENTS = [  # id, parent, day, slot, hour, max_walk_m, wants
    (1, 1, "2026-12-19", "morning", 10, 1000, ["park"]),
    (2, 2, "2026-12-19", "morning", 10, 1000, ["park", "cafe"]),
    (3, 3, "2026-12-19", "morning", 10, 1000, ["park"]),
    (4, 4, "2026-12-19", "morning", 10, 1000, ["library"]),  # nothing in common
    (5, 1, "2026-12-19", "afternoon", 15, 1000, ["park"]),
    (6, 2, "2026-12-19", "afternoon", 15, 1000, ["park"]),  # rain at 15:00
    (7, 1, "2026-12-20", "morning", 10, 1000, ["park"]),
    (8, 2, "2026-12-20", "morning", 11, 1000, ["park"]),  # no forecast that day
    (9, 1, "2026-12-19", "morning", 10, 100, ["park"]),  # nothing within 100 m
]


def _frames():
    parents = pd.DataFrame(
        [
            {
                "parent_id": i,
                "commune_code": "75119",
                "home_h3": c[0],
                "cell_lon": c[1],
                "cell_lat": c[2],
                "baby_age_months": age,
                "languages": langs,
            }
            for i, c, age, langs in PARENTS
        ]
    )
    intents = pd.DataFrame(
        [
            {
                "intent_id": i,
                "parent_id": p,
                "day": pd.Timestamp(d).date(),
                "slot": s,
                "start_hour": h,
                "max_walk_m": m,
                "wants": w,
            }
            for i, p, d, s, h, m, w in INTENTS
        ]
    )
    return parents, intents


@pytest.fixture(scope="module")
def matches(test_db, tmp_path_factory):
    from stroller_buddy import db

    with db.connect(test_db) as conn:
        fixtures.load_places_world(conn, test_db, tmp_path_factory.mktemp("match"))
        fixtures.load_weather(conn, tmp_path_factory.mktemp("weather"))
        conn.execute(
            "UPDATE raw.weather_forecast SET precipitation_probability = 80 "
            "WHERE ts = '2026-12-19 14:00+00'"
        )
        parents, intents = _frames()
        fixtures.load(conn, "synthetic_parents", parents)
        fixtures.load(conn, "synthetic_walk_intents", intents)
    assert transform.run(["build", "--select", "+walk_matches"])


def _rows(conn):
    cur = conn.execute("SELECT * FROM marts.walk_matches ORDER BY intent_a, intent_b")
    names = [c.name for c in cur.description]
    return {(r[1], r[2]): dict(zip(names, r, strict=True)) for r in cur.fetchall()}


def test_only_compatible_pairs_match(matches, conn):
    # 1-2 (dry), 5-6 (rain), 7-8 (unknown weather). Not 3 (age), 4 (wants), 9 (too far).
    assert set(_rows(conn)) == {(1, 2), (5, 6), (7, 8)}


def test_dry_pair_meets_at_the_shared_kind(matches, conn):
    m = _rows(conn)[(1, 2)]
    assert m["place_category"] == "park" and m["rain_switch"] is False
    assert m["weather_known"] is True
    assert m["walk_a_m"] <= 1000 and m["walk_b_m"] <= 1000
    assert m["shared_other_languages"] == ["ko"]
    assert m["age_gap_months"] == 2


def test_rain_switches_to_an_indoor_place(matches, conn):
    m = _rows(conn)[(5, 6)]
    assert m["rain_switch"] is True and m["rain_prob_pct"] == 80
    assert m["place_category"] == "cafe"  # nobody asked for a café, but it is dry


def test_unknown_weather_keeps_the_plan(matches, conn):
    m = _rows(conn)[(7, 8)]
    assert m["weather_known"] is False and m["rain_switch"] is False
    assert m["place_category"] == "park"
    # the later of the two starts: 11:00 Paris = 10:00 UTC
    assert m["meet_at"].astimezone(UTC).hour == 10


def test_no_home_location_in_the_mart(matches, conn):
    cols = {
        r[0]
        for r in conn.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = 'marts' AND table_name = 'walk_matches'"
        ).fetchall()
    }
    assert not {"home_h3", "home_a", "home_b", "home_cell_center"} & cols
