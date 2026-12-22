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


def _obs(hour: int, minute: int, status: StatusCode, start=None, end=None, extra: str = "{}"):
    return {
        "observed_at_utc": datetime(2026, 12, 1, hour, minute, tzinfo=UTC),
        "status_code": status,
        "latest_event_start_utc": start,
        "latest_event_end_utc": end,
        "extra_json": extra,
    }


def _at(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 1, hour, minute, tzinfo=UTC)


def _mutations(ev) -> list[dict]:
    return [h for h in json.loads(ev.status_history_json) if "mutation" in h]


def test_start_supplied_late_replaces_our_estimate_without_a_mutation() -> None:
    events = reconstruct_events_for_asset(
        "welsh_water:1",
        [_obs(8, 23, StatusCode.DISCHARGING), _obs(13, 10, StatusCode.DISCHARGING, _at(8))],
    )
    assert len(events) == 1
    assert events[0].start_utc == _at(8)
    assert _mutations(events[0]) == []


def test_later_start_while_discharging_is_a_second_event() -> None:
    events = reconstruct_events_for_asset(
        "yorkshire_water:1",
        [
            _obs(8, 0, StatusCode.DISCHARGING, _at(7)),
            _obs(8, 15, StatusCode.DISCHARGING, _at(7)),
            _obs(9, 0, StatusCode.DISCHARGING, _at(8, 40)),
            _obs(9, 15, StatusCode.NOT_DISCHARGING, _at(8, 40), _at(9, 5)),
        ],
    )
    assert [(e.start_utc, e.end_utc) for e in events] == [
        (_at(7), _at(8, 15)),  # last poll that still showed it
        (_at(8, 40), _at(9, 5)),
    ]
    assert not any(_mutations(e) for e in events)


def test_adjacent_events_with_different_ids_stay_separate() -> None:
    extra = json.dumps(
        {
            "discharge_id": "2",
            "previous_discharge_id": "1",
            "previous_event_start_utc": "2026-12-01T10:15:00Z",
            "previous_event_end_utc": "2026-12-01T10:20:00Z",
        }
    )
    row = (StatusCode.NOT_DISCHARGING, _at(10, 25), _at(10, 45), extra)
    events = reconstruct_events_for_asset("scottish_water:1", [_obs(11, 0, *row), _obs(11, 15, *row)])
    assert [e.duration_mins for e in events] == [5.0, 20.0]
    assert not any(_mutations(e) for e in events)


def test_feed_end_replaces_offline_estimate_and_discharge_can_resume() -> None:
    events = reconstruct_events_for_asset(
        "southern_water:1",
        [
            _obs(8, 0, StatusCode.DISCHARGING, _at(7)),
            _obs(8, 15, StatusCode.OFFLINE),
            _obs(8, 30, StatusCode.DISCHARGING, _at(7)),
            _obs(9, 0, StatusCode.NOT_DISCHARGING, _at(7), _at(8, 50)),
        ],
    )
    assert len(events) == 1
    assert events[0].end_utc == _at(8, 50)
    assert events[0].interrupted_by_offline is True
    assert _mutations(events[0]) == []


def test_start_that_flips_back_stays_one_event() -> None:
    events = reconstruct_events_for_asset(
        "southern_water:2",
        [
            _obs(8, 0, StatusCode.DISCHARGING, _at(7)),
            _obs(8, 15, StatusCode.DISCHARGING, _at(3)),
            _obs(8, 30, StatusCode.DISCHARGING, _at(7)),
        ],
    )
    assert len(events) == 1
    assert events[0].start_utc == _at(7)
    assert len(_mutations(events[0])) == 2
