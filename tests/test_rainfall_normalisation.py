"""Tests for gridded ERA5 WaSC & basin rainfall normalisation."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
import respx

from csodata.analytics.rainfall_normalisation import (
    cell_key,
    compute_rainfall_normalisation,
    fetch_era5_annual_grid,
    fit_rainfall_ols,
    snap_to_grid,
)
from csodata.ingest.environment import OPEN_METEO_ARCHIVE


def test_snap_to_grid_and_cell_key() -> None:
    assert snap_to_grid(51.49, -0.12, step_deg=0.5) == (51.5, 0.0)
    assert snap_to_grid(52.23, -3.74, step_deg=0.5) == (52.0, -3.5)
    assert cell_key(51.5, 0.0) == "51.50,0.00"


def test_fit_rainfall_ols_exact_linear_and_small_n() -> None:
    res = fit_rainfall_ols([600.0, 800.0, 1000.0, 1200.0], [100.0, 150.0, 200.0, 250.0])
    assert res["n"] == 4
    assert res["slope_per_100mm"] == pytest.approx(25.0, abs=0.01)
    assert res["r_squared"] == pytest.approx(1.0, abs=0.0001)
    assert res["spearman_rho"] == pytest.approx(1.0, abs=0.0001)
    assert all(abs(r) < 0.01 for r in res["residuals"])

    small = fit_rainfall_ols([600.0, 800.0], [100.0, 150.0])
    assert small["n"] == 2
    assert small["r_squared"] is None


def test_compute_rainfall_normalisation_rankings_and_panel() -> None:
    era5 = {
        "51.50,0.00": {"2021": 600.0, "2022": 550.0, "2023": 800.0, "2024": 750.0, "2025": 600.0},
        "52.50,-3.50": {"2021": 1400.0, "2022": 1200.0, "2023": 1600.0, "2024": 1500.0, "2025": 1400.0},
        "50.50,-4.00": {"2021": 1100.0, "2022": 1000.0, "2023": 1300.0, "2024": 1250.0, "2025": 1100.0},
    }
    rows = []
    # Dry company: 120 h/asset on 600 mm -> 200.0 h/1000mm
    for yr, h in [(2021, 110.0), (2022, 95.0), (2023, 180.0), (2024, 165.0), (2025, 120.0)]:
        rows.append(
            {
                "unique_id": "DRY1",
                "year": yr,
                "company": "Dry Water",
                "spills": 15.0,
                "hours": h,
                "cell": "51.50,0.00",
                "basin_id": "B_DRY",
                "basin_name": "Dry Basin",
            }
        )
    # Wet company: 280 h/asset on 1400 mm -> 200.0 h/1000mm
    for yr, h in [(2021, 250.0), (2022, 220.0), (2023, 350.0), (2024, 330.0), (2025, 280.0)]:
        rows.append(
            {
                "unique_id": "WET1",
                "year": yr,
                "company": "Wet Water",
                "spills": 40.0,
                "hours": h,
                "cell": "52.50,-3.50",
                "basin_id": "B_WET",
                "basin_name": "Wet Basin",
            }
        )
    # Over-spilling coastal company: 330 h/asset on 1100 mm -> 300.0 h/1000mm
    for yr, h in [(2021, 300.0), (2022, 260.0), (2023, 420.0), (2024, 400.0), (2025, 330.0)]:
        rows.append(
            {
                "unique_id": "MID1",
                "year": yr,
                "company": "Mid Water",
                "spills": 50.0,
                "hours": h,
                "cell": "50.50,-4.00",
                "basin_id": "B_MID",
                "basin_name": "Mid Basin",
            }
        )

    out = compute_rainfall_normalisation(rows, era5, target_year=2025, min_basin_assets=1)
    by_co = {r["key"]: r for r in out["company_2025"]["rankings"]}
    assert by_co["Mid Water"]["rank_per_1000mm"] == 1
    assert by_co["Mid Water"]["hours_per_1000mm"] == pytest.approx(300.0, abs=0.1)
    assert by_co["Dry Water"]["hours_per_1000mm"] == pytest.approx(200.0, abs=0.1)
    assert by_co["Wet Water"]["hours_per_1000mm"] == pytest.approx(200.0, abs=0.1)
    assert by_co["Mid Water"]["residual_hours"] > 0
    assert out["balanced_panel_2021_2025"]["n_balanced_assets"] == 3
    assert len(out["balanced_panel_2021_2025"]["by_year"]) == 5
    assert out["basin_2025"]["all_basins_count"] == 3


@respx.mock
def test_fetch_era5_annual_grid_incremental_years(tmp_path: Path) -> None:
    """Fetches only cells missing a required year and merges new years into the cache."""
    cache = tmp_path / "era5.json"
    cache.write_text(json.dumps({"51.50,0.00": {"2025": 610.0}}), encoding="utf-8")

    route = respx.get(OPEN_METEO_ARCHIVE).mock(
        return_value=httpx.Response(
            200,
            json={
                "daily": {
                    "time": ["2025-06-01", "2026-01-01", "2026-01-02"],
                    "precipitation_sum": [10.0, 2.5, 4.0],
                }
            },
        )
    )
    # Already satisfied for 2025 only -> zero HTTP requests
    got_2025 = fetch_era5_annual_grid(
        [(51.5, 0.0)], start_year=2025, end_year=2025, cache_path=cache
    )
    assert route.call_count == 0
    assert got_2025["51.50,0.00"]["2025"] == 610.0

    # Requesting 2025-2026 fetches missing 2026 and merges into existing entry
    got_2026 = fetch_era5_annual_grid(
        [(51.5, 0.0)], start_year=2025, end_year=2026, cache_path=cache
    )
    assert route.call_count == 1
    assert got_2026["51.50,0.00"]["2026"] == pytest.approx(6.5)
