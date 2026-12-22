"""marts.walk_edges / walk_vertices on the hand-drawn street of fixtures.walk_pbf."""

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
        fixtures.load_walk_world(conn, test_db, tmp_path_factory.mktemp("walk"))
    assert transform.run(["build", "--select", "+walk_vertices"])


def _edges(conn):
    rows = conn.execute(
        "SELECT osm_way_id, source, target, has_steps, kerb, length_m, stroller_cost "
        "FROM marts.walk_edges ORDER BY osm_way_id, source"
    ).fetchall()
    return rows


def test_dropped_ways(built, conn):
    ways = {r[0] for r in _edges(conn)}
    assert ways == {1002, 1003, 1004, 1005, 1006}  # no separate-sidewalk street, no foot=no


def test_ways_are_cut_at_shared_nodes_only(built, conn):
    pairs = sorted((r[0], r[1], r[2]) for r in _edges(conn))
    assert pairs == [
        (1002, 11, 12),
        (1002, 12, 14),  # 13 is only shared with the dropped foot=no path: no cut
        (1003, 21, 22),
        (1003, 22, 23),
        (1004, 12, 22),  # the crossing node 31 is on one way only: no cut
        (1005, 14, 41),
        (1006, 14, 41),
    ]


def test_kerbs_move_from_nodes_to_edges(built, conn):
    kerb = {(r[0], r[1], r[2]): r[4] for r in _edges(conn)}
    assert kerb[(1004, 12, 22)] == "raised"  # worst of its two ends (12 lowered, 22 raised)
    assert kerb[(1002, 11, 12)] == "lowered"
    assert kerb[(1002, 12, 14)] == "lowered"
    assert kerb[(1005, 14, 41)] is None


def test_costs(built, conn):
    edge = {(r[0], r[1], r[2]): r for r in _edges(conn)}
    steps = edge[(1005, 14, 41)]
    ramp = edge[(1006, 14, 41)]
    crossing = edge[(1004, 12, 22)]
    assert steps[3] is True
    assert steps[6] == pytest.approx(steps[5] * 25)  # steps_multiplier
    assert crossing[6] == pytest.approx(crossing[5] + 30)  # raised kerb
    # the ramp is ~3x longer but much cheaper for a stroller
    assert ramp[5] > 2.5 * steps[5] and ramp[6] < steps[6] / 5


def test_vertices(built, conn):
    ids = [r[0] for r in conn.execute("SELECT vertex_id FROM marts.walk_vertices ORDER BY 1")]
    assert ids == [11, 12, 14, 21, 22, 23, 41]
