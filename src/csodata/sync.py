"""Pluggable snapshot persistence sync for Track 1 (GitHub Releases or Cloudflare R2/S3)."""

from __future__ import annotations

import os
import subprocess
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import boto3
import polars as pl
import pyarrow.parquet as pq

from csodata.ingest.poller import KEEP_MISSING
from csodata.storage import LakehouseStore

# In each monthly release: the record of every monitor, with its last observation.
MONITOR_LIST = "assets-latest.parquet"

# Seconds to wait before asking GitHub again after a failed request.
GH_RETRY_WAITS_S = (5.0, 15.0)


@dataclass
class SyncStats:
    backend: str
    uploaded: int
    skipped: int
    target: str


def sync_to_s3(
    snapshots_dir: str | Path = "data/snapshots",
    bucket: str | None = None,
    endpoint_url: str | None = None,
    access_key: str | None = None,
    secret_key: str | None = None,
    prefix: str = "snapshots",
    s3_client: object | None = None,
) -> SyncStats:
    """Upload new local Parquet snapshots to Cloudflare R2 / S3-compatible object storage."""
    root = Path(snapshots_dir)
    bucket_name = bucket or os.environ.get("R2_BUCKET", "")
    if not bucket_name:
        raise ValueError("R2_BUCKET / bucket must be set for s3 sync")

    client = s3_client or boto3.client(
        "s3",
        endpoint_url=endpoint_url or os.environ.get("R2_ENDPOINT_URL"),
        aws_access_key_id=access_key or os.environ.get("R2_ACCESS_KEY_ID"),
        aws_secret_access_key=secret_key or os.environ.get("R2_SECRET_ACCESS_KEY"),
    )

    existing_keys: set[str] = set()
    paginator = client.get_paginator("list_objects_v2")
    for page in paginator.paginate(Bucket=bucket_name, Prefix=prefix):
        for obj in page.get("Contents") or []:
            existing_keys.add(obj["Key"])

    uploaded = 0
    skipped = 0
    for pq_file in sorted(root.rglob("*.parquet")):
        rel = pq_file.relative_to(root).as_posix()
        key = f"{prefix.rstrip('/')}/{rel}"
        if key in existing_keys:
            skipped += 1
            continue
        client.upload_file(str(pq_file), bucket_name, key)
        uploaded += 1

    return SyncStats(backend="s3", uploaded=uploaded, skipped=skipped, target=bucket_name)


