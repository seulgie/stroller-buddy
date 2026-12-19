"""Download HTTP sources into the immutable raw store.

Usage:
    python -m stroller_buddy.ingest.fetch_raw gtfs paris_toilets
    python -m stroller_buddy.ingest.fetch_raw --all      # every enabled source
    python -m stroller_buddy.ingest.fetch_raw --list

Weather (Open-Meteo) is not a file download: it is a parameterised API and gets
its own client in milestone 2, reusing the Hive weather code.
"""

from __future__ import annotations

import argparse
import sys
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from stroller_buddy.ingest import raw_store as rs
from stroller_buddy.ingest.raw_store import Validator

DEFAULT_ROOT = Path("data/raw")
CHUNK = 1 << 20  # 1 MiB

UrlResolver = Callable[[requests.Session], str]


@dataclass(frozen=True)
class HttpSource:
    filename: str
    validate: Validator
    url: str | None = None
    resolve_url: UrlResolver | None = None  # for sources whose file URL must be looked up
    enabled: bool = True  # --all skips disabled sources; naming one still runs it
    note: str = ""

    def __post_init__(self) -> None:
        if (self.url is None) == (self.resolve_url is None):
            raise ValueError("give exactly one of url / resolve_url")


# --- URL helpers --------------------------------------------------------------

PARIS_EXPORT = "https://opendata.paris.fr/api/explore/v2.1/catalog/datasets/{}/exports/geojson"
GEOFABRIK_INDEX = "https://download.geofabrik.de/index-v1-nogeom.json"

# One point is enough for the MVP: Paris is ~10 km across, about one forecast grid cell
# apart. No timezone parameter: Open-Meteo then answers in GMT, which is what we store.
WEATHER_VARIABLES = (
    "temperature_2m",
    "apparent_temperature",
    "precipitation_probability",
    "precipitation",
    "weather_code",
)
OPEN_METEO_URL = (
    "https://api.open-meteo.com/v1/forecast?latitude=48.8566&longitude=2.3522"
    f"&hourly={','.join(WEATHER_VARIABLES)}&past_days=1&forecast_days=3"
)


def _norm(text: str) -> str:
    """'Île-de-France' -> 'ile-de-france' (lowercase, no accents, spaces -> dashes)."""
    ascii_text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return ascii_text.lower().strip().replace(" ", "-")


def geofabrik_pbf_url(region: str) -> UrlResolver:
    """Look up the latest .osm.pbf URL of a region in Geofabrik's index.

    Geofabrik has reorganised its URL layout before, so the index is the
    stable entry point rather than a hard-coded file path.
    """

    def _resolve(session: requests.Session) -> str:
        resp = session.get(GEOFABRIK_INDEX, timeout=(10, 60))
        resp.raise_for_status()
        features = resp.json()["features"]
        wanted = _norm(region)
        for feature in features:
            props = feature["properties"]
            if wanted in (_norm(props.get("id", "")), _norm(props.get("name", ""))):
                return props["urls"]["pbf"]
        near = sorted(
            props["id"]
            for props in (f["properties"] for f in features)
            if "france" in _norm(props.get("id", "")) or "france" in _norm(props.get("parent", ""))
        )
        raise LookupError(f"region {region!r} not in Geofabrik index; candidates: {near[:30]}")

    return _resolve


# --- source registry ----------------------------------------------------------

