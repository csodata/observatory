"""Per-entity summary index builder for deep-linked Places & Areas views."""

from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from csodata.export.annual_returns import AnnualReturnIndex
from csodata.export.constituency_names import ConstituencyResolver, senedd_2026_for
from csodata.export.river_paths import build_river_paths, shared_river_names
from csodata.ingest.bathing_waters import OfficialWaters
from csodata.ingest.protected_waters import split_water_names
from csodata.storage import LakehouseStore

# A river needs this many monitors to be ranked (RANK_MIN_MONITORS in web/src/entities.ts) and
# to be sure of a page.
RIVER_PAGE_MIN_MONITORS = 3
# The rivers with the most hours per monitor have a page whatever their size, as they did
# before the rule above, so links to them keep working.
RIVER_PAGES_BY_HOURS = 300


def slugify_entity(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    return s or "unknown"


def _norm_key(name: str) -> str:
    return re.sub(r"\s+", " ", name.strip().lower())


def _infer_country(companies: set[str], avg_lat: float) -> str:
    if companies == {"welsh_water"}:
        return "Wales"
    if companies == {"scottish_water"}:
        return "Scotland"
    if avg_lat > 55.8:
        return "Scotland"
    return "England"


def _add_counts(year: dict[str, Any], spills: int | None, events: int | None) -> None:
    """Total 12/24 h counts and Scottish event counts apart; None means none was reported."""
    if spills is not None:
        year["spills"] = (year["spills"] or 0) + int(spills)
    if events is not None:
        year["events"] = (year["events"] or 0) + int(events)


def build_entity_index(
    store: LakehouseStore,
    official: OfficialWaters | None = None,
    river_paths: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build aggregated, rankable summaries across 6 entity types for entity_index.json."""
    now_utc = datetime.now(UTC)

    if official is None:
        official = OfficialWaters.held(store.root_dir / "cache")

    assets_df = store.query_df(
        """
        WITH latest_obs AS (
            SELECT
                asset_uid,
                observed_at_utc,
                status_code,
                latest_event_end_utc,
                ROW_NUMBER() OVER (PARTITION BY asset_uid ORDER BY observed_at_utc DESC) AS rn
            FROM monitor_observations
        )
        SELECT
            a.asset_uid,
            a.company,
            a.source_asset_id,
            a.ea_permit_id,
            a.lat,
            a.lon,
            a.constituency,
            a.senedd_constituency,
            a.bathing_water_name,
            a.shellfish_water_name,
            a.aonb_names_json,
            a.ea_latest_year,
            a.ea_latest_spills,
            a.ea_latest_hours,
            a.ea_latest_edm_pct,
            a.ea_latest_events,
            s.river_name AS snap_river_name,
            o.observed_at_utc,
            o.status_code,
            o.latest_event_end_utc
        FROM assets a
        LEFT JOIN latest_obs o ON a.asset_uid = o.asset_uid AND o.rn = 1
        LEFT JOIN asset_river_snap s ON a.asset_uid = s.asset_uid
        WHERE a.asset_uid NOT LIKE 'southern_water_legacy:%'
          AND a.lat IS NOT NULL AND a.lon IS NOT NULL
        """
    )

    # Multi-year annual returns for year-by-year curves (feed ID, else unique permit)
    returns_index = AnnualReturnIndex(
        store.query_df(
            """
            SELECT unique_id, permit_ref, annual_return_year, counted_spills_12_24hr, total_duration_hrs,
                   overflow_events
            FROM ea_annual_returns
            WHERE annual_return_year >= 2021
            """
        ).to_dicts()
    )

    # Buckets keyed by (kind, norm_name)
    buckets: dict[tuple[str, str], dict[str, Any]] = {}

    def _add_to_bucket(
        kind: str,
        raw_name: str,
        row: dict[str, Any],
        st_key: str | None,
        country: str | None = None,
        current_boundary: bool | None = None,
    ) -> None:
        disp = raw_name.strip()
        if not disp or disp.lower() in ("unknown", "unnamed watercourse", "n/a", "none"):
            return
        nk = _norm_key(disp)
        key = (kind, nk)
        b = buckets.get(key)
        if b is None:
            b = {
                "kind": kind,
                "name": disp.title() if disp.isupper() else disp,
                "assets": 0,
                "discharging": 0,
                "recent_48h": 0,
                "offline": 0,
                "low_reporting_lt50": 0,
                "zero_reporting": 0,
                "working_known": 0,
                "companies": set(),
                "rivers": set(),
                "min_lon": float("inf"),
                "min_lat": float("inf"),
                "max_lon": float("-inf"),
                "max_lat": float("-inf"),
                "sum_lat": 0.0,
                "years": defaultdict(lambda: {"assets": 0, "spills": None, "events": None, "hours": 0.0}),
                "sample_uids": [],
                "country": country,
                "current_boundary": current_boundary,
            }
            buckets[key] = b
        elif b["name"].isupper() and not disp.isupper():
            b["name"] = disp
        b["country"] = b["country"] or country

        b["assets"] += 1
        if st_key:
            b[st_key] += 1
        edm_pct = row.get("ea_latest_edm_pct")
        if edm_pct is not None:
            b["working_known"] += 1
            if float(edm_pct) <= 0.0:
                b["zero_reporting"] += 1
            elif float(edm_pct) < 50.0:
                b["low_reporting_lt50"] += 1

        b["companies"].add(row["company"])
        if row.get("snap_river_name"):
            b["rivers"].add(str(row["snap_river_name"]))
        lat = float(row["lat"])
        lon = float(row["lon"])
        b["min_lon"] = min(b["min_lon"], lon)
        b["max_lon"] = max(b["max_lon"], lon)
        b["min_lat"] = min(b["min_lat"], lat)
        b["max_lat"] = max(b["max_lat"], lat)
        b["sum_lat"] += lat
        if len(b["sample_uids"]) < 15:
            b["sample_uids"].append(row["asset_uid"])

        # Add multi-year EA stats
        yr_rows = returns_index.rows_for(str(row["source_asset_id"]), row.get("ea_permit_id"))
        if yr_rows:
            for r in yr_rows:
                yobj = b["years"][int(r["annual_return_year"])]
                yobj["assets"] += 1
                _add_counts(yobj, r["counted_spills_12_24hr"], r["overflow_events"])
                yobj["hours"] += float(r["total_duration_hrs"] or 0.0)
        elif row.get("ea_latest_year"):
            yr = int(row["ea_latest_year"])
            yobj = b["years"][yr]
            yobj["assets"] += 1
            _add_counts(yobj, row["ea_latest_spills"], row["ea_latest_events"])
            yobj["hours"] += float(row["ea_latest_hours"] or 0.0)

    asset_rows = assets_df.to_dicts()
    resolver = ConstituencyResolver(
        (r.get("constituency"), r.get("company")) for r in asset_rows
    )

    for row in asset_rows:
        st = row.get("status_code")
        ev_end = row.get("latest_event_end_utc")
        obs_dt = (
            row["observed_at_utc"].astimezone(UTC)
            if isinstance(row.get("observed_at_utc"), datetime)
            else now_utc
        )
        cutoff_48h = obs_dt - timedelta(hours=48)
        st_key: str | None = None
        if st is not None:
            sti = int(st)
            if sti == 1:
                st_key = "discharging"
            elif sti == -1:
                st_key = "offline"
            elif isinstance(ev_end, datetime) and ev_end.astimezone(UTC) >= cutoff_48h:
                st_key = "recent_48h"

        senedd: str | None = None
        nation: str | None = None
        if row.get("constituency"):
            co_name, co_country, co_current = resolver.resolve(str(row["constituency"]))
            nation = co_country
            _add_to_bucket("constituency", co_name, row, st_key, co_country, co_current)
            # Senedd constituencies since May 2026 are pairs of Westminster seats.
            if co_current and co_country == "Wales":
                senedd = senedd_2026_for(co_name)
        # A spatial join from supplied Senedd boundaries takes precedence.
        senedd = str(row["senedd_constituency"]) if row.get("senedd_constituency") else senedd
        if senedd:
            _add_to_bucket("senedd", senedd, row, st_key, "Wales", True)
        # Some records name several waters in one field ("A; B"). Each water is
        # its own place, so count the monitor towards each of them.
        for name in official.split(row.get("bathing_water_name")):
            _add_to_bucket("beach", name, row, st_key, nation)
        for name in split_water_names(row.get("shellfish_water_name")):
            _add_to_bucket("shellfish", name, row, st_key)
        if row.get("snap_river_name"):
            _add_to_bucket("river", str(row["snap_river_name"]), row, st_key)
        raw_aonb = row.get("aonb_names_json")
        if raw_aonb and raw_aonb != "[]":
            try:
                for aname in json.loads(raw_aonb):
                    if aname:
                        _add_to_bucket("aonb", str(aname), row, st_key)
            except Exception:  # noqa: BLE001
                pass

    river_of = dict(
        store.conn.execute(
            "SELECT asset_uid, river_name FROM asset_river_snap WHERE river_name IS NOT NULL"
        ).fetchall()
    )
    shared_names = shared_river_names(river_paths or build_river_paths(store), river_of)

    grouped: dict[str, list[dict[str, Any]]] = {
        "constituency": [],
        "senedd": [],
        "beach": [],
        "shellfish": [],
        "river": [],
        "aonb": [],
    }

    for (kind, nk), b in buckets.items():
        avg_lat = b["sum_lat"] / max(1, b["assets"])
        listed = (official.find(b["name"]) if kind == "beach" else None) or {}
        years_out = []
        for yr in sorted(b["years"]):
            y = b["years"][yr]
            n_a = max(1, y["assets"])
            years_out.append(
                {
                    "year": yr,
                    "assets": y["assets"],
                    "spills": y["spills"],
                    "events": y["events"],
                    "hours": round(y["hours"], 1),
                    "hours_per_monitor": round(y["hours"] / n_a, 1),
                }
            )
        latest = years_out[-1] if years_out else None
        entry: dict[str, Any] = {
            "slug": slugify_entity(b["name"]),
            "kind": kind,
            "name": b["name"],
            # The company is the last resort: Welsh Water also serves Chester, in England.
            "country": listed.get("country")
            or b["country"]
            or _infer_country(b["companies"], avg_lat),
            "assets": b["assets"],
            "discharging": b["discharging"],
            "recent_48h": b["recent_48h"],
            "offline": b["offline"],
            "low_reporting_lt50": b["low_reporting_lt50"],
            "zero_reporting": b["zero_reporting"],
            "working_known": b["working_known"],
            "latest_year": latest["year"] if latest else None,
            "latest_hours": latest["hours"] if latest else 0.0,
            "latest_spills": latest["spills"] if latest else None,
            "latest_events": latest["events"] if latest else None,
            "latest_hours_per_monitor": latest["hours_per_monitor"] if latest else 0.0,
            "years": years_out,
            "bbox": [
                round(b["min_lon"], 4),
                round(b["min_lat"], 4),
                round(b["max_lon"], 4),
                round(b["max_lat"], 4),
            ],
            "companies": sorted(b["companies"]),
        }
        if b["current_boundary"] is False:
            entry["boundary"] = "pre-2024"
        if listed.get("classification"):
            entry["classification"] = listed["classification"]
        if other_names := official.other_names(listed):
            entry["other_names"] = list(other_names)
        if kind == "beach" and official.is_unlisted(b["name"]):
            entry["designated"] = False
        if kind == "river" and nk in shared_names:
            entry["separate_rivers"] = shared_names[nk]
        if b["rivers"] and kind != "river":
            entry["linked_rivers"] = sorted(b["rivers"])[:6]
        grouped[kind].append(entry)

    # Sort each kind by latest_hours_per_monitor desc
    for kind in grouped:
        grouped[kind].sort(
            key=lambda e: (-e["latest_hours_per_monitor"], -e["latest_hours"], e["name"])
        )
    # Rivers are grouped by name. Where separate rivers share one, a page would add them
    # together, so those get no new page until each can be told apart.
    grouped["river"] = [
        e
        for rank, e in enumerate(grouped["river"])
        if rank < RIVER_PAGES_BY_HOURS
        or (e["assets"] >= RIVER_PAGE_MIN_MONITORS and "separate_rivers" not in e)
    ]

    return {
        "generated_at_utc": now_utc.isoformat(),
        "counts": {k: len(v) for k, v in grouped.items()},
        "entities": grouped,
    }
