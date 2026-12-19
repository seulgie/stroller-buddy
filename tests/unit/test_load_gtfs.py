import codecs
import io
import zipfile
from datetime import UTC, datetime

import pytest

from stroller_buddy.ingest import raw_store
from stroller_buddy.load import gtfs
from stroller_buddy.load.pg_copy import LoadAuditError

FEED = {
    "stops.txt": (
        "stop_id,stop_name,stop_lat,stop_lon,location_type,parent_station,wheelchair_boarding\n"
        'IDFM:71940,"Jaurès, Paris",48.882,2.371,1,,0\n'
        "0123,Quai,48.8821,2.3712,0,IDFM:71940,1\n"
    ),
    "routes.txt": "route_id,route_short_name,route_type\nR7B,7B,1\n",
    "trips.txt": "route_id,service_id,trip_id\nR7B,s1,T1\nR7B,s1,T2\n",
    "stop_times.txt": (
        "trip_id,arrival_time,departure_time,stop_id,stop_sequence\n"
        "T1,08:00:00,08:00:00,0123,1\nT2,25:10:00,25:10:00,0123,1\n"
    ),
    "calendar.txt": "service_id,monday,start_date,end_date\ns1,1,20261201,20261231\n",
    "shapes.txt": "shape_id,shape_pt_lat,shape_pt_lon,shape_pt_sequence\nS,48.8,2.3,1\n",
}


def make_zip(files, bom=False):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, text in files.items():
            data = text.encode("utf-8")
            zf.writestr(name, (codecs.BOM_UTF8 + data) if bom else data)
    return buf.getvalue()


# --- unit ------------------------------------------------------------------------------


def test_read_header_strips_bom_and_spaces():
    stream = io.BytesIO(codecs.BOM_UTF8 + b"stop_id, stop_name ,stop_lat\nx,y,z\n")
    assert gtfs.read_header(stream) == ["stop_id", "stop_name", "stop_lat"]
    assert stream.read() == b"x,y,z\n"  # the rest is left for COPY


def test_table_names():
    assert [f.table for f in gtfs.FILES][:4] == [
        "gtfs_stops",
        "gtfs_routes",
        "gtfs_trips",
        "gtfs_stop_times",
    ]


# --- integration (pytest -m db) -------------------------------------------------------

T0 = datetime(2026, 12, 19, 8, 0, tzinfo=UTC)


@pytest.fixture
def conn():
    """Loads go to a separate schema so a test never replaces the real raw.gtfs_* tables."""
    from stroller_buddy import db

    with db.connect() as connection:
        connection.execute("CREATE SCHEMA IF NOT EXISTS test_raw")
        connection.commit()
        yield connection
        connection.rollback()
        connection.execute("DROP SCHEMA test_raw CASCADE")
        connection.execute("DELETE FROM raw._loads WHERE target_table LIKE 'test_raw.%'")
        connection.commit()


def _load(conn, tmp_path, files, bom=False, sha="s1"):
    path = tmp_path / f"{sha}.zip"
    path.write_bytes(make_zip(files, bom=bom))
    return gtfs.load_feed(conn, path, snapshot="snap", sha256=sha, schema="test_raw")


def _q(conn, query):
    return conn.execute(query).fetchall()


@pytest.mark.db
def test_feed_is_loaded_as_text(conn, tmp_path):
    rows = _load(conn, tmp_path, FEED, bom=True)

    assert rows == {
        "gtfs_stops": 2,
        "gtfs_routes": 1,
        "gtfs_trips": 2,
        "gtfs_stop_times": 2,
        "gtfs_calendar": 1,
    }
    # ids keep their leading zero, quoted commas survive, times past 24:00 are untouched
    assert _q(conn, "SELECT stop_id, stop_name FROM test_raw.gtfs_stops ORDER BY stop_id") == [
        ("0123", "Quai"),
        ("IDFM:71940", "Jaurès, Paris"),
    ]
    assert ("25:10:00",) in _q(conn, "SELECT arrival_time FROM test_raw.gtfs_stop_times")
    # shapes.txt is not part of the MVP
    assert _q(conn, "SELECT to_regclass('test_raw.gtfs_shapes')") == [(None,)]


@pytest.mark.db
def test_indexes_exist(conn, tmp_path):
    _load(conn, tmp_path, FEED)
    names = {r[0] for r in _q(conn, "SELECT indexname FROM pg_indexes WHERE schemaname='test_raw'")}
    assert {"gtfs_stop_times_stop_id_idx", "gtfs_stop_times_trip_id_idx"} <= names


@pytest.mark.db
def test_broken_feed_keeps_the_previous_feed_whole(conn, tmp_path):
    _load(conn, tmp_path, FEED, sha="s1")

    broken = {**FEED, "stops.txt": "stop_id,stop_lat,stop_lon,location_type\nNEW,1,1,0\n"}
    broken["stop_times.txt"] = "trip_id,stop_id\nT1,NEW\n"  # no stop_sequence column
    with pytest.raises(LoadAuditError, match="stop_sequence"):
        _load(conn, tmp_path, broken, sha="s2")

    # stops were loaded before stop_times failed, but nothing was published
    assert _q(conn, "SELECT count(*) FROM test_raw.gtfs_stops") == [(2,)]
    assert _q(conn, "SELECT to_regclass('test_raw.gtfs_stops__new')") == [(None,)]


@pytest.mark.db
def test_missing_or_empty_required_file_rejects_the_feed(conn, tmp_path):
    no_trips = {k: v for k, v in FEED.items() if k != "trips.txt"}
    with pytest.raises(LoadAuditError, match="trips.txt"):
        _load(conn, tmp_path, no_trips)

    empty_stop_times = {**FEED, "stop_times.txt": "trip_id,stop_id,stop_sequence\n"}
    with pytest.raises(LoadAuditError, match="empty"):
        _load(conn, tmp_path, empty_stop_times)


@pytest.mark.db
def test_load_latest_skips_an_unchanged_feed(conn, tmp_path):
    raw_store.write_snapshot(
        tmp_path, "test_gtfs", "feed.zip", [make_zip(FEED)], url="u", fetched_at=T0
    )

    first = gtfs.load_latest(conn, tmp_path, source="test_gtfs", schema="test_raw")
    second = gtfs.load_latest(conn, tmp_path, source="test_gtfs", schema="test_raw")
    forced = gtfs.load_latest(conn, tmp_path, force=True, source="test_gtfs", schema="test_raw")

    assert first.status == "loaded" and first.rows["gtfs_stop_times"] == 2
    assert second.status == "skipped"
    assert forced.status == "loaded"
