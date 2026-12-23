"""Tests for EA Annual Returns cross-walk, Thames alerts pairing, forensic pipeline, and S3 sync."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from csodata.analytics.monthly_report import generate_monthly_report
from csodata.analytics.pipeline import run_forensic_analysis
from csodata.ingest.ea_registry import apply_ea_crosswalk, parse_ea_return_record
from csodata.ingest.thames_history import pair_thames_alerts
from csodata.schema import (
    Asset,
    EnvMeasurement,
    MonitorObservation,
    SpillEvent,
    StatusCode,
)
from csodata.storage import LakehouseStore
from csodata.sync import merge_observations_parquet, sync_to_s3


def test_ea_sentinel_stripping_and_crosswalk(tmp_path: Path) -> None:
    rec = parse_ea_return_record(
        {
            "unique_id": "SWS00001",
            "annual_return_year": "2025",
            "water_company_name": "Southern Water",
            "site_name_ea_condat": "68 QUEENS ROAD CSO",
            "site_name_wasc_op_name": "QUEENS ROAD",
            "permit_reference_ea_condat": "Not in Consents Database",
            "storm_discharge_asset_type": "SO on sewer network",
            "bathing_water": "Not Applicable",
            "shellfish_water": "CHICHESTER HARBOUR",
            "westcont_area_name_calculated": "Ashford",
            "counted_spills_12_24hr_calculated": 42,
            "total_spill_duration_hrs_calculated": 120.5,
            "edm_operation_percent_calculated": 99.8,
        }
    )
    assert rec is not None
    assert rec.permit_ref is None
    assert rec.bathing_water is None
    assert rec.shellfish_water == "CHICHESTER HARBOUR"

    with LakehouseStore(tmp_path) as store:
        store.upsert_assets(
            [
                Asset(
                    asset_uid="southern_water:SWS00001",
                    company="southern_water",
                    source_asset_id="SWS00001",
                    site_name="SWS00001",
                    lat=51.15,
                    lon=0.88,
                )
            ]
        )
        store.upsert_ea_annual_returns([rec])
        matched, coastal = apply_ea_crosswalk(store)
        assert matched == 1
        assert coastal == 1
        row = store.query_df(
            "SELECT site_name, water_type, ea_latest_spills FROM assets WHERE asset_uid = 'southern_water:SWS00001'"
        ).to_dicts()[0]
        assert row["site_name"] == "68 QUEENS ROAD CSO"
        assert row["water_type"] == "coastal"
        assert row["ea_latest_spills"] == 42


def test_thames_alerts_pairing_bst_and_open() -> None:
    alerts = [
        {
            "locationName": "Windsor",
            "permitNumber": "TEMP.3014",
            "x": 499700,
            "y": 175000,
            "receivingWaterCourse": "River Thames",
            "alertType": "Stop",
            "datetime": "2026-07-01T11:30:00",
        },
        {
            "locationName": "Windsor",
            "permitNumber": "TEMP.3014",
            "x": 499700,
            "y": 175000,
            "receivingWaterCourse": "River Thames",
            "alertType": "Start",
            "datetime": "2026-07-01T10:00:00",
        },
        {
            "locationName": "Windsor",
            "permitNumber": "TEMP.3014",
            "x": 499700,
            "y": 175000,
            "receivingWaterCourse": "River Thames",
            "alertType": "Start",
            "datetime": "2026-07-02T08:00:00",
        },
    ]
    pairing = pair_thames_alerts(alerts, {})
    events = pairing.events
    assert len(pairing.new_assets) == 1
    assert len(events) == 2
    assert events[0].duration_mins == 90.0
    assert events[0].start_utc == datetime(2026, 7, 1, 9, 0, tzinfo=UTC)  # BST -> UTC
    assert events[1].is_ongoing is True


def test_forensic_pipeline_offline_enrichment(tmp_path: Path) -> None:
    now = datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    with LakehouseStore(tmp_path) as store:
        store.upsert_assets(
            [
                Asset(
                    asset_uid="southern_water:SWS00001",
                    company="southern_water",
                    source_asset_id="SWS00001",
                    lat=50.79,
                    lon=-1.09,
                    water_type="coastal",
                    bathing_water_name="SOUTHSEA",
                    ea_latest_year=2025,
                    ea_latest_spills=10,
                    ea_latest_hours=20.0,
                )
            ]
        )
        store.upsert_spill_events(
            [
                SpillEvent(
                    event_uid="live:southern_water:SWS00001:1",
                    asset_uid="southern_water:SWS00001",
                    start_utc=now - timedelta(hours=20),
                    end_utc=now - timedelta(hours=5),
                    duration_mins=900.0,
                )
            ]
        )
        store.insert_observations(
            [
                MonitorObservation(
                    asset_uid="southern_water:SWS00001",
                    observed_at_utc=now - timedelta(hours=2),
                    status_code=StatusCode.OFFLINE,
                    snapshot_id="s1",
                )
            ]
        )
        # Seed 0 rain at event start, but 5mm rain at blackout hour
        store.upsert_env_timeseries(
            [
                EnvMeasurement(
                    station_id="southern_water_centroid",
                    provider="open_meteo",
                    timestamp_utc=now - timedelta(hours=20),
                    parameter="rainfall_mm",
                    value=0.0,
                    unit="mm",
                ),
                EnvMeasurement(
                    station_id="southern_water_centroid",
                    provider="open_meteo",
                    timestamp_utc=now - timedelta(hours=2),
                    parameter="rainfall_mm",
                    value=5.2,
                    unit="mm",
                ),
            ]
        )

        summary = run_forensic_analysis(store, days=2, fetch_live_env=False, out_json=None)
        assert summary["weather_breakdown"]["dry_day"] == 1
        assert summary["coastal_events_spanning_full_tidal_cycle"] == 1
        assert summary["storm_blackouts_detected"] == 1


def test_sync_to_s3_uploads_only_new(tmp_path: Path) -> None:
    snaps = tmp_path / "snapshots" / "source=southern_water" / "date=2026-12-19"
    snaps.mkdir(parents=True)
    (snaps / "a.parquet").write_bytes(b"1")
    (snaps / "b.parquet").write_bytes(b"2")

    class FakePaginator:
        def paginate(self, **_: object):
            return [
                {
                    "Contents": [
                        {"Key": "snapshots/source=southern_water/date=2026-12-19/a.parquet"}
                    ]
                }
            ]

    class FakeS3:
        def __init__(self) -> None:
            self.uploaded: list[str] = []

        def get_paginator(self, _: str) -> FakePaginator:
            return FakePaginator()

        def upload_file(self, filename: str, bucket: str, key: str) -> None:
            self.uploaded.append(key)

    fake = FakeS3()
    stats = sync_to_s3(tmp_path / "snapshots", bucket="bkt", s3_client=fake)
    assert stats.uploaded == 1
    assert stats.skipped == 1
    assert fake.uploaded == ["snapshots/source=southern_water/date=2026-12-19/b.parquet"]


def test_merge_observations_parquet_accumulates_and_deduplicates(tmp_path: Path) -> None:
    import polars as pl

    t1 = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
    t2 = datetime(2026, 12, 19, 12, 15, tzinfo=UTC)
    df1 = pl.DataFrame(
        [
            {"asset_uid": "southern_water:SWS00001", "observed_at_utc": t1, "status_code": 0, "snapshot_id": "s1"},
        ]
    )
    out = tmp_path / "obs-2026-12-19.parquet"
    n1 = merge_observations_parquet(None, df1, out)
    assert n1 == 1

    # Second poll includes duplicate row from s1 + new row from s2
    df2 = pl.DataFrame(
        [
            {"asset_uid": "southern_water:SWS00001", "observed_at_utc": t1, "status_code": 0, "snapshot_id": "s1"},
            {"asset_uid": "southern_water:SWS00001", "observed_at_utc": t2, "status_code": 1, "snapshot_id": "s2"},
        ]
    )
    n2 = merge_observations_parquet(out, df2, out)
    assert n2 == 2
    assert pl.read_parquet(out).height == 2


def test_generate_monthly_report(tmp_path: Path) -> None:
    t0 = datetime(2026, 12, 19, 10, 0, tzinfo=UTC)
    with LakehouseStore(tmp_path / "db") as store:
        store.upsert_assets(
            [
                Asset(
                    asset_uid="southern_water:SWS00001",
                    company="southern_water",
                    source_asset_id="SWS00001",
                    lat=50.79,
                    lon=-1.09,
                )
            ]
        )
        store.insert_observations(
            [
                MonitorObservation(
                    asset_uid="southern_water:SWS00001",
                    observed_at_utc=t0 + timedelta(minutes=15 * i),
                    status_code=StatusCode.DISCHARGING,
                    latest_event_start_utc=t0 - timedelta(hours=i),
                    snapshot_id=f"s{i}",
                )
                for i in range(2)
            ]
        )
        store.upsert_spill_events(
            [
                SpillEvent(
                    event_uid="live:southern_water:SWS00001:1",
                    asset_uid="southern_water:SWS00001",
                    start_utc=t0,
                    end_utc=t0 + timedelta(hours=15),
                    duration_mins=900.0,
                    weather_class="dry_day",
                    tidal_cycles_spanned=1.21,
                )
            ]
        )
        out_dir = tmp_path / "reports" / "monthly"
        report = generate_monthly_report(store, year_month="2026-12", out_dir=out_dir)
        assert report.exists()
        txt = report.read_text(encoding="utf-8")
        assert "Monthly Forensic CSO Audit — 2026-12" in txt
        assert "| southern_water | 1 | 2 | 2 | 0 | 1 | 15.0 | 1 | 1 | 1 |" in txt
        idx = (out_dir / "README.md").read_text(encoding="utf-8")
        assert "[2026-12](2026-12.md)" in idx
