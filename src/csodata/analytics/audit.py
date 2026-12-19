"""Regulatory forensic audits: EA 12/24-hour spill blocks, annual reconciliation, blackouts."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from csodata.schema import StatusCode


def compute_ea_12_24_spills(intervals: list[tuple[datetime, datetime]]) -> int:
    """Compute official Environment Agency 12/24-hour spill block count.

    Rules (EA EDM methodology):
    1. First discharge starts a 12-hour block -> counts as 1 spill.
    2. Any discharge activity in the subsequent 24-hour block(s) counts as +1 spill per block.
    3. Counting resets only after a full continuous 24-hour period with zero discharge.
    """
    if not intervals:
        return 0

    cleaned = sorted((s, e if e > s else s) for s, e in intervals)
    # Merge overlapping intervals first
    merged: list[tuple[datetime, datetime]] = []
    for s, e in cleaned:
        if not merged or s > merged[-1][1]:
            merged.append((s, e))
        else:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))

    spill_count = 0
    block_end: datetime | None = None
    last_activity_end: datetime | None = None

    for s, e in merged:
        if block_end is None:
            # Start new 12h block
            spill_count += 1
            block_end = s + timedelta(hours=12)
            last_activity_end = e
        else:
            # Check if there has been >= 24h of zero discharge since last_activity_end
            assert last_activity_end is not None
            if s - last_activity_end >= timedelta(hours=24):
                # Reset: start new 12h block
                spill_count += 1
                block_end = s + timedelta(hours=12)
            elif s >= block_end:
                # Advance in 24h blocks until we cover s
                while s >= block_end:
                    spill_count += 1
                    block_end += timedelta(hours=24)

            last_activity_end = max(last_activity_end, e)

        # Now cover the tail of [s, e] if e extends past current block_end
        while block_end is not None and e > block_end:
            spill_count += 1
            block_end += timedelta(hours=24)

    return spill_count


@dataclass(frozen=True)
class ReconciliationRow:
    asset_uid: str
    live_raw_events: int
    live_ea_12_24_spills: int
    live_hours: float
    annual_return_spills: int
    annual_return_hours: float
    delta_spills: int
    delta_hours: float


def reconcile_live_vs_annual(
    live_summary: dict[str, dict[str, Any]],
    annual_returns: dict[str, dict[str, Any]],
) -> list[ReconciliationRow]:
    """Compare reconstructed live spill counts/hours against EA EDM Annual Returns."""
    all_assets = sorted(set(live_summary.keys()) | set(annual_returns.keys()))
    rows: list[ReconciliationRow] = []
    for uid in all_assets:
        live = live_summary.get(uid, {})
        ann = annual_returns.get(uid, {})
        l_ea = int(live.get("ea_12_24_spills", 0))
        l_hrs = float(live.get("hours", 0.0))
        a_spills = int(ann.get("spills", 0))
        a_hrs = float(ann.get("hours", 0.0))
        rows.append(
            ReconciliationRow(
                asset_uid=uid,
                live_raw_events=int(live.get("raw_events", 0)),
                live_ea_12_24_spills=l_ea,
                live_hours=round(l_hrs, 2),
                annual_return_spills=a_spills,
                annual_return_hours=round(a_hrs, 2),
                delta_spills=l_ea - a_spills,
                delta_hours=round(l_hrs - a_hrs, 2),
            )
        )
    return rows


def detect_storm_blackouts(
    observations: list[dict[str, Any]],
    hourly_rain_mm: dict[datetime, float],
    rain_threshold_mm: float = 5.0,
) -> list[dict[str, Any]]:
    """Flag OFFLINE (-1) observations occurring during heavy rainfall hours (false-negative risk)."""
    blackouts: list[dict[str, Any]] = []
    for obs in observations:
        if int(obs["status_code"]) != StatusCode.OFFLINE:
            continue
        ts: datetime = obs["observed_at_utc"]
        hour_key = ts.replace(minute=0, second=0, microsecond=0)
        rain = hourly_rain_mm.get(hour_key, 0.0)
        if rain >= rain_threshold_mm:
            blackouts.append(
                {
                    "asset_uid": obs["asset_uid"],
                    "observed_at_utc": ts,
                    "hour_rain_mm": round(rain, 2),
                    "reason": "offline_during_heavy_rain",
                }
            )
    return blackouts
