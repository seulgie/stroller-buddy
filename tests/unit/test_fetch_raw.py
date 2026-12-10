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
    def __init__(self, url, body=b"", json_doc=None):
        self.url = url
        self._body = body
        self._json = json_doc
        self.headers = {"Content-Type": "application/octet-stream"}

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

    def get(self, url, **kwargs):
        self.requested.append(url)
        return self.routes[url]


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

    snap = fetch_raw.fetch("osm_idf", tmp_path, session, now=T0)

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


# --- CLI ------------------------------------------------------------------------------


def test_all_skips_disabled_sources(monkeypatch, tmp_path, capsys):
    fetched = []

    def fake_fetch(name, root, session):
        fetched.append(name)
        return raw_store.Snapshot(path=tmp_path, file=tmp_path / name, manifest={"bytes": 0})

    monkeypatch.setattr(fetch_raw, "fetch", fake_fetch)
    assert fetch_raw.main(["--all", "--root", str(tmp_path)]) == 0

    assert "lifts_csv" not in fetched
    assert "gtfs" in fetched
    assert "[SKIP] lifts_csv" in capsys.readouterr().out


def test_naming_a_disabled_source_still_runs_it(monkeypatch, tmp_path):
    fetched = []

    def fake_fetch(name, root, session):
        fetched.append(name)
        return raw_store.Snapshot(path=tmp_path, file=tmp_path / name, manifest={"bytes": 0})

    monkeypatch.setattr(fetch_raw, "fetch", fake_fetch)
    fetch_raw.main(["lifts_csv", "--root", str(tmp_path)])
    assert fetched == ["lifts_csv"]


def test_one_failure_does_not_stop_the_others(monkeypatch, tmp_path):
    def fake_fetch(name, root, session):
        if name == "gtfs":
            raise ConnectionError("boom")
        return raw_store.Snapshot(path=tmp_path, file=tmp_path / name, manifest={"bytes": 0})

    monkeypatch.setattr(fetch_raw, "fetch", fake_fetch)
    assert fetch_raw.main(["gtfs", "paris_toilets", "--root", str(tmp_path)]) == 1
