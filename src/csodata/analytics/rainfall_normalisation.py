"""Gridded ERA5 rainfall normalisation by UK water company and river basin (Paper 1 §4.4 #1)."""

from __future__ import annotations

import json
import time
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import numpy as np
from scipy.stats import linregress, spearmanr

from csodata.geo import osgb_to_wgs84
from csodata.ingest.environment import OPEN_METEO_ARCHIVE
from csodata.storage import LakehouseStore

DEFAULT_CACHE_PATH = Path("data/cache/era5_uk_grid_05deg_2021_2025.json")
DEFAULT_OUT_JSON = Path("data/exports/paper1_rainfall_normalisation.json")


def snap_to_grid(lat: float, lon: float, step_deg: float = 0.5) -> tuple[float, float]:
    """Snap WGS84 (lat, lon) to the nearest grid-cell centre at `step_deg` resolution."""
    inv = 1.0 / step_deg
    return round(round(lat * inv) / inv, 4), round(round(lon * inv) / inv, 4)


def cell_key(lat: float, lon: float) -> str:
    return f"{lat:.2f},{lon:.2f}"


def fit_rainfall_ols(
    rain_mm: list[float],
    hours: list[float],
) -> dict[str, Any]:
    """Fit OLS `hours ~ alpha + beta * rain_mm` and return stats + per-row residuals."""
    n = len(rain_mm)
    if n < 3:
        return {
            "n": n,
            "intercept": None,
            "slope_per_100mm": None,
            "r_squared": None,
            "pearson_r": None,
            "p_value": None,
            "spearman_rho": None,
            "spearman_p": None,
            "expected": [None] * n,
            "residuals": [None] * n,
        }

    x = np.asarray(rain_mm, dtype=float)
    y = np.asarray(hours, dtype=float)
    reg = linregress(x, y)
    rho, sp_p = spearmanr(x, y)
    expected = reg.intercept + reg.slope * x
    residuals = y - expected
    return {
        "n": n,
        "intercept": round(float(reg.intercept), 2),
        "slope_per_100mm": round(float(reg.slope * 100.0), 2),
        "r_squared": round(float(reg.rvalue ** 2), 4),
        "pearson_r": round(float(reg.rvalue), 4),
        "p_value": float(f"{reg.pvalue:.3e}"),
        "spearman_rho": round(float(rho), 4),
        "spearman_p": float(f"{sp_p:.3e}"),
        "expected": [round(float(v), 1) for v in expected],
        "residuals": [round(float(v), 1) for v in residuals],
    }


