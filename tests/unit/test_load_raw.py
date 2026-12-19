import json
from datetime import UTC, datetime

import geopandas as gpd
import pandas as pd
import psycopg
import pytest
import shapely
from shapely.geometry import Point

from stroller_buddy.ingest import raw_store
from stroller_buddy.load import pg_copy
from stroller_buddy.load import raw as load_raw

# --- unit: names, types, conversions (no database) -----------------------------------


def test_sanitize_columns():
    names = ["Code IRIS", "nom_ev", "2023 pop", "Code-IRIS", "", "geo_point_2d"]
    assert pg_copy.sanitize_columns(names) == [
        "code_iris",
        "nom_ev",
        "c_2023_pop",
        "code_iris_1",
        "col",
        "geo_point_2d",
    ]


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ([1, 2], "bigint"),
        ([1.5, None], "double precision"),
        ([True, False], "boolean"),
        (["a", None], "text"),
        ([{"lon": 2.3, "lat": 48.8}, None], "jsonb"),
        ([pd.Timestamp("2026-12-01", tz="UTC")], "timestamptz"),
    ],
)
def test_pg_type(values, expected):
    assert pg_copy.pg_type(pd.Series(values)) == expected


def test_prepare_geometry_becomes_ewkb_with_srid_4326():
    gdf = gpd.GeoDataFrame(
        {"Nom": ["a"], "geo_point_2d": [{"lon": 2.38, "lat": 48.88}]},
        geometry=[Point(2.38, 48.88)],
        crs=4326,
    )
    prepared = pg_copy.prepare(gdf)

    assert prepared.columns == [
        ("nom", "text"),
        ("geo_point_2d", "jsonb"),
        ("geometry", pg_copy.GEOMETRY_TYPE),
    ]
    ewkb = prepared.frame.loc[0, "geometry"]
    assert shapely.get_srid(shapely.from_wkb(ewkb)) == 4326
    assert json.loads(prepared.frame.loc[0, "geo_point_2d"]) == {"lon": 2.38, "lat": 48.88}


def test_prepare_reprojects_to_4326():
    gdf = gpd.GeoDataFrame({"a": [1]}, geometry=[Point(652000, 6865000)], crs=2154)
    point = shapely.from_wkb(pg_copy.prepare(gdf).frame.loc[0, "geometry"])
    assert 2.0 < point.x < 2.7 and 48.5 < point.y < 49.2  # somewhere in Paris


def test_prepare_does_not_modify_input():
    gdf = gpd.GeoDataFrame({"Nom": ["a"]}, geometry=[Point(2.38, 48.88)], crs=4326)
    pg_copy.prepare(gdf)
    assert list(gdf.columns) == ["Nom", "geometry"]


def test_prepare_missing_nested_value_is_null_not_nan_text():
    # Real case: Paris green spaces `geom_x_y` is a dict on most rows and NaN on a few
    df = pd.DataFrame({"geom_x_y": [{"lon": 2.38, "lat": 48.88}, float("nan"), None]})
    prepared = pg_copy.prepare(df)

    assert prepared.columns == [("geom_x_y", "jsonb")]
    values = prepared.frame["geom_x_y"].tolist()
    assert values[0] == '{"lon": 2.38, "lat": 48.88}'
    assert [pg_copy._clean(v) for v in values[1:]] == [None, None]  # NULL in COPY, not "NaN"


@pytest.mark.parametrize("missing", [None, float("nan"), pd.NA, pd.NaT])
def test_missing_values_become_null(missing):
    assert pg_copy._clean(missing) is None


def test_every_raw_source_is_a_fetch_source():
    from stroller_buddy.ingest.fetch_raw import SOURCES

    assert set(load_raw.RAW_TABLES) <= set(SOURCES)


# --- integration: real database (pytest -m db) ----------------------------------------

T0 = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)


@pytest.fixture
def conn(monkeypatch):
    """Real database; tests only ever touch raw.test_* tables and test_* sources."""
    from stroller_buddy import db

    monkeypatch.setitem(
        load_raw.RAW_TABLES, "test_geo", load_raw.RawTable("test_geo", load_raw.read_geojson)
    )
    monkeypatch.setitem(
        load_raw.RAW_TABLES,
        "test_parquet",
        load_raw.RawTable("test_parquet", load_raw.read_parquet),
    )

    with db.connect() as connection:
        yield connection
        connection.rollback()
        for table in ("test_places", "test_geo", "test_parquet"):
            connection.execute(f"DROP TABLE IF EXISTS raw.{table}, raw.{table}__new")
        connection.execute("DELETE FROM raw._loads WHERE source LIKE 'test_%'")
        connection.commit()


def _places(n=3):
    return gpd.GeoDataFrame(
        {"Nom": [f"p{i}" for i in range(n)], "acces_pmr": ["Oui"] * n},
        geometry=[Point(2.38 + i / 1000, 48.88) for i in range(n)],
        crs=4326,
    )


