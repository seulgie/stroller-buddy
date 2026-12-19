"""Load the newest OSM extract (PBF) into raw.osm_ways / raw.osm_nodes / raw.osm_places.

    python -m stroller_buddy.load.osm            # skips an extract already loaded
    python -m stroller_buddy.load.osm --force

osm2pgsql does the heavy lifting with the Lua style next to this file. It writes into a
scratch schema (osm_import); after an audit, the three tables are moved into `raw` in one
transaction, the same write-audit-publish as the other loaders.

Area: Paris plus a ~1 km buffer, so walks that leave Paris for a few streets still route.
The graph (milestone 4) is built on this area, not on the 19e sample, to avoid
boundary islands.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from psycopg import sql

from stroller_buddy import db
from stroller_buddy.ingest import raw_store
from stroller_buddy.load.pg_copy import LoadAuditError, last_loaded_sha256

SOURCE = "osm_idf"
IMPORT_SCHEMA = "osm_import"
STYLE = Path(__file__).with_name("osm_walk_places.lua")
PARIS_BBOX = (2.21, 48.805, 2.48, 48.912)  # minlon, minlat, maxlon, maxlat

# Minimum rows for a real Paris import, about half of the first real load
# (2026-12-19: 221,672 ways, 145,231 nodes, 10,872 places). A truncated or wrong-region
# extract falls far below; normal OSM growth never does. Tests pass their own values.
PARIS_MIN_ROWS = {"osm_ways": 100_000, "osm_nodes": 70_000, "osm_places": 5_000}


@dataclass(frozen=True)
class OsmLoadResult:
    status: str  # loaded | skipped
    snapshot: str
    rows: dict[str, int]


def find_osm2pgsql() -> str:
    exe = shutil.which("osm2pgsql")
    if exe is None:
        raise FileNotFoundError(
            "osm2pgsql not found: run .\\scripts\\setup_env.ps1 (it is in environment.yml)"
        )
    return exe


def osm2pgsql_command(
    exe: str, pbf: Path, cfg: db.DbSettings, schema: str = IMPORT_SCHEMA
) -> list[str]:
    """Command line only (no password: it goes through PGPASSWORD)."""
    return [
        exe,
        "--create",
        "--output=flex",
        f"--style={STYLE}",
        f"--schema={schema}",
        "--slim",
        "--drop",  # slim tables are only needed during the import
        "--cache=800",
        f"--database={cfg.name}",
        f"--host={cfg.host}",
        f"--port={cfg.port}",
        f"--user={cfg.user}",
        str(pbf),
    ]


def run_osm2pgsql(
    pbf: Path, cfg: db.DbSettings, bbox: tuple[float, ...], schema: str = IMPORT_SCHEMA
) -> None:
    env = {
        **os.environ,
        "PGPASSWORD": cfg.password,
        "SB_OSM_BBOX": ",".join(str(v) for v in bbox),
    }
    cmd = osm2pgsql_command(find_osm2pgsql(), pbf, cfg, schema)
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True)
    if proc.returncode != 0:
        tail = "\n".join((proc.stderr or proc.stdout).strip().splitlines()[-15:])
        raise RuntimeError(f"osm2pgsql failed (exit {proc.returncode}):\n{tail}")


def publish(
    conn,
    *,
    snapshot: str,
    sha256: str,
    min_rows: dict[str, int],
    source: str = SOURCE,
    import_schema: str = IMPORT_SCHEMA,
    target_schema: str = "raw",
) -> dict[str, int]:
    """Audit the import schema, then move its tables into target_schema in one transaction."""
    rows = {}
    with conn.transaction(), conn.cursor() as cur:
        for table, minimum in min_rows.items():
            cur.execute(
                sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(import_schema, table))
            )
            rows[table] = cur.fetchone()[0]
            if rows[table] < minimum:
                raise LoadAuditError(f"{table}: {rows[table]} rows, expected >= {minimum}")

        for table in min_rows:
            cur.execute(
                sql.SQL("DROP TABLE IF EXISTS {}").format(sql.Identifier(target_schema, table))
            )
            cur.execute(
                sql.SQL("ALTER TABLE {} SET SCHEMA {}").format(
                    sql.Identifier(import_schema, table), sql.Identifier(target_schema)
                )
            )
            cur.execute(
                "INSERT INTO raw._loads (source, target_table, snapshot, sha256, row_count) "
                "VALUES (%s, %s, %s, %s, %s)",
                (source, f"{target_schema}.{table}", snapshot, sha256, rows[table]),
            )
        cur.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(import_schema)))
    return rows


def load_latest(
    conn,
    raw_root: Path,
    cfg: db.DbSettings,
    *,
    force: bool = False,
    source: str = SOURCE,
    bbox: tuple[float, ...] = PARIS_BBOX,
    min_rows: dict[str, int] | None = None,
    import_schema: str = IMPORT_SCHEMA,
    target_schema: str = "raw",
) -> OsmLoadResult:
    snap = raw_store.latest_snapshot(raw_root, source)
    if snap is None:
        raise FileNotFoundError(f"no {source} snapshot: run fetch_raw {source} first")
    sha = snap.manifest["sha256"]
    if not force and last_loaded_sha256(conn, source) == sha:
        return OsmLoadResult("skipped", snap.path.name, {})

    # Fresh scratch schema: a failed earlier run must not leave tables behind
    conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(import_schema)))
    conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(import_schema)))
    conn.commit()

    run_osm2pgsql(snap.file, cfg, bbox, import_schema)
    rows = publish(
        conn,
        snapshot=snap.path.name,
        sha256=sha,
        min_rows=min_rows or PARIS_MIN_ROWS,
        source=source,
        import_schema=import_schema,
        target_schema=target_schema,
    )
    return OsmLoadResult("loaded", snap.path.name, rows)


def main(argv: list[str] | None = None) -> int:
    from stroller_buddy.profiling import repo_root

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--force", action="store_true", help="reload an unchanged extract")
    args = parser.parse_args(argv)

    cfg = db.settings()
    try:
        with db.connect(cfg) as conn:
            result = load_latest(conn, repo_root() / "data" / "raw", cfg, force=args.force)
    except Exception as exc:
        print(f"[FAIL] osm: {exc}", file=sys.stderr)
        return 1

    if result.status == "skipped":
        print(f"[SKIP] osm: {result.snapshot} already loaded")
    else:
        for table, n in result.rows.items():
            print(f"[ OK ] raw.{table}: {n:,} rows")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
