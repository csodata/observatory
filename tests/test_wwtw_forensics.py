"""Tests for hardened WwTW forensics, EMMA mass balance, NH3 speciation, and ingestion."""

from __future__ import annotations

import json
import zipfile
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
import pytest
import respx

from csodata.analytics.wwtw_forensics import (
    analyze_treatment_efficacy_and_ro,
    audit_dwf_compliance,
    build_wwtw_forensics_bundle,
    compute_ro_concentrate,
    compute_unionized_ammonia,
    detect_early_spills_fft,
    estimate_diurnal_wastewater_fraction,
    estimate_spill_volume_emma,
    run_wwtw_forensics,
)
from csodata.ingest.consents import parse_ea_consents_zip, parse_nrw_consents_csv
from csodata.ingest.wwtw_flows import (
    EA_HYDROLOGY_MEASURES_URL,
    EA_HYDROLOGY_STATIONS_URL,
    fetch_ea_hydrology_wq_samples,
    fetch_ea_national_ammonium_sondes,
    import_ea_dwf_permits,
    import_mcerts_flow_csv,
    import_osm_quality_csv,
    normalize_determinand,
    parse_uk_timestamp,
)
from csodata.schema import Asset, ConsentedDischarge, EAAnnualReturn, SpillEvent, WWTWQualitySample
from csodata.storage import LakehouseStore


def test_emma_budds_farm_eastney_and_havant_audit() -> None:
    """Reproduce SOSCA pp. 7-8 Eastney & Havant TN audit and verify exact EMMA guards."""
    eastney = estimate_spill_volume_emma(
        q_dry_m3=42619.08,
        q_fe_wet_m3=83209.40,
        c_dry=30.8,
        c_wet=18.5,
        c_runoff_range=(1.5, 4.0),
        determinand="total_nitrogen",
        sampling_mode="grab",
        n_mc=2000,
        seed=42,
    )
    assert eastney.tracer_class == "non_conservative"
    assert eastney.physical_consistency_flag == "non_physical_qt_below_qfe"
    assert eastney.q_spill_point_m3 is not None and eastney.q_spill_point_m3 < 0
    assert any("Non-conservative" in c for c in eastney.caveats)

    havant = estimate_spill_volume_emma(
        q_dry_m3=47180.92,
        q_fe_wet_m3=122907.49,
        c_dry=54.4,
        c_wet=14.4,
        c_runoff_range=(0.0, 0.0),
        determinand="total_nitrogen",
        sampling_mode="grab",
        n_mc=2000,
        seed=42,
    )
    assert havant.physical_consistency_flag == "consistent"
    assert havant.q_total_point_m3 == pytest.approx(178239.03, abs=5.0)
    assert havant.q_spill_point_m3 == pytest.approx(55331.54, abs=5.0)
    assert havant.f_ww_point_pct == pytest.approx(26.47, abs=0.1)
    assert havant.q_spill_p05_m3 is not None and havant.q_spill_p50_m3 is not None and havant.q_spill_p95_m3 is not None
    assert havant.q_spill_p05_m3 < havant.q_spill_p50_m3 < havant.q_spill_p95_m3


def test_emma_conservative_chloride_exact_recovery() -> None:
    """Exact two-component EMMA recovers known synthetic spill volume for conservative Cl-."""
    # True Q_d=40,000, C_d=100, Q_spill=20,000, Q_FE=80,000 => Q_T=100,000, Q_r=60,000, C_r=10
    # C_m = (40000*100 + 60000*10) / 100000 = 46.0 mg/L
    res = estimate_spill_volume_emma(
        q_dry_m3=40000.0,
        q_fe_wet_m3=80000.0,
        c_dry=100.0,
        c_wet=46.0,
        c_runoff_range=(10.0, 10.0),
        determinand="chloride",
        sampling_mode="composite_24h",
        n_mc=2000,
        seed=7,
    )
    assert res.tracer_class == "conservative"
    assert res.physical_consistency_flag == "consistent"
    assert res.f_ww_point_pct == pytest.approx(40.0, abs=0.05)
    assert res.q_total_point_m3 == pytest.approx(100000.0, abs=1.0)
    assert res.q_spill_point_m3 == pytest.approx(20000.0, abs=1.0)
    assert res.q_spill_p05_m3 is not None and res.q_spill_p95_m3 is not None
    assert res.q_spill_p05_m3 <= 20000.0 <= res.q_spill_p95_m3


