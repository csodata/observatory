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
            ev.tidal_cycles_spanned
        FROM assets a
        JOIN latest_obs o ON a.asset_uid = o.asset_uid AND o.rn = 1
        LEFT JOIN latest_ev ev ON a.asset_uid = ev.asset_uid AND ev.rn = 1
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

    # Copy forensic_audit.json if present
    src_forensic = store.root_dir / "exports" / "forensic_audit.json"
    dst_forensic = out / "forensic_audit.json"
    if src_forensic.exists():
        shutil.copy2(src_forensic, dst_forensic)
        outputs["forensic_audit_json"] = str(dst_forensic)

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
