from datetime import UTC, datetime

import pytest

from stroller_buddy.ingest import fetch_raw, raw_store

T0 = datetime(2026, 12, 9, 17, 0, tzinfo=UTC)

GEOFABRIK_INDEX = {
    "type": "FeatureCollection",
    "features": [
        {"properties": {"id": "france", "name": "France", "urls": {"pbf": "https://g/france.pbf"}}},
        {
            "properties": {
                "id": "ile-de-france",
                "parent": "france",
                "name": "Île-de-France",
                "urls": {"pbf": "https://g/europe/france/ile-de-france-latest.osm.pbf"},
            }
        },
        {"properties": {"id": "alsace", "parent": "france", "name": "Alsace", "urls": {}}},
    ],
}


class FakeResponse:
    def __init__(self, url, body=b"", json_doc=None, status_code=200, headers=None):
        self.url = url
        self._body = body
        self._json = json_doc
        self.status_code = status_code
        self.headers = {"Content-Type": "application/octet-stream", **(headers or {})}

    def raise_for_status(self):
        pass

    def json(self):
        return self._json

    def iter_content(self, chunk_size):
        yield self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeSession:
    """Serves canned responses by URL and records every requested URL."""

    def __init__(self, routes):
        self.routes = routes
        self.requested = []
        self.sent_headers = []

    def get(self, url, **kwargs):
        self.requested.append(url)
        self.sent_headers.append(kwargs.get("headers") or {})
        route = self.routes[url]
        return route(kwargs.get("headers") or {}) if callable(route) else route


# --- registry invariants --------------------------------------------------------


def test_every_source_checks_its_content():
    # Lesson from the empty lift export: "not empty" alone is not an audit.
    for name, src in fetch_raw.SOURCES.items():
        assert src.validate is not raw_store.non_empty, name


def test_source_needs_exactly_one_way_to_get_its_url():
    with pytest.raises(ValueError):
        fetch_raw.HttpSource(filename="x", validate=raw_store.non_empty)
    with pytest.raises(ValueError):
        fetch_raw.HttpSource(
            filename="x", validate=raw_store.non_empty, url="u", resolve_url=lambda s: "u"
        )


# --- Geofabrik lookup ------------------------------------------------------------


@pytest.mark.parametrize("region", ["ile-de-france", "Île-de-France", "ILE DE FRANCE"])
def test_geofabrik_lookup_by_id_or_name(region):
    session = FakeSession({fetch_raw.GEOFABRIK_INDEX: FakeResponse("", json_doc=GEOFABRIK_INDEX)})
    url = fetch_raw.geofabrik_pbf_url(region)(session)
    assert url == "https://g/europe/france/ile-de-france-latest.osm.pbf"


def test_geofabrik_unknown_region_lists_candidates():
    session = FakeSession({fetch_raw.GEOFABRIK_INDEX: FakeResponse("", json_doc=GEOFABRIK_INDEX)})
    with pytest.raises(LookupError, match="alsace"):
        fetch_raw.geofabrik_pbf_url("bretagne")(session)


def test_fetch_downloads_the_resolved_url(tmp_path):
    pbf_url = "https://g/europe/france/ile-de-france-latest.osm.pbf"
    pbf_body = b"\x00\x00\x00\x0d\n\tOSMHeader" + b"\x00" * 20
    session = FakeSession(
        {
            fetch_raw.GEOFABRIK_INDEX: FakeResponse("", json_doc=GEOFABRIK_INDEX),
            pbf_url: FakeResponse(pbf_url, body=pbf_body),
        }
    )

    snap = fetch_raw.fetch("osm_idf", tmp_path, session, now=T0).snapshot

    assert session.requested == [fetch_raw.GEOFABRIK_INDEX, pbf_url]
    assert snap.manifest["url"] == pbf_url
    assert snap.file.read_bytes() == pbf_body


def test_fetch_rejects_a_non_pbf_file(tmp_path):
    pbf_url = "https://g/europe/france/ile-de-france-latest.osm.pbf"
    session = FakeSession(
        {
            fetch_raw.GEOFABRIK_INDEX: FakeResponse("", json_doc=GEOFABRIK_INDEX),
            pbf_url: FakeResponse(pbf_url, body=b"<html>maintenance</html>"),
        }
    )
    with pytest.raises(raw_store.SnapshotValidationError):
        fetch_raw.fetch("osm_idf", tmp_path, session, now=T0)
    assert raw_store.list_snapshots(tmp_path, "osm_idf") == []


def _new(tmp_path, name):
    snap = raw_store.Snapshot(path=tmp_path, file=tmp_path / name, manifest={"bytes": 0})
    return fetch_raw.FetchResult("new", snap)


# --- CLI ------------------------------------------------------------------------------


def test_all_skips_disabled_sources(monkeypatch, tmp_path, capsys):
    fetched = []

    def fake_fetch(name, root, session):
        fetched.append(name)
        return _new(tmp_path, name)

    monkeypatch.setattr(fetch_raw, "fetch", fake_fetch)
    assert fetch_raw.main(["--all", "--root", str(tmp_path)]) == 0

    assert "lifts_csv" not in fetched
    assert "gtfs" in fetched
    assert "[SKIP] lifts_csv" in capsys.readouterr().out


