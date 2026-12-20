"""Tests for Met Office UK annual rainfall, protected waters retrofit, and GeoJSON export."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from csodata.export.web_bundle import build_ea_trends, export_web_bundles
from csodata.ingest.ea_registry import apply_ea_crosswalk
from csodata.ingest.environment import parse_met_office_uk_rainfall_txt
from csodata.ingest.protected_waters import (
    build_protected_waters_geojson,
    retrofit_bathing_waters_by_proximity,
)
from csodata.schema import Asset, EAAnnualReturn, MonitorObservation, StatusCode
from csodata.storage import LakehouseStore


def test_parse_met_office_uk_rainfall_txt_computes_1991_2020_lta() -> None:
    lines = [
        "UK areal series, started 1836",
        "year   jan   feb   ann",
    ]
    # 1991-2020: 30 years each with 1000.0 mm -> LTA = 1000.0
    for yr in range(1991, 2021):
        lines.append(f"{yr}  90.0  80.0  1000.0")
    lines.append("2023  100.0  90.0  1200.0")
    lines.append("2024  110.0  95.0  1100.0")
    lines.append("2025   80.0  70.0   900.0")
    lines.append("2026   80.0  ---    ---")

    rows = parse_met_office_uk_rainfall_txt("\n".join(lines), from_year=2020)
    by_yr = {r["year"]: r for r in rows}
    assert set(by_yr.keys()) == {2020, 2023, 2024, 2025}
    assert by_yr[2023]["lta_mm"] == 1000.0
    assert by_yr[2023]["pct_of_lta_1991_2020"] == 120.0
    assert by_yr[2025]["pct_of_lta_1991_2020"] == 90.0


def test_ea_crosswalk_carries_forward_bathing_and_proximity_retrofit(tmp_path: Path) -> None:
    with LakehouseStore(tmp_path) as store:
        store.upsert_assets(
            [
                Asset(
                    asset_uid="sw:A1",
                    company="southern_water",
                    source_asset_id="A1",
                    site_name="Outfall A1",
                    lat=50.79,
                    lon=-1.09,
                ),
                Asset(
                    asset_uid="ww:W1",
                    company="welsh_water",
                    source_asset_id="W1",
                    site_name="Welsh Coastal W1",
                    lat=51.61,
                    lon=-3.95,
                    water_type="coastal",
                    hydro_receptor_class="coastal_sea",
                ),
            ]
        )
        # 2023 has bathing_water, 2025 omits it -> should carry forward
        store.upsert_ea_annual_returns(
            [
                EAAnnualReturn(
                    unique_id="A1",
                    annual_return_year=2023,
                    water_company_name="Southern Water",
                    bathing_water="Southsea East",
                    counted_spills_12_24hr=5,
                    total_duration_hrs=10.0,
                ),
                EAAnnualReturn(
                    unique_id="A1",
                    annual_return_year=2025,
                    water_company_name="Southern Water",
                    bathing_water=None,
                    counted_spills_12_24hr=3,
                    total_duration_hrs=6.0,
                ),
            ]
        )
        apply_ea_crosswalk(store)
        a1 = store.query_df(
            "SELECT bathing_water_name FROM assets WHERE asset_uid = 'sw:A1'"
        ).to_dicts()[0]
        assert a1["bathing_water_name"] == "Southsea East"

        # Proximity retrofit for Welsh asset
        bw_catalog = [
            {
                "id": "ukw-001",
                "kind": "bathing",
                "name": "Swansea Bay",
                "lat": 51.612,
                "lon": -3.952,
                "classification": "Good",
                "country": "Wales",
            }
        ]
        n = retrofit_bathing_waters_by_proximity(store, bw_catalog, max_km=2.0)
        assert n == 1
        w1 = store.query_df(
            "SELECT bathing_water_name, water_type FROM assets WHERE asset_uid = 'ww:W1'"
        ).to_dicts()[0]
        assert w1["bathing_water_name"] == "Swansea Bay"
        assert w1["water_type"] == "coastal"


def test_protected_waters_geojson_dedup_shellfish_and_export(tmp_path: Path) -> None:
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    (cache_dir / "met_office_uk_rainfall.json").write_text(
        json.dumps(
            [
                {
                    "year": 2025,
                    "rainfall_mm": 900.0,
                    "lta_mm": 1000.0,
                    "pct_of_lta_1991_2020": 90.0,
                    "source": "Met Office HadUK-Grid (UK annual)",
                }
            ]
        ),
        encoding="utf-8",
    )
    (cache_dir / "protected_waters.json").write_text(
        json.dumps(
            [
                {
                    "id": "ukbw-1",
                    "kind": "bathing",
                    "name": "Southsea East",
                    "lat": 50.78,
                    "lon": -1.08,
                    "classification": "Excellent",
                    "country": "England",
                    "source": "EA Bathing Water Quality API",
                }
            ]
        ),
        encoding="utf-8",
    )

    now = datetime(2026, 12, 20, 10, 0, tzinfo=UTC)
    with LakehouseStore(tmp_path) as store:
        store.upsert_assets(
            [
                Asset(
                    asset_uid="uu:S1",
                    company="united_utilities",
                    source_asset_id="S1",
                    site_name="Solway 1",
                    lat=54.85,
                    lon=-3.40,
                    shellfish_water_name="SOLWAY",
                    ea_latest_year=2025,
                    ea_latest_spills=10,
                    ea_latest_hours=20.0,
                ),
                Asset(
                    asset_uid="uu:S2",
                    company="united_utilities",
                    source_asset_id="S2",
                    site_name="Solway 2",
                    lat=54.87,
                    lon=-3.42,
                    shellfish_water_name="Solway",
                    ea_latest_year=2025,
                    ea_latest_spills=5,
                    ea_latest_hours=12.5,
                ),
            ]
        )
        store.insert_observations(
            [
                MonitorObservation(
                    asset_uid="uu:S1",
                    observed_at_utc=now,
                    status_code=StatusCode.DISCHARGING,
                    snapshot_id="snap1",
                ),
                MonitorObservation(
                    asset_uid="uu:S2",
                    observed_at_utc=now,
                    status_code=StatusCode.NOT_DISCHARGING,
                    snapshot_id="snap1",
                ),
            ]
        )
        store.upsert_ea_annual_returns(
            [
                EAAnnualReturn(
                    unique_id="S1",
                    annual_return_year=2025,
                    water_company_name="United Utilities",
                    counted_spills_12_24hr=10,
                    total_duration_hrs=20.0,
                )
            ]
        )

        geo = build_protected_waters_geojson(
            store, cache_path=cache_dir / "protected_waters.json"
        )
        feats = geo["features"]
        sf = [f for f in feats if f["properties"]["kind"] == "shellfish"]
        assert len(sf) == 1
        assert sf[0]["properties"]["name"] == "Solway"
        assert sf[0]["properties"]["outfalls"] == 2
        assert sf[0]["properties"]["discharging"] == 1
        assert sf[0]["properties"]["spills_2025"] == 15
        assert sf[0]["properties"]["hours_2025"] == 32.5

        trends = build_ea_trends(store)
        assert len(trends["uk_rainfall_by_year"]) == 1
        assert trends["uk_rainfall_by_year"][0]["pct_of_lta_1991_2020"] == 90.0

        out_dir = tmp_path / "web_out"
        outputs = export_web_bundles(store, out_dir=out_dir)
        assert "protected_waters_geojson" in outputs
        assert (out_dir / "protected_waters.geojson").exists()
