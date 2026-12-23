"""Tests for the stored copies of sources that are asked about once a day."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx

from csodata.ingest.source_copy import read_newest_copy, read_source_copy, refresh_source_copy

DAY = timedelta(hours=24)
T0 = datetime(2026, 12, 23, 9, 0, tzinfo=UTC)


class Source:
    """Counts requests. Answers with ``rows``, or raises them when they are an error."""

    def __init__(self, rows: list | Exception) -> None:
        self.rows = rows
        self.asked = 0

    async def __call__(self) -> list:
        self.asked += 1
        if isinstance(self.rows, Exception):
            raise self.rows
        return self.rows


def _http_error(status: int) -> httpx.HTTPStatusError:
    request = httpx.Request("GET", "https://example.test")
    return httpx.HTTPStatusError(
        "long text\nover two lines", request=request, response=httpx.Response(status, request=request)
    )


async def test_source_is_asked_again_only_after_a_day(tmp_path: Path) -> None:
    path = tmp_path / "cache" / "copy.json"
    source = Source([{"name": "A"}])

    first = await refresh_source_copy(path, source, DAY, now=T0)
    assert (first.rows, first.fetched_at, first.error) == ([{"name": "A"}], T0, None)

    source.rows = [{"name": "B"}]
    # A build every 15 minutes for the rest of the day makes no request.
    for minutes in range(15, 24 * 60, 15):
        held = await refresh_source_copy(path, source, DAY, now=T0 + timedelta(minutes=minutes))
        assert held.rows == [{"name": "A"}]
    assert source.asked == 1

    renewed = await refresh_source_copy(path, source, DAY, now=T0 + DAY)
    assert source.asked == 2
    assert (renewed.rows, renewed.fetched_at) == ([{"name": "B"}], T0 + DAY)


async def test_failed_request_keeps_the_rows_and_waits_a_day(tmp_path: Path) -> None:
    path = tmp_path / "copy.json"
    await refresh_source_copy(path, Source([{"name": "A"}]), DAY, now=T0)

    source = Source(_http_error(429))
    failed_at = T0 + DAY
    failed = await refresh_source_copy(path, source, DAY, now=failed_at)
    assert failed.rows == [{"name": "A"}]
    assert (failed.fetched_at, failed.asked_at, failed.error) == (T0, failed_at, "HTTP 429")

    # Builds that reuse the copy still say that the last request failed.
    later = await refresh_source_copy(path, source, DAY, now=failed_at + timedelta(hours=23))
    assert later == failed
    assert source.asked == 1

    source.rows = [{"name": "B"}]
    recovered = await refresh_source_copy(path, source, DAY, now=failed_at + DAY)
    assert (recovered.rows, recovered.error) == ([{"name": "B"}], None)
    assert read_source_copy(path) == recovered


async def test_with_nothing_held_every_build_asks(tmp_path: Path) -> None:
    path = tmp_path / "copy.json"
    for answer, reason in ((httpx.ConnectTimeout(""), "ConnectTimeout"), ([], "the answer held no rows")):
        source = Source(answer)
        for minutes in (0, 15):
            copy = await refresh_source_copy(path, source, DAY, now=T0 + timedelta(minutes=minutes))
            assert (copy.rows, copy.error) == ([], reason)
        assert source.asked == 2
    assert not path.exists()


async def test_undated_or_broken_copy(tmp_path: Path) -> None:
    path = tmp_path / "copy.json"
    # Copies written before they were dated are bare lists. They are used, and renewed.
    path.write_text(json.dumps([{"name": "old"}]), encoding="utf-8")
    assert read_source_copy(path).rows == [{"name": "old"}]
    failed = await refresh_source_copy(path, Source(_http_error(503)), DAY, now=T0)
    assert (failed.rows, failed.fetched_at) == ([{"name": "old"}], None)

    path.write_text(json.dumps([{"name": "old"}]), encoding="utf-8")
    source = Source([{"name": "new"}])
    assert (await refresh_source_copy(path, source, DAY, now=T0)).rows == [{"name": "new"}]

    for text in ("{", '"text"', '{"rows": 3}', "null"):
        path.write_text(text, encoding="utf-8")
        assert read_source_copy(path).rows == []


async def test_newer_of_the_fetched_and_packaged_copies_is_used(tmp_path: Path) -> None:
    path, packaged = tmp_path / "copy.json", tmp_path / "packaged.json"
    packaged.write_text(json.dumps({"fetched_at": T0.isoformat(), "rows": [{"name": "packaged"}]}))
    refused = Source(_http_error(429))

    copy = await refresh_source_copy(path, refused, DAY, now=T0 + DAY, packaged=packaged)
    assert (copy.rows, copy.fetched_at, copy.error) == ([{"name": "packaged"}], T0, "HTTP 429")
    await refresh_source_copy(path, refused, DAY, now=T0 + 1.5 * DAY, packaged=packaged)
    assert refused.asked == 1

    # A renewed packaged copy replaces the one kept from the failed request.
    renewed = {"fetched_at": (T0 + 2 * DAY).isoformat(), "rows": [{"name": "renewed"}]}
    packaged.write_text(json.dumps(renewed))
    assert read_newest_copy(path, packaged).rows == [{"name": "renewed"}]

    # An answer from the source is newer still.
    await refresh_source_copy(path, Source([{"name": "fetched"}]), DAY, now=T0 + 3 * DAY, packaged=packaged)
    assert read_newest_copy(path, packaged).rows == [{"name": "fetched"}]
    assert read_newest_copy(path, tmp_path / "none.json").rows == [{"name": "fetched"}]
