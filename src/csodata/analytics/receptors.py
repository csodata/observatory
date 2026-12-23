"""Hydrological receptor taxonomy & classification for UK CSO outfalls (Phase 1)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from csodata.storage import LakehouseStore

RECEPTOR_CLASSES = (
    "river",
    "drainage_channel",
    "estuary_tidal",
    "coastal_sea",
    "canal",
    "lake_reservoir",
    "groundwater_land",
    "unknown",
)

_GROUNDWATER_RE = re.compile(
    r"\b(groundwater|ground\s*water|soakaway|underground\s+strata|infilt(?:ration)?|"
    r"borehole|aquifer|percolation|subsurface|subsoil|to\s+land)\b",
    re.IGNORECASE,
)
_CANAL_RE = re.compile(r"\b(canal|navigation)\b", re.IGNORECASE)
_SEA_RE = re.compile(
    r"\b(sea|channel|ocean|bay|beach|coast|coastal|solent|firth|sound|strait|kyle|voe|"
    r"north\s+sea|irish\s+sea|english\s+channel|bristol\s+channel|celtic\s+sea)\b",
    re.IGNORECASE,
)
_SEA_LOCH_RE = re.compile(
    r"\b(loch\s+(?:fyne|linnhe|ewe|gairloch|ryan|gilp|tarbert|long|etive|creran|broom|"
    r"sunart|alsh|carron|torridon|nevis|sween|caolisport|melfort|feohan|striven|goil|"
    r"fiddich|laxford|inver|snizort|bracadale|roag|boisdale|maddy|eishort|slapin|"
    r"scridain|na\s+keal|tuath|foyle|larne)|holy\s+loch|east\s+loch\s+tarbert)\b",
    re.IGNORECASE,
)
_ESTUARY_RE = re.compile(
    r"\b(estuary|harbour|harbor|haven|tidal|creek|pill|fleet)\b",
    re.IGNORECASE,
)
_LAKE_RE = re.compile(
    r"\b(lake|pond|mere|reservoir|tarn|lagoon|gravel\s+pit|quarry|pool|broad|"
    r"loch\s+(?:lomond|ness|awe|tay|leven|earn|rannoch|morar|katrine|shiel|maree)|"
    r"lough)\b",
    re.IGNORECASE,
)
_DRAIN_RE = re.compile(
    r"\b(via\s+sws|surface\s+water\s+sewer|ditch|dyke|dike|drain|culvert|rhine|rhyne|"
    r"lode|carrier|sough|wash)\b",
    re.IGNORECASE,
)
_RIVER_RE = re.compile(
    r"\b(river|brook|beck|burn|stream|watercourse|tributary|trib|gill|ghyll|nant|"
    r"afon|cwm|bourne|winterbourne|rill|syke|sike|water\s+of|ford|mill|leat|goit)\b",
    re.IGNORECASE,
)


def classify_hydro_receptor(
    wfd_id: str | None,
    wfd_name: str | None,
    receiving_water: str | None,
    bathing_water: str | None = None,
    shellfish_water: str | None = None,
    link_form: str | None = None,
) -> tuple[str, bool]:
    """Classify an outfall's receiving water into a hydrological receptor class.

    Returns ``(hydro_receptor_class, hydro_routing_eligible)``.
    """
    wfd = (wfd_id or "").strip().upper()
    text = " ".join(
        p.strip() for p in (receiving_water or "", wfd_name or "") if p and p.strip()
    )

    # 1. Official WFD Waterbody ID prefixes (England & Wales)
    if wfd.startswith("GB4"):
        return "groundwater_land", False
    if wfd.startswith("GB3"):
        return "lake_reservoir", False
    if wfd.startswith("GB7"):
        return "canal", False
    if wfd.startswith("GB6"):
        return "coastal_sea", False
    if wfd.startswith("GB5"):
        return "estuary_tidal", True
    if wfd.startswith("GB2"):
        return "drainage_channel", True
    if wfd.startswith("GB1"):
        return "river", True

    # 2. Text-based rules (Scotland, non-WFD catchments, unmapped assets)
    if text:
        if _GROUNDWATER_RE.search(text):
            return "groundwater_land", False
        if _CANAL_RE.search(text):
            return "canal", False
        if _SEA_LOCH_RE.search(text) or _SEA_RE.search(text):
            if _ESTUARY_RE.search(text):
                return "estuary_tidal", True
            return "coastal_sea", False
        if _ESTUARY_RE.search(text):
            return "estuary_tidal", True
        if _LAKE_RE.search(text):
            return "lake_reservoir", False
        if _RIVER_RE.search(text):
            return "river", True
        if _DRAIN_RE.search(text):
            return "drainage_channel", True

    if bathing_water or shellfish_water:
        return "coastal_sea", False

    if link_form == "inlandRiver":
        return "river", True
    if link_form == "tidalRiver":
        return "estuary_tidal", True

    # Unknown inland assets remain eligible for proximity-based river snapping
    return "unknown", True


def _map_water_type(receptor_class: str) -> str:
    if receptor_class == "coastal_sea":
        return "coastal"
    if receptor_class == "estuary_tidal":
        return "estuarine"
    if receptor_class in ("river", "drainage_channel"):
        return "inland_river"
    if receptor_class in ("canal", "lake_reservoir", "groundwater_land"):
        return receptor_class
    return "unknown"


def classify_all_assets(
    store: LakehouseStore,
    out_json: Path | None = Path("data/exports/hydro_receptors.json"),
) -> dict[str, Any]:
    """Classify all live assets by hydrological receptor and export summary JSON."""
    rows = store.query_df(
        """
        SELECT
            a.asset_uid,
            a.company,
            a.receiving_water,
            a.bathing_water_name,
            a.shellfish_water_name,
            a.wfd_waterbody_id,
            a.wfd_waterbody_name,
            a.ea_latest_year,
            a.ea_latest_spills,
            a.ea_latest_hours,
            a.ea_latest_events
        FROM assets a
        WHERE a.asset_uid NOT LIKE 'southern_water_legacy:%'
        """
    ).to_dicts()

    updates: list[tuple[Any, ...]] = []
    national_counts: dict[str, dict[str, Any]] = {
        rc: {
            "receptor_class": rc,
            "assets": 0,
            "routing_eligible": False,
            "spills_2025": 0,
            "events_2025": 0,
            "hours_2025": 0.0,
        }
        for rc in RECEPTOR_CLASSES
    }
    by_company: dict[str, dict[str, int]] = {}
    non_river_examples: dict[str, list[str]] = {}

    for r in rows:
        rc, eligible = classify_hydro_receptor(
            wfd_id=r.get("wfd_waterbody_id"),
            wfd_name=r.get("wfd_waterbody_name"),
            receiving_water=r.get("receiving_water"),
            bathing_water=r.get("bathing_water_name"),
            shellfish_water=r.get("shellfish_water_name"),
        )
        wt = _map_water_type(rc)
        updates.append((rc, eligible, wt, r["asset_uid"]))

        bucket = national_counts[rc]
        bucket["assets"] += 1
        if eligible:
            bucket["routing_eligible"] = True
        if r.get("ea_latest_year") == 2025:
            bucket["spills_2025"] += int(r.get("ea_latest_spills") or 0)
            bucket["events_2025"] += int(r.get("ea_latest_events") or 0)
            bucket["hours_2025"] += float(r.get("ea_latest_hours") or 0.0)

        comp = str(r["company"])
        comp_map = by_company.setdefault(comp, {})
        comp_map[rc] = comp_map.get(rc, 0) + 1

        if rc in ("groundwater_land", "canal", "lake_reservoir") and r.get("receiving_water"):
            ex_list = non_river_examples.setdefault(rc, [])
            rw = str(r["receiving_water"]).strip()
            if rw and rw not in ex_list and len(ex_list) < 6:
                ex_list.append(rw)

    if updates:
        store.conn.executemany(
            """
            UPDATE assets
            SET hydro_receptor_class = ?,
                hydro_routing_eligible = ?,
                water_type = ?
            WHERE asset_uid = ?
            """,
            updates,
        )

    total = max(1, len(rows))
    breakdown = []
    for rc in RECEPTOR_CLASSES:
        b = national_counts[rc]
        if b["assets"] == 0:
            continue
        breakdown.append(
            {
                "receptor_class": rc,
                "assets": b["assets"],
                "pct": round(b["assets"] / total * 100.0, 2),
                "routing_eligible": b["routing_eligible"],
                "spills_2025": b["spills_2025"],
                "events_2025": b["events_2025"],
                "hours_2025": round(b["hours_2025"], 1),
                "examples": non_river_examples.get(rc, []),
            }
        )
    breakdown.sort(key=lambda x: -x["assets"])

    summary = {
        "total_live_assets": len(rows),
        "routing_eligible_assets": sum(1 for u in updates if u[1]),
        "non_river_inland_assets": sum(
            national_counts[k]["assets"]
            for k in ("groundwater_land", "canal", "lake_reservoir")
        ),
        "breakdown": breakdown,
        "by_company": by_company,
    }

    if out_json is not None:
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    return summary
