"""Unit tests for UK-wide (England, Wales, Scotland) annual returns & 2-pass cross-walk."""

from __future__ import annotations

from pathlib import Path

from csodata.ingest.ea_registry import (
    apply_ea_crosswalk,
    parse_ea_return_record,
    parse_excel_duration_hours,
    parse_scotland_official_record,
    parse_scotland_rt_record,
    parse_wales_rt_record,
)
from csodata.schema import Asset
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

    rec_perm = parse_ea_return_record(
        {
            "unique_id": None,
            "old_unique_id_pre_2024": None,
            "permit_reference_ea_condat": "PERMIT-99",
            "OBJECTID": 99,
            "annual_return_year": 2021,
            "water_company_name": "Anglian Water",
        }
    )
    assert rec_perm is not None
    assert rec_perm.unique_id == "PERMIT-99"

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
    assert rec.unique_id == "DCWW_72282"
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
    assert by_yr[2025].edm_operation_pct == 100.0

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
                "SELECT asset_uid, ea_latest_spills, constituency, local_authority, bathing_water_name FROM assets"
            ).to_dicts()
        }
        assert rows["yorkshire_water:YWS00511"]["ea_latest_spills"] == 10
        assert rows["scottish_water:CSO001319"]["ea_latest_spills"] == 37
        assert rows["scottish_water:CSO001319"]["local_authority"] == "North Lanarkshire"
        assert rows["welsh_water:DCWW100"]["ea_latest_spills"] == 12
        assert rows["welsh_water:DCWW100"]["constituency"] == "Torfaen"
        assert rows["welsh_water:DCWW100"]["bathing_water_name"] == "Existing Beach"
