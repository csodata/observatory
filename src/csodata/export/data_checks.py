"""Counts behind the "How the data is checked" panel (data_checks.json).

Each check describes a rule applied while building the site and reports what
it found in this build, so readers can see how often a correction applies
rather than take it on trust.
"""

from __future__ import annotations

import json
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from csodata.export.annual_returns import AnnualReturnIndex
from csodata.export.constituency_names import (
    ConstituencyResolver,
    is_england_suffixed,
    senedd_2026_for,
)
from csodata.ingest.bathing_waters import OfficialWaters
from csodata.ingest.protected_waters import split_water_names
from csodata.storage import LakehouseStore


def build_data_checks(
    store: LakehouseStore, out_dir: Path, now_utc: datetime, official: OfficialWaters
) -> dict[str, Any]:
    assets = store.query_df(
        """
        SELECT asset_uid, company, source_asset_id, ea_permit_id, constituency,
               bathing_water_name, shellfish_water_name
        FROM assets
        WHERE asset_uid NOT LIKE 'southern_water_legacy:%'
          AND lat IS NOT NULL AND lon IS NOT NULL
        """
    ).to_dicts()
    returns = AnnualReturnIndex(
        store.query_df(
            "SELECT unique_id, permit_ref, annual_return_year FROM ea_annual_returns"
        ).to_dicts()
    )

    # 1. Annual-return matching
    by_id = by_permit = ambiguous = none = 0
    ambiguous_by_company: Counter[str] = Counter()
    for a in assets:
        src, permit = str(a["source_asset_id"]), a.get("ea_permit_id")
        uid = returns.unique_id_for(src, permit)
        if uid == src:
            by_id += 1
        elif uid:
            by_permit += 1
        elif returns.is_shared(permit):
            ambiguous += 1
            ambiguous_by_company[a["company"]] += 1
        else:
            none += 1

    # Records held for each year, to compare with the count each source publishes.
    records_by_year: dict[str, dict[str, int]] = {}
    for year, source, n in store.conn.execute(
        """
        SELECT annual_return_year, source_dataset, COUNT(*) FROM ea_annual_returns
        GROUP BY ALL ORDER BY annual_return_year, source_dataset
        """
    ).fetchall():
        records_by_year.setdefault(str(year), {})[str(source)] = int(n)

    # 2. Constituency names and nations
    resolver = ConstituencyResolver((a.get("constituency"), a.get("company")) for a in assets)
    suffix_stripped = plain_in_england = pre_2024 = senedd_assigned = 0
    pre_2024_names: set[str] = set()
    for a in assets:
        raw = a.get("constituency")
        if not raw:
            continue
        name, nation, current = resolver.resolve(raw)
        if is_england_suffixed(raw):
            suffix_stripped += 1
        elif nation == "England":
            plain_in_england += 1
        if not current:
            pre_2024 += 1
            pre_2024_names.add(name)
        if current and nation == "Wales" and senedd_2026_for(name):
            senedd_assigned += 1

    # 3. Designated waters listed together in one field
    bathing = [official.split(a.get("bathing_water_name")) for a in assets]
    multi_water = sum(
        1
        for names, a in zip(bathing, assets, strict=True)
        if len(names) > 1 or len(split_water_names(a.get("shellfish_water_name"))) > 1
    )
    bathing_names = {name for names in bathing for name in names}

    # 4. Observation time and polling history
    obs = store.query_df(
        "SELECT MIN(observed_at_utc) AS first, MAX(observed_at_utc) AS last, "
        "COUNT(DISTINCT observed_at_utc) AS polls FROM monitor_observations"
    ).to_dicts()[0]
    missing_by_company = {
        r["company"]: r["monitors"]
        for r in store.query_df(
            """
            SELECT a.company, COUNT(*) AS monitors
            FROM assets a
            JOIN latest_status s ON a.asset_uid = s.asset_uid
            WHERE NOT s.in_latest_poll
              AND a.asset_uid NOT LIKE 'southern_water_legacy:%'
              AND a.lat IS NOT NULL AND a.lon IS NOT NULL
            GROUP BY a.company
            ORDER BY monitors DESC, a.company
            """
        ).to_dicts()
    }

    # 5. Coastal plume model checks, from the transport bundle header
    plume: dict[str, Any] = {}
    tl_path = out_dir / "transport_timeline.json"
    if tl_path.exists():
        try:
            tl = json.loads(tl_path.read_text(encoding="utf-8"))
            plume = {
                k: tl.get(k)
                for k in ("land_cells_nonzero", "forcing_tier", "mask_source", "shoreline_contacts", "unplaceable_sources")
                if k in tl
            }
        except (OSError, ValueError):
            plume = {}

    def iso(v: Any) -> str | None:
        return v.isoformat() if isinstance(v, datetime) else None

    return {
        "generated_at_utc": now_utc.isoformat(),
        "monitors": len(assets),
        "annual_return_matching": {
            "by_feed_id": by_id,
            "by_unique_permit": by_permit,
            "not_matched_shared_permit": ambiguous,
            "not_matched_shared_permit_by_company": dict(ambiguous_by_company),
            "not_matched_other": none,
        },
        "annual_return_records": records_by_year,
        "constituencies": {
            "ons_suffix_removed": suffix_stripped,
            "plain_name_in_england": plain_in_england,
            "pre_2024_name_monitors": pre_2024,
            "pre_2024_names": len(pre_2024_names),
            "senedd_2026_assigned": senedd_assigned,
        },
        "designated_waters": {
            "monitors_listing_several_waters": multi_water,
            "official_lists_held": official.complete,
            "bathing_names": len(bathing_names),
            "bathing_names_unlisted": sorted(n for n in bathing_names if official.is_unlisted(n)),
        },
        "observation": {
            "first_poll_utc": iso(obs.get("first")),
            "latest_poll_utc": iso(obs.get("last")),
            "polls": int(obs.get("polls") or 0),
            "monitors_missing": sum(missing_by_company.values()),
            "monitors_missing_by_company": missing_by_company,
        },
        "plume_model": plume,
    }
