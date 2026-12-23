"""Environment Agency, Wales (NRW/Rivers Trust), and Scotland EDM Annual Returns ingestion & cross-walk."""

from __future__ import annotations

import asyncio
import re
import sys
from collections import Counter
from dataclasses import dataclass
from typing import Any

import httpx

from csodata.ingest.adapters import request_json_with_retry
from csodata.schema import EAAnnualReturn
from csodata.storage import LakehouseStore

EA_ANNUAL_RETURNS_URL = (
    "https://services1.arcgis.com/JZM7qJpmv7vJ0Hzx/arcgis/rest/services/"
    "edm_annual_returns_all_years_public/FeatureServer/0/query"
)

WALES_RT_URLS: dict[int, str] = {
    2025: (
        "https://services3.arcgis.com/Bb8lfThdhugyc4G3/arcgis/rest/services/"
        "Event_Duration_Monitoring_Storm_Overflows_2025/FeatureServer/0/query"
    ),
    2024: (
        "https://services3.arcgis.com/Bb8lfThdhugyc4G3/arcgis/rest/services/"
        "Storm_Overflow_EDM_Annual_Returns_2024/FeatureServer/0/query"
    ),
    2023: (
        "https://services3.arcgis.com/Bb8lfThdhugyc4G3/arcgis/rest/services/"
        "edm_2023_tidy_final/FeatureServer/0/query"
    ),
}

SCOTLAND_OFFICIAL_URL = (
    "https://services-eu1.arcgis.com/2REzQtl8TdVlI8S0/arcgis/rest/services/"
    "Scottish_Water_Overflow_Events/FeatureServer/0/query"
)
SCOTLAND_RT_URL = (
    "https://services3.arcgis.com/Bb8lfThdhugyc4G3/arcgis/rest/services/"
    "SW_EDM_2023_2025/FeatureServer/0/query"
)

SOURCE_EA = "environment_agency"
SOURCE_WALES = "wales_rivers_trust"
SOURCE_SCOTLAND = "scottish_water"

EXCEL_EPOCH_MS = -2209161600000.0  # 1899-12-30T00:00:00Z

EA_OUT_FIELDS = ",".join(
    [
        "unique_id",
        "old_unique_id_pre_2024",
        "GlobalID",
        "OBJECTID",
        "annual_return_year",
        "water_company_name",
        "site_name_ea_condat",
        "site_name_wasc_op_name",
        "permit_reference_ea_condat",
        "storm_discharge_asset_type",
        "bathing_water",
        "shellfish_water",
        "wfd_waterbody_id",
        "wfd_waterbody_name",
        "localauthority_area_name_calculated",
        "westcont_area_name_calculated",
        "counted_spills_12_24hr_calculated",
        "total_spill_duration_hrs_calculated",
        "edm_operation_percent_calculated",
        "longterm_average_spill_count_calculated",
        "ngr_easting",
        "ngr_northing",
        "data_start_calendar_year",
        "initial_edm_commission_date",
        "edm_operation_reporting_percent_primary_reason_less_than_90_perc",
        "edm_operation_action_taken_planned_status_timeframe",
    ]
)

HARDWARE_FAULT_CODES = (
    "sensor_failure",
    "comms_failure",
    "telemetry_failure",
    "power_failure",
    "install_design",
    "non_telemetry_logger",
)

_YEAR_RE = re.compile(r"\b(19\d{2}|20\d{2})\b")

SENTINEL_NULLS = {
    "",
    "no",
    "not applicable",
    "#n/a",
    "not in consents database",
    "none",
    "null",
    "false",
}


def _clean_str(val: Any) -> str | None:
    if val is None:
        return None
    s = str(val).strip()
    if s.lower() in SENTINEL_NULLS:
        return None
    return s


def _clean_int(val: Any) -> int | None:
    if val is None or val == "":
        return None
    try:
        return int(round(float(val)))
    except (TypeError, ValueError):
        return None


def _clean_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def normalize_edm_fault_reason(raw: str | None) -> str | None:
    """Normalize EA/NRW <90% operational reason strings to canonical fault codes."""
    s = _clean_str(raw)
    if not s:
        return None
    low = s.lower()
    if "non-telemetry" in low or "non telemetry" in low:
        return "non_telemetry_logger"
    if "sensor failure" in low:
        return "sensor_failure"
    if "comms failure" in low or "communication" in low:
        return "comms_failure"
    if "telemetry" in low or "archiving" in low:
        return "telemetry_failure"
    if "power failure" in low:
        return "power_failure"
    if "installation" in low or "set-up" in low or "design issue" in low:
        return "install_design"
    if "maintenance" in low or "capital" in low:
        return "maintenance_works"
    if "no longer operational" in low or "permit revoked" in low:
        return "revoked_decommissioned"
    return "other"


