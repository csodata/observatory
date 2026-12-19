"""Tests for schema, OSGB36<->WGS84 transforms, and DuckDB/Parquet lakehouse."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from csodata.geo import find_nearest_station, osgb_to_wgs84, wgs84_to_osgb
from csodata.schema import Asset, MonitorObservation, RawSnapshot, StatusCode
from csodata.storage import LakehouseStore


def test_osgb_roundtrip_and_invalid_guard() -> None:
    lat, lon = osgb_to_wgs84(523040, 178150)  # Brook Green, London
    assert lat is not None and lon is not None
    assert 51.48 < lat < 51.51
    assert -0.25 < lon < -0.20

    e, n = wgs84_to_osgb(lat, lon)
    assert e is not None and n is not None
    assert abs(e - 523040) < 5
    assert abs(n - 178150) < 5

    # (0, 0) bogus coordinates must return (None, None), never Gulf of Guinea
    assert osgb_to_wgs84(0, 0) == (None, None)
    assert osgb_to_wgs84(None, 100000) == (None, None)


def test_nearest_station() -> None:
    stations = [("S1", 50.80, -1.08), ("S2", 51.50, -0.12)]
    sid, dist = find_nearest_station(50.81, -1.09, stations)
    assert sid == "S1"
    assert dist is not None and dist < 2.0


def test_lakehouse_roundtrip(tmp_path: Path) -> None:
    now = datetime(2026, 12, 19, 8, 0, tzinfo=UTC)
    with LakehouseStore(tmp_path) as store:
        pq_path = store.write_snapshot_parquet(
            "southern_water", "snap1", now, [{"Id": "SWS00001", "Status": 1}]
        )
        assert pq_path.exists()
        store.record_snapshot(
            RawSnapshot(
                snapshot_id="snap1",
                source="southern_water",
                observed_at_utc=now,
                payload_sha256="abc",
                record_count=1,
                parquet_uri=str(pq_path),
            )
        )
        store.upsert_assets(
            [
                Asset(
                    asset_uid="southern_water:SWS00001",
                    company="southern_water",
                    source_asset_id="SWS00001",
                    lat=50.8,
                    lon=-1.08,
                )
            ]
        )
        store.insert_observations(
            [
                MonitorObservation(
                    asset_uid="southern_water:SWS00001",
                    observed_at_utc=now,
                    status_code=StatusCode.DISCHARGING,
                    snapshot_id="snap1",
                )
            ]
        )
        df = store.query_df("SELECT COUNT(*) AS n FROM monitor_observations")
        assert df["n"][0] == 1
