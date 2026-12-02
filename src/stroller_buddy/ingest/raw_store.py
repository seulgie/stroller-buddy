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
) -> Snapshot:
    """Stream chunks into a new immutable snapshot and return it."""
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
    head = path.read_bytes()[:512].lstrip().lower()
    if head.startswith(b"<!doctype html") or head.startswith(b"<html"):
        raise SnapshotValidationError(f"got an HTML page instead of data: {path.name}")
