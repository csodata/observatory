"""Canonical Pydantic v2 models and DuckDB DDL for the csodata v2 lakehouse."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import IntEnum
from typing import Any

from pydantic import BaseModel


class StatusCode(IntEnum):
    """Standardized EDM monitor status code."""

    OFFLINE = -1
    NOT_DISCHARGING = 0
    DISCHARGING = 1


def ensure_utc(dt: datetime | None) -> datetime | None:
    """Normalize a datetime to timezone-aware UTC."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


class Asset(BaseModel):
    """Canonical master register entry for a storm overflow / CSO outfall."""

    asset_uid: str
    company: str
    source_asset_id: str
    ea_permit_id: str | None = None
    site_name: str | None = None
    legacy_overflow_site_id: int | None = None
    legacy_associated_site_id: int | None = None
    lat: float | None = None
    lon: float | None = None
    osgb_easting: float | None = None
    osgb_northing: float | None = None
    receiving_water: str | None = None
    water_type: str = "unknown"  # coastal | estuarine | inland_river | unknown
    asset_type: str = "cso"
    dwf_consent_m3d: float | None = None
    fft_consent_ls: float | None = None
    storm_tank_capacity_m3: float | None = None
    uv_disinfection: bool | None = None
    tanker_receiving_centre: bool | None = None
    protected_designations_json: str = "[]"
    nearest_rain_gauge_id: str | None = None
    nearest_tide_station_id: str | None = None
    constituency: str | None = None
    local_authority: str | None = None
    bathing_water_name: str | None = None
    shellfish_water_name: str | None = None
    ea_latest_year: int | None = None
    ea_latest_spills: int | None = None
    ea_latest_hours: float | None = None
    ea_latest_edm_pct: float | None = None
    ea_latest_events: int | None = None
    ea_latest_data_days: int | None = None
    wfd_waterbody_id: str | None = None
    wfd_waterbody_name: str | None = None
    hydro_receptor_class: str = "unknown"
    hydro_routing_eligible: bool = False
    ea_latest_edm_reason: str | None = None
    ea_latest_edm_reason_raw: str | None = None
    ea_fault_years: int = 0
    edm_commission_year: int | None = None
    edm_commission_cohort: str | None = None
    edm_commission_label: str | None = None
    sensor_type: str | None = None
    sensor_telemetry_mode: str | None = None
    sensor_manufacturer: str | None = None
    sensor_model: str | None = None
    sensor_source: str | None = None
    consent_receiving_water: str | None = None
    consent_coord_diff_m: float | None = None
    consent_source_agency: str | None = None
    senedd_constituency: str | None = None
    aonb_names_json: str = "[]"


class ConsentedDischarge(BaseModel):
    """Public register record from EA/NRW Consented Discharges to Controlled Waters with Conditions."""

    permit_ref: str
    permit_version: str | None = None
    holder: str | None = None
    site_name: str | None = None
    effluent_type: str | None = None
    receiving_water: str | None = None
    ngr: str | None = None
    lat: float | None = None
    lon: float | None = None
    dwf_consent_m3d: float | None = None
    max_flow_m3d: float | None = None
    issued_date: str | None = None
    revoked_date: str | None = None
    source_agency: str = "EA"


class EAAnnualReturn(BaseModel):
    """Official Environment Agency EDM Annual Return record."""

    unique_id: str
    annual_return_year: int
    water_company_name: str
    site_name_ea: str | None = None
    site_name_wasc: str | None = None
    permit_ref: str | None = None
    asset_type: str | None = None
    bathing_water: str | None = None
    shellfish_water: str | None = None
    wfd_waterbody_id: str | None = None
    wfd_waterbody_name: str | None = None
    constituency: str | None = None
    local_authority: str | None = None
    counted_spills_12_24hr: int | None = None
    total_duration_hrs: float | None = None
    edm_operation_pct: float | None = None
    # Scottish Water publishes events and days with data, not 12/24 h counts and operability.
    overflow_events: int | None = None
    data_days: int | None = None
    longterm_avg_spills: float | None = None
    ngr_easting: float | None = None
    ngr_northing: float | None = None
    edm_operation_reason: str | None = None
    edm_operation_reason_raw: str | None = None
    edm_operation_action: str | None = None
    edm_commission_year: int | None = None
    edm_commission_cohort: str | None = None
    edm_commission_label: str | None = None
    source_dataset: str | None = None