def _cohort_for_year(year: int) -> str:
    if year < 2016:
        return "pre_2016"
    if year <= 2019:
        return "2016_2019"
    if year <= 2021:
        return "2020_2021"
    if year <= 2023:
        return "2022_2023"
    return "2024_plus"


def parse_edm_commission(
    data_start_year: Any = None, initial_date: Any = None
) -> tuple[int | None, str | None, str | None]:
    """Parse EA/Wales monitor commission metadata into (exact_year, cohort, display_label)."""
    for raw in (data_start_year, initial_date):
        if raw is None:
            continue
        if isinstance(raw, (int, float)) and not isinstance(raw, bool):
            y = int(round(float(raw)))
            if 1990 <= y <= 2035:
                return y, _cohort_for_year(y), str(y)
            continue
        s = _clean_str(raw)
        if not s:
            continue
        low = s.lower()
        if "not technically feasible" in low or "not required" in low:
            continue
        if "pre-2010" in low or "pre 2010" in low:
            return None, "pre_2016", "Pre-2010"
        if "pre-2016" in low or "pre 2016" in low:
            return None, "pre_2016", "Pre-2016"
        m = _YEAR_RE.search(s)
        if m:
            y = int(m.group(1))
            if 1990 <= y <= 2035:
                return y, _cohort_for_year(y), str(y)
    return None, None, None


def parse_excel_duration_hours(val: Any) -> float | None:
    """Parse Scottish Water esriFieldTypeDate duration (1899-12-30 epoch ms), HH:MM:SS, or float hours."""
    if val is None or val == "":
        return None
    if isinstance(val, (int, float)):
        num = float(val)
        if num < 0:
            hrs = (num - EXCEL_EPOCH_MS) / 3_600_000.0
            return round(hrs, 2) if hrs >= 0.0 else None
        if num < 100_000.0:
            return round(num, 2)
        return None
    s = str(val).strip()
    if not s or s.lower() in SENTINEL_NULLS:
        return None
    if ":" in s:
        parts = s.split(":")
        if len(parts) == 3:
            try:
                h, m, sec = float(parts[0]), float(parts[1]), float(parts[2])
                return round(h + m / 60.0 + sec / 3600.0, 2)
            except ValueError:
                return None
    return _clean_float(s)


def separate_shared_keys(
    records: list[tuple[EAAnnualReturn, Any]],
) -> list[EAAnnualReturn]:
    """Keep every source record by adding its row number to any key used twice in a year.

    ``records`` pairs each parsed return with its row number in the source. All records
    sharing a key are renamed, so none is taken to be the one a live monitor's ID names.
    """
    uses = Counter((rec.unique_id, rec.annual_return_year) for rec, _ in records)
    out: list[EAAnnualReturn] = []
    for rec, row in records:
        if uses[(rec.unique_id, rec.annual_return_year)] > 1:
            rec = rec.model_copy(update={"unique_id": f"{rec.unique_id}#{row}"})
        out.append(rec)
    return out


@dataclass
class EASyncStats:
    rows_fetched: int
    rows_stored: int
    assets_matched: int
    coastal_assets_identified: int


