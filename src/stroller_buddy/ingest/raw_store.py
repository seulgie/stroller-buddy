"""Immutable raw snapshot store.

Layout:
    <root>/<source>/fetched_at=YYYYMMDDTHHMMSSZ/<filename>
    <root>/<source>/fetched_at=YYYYMMDDTHHMMSSZ/_manifest.json

Rules (same as Hive's raw cache):
- A snapshot is never overwritten. Same source + same timestamp -> error.
- Write-audit-publish: everything is written into a hidden temp folder,
  validated, then renamed into place in one step. A crash or a failed
  validation leaves no half-written snapshot behind.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import uuid
import zipfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

SNAPSHOT_PREFIX = "fetched_at="
MANIFEST_NAME = "_manifest.json"
TS_FORMAT = "%Y%m%dT%H%M%SZ"

Validator = Callable[[Path], None]


class SnapshotValidationError(ValueError):
    """Raised when a downloaded file fails its audit check."""


class UnchangedContent(Exception):
    """Raised when a download is byte-identical to the given previous snapshot.

    Nothing is written: storing the same 150 MB GTFS three times a day would only
    fill the disk. The caller keeps using the previous snapshot.
    """


@dataclass(frozen=True)
class Snapshot:
    path: Path  # snapshot folder
    file: Path  # the data file inside it
    manifest: dict


def format_ts(ts: datetime) -> str:
    if ts.tzinfo is None:
        raise ValueError("fetched_at must be timezone-aware (UTC)")
    return ts.astimezone(UTC).strftime(TS_FORMAT)


def snapshot_dir(root: Path, source: str, fetched_at: datetime) -> Path:
    return Path(root) / source / f"{SNAPSHOT_PREFIX}{format_ts(fetched_at)}"


def write_snapshot(
    root: Path,
    source: str,
    filename: str,
    chunks: Iterable[bytes],
    *,
    url: str,
    fetched_at: datetime,
    validate: Validator | None = None,
    extra: dict | None = None,
    unless_sha256: str | None = None,
) -> Snapshot:
    """Stream chunks into a new immutable snapshot and return it.

    With unless_sha256 (the previous snapshot's hash), identical content raises
    UnchangedContent and leaves nothing behind.
    """
    target = snapshot_dir(root, source, fetched_at)
    if target.exists():
        raise FileExistsError(f"snapshot already exists (immutable): {target}")

    tmp = target.parent / f".tmp-{uuid.uuid4().hex}"
    tmp.mkdir(parents=True)
    try:
        data_path = tmp / filename
        sha = hashlib.sha256()
        n_bytes = 0
        with open(data_path, "wb") as f:
            for chunk in chunks:
                if not chunk:
                    continue
                f.write(chunk)
                sha.update(chunk)
                n_bytes += len(chunk)
            f.flush()
            os.fsync(f.fileno())

        if unless_sha256 is not None and sha.hexdigest() == unless_sha256:
            raise UnchangedContent(source)

        # Audit before publish
        non_empty(data_path)
        if validate is not None:
            validate(data_path)

        manifest = {
            "source": source,
            "url": url,
            "filename": filename,
            "fetched_at": format_ts(fetched_at),
            "bytes": n_bytes,
            "sha256": sha.hexdigest(),
            **(extra or {}),
        }
        (tmp / MANIFEST_NAME).write_text(json.dumps(manifest, indent=2), encoding="utf-8")

        # Publish: one rename, the snapshot appears complete or not at all
        os.replace(tmp, target)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise

    return Snapshot(path=target, file=target / filename, manifest=manifest)


def list_snapshots(root: Path, source: str) -> list[Path]:
    """Published snapshots of a source, oldest first (temp folders are ignored)."""
    base = Path(root) / source
    if not base.exists():
        return []
    return sorted(p for p in base.iterdir() if p.is_dir() and p.name.startswith(SNAPSHOT_PREFIX))


def latest_snapshot(root: Path, source: str) -> Snapshot | None:
    snaps = list_snapshots(root, source)
    if not snaps:
        return None
    path = snaps[-1]
    manifest = json.loads((path / MANIFEST_NAME).read_text(encoding="utf-8"))
    return Snapshot(path=path, file=path / manifest["filename"], manifest=manifest)


def prune_snapshots(root: Path, source: str, keep: int) -> list[Path]:
    """Delete all but the newest `keep` snapshots of a source. Returns what was removed.

    Retention is a policy on top of immutability: a snapshot is never changed, but old
    ones can go once the database holds their content.
    """
    if keep < 1:
        raise ValueError("keep must be >= 1: the newest snapshot is always kept")
    old = list_snapshots(root, source)[:-keep]
    for path in old:
        shutil.rmtree(path)
    return old


# --- validators -------------------------------------------------------------


def non_empty(path: Path) -> None:
    if path.stat().st_size == 0:
        raise SnapshotValidationError(f"empty file: {path.name}")


def is_zip(path: Path) -> None:
    if not zipfile.is_zipfile(path):
        raise SnapshotValidationError(f"not a valid zip: {path.name}")


def zip_contains(*members: str) -> Validator:
    def _check(path: Path) -> None:
        is_zip(path)
        with zipfile.ZipFile(path) as zf:
            missing = set(members) - set(zf.namelist())
        if missing:
            raise SnapshotValidationError(f"zip is missing {sorted(missing)}")

    return _check


def looks_like_text(path: Path) -> None:
    """Rejects HTML error pages served with status 200 (common on portals)."""
    with open(path, "rb") as f:
        head = f.read(512).lstrip().lower()
    if head.startswith(b"<!doctype html") or head.startswith(b"<html"):
        raise SnapshotValidationError(f"got an HTML page instead of data: {path.name}")


def all_of(*validators: Validator) -> Validator:
    """Run several checks in order; the first failure wins."""

    def _check(path: Path) -> None:
        for validate in validators:
            validate(path)

    return _check


def min_csv_rows(n: int) -> Validator:
    """At least n data lines after the header.

    Counts physical lines, so a quoted field with a line break counts twice.
    Good enough for a minimum check; exact row counts belong in profiling.
    A header-only file (an empty export) fails here.
    """

    def _check(path: Path) -> None:
        looks_like_text(path)
        with open(path, "rb") as f:
            next(f, None)  # header
            rows = sum(1 for line in f if line.strip())
        if rows < n:
            raise SnapshotValidationError(f"{path.name}: {rows} data rows, expected >= {n}")

    return _check


def min_geojson_features(n: int) -> Validator:
    """A FeatureCollection with at least n features ({"features": []} fails)."""

    def _check(path: Path) -> None:
        looks_like_text(path)
        try:
            with open(path, encoding="utf-8") as f:
                doc = json.load(f)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SnapshotValidationError(f"{path.name}: not valid JSON ({exc})") from exc
        if not isinstance(doc, dict) or doc.get("type") != "FeatureCollection":
            raise SnapshotValidationError(f"{path.name}: not a GeoJSON FeatureCollection")
        count = len(doc.get("features") or [])
        if count < n:
            raise SnapshotValidationError(f"{path.name}: {count} features, expected >= {n}")

    return _check


def min_json_array(keys: tuple[str, ...], n: int) -> Validator:
    """The array at doc[keys[0]][keys[1]]... has at least n items.

    For APIs that answer 200 with an error body or an empty series.
    """

    def _check(path: Path) -> None:
        looks_like_text(path)
        try:
            with open(path, encoding="utf-8") as f:
                node = json.load(f)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SnapshotValidationError(f"{path.name}: not valid JSON ({exc})") from exc
        for key in keys:
            if not isinstance(node, dict) or key not in node:
                raise SnapshotValidationError(f"{path.name}: no {'.'.join(keys)}")
            node = node[key]
        if not isinstance(node, list) or len(node) < n:
            size = len(node) if isinstance(node, list) else "not a list"
            raise SnapshotValidationError(
                f"{path.name}: {'.'.join(keys)} has {size} items, expected >= {n}"
            )

    return _check


def is_osm_pbf(path: Path) -> None:
    """An .osm.pbf starts with a 4-byte length and a BlobHeader of type 'OSMHeader'."""
    with open(path, "rb") as f:
        head = f.read(64)
    if b"OSMHeader" not in head:
        raise SnapshotValidationError(f"{path.name}: not an OSM PBF file")


def magic_bytes(*prefixes: bytes) -> Validator:
    """File starts with one of the given signatures (e.g. b'PAR1' for Parquet)."""

    def _check(path: Path) -> None:
        with open(path, "rb") as f:
            head = f.read(max(len(p) for p in prefixes))
        if not any(head.startswith(p) for p in prefixes):
            raise SnapshotValidationError(f"{path.name}: unexpected file signature {head!r}")

    return _check
