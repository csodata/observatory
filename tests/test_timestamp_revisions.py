"""Tests for finding discharge times a feed changed after first reporting them."""

from __future__ import annotations

import csv
import json
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from typer.testing import CliRunner

from csodata.analytics.timestamp_revisions import (
    classify_change,
    combine,
    merge_revisions,
    read_history,
    revision_rows,
    scan_revisions,
    write_history,
)
from csodata.cli import app
from csodata.export.timestamp_revisions import (
    build_timestamp_revisions,
    revisions_by_monitor,
    write_timestamp_revisions,
)
from csodata.schema import Asset, MonitorObservation, StatusCode
from csodata.storage import LakehouseStore

UID = "southern_water:SWS1"


def at(hour: int, minute: int = 0, second: int = 0) -> datetime:
    return datetime(2026, 12, 21, hour, minute, second, tzinfo=UTC)


@pytest.mark.parametrize(
    ("old", "new", "ids", "expected"),
    [
        # Within the tolerance
        ((at(9), at(10)), (at(9, 0, 30), at(10)), (None, None), None),
        # The discharge finishing
        ((at(9), None), (at(9), at(10)), (None, None), None),
        ((at(9), at(10)), (at(9), at(10, 5)), (None, None), "end_changed"),
        # Reported as finished, then as still running
        ((at(9), at(10)), (at(9), None), (None, None), "end_changed"),
        ((at(9), at(10)), (at(9, 10), at(10)), (None, None), "start_changed"),
        ((at(9), at(10)), (at(9, 10), at(9, 50)), (None, None), "both_changed"),
        # Still running, start moved back
        ((at(9), None), (at(8), None), (None, None), "start_changed"),
        # Still running, start moved on: the next discharge, published late
        ((at(9), None), (at(9, 40), None), (None, None), None),
        ((at(9), None), (at(9, 40), at(9, 45)), (None, None), None),
        # The next discharge
        ((at(9), at(10)), (at(11), None), (None, None), None),
        # The feed goes back to an older discharge
        ((at(9), at(10)), (at(3), at(4)), (None, None), "withdrawn"),
        ((at(9), None), (at(3), at(4)), (None, None), "withdrawn"),
        # Different feed IDs are different discharges, even when they overlap
        ((at(9), at(10)), (at(9, 30), at(9, 45)), ("1", "2"), None),
        ((at(9), at(10)), (at(8, 30), at(9, 30)), ("2", "1"), "withdrawn"),
    ],
)
def test_classify_change(old, new, ids, expected) -> None:
    assert classify_change(*old, *new, *ids) == expected


def _scan(tmp_path: Path, polls: list[tuple], uid: str = UID):
    """polls: (observed, status, start, end[, discharge_id])"""
    with LakehouseStore(tmp_path) as store:
        store.insert_observations(
            [
                MonitorObservation(
                    asset_uid=uid,
                    observed_at_utc=p[0],
                    status_code=p[1],
                    latest_event_start_utc=p[2],
                    latest_event_end_utc=p[3],
                    snapshot_id=f"s{i}",
                    extra_json=json.dumps({"discharge_id": p[4]}) if len(p) > 4 else "{}",
                )
                for i, p in enumerate(polls)
            ]
        )
        return scan_revisions(store)


OFF, ON, IDLE = StatusCode.OFFLINE, StatusCode.DISCHARGING, StatusCode.NOT_DISCHARGING


def test_first_supplied_and_blanked_times_are_not_revisions(tmp_path: Path) -> None:
    scan = _scan(tmp_path, [(at(8), ON, None, None), (at(9), ON, at(6), None), (at(10), IDLE, None, None)])
    assert scan.revisions == []
    assert scan.polls == 3


def test_revision_is_found_across_an_offline_gap(tmp_path: Path) -> None:
    scan = _scan(
        tmp_path,
        [(at(8), IDLE, at(6), at(7)), (at(9), OFF, None, None), (at(10), IDLE, at(6), at(6, 30))],
    )
    (rev,) = scan.revisions
    assert (rev.kind, rev.effect, rev.duration_change_mins) == ("end_changed", "shorter", -30.0)
    assert rev.previous_poll_utc == at(8)
    assert rev.observed_at_utc == at(10)
    assert rev.company == "southern_water"


def test_end_kept_from_previous_discharge_is_ignored(tmp_path: Path) -> None:
    scan = _scan(tmp_path, [(at(8), ON, at(7), at(5)), (at(9), IDLE, at(7), at(8, 30))])
    assert scan.revisions == []


def test_effects(tmp_path: Path) -> None:
    longer = _scan(tmp_path / "a", [(at(8), ON, at(7), None), (at(9), ON, at(5), None)]).revisions[0]
    assert (longer.effect, longer.duration_change_mins) == ("longer", 120.0)
    moved = _scan(
        tmp_path / "b", [(at(8), IDLE, at(6), at(7)), (at(9), IDLE, at(6, 5), at(7, 5))]
    ).revisions[0]
    assert (moved.effect, moved.duration_change_mins) == ("moved", 0.0)
    running = _scan(tmp_path / "c", [(at(8), IDLE, at(6), at(7)), (at(9), ON, at(6), None)]).revisions[0]
    assert (running.effect, running.duration_change_mins) == ("longer", None)