def parse_ea_return_record(attrs: dict[str, Any]) -> EAAnnualReturn | None:
    """Parse a single EA EDM Annual Return attribute dict into EAAnnualReturn.

    The 2021 and 2022 returns carry no overflow ID. They are keyed on the source record, not
    the permit: several overflows can share a permit and would overwrite one another. Such a
    key names one record in one year, so use ``permit_ref`` to follow an overflow over time.
    """
    year = _clean_int(attrs.get("annual_return_year"))
    company = _clean_str(attrs.get("water_company_name"))
    obj_id = attrs.get("OBJECTID")
    global_id = _clean_str(attrs.get("GlobalID"))
    uid = (
        _clean_str(attrs.get("unique_id"))
        or _clean_str(attrs.get("old_unique_id_pre_2024"))
        or (f"ea_{year}_{global_id}" if year is not None and global_id else None)
        or (f"ea_{year}_{obj_id}" if year is not None and obj_id is not None else None)
    )
    if not uid or year is None or not company:
        return None

    reason_raw = _clean_str(
        attrs.get("edm_operation_reporting_percent_primary_reason_less_than_90_perc")
    )
    reason_code = normalize_edm_fault_reason(reason_raw)
    action_raw = _clean_str(attrs.get("edm_operation_action_taken_planned_status_timeframe"))
    comm_year, comm_cohort, comm_label = parse_edm_commission(
        attrs.get("data_start_calendar_year"),
        attrs.get("initial_edm_commission_date"),
    )

    return EAAnnualReturn(
        unique_id=uid,
        annual_return_year=year,
        water_company_name=company,
        site_name_ea=_clean_str(attrs.get("site_name_ea_condat")),
        site_name_wasc=_clean_str(attrs.get("site_name_wasc_op_name")),
        permit_ref=_clean_str(attrs.get("permit_reference_ea_condat")),
        asset_type=_clean_str(attrs.get("storm_discharge_asset_type")),
        bathing_water=_clean_str(attrs.get("bathing_water")),
        shellfish_water=_clean_str(attrs.get("shellfish_water")),
        wfd_waterbody_id=_clean_str(attrs.get("wfd_waterbody_id")),
        wfd_waterbody_name=_clean_str(attrs.get("wfd_waterbody_name")),
        constituency=_clean_str(attrs.get("westcont_area_name_calculated")),
        local_authority=_clean_str(attrs.get("localauthority_area_name_calculated")),
        counted_spills_12_24hr=_clean_int(attrs.get("counted_spills_12_24hr_calculated")),
        total_duration_hrs=_clean_float(attrs.get("total_spill_duration_hrs_calculated")),
        edm_operation_pct=_clean_float(attrs.get("edm_operation_percent_calculated")),
        longterm_avg_spills=_clean_float(attrs.get("longterm_average_spill_count_calculated")),
        ngr_easting=_clean_float(attrs.get("ngr_easting")),
        ngr_northing=_clean_float(attrs.get("ngr_northing")),
        edm_operation_reason=reason_code,
        edm_operation_reason_raw=reason_raw,
        edm_operation_action=action_raw,
        edm_commission_year=comm_year,
        edm_commission_cohort=comm_cohort,
        edm_commission_label=comm_label,
        source_dataset=SOURCE_EA,
    )


def parse_wales_rt_record(attrs: dict[str, Any], year: int) -> EAAnnualReturn | None:
    """Parse a Rivers Trust Wales EDM Annual Return attribute dict into EAAnnualReturn."""
    company = _clean_str(attrs.get("waterCompanyName"))
    if not company:
        return None

    # The company's number names a works, which can hold several permitted overflows.
    wasc_perm = _clean_str(attrs.get("permitReferenceWaSC"))
    ea_perm = _clean_str(attrs.get("permitReferenceEA"))
    obj_id = attrs.get("OBJECTID") or attrs.get("ObjectId")
    uid = (
        _clean_str(attrs.get("UID"))
        or (f"DCWW_{wasc_perm}_{ea_perm}" if wasc_perm and ea_perm else None)
        or (f"DCWW_{wasc_perm}" if wasc_perm else None)
        or ea_perm
        or (f"rt_wales_{year}_{obj_id}" if obj_id is not None else None)
    )
    if not uid:
        return None

    reason_raw = _clean_str(attrs.get("edmOperationReason"))
    reason_code = normalize_edm_fault_reason(reason_raw)
    action_raw = _clean_str(attrs.get("edmOperationAction"))
    comm_year, comm_cohort, comm_label = parse_edm_commission(attrs.get("edmCommissionYear"))

    return EAAnnualReturn(
        unique_id=uid,
        annual_return_year=year,
        water_company_name=company,
        site_name_ea=_clean_str(attrs.get("siteNameEA")),
        site_name_wasc=_clean_str(attrs.get("siteNameWASC")),
        permit_ref=ea_perm,
        asset_type=_clean_str(attrs.get("assetType")),
        bathing_water=_clean_str(attrs.get("bathingWater")),
        shellfish_water=_clean_str(attrs.get("shellfishWater")),
        wfd_waterbody_id=_clean_str(attrs.get("wfdWaterbodyID")),
        wfd_waterbody_name=_clean_str(attrs.get("wfdWaterbodyName")),
        constituency=_clean_str(attrs.get("constituencyWestminster")),
        local_authority=_clean_str(attrs.get("localAuthority")),
        counted_spills_12_24hr=_clean_int(attrs.get("countedSpills")),
        total_duration_hrs=_clean_float(attrs.get("totalDurationAllSpillsHrs")),
        edm_operation_pct=_clean_float(attrs.get("edmOperationPercent")),
        longterm_avg_spills=_clean_float(attrs.get("longTermAverageSpillCount")),
        ngr_easting=_clean_float(attrs.get("Eastings")),
        ngr_northing=_clean_float(attrs.get("Northings")),
        edm_operation_reason=reason_code,
        edm_operation_reason_raw=reason_raw,
        edm_operation_action=action_raw,
        edm_commission_year=comm_year,
        edm_commission_cohort=comm_cohort,
        edm_commission_label=comm_label,
        source_dataset=SOURCE_WALES,
    )


