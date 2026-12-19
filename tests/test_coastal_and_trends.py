"""Tests for Track 3 coastal sector mapping, E. coli linkage, and 5-year EA trends."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from csodata.analytics.coastal_study import (
    classify_coastal_sector,
    summarize_bwq_spill_linkage,
)
from csodata.export.web_bundle import build_ea_trends
from csodata.schema import EAAnnualReturn
from csodata.storage import LakehouseStore


def test_coastal_sector_mapping() -> None:
    assert classify_coastal_sector("CHICHESTER HARBOUR") == "solent_harbours"
    assert classify_coastal_sector("RYDE") == "isle_of_wight"
    assert classify_coastal_sector("FELPHAM") == "west_sussex"
    assert classify_coastal_sector("BRIGHTON CENTRAL") == "east_sussex"
    assert classify_coastal_sector("MARGATE") == "east_kent"
    assert classify_coastal_sector("HERNE BAY") == "north_kent"


def test_bwq_spill_linkage_48h_window() -> None:
    t0 = datetime(2023, 7, 10, 8, 0, tzinfo=UTC)
    intervals = {"FELPHAM": [(t0, t0 + timedelta(hours=3))]}
    samples = [
        {
            "bathing_water": "Felpham",
            "sample_time_utc": (t0 + timedelta(hours=12)).isoformat(),
            "ecoli": 420.0,
            "intestinalEnterococci": 110.0,
            "enterococci": 110.0,
        },
        {
            "bathing_water": "Felpham",
            "sample_time_utc": (t0 + timedelta(days=10)).isoformat(),
            "ecoli": 18.0,
            "enterococci": 5.0,
        },
    ]
    res = summarize_bwq_spill_linkage(samples, intervals, window_hours=48)
    assert res["post_spill_48h_samples"] == 1
    assert res["baseline_samples"] == 1
    assert res["post_spill_median_ecoli"] == 420.0
    assert res["baseline_median_ecoli"] == 18.0


def test_build_ea_trends(tmp_path: Path) -> None:
    with LakehouseStore(tmp_path) as store:
        store.upsert_ea_annual_returns(
            [
                EAAnnualReturn(
                    unique_id="SWS00001",
                    annual_return_year=2024,
                    water_company_name="Southern Water",
                    constituency="Ashford",
                    counted_spills_12_24hr=10,
                    total_duration_hrs=25.0,
                    edm_operation_pct=99.0,
                ),
                EAAnnualReturn(
                    unique_id="SWS00001",
                    annual_return_year=2025,
                    water_company_name="Southern Water",
                    constituency="Ashford",
                    counted_spills_12_24hr=20,
                    total_duration_hrs=50.0,
                    edm_operation_pct=100.0,
                ),
            ]
        )
        trends = build_ea_trends(store)
        assert len(trends["by_year"]) == 2
        assert trends["top_constituencies_2025"][0]["constituency"] == "Ashford"
        assert trends["top_outfalls_2025"][0]["hours"] == 50.0
        assert trends["top_outfalls_by_company_2025"]["Southern Water"][0]["hours"] == 50.0
        assert (
            trends["top_constituencies_by_company_2025"]["Southern Water"][0]["constituency"]
            == "Ashford"
        )