def test_emerson_unionized_ammonia_and_salinity() -> None:
    """Validate Emerson et al. (1975) freshwater Table 1 values and Solent seawater speciation."""
    fw_10 = compute_unionized_ammonia(tan_mg_l=1.0, temp_c=10.0, ph=8.0, salinity_psu=0.0)
    assert fw_10.unionized_fraction == pytest.approx(0.0183, abs=0.0005)

    fw_20 = compute_unionized_ammonia(tan_mg_l=1.0, temp_c=20.0, ph=8.0, salinity_psu=0.0)
    assert fw_20.unionized_fraction == pytest.approx(0.0382, abs=0.0005)

    # Budds Farm crude ammonia 11.8 mg/L TAN in Solent winter seawater (10 C, pH 8.1, 33 PSU)
    solent = compute_unionized_ammonia(tan_mg_l=11.8, temp_c=10.0, ph=8.1, salinity_psu=33.0)
    fw_same = compute_unionized_ammonia(tan_mg_l=11.8, temp_c=10.0, ph=8.1, salinity_psu=0.0)
    assert solent.exceeds_marine_eqs is True
    assert solent.eqs_ratio > 10.0
    assert solent.nh3_n_mg_l < fw_same.nh3_n_mg_l


@pytest.mark.parametrize("recovery", [0.5, 0.75, 0.85])
@pytest.mark.parametrize("rejection", [0.90, 0.95, 1.0])
def test_ro_concentrate_mass_conservation(recovery: float, rejection: float) -> None:
    """Mass balance R * C_perm + (1 - R) * C_roc == C_feed must hold identically."""
    c_feed = 7.75
    out = compute_ro_concentrate(c_feed, recovery=recovery, rejection=rejection)
    reconstructed = recovery * out["c_permeate"] + (1.0 - recovery) * out["c_concentrate"]
    assert reconstructed == pytest.approx(c_feed, abs=1e-3)


def test_dwf_q90_and_diurnal_bst_baseline() -> None:
    """Verify EA Q90 compliance audit and BST/GMT rain-screened diurnal baseline."""
    start_d = date(2023, 1, 1)
    daily_fe = {start_d + timedelta(days=i): 100000.0 + i * 100.0 for i in range(100)}
    rain = {start_d + timedelta(days=i): 0.0 for i in range(100)}
    rain[date(2023, 1, 20)] = 12.0  # rainy day

    audit = audit_dwf_compliance(daily_fe, dwf_consent_m3d=105000.0, rainfall_daily_mm=rain)
    assert audit.days_total == 100
    assert audit.days_exceeding_consent == 49
    assert audit.q90_m3d == pytest.approx(100990.0, abs=50.0)
    assert audit.dry_days_n == 97  # excludes day 20 and day 21 (r1 >= 0.25)

    # Diurnal baseline across BST summer dry day + winter spill day
    tz = ZoneInfo("Europe/London")
    flow_15: list[tuple[datetime, float]] = []
    dry_day = date(2023, 6, 27)
    for step in range(96):
        hh, mm = divmod(step * 15, 60)
        flow_15.append((datetime(2023, 6, 27, hh, mm, tzinfo=tz).astimezone(UTC), 1000.0))
        flow_15.append((datetime(2023, 1, 12, hh, mm, tzinfo=tz).astimezone(UTC), 2000.0))

    spill_iv = [(datetime(2023, 1, 12, 0, 0, tzinfo=UTC), datetime(2023, 1, 12, 23, 45, tzinfo=UTC))]
    diurnal = estimate_diurnal_wastewater_fraction(flow_15, spill_iv, dry_dates={dry_day})
    assert diurnal.n_dry_baseline_days == 1
    assert diurnal.n_spill_steps == 96
    assert diurnal.mean_upper_bound_pct == pytest.approx(50.0, abs=0.1)


