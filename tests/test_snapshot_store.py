"""Storing a poll must never shrink what the monthly release already holds."""

from __future__ import annotations

import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import polars as pl
import pytest

from csodata import sync
from csodata.schema import Asset, MonitorObservation, StatusCode
from csodata.storage import LakehouseStore
from csodata.sync import MONITOR_LIST, SyncStats, sync_to_gh_release

NOW = datetime.now(UTC)
DAY = NOW.strftime("%Y-%m-%d")
OBS = f"obs-{DAY}.parquet"


class Releases:
    """Stands in for gh. `failures` counts down the failed requests for a file name or action."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.failures: dict[str, int] = {}
        self.unfinished: set[str] = set()
        self.uploads: list[list[str]] = []

    def __call__(self, cmd: list[str], check: bool = False, **_: object):
        action, tag, *rest = cmd[2:]
        folder = self.root / tag
        name = rest[rest.index("-p") + 1] if action == "download" else ""
        subject = name or ("list" if "--json" in rest else action)
        out, ok = "", folder.exists()
        if self.failures.get(subject, 0) > 0:
            self.failures[subject] -= 1
            ok = False
            if action == "upload":  # --clobber has deleted the stored files by now
                for f in rest[: rest.index("--clobber")]:
                    (folder / Path(f).name).unlink(missing_ok=True)
        elif action == "create":
            folder.mkdir(parents=True)
            ok = True
        elif action == "upload":
            files = rest[: rest.index("--clobber")]
            self.uploads.append([Path(f).name for f in files])
            for f in files:
                shutil.copy(f, folder)
        elif action == "download":
            ok = (folder / name).exists()
            if ok:
                shutil.copy(folder / name, rest[rest.index("-O") + 1])
        elif subject == "list" and ok:
            out = "\n".join(f.name for f in folder.iterdir() if f.name not in self.unfinished)
        if check and not ok:
            raise subprocess.CalledProcessError(1, cmd)
        return subprocess.CompletedProcess(cmd, 0 if ok else 1, out, "" if ok else "HTTP 502")

    def read(self, name: str) -> pl.DataFrame:
        return pl.read_parquet(self.root / f"snapshots-{DAY[:7]}" / name)

    def polls(self) -> int:
        return self.read(OBS)["observed_at_utc"].n_unique()


@pytest.fixture
def releases(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Releases:
    fake = Releases(tmp_path / "releases")
    monkeypatch.setattr("csodata.sync.subprocess.run", fake)
    monkeypatch.setattr(sync, "GH_RETRY_WAITS_S", (0.0, 0.0))
    return fake


@pytest.fixture
def job(tmp_path: Path):
    """Run one scheduled job: a new database with one poll, then the upload."""
    count = 0

    def run(*monitors: str) -> SyncStats:
        nonlocal count
        count += 1
        at = NOW.replace(hour=0, minute=0, second=count)
        with LakehouseStore(tmp_path / f"job{count}") as store:
            store.upsert_assets(
                [
                    Asset(asset_uid=f"wessex_water:{m}", company="wessex_water", source_asset_id=m)
                    for m in monitors
                ]
            )
            store.insert_observations(
                [
                    MonitorObservation(
                        asset_uid=f"wessex_water:{m}",
                        observed_at_utc=at,
                        status_code=StatusCode.NOT_DISCHARGING,
                        snapshot_id=f"s{count}",
                    )
                    for m in monitors
                ]
            )
            return sync_to_gh_release(store, date_str=DAY)

    return run


def test_each_poll_is_added_to_the_day(releases: Releases, job) -> None:
    """The first poll of a day, here of a month too, finds nothing to merge with."""
    assert job("A").uploaded == 2
    assert releases.polls() == 1
    job("A")
    assert releases.polls() == 2


@pytest.mark.parametrize("subject", [OBS, "list"])
def test_day_that_cannot_be_read_is_not_replaced(releases: Releases, job, subject: str) -> None:
    job("A")
    job("A")
    releases.failures[subject] = 3
    with pytest.raises(RuntimeError, match="HTTP 502"):
        job("A")
    assert (releases.polls(), len(releases.uploads)) == (2, 2)

    job("A")
    assert releases.polls() == 3


@pytest.mark.parametrize("subject", [OBS, "list"])
def test_short_fault_is_tried_again(releases: Releases, job, subject: str) -> None:
    job("A")
    releases.failures[subject] = 2
    job("A")
    assert releases.polls() == 2


def test_failed_upload_is_tried_again(releases: Releases, job) -> None:
    job("A")
    releases.failures["upload"] = 2
    job("A")
    assert releases.polls() == 2


def test_unfinished_upload_does_not_block_the_day(releases: Releases, job) -> None:
    job("A")
    releases.unfinished = {OBS}
    releases.failures[OBS] = 99
    job("A")
    assert releases.polls() == 1


def test_monitor_list_keeps_monitors_that_a_poll_lacks(releases: Releases, job) -> None:
    job("A", "B")
    job("A")
    listed = releases.read(MONITOR_LIST)
    assert set(listed["source_asset_id"]) == {"A", "B"}
    seen = dict(listed.select("source_asset_id", "observed_at_utc").rows())
    assert seen["A"] - seen["B"] == timedelta(seconds=1)


def test_unreadable_monitor_list_is_left_alone(releases: Releases, job) -> None:
    job("A", "B")
    releases.failures[MONITOR_LIST] = 3
    stats = job("A")
    assert (stats.uploaded, stats.skipped, releases.uploads[-1]) == (1, 1, [OBS])
    assert releases.polls() == 2, "the poll itself is still stored"
    assert releases.read(MONITOR_LIST).height == 2
