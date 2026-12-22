"""Run dbt with the project's settings, and release the marts atomically.

    python -m stroller_buddy.transform build                 # dev: build in place
    python -m stroller_buddy.transform build --select staging
    python -m stroller_buddy.transform release               # what the DAG runs

Why a wrapper instead of calling `dbt` directly:
- it loads .env first, so dbt sees the same SB_DB_* values as the Python loaders;
- --project-dir / --profiles-dir are always right, whatever folder you run it from;
- the DAG calls it exactly like the other `python -m stroller_buddy...` commands.

release = write-audit-publish for the whole marts schema (Hive did the same with a
DuckDB file): dbt builds and tests every model with marts redirected to marts__build;
only if that passes is marts__build swapped in for marts in one transaction. The API
sees the old marts or the new marts, never a half-built one.
"""

from __future__ import annotations

import json
import sys

from psycopg import sql

from stroller_buddy import db
from stroller_buddy.profiling import repo_root

LIVE = "marts"
BUILD = "marts__build"
OLD = "marts__old"
# Tables the API reads: they must exist and hold rows before a release goes live
REQUIRED_TABLES = ("places", "station_access", "walk_edges", "walk_vertices")


class ReleaseError(RuntimeError):
    """The new marts are not published; the live ones are untouched."""


def dbt_args(argv: list[str]) -> list[str]:
    project = str(repo_root() / "dbt")
    # dbt reads its flags after the subcommand: build --project-dir ... --select ...
    if not argv:
        argv = ["build"]
    return [*argv, "--project-dir", project, "--profiles-dir", project]


def run(argv: list[str]) -> bool:
    try:
        from dbt.cli.main import dbtRunner
    except ModuleNotFoundError as exc:
        raise ModuleNotFoundError(
            "dbt is not installed in this environment: run .\\scripts\\setup_env.ps1"
        ) from exc

    try:
        db.load_dotenv(repo_root() / ".env")
    except FileNotFoundError:
        pass
    result = dbtRunner().invoke(dbt_args(argv))
    return bool(result.success)


def publish(
    conn,
    *,
    build: str = BUILD,
    live: str = LIVE,
    required: tuple[str, ...] = REQUIRED_TABLES,
    lock_timeout: str = "30s",
) -> dict[str, int]:
    """Audit the build schema, then swap it in for the live one in one transaction."""
    rows = {}
    for table in required:
        exists = conn.execute("SELECT to_regclass(%s)", (f"{build}.{table}",)).fetchone()[0]
        if exists is None:
            raise ReleaseError(f"{build}.{table} was not built")
        rows[table] = conn.execute(
            sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(build, table))
        ).fetchone()[0]
        if rows[table] == 0:
            raise ReleaseError(f"{build}.{table} is empty")

    has_live = conn.execute("SELECT to_regnamespace(%s)", (live,)).fetchone()[0] is not None
    with conn.transaction():
        # Readers holding a lock on the live tables (an open transaction in a notebook,
        # the API...) would make the swap wait forever: give up instead, the next run
        # retries, and the live marts stay as they are.
        conn.execute(sql.SQL("SET LOCAL lock_timeout = {}").format(sql.Literal(lock_timeout)))
        conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(OLD)))
        if has_live:
            conn.execute(
                sql.SQL("ALTER SCHEMA {} RENAME TO {}").format(
                    sql.Identifier(live), sql.Identifier(OLD)
                )
            )
        conn.execute(
            sql.SQL("ALTER SCHEMA {} RENAME TO {}").format(
                sql.Identifier(build), sql.Identifier(live)
            )
        )
        conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(OLD)))
    return rows


def release(extra: list[str] | None = None) -> dict[str, int]:
    """dbt build into marts__build (models + tests), then publish. Raises on any failure."""
    cfg = db.settings()
    with db.connect(cfg) as conn:
        conn.autocommit = True
        # A failed earlier release leaves marts__build behind for inspection: start clean
        conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(BUILD)))

    if not run(["build", "--vars", json.dumps({"marts_schema": BUILD}), *(extra or [])]):
        raise ReleaseError("dbt build failed: live marts untouched, see the dbt log above")

    with db.connect(cfg) as conn:
        conn.autocommit = True
        return publish(conn)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args[:1] == ["release"]:
        try:
            rows = release(args[1:])
        except ReleaseError as exc:
            print(f"[FAIL] release: {exc}", file=sys.stderr)
            return 1
        for table, n in rows.items():
            print(f"[ OK ] {LIVE}.{table}: {n:,} rows released")
        return 0
    return 0 if run(args) else 1


if __name__ == "__main__":
    raise SystemExit(main())
