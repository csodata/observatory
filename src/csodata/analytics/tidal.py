"""Coastal & estuarine tidal persistence analytics (M2 cycles, ebb/flood, exposure)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from math import pi, sin

M2_TIDAL_PERIOD_HOURS = 12.4206012


@dataclass(frozen=True)
class TidalAssessment:
    tidal_cycles_spanned: float
    tide_phase_at_start: str  # flood | ebb | high_slack | low_slack
    spanned_full_cycle: bool
    exposure_score: float


def _estimate_phase_from_series(
    ts: datetime, tide_series: dict[datetime, float]
) -> str:
    """Classify ebb/flood/slack from 15-min or hourly tide height derivatives."""
    # Find nearest timestamp within +/- 60 mins
    best_t = min(tide_series.keys(), key=lambda t: abs((t - ts).total_seconds()))
    if abs((best_t - ts).total_seconds()) > 3600:
        return "unknown"

    prev_t = best_t - timedelta(minutes=30)
    next_t = best_t + timedelta(minutes=30)
    # Fallback to nearest neighbors if exact 30m offsets absent
    before = [t for t in tide_series if t < best_t and (best_t - t).total_seconds() <= 7200]
    after = [t for t in tide_series if t > best_t and (t - best_t).total_seconds() <= 7200]
    if not before or not after:
        # Try exact keys
        h_prev = tide_series.get(prev_t)
        h_next = tide_series.get(next_t)
        if h_prev is None or h_next is None:
            return "unknown"
        slope = h_next - h_prev
    else:
        t0 = max(before)
        t1 = min(after)
        slope = (tide_series[t1] - tide_series[t0]) / max(
            (t1 - t0).total_seconds() / 3600.0, 0.1
        )

    if abs(slope) < 0.05:
        # Near slack water: distinguish high vs low relative to series median
        vals = sorted(tide_series.values())
        med = vals[len(vals) // 2]
        return "high_slack" if tide_series[best_t] >= med else "low_slack"
    return "flood" if slope > 0 else "ebb"


def assess_tidal_persistence(
    start_utc: datetime,
    end_utc: datetime | None,
    tide_series: dict[datetime, float] | None = None,
    company_claimed_impacting: bool | None = None,
) -> TidalAssessment:
    """Compute M2 tidal cycles spanned and tidal phase for a coastal/estuarine spill."""
    if end_utc is None or end_utc <= start_utc:
        return TidalAssessment(
            tidal_cycles_spanned=0.0,
            tide_phase_at_start="unknown",
            spanned_full_cycle=False,
            exposure_score=0.0,
        )

    dur_hours = (end_utc - start_utc).total_seconds() / 3600.0
    cycles = dur_hours / M2_TIDAL_PERIOD_HOURS

    if tide_series:
        phase = _estimate_phase_from_series(start_utc, tide_series)
    else:
        # Synthetic M2 harmonic fallback anchored at Unix epoch when no gauge data exists
        hours_since_epoch = start_utc.timestamp() / 3600.0
        deriv = sin(2.0 * pi * hours_since_epoch / M2_TIDAL_PERIOD_HOURS + pi / 2.0)
        if abs(deriv) < 0.15:
            val = sin(2.0 * pi * hours_since_epoch / M2_TIDAL_PERIOD_HOURS)
            phase = "high_slack" if val >= 0 else "low_slack"
        else:
            phase = "flood" if deriv > 0 else "ebb"

    # Exposure score rises with cycles spanned and is amplified if claimed "non-impacting"
    base_score = min(1.0, cycles / 2.0)
    if company_claimed_impacting is False and cycles >= 1.0:
        base_score = min(1.0, base_score + 0.25)

    return TidalAssessment(
        tidal_cycles_spanned=round(cycles, 3),
        tide_phase_at_start=phase,
        spanned_full_cycle=cycles >= 1.0,
        exposure_score=round(base_score, 3),
    )
