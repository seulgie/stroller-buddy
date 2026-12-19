"""Append Open-Meteo forecast snapshots to raw.weather_forecast.

    python -m stroller_buddy.load.weather

Unlike the other raw tables, this one is never replaced. Each hourly fetch is a new
forecast for the same hours, and a forecast made at 08:00 for 14:00 is different data
from the one made at 13:00. So rows are keyed by (fetched_at, ts) and only appended.
dbt staging later keeps the newest forecast per hour.

Incremental: every snapshot folder not yet in raw._loads is loaded, oldest first, each in
its own transaction. If the DAG missed a few runs, the next run catches up; running twice
loads nothing new.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from psycopg import sql

from stroller_buddy import db
from stroller_buddy.ingest import raw_store
from stroller_buddy.ingest.fetch_raw import WEATHER_VARIABLES
from stroller_buddy.load.pg_copy import LoadAuditError

SOURCE = "weather_paris"
TABLE = ("raw", "weather_forecast")


def ddl(schema: str, table: str) -> sql.Composed:
    return sql.SQL(
        """
        CREATE TABLE IF NOT EXISTS {} (
            fetched_at                timestamptz NOT NULL,
            ts                        timestamptz NOT NULL,
            temperature_2m            double precision,
            apparent_temperature      double precision,
            precipitation_probability double precision,
            precipitation             double precision,
            weather_code              integer,
            PRIMARY KEY (fetched_at, ts)
        )
        """
    ).format(sql.Identifier(schema, table))


@dataclass(frozen=True)
class WeatherRow:
    fetched_at: datetime
    ts: datetime
    values: tuple


def parse_snapshot(doc: dict, fetched_at: datetime) -> list[WeatherRow]:
    """Open-Meteo JSON -> one row per forecast hour, timestamps in UTC."""
    hourly = doc.get("hourly") or {}
    times = hourly.get("time") or []
    if not times:
        raise LoadAuditError("no hourly.time in the response")
    for var in WEATHER_VARIABLES:
        if len(hourly.get(var) or []) != len(times):
            raise LoadAuditError(f"hourly.{var} does not have {len(times)} values")

    # Times are local to the requested timezone (GMT by default): undo any offset
    offset = timedelta(seconds=doc.get("utc_offset_seconds", 0))
    rows = []
    for i, text in enumerate(times):
        ts = datetime.fromisoformat(text).replace(tzinfo=UTC) - offset
        values = tuple(hourly[var][i] for var in WEATHER_VARIABLES)
        rows.append(WeatherRow(fetched_at, ts, values))
    return rows


def snapshot_time(name: str) -> datetime:
    """'fetched_at=20261219T093000Z' -> aware datetime."""
    stamp = name.removeprefix(raw_store.SNAPSHOT_PREFIX)
    return datetime.strptime(stamp, raw_store.TS_FORMAT).replace(tzinfo=UTC)


def loaded_snapshots(conn, source: str) -> set[str]:
    rows = conn.execute("SELECT snapshot FROM raw._loads WHERE source = %s", (source,))
    return {r[0] for r in rows.fetchall()}


def load_new_snapshots(
    conn, raw_root: Path, *, source: str = SOURCE, table: tuple[str, str] = TABLE
) -> dict[str, int]:
    """Load every snapshot not loaded yet. Returns {snapshot: rows inserted}."""
    schema, name = table
    conn.execute(ddl(schema, name))
    conn.commit()

    done = loaded_snapshots(conn, source)
    columns = ("fetched_at", "ts", *WEATHER_VARIABLES)
    insert = sql.SQL("INSERT INTO {} ({}) VALUES ({}) ON CONFLICT DO NOTHING").format(
        sql.Identifier(schema, name),
        sql.SQL(", ").join(sql.Identifier(c) for c in columns),
        sql.SQL(", ").join(sql.Placeholder() for _ in columns),
    )

    loaded = {}
    for folder in raw_store.list_snapshots(raw_root, source):  # oldest first
        if folder.name in done:
            continue
        manifest = json.loads((folder / raw_store.MANIFEST_NAME).read_text(encoding="utf-8"))
        doc = json.loads((folder / manifest["filename"]).read_text(encoding="utf-8"))
        rows = parse_snapshot(doc, snapshot_time(folder.name))

        with conn.transaction(), conn.cursor() as cur:
            cur.executemany(insert, [(r.fetched_at, r.ts, *r.values) for r in rows])
            cur.execute(
                "INSERT INTO raw._loads (source, target_table, snapshot, sha256, row_count) "
                "VALUES (%s, %s, %s, %s, %s)",
                (source, f"{schema}.{name}", folder.name, manifest["sha256"], len(rows)),
            )
        loaded[folder.name] = len(rows)
    return loaded


def main(argv: list[str] | None = None) -> int:
    from stroller_buddy.profiling import repo_root

    try:
        with db.connect() as conn:
            loaded = load_new_snapshots(conn, repo_root() / "data" / "raw")
    except Exception as exc:
        print(f"[FAIL] weather: {exc}", file=sys.stderr)
        return 1

    if not loaded:
        print("[SKIP] weather: no new snapshot")
    for snapshot, rows in loaded.items():
        print(f"[ OK ] weather: {snapshot} -> {rows} hours")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