def fetch_era5_annual_grid(
    cells: list[tuple[float, float]],
    *,
    start_year: int = 2021,
    end_year: int = 2025,
    batch_size: int = 25,
    cache_path: Path = DEFAULT_CACHE_PATH,
    force: bool = False,
) -> dict[str, dict[str, float]]:
    """Fetch and cache annual ERA5 precipitation sums (mm/yr) for a list of (lat, lon) cells."""
    cached: dict[str, dict[str, float]] = {}
    if cache_path.exists() and not force:
        try:
            cached = json.loads(cache_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            cached = {}

    required_years = {str(y) for y in range(start_year, end_year + 1)}
    missing = [
        c
        for c in cells
        if not required_years.issubset(cached.get(cell_key(c[0], c[1]), {}).keys())
    ]
    if not missing:
        return cached

    headers = {"User-Agent": "csodata-observatory/2.0 (+https://github.com/csodata)"}
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    with httpx.Client(timeout=90.0, headers=headers, follow_redirects=True) as client:
        for i in range(0, len(missing), batch_size):
            batch = missing[i : i + batch_size]
            lats = ",".join(f"{c[0]:.2f}" for c in batch)
            lons = ",".join(f"{c[1]:.2f}" for c in batch)
            params = {
                "latitude": lats,
                "longitude": lons,
                "start_date": f"{start_year}-01-01",
                "end_date": f"{end_year}-12-31",
                "daily": "precipitation_sum",
                "timezone": "UTC",
            }
            payload: Any = None
            for attempt in range(5):
                resp = client.get(OPEN_METEO_ARCHIVE, params=params)
                if resp.status_code == 429 or resp.status_code >= 500:
                    retry_after = resp.headers.get("Retry-After")
                    wait_s = float(retry_after) if (retry_after and retry_after.isdigit()) else 8.0 * (attempt + 1)
                    time.sleep(min(wait_s, 60.0))
                    continue
                resp.raise_for_status()
                payload = resp.json()
                break
            if payload is None:
                raise RuntimeError(f"Open-Meteo archive failed for batch starting at {i}")

            items = payload if isinstance(payload, list) else [payload]
            for (clat, clon), item in zip(batch, items, strict=True):
                daily = item.get("daily") or {}
                times = daily.get("time") or []
                precip = daily.get("precipitation_sum") or []
                by_yr: dict[str, float] = defaultdict(float)
                for dt_str, mm in zip(times, precip, strict=False):
                    if mm is None:
                        continue
                    by_yr[str(dt_str)[:4]] += float(mm)
                k = cell_key(clat, clon)
                merged = dict(cached.get(k, {}))
                for yr, v in by_yr.items():
                    merged[yr] = round(v, 1)
                cached[k] = dict(sorted(merged.items()))

            # Persist incrementally so a transient 429 never discards earlier batches
            cache_path.write_text(json.dumps(cached, separators=(",", ":")), encoding="utf-8")

            # Small pause to stay well under Open-Meteo fair-use rate limits
            if i + batch_size < len(missing):
                time.sleep(3.0)

    return cached


def _load_annual_return_points(
    store: LakehouseStore,
    step_deg: float = 0.5,
    start_year: int = 2021,
    end_year: int = 2025,
) -> list[dict[str, Any]]:
    """Load annual returns in `[start_year, end_year]` joined to basin IDs and WGS84 grid cells."""
    df = store.query_df(
        """
        WITH asset_loc AS (
            SELECT
                source_asset_id,
                company,
                MAX(lat) AS lat,
                MAX(lon) AS lon,
                MAX(s.basin_id) AS basin_id,
                MAX(rn.basin_name) AS basin_name
            FROM assets a
            LEFT JOIN asset_river_snap s ON a.asset_uid = s.asset_uid
            LEFT JOIN (
                SELECT basin_id, MAX(basin_name) AS basin_name
                FROM river_links
                WHERE basin_id IS NOT NULL
                GROUP BY basin_id
            ) rn ON s.basin_id = rn.basin_id
            WHERE a.asset_uid NOT LIKE 'southern_water_legacy:%'
            GROUP BY source_asset_id, company
        )
        SELECT
            e.unique_id,
            e.annual_return_year AS year,
            e.water_company_name,
            e.counted_spills_12_24hr AS spills,
            e.total_duration_hrs AS hours,
            e.ngr_easting,
            e.ngr_northing,
            al.lat AS asset_lat,
            al.lon AS asset_lon,
            al.basin_id,
            al.basin_name
        FROM ea_annual_returns e
        LEFT JOIN asset_loc al ON al.source_asset_id = e.unique_id
        WHERE e.annual_return_year BETWEEN ? AND ?
          AND e.total_duration_hrs IS NOT NULL
        """,
        [start_year, end_year],
    )
    rows: list[dict[str, Any]] = []
    for r in df.to_dicts():
        lat: float | None = None
        lon: float | None = None
        if r.get("ngr_easting") is not None and r.get("ngr_northing") is not None:
            lat, lon = osgb_to_wgs84(float(r["ngr_easting"]), float(r["ngr_northing"]))
        if (lat is None or lon is None) and r.get("asset_lat") is not None and r.get("asset_lon") is not None:
            lat, lon = float(r["asset_lat"]), float(r["asset_lon"])
        if lat is None or lon is None:
            continue
        glat, glon = snap_to_grid(lat, lon, step_deg=step_deg)
        rows.append(
            {
                "unique_id": r["unique_id"],
                "year": int(r["year"]),
                "company": str(r["water_company_name"]),
                # Scottish Water reports events, not 12/24 h counts, so it has no value here.
                "spills": float(r["spills"]) if r["spills"] is not None else None,
                "hours": float(r["hours"] or 0.0),
                "cell": cell_key(glat, glon),
                "glat": glat,
                "glon": glon,
                "basin_id": r.get("basin_id"),
                "basin_name": r.get("basin_name"),
            }
        )
    return rows


def compute_rainfall_normalisation(
    rows: list[dict[str, Any]],
    era5_grid: dict[str, dict[str, float]],
    *,
    target_year: int = 2025,
    min_basin_assets: int = 20,
) -> dict[str, Any]:
    """Compute WaSC, basin, and balanced-panel rainfall-normalised spill statistics."""
    # --- 1. Company 2025 ---
    comp_rows: dict[str, list[dict[str, Any]]] = defaultdict(list)
    basin_rows: dict[str, list[dict[str, Any]]] = defaultdict(list)
    basin_names: dict[str, str] = {}
    for r in rows:
        if r["year"] != target_year:
            continue
        yr_rain = era5_grid.get(r["cell"], {}).get(str(target_year))
        if yr_rain is None or yr_rain <= 0:
            continue
        item = {**r, "rain_mm": float(yr_rain)}
        comp_rows[r["company"]].append(item)
        if r.get("basin_id"):
            bid = str(r["basin_id"])
            basin_rows[bid].append(item)
            if r.get("basin_name"):
                basin_names[bid] = str(r["basin_name"])

    def _agg_group(key: str, items: list[dict[str, Any]], extra: dict[str, Any] | None = None) -> dict[str, Any]:
        n = len(items)
        mean_h = float(np.mean([x["hours"] for x in items]))
        counts = [x["spills"] for x in items if x["spills"] is not None]
        mean_s = float(np.mean(counts)) if counts else None
        mean_r = float(np.mean([x["rain_mm"] for x in items]))
        h_per_1000 = mean_h / (mean_r / 1000.0)
        out = {
            "key": key,
            "n_assets": n,
            "total_hours": round(float(sum(x["hours"] for x in items)), 1),
            "mean_hours_per_asset": round(mean_h, 1),
            "mean_spills_per_asset": round(mean_s, 1) if mean_s is not None else None,
            "weighted_rain_mm": round(mean_r, 1),
            "hours_per_1000mm": round(h_per_1000, 1),
            "spills_per_1000mm": (
                round(mean_s / (mean_r / 1000.0), 1) if mean_s is not None else None
            ),
        }
        if extra:
            out.update(extra)
        return out

    companies = [_agg_group(c, items) for c, items in comp_rows.items()]
    comp_ols = fit_rainfall_ols(
        [c["weighted_rain_mm"] for c in companies],
        [c["mean_hours_per_asset"] for c in companies],
    )
    for c, exp_h, res_h in zip(companies, comp_ols["expected"], comp_ols["residuals"], strict=True):
        c["expected_hours_from_rain"] = exp_h
        c["residual_hours"] = res_h

    # Attach ranks (1 = highest spill burden)
    for rank_idx, c in enumerate(sorted(companies, key=lambda x: -x["mean_hours_per_asset"]), 1):
        c["rank_raw_hours"] = rank_idx
    for rank_idx, c in enumerate(sorted(companies, key=lambda x: -x["hours_per_1000mm"]), 1):
        c["rank_per_1000mm"] = rank_idx
    for rank_idx, c in enumerate(sorted(companies, key=lambda x: -(x["residual_hours"] or 0.0)), 1):
        c["rank_residual"] = rank_idx
    companies.sort(key=lambda x: -x["hours_per_1000mm"])

    # --- 2. Basins 2025 (>= min_basin_assets) ---
    basins = [
        _agg_group(bid, items, extra={"basin_name": basin_names.get(bid, bid)})
        for bid, items in basin_rows.items()
        if len(items) >= min_basin_assets
    ]
    basin_ols = fit_rainfall_ols(
        [b["weighted_rain_mm"] for b in basins],
        [b["mean_hours_per_asset"] for b in basins],
    )
    for b, exp_h, res_h in zip(basins, basin_ols["expected"], basin_ols["residuals"], strict=True):
        b["expected_hours_from_rain"] = exp_h
        b["residual_hours"] = res_h

    basins_by_res_desc = sorted(basins, key=lambda x: -(x["residual_hours"] or 0.0))
    basins_by_res_asc = sorted(basins, key=lambda x: (x["residual_hours"] or 0.0))

    # --- 3. 2021-2025 balanced panel ---
    # English and Welsh IDs do not carry from 2022 to 2023, so a panel matched on ID holds
    # Scottish Water monitors only. "companies" says who is in it.
    by_uid_years: dict[str, set[int]] = defaultdict(set)
    for r in rows:
        by_uid_years[r["unique_id"]].add(r["year"])
    balanced_uids = {uid for uid, yrs in by_uid_years.items() if len(yrs) == 5}

    panel_by_year: list[dict[str, Any]] = []
    for yr in range(2021, 2026):
        yr_items = []
        for r in rows:
            if r["year"] != yr or r["unique_id"] not in balanced_uids:
                continue
            yr_rain = era5_grid.get(r["cell"], {}).get(str(yr))
            if yr_rain is None or yr_rain <= 0:
                continue
            yr_items.append({**r, "rain_mm": float(yr_rain)})
        if yr_items:
            panel_by_year.append(_agg_group(str(yr), yr_items))

    panel_ols = fit_rainfall_ols(
        [p["weighted_rain_mm"] for p in panel_by_year],
        [p["mean_hours_per_asset"] for p in panel_by_year],
    )

    return {
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "target_year": target_year,
        "grid_resolution_deg": 0.5,
        "n_grid_cells": len({r["cell"] for r in rows}),
        "data_source": "Open-Meteo ERA5 Reanalysis Archive (daily precipitation_sum, asset-weighted 0.5 deg grid)",
        "company_2025": {
            "ols": {k: v for k, v in comp_ols.items() if k not in ("expected", "residuals")},
            "rankings": companies,
        },
        "basin_2025": {
            "min_assets": min_basin_assets,
            "ols": {k: v for k, v in basin_ols.items() if k not in ("expected", "residuals")},
            "top_positive_residuals": basins_by_res_desc[:10],
            "top_negative_residuals": basins_by_res_asc[:10],
            "all_basins_count": len(basins),
        },
        "balanced_panel_2021_2025": {
            "n_balanced_assets": len(balanced_uids),
            "companies": sorted({r["company"] for r in rows if r["unique_id"] in balanced_uids}),
            "ols": {k: v for k, v in panel_ols.items() if k not in ("expected", "residuals")},
            "by_year": panel_by_year,
        },
    }


def run_rainfall_normalisation(
    store: LakehouseStore,
    *,
    start_year: int = 2021,
    end_year: int = 2025,
    target_year: int | None = None,
    min_basin_assets: int = 20,
    cache_path: Path = DEFAULT_CACHE_PATH,
    out_json: Path = DEFAULT_OUT_JSON,
    force_fetch: bool = False,
) -> dict[str, Any]:
    """End-to-end ERA5 gridded rainfall normalisation runner for Paper 1."""
    eff_target = end_year if target_year is None else target_year
    rows = _load_annual_return_points(
        store, step_deg=0.5, start_year=start_year, end_year=end_year
    )
    unique_cells = sorted({(r["glat"], r["glon"]) for r in rows})
    era5_grid = fetch_era5_annual_grid(
        unique_cells,
        start_year=start_year,
        end_year=end_year,
        batch_size=20,
        cache_path=cache_path,
        force=force_fetch,
    )
    payload = compute_rainfall_normalisation(
        rows, era5_grid, target_year=eff_target, min_basin_assets=min_basin_assets
    )
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload
