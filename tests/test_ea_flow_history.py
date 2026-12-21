"""Tests for the hourly EA river flow history fetcher and its day cache."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
import respx

from csodata.ingest import environment
from csodata.ingest.environment import (
    EA_FLOOD_ROOT,
    fetch_ea_flow_history,
    hourly_flow_by_station,
    parse_ea_flow_csv_hourly,
)

M = "http://environment.data.gov.uk/flood-monitoring/id/measures"
CSV_URL = f"{EA_FLOOD_ROOT}/data/readings.csv"


def _csv(rows: list[tuple[str, str, str]]) -> str:
    lines = ["dateTime,measure,value"] + [f"{t},{m},{v}" for t, m, v in rows]
    return "\n".join(lines) + "\n"


def test_parse_averages_to_hourly_and_keeps_the_fullest_measure() -> None:
    text = _csv(
        [
            ("2026-12-20T10:00:00Z", f"{M}/S1-flow--i-15_min-m3_s", "2.0"),
            ("2026-12-20T10:15:00Z", f"{M}/S1-flow--i-15_min-m3_s", "4.0"),
            ("2026-12-20T11:00:00Z", f"{M}/S1-flow--i-15_min-m3_s", "5.0|5.5"),
            ("2026-12-20T11:15:00Z", f"{M}/S1-flow--i-15_min-m3_s", "-1"),
            # A second, sparser flow measure on the same station is ignored.
            ("2026-12-20T10:00:00Z", f"{M}/S1-flow-logged-i-15_min-m3_s", "99"),
            ("2026-12-20T10:00:00Z", f"{M}/S2-flow--i-15_min-m3_s", "bad"),
        ]
    )
    acc, rows = parse_ea_flow_csv_hourly(text)
    assert rows == 6
    by_station = hourly_flow_by_station(acc)
    assert by_station["S1"] == [
        ["2026-12-20T10:00:00+00:00", 3.0],
        ["2026-12-20T11:00:00+00:00", 5.0],
    ]
    assert "S2" not in by_station


@respx.mock
async def test_history_reads_past_short_pages_and_reuses_final_days(tmp_path: Path) -> None:
    day = "2026-12-17"
    measure = f"{M}/S1-flow--i-15_min-m3_s"
    pages = {
        "0": _csv([(f"{day}T10:00:00Z", measure, "2.0"), (f"{day}T10:15:00Z", measure, "4.0")]),
        # The server sometimes returns a page short of the limit mid-sequence.
        "10000": _csv([(f"{day}T11:00:00Z", measure, "6.0")]),
        "20000": _csv([]),
    }

    def _page(request: httpx.Request) -> httpx.Response:
        assert request.url.params["date"] == day
        return httpx.Response(200, text=pages[request.url.params["_offset"]])

    route = respx.get(CSV_URL).mock(side_effect=_page)
    start = datetime(2026, 12, 17, 0, 0, tzinfo=UTC)
    end = datetime(2026, 12, 17, 23, 59, tzinfo=UTC)
    now = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
    coords = {"S1": (51.0, -1.0)}

    async with httpx.AsyncClient() as client:
        got = await fetch_ea_flow_history(client, start, end, tmp_path, coords, now=now)
        assert route.call_count == 3
        assert [(m.timestamp_utc, m.value) for m in got] == [
            (datetime(2026, 12, 17, 10, 30, tzinfo=UTC), 3.0),
            (datetime(2026, 12, 17, 11, 30, tzinfo=UTC), 6.0),
        ]
        assert got[0].lat == 51.0 and got[0].qa_flag == "ea_hourly_mean"

        # Fetched more than 6 h after the day ended: final, so no further requests.
        again = await fetch_ea_flow_history(
            client, start, end, tmp_path, coords, now=now + timedelta(days=3)
        )
        assert route.call_count == 3
        assert [m.value for m in again] == [3.0, 6.0]


@respx.mock
async def test_history_refreshes_today_hourly_and_keeps_cache_on_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _no_wait(_s: float) -> None:
        return None

    monkeypatch.setattr(environment.asyncio, "sleep", _no_wait)
    day = "2026-12-21"
    measure = f"{M}/S1-flow--i-15_min-m3_s"
    good = _csv([(f"{day}T09:00:00Z", measure, "1.5")])
    responses = iter([good, _csv([])])
    route = respx.get(CSV_URL).mock(
        side_effect=lambda _r: httpx.Response(200, text=next(responses))
    )
    start = datetime(2026, 12, 21, 0, 0, tzinfo=UTC)
    now = datetime(2026, 12, 21, 10, 0, tzinfo=UTC)

    async with httpx.AsyncClient() as client:
        first = await fetch_ea_flow_history(client, start, now, tmp_path, now=now)
        assert [m.value for m in first] == [1.5]
        calls = route.call_count

        # Within the hour the partial day is served from cache.
        await fetch_ea_flow_history(
            client, start, now, tmp_path, now=now + timedelta(minutes=30)
        )
        assert route.call_count == calls

        # After an hour it is fetched again; if that fails the old cache is used.
        route.mock(return_value=httpx.Response(503))
        later = now + timedelta(minutes=90)
        stale = await fetch_ea_flow_history(client, start, later, tmp_path, now=later)
        assert route.call_count > calls
        assert [m.value for m in stale] == [1.5]
