import json
from datetime import UTC, datetime, timedelta

import pytest

from stroller_buddy.ingest import fetch_raw, raw_store
from stroller_buddy.load import weather
from stroller_buddy.load.pg_copy import LoadAuditError

VARS = fetch_raw.WEATHER_VARIABLES


def open_meteo(start="2026-12-19T00:00", hours=24, temp=5.0, offset=0):
    """Same shape as an Open-Meteo hourly response."""
    t0 = datetime.fromisoformat(start)
    times = [(t0 + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M") for h in range(hours)]
    hourly = {"time": times}
    for var in VARS:
        hourly[var] = [temp + h if var == "temperature_2m" else 1 for h in range(hours)]
    hourly["precipitation_probability"][0] = None  # the API returns nulls sometimes
    return {"utc_offset_seconds": offset, "timezone": "GMT", "hourly": hourly}


T0 = datetime(2026, 12, 19, 9, 0, tzinfo=UTC)


# --- unit ------------------------------------------------------------------------------


def test_url_asks_for_every_variable_in_gmt():
    url = fetch_raw.SOURCES["weather_paris"].url
    assert all(var in url for var in VARS)
    assert "timezone" not in url  # default GMT = UTC timestamps


def test_parse_gives_utc_rows_and_keeps_nulls():
    rows = weather.parse_snapshot(open_meteo(hours=3), T0)
    assert [r.ts for r in rows] == [datetime(2026, 12, 19, h, tzinfo=UTC) for h in range(3)]
    assert rows[0].fetched_at == T0
    assert rows[0].values[VARS.index("precipitation_probability")] is None
    assert rows[2].values[VARS.index("temperature_2m")] == 7.0


def test_parse_undoes_a_timezone_offset():
    rows = weather.parse_snapshot(open_meteo(start="2026-12-19T10:00", hours=1, offset=3600), T0)
    assert rows[0].ts == datetime(2026, 12, 19, 9, tzinfo=UTC)


def test_parse_rejects_misaligned_arrays():
    doc = open_meteo(hours=3)
    doc["hourly"]["temperature_2m"].pop()
    with pytest.raises(LoadAuditError, match="temperature_2m"):
        weather.parse_snapshot(doc, T0)


def test_snapshot_time():
    assert weather.snapshot_time("fetched_at=20261219T093000Z") == datetime(
        2026, 12, 19, 9, 30, tzinfo=UTC
    )


def test_validator_rejects_an_error_body(tmp_path):
    path = tmp_path / "w.json"
    path.write_text('{"error": true, "reason": "Parameter hourly is invalid"}')
    with pytest.raises(raw_store.SnapshotValidationError, match="hourly.time"):
        fetch_raw.SOURCES["weather_paris"].validate(path)


# --- integration (pytest -m db) -------------------------------------------------------


@pytest.fixture
def conn():
    from stroller_buddy import db

    with db.connect() as connection:
        connection.execute("CREATE SCHEMA IF NOT EXISTS test_raw")
        connection.commit()
        yield connection
        connection.rollback()
        connection.execute("DROP SCHEMA test_raw CASCADE")
        connection.execute("DELETE FROM raw._loads WHERE source = 'test_weather'")
        connection.commit()


def _snapshot(root, fetched_at, doc):
    raw_store.write_snapshot(
        root, "test_weather", "w.json", [json.dumps(doc).encode()], url="u", fetched_at=fetched_at
    )


def _load(conn, root):
    return weather.load_new_snapshots(
        conn, root, source="test_weather", table=("test_raw", "weather_forecast")
    )


@pytest.mark.db
def test_snapshots_are_appended_and_reruns_load_nothing(conn, tmp_path):
    _snapshot(tmp_path, T0, open_meteo(temp=5.0))
    _snapshot(tmp_path, T0 + timedelta(hours=1), open_meteo(temp=6.0))

    first = _load(conn, tmp_path)
    second = _load(conn, tmp_path)

    assert list(first.values()) == [24, 24]
    assert second == {}
    assert conn.execute("SELECT count(*) FROM test_raw.weather_forecast").fetchone()[0] == 48


@pytest.mark.db
def test_missed_runs_are_caught_up_in_order(conn, tmp_path):
    _snapshot(tmp_path, T0, open_meteo())
    _load(conn, tmp_path)
    for h in (1, 2, 3):  # three runs happened while the loader was down
        _snapshot(tmp_path, T0 + timedelta(hours=h), open_meteo())

    assert list(_load(conn, tmp_path)) == [
        "fetched_at=20261219T100000Z",
        "fetched_at=20261219T110000Z",
        "fetched_at=20261219T120000Z",
    ]


@pytest.mark.db
def test_newest_forecast_per_hour(conn, tmp_path):
    # What dbt staging will do: one row per hour, from the latest fetch
    _snapshot(tmp_path, T0, open_meteo(temp=5.0))
    _snapshot(tmp_path, T0 + timedelta(hours=1), open_meteo(temp=8.0))
    _load(conn, tmp_path)

    temp = conn.execute(
        "SELECT DISTINCT ON (ts) temperature_2m FROM test_raw.weather_forecast "
        "WHERE ts = '2026-12-19 12:00+00' ORDER BY ts, fetched_at DESC"
    ).fetchone()[0]
    assert temp == 8.0 + 12


@pytest.mark.db
def test_a_bad_snapshot_stops_the_run_but_keeps_earlier_ones(conn, tmp_path):
    _snapshot(tmp_path, T0, open_meteo())
    broken = open_meteo()
    broken["hourly"]["weather_code"] = [1]
    _snapshot(tmp_path, T0 + timedelta(hours=1), broken)

    with pytest.raises(LoadAuditError):
        _load(conn, tmp_path)
    assert conn.execute("SELECT count(*) FROM test_raw.weather_forecast").fetchone()[0] == 24
    assert weather.loaded_snapshots(conn, "test_weather") == {"fetched_at=20261219T090000Z"}
