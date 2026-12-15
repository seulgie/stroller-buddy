"""Small helpers shared by the profiling notebooks."""

from __future__ import annotations

import zipfile
from collections.abc import Sequence
from pathlib import Path

import pandas as pd

from stroller_buddy.ingest import raw_store

SAMPLE_AREA_QUERY = "19e Arrondissement, Paris, France"


def repo_root(start: Path | None = None) -> Path:
    """Walk up until pyproject.toml is found, so notebooks work from any folder."""
    here = (start or Path.cwd()).resolve()
    for folder in (here, *here.parents):
        if (folder / "pyproject.toml").exists():
            return folder
    raise FileNotFoundError("pyproject.toml not found above " + str(here))


def raw_file(source: str, root: Path | None = None) -> Path:
    """Newest raw snapshot file of a source. Fails loudly if nothing was fetched."""
    raw_root = (root or repo_root()) / "data" / "raw"
    snap = raw_store.latest_snapshot(raw_root, source)
    if snap is None:
        raise FileNotFoundError(
            f"no snapshot for {source!r}: run python -m stroller_buddy.ingest.fetch_raw {source}"
        )
    return snap.file


def load_sample_area(root: Path | None = None):
    """Paris 19e boundary as a one-row GeoDataFrame in EPSG:4326.

    The first call geocodes it with OSMnx (Nominatim) and saves it to
    data/samples/, which is committed, so every notebook and test uses
    exactly the same polygon without network access afterwards.
    """
    import geopandas as gpd

    path = (root or repo_root()) / "data" / "samples" / "paris_19e.geojson"
    if not path.exists():
        import osmnx as ox

        area = ox.geocode_to_gdf(SAMPLE_AREA_QUERY)[["display_name", "geometry"]]
        path.parent.mkdir(parents=True, exist_ok=True)
        area.to_file(path, driver="GeoJSON")
    return gpd.read_file(path).to_crs(4326)


# OSMnx keeps only the tags listed in its settings; anything else is silently dropped,
# which would show up as a 0% fill rate for the wrong reason.
EXTRA_WAY_TAGS = [
    "surface", "smoothness", "incline", "width", "wheelchair",
    "sidewalk", "sidewalk:left", "sidewalk:right", "sidewalk:both", "footway", "kerb", "step_count",
]  # fmt: skip
EXTRA_NODE_TAGS = ["barrier", "kerb", "crossing", "tactile_paving", "wheelchair", "entrance"]


def configure_osmnx(root: Path | None = None):
    """Import OSMnx with project settings: cache under data/raw, extra tags kept."""
    import osmnx as ox

    base = root or repo_root()
    ox.settings.cache_folder = str(base / "data" / "raw" / "osmnx_cache")
    ox.settings.use_cache = True
    ox.settings.log_console = False
    for tag in EXTRA_WAY_TAGS:
        if tag not in ox.settings.useful_tags_way:
            ox.settings.useful_tags_way.append(tag)
    for tag in EXTRA_NODE_TAGS:
        if tag not in ox.settings.useful_tags_node:
            ox.settings.useful_tags_node.append(tag)
    return ox


def read_gtfs_table(
    zip_path: Path, name: str, usecols: Sequence[str] | None = None, **kwargs
) -> pd.DataFrame:
    """One GTFS file as strings. Everything stays text until we decide its type:
    ids like '0123' or 'IDFM:463292' must not be parsed as numbers."""
    with zipfile.ZipFile(zip_path) as zf, zf.open(name) as f:
        return pd.read_csv(f, dtype=str, usecols=usecols, keep_default_na=False, **kwargs)


def tag_fill_rate(df: pd.DataFrame, tags: Sequence[str], by: str | None = None) -> pd.DataFrame:
    """Share of rows where each tag has a real value.

    Filled = not null and not an empty / whitespace-only string. A tag that is
    not a column counts as 0 filled (OSMnx drops columns nobody filled).
    One row per tag (per group when `by` is given), in the order of `tags`.
    """
    groups = (
        [(None, df)] if by is None else sorted(df.groupby(by, dropna=False), key=lambda g: g[0])
    )

    rows = []
    for key, part in groups:
        n_rows = len(part)
        for tag in tags:
            if tag in part.columns:
                col = part[tag]
                filled = col.notna() & ~col.astype("string").str.strip().fillna("").eq("")
                n_filled = int(filled.sum())
            else:
                n_filled = 0
            row = {"tag": tag, "n_rows": n_rows, "n_filled": n_filled}
            row["fill_rate"] = n_filled / n_rows if n_rows else float("nan")
            if by is not None:
                row = {by: key, **row}
            rows.append(row)

    columns = ([by] if by is not None else []) + ["tag", "n_rows", "n_filled", "fill_rate"]
    return pd.DataFrame(rows, columns=columns)
