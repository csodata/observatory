"""Tests for Phase 3: Consented Discharges cross-walk, AONB/Senedd boundary joiner, and entity_index.json."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from csodata.export.entity_index import build_entity_index
from csodata.ingest.boundaries import apply_boundaries_to_store
from csodata.ingest.consents import import_consents_csv, normalize_permit_ref, parse_osgb_ngr
from csodata.schema import Asset, EAAnnualReturn, MonitorObservation, StatusCode
from csodata.storage import LakehouseStore


def test_normalize_permit_and_ngr() -> None:
    assert normalize_permit_ref(" epr/ab-1234 cd ") == "EPRAB1234CD"
    e, n = parse_osgb_ngr("SZ 63400 98200")
    assert e == 463400.0
    assert n == 98200.0


def test_consents_import_and_coord_discrepancy(tmp_path: Path) -> None:
    csv_path = tmp_path / "consents.csv"
    csv_path.write_text(
        "permit_number,site_name,receiving_water,lat,lon,dwf_consent_m3d\n"
        "EPR/AB1234CD,Test STW,River Test,50.9000,-1.4000,1250.5\n",
        encoding="utf-8",
    )
    with LakehouseStore(tmp_path) as store:
        store.upsert_assets(
            [
                Asset(
                    asset_uid="sw:1",
                    company="southern_water",
                    source_asset_id="1",
                    ea_permit_id="EPRAB1234CD",
                    site_name="Test Outfall",
                    lat=50.9100,  # ~1.1 km north of permit coord
                    lon=-1.4000,
                )
            ]
        )
        stats = import_consents_csv(store, csv_path, source_agency="EA")
        assert stats.records_loaded == 1
        assert stats.assets_matched == 1
        assert stats.coord_discrepancies_gt_500m == 1

        row = store.query_df(
            "SELECT dwf_consent_m3d, consent_receiving_water, consent_coord_diff_m FROM assets WHERE asset_uid = 'sw:1'"
        ).to_dicts()[0]
        assert row["dwf_consent_m3d"] == 1250.5
        assert row["consent_receiving_water"] == "River Test"
        assert row["consent_coord_diff_m"] > 1000.0


def test_boundaries_join_and_entity_index(tmp_path: Path) -> None:
    # Simple square polygon around (-1.0, 51.0) to (-0.9, 51.1)
    aonb_geo = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"NAME": "South Downs"},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [
                            [-1.0, 51.0],
                            [-0.9, 51.0],
                            [-0.9, 51.1],
                            [-1.0, 51.1],
                            [-1.0, 51.0],
                        ]
                    ],
                },
            }
        ],
    }
    senedd_geo = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"SENC22NM": "Cardiff South and Penarth"},
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [
                            [-3.3, 51.4],
                            [-3.1, 51.4],
                            [-3.1, 51.5],
                            [-3.3, 51.5],
                            [-3.3, 51.4],
                        ]
                    ],
                },
            }
        ],
    }

    now = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
    with LakehouseStore(tmp_path) as store:
        store.upsert_assets(
            [
                Asset(
                    asset_uid="sw:in",
                    company="southern_water",
                    source_asset_id="IN1",
                    site_name="Inside AONB",
                    lat=51.05,
                    lon=-0.95,
                    constituency="Chichester",
                    bathing_water_name="Southsea East",
                    ea_latest_year=2025,
                    ea_latest_spills=20,
                    ea_latest_hours=100.0,
                    ea_latest_edm_pct=40.0,
                ),
                Asset(
                    asset_uid="sw:buf",
                    company="southern_water",
                    source_asset_id="BUF1",
                    site_name="100m outside AONB",
                    lat=51.1009,  # ~100 m north of 51.1
                    lon=-0.95,
                    constituency="Chichester",
                    ea_latest_year=2025,
                    ea_latest_spills=5,
                    ea_latest_hours=20.0,
                    ea_latest_edm_pct=0.0,
                ),
                Asset(
                    asset_uid="ww:cardiff",
                    company="welsh_water",
                    source_asset_id="W1",
                    site_name="Cardiff CSO",
                    lat=51.45,
                    lon=-3.2,
                    shellfish_water_name="SOLWAY",
                    ea_latest_year=2025,
                    ea_latest_spills=10,
                    ea_latest_hours=50.0,
                    ea_latest_edm_pct=99.0,
                ),
            ]
        )
        store.insert_observations(
            [
                MonitorObservation(
                    asset_uid="sw:in",
                    observed_at_utc=now,
                    status_code=StatusCode.DISCHARGING,
                    snapshot_id="s1",
                ),
                MonitorObservation(
                    asset_uid="ww:cardiff",
                    observed_at_utc=now,
                    status_code=StatusCode.NOT_DISCHARGING,
                    snapshot_id="s1",
                ),
            ]
        )
        store.upsert_ea_annual_returns(
            [
                EAAnnualReturn(
                    unique_id="IN1",
                    annual_return_year=2025,
                    water_company_name="Southern Water",
                    counted_spills_12_24hr=20,
                    total_duration_hrs=100.0,
                ),
                EAAnnualReturn(
                    unique_id="BUF1",
                    annual_return_year=2025,
                    water_company_name="Southern Water",
                    counted_spills_12_24hr=5,
                    total_duration_hrs=20.0,
                ),
            ]
        )

        bstats = apply_boundaries_to_store(
            store, aonb_geojson=aonb_geo, senedd_geojson=senedd_geo, aonb_buffer_m=200.0
        )
        assert bstats.aonb_features == 1
        assert bstats.aonb_assets_matched == 2  # inside + 100m buffer
        assert bstats.senedd_features == 1
        assert bstats.senedd_assets_matched == 1

        idx = build_entity_index(store)
        assert idx["counts"]["constituency"] == 1
        assert idx["counts"]["aonb"] == 1
        assert idx["counts"]["senedd"] == 1
        assert idx["counts"]["beach"] == 1
        assert idx["counts"]["shellfish"] == 1
        aonb_ent = idx["entities"]["aonb"][0]
        assert aonb_ent["name"] == "South Downs"
        assert aonb_ent["assets"] == 2
        assert aonb_ent["low_reporting_lt50"] == 1
        assert aonb_ent["zero_reporting"] == 1
        assert aonb_ent["latest_hours_per_monitor"] == 60.0
