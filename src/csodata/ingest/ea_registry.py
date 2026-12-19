"""Environment Agency EDM Annual Returns ingestion and Stream/WaSC asset cross-walk."""

from __future__ import annotations

import asyncio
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

EA_OUT_FIELDS = ",".join(
    [
        "unique_id",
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
    ]
)

SENTINEL_NULLS = {"", "no", "not applicable", "#n/a", "not in consents database", "none", "null"}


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


@dataclass
class EASyncStats:
    rows_fetched: int
    rows_stored: int
    assets_matched: int
    coastal_assets_identified: int


def parse_ea_return_record(attrs: dict[str, Any]) -> EAAnnualReturn | None:
    """Parse a single EA EDM Annual Return attribute dict into EAAnnualReturn."""
    uid = _clean_str(attrs.get("unique_id"))
    year = _clean_int(attrs.get("annual_return_year"))
    company = _clean_str(attrs.get("water_company_name"))
    if not uid or year is None or not company:
        return None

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
    )


def apply_ea_crosswalk(store: LakehouseStore) -> tuple[int, int]:
    """Cross-walk live assets with latest EA Annual Return metadata in DuckDB."""
    store.conn.execute(
        """
        WITH latest_ea AS (
            SELECT
                *,
                ROW_NUMBER() OVER (PARTITION BY unique_id ORDER BY annual_return_year DESC) AS rn
            FROM ea_annual_returns
        )
        UPDATE assets AS a
        SET
            site_name = COALESCE(r.site_name_ea, r.site_name_wasc, a.site_name),
            ea_permit_id = COALESCE(a.ea_permit_id, r.permit_ref),
            asset_type = COALESCE(r.asset_type, a.asset_type),
            constituency = r.constituency,
            local_authority = r.local_authority,
            bathing_water_name = r.bathing_water,
            shellfish_water_name = r.shellfish_water,
            water_type = CASE
                WHEN r.bathing_water IS NOT NULL OR r.shellfish_water IS NOT NULL THEN 'coastal'
                ELSE a.water_type
            END,
            ea_latest_year = r.annual_return_year,
            ea_latest_spills = r.counted_spills_12_24hr,
            ea_latest_hours = r.total_duration_hrs,
            ea_latest_edm_pct = r.edm_operation_pct
        FROM latest_ea AS r
        WHERE r.rn = 1
          AND a.source_asset_id = r.unique_id
          AND a.asset_uid NOT LIKE 'southern_water_legacy:%'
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


async def _fetch_ea_year(
    client: httpx.AsyncClient,
    sem: asyncio.Semaphore,
    year_str: str,
    page_size: int,
) -> tuple[int, list[EAAnnualReturn]]:
    where = f"annual_return_year='{year_str}'"
    rows_fetched = 0
    parsed: list[EAAnnualReturn] = []
    async with sem:
        offset = 0
        for _ in range(100):
            params = {
                "where": where,
                "outFields": EA_OUT_FIELDS,
                "returnGeometry": "false",
                "f": "json",
                "resultRecordCount": page_size,
                "resultOffset": offset,
            }
            payload = await request_json_with_retry(client, EA_ANNUAL_RETURNS_URL, params=params)
            if "error" in payload:
                raise RuntimeError(f"EA ArcGIS error ({year_str}): {payload['error']}")
            features = payload.get("features") or []
            if not features:
                break
            rows_fetched += len(features)
            for feat in features:
                rec = parse_ea_return_record(feat.get("attributes") or {})
                if rec is not None:
                    parsed.append(rec)
            offset += len(features)
            if not payload.get("exceededTransferLimit") and len(features) < page_size:
                break
    return rows_fetched, parsed


async def sync_ea_annual_returns(
    store: LakehouseStore,
    year: str = "2025",
    page_size: int = 2000,
) -> EASyncStats:
    """Fetch EA EDM Annual Returns from ArcGIS FeatureServer and cross-walk assets."""
    import asyncio

    years = ["2021", "2022", "2023", "2024", "2025"] if year.lower() == "all" else [year]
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

    rows_stored = store.upsert_ea_annual_returns(parsed)
    matched, coastal = apply_ea_crosswalk(store)
    return EASyncStats(
        rows_fetched=rows_fetched,
        rows_stored=rows_stored,
        assets_matched=matched,
        coastal_assets_identified=coastal,
    )
