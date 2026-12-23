"""Thames Water's alert history: every alert is read, and each discharge goes to its own monitor."""

from __future__ import annotations

import asyncio
import random
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any

import httpx
import pytest

from csodata.ingest.reconstructor import reconstruct_all_live_events
from csodata.ingest.thames_history import (
    ThamesBackfillStats,
    backfill_thames_history,
    fetch_thames_alerts,
    match_locations,
    pair_thames_alerts,
)
from csodata.schema import THAMES_HISTORY_ENDED, Asset, MonitorObservation, SpillEvent, StatusCode
from csodata.storage import LakehouseStore

A, B, C = (f"thames_water:TWL0000{n}" for n in (1, 2, 3))
# In winter, so the feed's local times are also UTC.
T0 = datetime(2026, 12, 19, 8, 0, tzinfo=UTC)
OLD = datetime(2000, 1, 1, tzinfo=UTC)


def _at(minutes: int) -> datetime:
    return T0 + timedelta(minutes=minutes)


def _alert(location: str, kind: str, minutes: int, permit: str = "P1") -> dict[str, Any]:
    return {
        "locationName": location,
        "permitNumber": permit,
        "alertType": kind,
        "datetime": _at(minutes).strftime("%Y-%m-%dT%H:%M:%S"),
    }


def _discharges(location: str, *times: tuple[int, int | None]) -> list[dict[str, Any]]:
    return [
        _alert(location, kind, m)
        for start, stop in times
        for kind, m in (("Start", start), ("Stop", stop))
        if m is not None
    ]


class Feed:
    """The company's API: alerts newest first, with rows that share a minute in a new order
    for each request."""

    def __init__(self, alerts: list[dict[str, Any]], status: dict[str, str] | None = None) -> None:
        self.alerts = alerts
        self.status = status or {}
        self.requests = 0
        self.before_request: Callable[[int], None] = lambda n: None

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/status"):
            rows = [
                {"uniqueId": uid.split(":")[1], "permitNumber": "P1", "locationName": name}
                for uid, name in self.status.items()
            ]
        else:
            self.before_request(self.requests)
            self.requests += 1
            rows = random.Random(self.requests).sample(self.alerts, len(self.alerts))
            rows.sort(key=lambda a: a["datetime"], reverse=True)
        offset, limit = (int(request.url.params[k]) for k in ("offset", "limit"))
        return httpx.Response(200, json={"items": rows[offset : offset + limit]})


def _fetch(feed: Feed, cutoff: datetime = OLD, page_size: int = 10) -> list[dict[str, Any]]:
    async def run() -> list[dict[str, Any]]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(feed)) as client:
            alerts, _ = await fetch_thames_alerts(client, cutoff, page_size=page_size)
            return alerts

    return asyncio.run(run())


def _ids(alerts: list[dict[str, Any]]) -> list[tuple[str, str]]:
    return sorted((a["datetime"], a["locationName"]) for a in alerts)