def test_naming_a_disabled_source_still_runs_it(monkeypatch, tmp_path):
    fetched = []

    def fake_fetch(name, root, session):
        fetched.append(name)
        return _new(tmp_path, name)

    monkeypatch.setattr(fetch_raw, "fetch", fake_fetch)
    fetch_raw.main(["lifts_csv", "--root", str(tmp_path)])
    assert fetched == ["lifts_csv"]


def test_one_failure_does_not_stop_the_others(monkeypatch, tmp_path):
    def fake_fetch(name, root, session):
        if name == "gtfs":
            raise ConnectionError("boom")
        return _new(tmp_path, name)

    monkeypatch.setattr(fetch_raw, "fetch", fake_fetch)
    assert fetch_raw.main(["gtfs", "paris_toilets", "--root", str(tmp_path)]) == 1


# --- incremental download ---------------------------------------------------------------

GTFS_URL = fetch_raw.SOURCES["gtfs"].url


def _zip(stops="stop_id\nA\n"):
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name in ("stops.txt", "routes.txt", "trips.txt"):
            zf.writestr(name, stops if name == "stops.txt" else "id\n1\n")
    return buf.getvalue()


def _server(body, etag='"v1"'):
    """A GTFS server that honours If-None-Match like a real one."""

    def respond(headers):
        if headers.get("If-None-Match") == etag:
            return FakeResponse(GTFS_URL, status_code=304)
        return FakeResponse(GTFS_URL, body=body, headers={"ETag": etag})

    return respond


def test_304_means_no_download_and_no_new_snapshot(tmp_path):
    session = FakeSession({GTFS_URL: _server(_zip())})
    first = fetch_raw.fetch("gtfs", tmp_path, session, now=T0)
    second = fetch_raw.fetch("gtfs", tmp_path, session, now=T0.replace(hour=18))

    assert first.status == "new"
    assert second.status == "unchanged"
    assert second.snapshot.path == first.snapshot.path
    assert session.sent_headers[1] == {"If-None-Match": '"v1"'}
    assert len(raw_store.list_snapshots(tmp_path, "gtfs")) == 1


def test_same_bytes_without_etag_are_not_stored_twice(tmp_path):
    body = _zip()
    session = FakeSession({GTFS_URL: FakeResponse(GTFS_URL, body=body)})  # no ETag, never 304

    fetch_raw.fetch("gtfs", tmp_path, session, now=T0)
    again = fetch_raw.fetch("gtfs", tmp_path, session, now=T0.replace(hour=18))

    assert again.status == "unchanged"
    assert len(raw_store.list_snapshots(tmp_path, "gtfs")) == 1
    assert list((tmp_path / "gtfs").glob(".tmp-*")) == []


def test_changed_content_makes_a_new_snapshot(tmp_path):
    fetch_raw.fetch(
        "gtfs", tmp_path, FakeSession({GTFS_URL: _server(_zip("stop_id\nA\n"), '"v1"')}), now=T0
    )
    result = fetch_raw.fetch(
        "gtfs",
        tmp_path,
        FakeSession({GTFS_URL: _server(_zip("stop_id\nB\n"), '"v2"')}),
        now=T0.replace(hour=18),
    )
    assert result.status == "new"
    assert len(raw_store.list_snapshots(tmp_path, "gtfs")) == 2


def test_conditional_headers_only_for_the_same_url(tmp_path):
    snap = raw_store.Snapshot(
        path=tmp_path,
        file=tmp_path / "f",
        manifest={
            "url": "https://a",
            "etag": '"x"',
            "last_modified": "Sat, 19 Dec 2026 08:00:00 GMT",
        },
    )
    assert fetch_raw.conditional_headers(snap, "https://a") == {
        "If-None-Match": '"x"',
        "If-Modified-Since": "Sat, 19 Dec 2026 08:00:00 GMT",
    }
    assert fetch_raw.conditional_headers(snap, "https://b") == {}
    assert fetch_raw.conditional_headers(None, "https://a") == {}


def test_old_gtfs_snapshots_are_pruned(tmp_path):
    for hour, stops in enumerate(["A", "B", "C", "D"], start=6):
        session = FakeSession({GTFS_URL: FakeResponse(GTFS_URL, body=_zip(f"stop_id\n{stops}\n"))})
        result = fetch_raw.fetch("gtfs", tmp_path, session, now=T0.replace(hour=hour))

    kept = [p.name for p in raw_store.list_snapshots(tmp_path, "gtfs")]
    assert kept == [f"fetched_at=20261209T{h:02d}0000Z" for h in (7, 8, 9)]
    assert [p.name for p in result.pruned] == ["fetched_at=20261209T060000Z"]


def test_weather_keeps_every_snapshot():
    # The weather loader loads every snapshot not loaded yet: pruning could lose data
    assert fetch_raw.SOURCES["weather_paris"].keep is None
