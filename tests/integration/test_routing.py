"""Routing on the hand-drawn street of fixtures.walk_pbf.

From 11 (west end of the north sidewalk) to 41 (top of the steps):
  shortest: 11-12-14 (~219 m) + steps 14-41 (~56 m)            ~ 275 m, 1 flight of steps
  stroller: 11-12-14 (~219 m) + ramp 14-42-41 (~156 m)         ~ 375 m, no steps
"""

import shutil

import pytest

from stroller_buddy import routing, transform

from . import fixtures

pytestmark = [
    pytest.mark.db,
    pytest.mark.skipif(shutil.which("osm2pgsql") is None, reason="no osm2pgsql"),
]
pytest.importorskip("osmium")

NODE_11 = (2.3800, 48.8801)
NODE_41 = (2.3830, 48.8806)


@pytest.fixture(scope="module")
def graph(test_db, tmp_path_factory):
    from stroller_buddy import db

    with db.connect(test_db) as conn:
        fixtures.load_walk_world(conn, test_db, tmp_path_factory.mktemp("route"))
    assert transform.run(["build", "--select", "+walk_vertices"])


def test_snap_to_nearest_vertex(graph, conn):
    vertex, distance = routing.snap(conn, 2.38001, 48.88011)  # ~1 m from node 11
    assert vertex == 11 and distance < 2


def test_stroller_route_avoids_the_steps(graph, conn):
    result = routing.compare(conn, NODE_11, NODE_41)

    assert result.shortest.steps_edges == 1
    assert result.shortest.steps_count == 20
    assert result.stroller.steps_edges == 0
    assert result.steps_avoided == 1
    assert 90 < result.extra_m < 110  # ramp (~156 m) instead of steps (~56 m)
    assert result.stroller.geojson["type"] in ("LineString", "MultiLineString")


def test_summary_is_ready_for_the_api(graph, conn):
    summary = routing.compare(conn, NODE_11, NODE_41).summary()
    assert set(summary) == {
        "shortest_m",
        "stroller_m",
        "extra_m",
        "steps_avoided",
        "steps_on_stroller_route",
        "raised_kerbs_avoided",
    }


def test_same_point_is_an_empty_route(graph, conn):
    result = routing.compare(conn, NODE_11, NODE_11)
    assert result.shortest.length_m == 0 and result.extra_m == 0


def test_a_tiny_box_falls_back_to_the_whole_graph(graph, conn):
    source, _ = routing.snap(conn, *NODE_11)
    target, _ = routing.snap(conn, *NODE_41)
    # 1 m margin: the ramp's corner node 42 is outside the box, the stroller route is not
    # found in it, and the whole graph is used instead
    r = routing.route(conn, source, target, "stroller", margin_m=1)
    assert r.steps_edges == 0


def test_cli_demo_prints_a_summary(graph, capsys, monkeypatch):
    monkeypatch.setattr(routing, "DEMO", (NODE_11, NODE_41))
    assert routing.main(["--demo"]) == 0
    assert '"steps_avoided": 1' in capsys.readouterr().out