def test_hammond_early_spill_fft_detector() -> None:
    """Verify MCERTS +-8% tolerance band and tank-lag trimming in FFT<PFR detection."""
    t0 = datetime(2023, 1, 12, 10, 0, tzinfo=UTC)
    # 4h spill (10:00..14:00); with 30m lag, checked window is 10:30..13:30
    spill = [(t0, t0 + timedelta(hours=4))]
    fft_series = [
        (t0 + timedelta(minutes=15), 500.0),   # trimmed by 30m lag
        (t0 + timedelta(minutes=45), 800.0),   # < 920 (confirmed early spill)
        (t0 + timedelta(minutes=60), 950.0),   # in [920, 1000) (within MCERTS band)
        (t0 + timedelta(minutes=75), 1100.0),  # >= 1000 (compliant)
    ]
    res = detect_early_spills_fft(
        fft_series, spill, fft_consent_ls=1000.0, mcerts_uncertainty_pct=8.0, tank_lag_mins=30
    )
    assert res.total_spill_steps_checked == 3
    assert res.confirmed_early_spill_hours == 0.25
    assert res.within_mcerts_band_hours == 0.25
    assert res.compliant_above_pfr_hours == 0.25
    assert res.affected_spill_events == 1
    assert res.min_fft_during_spill_ls == 800.0
    assert res.max_shortfall_pct == pytest.approx(20.0, abs=0.1)


def test_treatment_efficacy_budds_farm_and_regression() -> None:
    """Reproduce Budds Farm Eastney & Havant TN removal rates and flow degradation slope."""
    eastney = analyze_treatment_efficacy_and_ro(
        [
            {"date": "2023-06-27", "sub_catchment": "eastney", "c_crude": 30.8, "c_final": 10.8},
            {"date": "2023-01-12", "sub_catchment": "eastney", "c_crude": 18.5, "c_final": 7.75},
        ],
        determinand="total_nitrogen",
        ro_recovery=0.75,
        ro_rejection=1.0,
    )
    assert eastney.records[0]["efficacy_pct"] == pytest.approx(64.94, abs=0.02)
    assert eastney.records[1]["efficacy_pct"] == pytest.approx(58.11, abs=0.02)
    assert eastney.ro_concentration_factor == pytest.approx(4.0, abs=0.01)

    # 3-date flow degradation regression
    reg = analyze_treatment_efficacy_and_ro(
        [
            {"date": "2023-06-27", "c_crude": 50.0, "c_final": 10.0},  # 80%
            {"date": "2023-04-01", "c_crude": 30.0, "c_final": 10.5},  # 65%
            {"date": "2023-01-12", "c_crude": 20.0, "c_final": 10.0},  # 50%
        ],
        flow_by_date={
            date(2023, 6, 27): 90000.0,
            date(2023, 4, 1): 140000.0,
            date(2023, 1, 12): 200000.0,
        },
    )
    assert reg.flow_efficacy_slope_per_m3d is not None and reg.flow_efficacy_slope_per_m3d < 0
    assert reg.flow_efficacy_pearson_r is not None and reg.flow_efficacy_pearson_r < -0.95


