"""Download Cricsheet archives into the raw data layer, recording provenance.

Layout:
  data/raw/<dataset>/<UTC timestamp>/archive.zip   (never modified after download)
  data/raw/people/<UTC timestamp>/people.csv
  data/raw/manifest.json                            (one entry per download)

The newest download of a dataset is what ingestion uses by default.
"""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from zipfile import ZipFile

import httpx

from out_engine.pipeline.sources import DATASETS, NAMES_REGISTER_URL, PEOPLE_REGISTER_URL


def _manifest_path(raw_dir: Path) -> Path:
    return raw_dir / "manifest.json"


def read_manifest(raw_dir: Path) -> list[dict]:
    path = _manifest_path(raw_dir)
    return json.loads(path.read_text()) if path.exists() else []


def _append_manifest(raw_dir: Path, entry: dict) -> None:
    entries = read_manifest(raw_dir)
    entries.append(entry)
    _manifest_path(raw_dir).write_text(json.dumps(entries, indent=2))


def _fetch(url: str, dest: Path) -> dict:
    dest.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    with httpx.stream("GET", url, follow_redirects=True, timeout=120) as response:
        response.raise_for_status()
        last_modified = response.headers.get("last-modified")
        with dest.open("wb") as fh:
            for chunk in response.iter_bytes():
                fh.write(chunk)
                digest.update(chunk)
    return {
        "url": url,
        "path": str(dest),  # made relative to raw_dir by the callers below
        "sha256": digest.hexdigest(),
        "bytes": dest.stat().st_size,
        "last_modified": last_modified,
        "downloaded_at": datetime.now(UTC).isoformat(),
    }


def download_dataset(key: str, raw_dir: Path) -> dict:
    dataset = DATASETS[key]
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    dest = raw_dir / key / stamp / "archive.zip"
    entry = {"dataset": key, **_fetch(dataset.url, dest)}
    entry["path"] = str(dest.relative_to(raw_dir))
    with ZipFile(dest) as zf:
        entry["json_files"] = sum(1 for n in zf.namelist() if n.endswith(".json"))
    _append_manifest(raw_dir, entry)
    return entry


def download_people_register(raw_dir: Path) -> dict:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    dest = raw_dir / "people" / stamp / "people.csv"
    entry = {"dataset": "people", **_fetch(PEOPLE_REGISTER_URL, dest)}
    entry["path"] = str(dest.relative_to(raw_dir))
    _append_manifest(raw_dir, entry)
    return entry


def download_names_register(raw_dir: Path) -> dict:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    dest = raw_dir / "names" / stamp / "names.csv"
    entry = {"dataset": "names", **_fetch(NAMES_REGISTER_URL, dest)}
    entry["path"] = str(dest.relative_to(raw_dir))
    _append_manifest(raw_dir, entry)
    return entry


def latest_download(raw_dir: Path, key: str) -> dict | None:
    """Newest manifest entry for a dataset whose file still exists; 'path' is resolved."""
    entries = [e for e in read_manifest(raw_dir) if e["dataset"] == key and (raw_dir / e["path"]).exists()]
    return {**entries[-1], "path": str(raw_dir / entries[-1]["path"])} if entries else None
