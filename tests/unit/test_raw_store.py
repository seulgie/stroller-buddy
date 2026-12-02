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
