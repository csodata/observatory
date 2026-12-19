"""Unit tests for all 4 UK WaSC adapter families using mocked HTTP responses."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
import respx

from csodata.ingest.adapters import (
    ADAPTERS,
    ScottishWaterAdapter,
    ThamesWaterAdapter,
    WelshWaterAdapter,
)
from csodata.schema import StatusCode


async def test_stream_arcgis_pascal_and_camel_case() -> None:
    now = datetime(2026, 12, 19, 8, 0, tzinfo=UTC)
    sww = ADAPTERS["southwest_water"]
    assert hasattr(sww, "query_url")

    with respx.mock(assert_all_called=True) as mock:
        mock.get(sww.query_url).respond(
            json={
                "exceededTransferLimit": False,
                "features": [
                    {
                        "attributes": {
                            "ObjectId": 1,
                            "Id": "SBB00407",
                            "company": "South West Water",
                            "status": 1,
                            "statusStart": 1700000000000,
                            "latestEventStart": 1700000000000,
                            "latestEventEnd": None,
                            "lastUpdated": 1700000600000,
                            "latitude": 50.37,
                            "longitude": -4.14,
                            "receivingWaterCourse": "Plym",
                        }
                    }
                ],
            }
        )
        async with httpx.AsyncClient() as client:
            res = await sww.fetch(client, "snap_sww", now)
    assert len(res.assets) == 1
    assert res.assets[0].asset_uid == "southwest_water:SBB00407"
    assert res.observations[0].status_code == StatusCode.DISCHARGING


async def test_thames_water_naive_bst_to_utc() -> None:
    now = datetime(2026, 6, 23, 8, 0, tzinfo=UTC)
    adapter = ThamesWaterAdapter()
    with respx.mock(assert_all_called=True) as mock:
        mock.get(adapter.STATUS_URL).respond(
            json={
                "items": [
                    {
                        "uniqueId": "TWL00280",
                        "locationName": "Brook Green CSO",
                        "permitNumber": "CSAB.0535",
                        "x": 523040,
                        "y": 178150,
                        "receivingWaterCourse": "River Thames",
                        "alertStatus": "Not discharging",
                        "statusChanged": "2026-06-23T03:46:00",
                        "mostRecentDischargeAlertStart": "2026-06-23T03:12:00",
                        "mostRecentDischargeAlertStop": "2026-06-23T03:46:00",
                    }
                ]
            }
        )
        async with httpx.AsyncClient() as client:
            res = await adapter.fetch(client, "snap_tw", now)
    assert res.assets[0].lat is not None
    # 03:12 BST (UTC+1) must become 02:12 UTC
    assert res.observations[0].latest_event_start_utc == datetime(2026, 6, 23, 2, 12, tzinfo=UTC)


async def test_welsh_water_osgb_and_statuses() -> None:
    now = datetime(2026, 12, 19, 8, 0, tzinfo=UTC)
    adapter = WelshWaterAdapter()
    with respx.mock(assert_all_called=True) as mock:
        mock.get(adapter.QUERY_URL).respond(
            json={
                "exceededTransferLimit": False,
                "features": [
                    {
                        "attributes": {
                            "DCWW_ID": "DCWW03",
                            "asset_name": "Aberffraw Storm Overflow",
                            "permit_number": "CG0406201",
                            "Receiving_Water": "River Ffraw",
                            "Linked_Bathing_Water": "Aberffraw",
                            "discharge_x_location": 235523,
                            "discharge_y_location": 368721,
                            "status": "Overflow Not Operating (Has in the last 24 hours)",
                            "start_date_time_discharge": "2026-12-18T04:15:22",
                            "stop_date_time_discharge": "2026-12-18T04:30:25",
                            "EditDate": 1700003700000,
                        }
                    }
                ],
            }
        )
        async with httpx.AsyncClient() as client:
            res = await adapter.fetch(client, "snap_ww", now)
    assert res.assets[0].water_type == "coastal"
    assert res.observations[0].status_code == StatusCode.NOT_DISCHARGING
    assert res.observations[0].latest_event_start_utc == datetime(2026, 12, 18, 4, 15, 22, tzinfo=UTC)
    assert res.observations[0].latest_event_end_utc == datetime(2026, 12, 18, 4, 30, 25, tzinfo=UTC)


async def test_scottish_water_string_fields_and_previous() -> None:
    now = datetime(2026, 12, 19, 8, 0, tzinfo=UTC)
    adapter = ScottishWaterAdapter()
    with respx.mock(assert_all_called=True) as mock:
        mock.get(adapter.URL).respond(
            json={
                "results": [
                    {
                        "ASSET_ID": "CSO000008",
                        "ASSET_NAME": "CROSSHOUSE",
                        "LICENCE_NUMBER": "CAR/L/1026135",
                        "RECEIVING_WATER": "Carmel Water",
                        "DISCHARGE_OVERFLOW_LOCATION_LATITUDE": "55.61128",
                        "DISCHARGE_OVERFLOW_LOCATION_LONGITUDE": "-4.554958",
                        "DISCHARGE_OVERFLOW_LOCATION_X": "239170",
                        "DISCHARGE_OVERFLOW_LOCATION_Y": "638260",
                        "OVERFLOW_STATUS_ID": "13",
                        "OVERFLOW_STATUS_DESCRIPTION": "Overflowing",
                        "OVERFLOW_START_DATETIME": "2026-12-19T07:00:00.000Z",
                        "OVERFLOW_END_DATETIME": "",
                        "OVERFLOW_START_DATETIME_PREVIOUS": "2026-12-13T21:50:00.000Z",
                        "OVERFLOW_END_DATETIME_PREVIOUS": "2026-12-14T11:20:00.000Z",
                        "OVERFLOW_DISCHARGEID": "578489",
                        "OVERFLOW_DISCHARGEID_PREVIOUS": "577504",
                        "LAST_TRANSMITTED_DATETIME": "2026-12-19T07:30:00.000Z",
                    }
                ]
            }
        )
        async with httpx.AsyncClient() as client:
            res = await adapter.fetch(client, "snap_sw", now)
    assert res.observations[0].status_code == StatusCode.DISCHARGING
    assert "previous_event_start_utc" in res.observations[0].extra_json