def test_duckdb_migration_ingest_and_forensics_roundtrip(tmp_path: Path) -> None:
    """End-to-end test of schema migration, permit/MCERTS/OSM CSV ingestion, and CLI runner."""
    assert normalize_determinand("Ammoniacal Nitrogen as N") == "ammonia_n"
    assert parse_uk_timestamp("12/01/2023 11:00").hour == 11

    permit_csv = tmp_path / "permits.csv"
    permit_csv.write_text(
        "ea_permit_id,dwf_consent_m3d,fft_consent_ls,storm_tank_capacity_m3,uv_disinfection,tanker_receiving_centre\n"
        "A00751,108853,983,6968,false,true\n",
        encoding="utf-8",
    )

    mcerts_csv = tmp_path / "mcerts.csv"
    mcerts_csv.write_text(
        "timestamp_utc,stream_type,value,unit\n"
        "2023-01-12T10:30:00Z,fft,850.0,l_s\n"
        "2023-01-12T10:45:00Z,fft,0.0,l_s\n"
        "2023-01-12T00:00:00Z,fe_daily,206116.89,m3_d\n"
        "2023-06-27T00:00:00Z,fe_daily,89800.0,m3_d\n",
        encoding="utf-8",
    )

    osm_csv = tmp_path / "osm.csv"
    osm_csv.write_text(
        "date,sub_catchment,sampling_mode,tn_crude_mg_l,tn_final_mg_l,ammonia_n_crude_mg_l,ammonia_n_final_mg_l\n"
        "12/01/2023 09:45,havant,grab,14.4,7.75,11.8,2.1\n"
        "27/06/2023 10:00,havant,grab,54.4,10.8,32.0,1.2\n",
        encoding="utf-8",
    )

    out_json = tmp_path / "wwtw_forensics.json"
    out_md = tmp_path / "wwtw_forensics.md"

    with LakehouseStore(tmp_path) as store:
        store.upsert_assets(
            [
                Asset(
                    asset_uid="southern_water:SWS00121",
                    company="southern_water",
                    source_asset_id="SWS00121",
                    ea_permit_id="A00751",
                    site_name="BUDDS FARM WWTW",
                )
            ]
        )
        store.upsert_spill_events(
            [
                SpillEvent(
                    event_uid="ev1",
                    asset_uid="southern_water:SWS00121",
                    start_utc=datetime(2023, 1, 12, 9, 0, tzinfo=UTC),
                    end_utc=datetime(2023, 1, 12, 13, 0, tzinfo=UTC),
                    duration_mins=240.0,
                )
            ]
        )

        p_stats = import_ea_dwf_permits(store, permit_csv)
        assert p_stats["assets_updated"] == 1

        f_stats = import_mcerts_flow_csv(
            store, mcerts_csv, asset_uid="southern_water:SWS00121", permit_ref="A00751"
        )
        assert f_stats["rows_imported"] == 4
        assert f_stats["dropouts_flagged"] == 1

        q_stats = import_osm_quality_csv(
            store, osm_csv, asset_uid="southern_water:SWS00121", permit_ref="A00751"
        )
        assert q_stats["samples_imported"] == 8

        report = run_wwtw_forensics(
            store,
            "southern_water:SWS00121",
            out_json=out_json,
            out_md=out_md,
            ro_recovery=0.75,
        )

    assert out_json.exists() and out_md.exists()
    parsed = json.loads(out_json.read_text(encoding="utf-8"))
    assert parsed["dwf_compliance_audit"]["days_exceeding_consent"] == 1
    assert parsed["early_spill_fft_audit"]["confirmed_early_spill_hours"] == 0.25
    assert "total_nitrogen" in report["treatment_efficacy"]
    assert "ammonia_n" in report["treatment_efficacy"]
    assert report["treatment_efficacy"]["ammonia_n"]["records"][0]["crude_nh3"]["exceeds_marine_eqs"] is True


def test_parse_ea_consents_zip_csv_fixture(tmp_path: Path) -> None:
    """Verify parse_ea_consents_zip merges permit and effluent CSVs inside a ZIP."""
    zp = tmp_path / "consents.zip"
    with zipfile.ZipFile(zp, "w") as zf:
        zf.writestr(
            "permits.csv",
            "permit_number,site_name,receiving_water,ngr,dwf_consent_m3d\n"
            "A00751,BUDDS FARM WWTW,LANGSTONE HARBOUR,SU7095205442,\n",
        )
        zf.writestr(
            "effluents.csv",
            "permit_number,dwf_consent_m3d,max_daily_volume\n"
            "A00751,108853,200000\n",
        )
    recs = parse_ea_consents_zip(zp)
    assert len(recs) == 1
    assert recs[0].permit_ref == "A00751"
    assert recs[0].dwf_consent_m3d == pytest.approx(108853.0)
    assert recs[0].max_flow_m3d == pytest.approx(200000.0)
    assert recs[0].lat is not None and recs[0].lon is not None


