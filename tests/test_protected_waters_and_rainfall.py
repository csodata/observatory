"""Tests for Met Office UK annual rainfall, protected waters retrofit, and GeoJSON export."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from csodata.export.entity_index import build_entity_index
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


def test_rainfall_is_exported_without_a_synced_copy(tmp_path: Path) -> None:
    """The scheduled build never runs sync-protected-waters, so the packaged figures must fill in."""
    with LakehouseStore(tmp_path) as store:
        rows = build_ea_trends(store)["uk_rainfall_by_year"]
    assert [r["year"] for r in rows] == [2020, 2021, 2022, 2023, 2024, 2025]
    for r in rows:
        assert r["pct_of_lta_1991_2020"] == round(r["rainfall_mm"] / r["lta_mm"] * 100, 1)

    # A synced copy wins. An empty or broken one does not.
    synced = tmp_path / "cache" / "met_office_uk_rainfall.json"
    synced.parent.mkdir(parents=True, exist_ok=True)
    for text, years in (('[{"year": 2030}]', [2030]), ("[]", [r["year"] for r in rows]), ("{", [r["year"] for r in rows])):
        synced.write_text(text, encoding="utf-8")
        with LakehouseStore(tmp_path) as store:
            assert [r["year"] for r in build_ea_trends(store)["uk_rainfall_by_year"]] == years


def test_recent_48h_anchored_to_observed_at_not_wall_clock(tmp_path: Path) -> None:
    """Historical snapshots must classify recent_48h relative to observed_at_utc, not now()."""
    obs_time = datetime(2025, 1, 10, 12, 0, tzinfo=UTC)
    ended_32h_prior = datetime(2025, 1, 9, 4, 0, tzinfo=UTC)
    ended_60h_prior = datetime(2025, 1, 8, 0, 0, tzinfo=UTC)

    with LakehouseStore(tmp_path) as store:
        store.upsert_assets(
            [
                Asset(
                    asset_uid="sev:RECENT",
                    company="severn_trent",
                    source_asset_id="RECENT",
                    site_name="Recent CSO",
                    lat=52.6,
                    lon=-1.8,
                    bathing_water_name="Test Beach",
                    constituency="Test Const",
                ),
                Asset(
                    asset_uid="sev:OLD",
                    company="severn_trent",
                    source_asset_id="OLD",
                    site_name="Old CSO",
                    lat=52.61,
                    lon=-1.81,
                    bathing_water_name="Test Beach",
                    constituency="Test Const",
                ),
            ]
        )
        store.insert_observations(
            [
                MonitorObservation(
                    asset_uid="sev:RECENT",
                    observed_at_utc=obs_time,
                    status_code=StatusCode.NOT_DISCHARGING,
                    latest_event_end_utc=ended_32h_prior,
                    snapshot_id="snap_hist",
                ),
                MonitorObservation(
                    asset_uid="sev:OLD",
                    observed_at_utc=obs_time,
                    status_code=StatusCode.NOT_DISCHARGING,
                    latest_event_end_utc=ended_60h_prior,
                    snapshot_id="snap_hist",
                ),
            ]
        )

        out_dir = tmp_path / "web_out"
        export_web_bundles(store, out_dir=out_dir)
        gj = json.loads((out_dir / "uk_outfalls.geojson").read_text(encoding="utf-8"))
        by_id = {f["properties"]["id"]: f["properties"]["s"] for f in gj["features"]}
        assert by_id["RECENT"] == "recent_48h"
        assert by_id["OLD"] == "not_discharging"

        summary = json.loads((out_dir / "summary_stats.json").read_text(encoding="utf-8"))
        assert summary["total_recent_48h"] == 1

        eidx = build_entity_index(store)
        const = [e for e in eidx["entities"]["constituency"] if e["name"] == "Test Const"][0]
        assert const["recent_48h"] == 1

        pw = build_protected_waters_geojson(store, cache_path=tmp_path / "missing_pw.json")
        bw = [f for f in pw["features"] if f["properties"]["name"] == "Test Beach"][0]
        assert bw["properties"]["recent_48h"] == 1


def test_map_counts_a_monitor_towards_every_water_its_record_names(tmp_path: Path) -> None:
    """Official waters must not read "0 monitors" because a record names two waters."""
    now = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)
    names = {"A1": "Southsea East; Eastney", "A2": "Southsea East"}
    with LakehouseStore(tmp_path) as store:
        store.upsert_assets(
            [
                Asset(
                    asset_uid=f"southern_water:{uid}",
                    company="southern_water",
                    source_asset_id=uid,
                    site_name=uid,
                    lat=50.79,
                    lon=-1.09,
                    bathing_water_name=name,
                    shellfish_water_name="Langstone Harbour; Portsmouth Harbour",
                )
                for uid, name in names.items()
            ]
        )
        store.insert_observations(
            [
                MonitorObservation(
                    asset_uid=f"southern_water:{uid}",
                    observed_at_utc=now,
                    status_code=StatusCode.DISCHARGING,
                    snapshot_id="s",
                )
                for uid in names
            ]
        )
        official = {"name": "Southsea East", "lat": 50.78, "lon": -1.08, "classification": "Sufficient"}
        features = build_protected_waters_geojson(store, cached_bw=[official])["features"]
        pages = build_entity_index(store)["entities"]

    on_map = {f["properties"]["name"]: f["properties"] for f in features}
    assert {n: (p["outfalls"], p["discharging"], p["classification"]) for n, p in on_map.items()} == {
        "Southsea East": (2, 2, "Sufficient"),
        "Eastney": (1, 1, "Designated"),
        "Langstone Harbour": (2, 2, "Shellfish water"),
        "Portsmouth Harbour": (2, 2, "Shellfish water"),
    }
    # The place pages count the same monitors.
    for e in pages["beach"] + pages["shellfish"]:
        assert (e["assets"], e["discharging"]) == (on_map[e["name"]]["outfalls"], on_map[e["name"]]["discharging"])
