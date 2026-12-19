"""Tests for legacy Beachbuoy normalization, BST/GMT diurnal profiling, and CSV escaping."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from csodata.analytics.diurnal import compute_diurnal_profiles
from csodata.export.fair import write_rfc4180_csv
from csodata.ingest.legacy_beachbuoy import import_legacy_beachbuoy
from csodata.storage import LakehouseStore


def test_legacy_dedup_receptor_split_and_truncation(tmp_path: Path) -> None:
    sample = {
        "items": [
            # Duplicate eventId 101 (two rows from pagination drift)
            {
                "id": 1,
                "eventId": 101,
                "siteUnitNumber": 12568,
                "bathingSite": "SANDGATE",
                "eventStart": "2023-07-01T08:00:00",
                "eventStop": "2023-07-01T10:00:00",
                "duration": 120,
                "status": "Genuine",
                "associatedSiteId": 109897,
                "outfallName": "HYTHE",
                "isImpacting": True,
                "overFlowSiteId": 0,
                "historicSpillsList": [
                    {
                        "id": 1,
                        "eventId": 101,
                        "siteUnitNumber": 12568,
                        "bathingSite": "SANDGATE",
                        "duration": 120,
                        "status": "Genuine",
                        "isImpacting": True,
                        "overFlowSiteId": 116048,
                    },
                    {
                        "id": 2,
                        "eventId": 101,
                        "siteUnitNumber": 12569,
                        "bathingSite": "HYTHE",
                        "duration": 120,
                        "status": "Genuine",
                        "isImpacting": True,
                        "overFlowSiteId": 116048,
                    },
                ],
            },
            {
                "id": 99,
                "eventId": 101,
                "siteUnitNumber": 12568,
                "bathingSite": "SANDGATE",
                "eventStart": "2023-07-01T08:00:00",
                "eventStop": "2023-07-01T10:00:00",
                "duration": 120,
                "status": "Genuine",
                "associatedSiteId": 109897,
                "outfallName": "HYTHE",
                "isImpacting": True,
                "overFlowSiteId": 0,
                "historicSpillsList": [],
            },
            # Not Genuine event (empty historicSpillsList)
            {
                "id": 3,
                "eventId": 102,
                "siteUnitNumber": 12662,
                "bathingSite": "BOSHAM",
                "eventStart": "2023-07-01T09:15:00",
                "eventStop": "2023-07-01T09:45:00",
                "duration": 30,
                "status": "Not Genuine",
                "associatedSiteId": 110760,
                "outfallName": "BOSHAM",
                "isImpacting": False,
                "overFlowSiteId": 0,
                "historicSpillsList": [],
            },
        ]
    }
    json_path = tmp_path / "sample.json"
    json_path.write_text(json.dumps(sample), encoding="utf-8")

    with LakehouseStore(tmp_path / "db") as store:
        stats = import_legacy_beachbuoy(store, source=json_path)
        assert stats.raw_records == 3
        assert stats.unique_events == 2
        assert stats.duplicate_event_ids == [101]
        assert stats.receptor_rows == 3  # 2 beaches for 101 + 1 for 102
        # Outfall-level Genuine duration must be 120 (NOT 240!)
        assert stats.dedup_outfall_minutes_by_status["Genuine"] == 120.0
        assert stats.dedup_outfall_minutes_by_status["Not Genuine"] == 30.0


def test_diurnal_dst_spring_forward_and_stratification() -> None:
    # 2023-03-26 is UK spring-forward (23-hour day: 00:00 UTC -> 02:00 BST skip)
    events = [
        {
            "start_utc": datetime(2023, 3, 26, 0, 30, tzinfo=UTC),  # 00:30 GMT
            "end_utc": datetime(2023, 3, 26, 2, 30, tzinfo=UTC),  # 03:30 BST (120 real mins)
            "duration_mins": 120.0,
            "status_current": "Genuine",
        }
    ]
    profiles = compute_diurnal_profiles(events, bin_minutes=60, tz_name="Europe/London")
    bins = profiles["Genuine"]["under_24h"]
    total_active = sum(b.active_minutes for b in bins)
    assert abs(total_active - 120.0) < 0.1
    # 00:xx GMT (30 min), 02:xx BST (60 min), 03:xx BST (30 min); 01:xx skipped on spring-forward
    assert abs(bins[0].active_minutes - 30.0) < 0.1
    assert bins[1].active_minutes == 0.0
    assert abs(bins[2].active_minutes - 60.0) < 0.1
    assert abs(bins[3].active_minutes - 30.0) < 0.1


def test_rfc4180_csv_escaping(tmp_path: Path) -> None:
    out = tmp_path / "test.csv"
    write_rfc4180_csv(
        out,
        ["name", "note"],
        [{"name": 'A, "B"', "note": "plain"}],
    )
    txt = out.read_text(encoding="utf-8")
    assert '"A, ""B"""' in txt
