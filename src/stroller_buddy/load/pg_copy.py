"""Load a DataFrame into PostgreSQL with COPY, behind an atomic table swap.

Write-audit-publish, the database version of raw_store.write_snapshot:
  1. write   COPY all rows into <table>__new
  2. audit   row count matches the frame and is not zero
  3. publish drop the old table and rename the new one, in the same transaction

Readers see the old table or the new one, never a half-loaded table. If anything
fails, the transaction rolls back and the old table is untouched.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass

import pandas as pd
from psycopg import sql

GEOMETRY_TYPE = "geometry(Geometry, 4326)"


class LoadAuditError(RuntimeError):
    """Raised when a loaded table fails its checks (nothing is published)."""


# --- column names and types -----------------------------------------------------------


def sanitize_columns(names: list[str]) -> list[str]:
    """'Code IRIS' -> 'code_iris', '2023_pop' -> 'c_2023_pop'; duplicates get a suffix."""
    seen: dict[str, int] = {}
    out = []
    for name in names:
        clean = re.sub(r"[^0-9a-zA-Z]+", "_", str(name)).strip("_").lower() or "col"
        if clean[0].isdigit():
            clean = "c_" + clean
        if clean in seen:
            seen[clean] += 1
            clean = f"{clean}_{seen[clean]}"
        else:
            seen[clean] = 0
        out.append(clean)
    return out


def pg_type(series: pd.Series) -> str:
    dtype = series.dtype
    if pd.api.types.is_bool_dtype(dtype):
        return "boolean"
    if pd.api.types.is_integer_dtype(dtype):
        return "bigint"
    if pd.api.types.is_float_dtype(dtype):
        return "double precision"
    if pd.api.types.is_datetime64_any_dtype(dtype):
        return "timestamptz" if getattr(dtype, "tz", None) else "timestamp"
    if _is_nested(series):
        return "jsonb"
    return "text"


def _is_nested(series: pd.Series) -> bool:
    if series.dtype != object:
        return False
    sample = series.dropna().head(50)
    return any(isinstance(v, dict | list) for v in sample)


@dataclass(frozen=True)
class Prepared:
    frame: pd.DataFrame  # values ready for COPY
    columns: list[tuple[str, str]]  # (name, postgres type)
    geometry_column: str | None


def prepare(df: pd.DataFrame) -> Prepared:
    """Sanitize names, pick types, turn geometry into EWKB hex and nested values into JSON."""
    import geopandas as gpd
    import shapely

    frame = df.copy()
    geom_name = None
    if isinstance(frame, gpd.GeoDataFrame):
        geom_name = frame.geometry.name
        if frame.crs is None or frame.crs.to_epsg() != 4326:
            frame = frame.to_crs(4326)
        geoms = shapely.set_srid(frame.geometry.values, 4326)
        frame = pd.DataFrame(frame.drop(columns=geom_name))
        frame[geom_name] = shapely.to_wkb(geoms, hex=True, include_srid=True)

    new_names = sanitize_columns(list(frame.columns))
    rename = dict(zip(frame.columns, new_names, strict=True))
    frame.columns = new_names
    geom_col = rename[geom_name] if geom_name else None

    columns = []
    for name in frame.columns:
        if name == geom_col:
            columns.append((name, GEOMETRY_TYPE))
            continue
        kind = pg_type(frame[name])
        if kind == "jsonb":
            # Missing rows are float NaN in an object column: NULL, never the text "NaN"
            frame[name] = frame[name].map(lambda v: None if _clean(v) is None else json.dumps(v))
        columns.append((name, kind))
    return Prepared(frame=frame, columns=columns, geometry_column=geom_col)


def _clean(value):
    """pandas missing values (NaN, NaT, pd.NA) -> SQL NULL."""
    if value is None or value is pd.NaT or value is pd.NA:
        return None
    if isinstance(value, float) and math.isnan(value):
        return None
    return value


# --- load ------------------------------------------------------------------------------


def replace_table(
    conn,
    schema: str,
    table: str,
    df: pd.DataFrame,
    *,
    source: str,
    snapshot: str,
    sha256: str,
) -> int:
    """Replace schema.table with the rows of df atomically and log the load. Returns rows."""
    prepared = prepare(df)
    if len(prepared.frame) == 0:
        raise LoadAuditError(f"{source}: refusing to publish an empty table")

    new = f"{table}__new"
    target = sql.Identifier(schema, table)
    staging = sql.Identifier(schema, new)
    col_defs = sql.SQL(", ").join(
        sql.SQL("{} {}").format(sql.Identifier(name), sql.SQL(kind))
        for name, kind in prepared.columns
    )
    col_names = sql.SQL(", ").join(sql.Identifier(name) for name, _ in prepared.columns)

    with conn.transaction(), conn.cursor() as cur:
        # 1. write
        cur.execute(sql.SQL("DROP TABLE IF EXISTS {}").format(staging))
        cur.execute(sql.SQL("CREATE TABLE {} ({})").format(staging, col_defs))
        with cur.copy(sql.SQL("COPY {} ({}) FROM STDIN").format(staging, col_names)) as copy:
            for row in prepared.frame.itertuples(index=False, name=None):
                copy.write_row([_clean(v) for v in row])

        # 2. audit
        cur.execute(sql.SQL("SELECT count(*) FROM {}").format(staging))
        loaded = cur.fetchone()[0]
        if loaded != len(prepared.frame):
            raise LoadAuditError(f"{source}: copied {loaded} rows, expected {len(prepared.frame)}")

        if prepared.geometry_column:
            cur.execute(
                sql.SQL("CREATE INDEX {} ON {} USING gist ({})").format(
                    sql.Identifier(f"{new}_geom_idx"),
                    staging,
                    sql.Identifier(prepared.geometry_column),
                )
            )

        # 3. publish
        cur.execute(sql.SQL("DROP TABLE IF EXISTS {}").format(target))
        cur.execute(sql.SQL("ALTER TABLE {} RENAME TO {}").format(staging, sql.Identifier(table)))
        if prepared.geometry_column:
            cur.execute(
                sql.SQL("ALTER INDEX {} RENAME TO {}").format(
                    sql.Identifier(schema, f"{new}_geom_idx"),
                    sql.Identifier(f"{table}_geom_idx"),
                )
            )
        cur.execute(
            "INSERT INTO raw._loads (source, target_table, snapshot, sha256, row_count) "
            "VALUES (%s, %s, %s, %s, %s)",
            (source, f"{schema}.{table}", snapshot, sha256, loaded),
        )
    return loaded


def last_loaded_sha256(conn, source: str) -> str | None:
    row = conn.execute(
        "SELECT sha256 FROM raw._loads WHERE source = %s ORDER BY loaded_at DESC, load_id DESC "
        "LIMIT 1",
        (source,),
    ).fetchone()
    return row[0] if row else None