def parse_scotland_official_record(
    attrs: dict[str, Any], target_years: set[int]
) -> list[EAAnnualReturn]:
    """Unpivot an official Scottish Water Overflow Events feature into per-year EAAnnualReturns.

    ``Overflow_Events_*`` counts events. Some exceed the number of days in the year, which the
    12/24 h method cannot give, so they are never stored as 12/24 h counts. ``Data_Days_*``
    is days with data, which is not the operability English and Welsh returns report.
    """
    uid = _clean_str(attrs.get("Asset_ID"))
    if not uid:
        return []
    permit_ref = _clean_str(attrs.get("Permit_Number"))
    site_name = _clean_str(attrs.get("Asset_Name"))
    asset_type = _clean_str(attrs.get("Type_of_Overflow_CSO_SSSO_EO"))
    local_auth = _clean_str(attrs.get("Local_Authority_Area"))
    water_name = _clean_str(attrs.get("Discharge_Receiving_Water"))
    easting = _clean_float(attrs.get("X_Co_ordinate"))
    northing = _clean_float(attrs.get("Y_Co_ordinate"))

    out: list[EAAnnualReturn] = []
    for y in range(2021, 2026):
        if y not in target_years:
            continue
        events = _clean_int(attrs.get(f"Overflow_Events_{y}"))
        dur_hrs = parse_excel_duration_hours(attrs.get(f"Duration_{y}__h_mm_ss_"))
        days = _clean_int(attrs.get(f"Data_Days_{y}")) if y >= 2022 else None
        if events is None and dur_hrs is None and (days is None or days <= 0):
            continue
        out.append(
            EAAnnualReturn(
                unique_id=uid,
                annual_return_year=y,
                water_company_name="Scottish Water",
                site_name_wasc=site_name,
                permit_ref=permit_ref,
                asset_type=asset_type,
                wfd_waterbody_name=water_name,
                local_authority=local_auth,
                overflow_events=events,
                total_duration_hrs=dur_hrs,
                data_days=days,
                ngr_easting=easting,
                ngr_northing=northing,
                source_dataset=SOURCE_SCOTLAND,
            )
        )
    return out


def parse_scotland_rt_record(
    attrs: dict[str, Any],
    target_years: set[int],
    permit_by_uid: dict[str, str],
) -> list[EAAnnualReturn]:
    """Unpivot a Rivers Trust SW_EDM_2023_2025 feature, preserving official SEPA CAR permits."""
    uid = _clean_str(attrs.get("uid"))
    if not uid:
        return []
    permit_ref = permit_by_uid.get(uid)
    site_name = _clean_str(attrs.get("assetName"))
    asset_type = _clean_str(attrs.get("assetType"))
    water_name = _clean_str(attrs.get("recievingWaterName"))
    local_auth = _clean_str(attrs.get("localAuthority"))
    constituency = _clean_str(attrs.get("constituencyWestminster"))
    easting = _clean_float(attrs.get("Eastings"))
    northing = _clean_float(attrs.get("Northings"))

    out: list[EAAnnualReturn] = []
    for y in (2023, 2024, 2025):
        if y not in target_years:
            continue
        # Named "counted spills" by the Rivers Trust, but the same event counts as above.
        events = _clean_int(attrs.get(f"countedSpills{y}"))
        dur_hrs = _clean_float(attrs.get(f"totalDurationAllSpillsHrs{y}"))
        days = _clean_int(attrs.get(f"noOfDaysData{y}"))
        if events is None and dur_hrs is None:
            continue
        out.append(
            EAAnnualReturn(
                unique_id=uid,
                annual_return_year=y,
                water_company_name="Scottish Water",
                site_name_wasc=site_name,
                permit_ref=permit_ref,
                asset_type=asset_type,
                wfd_waterbody_name=water_name,
                constituency=constituency,
                local_authority=local_auth,
                overflow_events=events,
                total_duration_hrs=round(dur_hrs, 2) if dur_hrs is not None else None,
                data_days=days,
                ngr_easting=easting,
                ngr_northing=northing,
                source_dataset=SOURCE_SCOTLAND,
            )
        )
    return out