SOURCES: dict[str, HttpSource] = {
    "gtfs": HttpSource(
        url="https://www.data.gouv.fr/api/1/datasets/r/413988ed-d340-467b-8be2-7b999fcd207a",
        filename="idfm_gtfs.zip",
        validate=rs.zip_contains("stops.txt", "routes.txt", "trips.txt"),
        note="IDFM GTFS, ~150 MB, refreshed 3x/day",
    ),
    "osm_idf": HttpSource(
        resolve_url=geofabrik_pbf_url("ile-de-france"),
        filename="ile-de-france-latest.osm.pbf",
        validate=rs.is_osm_pbf,
        note="Geofabrik Ile-de-France extract (a few hundred MB), refreshed daily, we load weekly",
    ),
    "paris_green_spaces": HttpSource(
        url=PARIS_EXPORT.format("espaces_verts"),
        filename="espaces_verts.geojson",
        validate=rs.min_geojson_features(500),
        note="Ville de Paris parks, squares, gardens (polygons)",
    ),
    "paris_cool_islands": HttpSource(
        url=PARIS_EXPORT.format("ilots-de-fraicheur-espaces-verts-frais"),
        filename="ilots_de_fraicheur.geojson",
        validate=rs.min_geojson_features(100),
        note="Cool green spaces with opening hours (heatwave recommendations)",
    ),
    "paris_toilets": HttpSource(
        url=PARIS_EXPORT.format("sanisettesparis"),
        filename="sanisettes.geojson",
        validate=rs.min_geojson_features(300),
        note="Public toilets (sanisettes)",
    ),
    "insee_iris_pop": HttpSource(
        url="https://api.insee.fr/melodi/file/DS_RP_POPULATION_PRINC_IRIS_2023/PARQUET",
        filename="rp_population_princ_iris_2023.parquet",
        validate=rs.magic_bytes(b"PAR1"),
        note="Census 2023 population by IRIS (age bands), sampling weights for synthetic parents",
    ),
    "weather_paris": HttpSource(
        url=OPEN_METEO_URL,
        filename="open_meteo_paris.json",
        validate=rs.min_json_array(("hourly", "time"), 24),
        note="Open-Meteo hourly forecast for central Paris (yesterday + 3 days), fetched hourly",
    ),
    "lifts_csv": HttpSource(
        url="https://www.data.gouv.fr/api/1/datasets/r/63dbcff1-04dc-4bfe-8fdb-f96ab2326b17",
        filename="etat_des_ascenseurs.csv",
        validate=rs.min_csv_rows(100),
        enabled=False,
        note="DEFERRED: public export is header-only since 2026-12; data now behind a PRIM token",
    ),
    "lifts_doc": HttpSource(
        url="https://www.data.gouv.fr/api/1/datasets/r/29213f2c-5fcb-4ee1-9ec8-a21f3242aecf",
        filename="etat_des_ascenseurs_doc.pdf",
        validate=rs.magic_bytes(b"%PDF"),
        note="Lift dataset field definitions",
    ),
}


# --- download -------------------------------------------------------------------


def make_session() -> requests.Session:
    retry = Retry(
        total=3,
        backoff_factor=2,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET",),
    )
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=retry))
    session.headers["User-Agent"] = "stroller-buddy/0.1 (portfolio project)"
    return session


def fetch(
    name: str,
    root: Path = DEFAULT_ROOT,
    session: requests.Session | None = None,
    now: datetime | None = None,
) -> rs.Snapshot:
    src = SOURCES[name]
    session = session or make_session()
    fetched_at = now or datetime.now(UTC)
    url = src.resolve_url(session) if src.resolve_url else src.url

    with session.get(url, stream=True, timeout=(10, 300)) as resp:
        resp.raise_for_status()
        return rs.write_snapshot(
            root,
            name,
            src.filename,
            resp.iter_content(chunk_size=CHUNK),
            url=url,
            fetched_at=fetched_at,
            validate=src.validate,
            extra={
                "final_url": resp.url,
                "content_type": resp.headers.get("Content-Type"),
                "last_modified": resp.headers.get("Last-Modified"),
                "etag": resp.headers.get("ETag"),
            },
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("sources", nargs="*", choices=sorted(SOURCES), metavar="SOURCE")
    parser.add_argument("--all", action="store_true", help="fetch every enabled source")
    parser.add_argument("--list", action="store_true", help="show sources and exit")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args(argv)

    if args.list:
        for name, src in sorted(SOURCES.items()):
            flag = "   " if src.enabled else "OFF"
            print(f"{flag} {name:<20} {src.note}")
        return 0

    if args.all:
        names = [n for n in sorted(SOURCES) if SOURCES[n].enabled]
        for n in sorted(SOURCES):
            if not SOURCES[n].enabled:
                print(f"[SKIP] {n}: {SOURCES[n].note}")
    else:
        names = args.sources
    if not names:
        parser.error("give at least one source, --all or --list")

    session = make_session()
    failed = []
    for name in names:
        try:
            snap = fetch(name, args.root, session)
        except Exception as exc:  # report every source, fail at the end
            print(f"[FAIL] {name}: {exc}", file=sys.stderr)
            failed.append(name)
            continue
        mb = snap.manifest["bytes"] / 1e6
        print(f"[ OK ] {name}: {mb:.1f} MB -> {snap.file}")

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
