"""Download HTTP sources into the immutable raw store.

Usage:
    python -m stroller_buddy.ingest.fetch_raw lifts_csv gtfs
    python -m stroller_buddy.ingest.fetch_raw --all

OSM is not fetched here: the profiling notebooks use OSMnx with its own cache.
The pipeline (milestone 2) will load a Geofabrik PBF extract instead.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from stroller_buddy.ingest import raw_store
from stroller_buddy.ingest.raw_store import Validator

DEFAULT_ROOT = Path("data/raw")
CHUNK = 1 << 20  # 1 MiB


@dataclass(frozen=True)
class HttpSource:
    url: str
    filename: str
    validate: Validator | None = None
    note: str = ""


# data.gouv.fr "/r/<id>" links are stable redirects to the latest file.
SOURCES: dict[str, HttpSource] = {
    "lifts_csv": HttpSource(
        url="https://www.data.gouv.fr/api/1/datasets/r/63dbcff1-04dc-4bfe-8fdb-f96ab2326b17",
        filename="etat_des_ascenseurs.csv",
        validate=raw_store.looks_like_text,
        note="IDFM lift status, published 3x/day",
    ),
    "lifts_json": HttpSource(
        url="https://www.data.gouv.fr/api/1/datasets/r/19c08f9c-dc21-4bc9-ac9f-081ddd4a5c20",
        filename="etat_des_ascenseurs.json",
        validate=raw_store.looks_like_text,
        note="Same dataset as JSON: check in the notebook if it carries more fields than the CSV",
    ),
    "lifts_doc": HttpSource(
        url="https://www.data.gouv.fr/api/1/datasets/r/29213f2c-5fcb-4ee1-9ec8-a21f3242aecf",
        filename="etat_des_ascenseurs_doc.pdf",
        note="Field definitions",
    ),
    "gtfs": HttpSource(
        url="https://www.data.gouv.fr/api/1/datasets/r/413988ed-d340-467b-8be2-7b999fcd207a",
        filename="idfm_gtfs.zip",
        validate=raw_store.zip_contains("stops.txt", "routes.txt", "trips.txt"),
        note="IDFM GTFS, about 140 MB, refreshed 3x/day",
    ),
}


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
) -> raw_store.Snapshot:
    src = SOURCES[name]
    session = session or make_session()
    fetched_at = now or datetime.now(UTC)

    with session.get(src.url, stream=True, timeout=(10, 300)) as resp:
        resp.raise_for_status()
        snap = raw_store.write_snapshot(
            root,
            name,
            src.filename,
            resp.iter_content(chunk_size=CHUNK),
            url=src.url,
            fetched_at=fetched_at,
            validate=src.validate,
            extra={
                "final_url": resp.url,
                "content_type": resp.headers.get("Content-Type"),
                "last_modified": resp.headers.get("Last-Modified"),
                "etag": resp.headers.get("ETag"),
            },
        )
    return snap


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("sources", nargs="*", choices=sorted(SOURCES), metavar="SOURCE")
    parser.add_argument("--all", action="store_true", help="fetch every source")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args(argv)

    names = sorted(SOURCES) if args.all else args.sources
    if not names:
        parser.error(f"give at least one source or --all. Known: {', '.join(sorted(SOURCES))}")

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