def test_reversed_change_is_one_row(tmp_path: Path) -> None:
    scan = _scan(
        tmp_path,
        [(at(8), IDLE, at(6), at(7)), (at(9), IDLE, at(6), at(7, 5)), (at(10), IDLE, at(6), at(7))],
    )
    (rev,) = scan.revisions
    assert rev.reversed_at_utc == at(10)


def test_withdrawn_discharge_that_returns_finished_is_reversed(tmp_path: Path) -> None:
    scan = _scan(
        tmp_path,
        [(at(8), ON, at(7), None), (at(9), IDLE, at(2), at(3)), (at(10), IDLE, at(7), at(9, 30))],
    )
    (rev,) = scan.revisions
    assert rev.kind == "withdrawn"
    assert rev.reversed_at_utc == at(10)


def test_merge_is_idempotent_and_folds_reversals(tmp_path: Path) -> None:
    a = (at(6), at(7))
    b = (at(6), at(7, 5))
    polls = [(at(8), IDLE, *a), (at(9), IDLE, *b), (at(10), IDLE, *b), (at(11), IDLE, *a)]
    early = revision_rows(_scan(tmp_path / "early", polls[:3]))
    late = revision_rows(_scan(tmp_path / "late", polls[2:]))
    full = revision_rows(_scan(tmp_path / "full", polls))
    assert len(early) == len(late) == len(full) == 1
    assert merge_revisions(early, late) == full
    assert merge_revisions(early, full) == full
    assert merge_revisions(full, early, late, full) == full


def test_discharge_count_covers_the_polling_period(tmp_path: Path) -> None:
    start = at(8)
    scan = _scan(
        tmp_path,
        [
            (start, IDLE, start - timedelta(days=9), start - timedelta(days=9)),
            (at(10), IDLE, at(9), at(9, 30)),
            (at(12), IDLE, at(11), at(11, 30)),
        ],
    )
    assert scan.discharges["southern_water"] == 2


def test_history_files_round_trip_and_do_not_grow(tmp_path: Path) -> None:
    polls = [(at(8), IDLE, at(6), at(7)), (at(9), IDLE, at(6), at(7, 5))]
    scan = _scan(tmp_path / "db", polls)
    files = tmp_path / "revisions"
    assert [p.name for p in write_history(files, combine(read_history(files), scan))] == [
        "revisions-2026-12.parquet"
    ]
    stored = read_history(files)
    assert stored.rows == revision_rows(scan)
    assert (stored.first_poll_utc, stored.last_poll_utc) == (at(8), at(9))
    # The same scan again changes nothing.
    assert write_history(files, combine(stored, scan)) == []


def test_history_keeps_revisions_that_the_polls_no_longer_cover(tmp_path: Path) -> None:
    files = tmp_path / "revisions"
    first = _scan(tmp_path / "a", [(at(8), IDLE, at(6), at(7)), (at(9), IDLE, at(6), at(7, 5))])
    write_history(files, combine(read_history(files), first))
    later = _scan(tmp_path / "b", [(at(15), IDLE, at(13), at(14))])
    history = combine(read_history(files), later)
    write_history(files, history)
    assert len(read_history(files).rows) == 1
    assert read_history(files).last_poll_utc == at(15)


def test_failed_download_stops_before_upload(tmp_path: Path, monkeypatch) -> None:
    calls: list[list[str]] = []

    def fail(cmd, **kwargs):
        calls.append(cmd)
        raise subprocess.CalledProcessError(1, cmd)

    monkeypatch.setattr("csodata.sync.subprocess.run", fail)
    result = CliRunner().invoke(app, ["revisions", "--push", "--data-dir", str(tmp_path)])
    assert result.exit_code != 0
    assert not any("upload" in c for c in calls)


def test_published_bundle(tmp_path: Path) -> None:
    _scan(
        tmp_path,
        [
            (at(8), IDLE, at(6), at(7)),
            (at(10), IDLE, at(9), at(9, 30)),
            (at(11), IDLE, at(9), at(9, 40)),
            (at(12), IDLE, at(6), at(7)),
        ],
    )
    with LakehouseStore(tmp_path) as store:
        store.upsert_assets(
            [Asset(asset_uid=UID, company="southern_water", source_asset_id="SWS1", site_name="Test, site", lat=50.8, lon=-1.1)]
        )
        bundle = build_timestamp_revisions(store, at(13))
    # Newest first: the withdrawal, then the end change.
    assert [r["effect"] for r in bundle["revisions"]] == ["withdrawn", "longer"]
    assert bundle["revisions"][0]["lat"] == 50.8
    (company,) = bundle["companies"]
    assert (company["rate_revised"], company["rate_discharges"], company["rate_per_1000"]) == (1, 1, 1000.0)
    assert (company["withdrawn"], company["longer"], company["monitors_revised"]) == (1, 1, 1)
    assert revisions_by_monitor(bundle) == {UID: (2, "withdrawn")}
    paths = write_timestamp_revisions(bundle, tmp_path)
    with open(paths["timestamp_revisions_csv"], encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert rows[1]["site_name"] == "Test, site"
    assert rows[1]["duration_change_mins"] == "10.0"
