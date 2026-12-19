import shutil
from datetime import UTC, datetime

import pytest

from stroller_buddy import db
from stroller_buddy.ingest import raw_store
from stroller_buddy.load import osm
from stroller_buddy.load.pg_copy import LoadAuditError

# --- unit ------------------------------------------------------------------------------


def test_style_file_ships_with_the_package():
    assert osm.STYLE.exists()


def test_command_never_contains_the_password(tmp_path):
    cfg = db.DbSettings(password="secret123")
    cmd = osm.osm2pgsql_command("osm2pgsql", tmp_path / "x.osm.pbf", cfg)
    assert not any("secret123" in part for part in cmd)
    assert "--output=flex" in cmd and "--slim" in cmd and "--drop" in cmd


def test_paris_bbox_is_ordered():
    minlon, minlat, maxlon, maxlat = osm.PARIS_BBOX
    assert minlon < 2.25 < 2.42 < maxlon and minlat < 48.82 < 48.90 < maxlat


# --- integration: real osm2pgsql + database (pytest -m db) ----------------------------

osmium = pytest.importorskip("osmium")
needs_osm2pgsql = pytest.mark.skipif(shutil.which("osm2pgsql") is None, reason="no osm2pgsql")

BBOX = (2.37, 48.87, 2.40, 48.89)
INSIDE = (2.38, 48.88)
TINY_MIN_ROWS = {"osm_ways": 1, "osm_nodes": 1, "osm_places": 1}


def make_pbf(path):
    """A tiny extract with one example of everything the style should keep or drop."""
    from osmium.osm.mutable import Node, Relation, Way

    lon, lat = INSIDE
    nodes = {
        1: (lon, lat, {}),
        2: (lon + 0.0005, lat, {"barrier": "kerb", "kerb": "lowered"}),
        3: (lon + 0.001, lat, {"highway": "crossing", "crossing": "marked"}),
        4: (lon + 0.0015, lat, {}),
        5: (lon + 0.002, lat, {}),
        6: (2.405, 48.88, {}),  # just outside BBOX: way 16 crosses the border
        20: (4.83, 45.76, {}),  # Lyon
        21: (4.84, 45.76, {}),
        30: (lon, lat + 0.001, {"amenity": "cafe", "wheelchair": "yes", "name": "Café A"}),
        31: (lon, lat + 0.002, {"amenity": "bench"}),  # not a place, no kerb tag: dropped
    }
    square = {40: (0, 0), 41: (0.001, 0), 42: (0.001, 0.001), 43: (0, 0.001)}
    for nid, (dx, dy) in square.items():
        nodes[nid] = (lon + 0.003 + dx, lat + dy, {})
    for nid, (dx, dy) in square.items():
        nodes[nid + 10] = (lon + 0.006 + dx, lat + dy, {})

    ways = {
        10: ([1, 2, 3], {"highway": "footway", "footway": "sidewalk"}),
        11: ([3, 4], {"highway": "steps", "step_count": "12"}),
        12: ([4, 5], {"highway": "motorway"}),
        13: ([20, 21], {"highway": "residential"}),
        14: ([40, 41, 42, 43, 40], {"leisure": "park", "name": "Square"}),
        15: ([50, 51, 52, 53, 50], {}),
        16: ([5, 6], {"highway": "footway"}),
    }
    with osmium.SimpleWriter(str(path)) as writer:
        for nid in sorted(nodes):
            x, y, tags = nodes[nid]
            writer.add_node(Node(id=nid, location=(x, y), tags=tags, version=1))
        for wid in sorted(ways):
            refs, tags = ways[wid]
            writer.add_way(Way(id=wid, nodes=refs, tags=tags, version=1))
        writer.add_relation(
            Relation(
                id=100,
                members=[("w", 15, "outer")],
                tags={"type": "multipolygon", "leisure": "park", "name": "Parc R"},
                version=1,
            )
        )


T0 = datetime(2026, 12, 19, 9, 0, tzinfo=UTC)