# Six alerts to a minute, so almost every page of ten ends part way through a minute.
BUSY = [_alert(f"L{n}", "Start", -n // 6) for n in range(200)]


# --- Reading every alert -------------------------------------------------------------------


@pytest.mark.parametrize("page_size", [9, 10, 11, 50, 200, 1000])
def test_every_alert_is_read_once(page_size: int) -> None:
    assert _ids(_fetch(Feed(BUSY), page_size=page_size)) == _ids(BUSY)


def test_alerts_added_or_withdrawn_during_the_fetch_lose_no_other_row() -> None:
    added, withdrawn = Feed(list(BUSY)), Feed(list(BUSY))
    added.before_request = lambda n: added.alerts.append(_alert(f"new{n}", "Start", 5))
    withdrawn.before_request = lambda n: withdrawn.alerts.__delitem__(slice(0, 7 if n == 5 else 0))
    assert set(_ids(BUSY)) <= set(_ids(_fetch(added)))
    # The seven newest go after they were read, which moves every other row up by seven.
    assert _ids(_fetch(withdrawn)) == _ids(BUSY)


def test_fetch_stops_at_the_cutoff_and_leaves_out_an_incomplete_minute() -> None:
    alerts = _fetch(Feed(BUSY), cutoff=_at(-10))
    oldest = min(a["datetime"] for a in alerts)
    assert _ids(alerts) == [i for i in _ids(BUSY) if i[0] >= oldest]
    assert oldest <= _alert("", "Start", -10)["datetime"]
    assert len(alerts) < len(BUSY)


def test_a_minute_too_big_for_a_page_is_an_error_not_a_gap() -> None:
    with pytest.raises(RuntimeError, match="share the minute"):
        _fetch(Feed([_alert(f"L{n}", "Start", 0) for n in range(30)]))


# --- Pairing -------------------------------------------------------------------------------


def test_one_monitors_start_does_not_take_anothers_stop() -> None:
    alerts = _discharges("Site A", (0, 60)) + _discharges("Site B", (30, 90))
    pairing = pair_thames_alerts(
        alerts, {"P1": [A, B]}, named={("P1", "Site A"): A, ("P1", "Site B"): B}
    )
    assert {(e.asset_uid, e.start_utc, e.end_utc) for e in pairing.events} == {
        (A, _at(0), _at(60)),
        (B, _at(30), _at(90)),
    }


@pytest.mark.parametrize("seed", range(4))
def test_pairing_does_not_depend_on_row_order(seed: int) -> None:
    """A stop and the next start can share a minute, and the feed gives them in either order."""
    alerts = _discharges("Site A", (0, 30), (30, 45), (60, 60), (90, None))
    random.Random(seed).shuffle(alerts)
    events = pair_thames_alerts(alerts, {"P1": [A]}).events
    assert [(e.start_utc, e.end_utc) for e in events] == [
        (_at(0), _at(30)),
        (_at(30), _at(45)),
        (_at(60), _at(60)),
        (_at(90), None),
    ]


def test_a_renamed_location_on_a_permit_with_one_monitor_is_one_discharge() -> None:
    alerts = [_alert("Old name", "Start", 0), _alert("New name", "Stop", 30)]
    [event] = pair_thames_alerts(alerts, {"P1": [A]}).events
    assert (event.asset_uid, event.end_utc) == (A, _at(30))


# --- Which monitor a location is -----------------------------------------------------------


def _times(*pairs: tuple[int, int]) -> list[tuple[datetime, datetime | None]]:
    return [(_at(s), _at(e)) for s, e in pairs]


def test_times_decide_even_when_neighbours_share_some() -> None:
    found = {"X": _times((0, 10), (20, 30), (40, 50)), "Y": _times((0, 10), (22, 33), (44, 55))}
    polled = {A: set(found["Y"]), B: set(found["X"])}
    assert match_locations(found, polled, {}) == {"X": B, "Y": A}
    assert match_locations(found, polled, {"X": A, "Y": B}) == {"X": B, "Y": A}


@pytest.mark.parametrize(
    ("polled", "why"),
    [
        ({A: set(), B: set()}, "no monitor matches"),
        ({A: set(_times((0, 10))), B: set(_times((0, 10)))}, "both monitors match"),
        ({A: set(), B: set(_times((0, 10)))}, "A shows no times, and B fits both locations"),
    ],
)
def test_name_decides_what_times_cannot(polled: dict[str, set], why: str) -> None:
    found = {"X": _times((0, 10)), "Y": _times((0, 10))}
    assert match_locations(found, polled, {"X": A, "Y": B}) == {"X": A, "Y": B}, why
    assert match_locations(found, polled, {}) == {}, why


def test_name_never_gives_a_monitor_a_second_location() -> None:
    found = {"X": _times((0, 10)), "Y": _times((20, 30))}
    assert match_locations(found, {A: set(_times((0, 10))), B: set()}, {"Y": A}) == {"X": A}


# --- A build -------------------------------------------------------------------------------


def _store(tmp_path: Path, polls: dict[str, tuple[int, int] | None]) -> LakehouseStore:
    """Monitors on one permit, and the latest discharge that a poll at T0 + 1,000 min showed."""
    store = LakehouseStore(tmp_path)
    store.upsert_assets(
        [
            # sync-ea replaces the company's names with the EA's.
            Asset(asset_uid=u, company="thames_water", source_asset_id=u, ea_permit_id="P1", site_name="EA")
            for u in polls
        ]
    )
    store.insert_observations(
        [
            MonitorObservation(
                asset_uid=u,
                observed_at_utc=_at(1000),
                status_code=StatusCode.NOT_DISCHARGING,
                latest_event_start_utc=_at(latest[0]) if latest else None,
                latest_event_end_utc=_at(latest[1]) if latest else None,
                snapshot_id="s1",
            )
            for u, latest in polls.items()
        ]
    )
    return store


def _build(
    store: LakehouseStore, monkeypatch: pytest.MonkeyPatch, feed: Feed, steps: str = "hp"
) -> ThamesBackfillStats:
    """Run the event steps of a build: h is backfill-thames, p is reconstruct."""
    client = partial(httpx.AsyncClient, transport=httpx.MockTransport(feed))
    for step in steps:
        if step == "p":
            reconstruct_all_live_events(store)
            continue
        with monkeypatch.context() as m:
            m.setattr("csodata.ingest.thames_history.httpx.AsyncClient", client)
            stats = asyncio.run(backfill_thames_history(store, since_days=4_000))
    return stats


def _events(store: LakehouseStore) -> set[tuple[str, int, int | None]]:
    rows = store.query_df("SELECT asset_uid, start_utc, end_utc FROM spill_events").to_dicts()
    found = [
        (
            r["asset_uid"],
            round((r["start_utc"] - T0).total_seconds() / 60),
            None if r["end_utc"] is None else round((r["end_utc"] - T0).total_seconds() / 60),
        )
        for r in rows
    ]
    assert len(found) == len(set(found))
    return set(found)


ALERTS = _discharges("Site A", (-900, -880), (0, 20), (100, 120)) + _discharges(
    "Site B", (0, 25), (110, 125), (200, 230)
)
RIGHT = {(A, -900, -880), (A, 0, 20), (A, 100, 120), (B, 0, 25), (B, 110, 125), (B, 200, 230)}


@pytest.mark.parametrize("steps", ["hp", "ph", "hpph", "phhp"])
def test_shared_permit_discharges_go_to_their_own_monitor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, steps: str
) -> None:
    with _store(tmp_path, {A: (100, 120), B: (200, 230), C: None}) as store:
        stats = _build(store, monkeypatch, Feed(ALERTS), steps)
        assert _events(store) == RIGHT
    assert stats.unplaced == {}


def test_a_neighbours_discharge_at_the_same_start_is_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only the history has A's discharge at 0. The polls saw B start in the same minute."""
    alerts = _discharges("Site A", (0, 20), (100, 120)) + _discharges("Site B", (0, 25))
    with _store(tmp_path, {A: (100, 120), B: (0, 25)}) as store:
        _build(store, monkeypatch, Feed(alerts))
        assert _events(store) == {(A, 0, 20), (A, 100, 120), (B, 0, 25)}


def test_status_feed_name_places_a_monitor_the_polls_show_no_times_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    alerts = _discharges("Site A", (0, 20)) + _discharges("Site B", (0, 20), (50, None))
    with _store(tmp_path, {A: (0, 20), B: None}) as store:
        feed = Feed(alerts, status={A: "Site A", B: "Site B"})
        assert _build(store, monkeypatch, feed).unplaced == {}
        assert _events(store) == {(A, 0, 20), (B, 0, 20), (B, 50, None)}


def test_a_location_no_rule_places_is_not_stored_but_is_counted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    alerts = [*ALERTS, *_discharges("Site Z", (300, 310), (400, 410))]
    with _store(tmp_path, {A: (100, 120), B: (200, 230), C: None}) as store:
        stats = _build(store, monkeypatch, Feed(alerts))
        assert _events(store) == RIGHT
    assert stats.unplaced == {("P1", "Site Z"): 2}


def _stored(uid: str, start: int, stop: int, history: str) -> SpillEvent:
    return SpillEvent(
        event_uid=f"thames_hist:{uid}:{_at(start).strftime('%Y%m%dT%H%M%SZ')}",
        asset_uid=uid,
        start_utc=_at(start),
        end_utc=_at(stop),
        status_current=THAMES_HISTORY_ENDED,
        status_history_json=history,
    )


def test_next_build_clears_misfiled_rows_already_stored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    unnamed = '[{"source": "thames_alerts"}]'
    named = '[{"source": "thames_alerts", "location": "Site A"}]'
    single = "thames_water:TWL00009"
    with _store(tmp_path, {A: (100, 120), B: (200, 230), C: None}) as store:
        store.upsert_assets(
            [Asset(asset_uid=single, company="thames_water", source_asset_id="9", ea_permit_id="P9")]
        )
        store.upsert_spill_events(
            [
                # From the old importer: under the wrong monitor, or with a neighbour's stop.
                _stored(C, 0, 20, unnamed),
                _stored(A, 100, 125, unnamed),
                _stored(C, -90_000, -89_000, unnamed),
                # From this importer, before more polls showed that Site A is not C.
                _stored(C, 100, 120, named),
                # Right, and older than the alerts in this build.
                _stored(A, -80_000, -79_000, named),
                # A permit with one monitor was never misfiled.
                _stored(single, 0, 20, unnamed),
            ]
        )
        _build(store, monkeypatch, Feed(ALERTS))
        assert _events(store) == RIGHT | {(A, -80_000, -79_000), (single, 0, 20)}


def test_an_empty_feed_clears_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with _store(tmp_path, {A: None, B: None}) as store:
        store.upsert_spill_events([_stored(A, 0, 20, '[{"source": "thames_alerts"}]')])
        _build(store, monkeypatch, Feed([]))
        assert _events(store) == {(A, 0, 20)}
