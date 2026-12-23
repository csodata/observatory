"""DuckDB + partitioned Parquet lakehouse storage layer."""

from __future__ import annotations

import hashlib
import json
import warnings
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import duckdb
import polars as pl
import pyarrow as pa
import pyarrow.parquet as pq

from csodata.schema import (
    DUCKDB_DDL,
    THAMES_HISTORY_ENDED,
    Asset,
    ConsentedDischarge,
    EAAnnualReturn,
    EnvMeasurement,
    EventReceptor,
    MonitorObservation,
    RawSnapshot,
    SensorHardwareRecord,
    SpillEvent,
    WWTWFlowObservation,
    WWTWQualitySample,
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
            "ea_latest_events INTEGER",
            "ea_latest_data_days INTEGER",
            "wfd_waterbody_id VARCHAR",
            "wfd_waterbody_name VARCHAR",
            "hydro_receptor_class VARCHAR DEFAULT 'unknown'",
            "hydro_routing_eligible BOOLEAN DEFAULT FALSE",
            "ea_latest_edm_reason VARCHAR",
            "ea_latest_edm_reason_raw VARCHAR",
            "ea_fault_years INTEGER DEFAULT 0",
            "edm_commission_year INTEGER",
            "edm_commission_cohort VARCHAR",
            "edm_commission_label VARCHAR",
            "sensor_type VARCHAR",
            "sensor_telemetry_mode VARCHAR",
            "sensor_manufacturer VARCHAR",
            "sensor_model VARCHAR",
            "sensor_source VARCHAR",
            "fft_consent_ls DOUBLE",
            "storm_tank_capacity_m3 DOUBLE",
            "uv_disinfection BOOLEAN",
            "tanker_receiving_centre BOOLEAN",
            "consent_receiving_water VARCHAR",
            "consent_coord_diff_m DOUBLE",
            "consent_source_agency VARCHAR",
            "senedd_constituency VARCHAR",
            "aonb_names_json VARCHAR DEFAULT '[]'",
        ):
            self.conn.execute(f"ALTER TABLE assets ADD COLUMN IF NOT EXISTS {col_def};")
        for col_def in (
            "edm_operation_reason VARCHAR",
            "edm_operation_reason_raw VARCHAR",
            "edm_operation_action VARCHAR",
            "edm_commission_year INTEGER",
            "edm_commission_cohort VARCHAR",
            "edm_commission_label VARCHAR",
            "overflow_events INTEGER",
            "data_days INTEGER",
            "source_dataset VARCHAR",
        ):
            self.conn.execute(f"ALTER TABLE ea_annual_returns ADD COLUMN IF NOT EXISTS {col_def};")
        self._label_older_annual_returns()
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

        for col_def in ("release_easting DOUBLE", "release_northing DOUBLE"):
            self.conn.execute(f"ALTER TABLE river_mouths ADD COLUMN IF NOT EXISTS {col_def};")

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
            INSERT OR REPLACE INTO assets (
                asset_uid, company, source_asset_id, ea_permit_id, site_name,
                legacy_overflow_site_id, legacy_associated_site_id,
                lat, lon, osgb_easting, osgb_northing, receiving_water,
                water_type, asset_type, dwf_consent_m3d, fft_consent_ls,
                storm_tank_capacity_m3, uv_disinfection, tanker_receiving_centre,
                protected_designations_json, nearest_rain_gauge_id, nearest_tide_station_id,
                constituency, local_authority, bathing_water_name, shellfish_water_name,
                ea_latest_year, ea_latest_spills, ea_latest_hours, ea_latest_edm_pct,
                ea_latest_events, ea_latest_data_days,
                wfd_waterbody_id, wfd_waterbody_name, hydro_receptor_class, hydro_routing_eligible,
                ea_latest_edm_reason, ea_latest_edm_reason_raw, ea_fault_years,
                edm_commission_year, edm_commission_cohort, edm_commission_label,
                sensor_type, sensor_telemetry_mode, sensor_manufacturer, sensor_model, sensor_source,
                consent_receiving_water, consent_coord_diff_m, consent_source_agency,
                senedd_constituency, aonb_names_json
            )
            SELECT
                asset_uid, company, source_asset_id, ea_permit_id, site_name,
                legacy_overflow_site_id, legacy_associated_site_id,
                lat, lon, osgb_easting, osgb_northing, receiving_water,
                water_type, asset_type, dwf_consent_m3d, fft_consent_ls,
                storm_tank_capacity_m3, uv_disinfection, tanker_receiving_centre,
                protected_designations_json, nearest_rain_gauge_id, nearest_tide_station_id,
                constituency, local_authority, bathing_water_name, shellfish_water_name,
                ea_latest_year, ea_latest_spills, ea_latest_hours, ea_latest_edm_pct,
                ea_latest_events, ea_latest_data_days,
                wfd_waterbody_id, wfd_waterbody_name, hydro_receptor_class, hydro_routing_eligible,
                ea_latest_edm_reason, ea_latest_edm_reason_raw, ea_fault_years,
                edm_commission_year, edm_commission_cohort, edm_commission_label,
                sensor_type, sensor_telemetry_mode, sensor_manufacturer, sensor_model, sensor_source,
                consent_receiving_water, consent_coord_diff_m, consent_source_agency,
                senedd_constituency, aonb_names_json
            FROM _tmp_assets
            """
        )
        self.conn.unregister("_tmp_assets")
        return len(assets)

    def upsert_consented_discharges(self, records: list[ConsentedDischarge]) -> int:
        if not records:
            return 0
        table = pa.Table.from_pylist([r.model_dump() for r in records])
        self.conn.register("_tmp_consents", table)
        self.conn.execute(
            """
            INSERT OR REPLACE INTO consented_discharges (
                permit_ref, permit_version, holder, site_name, effluent_type,
                receiving_water, ngr, lat, lon, dwf_consent_m3d, max_flow_m3d,
                issued_date, revoked_date, source_agency
            )
            SELECT
                permit_ref, permit_version, holder, site_name, effluent_type,
                receiving_water, ngr, lat, lon, dwf_consent_m3d, max_flow_m3d,
                issued_date, revoked_date, source_agency
            FROM _tmp_consents
            """
        )
        self.conn.unregister("_tmp_consents")
        return len(records)

    def _label_older_annual_returns(self) -> None:
        """Give rows stored before ``source_dataset`` existed a source and the Scottish columns.

        The next sync replaces them. Until then a Scottish event count must not be read as a
        12/24 h count.
        """
        self.conn.execute(
            """
            UPDATE ea_annual_returns SET
                overflow_events = counted_spills_12_24hr,
                data_days = CAST(ROUND(edm_operation_pct * 3.65) AS INTEGER),
                counted_spills_12_24hr = NULL,
                edm_operation_pct = NULL,
                source_dataset = 'scottish_water'
            WHERE source_dataset IS NULL AND water_company_name = 'Scottish Water'
              AND overflow_events IS NULL
            """
        )
        self.conn.execute(
            """
            UPDATE ea_annual_returns SET source_dataset = CASE
                WHEN water_company_name = 'Scottish Water' THEN 'scottish_water'
                WHEN water_company_name = 'Hafren Dyfrdwy'
                  OR STARTS_WITH(unique_id, 'DCWW_') OR STARTS_WITH(unique_id, 'rt_wales_')
                THEN 'wales_rivers_trust'
                ELSE 'environment_agency'
            END
            WHERE source_dataset IS NULL
            """
        )

    def replace_ea_annual_returns(self, returns: list[EAAnnualReturn]) -> int:
        """Store returns so each source and year in the batch holds exactly these records.

        Rows left from an earlier sync of the same source and year are removed, because a key
        can change between syncs and the old row would then be counted as well. Sources and
        years missing from the batch are left alone.
        """
        keys = Counter((r.unique_id, r.annual_return_year) for r in returns)
        repeated = [k for k, n in keys.items() if n > 1]
        if repeated:
            raise ValueError(
                f"{len(repeated)} annual-return keys name more than one record, e.g. {repeated[:3]}"
            )
        if any(r.source_dataset is None for r in returns):
            raise ValueError("source_dataset is required to replace annual returns")
        batches: dict[tuple[str | None, int], list[str]] = {}
        for r in returns:
            batches.setdefault((r.source_dataset, r.annual_return_year), []).append(r.unique_id)
        self.conn.execute("BEGIN TRANSACTION")
        try:
            stored = self.upsert_ea_annual_returns(returns)
            for (source, year), uids in batches.items():
                self.conn.register("_tmp_ea_keep", pa.table({"unique_id": uids}))
                self.conn.execute(
                    """
                    DELETE FROM ea_annual_returns
                    WHERE source_dataset = ? AND annual_return_year = ?
                      AND unique_id NOT IN (SELECT unique_id FROM _tmp_ea_keep)
                    """,
                    [source, year],
                )
                self.conn.unregister("_tmp_ea_keep")
            self.conn.execute("COMMIT")
        except Exception:
            self.conn.execute("ROLLBACK")
            raise
        return stored

    def upsert_ea_annual_returns(self, returns: list[EAAnnualReturn]) -> int:
        if not returns:
            return 0
        table = pa.Table.from_pylist([r.model_dump() for r in returns])
        self.conn.register("_tmp_ea_ret", table)
        self.conn.execute(
            """
            INSERT OR REPLACE INTO ea_annual_returns (
                unique_id, annual_return_year, water_company_name,
                site_name_ea, site_name_wasc, permit_ref, asset_type,
                bathing_water, shellfish_water, wfd_waterbody_id, wfd_waterbody_name,
                constituency, local_authority, counted_spills_12_24hr,
                total_duration_hrs, edm_operation_pct, longterm_avg_spills,
                ngr_easting, ngr_northing,
                edm_operation_reason, edm_operation_reason_raw, edm_operation_action,
                edm_commission_year, edm_commission_cohort, edm_commission_label,
                overflow_events, data_days, source_dataset
            )
            SELECT
                unique_id, annual_return_year, water_company_name,
                site_name_ea, site_name_wasc, permit_ref, asset_type,
                bathing_water, shellfish_water, wfd_waterbody_id, wfd_waterbody_name,
                constituency, local_authority, counted_spills_12_24hr,
                total_duration_hrs, edm_operation_pct, longterm_avg_spills,
                ngr_easting, ngr_northing,
                edm_operation_reason, edm_operation_reason_raw, edm_operation_action,
                edm_commission_year, edm_commission_cohort, edm_commission_label,
                overflow_events, data_days, source_dataset
            FROM _tmp_ea_ret
            """
        )
        self.conn.unregister("_tmp_ea_ret")
        return len(returns)

    def upsert_sensor_hardware(self, records: list[SensorHardwareRecord]) -> int:
        if not records:
            return 0
        table = pa.Table.from_pylist([r.model_dump() for r in records])
        self.conn.register("_tmp_sensor_hw", table)
        self.conn.execute(
            """
            INSERT OR REPLACE INTO sensor_hardware (
                record_uid, company, unique_id, permit_ref, site_name,
                sensor_type, raw_sensor_type, telemetry_mode, manufacturer,
                model, mcerts_certified, installed_year, source_eir_ref, notes
            )
            SELECT
                record_uid, company, unique_id, permit_ref, site_name,
                sensor_type, raw_sensor_type, telemetry_mode, manufacturer,
                model, mcerts_certified, installed_year, source_eir_ref, notes
            FROM _tmp_sensor_hw
            """
        )
        self.conn.unregister("_tmp_sensor_hw")
        return len(records)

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
            FROM _tmp_events AS incoming
            -- A history row with no new stop must not undo what the polls added to the stored one.
            WHERE incoming.event_uid NOT LIKE 'thames_hist:%' OR NOT EXISTS (
                SELECT 1 FROM spill_events AS stored
                WHERE stored.event_uid = incoming.event_uid
                  AND (incoming.end_utc IS NULL OR incoming.end_utc = stored.end_utc)
            )
            """
        )
        self.conn.unregister("_tmp_events")
        self._merge_thames_copies()
        return len(events)

    def _merge_thames_copies(self) -> None:
        """Keep one row for each discharge held from both the polls and Thames Water's history.

        Rows with the same monitor and start are the same discharge. The history's row stays.
        Its stop is the company's, while the polls sometimes had to estimate one, and its ID
        does not change when the polls that saw the discharge leave the build. A history row
        with no stop takes the polls' version, so a stop known to either ends the discharge.

        This checks the whole table, so copies stored before the rule existed go too.
        """
        same_discharge = """
            h.event_uid LIKE 'thames_hist:%' AND p.event_uid LIKE 'live:%'
            AND p.asset_uid = h.asset_uid AND p.start_utc = h.start_utc
        """
        self.conn.execute(
            f"""
            UPDATE spill_events AS h
            SET end_utc = p.end_utc, duration_mins = p.duration_mins,
                is_ongoing = p.is_ongoing, status_current = p.status_current
            FROM spill_events AS p
            WHERE {same_discharge} AND h.status_current <> ?
            """,
            [THAMES_HISTORY_ENDED],
        )
        # Keep what only the polls saw: the offline flag and their log of each change.
        self.conn.execute(
            f"""
            UPDATE spill_events AS h
            SET interrupted_by_offline = p.interrupted_by_offline,
                status_history_json = to_json(
                    list_prepend(
                        json_extract(h.status_history_json, '$[0]'),
                        p.status_history_json::JSON::JSON[]
                    )
                )::VARCHAR
            FROM spill_events AS p
            WHERE {same_discharge}
            """
        )
        self.conn.execute(
            f"DELETE FROM spill_events AS p USING spill_events AS h WHERE {same_discharge}"
        )

    def clear_misfiled_thames_history(self, since: datetime, keep: list[str]) -> None:
        """Remove stored Thames Water history that may be under the wrong monitor of its permit.

        Call this with a fresh import of the history: ``since`` is its oldest alert and ``keep``
        the IDs of its events. Where monitors share a permit, two kinds of row go:

        - Rows that do not name their location. An earlier importer filed every alert on the
          permit under one monitor, and paired one monitor's start with another's stop.
        - Rows in the period of the import that the import does not have. Later polls can show
          that a location is a different monitor, and its rows then have new IDs.
        """
        self.conn.execute(
            """
            DELETE FROM spill_events AS h USING assets AS a
            WHERE h.event_uid LIKE 'thames_hist:%' AND a.asset_uid = h.asset_uid
              AND EXISTS (
                  SELECT 1 FROM assets AS other
                  WHERE other.company = a.company AND other.ea_permit_id = a.ea_permit_id
                    AND other.asset_uid <> a.asset_uid
              )
              AND (
                  json_extract_string(h.status_history_json, '$[0].location') IS NULL
                  OR (h.start_utc >= ? AND NOT list_contains(?::VARCHAR[], h.event_uid))
              )
            """,
            [since, keep],
        )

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

    def upsert_wwtw_flows(self, rows: list[WWTWFlowObservation]) -> int:
        if not rows:
            return 0
        table = pa.Table.from_pylist([r.model_dump() for r in rows])
        self.conn.register("_tmp_wwtw_flows", table)
        self.conn.execute(
            """
            INSERT OR REPLACE INTO wwtw_flow_timeseries (
                asset_uid, permit_ref, stream_type, sub_catchment,
                timestamp_utc, value, unit, uncertainty_pct, qa_flag, source_eir_ref
            )
            SELECT
                asset_uid, permit_ref, stream_type, sub_catchment,
                timestamp_utc, value, unit, uncertainty_pct, qa_flag, source_eir_ref
            FROM _tmp_wwtw_flows
            """
        )
        self.conn.unregister("_tmp_wwtw_flows")
        return len(rows)

    def upsert_wwtw_samples(self, samples: list[WWTWQualitySample]) -> int:
        if not samples:
            return 0
        table = pa.Table.from_pylist([s.model_dump() for s in samples])
        self.conn.register("_tmp_wwtw_samples", table)
        self.conn.execute(
            """
            INSERT OR REPLACE INTO wwtw_quality_samples (
                sample_uid, asset_uid, permit_ref, sample_point, sub_catchment,
                timestamp_utc, sampling_mode, determinand, value, unit, source_ref
            )
            SELECT
                sample_uid, asset_uid, permit_ref, sample_point, sub_catchment,
                timestamp_utc, sampling_mode, determinand, value, unit, source_ref
            FROM _tmp_wwtw_samples
            """
        )
        self.conn.unregister("_tmp_wwtw_samples")
        return len(samples)

    def update_asset_wwtw_permits(self, updates: list[dict[str, Any]]) -> int:
        """Update WwTW permit and capacity fields on assets by asset_uid or ea_permit_id."""
        if not updates:
            return 0
        updated = 0
        for row in updates:
            uid = row.get("asset_uid")
            permit = row.get("ea_permit_id") or row.get("permit_ref")
            if not uid and not permit:
                continue
            params = [
                row.get("dwf_consent_m3d"),
                row.get("fft_consent_ls"),
                row.get("storm_tank_capacity_m3"),
                row.get("uv_disinfection"),
                row.get("tanker_receiving_centre"),
            ]
            if uid:
                res = self.conn.execute(
                    """
                    UPDATE assets
                    SET dwf_consent_m3d = COALESCE(?, dwf_consent_m3d),
                        fft_consent_ls = COALESCE(?, fft_consent_ls),
                        storm_tank_capacity_m3 = COALESCE(?, storm_tank_capacity_m3),
                        uv_disinfection = COALESCE(?, uv_disinfection),
                        tanker_receiving_centre = COALESCE(?, tanker_receiving_centre)
                    WHERE asset_uid = ?
                    """,
                    [*params, uid],
                )
            else:
                res = self.conn.execute(
                    """
                    UPDATE assets
                    SET dwf_consent_m3d = COALESCE(?, dwf_consent_m3d),
                        fft_consent_ls = COALESCE(?, fft_consent_ls),
                        storm_tank_capacity_m3 = COALESCE(?, storm_tank_capacity_m3),
                        uv_disinfection = COALESCE(?, uv_disinfection),
                        tanker_receiving_centre = COALESCE(?, tanker_receiving_centre)
                    WHERE UPPER(TRIM(ea_permit_id)) = UPPER(TRIM(?))
                    """,
                    [*params, str(permit)],
                )
            cnt = res.fetchone()
            updated += int(cnt[0]) if cnt and cnt[0] is not None else 0
        return updated

    def query_df(self, sql: str, params: list[Any] | None = None) -> pl.DataFrame:
        """Execute SQL and return a Polars DataFrame without DB-API copy warnings."""
        if params:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                rel = self.conn.execute(sql, params)
                return pl.from_arrow(rel.to_arrow_table())
        return pl.from_arrow(self.conn.sql(sql).to_arrow_table())
