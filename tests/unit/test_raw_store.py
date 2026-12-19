import hashlib
import io
import json
import zipfile
from datetime import UTC, datetime, timedelta

import pytest

from stroller_buddy.ingest import raw_store

T0 = datetime(2026, 11, 29, 9, 30, tzinfo=UTC)


def _write(root, chunks, ts=T0, **kw):
    return raw_store.write_snapshot(
        root, "lifts_csv", "lifts.csv", chunks, url="https://example.test/x", fetched_at=ts, **kw
    )


def test_snapshot_has_file_and_manifest(tmp_path):
    snap = _write(tmp_path, [b"a;b\n", b"1;2\n"])

    assert snap.path.name == "fetched_at=20261129T093000Z"
    assert snap.file.read_bytes() == b"a;b\n1;2\n"
    manifest = json.loads((snap.path / raw_store.MANIFEST_NAME).read_text())
    assert manifest["bytes"] == 8
    assert manifest["sha256"] == hashlib.sha256(b"a;b\n1;2\n").hexdigest()


def test_snapshot_is_immutable(tmp_path):
    _write(tmp_path, [b"v1"])
    with pytest.raises(FileExistsError):
        _write(tmp_path, [b"v2"])
    assert raw_store.latest_snapshot(tmp_path, "lifts_csv").file.read_bytes() == b"v1"


def test_failed_validation_leaves_nothing(tmp_path):
    with pytest.raises(raw_store.SnapshotValidationError):
        _write(tmp_path, [b"<!DOCTYPE html><html>error</html>"], validate=raw_store.looks_like_text)

    assert raw_store.list_snapshots(tmp_path, "lifts_csv") == []
    assert list((tmp_path / "lifts_csv").iterdir()) == []  # no .tmp-* left over


def test_empty_download_is_rejected(tmp_path):
    with pytest.raises(raw_store.SnapshotValidationError):
        _write(tmp_path, [])


def test_crash_mid_stream_leaves_nothing(tmp_path):
    def broken():
        yield b"partial"
        raise ConnectionError("connection reset")

    with pytest.raises(ConnectionError):
        _write(tmp_path, broken())
    assert list((tmp_path / "lifts_csv").iterdir()) == []


def test_latest_snapshot_is_newest(tmp_path):
    _write(tmp_path, [b"old"], ts=T0)
    _write(tmp_path, [b"new"], ts=T0 + timedelta(hours=5))
    assert raw_store.latest_snapshot(tmp_path, "lifts_csv").file.read_bytes() == b"new"


def test_naive_timestamp_is_rejected(tmp_path):
    with pytest.raises(ValueError):
        _write(tmp_path, [b"x"], ts=datetime(2026, 11, 29, 9, 30))


def test_zip_contains(tmp_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("stops.txt", "stop_id\n")
    path = tmp_path / "feed.zip"
    path.write_bytes(buf.getvalue())

    raw_store.zip_contains("stops.txt")(path)
    with pytest.raises(raw_store.SnapshotValidationError, match="trips.txt"):
        raw_store.zip_contains("stops.txt", "trips.txt")(path)


# --- stricter, source-specific validators ---------------------------------


def _file(tmp_path, name, content):
    path = tmp_path / name
    path.write_bytes(content if isinstance(content, bytes) else content.encode())
    return path


def test_min_csv_rows_rejects_header_only_export(tmp_path):
    # Real case: the public IDFM lift export returned only its header line
    header_only = _file(tmp_path, "lifts.csv", "ZdcId;liftId;liftStatus\n")
    with pytest.raises(raw_store.SnapshotValidationError, match="0 data rows"):
        raw_store.min_csv_rows(1)(header_only)


def test_min_csv_rows_ignores_blank_lines(tmp_path):
    path = _file(tmp_path, "a.csv", "a;b\n1;2\n\n3;4\n\n")
    raw_store.min_csv_rows(2)(path)
    with pytest.raises(raw_store.SnapshotValidationError):
        raw_store.min_csv_rows(3)(path)


def test_min_geojson_features_rejects_empty_collection(tmp_path):
    # Real case: the public IDFM lift GeoJSON export
    empty = _file(tmp_path, "lifts.json", '{"type":"FeatureCollection","features":[]}')
    with pytest.raises(raw_store.SnapshotValidationError, match="0 features"):
        raw_store.min_geojson_features(1)(empty)


def test_min_geojson_features_accepts_enough_features(tmp_path):
    feature = {"type": "Feature", "geometry": None, "properties": {}}
    doc = {"type": "FeatureCollection", "features": [feature] * 3}
    raw_store.min_geojson_features(3)(_file(tmp_path, "ok.geojson", json.dumps(doc)))


@pytest.mark.parametrize(
    "content",
    ["not json at all", '{"type": "Feature"}', "[1, 2, 3]"],
)
def test_min_geojson_features_rejects_non_collections(tmp_path, content):
    with pytest.raises(raw_store.SnapshotValidationError):
        raw_store.min_geojson_features(1)(_file(tmp_path, "bad.geojson", content))


def test_magic_bytes(tmp_path):
    parquet = _file(tmp_path, "a.parquet", b"PAR1....")
    zipped = _file(tmp_path, "a.zip", b"PK\x03\x04....")
    check = raw_store.magic_bytes(b"PAR1", b"PK\x03\x04")
    check(parquet)
    check(zipped)
    with pytest.raises(raw_store.SnapshotValidationError):
        check(_file(tmp_path, "a.html", b"<html>"))


def test_all_of_stops_at_first_failure(tmp_path):
    calls = []

    def ok(path):
        calls.append("ok")

    def boom(path):
        raise raw_store.SnapshotValidationError("boom")

    def never(path):
        calls.append("never")

    with pytest.raises(raw_store.SnapshotValidationError):
        raw_store.all_of(ok, boom, never)(_file(tmp_path, "x", b"x"))
    assert calls == ["ok"]


def test_is_osm_pbf(tmp_path):
    pbf = _file(tmp_path, "a.osm.pbf", b"\x00\x00\x00\x0d\n\tOSMHeader\x18\x9c\x01")
    raw_store.is_osm_pbf(pbf)
    with pytest.raises(raw_store.SnapshotValidationError):
        raw_store.is_osm_pbf(_file(tmp_path, "b.osm.pbf", b"<html>"))


def test_unchanged_content_writes_nothing(tmp_path):
    first = _write(tmp_path, [b"same"])
    with pytest.raises(raw_store.UnchangedContent):
        _write(
            tmp_path, [b"same"], ts=T0 + timedelta(hours=1), unless_sha256=first.manifest["sha256"]
        )
    assert len(raw_store.list_snapshots(tmp_path, "lifts_csv")) == 1
    assert list((tmp_path / "lifts_csv").glob(".tmp-*")) == []


def test_prune_keeps_the_newest(tmp_path):
    for h in range(4):
        _write(tmp_path, [f"v{h}".encode()], ts=T0 + timedelta(hours=h))
    removed = raw_store.prune_snapshots(tmp_path, "lifts_csv", keep=2)

    assert len(removed) == 2
    assert raw_store.latest_snapshot(tmp_path, "lifts_csv").file.read_bytes() == b"v3"
    assert len(raw_store.list_snapshots(tmp_path, "lifts_csv")) == 2
    with pytest.raises(ValueError):
        raw_store.prune_snapshots(tmp_path, "lifts_csv", keep=0)