class SensorHardwareRecord(BaseModel):
    """Disclosed EDM sensor/logger hardware record (e.g. from EIR/FOI CSV)."""

    record_uid: str
    company: str | None = None
    unique_id: str | None = None
    permit_ref: str | None = None
    site_name: str | None = None
    sensor_type: str
    raw_sensor_type: str | None = None
    telemetry_mode: str | None = None
    manufacturer: str | None = None
    model: str | None = None
    mcerts_certified: bool | None = None
    installed_year: int | None = None
    source_eir_ref: str | None = None
    notes: str | None = None


class RawSnapshot(BaseModel):
    """Tamper-evident audit ledger entry for a single API poll or archive import."""

    snapshot_id: str
    source: str
    observed_at_utc: datetime
    payload_sha256: str
    record_count: int
    parquet_uri: str | None = None
    status: str = "ok"
    error_message: str | None = None


class MonitorObservation(BaseModel):
    """Bitemporal poll observation of an asset's live state."""

    asset_uid: str
    observed_at_utc: datetime
    status_code: StatusCode
    status_start_utc: datetime | None = None
    latest_event_start_utc: datetime | None = None
    latest_event_end_utc: datetime | None = None
    last_updated_utc: datetime | None = None
    raw_status_label: str | None = None
    snapshot_id: str
    extra_json: str = "{}"


# SpillEvent.status_current of a discharge whose stop is in Thames Water's own history.
THAMES_HISTORY_ENDED = "Thames Alert History"


class SpillEvent(BaseModel):
    """Canonical physical discharge event (1 row per physical spill)."""

    event_uid: str
    asset_uid: str
    source_event_id: str | None = None
    start_utc: datetime
    end_utc: datetime | None = None
    duration_mins: float | None = None
    is_ongoing: bool = False
    is_boundary_truncated: bool = False
    interrupted_by_offline: bool = False
    ea_12_24_spill_count: int | None = None
    status_current: str = "Unverified"
    status_history_json: str = "[]"
    rainfall_24h_mm: float | None = None
    rainfall_48h_mm: float | None = None
    antecedent_precip_idx: float | None = None
    weather_class: str = "unknown"
    tidal_cycles_spanned: float | None = None
    tide_phase_at_start: str | None = None
    false_positive_score: float | None = None
    false_negative_risk_context: str | None = None


class EventReceptor(BaseModel):
    """1-to-many join linking a physical spill event to impacted receptors."""

    event_uid: str
    receptor_id: str
    receptor_type: str = "bathing_water"
    receptor_name: str
    company_claimed_impacting: bool | None = None
    tidal_exposure_score: float | None = None


class EnvMeasurement(BaseModel):
    """Unified environmental telemetry record (rainfall, tide, BWQ, Sec 82, lab)."""

    station_id: str
    provider: str
    timestamp_utc: datetime
    parameter: str
    value: float
    unit: str
    qa_flag: str = "raw"
    lat: float | None = None
    lon: float | None = None
    meta_json: str = "{}"


class WWTWFlowObservation(BaseModel):
    """MCERTS 15-minute or daily WwTW flow telemetry record (FFT, FFW, FTW, daily FE)."""

    asset_uid: str
    permit_ref: str | None = None
    stream_type: str  # fft | ffw | ftw | fe_daily
    sub_catchment: str = "main"
    timestamp_utc: datetime
    value: float
    unit: str = "l_s"  # l_s | m3_d
    uncertainty_pct: float = 8.0
    qa_flag: str = "ok"  # ok | dropout | suspect | raw
    source_eir_ref: str | None = None


