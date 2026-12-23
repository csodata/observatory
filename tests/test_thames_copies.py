"""One Thames Water discharge seen by our polls and by the company's own history is one event."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from csodata.ingest.reconstructor import reconstruct_all_live_events
from csodata.ingest.thames_history import pair_thames_alerts
from csodata.schema import Asset, MonitorObservation, StatusCode
from csodata.storage import LakehouseStore

A = "thames_water:TWL00001"
# In winter, so the local times in the company's alerts are also UTC.
T0 = datetime(2026, 12, 19, 8, 0, tzinfo=UTC)
ON, OFF, OFFLINE = StatusCode.DISCHARGING, StatusCode.NOT_DISCHARGING, StatusCode.OFFLINE
# Orders of storing the two sources: h is backfill-thames, p is reconstruct. Builds run "hp".
ORDERS = ["hp", "ph", "hpph", "phhp"]


def _at(minutes: int | None) -> datetime | None:
    return None if minutes is None else T0 + timedelta(minutes=minutes)


def _build(
    store: LakehouseStore,
    order: str,
    history: list[tuple[int, int | None]],
    polls: list[tuple[int, StatusCode, int | None, int | None]],
) -> list[dict[str, Any]]:
    """Store both sources in ``order`` and return the events, with times in minutes after T0.

    ``history`` lists the company's (start, stop) alerts. ``polls`` lists what each poll said:
    (time, status, latest start, latest stop).
    """
    store.upsert_assets(
        [Asset(asset_uid=A, company="thames_water", source_asset_id=A, ea_permit_id="P1")]
    )
    store.insert_observations(
        [
            MonitorObservation(
                asset_uid=A,
                observed_at_utc=T0 + timedelta(minutes=t),
                status_code=status,
                latest_event_start_utc=_at(start),
                latest_event_end_utc=_at(stop),
                snapshot_id=f"s{t}",
            )
            for t, status, start, stop in polls
        ]
    )
    alerts = [
        {"permitNumber": "P1", "alertType": kind, "datetime": _at(m).strftime("%Y-%m-%dT%H:%M:%S")}
        for start, stop in history
        for kind, m in (("Start", start), ("Stop", stop))
        if m is not None
    ]
    for step in order:
        if step == "h":
            store.upsert_spill_events(pair_thames_alerts(alerts, {"P1": [A]}).events)
        else:
            reconstruct_all_live_events(store)
    rows = store.query_df("SELECT * FROM spill_events ORDER BY start_utc, asset_uid").to_dicts()
    for r in rows:
        for k in ("start_utc", "end_utc"):
            r[k] = None if r[k] is None else (r[k] - T0).total_seconds() / 60
    return rows


def _times(rows: list[dict[str, Any]]) -> list[tuple[float, float | None]]:
    return [(r["start_utc"], r["end_utc"]) for r in rows]


@pytest.mark.parametrize("order", ORDERS)
def test_discharge_in_both_sources_is_stored_once(tmp_path: Path, order: str) -> None:
    with LakehouseStore(tmp_path) as store:
        rows = _build(store, order, history=[(0, 45)], polls=[(60, OFF, 0, 45)])
    assert _times(rows) == [(0, 45)]
    assert rows[0]["duration_mins"] == 45.0
    # Both sources stay on record, and repeated builds do not add to it.
    seen = [h.get("source") or h["state"] for h in json.loads(rows[0]["status_history_json"])]
    assert seen == ["thames_alerts", "completed_from_feed"]


@pytest.mark.parametrize("order", ORDERS)
@pytest.mark.parametrize(
    ("history_stop", "last_poll", "stop"),
    [
        (45, (30, ON, 0, None), 45),  # stopped after our latest poll
        (None, (60, OFF, 0, 45), 45),  # the stop is missing from the history
        (None, (30, ON, 0, None), None),  # still running in both
    ],
)
def test_a_stop_known_to_either_source_ends_the_discharge(
    tmp_path: Path, order: str, history_stop: int | None, last_poll: tuple, stop: int | None
) -> None:
    with LakehouseStore(tmp_path) as store:
        rows = _build(store, order, [(0, history_stop)], [(15, ON, 0, None), last_poll])
    assert _times(rows) == [(0, stop)]
    assert rows[0]["is_ongoing"] is (stop is None)
    assert rows[0]["duration_mins"] == (stop or 30)


@pytest.mark.parametrize("order", ORDERS)
def test_company_stop_replaces_our_estimate(tmp_path: Path, order: str) -> None:
    polls = [
        (15, ON, 0, None),
        (60, ON, 50, None),  # the first discharge ended unseen, so its stop is estimated
        (75, OFFLINE, None, None),  # the second is cut short at the poll that found it offline
    ]
    with LakehouseStore(tmp_path) as store:
        reconstruct_only = _build(store, "p", [], polls)
        rows = _build(store, order, [(0, 40), (50, 62)], polls)
    assert _times(reconstruct_only) == [(0, 15), (50, 75)]
    assert _times(rows) == [(0, 40), (50, 62)]
    assert [r["interrupted_by_offline"] for r in rows] == [False, True]


@pytest.mark.parametrize("order", ORDERS)
def test_discharges_that_start_close_together_both_stay(tmp_path: Path, order: str) -> None:
    polls = [(1, OFF, 0, 1), (15, OFF, 2, 9)]
    with LakehouseStore(tmp_path) as store:
        rows = _build(store, order, history=[(0, 1), (2, 9)], polls=polls)
    assert _times(rows) == [(0, 1), (2, 9)]


def test_next_build_clears_copies_already_stored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    polls = [(15, ON, 0, None), (60, OFF, 0, 45)]
    with LakehouseStore(tmp_path) as store:
        with monkeypatch.context() as m:
            m.setattr(LakehouseStore, "_merge_thames_copies", lambda self: None)
            assert _times(_build(store, "hp", [(0, 45)], polls)) == [(0, 45), (0, 45)]
        reconstruct_all_live_events(store)
        assert store.query_df("SELECT event_uid FROM spill_events").height == 1