def apply_ea_crosswalk(store: LakehouseStore) -> tuple[int, int]:
    """2-pass UK-wide cross-walk: Pass 1 on unique_id (England/Scotland), Pass 2 on permit_ref (Wales)."""
    hw_fault_sql = ", ".join(f"'{c}'" for c in HARDWARE_FAULT_CODES)

    # Start clean: pass 2 only fills monitors with no match, so an earlier run's figures would stay.
    store.conn.execute(
        """
        UPDATE assets SET
            ea_latest_year = NULL, ea_latest_spills = NULL, ea_latest_hours = NULL,
            ea_latest_edm_pct = NULL, ea_latest_events = NULL, ea_latest_data_days = NULL,
            ea_latest_edm_reason = NULL, ea_latest_edm_reason_raw = NULL, ea_fault_years = 0
        WHERE asset_uid NOT LIKE 'southern_water_legacy:%'
        """
    )

    # Pass 1: exact unique_id match (England EA + Scottish Water)
    store.conn.execute(
        f"""
        WITH latest_ea AS (
            SELECT
                *,
                ROW_NUMBER() OVER (PARTITION BY unique_id ORDER BY annual_return_year DESC) AS rn
            FROM ea_annual_returns
        ),
        best_vintage AS (
            SELECT
                unique_id,
                edm_commission_year,
                edm_commission_cohort,
                edm_commission_label,
                ROW_NUMBER() OVER (PARTITION BY unique_id ORDER BY annual_return_year DESC) AS rn
            FROM ea_annual_returns
            WHERE edm_commission_cohort IS NOT NULL
        ),
        best_bathing AS (
            SELECT
                unique_id,
                bathing_water,
                ROW_NUMBER() OVER (PARTITION BY unique_id ORDER BY annual_return_year DESC) AS rn
            FROM ea_annual_returns
            WHERE bathing_water IS NOT NULL AND TRIM(bathing_water) <> ''
        ),
        best_shellfish AS (
            SELECT
                unique_id,
                shellfish_water,
                ROW_NUMBER() OVER (PARTITION BY unique_id ORDER BY annual_return_year DESC) AS rn
            FROM ea_annual_returns
            WHERE shellfish_water IS NOT NULL AND TRIM(shellfish_water) <> ''
        ),
        fault_counts AS (
            SELECT
                unique_id,
                COUNT(DISTINCT annual_return_year) AS fault_years
            FROM ea_annual_returns
            WHERE edm_operation_reason IN ({hw_fault_sql})
            GROUP BY unique_id
        )
        UPDATE assets AS a
        SET
            site_name = COALESCE(r.site_name_ea, r.site_name_wasc, a.site_name),
            ea_permit_id = COALESCE(a.ea_permit_id, r.permit_ref),
            asset_type = COALESCE(r.asset_type, a.asset_type),
            constituency = COALESCE(r.constituency, a.constituency),
            local_authority = COALESCE(r.local_authority, a.local_authority),
            bathing_water_name = COALESCE(r.bathing_water, bb.bathing_water, a.bathing_water_name),
            shellfish_water_name = COALESCE(r.shellfish_water, bs.shellfish_water, a.shellfish_water_name),
            water_type = CASE
                WHEN COALESCE(r.bathing_water, bb.bathing_water, a.bathing_water_name) IS NOT NULL
                  OR COALESCE(r.shellfish_water, bs.shellfish_water, a.shellfish_water_name) IS NOT NULL
                THEN 'coastal'
                ELSE a.water_type
            END,
            ea_latest_year = r.annual_return_year,
            ea_latest_spills = r.counted_spills_12_24hr,
            ea_latest_hours = r.total_duration_hrs,
            ea_latest_edm_pct = r.edm_operation_pct,
            ea_latest_events = r.overflow_events,
            ea_latest_data_days = r.data_days,
            wfd_waterbody_id = COALESCE(r.wfd_waterbody_id, a.wfd_waterbody_id),
            wfd_waterbody_name = COALESCE(r.wfd_waterbody_name, a.wfd_waterbody_name),
            ea_latest_edm_reason = r.edm_operation_reason,
            ea_latest_edm_reason_raw = r.edm_operation_reason_raw,
            ea_fault_years = COALESCE(fc.fault_years, 0),
            edm_commission_year = COALESCE(r.edm_commission_year, bv.edm_commission_year, a.edm_commission_year),
            edm_commission_cohort = COALESCE(r.edm_commission_cohort, bv.edm_commission_cohort, a.edm_commission_cohort),
            edm_commission_label = COALESCE(r.edm_commission_label, bv.edm_commission_label, a.edm_commission_label)
        FROM latest_ea AS r
        LEFT JOIN best_vintage AS bv ON bv.unique_id = r.unique_id AND bv.rn = 1
        LEFT JOIN best_bathing AS bb ON bb.unique_id = r.unique_id AND bb.rn = 1
        LEFT JOIN best_shellfish AS bs ON bs.unique_id = r.unique_id AND bs.rn = 1
        LEFT JOIN fault_counts AS fc ON fc.unique_id = r.unique_id
        WHERE r.rn = 1
          AND a.source_asset_id = r.unique_id
          AND a.asset_uid NOT LIKE 'southern_water_legacy:%'
        """
    )

    # Pass 2: permit_ref match with OSGB nearest-neighbour tie-break (Wales & any remaining unmatched)
    store.conn.execute(
        f"""
        WITH latest_by_uid AS (
            SELECT
                *,
                ROW_NUMBER() OVER (PARTITION BY unique_id ORDER BY annual_return_year DESC) AS rn
            FROM ea_annual_returns
            -- "TBC", "Unpermitted" and similar are not permits
            WHERE regexp_matches(permit_ref, '[0-9]')
        ),
        best_vintage AS (
            SELECT
                unique_id,
                edm_commission_year,
                edm_commission_cohort,
                edm_commission_label,
                ROW_NUMBER() OVER (PARTITION BY unique_id ORDER BY annual_return_year DESC) AS rn
            FROM ea_annual_returns
            WHERE edm_commission_cohort IS NOT NULL
        ),
        best_bathing AS (
            SELECT
                unique_id,
                bathing_water,
                ROW_NUMBER() OVER (PARTITION BY unique_id ORDER BY annual_return_year DESC) AS rn
            FROM ea_annual_returns
            WHERE bathing_water IS NOT NULL AND TRIM(bathing_water) <> ''
        ),
        best_shellfish AS (
            SELECT
                unique_id,
                shellfish_water,
                ROW_NUMBER() OVER (PARTITION BY unique_id ORDER BY annual_return_year DESC) AS rn
            FROM ea_annual_returns
            WHERE shellfish_water IS NOT NULL AND TRIM(shellfish_water) <> ''
        ),
        fault_counts AS (
            SELECT
                unique_id,
                COUNT(DISTINCT annual_return_year) AS fault_years
            FROM ea_annual_returns
            WHERE edm_operation_reason IN ({hw_fault_sql})
            GROUP BY unique_id
        ),
        permit_matches AS (
            SELECT
                a.asset_uid,
                r.site_name_ea,
                r.site_name_wasc,
                r.asset_type,
                r.constituency,
                r.local_authority,
                COALESCE(r.bathing_water, bb.bathing_water) AS bathing_water,
                COALESCE(r.shellfish_water, bs.shellfish_water) AS shellfish_water,
                r.wfd_waterbody_id,
                r.wfd_waterbody_name,
                r.annual_return_year,
                r.counted_spills_12_24hr,
                r.total_duration_hrs,
                r.edm_operation_pct,
                r.overflow_events,
                r.data_days,
                r.edm_operation_reason,
                r.edm_operation_reason_raw,
                COALESCE(fc.fault_years, 0) AS fault_years,
                COALESCE(r.edm_commission_year, bv.edm_commission_year) AS comm_year,
                COALESCE(r.edm_commission_cohort, bv.edm_commission_cohort) AS comm_cohort,
                COALESCE(r.edm_commission_label, bv.edm_commission_label) AS comm_label,
                ROW_NUMBER() OVER (
                    PARTITION BY a.asset_uid
                    -- Nearest record; among those within the same 100 m, the latest year, because
                    -- a record keyed on its source row is the "latest" of its key in any year.
                    ORDER BY
                        FLOOR(COALESCE(SQRT(
                            POW(a.osgb_easting - r.ngr_easting, 2)
                            + POW(a.osgb_northing - r.ngr_northing, 2)
                        ), 1e9) / 100.0) ASC,
                        r.annual_return_year DESC,
                        COALESCE(
                            POW(a.osgb_easting - r.ngr_easting, 2)
                            + POW(a.osgb_northing - r.ngr_northing, 2),
                            1e18
                        ) ASC,
                        COALESCE(r.total_duration_hrs, -1.0) DESC
                ) AS match_rn
            FROM assets a
            JOIN latest_by_uid r ON r.rn = 1 AND a.ea_permit_id = r.permit_ref
            LEFT JOIN best_vintage AS bv ON bv.unique_id = r.unique_id AND bv.rn = 1
            LEFT JOIN best_bathing AS bb ON bb.unique_id = r.unique_id AND bb.rn = 1
            LEFT JOIN best_shellfish AS bs ON bs.unique_id = r.unique_id AND bs.rn = 1
            LEFT JOIN fault_counts AS fc ON fc.unique_id = r.unique_id
            WHERE a.ea_latest_year IS NULL
              AND a.ea_permit_id IS NOT NULL
              AND a.asset_uid NOT LIKE 'southern_water_legacy:%'
        )
        UPDATE assets AS a
        SET
            site_name = COALESCE(a.site_name, m.site_name_ea, m.site_name_wasc),
            asset_type = COALESCE(m.asset_type, a.asset_type),
            constituency = COALESCE(m.constituency, a.constituency),
            local_authority = COALESCE(m.local_authority, a.local_authority),
            bathing_water_name = COALESCE(m.bathing_water, a.bathing_water_name),
            shellfish_water_name = COALESCE(m.shellfish_water, a.shellfish_water_name),
            water_type = CASE
                WHEN COALESCE(m.bathing_water, a.bathing_water_name) IS NOT NULL
                  OR COALESCE(m.shellfish_water, a.shellfish_water_name) IS NOT NULL
                THEN 'coastal'
                ELSE a.water_type
            END,
            ea_latest_year = m.annual_return_year,
            ea_latest_spills = m.counted_spills_12_24hr,
            ea_latest_hours = m.total_duration_hrs,
            ea_latest_edm_pct = m.edm_operation_pct,
            ea_latest_events = m.overflow_events,
            ea_latest_data_days = m.data_days,
            wfd_waterbody_id = COALESCE(m.wfd_waterbody_id, a.wfd_waterbody_id),
            wfd_waterbody_name = COALESCE(m.wfd_waterbody_name, a.wfd_waterbody_name),
            ea_latest_edm_reason = m.edm_operation_reason,
            ea_latest_edm_reason_raw = m.edm_operation_reason_raw,
            ea_fault_years = m.fault_years,
            edm_commission_year = COALESCE(m.comm_year, a.edm_commission_year),
            edm_commission_cohort = COALESCE(m.comm_cohort, a.edm_commission_cohort),
            edm_commission_label = COALESCE(m.comm_label, a.edm_commission_label)
        FROM permit_matches AS m
        WHERE m.match_rn = 1
          AND a.asset_uid = m.asset_uid
        """
    )

    matched = int(
        store.conn.sql(
            "SELECT COUNT(*) FROM assets WHERE ea_latest_year IS NOT NULL"
        ).limit(1).fetchall()[0][0]
    )
    coastal = int(
        store.conn.sql(
            "SELECT COUNT(*) FROM assets WHERE bathing_water_name IS NOT NULL OR shellfish_water_name IS NOT NULL"
        ).limit(1).fetchall()[0][0]
    )
    return matched, coastal


