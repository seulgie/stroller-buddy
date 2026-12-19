"""Load the newest GTFS snapshot into raw.gtfs_* tables.

    python -m stroller_buddy.load.gtfs            # skips a feed already loaded
    python -m stroller_buddy.load.gtfs --force

Why not pandas: stop_times.txt is ~1 GB / 12 M rows. Each file is streamed from the
zip straight into PostgreSQL COPY, so memory use stays flat whatever the file size.

Why one transaction for all files: a GTFS feed is one consistent set (trips point to
routes, stop_times point to trips and stops). Every table is loaded into <name>__new,
audited, then all of them are swapped together. A failure on stop_times leaves the
previous feed whole, never "new stops with old stop_times".

Raw keeps every column as text, exactly as in the file: ids like '0123' or
'IDFM:463292' must not be turned into numbers. Typing happens in dbt staging.
"""

from __future__ import annotations

import argparse
import codecs
import csv
import io
import sys
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from psycopg import sql

from stroller_buddy import db
from stroller_buddy.ingest import raw_store
from stroller_buddy.load.pg_copy import LoadAuditError, last_loaded_sha256, sanitize_columns

SOURCE = "gtfs"
CHUNK = 1 << 20  # 1 MiB


@dataclass(frozen=True)
class GtfsFile:
    name: str  # file in the zip
    required: bool  # missing or empty -> the whole feed is rejected
    must_have: tuple[str, ...] = ()  # columns that must be in the header
    indexes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def table(self) -> str:
        return "gtfs_" + self.name.removesuffix(".txt")


# shapes.txt (130 MB) and object_codes_extension.txt are not used by the MVP.
FILES = (
    GtfsFile("stops.txt", True, ("stop_id", "stop_lat", "stop_lon", "location_type"), ("stop_id",)),
    GtfsFile("routes.txt", True, ("route_id", "route_type"), ("route_id",)),
    GtfsFile("trips.txt", True, ("trip_id", "route_id", "service_id"), ("trip_id",)),
    GtfsFile(
        "stop_times.txt", True, ("trip_id", "stop_id", "stop_sequence"), ("stop_id", "trip_id")
    ),
    GtfsFile("calendar.txt", False, ("service_id",)),
    GtfsFile("calendar_dates.txt", False, ("service_id", "date")),
    GtfsFile("pathways.txt", False, ("pathway_id", "from_stop_id", "to_stop_id", "pathway_mode")),
)


@dataclass(frozen=True)
class GtfsLoadResult:
    status: str  # loaded | skipped
    snapshot: str
    rows: dict[str, int]


def read_header(stream) -> list[str]:
    """First line of a GTFS file -> column names (UTF-8 BOM and spaces removed)."""
    line = stream.readline()
    if line.startswith(codecs.BOM_UTF8):
        line = line[len(codecs.BOM_UTF8) :]
    names = next(csv.reader(io.StringIO(line.decode("utf-8"))), [])
    return [n.strip() for n in names]


def _copy_file(cur, zf: zipfile.ZipFile, spec: GtfsFile, schema: str) -> int:
    staging = sql.Identifier(schema, f"{spec.table}__new")
    with zf.open(spec.name) as stream:
        header = read_header(stream)
        missing = [c for c in spec.must_have if c not in header]
        if missing:
            raise LoadAuditError(f"{spec.name}: missing columns {missing}")

        columns = sanitize_columns(header)
        col_defs = sql.SQL(", ").join(sql.SQL("{} text").format(sql.Identifier(c)) for c in columns)
        cur.execute(sql.SQL("DROP TABLE IF EXISTS {}").format(staging))
        cur.execute(sql.SQL("CREATE TABLE {} ({})").format(staging, col_defs))

        copy_sql = sql.SQL("COPY {} ({}) FROM STDIN (FORMAT csv)").format(
            staging, sql.SQL(", ").join(sql.Identifier(c) for c in columns)
        )
        with cur.copy(copy_sql) as copy:
            while chunk := stream.read(CHUNK):
                copy.write(chunk)

    cur.execute(sql.SQL("SELECT count(*) FROM {}").format(staging))
    return cur.fetchone()[0]


def load_feed(
    conn,
    zip_path: Path,
    *,
    snapshot: str,
    sha256: str,
    schema: str = "raw",
    source: str = SOURCE,
) -> dict[str, int]:
    """Load every file of FILES that is present, then swap all tables in one go."""
    rows: dict[str, int] = {}
    with zipfile.ZipFile(zip_path) as zf, conn.transaction(), conn.cursor() as cur:
        present = set(zf.namelist())
        for spec in FILES:
            if spec.name not in present:
                if spec.required:
                    raise LoadAuditError(f"feed has no {spec.name}")
                continue
            rows[spec.table] = _copy_file(cur, zf, spec, schema)
            if spec.required and rows[spec.table] == 0:
                raise LoadAuditError(f"{spec.name} is empty")

        # Publish: every table of the feed at once
        for spec in FILES:
            if spec.table not in rows:
                continue
            new, final = f"{spec.table}__new", spec.table
            cur.execute(sql.SQL("DROP TABLE IF EXISTS {}").format(sql.Identifier(schema, final)))
            cur.execute(
                sql.SQL("ALTER TABLE {} RENAME TO {}").format(
                    sql.Identifier(schema, new), sql.Identifier(final)
                )
            )
            for column in spec.indexes:
                cur.execute(
                    sql.SQL("CREATE INDEX {} ON {} ({})").format(
                        sql.Identifier(f"{final}_{column}_idx"),
                        sql.Identifier(schema, final),
                        sql.Identifier(column),
                    )
                )
            cur.execute(
                "INSERT INTO raw._loads (source, target_table, snapshot, sha256, row_count) "
                "VALUES (%s, %s, %s, %s, %s)",
                (source, f"{schema}.{final}", snapshot, sha256, rows[final]),
            )
    return rows


def load_latest(
    conn, raw_root: Path, force: bool = False, *, source: str = SOURCE, schema: str = "raw"
) -> GtfsLoadResult:
    snap = raw_store.latest_snapshot(raw_root, source)
    if snap is None:
        raise FileNotFoundError(f"no {source} snapshot: run fetch_raw {source} first")
    sha = snap.manifest["sha256"]
    if not force and last_loaded_sha256(conn, source) == sha:
        return GtfsLoadResult("skipped", snap.path.name, {})
    rows = load_feed(
        conn, snap.file, snapshot=snap.path.name, sha256=sha, schema=schema, source=source
    )
    return GtfsLoadResult("loaded", snap.path.name, rows)


def main(argv: list[str] | None = None) -> int:
    from stroller_buddy.profiling import repo_root

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--force", action="store_true", help="reload an unchanged feed")
    args = parser.parse_args(argv)

    try:
        with db.connect() as conn:
            result = load_latest(conn, repo_root() / "data" / "raw", force=args.force)
    except Exception as exc:
        print(f"[FAIL] gtfs: {exc}", file=sys.stderr)
        return 1

    if result.status == "skipped":
        print(f"[SKIP] gtfs: {result.snapshot} already loaded")
    else:
        for table, n in result.rows.items():
            print(f"[ OK ] raw.{table}: {n:,} rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
