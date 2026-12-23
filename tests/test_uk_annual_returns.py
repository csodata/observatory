"""Unit tests for UK-wide (England, Wales, Scotland) annual returns & 2-pass cross-walk."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from csodata.export.data_checks import build_data_checks
from csodata.export.entity_index import build_entity_index
from csodata.export.web_bundle import build_ea_trends
from csodata.ingest.bathing_waters import OfficialWaters
from csodata.ingest.ea_registry import (
    apply_ea_crosswalk,
    parse_ea_return_record,
    parse_excel_duration_hours,
    parse_scotland_official_record,
    parse_scotland_rt_record,
    parse_wales_rt_record,
    separate_shared_keys,
)
from csodata.schema import Asset, EAAnnualReturn
from csodata.storage import LakehouseStore


def test_parse_pre_2024_ea_fallback_uids() -> None:
    rec_old = parse_ea_return_record(
        {
            "unique_id": None,
            "old_unique_id_pre_2024": "YWS00511",
            "GlobalID": "807f2477-0000-0000-0000-000000000000",
            "OBJECTID": 42,
            "annual_return_year": 2023,
            "water_company_name": "Yorkshire Water",
            "permit_reference_ea_condat": "27/27/0051",
            "counted_spills_12_24hr_calculated": 18,
            "total_spill_duration_hrs_calculated": 42.5,
        }
    )
    assert rec_old is not None
    assert rec_old.unique_id == "YWS00511"
    assert rec_old.annual_return_year == 2023

    rec_row = parse_ea_return_record(
        {
            "unique_id": None,
            "old_unique_id_pre_2024": None,
            "permit_reference_ea_condat": "PERMIT-99",
            "GlobalID": "11111111-aaaa",
            "OBJECTID": 99,
            "annual_return_year": 2021,
            "water_company_name": "Anglian Water",
        }
    )
    assert rec_row is not None
    assert rec_row.unique_id == "ea_2021_11111111-aaaa"
    assert rec_row.permit_ref == "PERMIT-99"

    rec_obj = parse_ea_return_record(
        {
            "unique_id": None,
            "old_unique_id_pre_2024": None,
            "permit_reference_ea_condat": "Not in consents database",
            "GlobalID": None,
            "OBJECTID": 777,
            "annual_return_year": 2022,
            "water_company_name": "Thames Water",
        }
    )
    assert rec_obj is not None
    assert rec_obj.unique_id == "ea_2022_777"


def test_parse_wales_rt_record() -> None:
    rec = parse_wales_rt_record(
        {
            "OBJECTID": 1,
            "waterCompanyName": "Dwr Cymru Welsh Water",
            "siteNameEA": "Trevethin CSO",
            "permitReferenceEA": "AA0009401",
            "permitReferenceWaSC": 72282,
            "countedSpills": 12,
            "totalDurationAllSpillsHrs": 30.25,
            "edmOperationPercent": 39.1,
            "constituencyWestminster": "Torfaen",
            "localAuthority": "Torfaen",
            "Eastings": 327675,
            "Northings": 201786,
            "UID": None,
        },
        year=2025,
    )
    assert rec is not None
    assert rec.unique_id == "DCWW_72282_AA0009401"
    assert rec.permit_ref == "AA0009401"
    assert rec.constituency == "Torfaen"
    assert rec.counted_spills_12_24hr == 12
    assert rec.total_duration_hrs == 30.25


def test_parse_excel_duration_and_scotland_unpivot() -> None:
    assert parse_excel_duration_hours(-2209161600000) == 0.0
    assert parse_excel_duration_hours(-2208864838000) == 82.43
    assert parse_excel_duration_hours("12:30:00") == 12.5
    assert parse_excel_duration_hours(14.25) == 14.25

    official_recs = parse_scotland_official_record(
        {
            "Asset_ID": "CSO001319",
            "Permit_Number": "CAR/L/1026106",
            "Asset_Name": "TEST SCOTLAND CSO",
            "Type_of_Overflow_CSO_SSSO_EO": "CSO",
            "Local_Authority_Area": "North Lanarkshire",
            "Discharge_Receiving_Water": "North Burn",
            "X_Co_ordinate": 276564,
            "Y_Co_ordinate": 666431,
            "Overflow_Events_2021": 29,
            "Duration_2021__h_mm_ss_": -2208865500000,
            "Overflow_Events_2025": 37,
            "Duration_2025__h_mm_ss_": -2208864838000,
            "Data_Days_2025": 365,
        },
        target_years={2021, 2025},
    )
    by_yr = {r.annual_return_year: r for r in official_recs}
    assert set(by_yr.keys()) == {2021, 2025}
    assert by_yr[2025].permit_ref == "CAR/L/1026106"
    assert by_yr[2025].total_duration_hrs == 82.43
    assert by_yr[2025].data_days == 365
    assert by_yr[2025].overflow_events == 37
    # Events and days with data are never stored as 12/24 h counts or operability
    assert by_yr[2025].counted_spills_12_24hr is None
    assert by_yr[2025].edm_operation_pct is None

    rt_recs = parse_scotland_rt_record(
        {
            "uid": "CSO001319",
            "assetName": "TEST SCOTLAND CSO",
            "assetType": "CSO",
            "localAuthority": "North Lanarkshire",
            "constituencyWestminster": "Airdrie and Shotts",
            "countedSpills2025": 37,
            "totalDurationAllSpillsHrs2025": 82.43,
            "noOfDaysData2025": 365,
        },
        target_years={2025},
        permit_by_uid={"CSO001319": "CAR/L/1026106"},
    )
    assert len(rt_recs) == 1
    assert rt_recs[0].permit_ref == "CAR/L/1026106"
    assert rt_recs[0].constituency == "Airdrie and Shotts"
    assert rt_recs[0].overflow_events == 37
    assert rt_recs[0].counted_spills_12_24hr is None


def test_two_pass_uk_crosswalk(tmp_path: Path) -> None:
    with LakehouseStore(tmp_path / "lake") as store:
        assets = [
            Asset(
                asset_uid="yorkshire_water:YWS00511",
                company="yorkshire_water",
                source_asset_id="YWS00511",
                site_name="Yorkshire Outfall",
                lat=53.8,
                lon=-1.5,
            ),
            Asset(
                asset_uid="scottish_water:CSO001319",
                company="scottish_water",
                source_asset_id="CSO001319",
                ea_permit_id="CAR/L/1026106",
                site_name="Scotland Outfall",
                local_authority="North Lanarkshire",
                lat=55.8,
                lon=-4.0,
            ),
            Asset(
                asset_uid="welsh_water:DCWW100",
                company="welsh_water",
                source_asset_id="DCWW100",
                ea_permit_id="AA0009401",
                site_name="Welsh Outfall",
                osgb_easting=327680.0,
                osgb_northing=201790.0,
                bathing_water_name="Existing Beach",
                water_type="coastal",
                lat=51.7,
                lon=-3.0,
            ),
        ]
        store.upsert_assets(assets)

        en = parse_ea_return_record(
            {
                "unique_id": "YWS00511",
                "annual_return_year": 2025,
                "water_company_name": "Yorkshire Water",
                "westcont_area_name_calculated": "Leeds Central",
                "counted_spills_12_24hr_calculated": 10,
                "total_spill_duration_hrs_calculated": 25.0,
                "edm_operation_percent_calculated": 99.5,
            }
        )
        sc = parse_scotland_rt_record(
            {
                "uid": "CSO001319",
                "constituencyWestminster": "Airdrie and Shotts",
                "countedSpills2025": 37,
                "totalDurationAllSpillsHrs2025": 82.43,
                "noOfDaysData2025": 365,
            },
            target_years={2025},
            permit_by_uid={"CSO001319": "CAR/L/1026106"},
        )[0]
        # Two Welsh returns sharing same permit; nearest OSGB (327675, 201786) should win
        wa_near = parse_wales_rt_record(
            {
                "waterCompanyName": "Dwr Cymru Welsh Water",
                "permitReferenceEA": "AA0009401",
                "permitReferenceWaSC": 72282,
                "countedSpills": 12,
                "totalDurationAllSpillsHrs": 30.25,
                "edmOperationPercent": 98.0,
                "constituencyWestminster": "Torfaen",
                "Eastings": 327675,
                "Northings": 201786,
            },
            year=2025,
        )
        wa_far = parse_wales_rt_record(
            {
                "waterCompanyName": "Dwr Cymru Welsh Water",
                "permitReferenceEA": "AA0009401",
                "permitReferenceWaSC": 99999,
                "countedSpills": 99,
                "totalDurationAllSpillsHrs": 500.0,
                "edmOperationPercent": 50.0,
                "constituencyWestminster": "Wrong Far Place",
                "Eastings": 200000,
                "Northings": 200000,
            },
            year=2025,
        )
        assert en and wa_near and wa_far
        store.upsert_ea_annual_returns([en, sc, wa_near, wa_far])

        matched, coastal = apply_ea_crosswalk(store)
        assert matched == 3
        assert coastal == 1

        rows = {
            r["asset_uid"]: r
            for r in store.query_df(
                "SELECT asset_uid, ea_latest_spills, ea_latest_events, constituency, local_authority, bathing_water_name FROM assets"
            ).to_dicts()
        }
        assert rows["yorkshire_water:YWS00511"]["ea_latest_spills"] == 10
        assert rows["scottish_water:CSO001319"]["ea_latest_spills"] is None
        assert rows["scottish_water:CSO001319"]["ea_latest_events"] == 37
        assert rows["scottish_water:CSO001319"]["local_authority"] == "North Lanarkshire"
        assert rows["welsh_water:DCWW100"]["ea_latest_spills"] == 12
        assert rows["welsh_water:DCWW100"]["constituency"] == "Torfaen"
        assert rows["welsh_water:DCWW100"]["bathing_water_name"] == "Existing Beach"


def _ea_2021(global_id: str, spills: int, hours: float) -> EAAnnualReturn:
    rec = parse_ea_return_record(
        {
            "unique_id": None,
            "old_unique_id_pre_2024": None,
            "permit_reference_ea_condat": "AN0123401",
            "GlobalID": global_id,
            "OBJECTID": 1,
            "annual_return_year": "2021",
            "water_company_name": "Anglian Water",
            "counted_spills_12_24hr_calculated": spills,
            "total_spill_duration_hrs_calculated": hours,
        }
    )
    assert rec is not None
    return rec


def _scottish(uid: str, events: int, days: int = 365) -> EAAnnualReturn:
    return parse_scotland_rt_record(
        {
            "uid": uid,
            "assetName": uid,
            "constituencyWestminster": "Airdrie and Shotts",
            "countedSpills2025": events,
            "totalDurationAllSpillsHrs2025": 400.0,
            "noOfDaysData2025": days,
        },
        target_years={2025},
        permit_by_uid={},
    )[0]


def test_two_overflows_sharing_a_permit_are_both_kept(tmp_path: Path) -> None:
    with LakehouseStore(tmp_path / "lake") as store:
        store.replace_ea_annual_returns([_ea_2021("g1", 10, 25.0), _ea_2021("g2", 30, 75.0)])
        year = build_ea_trends(store)["by_year"][0]
        assert (year["assets"], year["total_spills"], year["total_hours"]) == (2, 40, 100.0)


def test_replace_removes_rows_left_under_an_older_key(tmp_path: Path) -> None:
    with LakehouseStore(tmp_path / "lake") as store:
        old = _ea_2021("g1", 10, 25.0).model_copy(update={"unique_id": "AN0123401"})
        scottish = _scottish("CSO1", 5)
        store.replace_ea_annual_returns([old, scottish])
        store.replace_ea_annual_returns([_ea_2021("g1", 10, 25.0), _ea_2021("g2", 30, 75.0)])
        uids = store.query_df("SELECT unique_id FROM ea_annual_returns ORDER BY 1")
        # The Scottish row stays: its source was not in the second batch.
        assert uids["unique_id"].to_list() == ["CSO1", "ea_2021_g1", "ea_2021_g2"]


def test_replace_refuses_repeated_keys_and_changes_nothing(tmp_path: Path) -> None:
    rec = _ea_2021("g1", 10, 25.0)
    with LakehouseStore(tmp_path / "lake") as store:
        store.replace_ea_annual_returns([rec])
        with pytest.raises(ValueError, match="more than one record"):
            store.replace_ea_annual_returns([rec, rec])
        assert store.query_df("SELECT COUNT(*) AS n FROM ea_annual_returns")["n"][0] == 1


def test_shared_keys_are_all_renamed() -> None:
    a, b, c = _scottish("SPS1", 63), _scottish("SPS1", 12), _scottish("CSO2", 1)
    out = separate_shared_keys([(a, 24), (b, 25), (c, 26)])
    assert [r.unique_id for r in out] == ["SPS1#24", "SPS1#25", "CSO2"]


def test_welsh_overflows_at_one_works_are_both_kept() -> None:
    common = {"waterCompanyName": "Dwr Cymru Welsh Water", "permitReferenceWaSC": 31972}
    inlet = parse_wales_rt_record({**common, "permitReferenceEA": "AB0038201"}, year=2023)
    tanks = parse_wales_rt_record({**common, "permitReferenceEA": "AB0038202"}, year=2023)
    assert inlet and tanks
    assert inlet.unique_id != tanks.unique_id


def test_scottish_events_above_366_stay_out_of_12_24h_figures(tmp_path: Path) -> None:
    english = _ea_2021("g1", 50, 100.0).model_copy(
        update={
            "unique_id": "AWS1",
            "annual_return_year": 2025,
            "constituency": "Leeds Central",
            "edm_operation_pct": 90.0,
        }
    )
    with LakehouseStore(tmp_path / "lake") as store:
        store.upsert_assets(
            [
                Asset(asset_uid="anglian_water:AWS1", company="anglian_water",
                      source_asset_id="AWS1", lat=52.0, lon=0.0),
                Asset(asset_uid="scottish_water:CSO1", company="scottish_water",
                      source_asset_id="CSO1", lat=55.8, lon=-4.0),
            ]
        )
        store.replace_ea_annual_returns([english, _scottish("CSO1", 3489, days=100)])
        apply_ea_crosswalk(store)

        trends = build_ea_trends(store)
        year = trends["by_year"][0]
        assert (year["assets"], year["spill_assets"], year["event_assets"]) == (2, 1, 1)
        assert (year["total_spills"], year["total_events"]) == (50, 3489)
        assert year["mean_edm_pct"] == 90.0
        scottish_year = next(
            r for r in trends["by_company_year"] if r["company"] == "Scottish Water"
        )
        # Not reported is empty, not 0
        assert scottish_year["total_spills"] is None
        assert scottish_year["mean_edm_pct"] is None
        assert scottish_year["mean_data_days"] == 100

        # The map's 40-spills flag reads ea_latest_spills
        flagged = store.query_df("SELECT asset_uid FROM assets WHERE ea_latest_spills >= 40")
        assert flagged["asset_uid"].to_list() == ["anglian_water:AWS1"]

        now = datetime(2025, 12, 1, tzinfo=UTC)
        place = next(
            e
            for e in build_entity_index(store)["entities"]["constituency"]
            if e["name"] == "Airdrie and Shotts"
        )
        assert (place["latest_spills"], place["latest_events"]) == (None, 3489)
        # 100 days with data is not "working under 50% of the year"
        assert (place["low_reporting_lt50"], place["working_known"]) == (0, 0)

        checks = build_data_checks(store, tmp_path, now, OfficialWaters([]))
        assert checks["annual_return_records"] == {
            "2025": {"environment_agency": 1, "scottish_water": 1}
        }


def test_older_scottish_rows_are_moved_out_of_the_12_24h_column(tmp_path: Path) -> None:
    with LakehouseStore(tmp_path / "lake") as store:
        old = _scottish("CSO1", 0).model_copy(
            update={
                "counted_spills_12_24hr": 700,
                "edm_operation_pct": 50.0,
                "overflow_events": None,
                "data_days": None,
                "source_dataset": None,
            }
        )
        store.upsert_ea_annual_returns([old])
    with LakehouseStore(tmp_path / "lake") as store:
        row = store.query_df("SELECT * FROM ea_annual_returns").to_dicts()[0]
        assert row["counted_spills_12_24hr"] is None and row["edm_operation_pct"] is None
        assert (row["overflow_events"], row["source_dataset"]) == (700, "scottish_water")