async def _fetch_arcgis_records(
    client: httpx.AsyncClient,
    url: str,
    where: str,
    out_fields: str = "*",
    page_size: int = 2000,
) -> list[dict[str, Any]]:
    """Paginate through an ArcGIS FeatureServer query endpoint safely."""
    attrs_list: list[dict[str, Any]] = []
    offset = 0
    for _ in range(100):
        params = {
            "where": where,
            "outFields": out_fields,
            "returnGeometry": "false",
            "f": "json",
            "resultRecordCount": page_size,
            "resultOffset": offset,
        }
        payload = await request_json_with_retry(client, url, params=params)
        if "error" in payload:
            raise RuntimeError(f"ArcGIS error ({url}): {payload['error']}")
        features = payload.get("features") or []
        if not features:
            break
        attrs_list.extend((feat.get("attributes") or {}) for feat in features)
        offset += len(features)
        if not payload.get("exceededTransferLimit"):
            break
    return attrs_list


async def _fetch_ea_year(
    client: httpx.AsyncClient,
    sem: asyncio.Semaphore,
    year_str: str,
    page_size: int,
) -> tuple[int, list[EAAnnualReturn]]:
    async with sem:
        raw_attrs = await _fetch_arcgis_records(
            client,
            EA_ANNUAL_RETURNS_URL,
            where=f"annual_return_year='{year_str}'",
            out_fields=EA_OUT_FIELDS,
            page_size=page_size,
        )
    parsed = [
        (rec, attrs.get("OBJECTID"))
        for attrs in raw_attrs
        if (rec := parse_ea_return_record(attrs)) is not None
    ]
    return len(raw_attrs), separate_shared_keys(parsed)