def merge_observations_parquet(
    existing_path: Path | None,
    new_df: pl.DataFrame,
    out_path: Path,
) -> int:
    """Merge new observations with an existing daily Parquet file, deduplicating on PK."""
    frames: list[pl.DataFrame] = []
    if existing_path is not None and existing_path.exists() and existing_path.stat().st_size > 0:
        frames.append(pl.read_parquet(existing_path))
    if not new_df.is_empty():
        frames.append(new_df)

    if not frames:
        return 0

    merged = (
        pl.concat(frames, how="diagonal_relaxed")
        .unique(subset=["asset_uid", "observed_at_utc", "snapshot_id"], keep="last")
        .sort(["observed_at_utc", "asset_uid"])
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    merged.write_parquet(out_path, compression="zstd")
    return merged.height


def _ensure_gh_release(tag: str, repo_args: list[str]) -> None:
    view = subprocess.run(
        ["gh", "release", "view", tag, *repo_args],
        capture_output=True,
        text=True,
    )
    if view.returncode != 0:
        ym = tag.removeprefix("snapshots-")
        subprocess.run(
            [
                "gh",
                "release",
                "create",
                tag,
                "--title",
                f"CSO Snapshots ({ym})",
                "--notes",
                "Automated 15-minute bitemporal UK CSO Parquet archive.",
                *repo_args,
            ],
            check=True,
        )


def _gh_download(tag: str, name: str, out_path: Path, repo_args: list[str]) -> bool:
    """Download one file of a release. False if it could not be fetched."""
    dl = subprocess.run(
        [
            "gh",
            "release",
            "download",
            tag,
            "-p",
            name,
            "-O",
            str(out_path),
            "--clobber",
            *repo_args,
        ],
        capture_output=True,
        text=True,
    )
    return dl.returncode == 0 and out_path.exists() and out_path.stat().st_size > 0


def _gh_retry(*args: str) -> str:
    """Output of a gh command that is safe to repeat. Raises RuntimeError after three failures."""
    for wait in (0.0, *GH_RETRY_WAITS_S):
        time.sleep(wait)
        run = subprocess.run(["gh", *args], capture_output=True, text=True)
        if run.returncode == 0:
            return run.stdout
    raise RuntimeError(f"gh {' '.join(args[:3])} failed: {run.stderr.strip()}")


def _fetch_stored(
    tag: str, name: str, stored: set[str], out_path: Path, repo_args: list[str]
) -> Path | None:
    """Download a file that an upload is about to replace. None if the release does not have it.

    Raises RuntimeError if the release has the file and it cannot be fetched. Taking that for a
    missing file would replace everything in it with the latest poll.
    """
    out_path.unlink(missing_ok=True)
    if name not in stored:
        return None
    _gh_retry("release", "download", tag, "-p", name, "-O", str(out_path), "--clobber", *repo_args)
    if not out_path.exists() or out_path.stat().st_size == 0:
        raise RuntimeError(f"gh release download {tag} gave an empty {name}")
    return out_path


def sync_to_gh_release(
    store: LakehouseStore,
    repo: str | None = None,
    date_str: str | None = None,
) -> SyncStats:
    """Accumulate daily monitor_observations & assets into monthly GitHub Releases.

    Raises before uploading anything if the day's stored polls cannot be read. If only the stored
    monitor list cannot be read, the polls are uploaded and that list is left as it is.
    """
    target_date = date_str or datetime.now(UTC).strftime("%Y-%m-%d")
    tag = f"snapshots-{target_date[:7]}"
    obs_name = f"obs-{target_date}.parquet"

    new_df = store.query_df(
        """
        SELECT * FROM monitor_observations
        WHERE strftime(observed_at_utc AT TIME ZONE 'UTC', '%Y-%m-%d') = ?
        """,
        [target_date],
    )
    if new_df.is_empty():
        new_df = store.query_df("SELECT * FROM monitor_observations")
    if new_df.is_empty():
        return SyncStats(backend="gh-release", uploaded=0, skipped=0, target=f"{tag}/{obs_name}")

    repo_args = ["--repo", repo] if repo else []
    _ensure_gh_release(tag, repo_args)

    cache_dir = store.root_dir / "cache" / "gh_sync"
    cache_dir.mkdir(parents=True, exist_ok=True)
    # An upload that broke off leaves a file that is not in the "uploaded" state.
    finished = '.assets[] | select(.state == "uploaded") | .name'
    listing = _gh_retry("release", "view", tag, "--json", "assets", "--jq", finished, *repo_args)
    stored = set(listing.split())
    prev_path = _fetch_stored(
        tag, obs_name, stored, cache_dir / f"existing_{obs_name}", repo_args
    )
    merged_path = cache_dir / obs_name
    merge_observations_parquet(prev_path, new_df, merged_path)
    uploads = [str(merged_path)]

    # Monitors that only the stored list knows must stay in it.
    try:
        list_path = _fetch_stored(
            tag, MONITOR_LIST, stored, cache_dir / f"existing_{MONITOR_LIST}", repo_args
        )
    except RuntimeError:
        return _upload(tag, obs_name, uploads, repo_args, skipped=1)
    if list_path:
        _load_monitor_list(store, list_path)

    assets_df = store.query_df(
        """
        SELECT a.*, o.* EXCLUDE (asset_uid)
        FROM assets a
        LEFT JOIN (
            SELECT * FROM monitor_observations
            QUALIFY ROW_NUMBER() OVER (PARTITION BY asset_uid ORDER BY observed_at_utc DESC) = 1
        ) o ON a.asset_uid = o.asset_uid
        WHERE a.asset_uid NOT LIKE 'southern_water_legacy:%'
        """
    )
    assets_path = cache_dir / MONITOR_LIST
    assets_df.write_parquet(assets_path, compression="zstd")

    return _upload(tag, obs_name, [*uploads, str(assets_path)], repo_args)


def _upload(
    tag: str, obs_name: str, files: list[str], repo_args: list[str], skipped: int = 0
) -> SyncStats:
    # gh deletes the stored files before it sends the new ones, so a failed upload loses them.
    # The new files hold everything the old ones did, so trying again puts it back.
    _gh_retry("release", "upload", tag, *files, "--clobber", *repo_args)
    return SyncStats("gh-release", len(files), skipped, target=f"{tag}/{obs_name}")


def pull_from_gh_release(
    store: LakehouseStore,
    repo: str | None = None,
    days: int = 14,
) -> int:
    """Pull up to `days` of daily Parquet observation archives from GitHub Releases into DuckDB."""
    repo_args = ["--repo", repo] if repo else []
    pulled_dir = store.root_dir / "cache" / "pulled"
    pulled_dir.mkdir(parents=True, exist_ok=True)

    now = datetime.now(UTC)
    total_rows = 0
    for offset in range(days):
        d_str = (now - timedelta(days=offset)).strftime("%Y-%m-%d")
        tag = f"snapshots-{d_str[:7]}"
        obs_name = f"obs-{d_str}.parquet"
        out_path = pulled_dir / obs_name

        if not _gh_download(tag, obs_name, out_path, repo_args):
            continue

        tbl = pq.read_table(out_path)
        if tbl.num_rows == 0:
            continue
        store.conn.register("_tmp_pulled_obs", tbl)
        store.conn.execute(
            """
            INSERT OR IGNORE INTO monitor_observations
            SELECT
                asset_uid, observed_at_utc, status_code, status_start_utc,
                latest_event_start_utc, latest_event_end_utc, last_updated_utc,
                raw_status_label, snapshot_id, extra_json
            FROM _tmp_pulled_obs
            """
        )
        store.conn.unregister("_tmp_pulled_obs")
        total_rows += tbl.num_rows

    return total_rows


def pull_monitor_list(store: LakehouseStore, repo: str | None = None) -> int:
    """Load the monitors listed in the last 48 hours, each with its last observation.

    A build or a scheduled poll starts from an empty database. With this list, the poll can tell
    which monitors are missing from it, and the site can still name and place them. The daily
    observation files hold neither names nor locations.
    """
    repo_args = ["--repo", repo] if repo else []
    path = store.root_dir / "cache" / "pulled" / MONITOR_LIST
    path.parent.mkdir(parents=True, exist_ok=True)

    # A new month's release has no list until its first poll is stored.
    now = datetime.now(UTC)
    tags = dict.fromkeys(f"snapshots-{t.strftime('%Y-%m')}" for t in (now, now - KEEP_MISSING))
    if not any(_gh_download(tag, MONITOR_LIST, path, repo_args) for tag in tags):
        return 0
    return _load_monitor_list(store, path)


def _load_monitor_list(store: LakehouseStore, path: Path) -> int:
    """Add the monitors of a stored list that the store does not have, if listed in the last 48 hours."""
    since = datetime.now(UTC) - KEEP_MISSING
    tbl = pq.read_table(path)
    if "observed_at_utc" not in tbl.column_names:
        return 0  # Written before the list held observations.
    store.conn.register("_tmp_monitor_list", tbl)
    for table in ("assets", "monitor_observations"):
        known = {row[0] for row in store.conn.execute(f"DESCRIBE {table}").fetchall()}
        cols = ", ".join(c for c in tbl.column_names if c in known)
        store.conn.execute(
            f"""
            INSERT OR IGNORE INTO {table} ({cols})
            SELECT {cols} FROM _tmp_monitor_list WHERE observed_at_utc >= ?
            """,
            [since],
        )
    [(loaded,)] = store.conn.execute(
        "SELECT COUNT(*) FROM _tmp_monitor_list WHERE observed_at_utc >= ?", [since]
    ).fetchall()
    store.conn.unregister("_tmp_monitor_list")
    return int(loaded)


def pull_revision_files(dest: Path, repo: str | None = None) -> list[Path]:
    """Download every monthly revision file from the snapshot releases.

    Raises CalledProcessError if a release or an existing file cannot be read,
    so a caller never mistakes a failed download for an empty history.
    """
    repo_args = ["--repo", repo] if repo else []
    dest.mkdir(parents=True, exist_ok=True)

    def _gh(*args: str) -> str:
        return subprocess.run(
            ["gh", *args, *repo_args], capture_output=True, text=True, check=True
        ).stdout

    tags = _gh("release", "list", "--limit", "500", "--json", "tagName", "--jq", ".[].tagName")
    pulled: list[Path] = []
    for tag in sorted(t for t in tags.split() if t.startswith("snapshots-")):
        name = f"revisions-{tag.removeprefix('snapshots-')}.parquet"
        assets = _gh("release", "view", tag, "--json", "assets", "--jq", ".assets[].name")
        if name not in assets.split():
            continue
        path = dest / name
        _gh("release", "download", tag, "-p", name, "-O", str(path), "--clobber")
        pulled.append(path)
    return pulled


def push_revision_files(paths: list[Path], repo: str | None = None) -> None:
    """Upload monthly revision files to the snapshot release of the same month."""
    repo_args = ["--repo", repo] if repo else []
    for path in paths:
        tag = f"snapshots-{path.stem.removeprefix('revisions-')}"
        _ensure_gh_release(tag, repo_args)
        subprocess.run(
            ["gh", "release", "upload", tag, str(path), "--clobber", *repo_args], check=True
        )
