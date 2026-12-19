"""BST/GMT-safe diurnal profiler for CSO spill events.

Separates:
- Status categories (Genuine, Not Genuine, Under Review, All)
- Event onset time (when spills start) vs active spill minutes
- Short/medium spills (<24h) vs long/multi-day spills (>=24h)

Uses exact interval projection across local timezone boundaries rather than
naive modulo-1440 wrapping or O(N * duration) minute loops.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

UK_TZ = ZoneInfo("Europe/London")


@dataclass(frozen=True)
class DiurnalBin:
    bin_index: int
    label: str
    onset_count: int
    active_minutes: float


def _project_interval_to_bins(
    start_local: datetime,
    end_local: datetime,
    bin_minutes: int,
    active_bins: list[float],
) -> None:
    """Add active minutes from [start_local, end_local) into local clock-of-day bins."""
    if end_local <= start_local:
        return

    num_bins = len(active_bins)
    # Walk day-by-day in local wall-clock time? Better: walk in UTC/epoch or bin steps
    # using local time at each segment boundary so DST 23h/25h days are exact!
    tz = start_local.tzinfo or UK_TZ
    cur_utc = start_local.astimezone(ZoneInfo("UTC"))
    end_utc = end_local.astimezone(ZoneInfo("UTC"))

    while cur_utc < end_utc:
        cur_local = cur_utc.astimezone(tz)
        minute_of_day = cur_local.hour * 60 + cur_local.minute + cur_local.second / 60.0
        bin_idx = int(minute_of_day // bin_minutes) % num_bins
        mins_into_bin = minute_of_day - (bin_idx * bin_minutes)
        mins_left_in_bin = bin_minutes - mins_into_bin
        remaining_total = (end_utc - cur_utc).total_seconds() / 60.0
        step_mins = min(mins_left_in_bin, remaining_total)
        if step_mins <= 0:
            # Guard against sub-second float edge
            step_mins = min(remaining_total, 1e-6)
        active_bins[bin_idx] += step_mins
        cur_utc += timedelta(minutes=step_mins)


def compute_diurnal_profiles(
    events: list[dict[str, Any]],
    bin_minutes: int = 60,
    tz_name: str = "Europe/London",
    include_non_positive: bool = False,
) -> dict[str, dict[str, list[DiurnalBin]]]:
    """Compute stratified diurnal profiles across status and duration classes.

    Returns nested dict:
      profiles[status_group][duration_bucket] -> list[DiurnalBin]
    where:
      status_group in {"All", "Genuine", "Not Genuine", "Under Review", ...}
      duration_bucket in {"all_durations", "under_24h", "over_or_equal_24h"}
    """
    if 1440 % bin_minutes != 0:
        raise ValueError(f"bin_minutes must divide 1440 evenly, got {bin_minutes}")

    tz = ZoneInfo(tz_name)
    num_bins = 1440 // bin_minutes
    labels = [
        f"{(i * bin_minutes) // 60:02d}{(i * bin_minutes) % 60:02d}"
        for i in range(num_bins)
    ]

    statuses = sorted({str(e.get("status_current") or "Unverified") for e in events})
    status_groups = ["All", *statuses]
    duration_buckets = ["all_durations", "under_24h", "over_or_equal_24h"]

    onsets: dict[str, dict[str, list[int]]] = {
        sg: {db: [0] * num_bins for db in duration_buckets}
        for sg in status_groups
    }
    actives: dict[str, dict[str, list[float]]] = {
        sg: {db: [0.0] * num_bins for db in duration_buckets}
        for sg in status_groups
    }

    for ev in events:
        start_dt: datetime | None = ev.get("start_utc")
        end_dt: datetime | None = ev.get("end_utc")
        dur_mins: float | None = ev.get("duration_mins")
        if start_dt is None:
            continue

        if end_dt is None and dur_mins is not None and dur_mins > 0:
            end_dt = start_dt + timedelta(minutes=float(dur_mins))
        if end_dt is None:
            continue

        actual_mins = (end_dt - start_dt).total_seconds() / 60.0
        if not include_non_positive and actual_mins <= 0:
            continue

        start_local = start_dt.astimezone(tz)
        end_local = end_dt.astimezone(tz)
        onset_minute = start_local.hour * 60 + start_local.minute
        onset_bin = (onset_minute // bin_minutes) % num_bins

        st = str(ev.get("status_current") or "Unverified")
        dur_key = "under_24h" if actual_mins < 1440.0 else "over_or_equal_24h"

        # Add to tmp bins once, then accumulate into All + specific status
        tmp_active = [0.0] * num_bins
        if actual_mins > 0:
            _project_interval_to_bins(start_local, end_local, bin_minutes, tmp_active)

        for sg in ("All", st):
            for db in ("all_durations", dur_key):
                onsets[sg][db][onset_bin] += 1
                if actual_mins > 0:
                    target = actives[sg][db]
                    for idx in range(num_bins):
                        target[idx] += tmp_active[idx]

    result: dict[str, dict[str, list[DiurnalBin]]] = {}
    for sg in status_groups:
        result[sg] = {}
        for db in duration_buckets:
            result[sg][db] = [
                DiurnalBin(
                    bin_index=i,
                    label=labels[i],
                    onset_count=onsets[sg][db][i],
                    active_minutes=round(actives[sg][db][i], 2),
                )
                for i in range(num_bins)
            ]
    return result
