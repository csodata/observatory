"""Static web bundle exporter for MapLibre GL + client-side observatory UI."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from csodata.analytics.audit import compute_offline_and_potential_pollution
from csodata.export.constituency_names import (
    ConstituencyResolver,
    display_constituency_name,
    senedd_2026_for,
)
from csodata.export.data_checks import build_data_checks
from csodata.export.entity_index import build_entity_index
from csodata.export.forensic_bundles import (
    build_duration_ecdf_latest,
    build_monitor_activity,
    build_notable_events,
    build_rainfall_timeline,
    export_outfall_history_shards,
)
from csodata.export.river_hours import RIVER_HOURS_FILE, build_river_hours
from csodata.export.river_paths import RIVER_PATHS_FILE, build_river_paths
from csodata.export.static_map import render_static_live_maps
from csodata.export.timestamp_revisions import (
    build_timestamp_revisions,
    revisions_by_monitor,
    write_timestamp_revisions,
)
from csodata.ingest.bathing_waters import OfficialWaters
from csodata.ingest.ea_registry import HARDWARE_FAULT_CODES
from csodata.ingest.legacy_beachbuoy import generate_legacy_reaudit_report
from csodata.ingest.protected_waters import build_protected_waters_geojson
from csodata.ingest.source_copy import read_source_copy
from csodata.schema import ensure_utc
from csodata.storage import LakehouseStore

# 12/24 h counts (England and Wales) and event counts (Scotland) are different measures. Each
# total comes with the monitors in returns that use it, and is NULL, not 0, where there are none.
COUNT_TOTALS_SQL = """SUM(counted_spills_12_24hr) AS total_spills,
            COUNT(*) FILTER (WHERE source_dataset IS DISTINCT FROM 'scottish_water') AS spill_assets,
            SUM(overflow_events) AS total_events,
            COUNT(*) FILTER (WHERE source_dataset = 'scottish_water') AS event_assets,"""

UK_ANNUAL_RAINFALL_ASSET = Path(__file__).parent / "assets" / "uk_annual_rainfall.json"


def _iso_or_none(dt: Any) -> str | None:
    if dt is None:
        return None
    if isinstance(dt, datetime):
        return dt.astimezone(UTC).isoformat()
    return str(dt)


def load_uk_annual_rainfall(root_dir: Path) -> list[dict[str, Any]]:
    """Met Office UK rainfall by year: the synced copy if there is one, else the packaged one.

    ``sync-protected-waters`` fetches the synced copy.
    """
    synced = root_dir / "cache" / "met_office_uk_rainfall.json"
    return read_source_copy(synced).rows or read_source_copy(UK_ANNUAL_RAINFALL_ASSET).rows


def build_ea_trends(store: LakehouseStore) -> dict[str, Any]:
    """Aggregate 5-year EA Annual Returns (2021-2025) and 2025 top constituencies/outfalls."""
    by_year = store.query_df(
        f"""
        SELECT
            annual_return_year AS year,
            COUNT(*) AS assets,
            {COUNT_TOTALS_SQL}
            ROUND(COALESCE(SUM(total_duration_hrs), 0.0), 1) AS total_hours,
            ROUND(AVG(edm_operation_pct), 1) AS mean_edm_pct,
            ROUND(AVG(data_days), 0) AS mean_data_days
        FROM ea_annual_returns
        GROUP BY annual_return_year
        ORDER BY annual_return_year
        """
    ).to_dicts()

    by_company_year = store.query_df(
        f"""
        SELECT
            water_company_name AS company,
            annual_return_year AS year,
            COUNT(*) AS assets,
            {COUNT_TOTALS_SQL}
            ROUND(COALESCE(SUM(total_duration_hrs), 0.0), 1) AS total_hours,
            ROUND(AVG(edm_operation_pct), 1) AS mean_edm_pct,
            ROUND(AVG(data_days), 0) AS mean_data_days
        FROM ea_annual_returns
        GROUP BY water_company_name, annual_return_year
        ORDER BY annual_return_year DESC, total_hours DESC
        """
    ).to_dicts()

    top_constituencies_2025 = store.query_df(
        f"""
        SELECT
            constituency,
            COUNT(*) AS assets,
            {COUNT_TOTALS_SQL}
            ROUND(COALESCE(SUM(total_duration_hrs), 0.0), 1) AS total_hours
        FROM ea_annual_returns
        WHERE annual_return_year = 2025
          AND constituency IS NOT NULL
        GROUP BY constituency
        ORDER BY total_hours DESC
        LIMIT 20
        """
    ).to_dicts()
    for row in top_constituencies_2025:
        row["constituency"] = display_constituency_name(row.get("constituency"))

    top_outfalls_2025 = store.query_df(
        """
        SELECT
            unique_id,
            permit_ref,
            COALESCE(site_name_ea, site_name_wasc, unique_id) AS site_name,
            water_company_name AS company,
            constituency,
            counted_spills_12_24hr AS spills,
            overflow_events AS events,
            ROUND(total_duration_hrs, 1) AS hours,
            bathing_water,
            shellfish_water
        FROM ea_annual_returns
        WHERE annual_return_year = 2025
          AND total_duration_hrs IS NOT NULL
        ORDER BY total_duration_hrs DESC
        LIMIT 20
        """
    ).to_dicts()

    outfalls_by_co_rows = store.query_df(
        """
        WITH ranked AS (
            SELECT
                unique_id,
                permit_ref,
                COALESCE(site_name_ea, site_name_wasc, unique_id) AS site_name,
                water_company_name AS company,
                constituency,
                counted_spills_12_24hr AS spills,
                overflow_events AS events,
                ROUND(total_duration_hrs, 1) AS hours,
                bathing_water,
                shellfish_water,
                ROW_NUMBER() OVER (
                    PARTITION BY water_company_name
                    ORDER BY total_duration_hrs DESC
                ) AS rn
            FROM ea_annual_returns
            WHERE annual_return_year = 2025
              AND water_company_name IS NOT NULL
              AND total_duration_hrs IS NOT NULL
        )
        SELECT
            unique_id,
            permit_ref,
            site_name,
            company,
            constituency,
            spills,
            events,
            hours,
            bathing_water,
            shellfish_water
        FROM ranked
        WHERE rn <= 10
        ORDER BY company, hours DESC
        """
    ).to_dicts()

    # Outfall rows carry the raw ONS constituency name; publish the display form.
    for row in [*top_outfalls_2025, *outfalls_by_co_rows]:
        if row.get("constituency"):
            row["constituency"] = display_constituency_name(row["constituency"])
    top_outfalls_by_company_2025: dict[str, list[dict[str, Any]]] = {}
    for row in outfalls_by_co_rows:
        top_outfalls_by_company_2025.setdefault(row["company"], []).append(row)

    constituencies_by_co_rows = store.query_df(
        f"""
        WITH agg AS (
            SELECT
                water_company_name AS company,
                constituency,
                COUNT(*) AS assets,
                {COUNT_TOTALS_SQL}
                ROUND(COALESCE(SUM(total_duration_hrs), 0.0), 1) AS total_hours
            FROM ea_annual_returns
            WHERE annual_return_year = 2025
              AND water_company_name IS NOT NULL
              AND constituency IS NOT NULL
            GROUP BY water_company_name, constituency
        ),
        ranked AS (
            SELECT
                company,
                constituency,
                assets,
                total_spills,
                spill_assets,
                total_events,
                event_assets,
                total_hours,
                ROW_NUMBER() OVER (
                    PARTITION BY company
                    ORDER BY total_hours DESC
                ) AS rn
            FROM agg
        )
        SELECT company, constituency, assets, total_spills, spill_assets, total_events, event_assets, total_hours
        FROM ranked
        WHERE rn <= 10
        ORDER BY company, total_hours DESC
        """
    ).to_dicts()

    for row in constituencies_by_co_rows:
        row["constituency"] = display_constituency_name(row.get("constituency"))
    top_constituencies_by_company_2025: dict[str, list[dict[str, Any]]] = {}
    for row in constituencies_by_co_rows:
        comp = row.pop("company")
        top_constituencies_by_company_2025.setdefault(comp, []).append(row)

    return {
        "by_year": by_year,
        "by_company_year": by_company_year,
        "top_constituencies_2025": top_constituencies_2025,
        "top_outfalls_2025": top_outfalls_2025,
        "top_constituencies_by_company_2025": top_constituencies_by_company_2025,
        "top_outfalls_by_company_2025": top_outfalls_by_company_2025,
        "uk_rainfall_by_year": load_uk_annual_rainfall(store.root_dir),
        "duration_ecdf_latest": build_duration_ecdf_latest(store),
    }


def _display_state(status_code: int, event_end: Any, observed_at: datetime) -> str:
    """Status shown for a monitor: as the feed gave it, with discharges in the last 48 h set apart."""
    if status_code == 1:
        return "discharging"
    if status_code == -1:
        return "offline"
    if isinstance(event_end, datetime) and ensure_utc(event_end) >= observed_at - timedelta(hours=48):
        return "recent_48h"
    return "not_discharging"


def _dataset_version(now_utc: datetime) -> str:
    """Build identifier cited with every figure: UTC build time plus code commit if known."""
    stamp = now_utc.strftime("%Y%m%dT%H%MZ")
    sha = os.environ.get("GITHUB_SHA", "")[:7]
    if not sha:
        try:
            sha = subprocess.run(
                ["git", "rev-parse", "--short", "HEAD"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            ).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            sha = ""
    return f"{stamp}-{sha}" if sha else stamp


def build_monitor_hardware_summary(store: LakehouseStore) -> dict[str, Any]:
    """Aggregate monitor fault reasons, commission vintage cohorts, and EIR sensor hardware."""
    hw_fault_sql = ", ".join(f"'{c}'" for c in HARDWARE_FAULT_CODES)
    base_where = "asset_uid NOT LIKE 'southern_water_legacy:%' AND lat IS NOT NULL AND lon IS NOT NULL"

    counts_row = store.query_df(
        f"""
        SELECT
            COUNT(*) AS total_live_assets,
            SUM(CASE WHEN edm_commission_cohort IS NOT NULL THEN 1 ELSE 0 END) AS matched_vintage_assets,
            SUM(CASE WHEN sensor_type IS NOT NULL THEN 1 ELSE 0 END) AS disclosed_sensor_assets,
            SUM(CASE WHEN ea_latest_edm_reason IS NOT NULL THEN 1 ELSE 0 END) AS faulted_latest_assets
        FROM assets
        WHERE {base_where}
        """
    ).to_dicts()[0]

    total_live = int(counts_row["total_live_assets"] or 0)
    matched_vintage = int(counts_row["matched_vintage_assets"] or 0)
    disclosed_sensors = int(counts_row["disclosed_sensor_assets"] or 0)
    faulted_latest = int(counts_row["faulted_latest_assets"] or 0)

    non_tel_all = int(
        store.conn.sql(
            """
            SELECT COUNT(*) -- records, not monitors: most IDs change between years
            FROM ea_annual_returns
            WHERE edm_operation_reason = 'non_telemetry_logger'
            """
        ).limit(1).fetchall()[0][0]
    )

    fault_reasons_latest = store.query_df(
        f"""
        SELECT
            ea_latest_edm_reason AS reason,
            COUNT(*) AS assets
        FROM assets
        WHERE {base_where}
          AND ea_latest_edm_reason IS NOT NULL
        GROUP BY ea_latest_edm_reason
        ORDER BY assets DESC
        """
    ).to_dicts()
    for row in fault_reasons_latest:
        row["assets"] = int(row["assets"])
        row["pct_of_faulted"] = (
            round(row["assets"] / faulted_latest * 100.0, 1) if faulted_latest else 0.0
        )

    by_co_rows = store.query_df(
        f"""
        SELECT
            company,
            ea_latest_edm_reason AS reason,
            COUNT(*) AS assets
        FROM assets
        WHERE {base_where}
          AND ea_latest_edm_reason IS NOT NULL
        GROUP BY company, ea_latest_edm_reason
        ORDER BY company, assets DESC
        """
    ).to_dicts()
    fault_reasons_by_company: dict[str, dict[str, int]] = {}
    for row in by_co_rows:
        fault_reasons_by_company.setdefault(row["company"], {})[row["reason"]] = int(row["assets"])

    fault_reasons_all_years = store.query_df(
        """
        SELECT
            edm_operation_reason AS reason,
            COUNT(*) AS return_rows
        FROM ea_annual_returns
        WHERE edm_operation_reason IS NOT NULL
        GROUP BY edm_operation_reason
        ORDER BY return_rows DESC
        """
    ).to_dicts()
    for row in fault_reasons_all_years:
        row["return_rows"] = int(row["return_rows"])

    cohort_order = ("pre_2016", "2016_2019", "2020_2021", "2022_2023", "2024_plus")
    cohort_rows = store.query_df(
        f"""
        SELECT
            edm_commission_cohort AS cohort,
            COUNT(*) AS assets,
            ROUND(AVG(ea_latest_edm_pct), 1) AS mean_edm_pct,
            SUM(CASE WHEN ea_latest_edm_reason IN ({hw_fault_sql}) THEN 1 ELSE 0 END) AS hardware_fault_assets
        FROM assets
        WHERE {base_where}
          AND edm_commission_cohort IS NOT NULL
        GROUP BY edm_commission_cohort
        """
    ).to_dicts()
    cohort_by_key = {r["cohort"]: r for r in cohort_rows}
    vintage_cohorts: list[dict[str, Any]] = []
    for c_key in cohort_order:
        r = cohort_by_key.get(c_key)
        if not r:
            continue
        cnt = int(r["assets"])
        hw_cnt = int(r["hardware_fault_assets"] or 0)
        vintage_cohorts.append(
            {
                "cohort": c_key,
                "assets": cnt,
                "pct": round(cnt / matched_vintage * 100.0, 1) if matched_vintage else 0.0,
                "mean_edm_pct": float(r["mean_edm_pct"]) if r["mean_edm_pct"] is not None else None,
                "hardware_fault_assets": hw_cnt,
                "hardware_fault_pct": round(hw_cnt / cnt * 100.0, 2) if cnt else 0.0,
            }
        )

    sensor_types = store.query_df(
        f"""
        SELECT
            sensor_type,
            COUNT(*) AS assets
        FROM assets
        WHERE {base_where}
          AND sensor_type IS NOT NULL
        GROUP BY sensor_type
        ORDER BY assets DESC
        """
    ).to_dicts()
    for row in sensor_types:
        row["assets"] = int(row["assets"])
        row["pct"] = round(row["assets"] / disclosed_sensors * 100.0, 1) if disclosed_sensors else 0.0

    chronic_fault_outfalls = store.query_df(
        f"""
        SELECT
            asset_uid,
            COALESCE(site_name, source_asset_id) AS site_name,
            company,
            ea_fault_years AS fault_years,
            ea_latest_edm_reason AS latest_reason,
            ea_latest_edm_reason_raw AS latest_reason_raw,
            ROUND(ea_latest_edm_pct, 1) AS latest_edm_pct,
            edm_commission_label AS commission_label
        FROM assets
        WHERE {base_where}
          AND ea_fault_years >= 2
        ORDER BY ea_fault_years DESC, ea_latest_edm_pct ASC NULLS LAST
        LIMIT 25
        """
    ).to_dicts()

    return {
        "total_live_assets": total_live,
        "matched_vintage_assets": matched_vintage,
        "disclosed_sensor_assets": disclosed_sensors,
        "faulted_latest_assets": faulted_latest,
        "non_telemetry_logger_all_years": non_tel_all,
        "fault_reasons_latest": fault_reasons_latest,
        "fault_reasons_by_company": fault_reasons_by_company,
        "fault_reasons_all_years": fault_reasons_all_years,
        "vintage_cohorts": vintage_cohorts,
        "sensor_types": sensor_types,
        "chronic_fault_outfalls": chronic_fault_outfalls,
    }


def export_web_bundles(
    store: LakehouseStore,
    out_dir: str | Path = "web/public/data",
) -> dict[str, str]:
    """Export compact uk_outfalls.geojson, summary_stats.json, forensic_audit.json, and legacy_reaudit.json."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    # Latest observation + latest reconstructed spill attributes per live asset
    latest_df = store.query_df(
        """
        WITH latest_ev AS (
            SELECT
                asset_uid,
                weather_class,
                tidal_cycles_spanned,
                ROW_NUMBER() OVER (PARTITION BY asset_uid ORDER BY start_utc DESC) AS rn
            FROM spill_events
            WHERE event_uid NOT LIKE 'legacy_beachbuoy:%'
        )
        SELECT
            a.asset_uid,
            a.company,
            a.source_asset_id,
            a.ea_permit_id,
            a.site_name,
            a.lat,
            a.lon,
            a.receiving_water,
            a.hydro_receptor_class,
            a.asset_type,
            a.constituency,
            a.bathing_water_name,
            a.shellfish_water_name,
            a.ea_latest_year,
            a.ea_latest_spills,
            a.ea_latest_hours,
            a.ea_latest_edm_pct,
            a.ea_latest_events,
            a.ea_latest_data_days,
            a.ea_latest_edm_reason,
            a.ea_latest_edm_reason_raw,
            a.ea_fault_years,
            a.edm_commission_year,
            a.edm_commission_cohort,
            a.edm_commission_label,
            a.sensor_type,
            a.sensor_telemetry_mode,
            a.sensor_manufacturer,
            a.sensor_model,
            a.dwf_consent_m3d,
            a.fft_consent_ls,
            a.storm_tank_capacity_m3,
            a.uv_disinfection,
            a.tanker_receiving_centre,
            a.consent_receiving_water,
            a.consent_coord_diff_m,
            a.senedd_constituency,
            a.aonb_names_json,
            o.observed_at_utc,
            o.in_latest_poll,
            o.status_code,
            o.last_status_code,
            o.status_start_utc,
            o.latest_event_start_utc,
            o.latest_event_end_utc,
            ev.weather_class,
            ev.tidal_cycles_spanned,
            s.link_id AS snap_link_id,
            s.river_name AS snap_river_name,
            s.dist_to_sea_km AS snap_dist_to_sea_km,
            s.travel_to_sea_h AS snap_travel_to_sea_h,
            s.basin_id AS snap_basin_id,
            s.downstream_bw_sf_name AS snap_downstream_bw_sf_name,
            s.downstream_bw_sf_km AS snap_downstream_bw_sf_km
        FROM assets a
        JOIN latest_status o ON a.asset_uid = o.asset_uid
        LEFT JOIN latest_ev ev ON a.asset_uid = ev.asset_uid AND ev.rn = 1
        LEFT JOIN asset_river_snap s ON a.asset_uid = s.asset_uid
        WHERE a.asset_uid NOT LIKE 'southern_water_legacy:%'
          AND a.lat IS NOT NULL
          AND a.lon IS NOT NULL
        """
    )

    now_utc = datetime.now(UTC)
    official = OfficialWaters.held(store.root_dir / "cache")

    revisions = build_timestamp_revisions(store, now_utc)
    revised_monitors = revisions_by_monitor(revisions)

    # Compute per-asset offline & potential-pollution hours from monitor_observations
    all_obs_df = store.query_df(
        """
        SELECT o.asset_uid, o.observed_at_utc, o.status_code
        FROM monitor_observations o
        JOIN assets a ON o.asset_uid = a.asset_uid
        WHERE a.asset_uid NOT LIKE 'southern_water_legacy:%'
        ORDER BY o.asset_uid, o.observed_at_utc
        """
    )
    obs_times = [
        ensure_utc(r["observed_at_utc"])
        for r in all_obs_df.select("observed_at_utc").unique().to_dicts()
        if r.get("observed_at_utc") is not None
    ]
    ledger_start = min(obs_times) if obs_times else None
    ledger_end = max(obs_times) if obs_times else None

    offline_stats = compute_offline_and_potential_pollution(
        [
            {
                "asset_uid": r["asset_uid"],
                "observed_at_utc": ensure_utc(r["observed_at_utc"]),
                "status_code": r["status_code"],
            }
            for r in all_obs_df.to_dicts()
            if r.get("observed_at_utc") is not None
        ]
    )

    features: list[dict[str, Any]] = []
    company_stats: dict[str, dict[str, Any]] = {}

    latest_rows = latest_df.to_dicts()
    co_resolver = ConstituencyResolver(
        (r.get("constituency"), r.get("company")) for r in latest_rows
    )
    for row in latest_rows:
        comp = row["company"]
        st = int(row["status_code"])
        ev_end = row.get("latest_event_end_utc")
        obs_dt = (
            ensure_utc(row["observed_at_utc"])
            if row.get("observed_at_utc") is not None
            else now_utc
        )
        display_state = _display_state(st, ev_end, obs_dt)
        in_latest_poll = bool(row["in_latest_poll"])

        off_info = offline_stats.get(row["asset_uid"])
        off_h = float(off_info["offline_hours"]) if off_info else 0.0
        pp_h = float(off_info["potential_pollution_hours"]) if off_info else 0.0
        off_int = int(off_info["offline_interrupt_count"]) if off_info else 0

        cs = company_stats.setdefault(
            comp,
            {
                "company": comp,
                "total": 0,
                "discharging": 0,
                "recent_48h": 0,
                "not_discharging": 0,
                "offline": 0,
                "not_in_latest_poll": 0,
                "offline_hours": 0.0,
                "potential_pollution_hours": 0.0,
                "offline_interrupts": 0,
                "last_observed_utc": None,
            },
        )
        cs["total"] += 1
        cs[display_state] += 1
        cs["not_in_latest_poll"] += not in_latest_poll
        cs["last_observed_utc"] = max(cs["last_observed_utc"] or "", obs_dt.isoformat())
        cs["offline_hours"] = round(cs["offline_hours"] + off_h, 2)
        cs["potential_pollution_hours"] = round(cs["potential_pollution_hours"] + pp_h, 2)
        cs["offline_interrupts"] += off_int

        props: dict[str, Any] = {
            "u": row["asset_uid"],
            "c": comp,
            "id": row["source_asset_id"],
            "n": row["site_name"] or row["source_asset_id"],
            "w": row["receiving_water"] or "Unknown",
            "s": display_state,
            "sc": st,
        }
        aonb_list: list[str] | None = None
        raw_ao = row.get("aonb_names_json")
        if raw_ao and raw_ao != "[]":
            try:
                parsed_ao = json.loads(raw_ao)
                if isinstance(parsed_ao, list) and parsed_ao:
                    aonb_list = [str(x) for x in parsed_ao if x]
            except Exception:  # noqa: BLE001
                aonb_list = None

        optional_map = {
            "p": row.get("ea_permit_id"),
            "ls": _iso_or_none(row.get("latest_event_start_utc")),
            "le": _iso_or_none(row.get("latest_event_end_utc")),
            "ss": _iso_or_none(row.get("status_start_utc")),
            "at": row.get("asset_type"),
            "co": co_resolver.resolve(row["constituency"])[0] if row.get("constituency") else None,
            "bw": "; ".join(official.split(row.get("bathing_water_name"))) or None,
            "sf": row.get("shellfish_water_name"),
            "ey": row.get("ea_latest_year"),
            "es": row.get("ea_latest_spills"),
            "eh": round(float(row["ea_latest_hours"]), 1) if row.get("ea_latest_hours") is not None else None,
            "eu": round(float(row["ea_latest_edm_pct"]), 1) if row.get("ea_latest_edm_pct") is not None else None,
            "ee": row.get("ea_latest_events"),
            "ed": row.get("ea_latest_data_days"),
            "wc": row.get("weather_class") if row.get("weather_class") not in (None, "unknown") else None,
            "tc": row.get("tidal_cycles_spanned"),
            "rc": row.get("hydro_receptor_class") if row.get("hydro_receptor_class") not in (None, "unknown") else None,
            "lk": row.get("snap_link_id"),
            "rn": row.get("snap_river_name"),
            "rk": row.get("snap_dist_to_sea_km"),
            "th": round(float(row["snap_travel_to_sea_h"]), 1) if row.get("snap_travel_to_sea_h") is not None else None,
            "bs": row.get("snap_basin_id"),
            "dbw": row.get("snap_downstream_bw_sf_name"),
            "dmk": round(float(row["snap_downstream_bw_sf_km"]), 1) if row.get("snap_downstream_bw_sf_km") is not None else None,
            "fr": row.get("ea_latest_edm_reason"),
            "frt": row.get("ea_latest_edm_reason_raw"),
            "fy": int(row["ea_fault_years"]) if row.get("ea_fault_years") else None,
            "cy": row.get("edm_commission_year"),
            "cc": row.get("edm_commission_cohort"),
            "cl": row.get("edm_commission_label"),
            "st": row.get("sensor_type"),
            "sm": row.get("sensor_telemetry_mode"),
            "smf": row.get("sensor_manufacturer"),
            "smd": row.get("sensor_model"),
            "off_h": round(off_h, 1) if off_h > 0 else None,
            "pp_h": round(pp_h, 1) if pp_h > 0 else None,
            "dwf": round(float(row["dwf_consent_m3d"]), 1) if row.get("dwf_consent_m3d") is not None else None,
            "fft": round(float(row["fft_consent_ls"]), 1) if row.get("fft_consent_ls") is not None else None,
            "stk": round(float(row["storm_tank_capacity_m3"]), 0) if row.get("storm_tank_capacity_m3") is not None else None,
            "uv": bool(row["uv_disinfection"]) if row.get("uv_disinfection") is not None else None,
            "tnk": bool(row["tanker_receiving_centre"]) if row.get("tanker_receiving_centre") is not None else None,
            "crw": row.get("consent_receiving_water"),
            "cdm": round(float(row["consent_coord_diff_m"]), 0) if row.get("consent_coord_diff_m") is not None else None,
            "scn": row.get("senedd_constituency")
            or (
                senedd_2026_for(co_resolver.resolve(row["constituency"])[0])
                if row.get("constituency")
                else None
            ),
            "ao": aonb_list,
        }
        if row["asset_uid"] in revised_monitors:
            props["rv"], props["rvk"] = revised_monitors[row["asset_uid"]]
        if not in_latest_poll:
            props["lo"] = obs_dt.isoformat()
            props["los"] = _display_state(int(row["last_status_code"]), ev_end, obs_dt)
        for k, v in optional_map.items():
            if v is not None:
                props[k] = v

        features.append(
            {
                "type": "Feature",
                "geometry": {
                    "type": "Point",
                    "coordinates": [round(float(row["lon"]), 5), round(float(row["lat"]), 5)],
                },
                "properties": props,
            }
        )

    geojson = {"type": "FeatureCollection", "features": features}
    geojson_path = out / "uk_outfalls.geojson"
    geojson_path.write_text(json.dumps(geojson, separators=(",", ":")), encoding="utf-8")

    summary = {
        "generated_at_utc": now_utc.isoformat(),
        "dataset_version": _dataset_version(now_utc),
        # The build time and the latest observation differ whenever an export
        # runs without a fresh poll. The UI labels "Observed" from this field.
        "observed_at_utc": ledger_end.isoformat() if ledger_end else None,
        "ledger_start_utc": ledger_start.isoformat() if ledger_start else None,
        "ledger_poll_count": len(obs_times),
        "total_monitors": len(features),
        "total_discharging": sum(c["discharging"] for c in company_stats.values()),
        "total_recent_48h": sum(c["recent_48h"] for c in company_stats.values()),
        "total_offline": sum(c["offline"] for c in company_stats.values()),
        "total_not_in_latest_poll": sum(c["not_in_latest_poll"] for c in company_stats.values()),
        "total_offline_hours": round(sum(c["offline_hours"] for c in company_stats.values()), 1),
        "total_potential_pollution_hours": round(
            sum(c["potential_pollution_hours"] for c in company_stats.values()), 1
        ),
        "companies": sorted(company_stats.values(), key=lambda x: -x["total"]),
    }
    summary_path = out / "summary_stats.json"
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    outputs = {
        "uk_outfalls_geojson": str(geojson_path),
        "summary_stats_json": str(summary_path),
    }

    # Copy forensic_audit.json, coastal_study.json, anomaly_report.json, and transport bundles if present
    for fname, key in (
        ("forensic_audit.json", "forensic_audit_json"),
        ("coastal_study.json", "coastal_study_json"),
        ("anomaly_report.json", "anomaly_report_json"),
        ("hydro_receptors.json", "hydro_receptors_json"),
        ("river_network_impacted.geojson", "river_network_impacted_geojson"),
        ("transport_timeline.json", "transport_timeline_json"),
        ("plume_field.bin", "plume_field_bin"),
        ("plume_field_bact.bin", "plume_field_bact_bin"),
        ("plume_particles.bin", "plume_particles_bin"),
        ("rain_radar.bin", "rain_radar_bin"),
        ("transport_earlier.json", "transport_earlier_json"),
        ("plume_field_earlier.bin", "plume_field_earlier_bin"),
        ("plume_field_bact_earlier.bin", "plume_field_bact_earlier_bin"),
        ("plume_particles_earlier.bin", "plume_particles_earlier_bin"),
        ("rain_radar_earlier.bin", "rain_radar_earlier_bin"),
        ("wwtw_forensics.json", "wwtw_forensics_json"),
    ):
        src_f = store.root_dir / "exports" / fname
        dst_f = out / fname
        if src_f.exists():
            shutil.copy2(src_f, dst_f)
            outputs[key] = str(dst_f)
        elif "_earlier" in fname:
            # Left from another build, these hours would not join on to the timeline.
            dst_f.unlink(missing_ok=True)

    # Export 5-year EA Annual Returns trends if ea_annual_returns is populated
    ea_rows_cnt = int(
        store.conn.sql("SELECT COUNT(*) FROM ea_annual_returns").limit(1).fetchall()[0][0]
    )
    if ea_rows_cnt > 0:
        ea_trends = build_ea_trends(store)
        ea_trends_path = out / "ea_trends.json"
        ea_trends_path.write_text(
            json.dumps(ea_trends, indent=2, default=float), encoding="utf-8"
        )
        outputs["ea_trends_json"] = str(ea_trends_path)

    # Export monitor hardware, fault reason & vintage diagnostics
    hw_summary = build_monitor_hardware_summary(store)
    hw_path = out / "monitor_hardware.json"
    hw_path.write_text(json.dumps(hw_summary, indent=2, default=float), encoding="utf-8")
    outputs["monitor_hardware_json"] = str(hw_path)

    # Order of the monitors down each river, for "what is discharging upstream?"
    paths = build_river_paths(store, (f["properties"]["u"] for f in features))
    paths_path = out / RIVER_PATHS_FILE
    paths_path.write_text(json.dumps(paths, separators=(",", ":")), encoding="utf-8")
    outputs["river_paths_json"] = str(paths_path)

    # Export designated bathing & shellfish waters GeoJSON
    pw_geo = build_protected_waters_geojson(store, official)
    pw_path = out / "protected_waters.geojson"
    pw_path.write_text(json.dumps(pw_geo, separators=(",", ":")), encoding="utf-8")
    outputs["protected_waters_geojson"] = str(pw_path)

    # Export Phase 2 forensic bundles: per-company history shards, rainfall timeline, notable events, monitor activity
    tl_src = out / "transport_timeline.json"
    hist_outputs = export_outfall_history_shards(store, out, offline_stats)
    outputs.update(hist_outputs)

    rain_tl = build_rainfall_timeline(store, tl_src if tl_src.exists() else None)
    rain_tl_path = out / "rainfall_timeline.json"
    rain_tl_path.write_text(json.dumps(rain_tl, separators=(",", ":")), encoding="utf-8")
    outputs["rainfall_timeline_json"] = str(rain_tl_path)

    notable = build_notable_events(store, tl_src if tl_src.exists() else None, offline_stats)
    notable_path = out / "notable_events.json"
    notable_path.write_text(json.dumps(notable, indent=2), encoding="utf-8")
    outputs["notable_events_json"] = str(notable_path)

    mon_act = build_monitor_activity(store)
    mon_act_path = out / "monitor_activity.json"
    mon_act_path.write_text(json.dumps(mon_act, indent=2), encoding="utf-8")
    outputs["monitor_activity_json"] = str(mon_act_path)

    # Export Phase 3 per-entity summary index
    ent_index = build_entity_index(
        store,
        official,
        river_paths=paths,
    )
    ent_path = out / "entity_index.json"
    ent_path.write_text(json.dumps(ent_index, separators=(",", ":")), encoding="utf-8")
    outputs["entity_index_json"] = str(ent_path)

    # Load and discharges hour by hour down each river, for the time-and-distance chart
    net_src = out / "river_network_impacted.geojson"
    if tl_src.exists() and net_src.exists():
        river_hours = build_river_hours(
            store,
            ent_index["entities"]["river"],
            [f["properties"] for f in features],
            json.loads(net_src.read_text(encoding="utf-8")),
            json.loads(tl_src.read_text(encoding="utf-8")),
        )
        hours_path = out / RIVER_HOURS_FILE
        hours_path.write_text(
            json.dumps(river_hours, separators=(",", ":"), ensure_ascii=False), encoding="utf-8"
        )
        outputs["river_hours_json"] = str(hours_path)

    outputs.update(write_timestamp_revisions(revisions, out))

    # Counts for the "How the data is checked" panel (after transport bundles are copied)
    checks_path = out / "data_checks.json"
    checks_path.write_text(json.dumps(build_data_checks(store, out, now_utc, official), indent=2), encoding="utf-8")
    outputs["data_checks_json"] = str(checks_path)

    aonb_cache = store.root_dir / "cache" / "aonb_boundaries.geojson"
    if aonb_cache.exists() and aonb_cache.stat().st_size <= 2_500_000:
        dst_aonb = out / "aonb_boundaries.geojson"
        shutil.copy2(aonb_cache, dst_aonb)
        outputs["aonb_boundaries_geojson"] = str(dst_aonb)

    # Also export legacy re-audit JSON if legacy events exist
    reaudit_path = out / "legacy_reaudit.json"
    legacy_count = int(
        store.conn.sql(
            "SELECT COUNT(*) FROM spill_events WHERE event_uid LIKE 'legacy_beachbuoy:%'"
        ).limit(1).fetchall()[0][0]
    )
    if legacy_count > 0:
        generate_legacy_reaudit_report(
            store,
            out_md=Path("reports/legacy_beachbuoy_reaudit.md"),
            out_json=reaudit_path,
        )
        outputs["legacy_reaudit_json"] = str(reaudit_path)

    # Generate unclustered static live map PNGs (light/dark hero) and OG social share card
    static_map_outputs = render_static_live_maps(out)
    outputs.update(static_map_outputs)

    return outputs