@pytest.fixture
def conn():
    with db.connect() as connection:
        connection.execute("CREATE SCHEMA IF NOT EXISTS test_raw")
        connection.commit()
        yield connection
        connection.rollback()
        connection.execute("DROP SCHEMA IF EXISTS test_raw CASCADE")
        connection.execute("DROP SCHEMA IF EXISTS test_osm_import CASCADE")
        connection.execute("DELETE FROM raw._loads WHERE source = 'test_osm'")
        connection.commit()


@pytest.fixture
def loaded(conn, tmp_path):
    pbf = tmp_path / "tiny.osm.pbf"
    make_pbf(pbf)
    raw_store.write_snapshot(
        tmp_path, "test_osm", "tiny.osm.pbf", [pbf.read_bytes()], url="u", fetched_at=T0
    )
    result = osm.load_latest(
        conn,
        tmp_path,
        db.settings(),
        source="test_osm",
        bbox=BBOX,
        min_rows=TINY_MIN_ROWS,
        import_schema="test_osm_import",
        target_schema="test_raw",
    )
    return result, tmp_path


def _q(conn, query):
    return conn.execute(query).fetchall()


@pytest.mark.db
@needs_osm2pgsql
def test_ways_kept_and_dropped(conn, loaded):
    result, _ = loaded
    assert result.status == "loaded"

    ways = dict(_q(conn, "SELECT way_id, tags->>'highway' FROM test_raw.osm_ways"))
    assert ways == {10: "footway", 11: "steps", 16: "footway"}  # no motorway, nothing in Lyon


@pytest.mark.db
@needs_osm2pgsql
def test_border_way_is_kept_whole(conn, loaded):
    # The node list and the geometry describe the same points for every way
    mismatched = _q(
        conn,
        "SELECT way_id FROM test_raw.osm_ways WHERE cardinality(nodes) <> ST_NPoints(geom)",
    )
    assert mismatched == []
    assert _q(conn, "SELECT nodes FROM test_raw.osm_ways WHERE way_id = 16") == [([5, 6],)]


@pytest.mark.db
@needs_osm2pgsql
def test_stroller_nodes(conn, loaded):
    nodes = _q(conn, "SELECT node_id, tags FROM test_raw.osm_nodes ORDER BY node_id")
    assert [n for n, _ in nodes] == [2, 3]
    assert nodes[0][1]["kerb"] == "lowered"


@pytest.mark.db
@needs_osm2pgsql
def test_places_points_polygons_and_relations(conn, loaded):
    places = _q(
        conn,
        # ST_Dimension 0 = point, 2 = area. osm2pgsql stores a one-ring multipolygon
        # relation as a plain POLYGON, so the exact type is not part of the contract.
        "SELECT osm_type, osm_id, kind, ST_Dimension(geom), ST_SRID(geom) "
        "FROM test_raw.osm_places ORDER BY osm_type, osm_id",
    )
    assert places == [
        ("N", 30, "cafe", 0, 4326),
        ("R", 100, "park", 2, 4326),
        ("W", 14, "park", 2, 4326),
    ]


@pytest.mark.db
@needs_osm2pgsql
def test_unchanged_extract_is_skipped_and_import_schema_is_gone(conn, loaded):
    _, root = loaded
    again = osm.load_latest(
        conn,
        root,
        db.settings(),
        source="test_osm",
        bbox=BBOX,
        min_rows=TINY_MIN_ROWS,
        import_schema="test_osm_import",
        target_schema="test_raw",
    )
    assert again.status == "skipped"
    assert _q(conn, "SELECT to_regnamespace('test_osm_import')") == [(None,)]


@pytest.mark.db
@needs_osm2pgsql
def test_failed_audit_keeps_the_previous_tables(conn, loaded):
    _, root = loaded
    with pytest.raises(LoadAuditError, match="osm_ways"):
        osm.load_latest(
            conn,
            root,
            db.settings(),
            force=True,
            source="test_osm",
            bbox=BBOX,
            min_rows={"osm_ways": 10_000, "osm_nodes": 1, "osm_places": 1},
            import_schema="test_osm_import",
            target_schema="test_raw",
        )
    assert _q(conn, "SELECT count(*) FROM test_raw.osm_ways") == [(3,)]
