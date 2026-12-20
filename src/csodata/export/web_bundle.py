"""Static web bundle exporter for MapLibre GL + client-side observatory UI."""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from csodata.ingest.legacy_beachbuoy import generate_legacy_reaudit_report
from csodata.storage import LakehouseStore


def _iso_or_none(dt: Any) -> str | None:
    if dt is None:
        return None
    if isinstance(dt, datetime):
        return dt.astimezone(UTC).isoformat()
    return str(dt)


def build_ea_trends(store: LakehouseStore) -> dict[str, Any]:
    """Aggregate 5-year EA Annual Returns (2021-2025) and 2025 top constituencies/outfalls."""
    by_year = store.query_df(
        """
        SELECT
            annual_return_year AS year,
            COUNT(*) AS assets,
            COALESCE(SUM(counted_spills_12_24hr), 0) AS total_spills,
            ROUND(COALESCE(SUM(total_duration_hrs), 0.0), 1) AS total_hours,
            ROUND(AVG(edm_operation_pct), 1) AS mean_edm_pct
        FROM ea_annual_returns
        GROUP BY annual_return_year
        ORDER BY annual_return_year
        """
    ).to_dicts()

    by_company_year = store.query_df(
        """
        SELECT
            water_company_name AS company,
            annual_return_year AS year,
            COUNT(*) AS assets,
            COALESCE(SUM(counted_spills_12_24hr), 0) AS total_spills,
            ROUND(COALESCE(SUM(total_duration_hrs), 0.0), 1) AS total_hours,
            ROUND(AVG(edm_operation_pct), 1) AS mean_edm_pct
        FROM ea_annual_returns
        GROUP BY water_company_name, annual_return_year
        ORDER BY annual_return_year DESC, total_hours DESC
        """
    ).to_dicts()

    top_constituencies_2025 = store.query_df(
        """
        SELECT
            constituency,
            COUNT(*) AS assets,
            COALESCE(SUM(counted_spills_12_24hr), 0) AS total_spills,
            ROUND(COALESCE(SUM(total_duration_hrs), 0.0), 1) AS total_hours
        FROM ea_annual_returns
        WHERE annual_return_year = 2025
          AND constituency IS NOT NULL
        GROUP BY constituency
        ORDER BY total_hours DESC
        LIMIT 20
        """
    ).to_dicts()

    top_outfalls_2025 = store.query_df(
        """
        SELECT
            unique_id,
            COALESCE(site_name_ea, site_name_wasc, unique_id) AS site_name,
            water_company_name AS company,
            constituency,
            counted_spills_12_24hr AS spills,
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
                COALESCE(site_name_ea, site_name_wasc, unique_id) AS site_name,
                water_company_name AS company,
                constituency,
                counted_spills_12_24hr AS spills,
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
            site_name,
            company,
            constituency,
            spills,
            hours,
            bathing_water,
            shellfish_water
        FROM ranked
        WHERE rn <= 10
        ORDER BY company, hours DESC
        """
    ).to_dicts()

    top_outfalls_by_company_2025: dict[str, list[dict[str, Any]]] = {}
    for row in outfalls_by_co_rows:
        top_outfalls_by_company_2025.setdefault(row["company"], []).append(row)

    constituencies_by_co_rows = store.query_df(
        """
        WITH agg AS (
            SELECT
                water_company_name AS company,
                constituency,
                COUNT(*) AS assets,
                COALESCE(SUM(counted_spills_12_24hr), 0) AS total_spills,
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
                total_hours,
                ROW_NUMBER() OVER (
                    PARTITION BY company
                    ORDER BY total_hours DESC
                ) AS rn
            FROM agg
        )
        SELECT company, constituency, assets, total_spills, total_hours
        FROM ranked
        WHERE rn <= 10
        ORDER BY company, total_hours DESC
        """
    ).to_dicts()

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
        WITH latest_obs AS (
            SELECT
                asset_uid,
                observed_at_utc,
                status_code,
                status_start_utc,
                latest_event_start_utc,
                latest_event_end_utc,
                ROW_NUMBER() OVER (PARTITION BY asset_uid ORDER BY observed_at_utc DESC) AS rn
            FROM monitor_observations
        ),
        latest_ev AS (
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
            o.observed_at_utc,
            o.status_code,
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
        JOIN latest_obs o ON a.asset_uid = o.asset_uid AND o.rn = 1
        LEFT JOIN latest_ev ev ON a.asset_uid = ev.asset_uid AND ev.rn = 1
        LEFT JOIN asset_river_snap s ON a.asset_uid = s.asset_uid
        WHERE a.asset_uid NOT LIKE 'southern_water_legacy:%'
          AND a.lat IS NOT NULL
          AND a.lon IS NOT NULL
        """
    )

    now_utc = datetime.now(UTC)
    cutoff_48h = now_utc - timedelta(hours=48)
    features: list[dict[str, Any]] = []
    company_stats: dict[str, dict[str, Any]] = {}

    for row in latest_df.to_dicts():
        comp = row["company"]
        st = int(row["status_code"])
        ev_end = row.get("latest_event_end_utc")
        recent_48h = False
        if st == 0 and isinstance(ev_end, datetime):
            recent_48h = ev_end.astimezone(UTC) >= cutoff_48h

        display_state = (
            "discharging"
            if st == 1
            else ("offline" if st == -1 else ("recent_48h" if recent_48h else "not_discharging"))
        )

        cs = company_stats.setdefault(
            comp,
            {
                "company": comp,
                "total": 0,
                "discharging": 0,
                "recent_48h": 0,
                "not_discharging": 0,
                "offline": 0,
                "last_observed_utc": _iso_or_none(row.get("observed_at_utc")),
            },
        )
        cs["total"] += 1
        cs[display_state] += 1

        props: dict[str, Any] = {
            "u": row["asset_uid"],
            "c": comp,
            "id": row["source_asset_id"],
            "n": row["site_name"] or row["source_asset_id"],
            "w": row["receiving_water"] or "Unknown",
            "s": display_state,
            "sc": st,
        }
        optional_map = {
            "p": row.get("ea_permit_id"),
            "ls": _iso_or_none(row.get("latest_event_start_utc")),
            "le": _iso_or_none(row.get("latest_event_end_utc")),
            "ss": _iso_or_none(row.get("status_start_utc")),
            "at": row.get("asset_type"),
            "co": row.get("constituency"),
            "bw": row.get("bathing_water_name"),
            "sf": row.get("shellfish_water_name"),
            "ey": row.get("ea_latest_year"),
            "es": row.get("ea_latest_spills"),
            "eh": round(float(row["ea_latest_hours"]), 1) if row.get("ea_latest_hours") is not None else None,
            "eu": round(float(row["ea_latest_edm_pct"]), 1) if row.get("ea_latest_edm_pct") is not None else None,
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
        }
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
        "total_monitors": len(features),
        "total_discharging": sum(c["discharging"] for c in company_stats.values()),
        "total_recent_48h": sum(c["recent_48h"] for c in company_stats.values()),
        "total_offline": sum(c["offline"] for c in company_stats.values()),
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
    ):
        src_f = store.root_dir / "exports" / fname
        dst_f = out / fname
        if src_f.exists():
            shutil.copy2(src_f, dst_f)
            outputs[key] = str(dst_f)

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

    return outputs