class WWTWQualitySample(BaseModel):
    """Paired WwTW Crude Influent / Final Effluent / Receiving Water chemistry sample."""

    sample_uid: str
    asset_uid: str
    permit_ref: str | None = None
    sample_point: str  # crude_influent | final_effluent | storm_overflow | receiving_water
    sub_catchment: str = "main"
    timestamp_utc: datetime
    sampling_mode: str = "unknown"  # grab | composite_24h | unknown
    determinand: str
    value: float
    unit: str = "mg/L"
    source_ref: str | None = None


DUCKDB_DDL = """
CREATE TABLE IF NOT EXISTS assets (
    asset_uid VARCHAR PRIMARY KEY,
    company VARCHAR NOT NULL,
    source_asset_id VARCHAR NOT NULL,
    ea_permit_id VARCHAR,
    site_name VARCHAR,
    legacy_overflow_site_id BIGINT,
    legacy_associated_site_id BIGINT,
    lat DOUBLE,
    lon DOUBLE,
    osgb_easting DOUBLE,
    osgb_northing DOUBLE,
    receiving_water VARCHAR,
    water_type VARCHAR NOT NULL DEFAULT 'unknown',
    asset_type VARCHAR NOT NULL DEFAULT 'cso',
    dwf_consent_m3d DOUBLE,
    fft_consent_ls DOUBLE,
    storm_tank_capacity_m3 DOUBLE,
    uv_disinfection BOOLEAN,
    tanker_receiving_centre BOOLEAN,
    protected_designations_json VARCHAR NOT NULL DEFAULT '[]',
    nearest_rain_gauge_id VARCHAR,
    nearest_tide_station_id VARCHAR,
    constituency VARCHAR,
    local_authority VARCHAR,
    bathing_water_name VARCHAR,
    shellfish_water_name VARCHAR,
    ea_latest_year INTEGER,
    ea_latest_spills INTEGER,
    ea_latest_hours DOUBLE,
    ea_latest_edm_pct DOUBLE,
    ea_latest_events INTEGER,
    ea_latest_data_days INTEGER,
    wfd_waterbody_id VARCHAR,
    wfd_waterbody_name VARCHAR,
    hydro_receptor_class VARCHAR NOT NULL DEFAULT 'unknown',
    hydro_routing_eligible BOOLEAN NOT NULL DEFAULT FALSE,
    ea_latest_edm_reason VARCHAR,
    ea_latest_edm_reason_raw VARCHAR,
    ea_fault_years INTEGER NOT NULL DEFAULT 0,
    edm_commission_year INTEGER,
    edm_commission_cohort VARCHAR,
    edm_commission_label VARCHAR,
    sensor_type VARCHAR,
    sensor_telemetry_mode VARCHAR,
    sensor_manufacturer VARCHAR,
    sensor_model VARCHAR,
    sensor_source VARCHAR,
    consent_receiving_water VARCHAR,
    consent_coord_diff_m DOUBLE,
    consent_source_agency VARCHAR,
    senedd_constituency VARCHAR,
    aonb_names_json VARCHAR NOT NULL DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS consented_discharges (
    permit_ref VARCHAR PRIMARY KEY,
    permit_version VARCHAR,
    holder VARCHAR,
    site_name VARCHAR,
    effluent_type VARCHAR,
    receiving_water VARCHAR,
    ngr VARCHAR,
    lat DOUBLE,
    lon DOUBLE,
    dwf_consent_m3d DOUBLE,
    max_flow_m3d DOUBLE,
    issued_date VARCHAR,
    revoked_date VARCHAR,
    source_agency VARCHAR NOT NULL DEFAULT 'EA'
);

CREATE TABLE IF NOT EXISTS ea_annual_returns (
    unique_id VARCHAR NOT NULL,
    annual_return_year INTEGER NOT NULL,
    water_company_name VARCHAR NOT NULL,
    site_name_ea VARCHAR,
    site_name_wasc VARCHAR,
    permit_ref VARCHAR,
    asset_type VARCHAR,
    bathing_water VARCHAR,
    shellfish_water VARCHAR,
    wfd_waterbody_id VARCHAR,
    wfd_waterbody_name VARCHAR,
    constituency VARCHAR,
    local_authority VARCHAR,
    counted_spills_12_24hr INTEGER,
    total_duration_hrs DOUBLE,
    edm_operation_pct DOUBLE,
    longterm_avg_spills DOUBLE,
    ngr_easting DOUBLE,
    ngr_northing DOUBLE,
    edm_operation_reason VARCHAR,
    edm_operation_reason_raw VARCHAR,
    edm_operation_action VARCHAR,
    edm_commission_year INTEGER,
    edm_commission_cohort VARCHAR,
    edm_commission_label VARCHAR,
    overflow_events INTEGER,
    data_days INTEGER,
    source_dataset VARCHAR,
    PRIMARY KEY (unique_id, annual_return_year)
);

CREATE TABLE IF NOT EXISTS sensor_hardware (
    record_uid VARCHAR PRIMARY KEY,
    company VARCHAR,
    unique_id VARCHAR,
    permit_ref VARCHAR,
    site_name VARCHAR,
    sensor_type VARCHAR NOT NULL,
    raw_sensor_type VARCHAR,
    telemetry_mode VARCHAR,
    manufacturer VARCHAR,
    model VARCHAR,
    mcerts_certified BOOLEAN,
    installed_year INTEGER,
    source_eir_ref VARCHAR,
    notes VARCHAR
);

CREATE TABLE IF NOT EXISTS raw_snapshots (
    snapshot_id VARCHAR PRIMARY KEY,
    source VARCHAR NOT NULL,
    observed_at_utc TIMESTAMPTZ NOT NULL,
    payload_sha256 VARCHAR NOT NULL,
    record_count BIGINT NOT NULL,
    parquet_uri VARCHAR,
    status VARCHAR NOT NULL DEFAULT 'ok',
    error_message VARCHAR
);

CREATE TABLE IF NOT EXISTS monitor_observations (
    asset_uid VARCHAR NOT NULL,
    observed_at_utc TIMESTAMPTZ NOT NULL,
    status_code INTEGER NOT NULL,
    status_start_utc TIMESTAMPTZ,
    latest_event_start_utc TIMESTAMPTZ,
    latest_event_end_utc TIMESTAMPTZ,
    last_updated_utc TIMESTAMPTZ,
    raw_status_label VARCHAR,
    snapshot_id VARCHAR NOT NULL,
    extra_json VARCHAR NOT NULL DEFAULT '{}',
    PRIMARY KEY (asset_uid, observed_at_utc, snapshot_id)
);

CREATE TABLE IF NOT EXISTS spill_events (
    event_uid VARCHAR PRIMARY KEY,
    asset_uid VARCHAR NOT NULL,
    source_event_id VARCHAR,
    start_utc TIMESTAMPTZ NOT NULL,
    end_utc TIMESTAMPTZ,
    duration_mins DOUBLE,
    is_ongoing BOOLEAN NOT NULL DEFAULT FALSE,
    is_boundary_truncated BOOLEAN NOT NULL DEFAULT FALSE,
    interrupted_by_offline BOOLEAN NOT NULL DEFAULT FALSE,
    ea_12_24_spill_count INTEGER,
    status_current VARCHAR NOT NULL DEFAULT 'Unverified',
    status_history_json VARCHAR NOT NULL DEFAULT '[]',
    rainfall_24h_mm DOUBLE,
    rainfall_48h_mm DOUBLE,
    antecedent_precip_idx DOUBLE,
    weather_class VARCHAR NOT NULL DEFAULT 'unknown',
    tidal_cycles_spanned DOUBLE,
    tide_phase_at_start VARCHAR,
    false_positive_score DOUBLE,
    false_negative_risk_context VARCHAR
);

CREATE TABLE IF NOT EXISTS event_receptors (
    event_uid VARCHAR NOT NULL,
    receptor_id VARCHAR NOT NULL,
    receptor_type VARCHAR NOT NULL DEFAULT 'bathing_water',
    receptor_name VARCHAR NOT NULL,
    company_claimed_impacting BOOLEAN,
    tidal_exposure_score DOUBLE,
    PRIMARY KEY (event_uid, receptor_id)
);

CREATE TABLE IF NOT EXISTS env_timeseries (
    station_id VARCHAR NOT NULL,
    provider VARCHAR NOT NULL,
    timestamp_utc TIMESTAMPTZ NOT NULL,
    parameter VARCHAR NOT NULL,
    value DOUBLE NOT NULL,
    unit VARCHAR NOT NULL,
    qa_flag VARCHAR NOT NULL DEFAULT 'raw',
    lat DOUBLE,
    lon DOUBLE,
    meta_json VARCHAR NOT NULL DEFAULT '{}',
    PRIMARY KEY (station_id, provider, timestamp_utc, parameter)
);

CREATE TABLE IF NOT EXISTS river_nodes (
    node_id VARCHAR PRIMARY KEY,
    easting DOUBLE NOT NULL,
    northing DOUBLE NOT NULL,
    lat DOUBLE,
    lon DOUBLE,
    category VARCHAR,
    is_sea_outlet BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE IF NOT EXISTS river_links (
    link_id VARCHAR PRIMARY KEY,
    start_node VARCHAR NOT NULL,
    end_node VARCHAR NOT NULL,
    next_link_id VARCHAR,
    watercourse_name VARCHAR,
    form VARCHAR,
    length_m DOUBLE NOT NULL,
    strahler_order INTEGER NOT NULL DEFAULT 1,
    upstream_length_m DOUBLE NOT NULL DEFAULT 0.0,
    dist_to_sea_m DOUBLE,
    travel_to_sea_h DOUBLE,
    outlet_node_id VARCHAR,
    basin_id VARCHAR,
    basin_name VARCHAR,
    mouth_bw_sf_name VARCHAR,
    mouth_bw_sf_km DOUBLE,
    geom_wgs84_json VARCHAR NOT NULL
);

CREATE TABLE IF NOT EXISTS river_mouths (
    node_id VARCHAR PRIMARY KEY,
    supplied_outlet_node_id VARCHAR NOT NULL,
    link_id VARCHAR NOT NULL,
    easting DOUBLE NOT NULL,
    northing DOUBLE NOT NULL,
    method VARCHAR NOT NULL,
    moved_m DOUBLE NOT NULL,
    main_stem BOOLEAN NOT NULL,
    tidal_limit_easting DOUBLE,
    tidal_limit_northing DOUBLE,
    release_easting DOUBLE,
    release_northing DOUBLE
);

CREATE TABLE IF NOT EXISTS asset_river_snap (
    asset_uid VARCHAR PRIMARY KEY,
    link_id VARCHAR NOT NULL,
    snap_distance_m DOUBLE NOT NULL,
    chainage_m DOUBLE NOT NULL DEFAULT 0.0,
    name_matched BOOLEAN NOT NULL DEFAULT FALSE,
    snap_confidence VARCHAR NOT NULL,
    dist_to_sea_km DOUBLE,
    travel_to_sea_h DOUBLE,
    outlet_node_id VARCHAR,
    basin_id VARCHAR,
    river_name VARCHAR,
    downstream_bw_sf_name VARCHAR,
    downstream_bw_sf_km DOUBLE
);

CREATE TABLE IF NOT EXISTS wwtw_flow_timeseries (
    asset_uid VARCHAR NOT NULL,
    permit_ref VARCHAR,
    stream_type VARCHAR NOT NULL,
    sub_catchment VARCHAR NOT NULL DEFAULT 'main',
    timestamp_utc TIMESTAMPTZ NOT NULL,
    value DOUBLE NOT NULL,
    unit VARCHAR NOT NULL DEFAULT 'l_s',
    uncertainty_pct DOUBLE NOT NULL DEFAULT 8.0,
    qa_flag VARCHAR NOT NULL DEFAULT 'ok',
    source_eir_ref VARCHAR,
    PRIMARY KEY (asset_uid, stream_type, sub_catchment, timestamp_utc)
);

CREATE TABLE IF NOT EXISTS wwtw_quality_samples (
    sample_uid VARCHAR PRIMARY KEY,
    asset_uid VARCHAR NOT NULL,
    permit_ref VARCHAR,
    sample_point VARCHAR NOT NULL,
    sub_catchment VARCHAR NOT NULL DEFAULT 'main',
    timestamp_utc TIMESTAMPTZ NOT NULL,
    sampling_mode VARCHAR NOT NULL DEFAULT 'unknown',
    determinand VARCHAR NOT NULL,
    value DOUBLE NOT NULL,
    unit VARCHAR NOT NULL DEFAULT 'mg/L',
    source_ref VARCHAR
);

CREATE INDEX IF NOT EXISTS idx_obs_asset_time ON monitor_observations(asset_uid, observed_at_utc);
CREATE INDEX IF NOT EXISTS idx_events_asset_start ON spill_events(asset_uid, start_utc);
CREATE INDEX IF NOT EXISTS idx_env_station_time ON env_timeseries(station_id, parameter, timestamp_utc);
CREATE INDEX IF NOT EXISTS idx_river_links_next ON river_links(next_link_id);
CREATE INDEX IF NOT EXISTS idx_river_links_basin ON river_links(basin_id);
CREATE INDEX IF NOT EXISTS idx_asset_snap_link ON asset_river_snap(link_id);
CREATE INDEX IF NOT EXISTS idx_wwtw_flow_asset_time ON wwtw_flow_timeseries(asset_uid, stream_type, timestamp_utc);
CREATE INDEX IF NOT EXISTS idx_wwtw_qual_asset_time ON wwtw_quality_samples(asset_uid, determinand, timestamp_utc);

-- The latest status of each monitor. A monitor that is not in its company's latest poll has no
-- current status, because the feed left it out or could not be read. It gets status_code -1
-- (offline / no data), so that it never passes for one that is not discharging. What the feed
-- last said about it is in last_status_code, at observed_at_utc.
CREATE OR REPLACE VIEW latest_status AS
WITH latest AS (
    SELECT *, split_part(asset_uid, ':', 1) AS company
    FROM monitor_observations
    QUALIFY ROW_NUMBER() OVER (PARTITION BY asset_uid ORDER BY observed_at_utc DESC) = 1
),
polled AS (
    SELECT company, MAX(polled_at_utc) AS polled_at_utc
    FROM (
        SELECT company, observed_at_utc AS polled_at_utc FROM latest
        UNION ALL
        SELECT source, observed_at_utc FROM raw_snapshots
    )
    GROUP BY company
),
dated AS (
    SELECT latest.*, observed_at_utc >= polled_at_utc AS in_latest_poll
    FROM latest JOIN polled USING (company)
)
SELECT
    asset_uid,
    observed_at_utc,
    in_latest_poll,
    CASE WHEN in_latest_poll THEN dated.status_code ELSE -1 END AS status_code,
    dated.status_code AS last_status_code,
    CASE WHEN in_latest_poll THEN dated.status_start_utc END AS status_start_utc,
    latest_event_start_utc,
    latest_event_end_utc
FROM dated;
"""


def models_to_records(models: list[BaseModel]) -> list[dict[str, Any]]:
    """Serialize a list of Pydantic models into Python dicts."""
    return [m.model_dump() for m in models]
