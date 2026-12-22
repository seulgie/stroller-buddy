"""Load the newest raw snapshot of each file source into the `raw` schema.

Usage:
    python -m stroller_buddy.load.raw paris_toilets insee_iris_pop
    python -m stroller_buddy.load.raw --all
    python -m stroller_buddy.load.raw --all --force   # reload even if unchanged

A snapshot whose sha256 was already loaded is skipped: the table already holds it.
GTFS and OSM have their own loaders (they are not one file -> one table).
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from stroller_buddy import db
from stroller_buddy.ingest import raw_store
from stroller_buddy.load.pg_copy import last_loaded_sha256, replace_table


def read_geojson(path: Path):
    import geopandas as gpd

    gdf = gpd.read_file(path)
    if gdf.crs is None:  # GeoJSON is WGS84 by definition (RFC 7946)
        gdf = gdf.set_crs(4326)
    return gdf


def read_parquet(path: Path) -> pd.DataFrame:
    return pd.read_parquet(path)


@dataclass(frozen=True)
class RawTable:
    table: str
    reader: Callable[[Path], pd.DataFrame]


RAW_TABLES: dict[str, RawTable] = {
    "paris_green_spaces": RawTable("paris_green_spaces", read_geojson),
    "paris_cool_islands": RawTable("paris_cool_islands", read_geojson),
    "paris_toilets": RawTable("paris_toilets", read_geojson),
    "paris_arrondissements": RawTable("paris_arrondissements", read_geojson),
    "insee_iris_pop": RawTable("insee_iris_pop", read_parquet),
}


@dataclass(frozen=True)
class LoadResult:
    source: str
    status: str  # loaded | skipped
    rows: int
    snapshot: str


def load_source(conn, name: str, raw_root: Path, force: bool = False) -> LoadResult:
    spec = RAW_TABLES[name]
    snap = raw_store.latest_snapshot(raw_root, name)
    if snap is None:
        raise FileNotFoundError(f"no snapshot for {name!r}: run fetch_raw {name} first")
    sha = snap.manifest["sha256"]

    if not force and last_loaded_sha256(conn, name) == sha:
        return LoadResult(name, "skipped", 0, snap.path.name)

    frame = spec.reader(snap.file)
    rows = replace_table(
        conn, "raw", spec.table, frame, source=name, snapshot=snap.path.name, sha256=sha
    )
    return LoadResult(name, "loaded", rows, snap.path.name)


def main(argv: list[str] | None = None) -> int:
    from stroller_buddy.profiling import repo_root

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("sources", nargs="*", choices=sorted(RAW_TABLES), metavar="SOURCE")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--force", action="store_true", help="reload unchanged snapshots")
    args = parser.parse_args(argv)

    names = sorted(RAW_TABLES) if args.all else args.sources
    if not names:
        parser.error(f"give a source or --all. Known: {', '.join(sorted(RAW_TABLES))}")

    raw_root = repo_root() / "data" / "raw"
    failed = []
    with db.connect() as conn:
        for name in names:
            try:
                result = load_source(conn, name, raw_root, force=args.force)
            except Exception as exc:  # report every source, fail at the end
                print(f"[FAIL] {name}: {exc}", file=sys.stderr)
                failed.append(name)
                continue
            if result.status == "skipped":
                print(f"[SKIP] {name}: {result.snapshot} already loaded")
            else:
                print(f"[ OK ] {name}: {result.rows:,} rows -> raw.{RAW_TABLES[name].table}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
