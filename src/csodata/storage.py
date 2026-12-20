"""DuckDB + partitioned Parquet lakehouse storage layer."""

from __future__ import annotations

import hashlib
import json
import warnings
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb
import polars as pl
import pyarrow as pa
import pyarrow.parquet as pq

from csodata.schema import (
    DUCKDB_DDL,
    Asset,
    EAAnnualReturn,
    EnvMeasurement,
    EventReceptor,
    MonitorObservation,
    RawSnapshot,
    SpillEvent,
)


def sha256_bytes(data: bytes) -> str:
    """Compute SHA-256 hex digest of raw bytes."""
    return hashlib.sha256(data).hexdigest()


class LakehouseStore:
    """Manages DuckDB analytical tables and immutable Parquet snapshots."""

    def __init__(self, root_dir: str | Path = "data") -> None:
        self.root_dir = Path(root_dir)
        self.root_dir.mkdir(parents=True, exist_ok=True)
        self.snapshots_dir = self.root_dir / "snapshots"
        self.snapshots_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.root_dir / "csodata.duckdb"
        self.conn = duckdb.connect(str(self.db_path))
        self.conn.execute("SET TimeZone='UTC';")
        self.conn.execute(DUCKDB_DDL)
        # Idempotent schema migrations for existing DuckDB files
        for col_def in (
            "constituency VARCHAR",
            "local_authority VARCHAR",
            "bathing_water_name VARCHAR",
            "shellfish_water_name VARCHAR",
            "ea_latest_year INTEGER",
            "ea_latest_spills INTEGER",
            "ea_latest_hours DOUBLE",
            "ea_latest_edm_pct DOUBLE",
            "wfd_waterbody_id VARCHAR",
            "wfd_waterbody_name VARCHAR",
            "hydro_receptor_class VARCHAR DEFAULT 'unknown'",
            "hydro_routing_eligible BOOLEAN DEFAULT FALSE",
        ):
            self.conn.execute(f"ALTER TABLE assets ADD COLUMN IF NOT EXISTS {col_def};")
        for col_def in (
            "travel_to_sea_h DOUBLE",
            "mouth_bw_sf_name VARCHAR",
            "mouth_bw_sf_km DOUBLE",
        ):
            self.conn.execute(f"ALTER TABLE river_links ADD COLUMN IF NOT EXISTS {col_def};")
        for col_def in (
            "travel_to_sea_h DOUBLE",
            "downstream_bw_sf_name VARCHAR",
            "downstream_bw_sf_km DOUBLE",
        ):
            self.conn.execute(f"ALTER TABLE asset_river_snap ADD COLUMN IF NOT EXISTS {col_def};")

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> LakehouseStore:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def write_snapshot_parquet(
        self,
        source: str,
        snapshot_id: str,
        observed_at_utc: datetime,
        rows: list[dict[str, Any]],
    ) -> Path:
        """Write raw poll records to an immutable date-partitioned Parquet file."""
        date_str = observed_at_utc.astimezone(UTC).strftime("%Y-%m-%d")
        part_dir = self.snapshots_dir / f"source={source}" / f"date={date_str}"
        part_dir.mkdir(parents=True, exist_ok=True)
        out_path = part_dir / f"{snapshot_id}.parquet"
        if rows:
            # Serialize nested values safely as JSON strings for uniform Parquet typing
            clean_rows = [
                {
                    k: (json.dumps(v) if isinstance(v, (dict, list)) else v)
                    for k, v in row.items()
                }
                for row in rows
            ]
            table = pa.Table.from_pylist(clean_rows)
        else:
            table = pa.table({"_empty": pa.array([], type=pa.bool_())})
        pq.write_table(table, out_path, compression="zstd")
        return out_path

    def record_snapshot(self, snapshot: RawSnapshot) -> None:
        self.conn.execute(
            """
            INSERT OR REPLACE INTO raw_snapshots
            (snapshot_id, source, observed_at_utc, payload_sha256, record_count, parquet_uri, status, error_message)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                snapshot.snapshot_id,
                snapshot.source,
                snapshot.observed_at_utc,
                snapshot.payload_sha256,
                snapshot.record_count,
                snapshot.parquet_uri,
                snapshot.status,
                snapshot.error_message,
            ],
        )

    def upsert_assets(self, assets: list[Asset]) -> int:
        if not assets:
            return 0
        table = pa.Table.from_pylist([a.model_dump() for a in assets])
        self.conn.register("_tmp_assets", table)
        self.conn.execute(
            """
            INSERT OR REPLACE INTO assets
            SELECT
                asset_uid, company, source_asset_id, ea_permit_id, site_name,
                legacy_overflow_site_id, legacy_associated_site_id,
                lat, lon, osgb_easting, osgb_northing, receiving_water,
                water_type, asset_type, dwf_consent_m3d,
                protected_designations_json, nearest_rain_gauge_id, nearest_tide_station_id,
                constituency, local_authority, bathing_water_name, shellfish_water_name,
                ea_latest_year, ea_latest_spills, ea_latest_hours, ea_latest_edm_pct,
                wfd_waterbody_id, wfd_waterbody_name, hydro_receptor_class, hydro_routing_eligible
            FROM _tmp_assets
            """
        )
        self.conn.unregister("_tmp_assets")
        return len(assets)

    def upsert_ea_annual_returns(self, returns: list[EAAnnualReturn]) -> int:
        if not returns:
            return 0
        table = pa.Table.from_pylist([r.model_dump() for r in returns])
        self.conn.register("_tmp_ea_ret", table)
        self.conn.execute(
            """
            INSERT OR REPLACE INTO ea_annual_returns
            SELECT
                unique_id, annual_return_year, water_company_name,
                site_name_ea, site_name_wasc, permit_ref, asset_type,
                bathing_water, shellfish_water, wfd_waterbody_id, wfd_waterbody_name,
                constituency, local_authority, counted_spills_12_24hr,
                total_duration_hrs, edm_operation_pct, longterm_avg_spills,
                ngr_easting, ngr_northing
            FROM _tmp_ea_ret
            """
        )
        self.conn.unregister("_tmp_ea_ret")
        return len(returns)

    def insert_observations(self, observations: list[MonitorObservation]) -> int:
        if not observations:
            return 0
        records = [
            {**o.model_dump(), "status_code": int(o.status_code)}
            for o in observations
        ]
        table = pa.Table.from_pylist(records)
        self.conn.register("_tmp_obs", table)
        self.conn.execute(
            """
            INSERT OR IGNORE INTO monitor_observations
            SELECT
                asset_uid, observed_at_utc, status_code, status_start_utc,
                latest_event_start_utc, latest_event_end_utc, last_updated_utc,
                raw_status_label, snapshot_id, extra_json
            FROM _tmp_obs
            """
        )
        self.conn.unregister("_tmp_obs")
        return len(observations)

    def upsert_spill_events(self, events: list[SpillEvent]) -> int:
        if not events:
            return 0
        table = pa.Table.from_pylist([e.model_dump() for e in events])
        self.conn.register("_tmp_events", table)
        self.conn.execute(
            """
            INSERT OR REPLACE INTO spill_events
            SELECT
                event_uid, asset_uid, source_event_id, start_utc, end_utc,
                duration_mins, is_ongoing, is_boundary_truncated, interrupted_by_offline,
                ea_12_24_spill_count, status_current, status_history_json,
                rainfall_24h_mm, rainfall_48h_mm, antecedent_precip_idx, weather_class,
                tidal_cycles_spanned, tide_phase_at_start,
                false_positive_score, false_negative_risk_context
            FROM _tmp_events
            """
        )
        self.conn.unregister("_tmp_events")
        return len(events)

    def upsert_event_receptors(self, receptors: list[EventReceptor]) -> int:
        if not receptors:
            return 0
        table = pa.Table.from_pylist([r.model_dump() for r in receptors])
        self.conn.register("_tmp_receptors", table)
        self.conn.execute(
            """
            INSERT OR REPLACE INTO event_receptors
            SELECT
                event_uid, receptor_id, receptor_type, receptor_name,
                company_claimed_impacting, tidal_exposure_score
            FROM _tmp_receptors
            """
        )
        self.conn.unregister("_tmp_receptors")
        return len(receptors)

    def upsert_env_timeseries(self, measurements: list[EnvMeasurement]) -> int:
        if not measurements:
            return 0
        table = pa.Table.from_pylist([m.model_dump() for m in measurements])
        self.conn.register("_tmp_env", table)
        self.conn.execute(
            """
            INSERT OR REPLACE INTO env_timeseries
            SELECT
                station_id, provider, timestamp_utc, parameter,
                value, unit, qa_flag, lat, lon, meta_json
            FROM _tmp_env
            """
        )
        self.conn.unregister("_tmp_env")
        return len(measurements)

    def query_df(self, sql: str, params: list[Any] | None = None) -> pl.DataFrame:
        """Execute SQL and return a Polars DataFrame without DB-API copy warnings."""
        if params:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                rel = self.conn.execute(sql, params)
                return pl.from_arrow(rel.to_arrow_table())
        return pl.from_arrow(self.conn.sql(sql).to_arrow_table())
