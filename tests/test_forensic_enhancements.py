"""Tests for Phase 2 forensic analytics: potential pollution, history shards, ECDF, rainfall timeline, notable events."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from csodata.analytics.audit import compute_offline_and_potential_pollution
from csodata.export.forensic_bundles import (
    build_duration_ecdf_latest,
    build_monitor_activity,
    build_notable_events,
    build_rainfall_timeline,
    export_outfall_history_shards,
)
from csodata.schema import (
    Asset,
    EAAnnualReturn,
    EnvMeasurement,
    MonitorObservation,
    SpillEvent,
    StatusCode,
)
from csodata.storage import LakehouseStore


def test_compute_offline_and_potential_pollution() -> None:
    t0 = datetime(2026, 12, 19, 10, 0, tzinfo=UTC)
    obs = [
        # Asset A: discharging -> offline for 3h -> not discharging (potential pollution = 3h)
        {"asset_uid": "a:1", "observed_at_utc": t0, "status_code": StatusCode.DISCHARGING},
        {"asset_uid": "a:1", "observed_at_utc": t0 + timedelta(hours=1), "status_code": StatusCode.OFFLINE},
        {"asset_uid": "a:1", "observed_at_utc": t0 + timedelta(hours=4), "status_code": StatusCode.NOT_DISCHARGING},
        # Asset B: not discharging -> offline for 2h -> not discharging (potential pollution = 0h, offline = 2h)
        {"asset_uid": "a:2", "observed_at_utc": t0, "status_code": StatusCode.NOT_DISCHARGING},
        {"asset_uid": "a:2", "observed_at_utc": t0 + timedelta(hours=1), "status_code": StatusCode.OFFLINE},
        {"asset_uid": "a:2", "observed_at_utc": t0 + timedelta(hours=3), "status_code": StatusCode.NOT_DISCHARGING},
    ]
    res = compute_offline_and_potential_pollution(obs, max_gap_hours=24.0)
    assert res["a:1"]["offline_hours"] == 3.0
    assert res["a:1"]["potential_pollution_hours"] == 3.0
    assert res["a:1"]["offline_interrupt_count"] == 1
    assert len(res["a:1"]["offline_periods"]) == 1
    assert res["a:1"]["offline_periods"][0]["was_discharging_before"] is True

    assert res["a:2"]["offline_hours"] == 2.0
    assert res["a:2"]["potential_pollution_hours"] == 0.0
    assert res["a:2"]["offline_interrupt_count"] == 0
    assert res["a:2"]["offline_periods"][0]["was_discharging_before"] is False


def test_forensic_bundles_ecdf_history_rainfall_notable_activity(tmp_path: Path) -> None:
    t0 = datetime(2026, 12, 19, 10, 0, tzinfo=UTC)
    with LakehouseStore(tmp_path) as store:
        store.upsert_assets(
            [
                Asset(
                    asset_uid="tw:A1",
                    company="thames_water",
                    source_asset_id="A1",
                    site_name="Alpha CSO",
                    lat=51.5,
                    lon=-0.1,
                ),
                Asset(
                    asset_uid="tw:A2",
                    company="thames_water",
                    source_asset_id="A2",
                    site_name="Beta CSO",
                    lat=51.6,
                    lon=-0.2,
                ),
            ]
        )
        store.upsert_ea_annual_returns(
            [
                EAAnnualReturn(
                    unique_id="A1",
                    annual_return_year=2025,
                    water_company_name="Thames Water",
                    counted_spills_12_24hr=50,
                    total_duration_hrs=400.0,
                    edm_operation_pct=98.0,
                ),
                EAAnnualReturn(
                    unique_id="A2",
                    annual_return_year=2025,
                    water_company_name="Thames Water",
                    counted_spills_12_24hr=5,
                    total_duration_hrs=10.0,
                    edm_operation_pct=100.0,
                ),
            ]
        )
        store.insert_observations(
            [
                MonitorObservation(
                    asset_uid="tw:A1",
                    observed_at_utc=t0,
                    status_code=StatusCode.DISCHARGING,
                    snapshot_id="s1",
                ),
                MonitorObservation(
                    asset_uid="tw:A1",
                    observed_at_utc=t0 + timedelta(hours=1),
                    status_code=StatusCode.OFFLINE,
                    snapshot_id="s2",
                ),
                MonitorObservation(
                    asset_uid="tw:A1",
                    observed_at_utc=t0 + timedelta(hours=3),
                    status_code=StatusCode.NOT_DISCHARGING,
                    snapshot_id="s3",
                ),
            ]
        )
        store.upsert_spill_events(
            [
                SpillEvent(
                    event_uid="live:tw:A1:20261219T100000Z",
                    asset_uid="tw:A1",
                    start_utc=t0,
                    end_utc=t0 + timedelta(hours=5),
                    duration_mins=300.0,
                    weather_class="dry_day",
                    rainfall_24h_mm=0.0,
                    tidal_cycles_spanned=2.5,
                )
            ]
        )
        store.upsert_env_timeseries(
            [
                EnvMeasurement(
                    station_id="grid_52_0",
                    provider="open_meteo",
                    timestamp_utc=t0,
                    parameter="rainfall_mm",
                    value=4.5,
                    unit="mm",
                    lat=52.0,
                    lon=0.0,
                )
            ]
        )

        # ECDF
        ecdf = build_duration_ecdf_latest(store)
        assert len(ecdf) == 1
        assert ecdf[0]["company"] == "Thames Water"
        assert ecdf[0]["year"] == 2025
        assert ecdf[0]["asset_count"] == 2
        assert ecdf[0]["points"][-1] == [100, 400.0]

        # History shard
        obs_rows = [
            {"asset_uid": "tw:A1", "observed_at_utc": t0, "status_code": StatusCode.DISCHARGING},
            {"asset_uid": "tw:A1", "observed_at_utc": t0 + timedelta(hours=1), "status_code": StatusCode.OFFLINE},
            {"asset_uid": "tw:A1", "observed_at_utc": t0 + timedelta(hours=3), "status_code": StatusCode.NOT_DISCHARGING},
        ]
        off_stats = compute_offline_and_potential_pollution(obs_rows)
        out_dir = tmp_path / "web_out"
        out_dir.mkdir()
        shards = export_outfall_history_shards(store, out_dir, off_stats)
        assert "history_thames_water" in shards
        shard = json.loads(Path(shards["history_thames_water"]).read_text(encoding="utf-8"))
        assert shard["has_historical_api"] is True
        assert "tw:A1" in shard["assets"]
        assert len(shard["assets"]["tw:A1"]["ea"]) == 1
        assert len(shard["assets"]["tw:A1"]["ev"]) == 1
        assert len(shard["assets"]["tw:A1"]["off"]) == 1

        # Rainfall timeline
        tl_path = out_dir / "transport_timeline.json"
        tl_path.write_text(
            json.dumps(
                {
                    "timestamps": [t0.isoformat(), (t0 + timedelta(hours=1)).isoformat()],
                    "reach_frames": [[[1, 1.0, 1.0, 1, 1.0]], []],
                    "top_basins": [{"basin_name": "Thames", "outlet_lat": 51.5, "outlet_lon": 0.6}],
                }
            ),
            encoding="utf-8",
        )
        rt = build_rainfall_timeline(store, tl_path)
        assert len(rt["cells"]) == 1
        assert rt["frames"][0] == [[0, 4.5]]
        assert rt["frames"][1] == []

        # Notable events
        notable = build_notable_events(store, tl_path, off_stats)
        cats = {e["category"] for e in notable["events"]}
        assert {"dry_day_spill", "offline_while_discharging", "prolonged_coastal", "peak_wet_window"} <= cats

        # Monitor activity
        act = build_monitor_activity(store)
        assert len(act["uk_daily"]) == 1
        assert act["uk_daily"][0]["discharging_assets"] == 1
        assert act["uk_daily"][0]["offline_assets"] == 1