@respx.mock
async def test_fetch_ea_hydrology_wq_samples_mocked() -> None:
    """Verify EA Hydrology WQ station discovery and reading ingestion."""
    respx.get(EA_HYDROLOGY_STATIONS_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [
                    {
                        "notation": "E02070A",
                        "label": "LITTLE DEEP BIRD HUT",
                        "lat": 50.833,
                        "long": -0.921,
                        "measures": [
                            {"@id": "http://environment.data.gov.uk/hydrology/id/measures/E02070A-amm-i-subdaily-mgL"},
                            {"@id": "http://environment.data.gov.uk/hydrology/id/measures/E02070A-ph-i-subdaily"},
                        ],
                    }
                ]
            },
        )
    )
    respx.get("https://environment.data.gov.uk/hydrology/id/measures/E02070A-amm-i-subdaily-mgL/readings.json").mock(
        return_value=httpx.Response(
            200,
            json={"items": [{"dateTime": "2026-12-19T12:00:00", "value": 1.25}]},
        )
    )
    respx.get("https://environment.data.gov.uk/hydrology/id/measures/E02070A-ph-i-subdaily/readings.json").mock(
        return_value=httpx.Response(
            200,
            json={"items": [{"dateTime": "2026-12-19T12:00:00", "value": 8.1}]},
        )
    )

    async with httpx.AsyncClient() as client:
        stations, samples = await fetch_ea_hydrology_wq_samples(client, lat=50.835, lon=-0.99)

    assert len(stations) == 1
    assert stations[0]["station_id"] == "E02070A"
    assert len(samples) == 2
    dets = {s.determinand: s.value for s in samples}
    assert dets["ammonium"] == pytest.approx(1.25)
    assert dets["ph"] == pytest.approx(8.1)


def test_build_wwtw_forensics_bundle_roundtrip(tmp_path: Path) -> None:
    """Verify build_wwtw_forensics_bundle outputs national, Budds Farm, and Solent sonde sections."""
    out_json = tmp_path / "wwtw_forensics.json"
    with LakehouseStore(tmp_path) as store:
        store.upsert_assets(
            [
                Asset(
                    asset_uid="southern_water:SWS00121",
                    company="southern_water",
                    source_asset_id="SWS00121",
                    ea_permit_id="A00751",
                    site_name="BUDDS FARM WWTW",
                    dwf_consent_m3d=108853.0,
                    fft_consent_ls=983.0,
                    ea_latest_year=2025,
                    ea_latest_spills=52,
                    ea_latest_hours=628.4,
                    consent_source_agency="EA",
                )
            ]
        )
        store.upsert_consented_discharges(
            [ConsentedDischarge(permit_ref="A00751", dwf_consent_m3d=108853.0, source_agency="EA")]
        )
        store.upsert_ea_annual_returns(
            [
                EAAnnualReturn(
                    unique_id="SWS00121",
                    annual_return_year=2025,
                    water_company_name="Southern Water",
                    counted_spills_12_24hr=52,
                    total_duration_hrs=628.4,
                    edm_operation_pct=99.5,
                )
            ]
        )
        store.upsert_wwtw_samples(
            [
                WWTWQualitySample(
                    sample_uid="s1",
                    asset_uid="solent_harbours",
                    sample_point="receiving_water",
                    sub_catchment="e02070a",
                    timestamp_utc=datetime(2026, 12, 19, 12, 0, tzinfo=UTC),
                    sampling_mode="continuous_sonde",
                    determinand="ammonium",
                    value=2.5,
                    unit="mg/L",
                    source_ref="ea_hydrology:E02070A",
                )
            ]
        )
        bundle = build_wwtw_forensics_bundle(
            store,
            solent_stations=[{"station_id": "E02070A", "label": "LITTLE DEEP BIRD HUT", "lat": 50.83, "lon": -0.92}],
            out_json=out_json,
        )

    assert out_json.exists()
    assert bundle["national_dwf_summary"]["assets_with_dwf_consent"] == 1
    assert len(bundle["budds_farm_audit"]["permits"]) == 1
    assert bundle["budds_farm_audit"]["emma_audit"]["eastney"]["physical_consistency_flag"] == "non_physical_qt_below_qfe"
    assert len(bundle["solent_sonde_wq"]["stations"]) == 1
    assert bundle["solent_sonde_wq"]["stations"][0]["peak_nh3_eqs_ratio"] > 1.0


