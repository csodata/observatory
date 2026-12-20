"""Tests for EA/Wales monitor fault/vintage metadata, EIR sensor CSV importer, and DuckDB migrations."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import duckdb

from csodata.export.web_bundle import export_web_bundles
from csodata.ingest.ea_registry import (
    apply_ea_crosswalk,
    normalize_edm_fault_reason,
    parse_ea_return_record,
    parse_edm_commission,
    parse_wales_rt_record,
)
from csodata.ingest.sensors import (
    import_sensor_csv,
    normalize_sensor_type,
    normalize_telemetry_mode,
)
from csodata.schema import Asset, MonitorObservation, StatusCode
from csodata.storage import LakehouseStore


def test_parse_edm_commission_formats() -> None:
    assert parse_edm_commission("Pre-2010", None) == (None, "pre_2016", "Pre-2010")
    assert parse_edm_commission(None, "Commissioned pre-2016 - full year data expected") == (
        None,
        "pre_2016",
        "Pre-2016",
    )
    assert parse_edm_commission(None, "Commissioned in 2018 - full year data expected") == (
        2018,
        "2016_2019",
        "2018",
    )
    assert parse_edm_commission(None, "Apr 2023") == (2023, "2022_2023", "2023")
    assert parse_edm_commission("2025", None) == (2025, "2024_plus", "2025")
    assert parse_edm_commission(2020, None) == (2020, "2020_2021", "2020")
    assert parse_edm_commission(None, "EDM not technically feasible at this overflow") == (
        None,
        None,
        None,
    )
    assert parse_edm_commission(None, None) == (None, None, None)


def test_normalize_edm_fault_reason() -> None:
    assert normalize_edm_fault_reason("Sensor failure / issue") == "sensor_failure"
    assert (
        normalize_edm_fault_reason("Access - Unable to retrieve data from non-telemetry data logger")
        == "non_telemetry_logger"
    )
    assert normalize_edm_fault_reason("Comms failure / issue") == "comms_failure"
    assert (
        normalize_edm_fault_reason("Telemetry or data archiving failure / issue")
        == "telemetry_failure"
    )
    assert normalize_edm_fault_reason("Power failure / issue") == "power_failure"
    assert normalize_edm_fault_reason("Installation set-up/design issue") == "install_design"
    assert (
        normalize_edm_fault_reason("Capital / maintenance works affect EDM operation")
        == "maintenance_works"
    )
    assert (
        normalize_edm_fault_reason("No longer operational as an overflow - permit revoked")
        == "revoked_decommissioned"
    )
    assert normalize_edm_fault_reason("Other - unknown") == "other"
    assert normalize_edm_fault_reason(None) is None


def test_normalize_sensor_type_and_telemetry() -> None:
    assert normalize_sensor_type("Mechanical ballcock float") == "float_switch"
    assert normalize_sensor_type("Float switch") == "float_switch"
    assert normalize_sensor_type("Tilt switch") == "tilt_switch"
    assert normalize_sensor_type("Optical IR level probe") == "optical"
    assert normalize_sensor_type("Ultrasonic non-contact") == "ultrasonic"
    assert normalize_sensor_type("60GHz mmWave Radar") == "radar"
    assert normalize_sensor_type("Hydrostatic pressure transducer") == "pressure_transducer"
    assert normalize_sensor_type("Conductivity electrode") == "conductivity_probe"
    assert normalize_sensor_type("Pump run current") == "pump_run"
    assert normalize_sensor_type("Magflow area-velocity") == "flow_meter"
    assert normalize_sensor_type("Dual ultrasonic / pressure hybrid") == "hybrid"
    assert normalize_sensor_type("Something custom") == "other"

    assert normalize_telemetry_mode("Cellular 4G telemetry") == "telemetry"
    assert normalize_telemetry_mode("Non-telemetry local logger") == "local_logger"
    assert normalize_telemetry_mode("SCADA") == "scada"
    assert normalize_telemetry_mode(None) is None


def test_end_to_end_ea_faults_vintage_and_eir_sensors(tmp_path: Path) -> None:
    now = datetime(2026, 12, 20, 9, 0, tzinfo=UTC)
    ea_2023 = parse_ea_return_record(
        {
            "unique_id": "THM001",
            "annual_return_year": "2023",
            "water_company_name": "Thames Water",
            "site_name_ea_condat": "Test CSO 1",
            "permit_reference_ea_condat": "TEMP.001",
            "initial_edm_commission_date": "Commissioned in 2018 - full year data expected",
            "edm_operation_percent_calculated": 74.0,
            "edm_operation_reporting_percent_primary_reason_less_than_90_perc": "Sensor failure / issue",
        }
    )
    ea_2025 = parse_ea_return_record(
        {
            "unique_id": "THM001",
            "annual_return_year": "2025",
            "water_company_name": "Thames Water",
            "site_name_ea_condat": "Test CSO 1",
            "permit_reference_ea_condat": "TEMP.001",
            "data_start_calendar_year": None,
            "edm_operation_percent_calculated": 65.0,
            "edm_operation_reporting_percent_primary_reason_less_than_90_perc": (
                "Access - Unable to retrieve data from non-telemetry data logger"
            ),
        }
    )
    wales_2025 = parse_wales_rt_record(
        {
            "OBJECTID": 10,
            "waterCompanyName": "Dwr Cymru Welsh Water",
            "siteNameEA": "Wales CSO",
            "permitReferenceEA": "AN001",
            "permitReferenceWaSC": 999,
            "edmCommissionYear": 2021,
            "edmOperationPercent": 81.2,
            "edmOperationReason": "Comms failure / issue",
        },
        year=2025,
    )
    assert ea_2023 is not None and ea_2025 is not None and wales_2025 is not None

    csv_path = tmp_path / "eir_sensors.csv"
    csv_path.write_text(
        "uid,permit_number,site_name,company,technology,telemetry,make,model,mcerts,install_year\n"
        "THM001,TEMP.001,Test CSO 1,thames_water,Mechanical ballcock,Local non-telemetry logger,Detectronic,MSFM,Yes,2018\n"
        ",AN001,Wales CSO,welsh_water,Optical IR probe,Cellular telemetry,Pulsar,dB3,No,2021\n",
        encoding="utf-8",
    )

    with LakehouseStore(tmp_path) as store:
        store.upsert_assets(
            [
                Asset(
                    asset_uid="thames_water:THM001",
                    company="thames_water",
                    source_asset_id="THM001",
                    ea_permit_id="TEMP.001",
                    lat=51.5,
                    lon=-0.1,
                ),
                Asset(
                    asset_uid="welsh_water:WALES_ID",
                    company="welsh_water",
                    source_asset_id="WALES_ID",
                    ea_permit_id="AN001",
                    lat=51.6,
                    lon=-3.2,
                ),
            ]
        )
        store.insert_observations(
            [
                MonitorObservation(
                    asset_uid="thames_water:THM001",
                    observed_at_utc=now,
                    status_code=StatusCode.NOT_DISCHARGING,
                    snapshot_id="s1",
                ),
                MonitorObservation(
                    asset_uid="welsh_water:WALES_ID",
                    observed_at_utc=now,
                    status_code=StatusCode.OFFLINE,
                    snapshot_id="s1",
                ),
            ]
        )
        store.upsert_ea_annual_returns([ea_2023, ea_2025, wales_2025])
        apply_ea_crosswalk(store)

        stats = import_sensor_csv(store, csv_path, source_eir_ref="EIR-TEST-01")
        assert stats.rows_read == 2
        assert stats.rows_stored == 2
        assert stats.assets_matched == 2
        assert stats.by_sensor_type == {"float_switch": 1, "optical": 1}

        out_dir = tmp_path / "web_out"
        outputs = export_web_bundles(store, out_dir=out_dir)
        assert "monitor_hardware_json" in outputs

        hw = json.loads((out_dir / "monitor_hardware.json").read_text(encoding="utf-8"))
        assert hw["total_live_assets"] == 2
        assert hw["matched_vintage_assets"] == 2
        assert hw["disclosed_sensor_assets"] == 2
        assert hw["faulted_latest_assets"] == 2
        assert hw["non_telemetry_logger_all_years"] == 1
        assert len(hw["chronic_fault_outfalls"]) == 1
        assert hw["chronic_fault_outfalls"][0]["fault_years"] == 2

        geo = json.loads((out_dir / "uk_outfalls.geojson").read_text(encoding="utf-8"))
        by_uid = {f["properties"]["u"]: f["properties"] for f in geo["features"]}
        thm = by_uid["thames_water:THM001"]
        assert thm["fr"] == "non_telemetry_logger"
        assert thm["fy"] == 2
        assert thm["cc"] == "2016_2019"
        assert thm["cl"] == "2018"
        assert thm["st"] == "float_switch"
        assert thm["sm"] == "local_logger"

        wal = by_uid["welsh_water:WALES_ID"]
        assert wal["fr"] == "comms_failure"
        assert wal["cc"] == "2020_2021"
        assert wal["st"] == "optical"


def test_legacy_duckdb_migration_and_explicit_upserts(tmp_path: Path) -> None:
    """Ensure existing DuckDBs without new columns migrate cleanly and upserts don't fail."""
    db_path = tmp_path / "csodata.duckdb"
    con = duckdb.connect(str(db_path))
    con.execute(
        """
        CREATE TABLE assets (
            asset_uid VARCHAR PRIMARY KEY,
            company VARCHAR NOT NULL,
            source_asset_id VARCHAR NOT NULL,
            ea_permit_id VARCHAR,
            site_name VARCHAR,
            legacy_overflow_site_id BIGINT,
            legacy_associated_site_id BIGINT,
            lat DOUBLE,
            lon DOUBLE,
            osgb_easting DOUBLE,
            osgb_northing DOUBLE,
            receiving_water VARCHAR,
            water_type VARCHAR NOT NULL DEFAULT 'unknown',
            asset_type VARCHAR NOT NULL DEFAULT 'cso',
            dwf_consent_m3d DOUBLE,
            protected_designations_json VARCHAR NOT NULL DEFAULT '[]',
            nearest_rain_gauge_id VARCHAR,
            nearest_tide_station_id VARCHAR
        );
        CREATE TABLE ea_annual_returns (
            unique_id VARCHAR NOT NULL,
            annual_return_year INTEGER NOT NULL,
            water_company_name VARCHAR NOT NULL,
            site_name_ea VARCHAR,
            site_name_wasc VARCHAR,
            permit_ref VARCHAR,
            asset_type VARCHAR,
            bathing_water VARCHAR,
            shellfish_water VARCHAR,
            wfd_waterbody_id VARCHAR,
            wfd_waterbody_name VARCHAR,
            constituency VARCHAR,
            local_authority VARCHAR,
            counted_spills_12_24hr INTEGER,
            total_duration_hrs DOUBLE,
            edm_operation_pct DOUBLE,
            longterm_avg_spills DOUBLE,
            ngr_easting DOUBLE,
            ngr_northing DOUBLE,
            PRIMARY KEY (unique_id, annual_return_year)
        );
        """
    )
    con.close()

    with LakehouseStore(tmp_path) as store:
        n_a = store.upsert_assets(
            [
                Asset(
                    asset_uid="southern_water:S1",
                    company="southern_water",
                    source_asset_id="S1",
                )
            ]
        )
        assert n_a == 1
        rec = parse_ea_return_record(
            {
                "unique_id": "S1",
                "annual_return_year": 2025,
                "water_company_name": "Southern Water",
                "data_start_calendar_year": "2020",
            }
        )
        assert rec is not None
        n_e = store.upsert_ea_annual_returns([rec])
        assert n_e == 1