async def _fetch_wales_years(
    client: httpx.AsyncClient,
    target_years: set[int],
    page_size: int,
) -> tuple[int, list[EAAnnualReturn]]:
    rows_fetched = 0
    parsed: list[EAAnnualReturn] = []
    where = "sourceDB IN ('DCWW','DCWW_UP','HD','HD_UP')"
    for y in sorted(target_years):
        url = WALES_RT_URLS.get(y)
        if not url:
            continue
        raw_attrs = await _fetch_arcgis_records(
            client, url, where=where, out_fields="*", page_size=page_size
        )
        rows_fetched += len(raw_attrs)
        parsed.extend(
            separate_shared_keys(
                [
                    (rec, attrs.get("OBJECTID") or attrs.get("ObjectId"))
                    for attrs in raw_attrs
                    if (rec := parse_wales_rt_record(attrs, y)) is not None
                ]
            )
        )
    return rows_fetched, parsed


async def _fetch_scotland_years(
    client: httpx.AsyncClient,
    target_years: set[int],
    page_size: int,
) -> tuple[int, list[EAAnnualReturn]]:
    rows_fetched = 0
    merged: dict[tuple[str, int], EAAnnualReturn] = {}
    permit_by_uid: dict[str, str] = {}

    # 1. Official Scottish Water (2021-2025, 475 SEPA-reported sites + CAR permits)
    official_attrs = await _fetch_arcgis_records(
        client, SCOTLAND_OFFICIAL_URL, where="1=1", out_fields="*", page_size=page_size
    )
    rows_fetched += len(official_attrs)
    official: list[tuple[EAAnnualReturn, Any]] = []
    for attrs in official_attrs:
        uid = _clean_str(attrs.get("Asset_ID"))
        perm = _clean_str(attrs.get("Permit_Number"))
        if uid and perm:
            permit_by_uid[uid] = perm
        official.extend(
            (rec, attrs.get("OBJECTID"))
            for rec in parse_scotland_official_record(attrs, target_years)
        )
    for rec in separate_shared_keys(official):
        merged[(rec.unique_id, rec.annual_return_year)] = rec

    # 2. Rivers Trust SW_EDM_2023_2025 (1,556 sites + Westminster constituencies)
    if target_years & {2023, 2024, 2025}:
        rt_attrs = await _fetch_arcgis_records(
            client, SCOTLAND_RT_URL, where="1=1", out_fields="*", page_size=page_size
        )
        rows_fetched += len(rt_attrs)
        for attrs in rt_attrs:
            for rec in parse_scotland_rt_record(attrs, target_years, permit_by_uid):
                key = (rec.unique_id, rec.annual_return_year)
                prev = merged.get(key)
                if prev is not None and prev.permit_ref and not rec.permit_ref:
                    rec.permit_ref = prev.permit_ref
                merged[key] = rec

    return rows_fetched, list(merged.values())