def test_parse_nrw_consents_csv_merges_and_filters(tmp_path: Path) -> None:
    """Verify parse_nrw_consents_csv merges DWF/max-flow rows and skips revoked permits."""
    csv_path = tmp_path / "nrw_permits.csv"
    csv_path.write_text(
        "permit_number,permit_status,operator,site_name,discharge_type,receiving_waters,"
        "outlet_ngr,determinand,limit_1,limit_2,effective_date\n"
        "CG0123401,Effective,Dwr Cymru,CARDIFF WWTW,Treated Sewage,River Taff,"
        "ST1850076000,Dry Weather Flow,55000,,2020-04-01\n"
        "CG0123401,Effective,Dwr Cymru,CARDIFF WWTW,Treated Sewage,River Taff,"
        "ST1850076000,Max Daily Volume,,140000,2020-04-01\n"
        "CG9999999,Revoked,Dwr Cymru,OLD SITE,CSO,Old Stream,"
        "ST1800075000,Dry Weather Flow,100,,2010-01-01\n",
        encoding="utf-8",
    )
    recs = parse_nrw_consents_csv(csv_path)
    assert len(recs) == 1
    rec = recs[0]
    assert rec.permit_ref == "CG0123401"
    assert rec.source_agency == "NRW"
    assert rec.dwf_consent_m3d == pytest.approx(55000.0)
    assert rec.max_flow_m3d == pytest.approx(140000.0)
    assert rec.receiving_water == "River Taff"
    assert rec.lat is not None and rec.lon is not None


@respx.mock
async def test_fetch_ea_national_ammonium_sondes_mocked() -> None:
    """Verify national EA Hydrology ammonium sonde discovery, dedupe, and reading fetch."""
    respx.get(EA_HYDROLOGY_MEASURES_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [
                    {
                        "@id": "http://environment.data.gov.uk/hydrology/id/measures/S1-amm-i-subdaily-mgL",
                        "label": "S1 Ammonium",
                        "station": {
                            "@id": "http://environment.data.gov.uk/hydrology/id/stations/S1",
                            "label": "Station One",
                            "lat": 51.5,
                            "long": -0.1,
                        },
                    },
                    {
                        "@id": "http://environment.data.gov.uk/hydrology/id/measures/S1-amm-duplicate",
                        "station": {
                            "@id": "http://environment.data.gov.uk/hydrology/id/stations/S1",
                            "label": "Station One",
                        },
                    },
                    {
                        "@id": "http://environment.data.gov.uk/hydrology/id/measures/S2-amm-i-subdaily-mgL",
                        "station": {
                            "@id": "http://environment.data.gov.uk/hydrology/id/stations/S2",
                            "label": "Station Two",
                            "lat": 52.1,
                            "long": -1.2,
                        },
                    },
                ]
            },
        )
    )
    respx.get("https://environment.data.gov.uk/hydrology/id/measures/S1-amm-i-subdaily-mgL/readings.json").mock(
        return_value=httpx.Response(
            200,
            json={
                "items": [
                    {"dateTime": "2026-12-19T12:00:00", "value": 0.42},
                    {"dateTime": "2026-12-19T12:15:00", "value": 0.55},
                ]
            },
        )
    )
    respx.get("https://environment.data.gov.uk/hydrology/id/measures/S2-amm-i-subdaily-mgL/readings.json").mock(
        return_value=httpx.Response(500, json={"error": "upstream error"})
    )

    async with httpx.AsyncClient() as client:
        stations, samples = await fetch_ea_national_ammonium_sondes(
            client, max_stations=10, limit_per_measure=5
        )

    assert len(stations) == 1
    assert stations[0]["station_id"] == "S1"
    assert stations[0]["readings_fetched"] == 2
    assert len(samples) == 2
    assert all(s.asset_uid == "uk_ea_sondes" for s in samples)
    assert all(s.determinand == "ammonium" for s in samples)
    assert all(s.unit == "mg/L" for s in samples)
    assert sorted(s.value for s in samples) == pytest.approx([0.42, 0.55])
