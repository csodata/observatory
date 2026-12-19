"""Tests for deterministic bitemporal SpillEvent reconstruction."""

from __future__ import annotations

import json
from datetime import UTC, datetime

from csodata.ingest.reconstructor import reconstruct_events_for_asset
from csodata.schema import StatusCode


def test_reconstruct_open_close_missed_short_spill_and_mutation() -> None:
    uid = "southern_water:SWS00001"
    obs = [
        # Poll 1: Discharging starts
        {
            "observed_at_utc": datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
            "status_code": StatusCode.DISCHARGING,
            "latest_event_start_utc": datetime(2026, 12, 1, 9, 50, tzinfo=UTC),
            "latest_event_end_utc": None,
            "extra_json": "{}",
        },
        # Poll 2: Closed
        {
            "observed_at_utc": datetime(2026, 12, 1, 10, 15, tzinfo=UTC),
            "status_code": StatusCode.NOT_DISCHARGING,
            "latest_event_start_utc": datetime(2026, 12, 1, 9, 50, tzinfo=UTC),
            "latest_event_end_utc": datetime(2026, 12, 1, 10, 10, tzinfo=UTC),
            "extra_json": "{}",
        },
        # Poll 3: Still NOT_DISCHARGING, but a 5-min spill happened between polls!
        {
            "observed_at_utc": datetime(2026, 12, 1, 10, 30, tzinfo=UTC),
            "status_code": StatusCode.NOT_DISCHARGING,
            "latest_event_start_utc": datetime(2026, 12, 1, 10, 20, tzinfo=UTC),
            "latest_event_end_utc": datetime(2026, 12, 1, 10, 25, tzinfo=UTC),
            "extra_json": "{}",
        },
        # Poll 4: Silent retrospective edit of Poll 3's end time (+10 min)
        {
            "observed_at_utc": datetime(2026, 12, 1, 10, 45, tzinfo=UTC),
            "status_code": StatusCode.NOT_DISCHARGING,
            "latest_event_start_utc": datetime(2026, 12, 1, 10, 20, tzinfo=UTC),
            "latest_event_end_utc": datetime(2026, 12, 1, 10, 35, tzinfo=UTC),
            "extra_json": "{}",
        },
    ]

    events = reconstruct_events_for_asset(uid, obs)
    assert len(events) == 2
    assert events[0].duration_mins == 20.0
    hist0 = json.loads(events[0].status_history_json)
    assert not any("mutation" in h for h in hist0)
    assert events[1].duration_mins == 15.0  # updated after silent edit
    hist1 = json.loads(events[1].status_history_json)
    assert any(h.get("mutation") == "end_utc" for h in hist1)


def test_reconstruct_offline_interruption() -> None:
    uid = "southern_water:SWS00002"
    obs = [
        {
            "observed_at_utc": datetime(2026, 12, 1, 12, 0, tzinfo=UTC),
            "status_code": StatusCode.DISCHARGING,
            "latest_event_start_utc": datetime(2026, 12, 1, 11, 45, tzinfo=UTC),
            "latest_event_end_utc": None,
            "extra_json": "{}",
        },
        {
            "observed_at_utc": datetime(2026, 12, 1, 12, 15, tzinfo=UTC),
            "status_code": StatusCode.OFFLINE,
            "latest_event_start_utc": None,
            "latest_event_end_utc": None,
            "extra_json": "{}",
        },
    ]
    events = reconstruct_events_for_asset(uid, obs)
    assert len(events) == 1
    assert events[0].interrupted_by_offline is True
    assert events[0].status_current == "Interrupted Offline"
