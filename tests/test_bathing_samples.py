"""Tests for the packaged Solent samples and their comparison with discharges."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
import respx
from typer.testing import CliRunner

from csodata.analytics.coastal_study import describe_bwq_linkage, summarize_bwq_spill_linkage
from csodata.cli import app
from csodata.ingest import bathing_samples as bs

T0 = datetime(2022, 7, 10, 8, 0, tzinfo=UTC)
SPILL = [(T0, T0 + timedelta(hours=3))]


def _record(day: int, revised: str, status: str = "new", ecoli: int = 10, qualifier: str = "=") -> dict:
    when = f"2022-07-{day:02d}"
    return {
        "_about": f"http://ea.test/sample/point/1/date/{when}/time/110000/recordDate/{revised}",
        "recordStatus": f"http://ea.test/def/{status}",
        "sampleDateTime": {"inXSDDateTime": {"_value": f"{when}T11:00:00"}},
        "escherichiaColiCount": ecoli,
        "escherichiaColiQualifier": {"countQualifierNotation": qualifier},
        "intestinalEnterococciCount": 10,
        "intestinalEnterococciQualifier": {"countQualifierNotation": "<"},
    }


def _sample(water: str, when: datetime, ecoli: float, qualifier: str = "=") -> dict:
    return {"bathing_water": water, "sample_time": when.isoformat(), "ecoli": ecoli, "ecoli_qualifier": qualifier}


def _waters(folder: Path, names: tuple[str, ...] = bs.SOLENT_WATERS) -> None:
    (folder / "cache").mkdir(parents=True)
    rows = [{"name": n, "id": f"uk-{i}"} for i, n in enumerate(names)]
    (folder / "cache" / "protected_waters.json").write_text(json.dumps(rows), encoding="utf-8")


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    async def sleep(_: float) -> None: ...

    monkeypatch.setattr("asyncio.sleep", sleep)


def test_each_sample_counts_once_with_its_latest_record() -> None:
    rows = bs.current_samples(
        "Ryde",
        [
            _record(2, "20220901", "replacement", ecoli=99),
            _record(2, "20220702", ecoli=5),
            _record(1, "20220701", qualifier="<"),
            _record(3, "20220703"),
            _record(3, "20220801", "withdrawal"),
        ],
    )
    assert [(r["sample_time"][:10], r["ecoli"], r["ecoli_qualifier"]) for r in rows] == [
        ("2022-07-01", 10.0, "<"),
        ("2022-07-02", 99.0, "="),
    ]


@respx.mock
def test_samples_are_fetched_once(tmp_path: Path) -> None:
    _waters(tmp_path)
    ea = respx.get(bs.SAMPLES_URL).mock(
        return_value=httpx.Response(200, json={"result": {"items": [_record(1, "20220701")]}})
    )
    args = ["sync-solent-samples", "--data-dir", str(tmp_path), "--out", str(tmp_path / "s.json")]
    for _ in range(2):
        assert CliRunner().invoke(app, args).exit_code == 0
        assert ea.call_count == len(bs.SOLENT_WATERS)
    assert "min-sampleDateTime.inXSDDateTime" in ea.calls[0].request.url.params
    rows, reason = bs.load_samples(tmp_path / "s.json")
    assert (len(rows), reason) == (14, None)


@respx.mock
@pytest.mark.parametrize("last", [httpx.Response(429), httpx.Response(200, json={"result": {"items": []}})])
def test_a_part_is_never_kept(tmp_path: Path, last: httpx.Response) -> None:
    _waters(tmp_path)
    good = httpx.Response(200, json={"result": {"items": [_record(1, "20220701")]}})
    respx.get(bs.SAMPLES_URL).mock(side_effect=[good] * 13 + [last] * 4)
    out = tmp_path / "s.json"
    result = CliRunner().invoke(app, ["sync-solent-samples", "--data-dir", str(tmp_path), "--out", str(out)])
    assert result.exit_code == 1 and "nothing written" in result.output
    assert not out.exists()


def test_packaged_file_is_whole() -> None:
    rows, reason = bs.load_samples()
    assert reason is None
    assert {r["bathing_water"] for r in rows} == set(bs.SOLENT_WATERS)
    assert len({(r["bathing_water"], r["sample_time"]) for r in rows}) == len(rows)
    assert {r["sample_time"][:4] for r in rows} == {"2021", "2022", "2023"}


def test_waters_match_their_own_site_only() -> None:
    during = T0 + timedelta(hours=1)
    kent = {"WEST BAY WESTGATE": SPILL, "WEST WITTERING": [], "EASTOKE": SPILL}
    res = summarize_bwq_spill_linkage(
        [_sample("West Wittering", during, 1), _sample("Hayling Eastoke", during, 1), _sample("Selsey", during, 1)],
        kent,
    )
    assert (res["baseline_samples"], res["post_spill_48h_samples"]) == (1, 1)
    # No site in the record is not the same as no discharge.
    assert res["waters_without_a_spill_record"] == ["Selsey"]
    assert res["total_samples_2021_2023"] == 2


def test_median_says_when_it_is_only_a_limit() -> None:
    late = T0 + timedelta(days=9)
    res = summarize_bwq_spill_linkage(
        [_sample("Ryde", late, 10, "<"), _sample("Ryde", late, 10, "<"), _sample("Ryde", late, 80)], {"RYDE": SPILL}
    )
    assert (res["baseline_median_ecoli"], res["baseline_median_ecoli_is_limit"]) == (10.0, True)
    assert "<10 cfu/100 ml otherwise (n=3)" in describe_bwq_linkage(res)


def test_sample_clock_times_are_uk_time() -> None:
    # 12:30 on the clock is 11:30 UTC, half an hour inside the window.
    end = datetime(2022, 7, 8, 12, 0, tzinfo=UTC)
    sample = {**_sample("Ryde", T0, 5), "sample_time": "2022-07-10T12:30:00"}
    res = summarize_bwq_spill_linkage([sample], {"RYDE": [(end - timedelta(hours=1), end)]})
    assert res["post_spill_48h_samples"] == 1


def test_no_samples_is_said_with_the_reason(tmp_path: Path) -> None:
    path = tmp_path / "s.json"
    for text, reason in ((None, "is missing"), ("{", "could not be read"), ('{"rows": []}', "holds no samples")):
        if text is not None:
            path.write_text(text, encoding="utf-8")
        rows, why = bs.load_samples(path)
        assert rows == [] and reason in str(why)
        res = {**summarize_bwq_spill_linkage(rows, {}), "no_samples_reason": why}
        assert describe_bwq_linkage(res) == f"no samples to compare: {why}."
