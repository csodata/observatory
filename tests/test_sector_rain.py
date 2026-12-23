"""Tests for the packaged rainfall that the coastal study reads."""

from __future__ import annotations

import gzip
import json
from datetime import timedelta
from pathlib import Path

import httpx
import pytest
import respx
from typer.testing import CliRunner

from csodata.cli import app
from csodata.ingest import sector_rain as sr
from csodata.ingest.environment import OPEN_METEO_ARCHIVE


@pytest.fixture(autouse=True)
def short_period(monkeypatch: pytest.MonkeyPatch) -> None:
    async def sleep(_: float) -> None: ...

    monkeypatch.setattr("asyncio.sleep", sleep)
    monkeypatch.setattr(sr, "END", sr.START + timedelta(hours=2))
    monkeypatch.setattr(sr, "HOURS", 3)


def _answer(rain: list[float | None]) -> httpx.Response:
    times = [f"{sr.START + timedelta(hours=h):%Y-%m-%dT%H:%M}" for h in range(len(rain))]
    return httpx.Response(200, json={"hourly": {"time": times, "precipitation": rain}})


@respx.mock
def test_rainfall_is_fetched_once(tmp_path: Path) -> None:
    api = respx.get(OPEN_METEO_ARCHIVE).mock(return_value=_answer([0.0, 0.1, 2.3]))
    out = tmp_path / "rain.json.gz"
    for _ in range(2):
        assert CliRunner().invoke(app, ["sync-sector-rain", "--out", str(out)]).exit_code == 0
        assert api.call_count == len(sr.COASTAL_SECTORS)
    rain = sr.load_sector_rain(out)
    assert set(rain) == set(sr.COASTAL_SECTORS)
    assert rain["east_kent"] == {sr.START + timedelta(hours=h): v for h, v in enumerate([0.0, 0.1, 2.3])}


@respx.mock
@pytest.mark.parametrize("last", [httpx.Response(429), _answer([0.0, None, 2.3])])
def test_a_gap_or_a_refusal_keeps_nothing(tmp_path: Path, last: httpx.Response) -> None:
    respx.get(OPEN_METEO_ARCHIVE).mock(side_effect=[_answer([0.0, 0.1, 2.3])] * 5 + [last] * 5)
    out = tmp_path / "rain.json.gz"
    result = CliRunner().invoke(app, ["sync-sector-rain", "--out", str(out)])
    assert result.exit_code == 1 and "nothing written" in result.output
    assert not out.exists()


def test_a_file_that_cannot_be_used_says_why(tmp_path: Path) -> None:
    path = tmp_path / "rain.json.gz"
    short = gzip.compress(json.dumps({"sectors": {"solent_harbours": [0.0]}}).encode())
    for content, reason in ((None, "FileNotFoundError"), (b"{", "BadGzipFile"), (short, "1 hours of rainfall, not 3")):
        if content is not None:
            path.write_bytes(content)
        with pytest.raises(ValueError, match=reason):
            sr.load_sector_rain(path)


def test_packaged_file_is_whole(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.undo()
    rain = sr.load_sector_rain()
    assert {len(hours) for hours in rain.values()} == {25_752}
    assert all(min(h) == sr.START and max(h) == sr.END for h in rain.values())