def _count(conn, table):
    return conn.execute(f"SELECT count(*) FROM raw.{table}").fetchone()[0]


@pytest.mark.db
def test_replace_table_loads_geometry_with_index(conn):
    rows = pg_copy.replace_table(
        conn, "raw", "test_places", _places(), source="test_a", snapshot="s1", sha256="aaa"
    )

    assert rows == 3
    srid, gtype = conn.execute(
        "SELECT ST_SRID(geometry), GeometryType(geometry) FROM raw.test_places LIMIT 1"
    ).fetchone()
    assert (srid, gtype) == (4326, "POINT")
    index = conn.execute(
        "SELECT indexdef FROM pg_indexes WHERE schemaname='raw' AND tablename='test_places'"
    ).fetchone()[0]
    assert "gist" in index
    assert pg_copy.last_loaded_sha256(conn, "test_a") == "aaa"


@pytest.mark.db
def test_reload_replaces_rows_and_keeps_history(conn):
    pg_copy.replace_table(
        conn, "raw", "test_places", _places(3), source="test_a", snapshot="s1", sha256="aaa"
    )
    pg_copy.replace_table(
        conn, "raw", "test_places", _places(5), source="test_a", snapshot="s2", sha256="bbb"
    )

    assert _count(conn, "test_places") == 5
    history = conn.execute(
        "SELECT snapshot FROM raw._loads WHERE source='test_a' ORDER BY load_id"
    ).fetchall()
    assert [h[0] for h in history] == ["s1", "s2"]


@pytest.mark.db
def test_failed_load_keeps_the_old_table(conn):
    pg_copy.replace_table(
        conn, "raw", "test_places", _places(3), source="test_a", snapshot="s1", sha256="aaa"
    )

    bad = _places(2).assign(Nom=["ok", "bad\x00byte"])  # PostgreSQL text cannot hold NUL
    with pytest.raises(psycopg.DataError):
        pg_copy.replace_table(
            conn, "raw", "test_places", bad, source="test_a", snapshot="s2", sha256="bbb"
        )

    assert _count(conn, "test_places") == 3
    assert pg_copy.last_loaded_sha256(conn, "test_a") == "aaa"
    leftover = conn.execute("SELECT to_regclass('raw.test_places__new')").fetchone()[0]
    assert leftover is None


@pytest.mark.db
def test_empty_frame_is_never_published(conn):
    with pytest.raises(pg_copy.LoadAuditError):
        pg_copy.replace_table(
            conn, "raw", "test_places", _places(0), source="test_a", snapshot="s1", sha256="x"
        )
    assert conn.execute("SELECT to_regclass('raw.test_places')").fetchone()[0] is None


@pytest.mark.db
def test_load_source_skips_an_unchanged_snapshot(conn, tmp_path):
    geojson = _places(4).to_json().encode()
    raw_store.write_snapshot(tmp_path, "test_geo", "x.geojson", [geojson], url="u", fetched_at=T0)

    first = load_raw.load_source(conn, "test_geo", tmp_path)
    second = load_raw.load_source(conn, "test_geo", tmp_path)
    forced = load_raw.load_source(conn, "test_geo", tmp_path, force=True)

    assert (first.status, first.rows) == ("loaded", 4)
    assert second.status == "skipped"
    assert forced.status == "loaded"
    assert _count(conn, "test_geo") == 4


@pytest.mark.db
def test_load_source_reads_parquet(conn, tmp_path):
    path = tmp_path / "x.parquet"
    pd.DataFrame({"GEO": ["751197501", "751197502"], "OBS_VALUE": [120.0, 95.5]}).to_parquet(path)
    raw_store.write_snapshot(
        tmp_path, "test_parquet", "x.parquet", [path.read_bytes()], url="u", fetched_at=T0
    )

    assert load_raw.load_source(conn, "test_parquet", tmp_path).rows == 2
    cols = conn.execute(
        "SELECT column_name, data_type FROM information_schema.columns "
        "WHERE table_schema='raw' AND table_name='test_parquet' ORDER BY ordinal_position"
    ).fetchall()
    assert cols == [("geo", "text"), ("obs_value", "double precision")]


@pytest.mark.db
def test_nested_column_with_nan_loads(conn):
    gdf = _places(2).assign(geom_x_y=[{"lon": 2.38, "lat": 48.88}, float("nan")])
    pg_copy.replace_table(
        conn, "raw", "test_places", gdf, source="test_a", snapshot="s1", sha256="a"
    )
    nulls = conn.execute("SELECT count(*) FROM raw.test_places WHERE geom_x_y IS NULL").fetchone()
    assert nulls[0] == 1


@pytest.mark.db
def test_tests_never_touch_real_tables():
    # Guard for the fixture above: real source names must not start with test_
    assert not any(name.startswith("test_") for name in load_raw.RAW_TABLES)
