"""Published list of revised discharge times (timestamp_revisions.json and .csv)."""

from __future__ import annotations

import csv
import json
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from csodata.analytics.timestamp_revisions import (
    RULE_VERSION,
    WITHDRAWN,
    combine,
    history_dir,
    read_history,
    scan_revisions,
)
from csodata.storage import LakehouseStore

_FIELDS = [
    "revision_id", "asset_uid", "company", "source_asset_id", "site_name", "permit",
    "receiving_water", "lat", "lon", "kind", "effect", "old_start_utc", "old_end_utc",
    "new_start_utc", "new_end_utc", "duration_change_mins", "previous_poll_utc",
    "observed_at_utc", "reversed_at_utc", "rule_version",
]


def _iso(dt: datetime | None) -> str | None:
    return dt.astimezone(UTC).isoformat(timespec="seconds") if dt else None


def build_timestamp_revisions(store: LakehouseStore, now_utc: datetime) -> dict[str, Any]:
    """Revisions from the stored history and this build's polls, with locations."""
    scan = scan_revisions(store)
    history = combine(read_history(history_dir(store)), scan)
    assets = {
        a["asset_uid"]: a
        for a in store.query_df(
            """
            SELECT asset_uid, company, source_asset_id, site_name, ea_permit_id,
                   receiving_water, lat, lon
            FROM assets WHERE asset_uid NOT LIKE 'southern_water_legacy:%'
            """
        ).to_dicts()
    }

    rows: list[dict[str, Any]] = []
    for r in reversed(history.rows):  # newest first
        a = assets.get(r["asset_uid"], {})
        row = {
            **r,
            "source_asset_id": a.get("source_asset_id") or r["asset_uid"].split(":", 1)[1],
            "site_name": a.get("site_name"),
            "permit": a.get("ea_permit_id"),
            "receiving_water": a.get("receiving_water"),
            "lat": round(float(a["lat"]), 5) if a.get("lat") is not None else None,
            "lon": round(float(a["lon"]), 5) if a.get("lon") is not None else None,
        }
        rows.append({k: _iso(row[k]) if k.endswith("_utc") else row[k] for k in _FIELDS})

    # The rate needs both counts over the same polls, so it covers only the polls
    # held by this build. The list can go back further.
    in_window = {
        (r.asset_uid, r.old_start_utc)
        for r in scan.revisions
        if r.reversed_at_utc is None
        and r.effect != WITHDRAWN
        and scan.first_poll_utc is not None
        and r.old_start_utc >= scan.first_poll_utc
    }
    revised = Counter(uid.split(":", 1)[0] for uid, _ in in_window)
    standing = [r for r in rows if r["reversed_at_utc"] is None]
    effects = Counter((r["company"], r["effect"]) for r in standing)
    monitors = Counter(a["company"] for a in assets.values() if a.get("lat") is not None)
    affected = Counter(c for c, _ in {(r["company"], r["asset_uid"]) for r in standing})

    companies = []
    for company in sorted(monitors):
        n = scan.discharges[company]
        companies.append(
            {
                "company": company,
                "monitors": monitors[company],
                "monitors_revised": affected[company],
                **{e: effects[(company, e)] for e in ("shorter", "longer", "moved", WITHDRAWN)},
                "rate_discharges": n,
                "rate_revised": revised[company],
                "rate_per_1000": round(1000 * revised[company] / n, 1) if n else None,
            }
        )
    return {
        "generated_at_utc": now_utc.isoformat(),
        "rule_version": RULE_VERSION,
        "first_poll_utc": _iso(history.first_poll_utc),
        "last_poll_utc": _iso(history.last_poll_utc),
        "rate_first_poll_utc": _iso(scan.first_poll_utc),
        "rate_last_poll_utc": _iso(scan.last_poll_utc),
        "rate_polls": scan.polls,
        "companies": companies,
        "revisions": rows,
    }


def revisions_by_monitor(bundle: dict[str, Any]) -> dict[str, tuple[int, str]]:
    """Monitor -> (standing revisions, effect of the latest one), for the map file."""
    out: dict[str, tuple[int, str]] = {}
    for r in bundle["revisions"]:
        if r["reversed_at_utc"] is None:
            count, latest = out.get(r["asset_uid"], (0, r["effect"]))
            out[r["asset_uid"]] = (count + 1, latest)
    return out


def write_timestamp_revisions(bundle: dict[str, Any], out_dir: Path) -> dict[str, str]:
    json_path = out_dir / "timestamp_revisions.json"
    json_path.write_text(json.dumps(bundle, separators=(",", ":")), encoding="utf-8")
    csv_path = out_dir / "timestamp_revisions.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=_FIELDS)
        writer.writeheader()
        writer.writerows(bundle["revisions"])
    return {
        "timestamp_revisions_json": str(json_path),
        "timestamp_revisions_csv": str(csv_path),
    }