async def sync_ea_annual_returns(
    store: LakehouseStore,
    year: str = "2025",
    page_size: int = 2000,
    include_wales_scotland: bool = True,
) -> EASyncStats:
    """Fetch UK Annual Returns (England EA + Wales NRW/RT + Scotland SW/RT) and cross-walk assets."""
    years = ["2021", "2022", "2023", "2024", "2025"] if year.lower() == "all" else [year]
    target_years = {int(y) for y in years if y.isdigit()}
    rows_fetched = 0
    parsed: list[EAAnnualReturn] = []
    sem = asyncio.Semaphore(5)

    headers = {"User-Agent": "csodata-observatory/2.0 (+https://github.com/csodata)"}
    async with httpx.AsyncClient(timeout=60.0, headers=headers, follow_redirects=True) as client:
        results = await asyncio.gather(
            *[_fetch_ea_year(client, sem, y, page_size) for y in years]
        )
        for rf, recs in results:
            rows_fetched += rf
            parsed.extend(recs)

        if include_wales_scotland and target_years:
            for label, coro in (
                ("Wales", _fetch_wales_years(client, target_years, page_size)),
                ("Scotland", _fetch_scotland_years(client, target_years, page_size)),
            ):
                try:
                    rf, recs = await coro
                    rows_fetched += rf
                    parsed.extend(recs)
                except Exception as exc:  # noqa: BLE001
                    print(f"[warn] {label} annual returns sync skipped: {exc}", file=sys.stderr)

    rows_stored = store.replace_ea_annual_returns(parsed)
    matched, coastal = apply_ea_crosswalk(store)
    return EASyncStats(
        rows_fetched=rows_fetched,
        rows_stored=rows_stored,
        assets_matched=matched,
        coastal_assets_identified=coastal,
    )
