"""Dry-day spilling attribution & rainfall-normalized performance metrics."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass(frozen=True)
class RainAttribution:
    rain_24h_mm: float
    rain_48h_mm: float
    api_5: float
    weather_class: str  # dry_day | low_rain | storm | infiltration_tail


def compute_rain_attribution(
    event_start_utc: datetime,
    hourly_rain_mm: dict[datetime, float],
    api_decay_daily: float = 0.85,
) -> RainAttribution:
    """Compute 24h/48h antecedent rainfall, 5-day API, and weather classification."""
    anchor = event_start_utc.replace(minute=0, second=0, microsecond=0)

    rain_24h = sum(
        hourly_rain_mm.get(anchor - timedelta(hours=h), 0.0) for h in range(24)
    )
    rain_48h = sum(
        hourly_rain_mm.get(anchor - timedelta(hours=h), 0.0) for h in range(48)
    )

    api_5 = 0.0
    for day_offset in range(5):
        day_rain = sum(
            hourly_rain_mm.get(anchor - timedelta(hours=day_offset * 24 + h), 0.0)
            for h in range(24)
        )
        api_5 += day_rain * (api_decay_daily**day_offset)

    if rain_24h >= 2.0:
        wclass = "storm"
    elif rain_24h < 0.25 and rain_48h < 0.5:
        wclass = "infiltration_tail" if api_5 >= 10.0 else "dry_day"
    else:
        wclass = "low_rain"

    return RainAttribution(
        rain_24h_mm=round(rain_24h, 2),
        rain_48h_mm=round(rain_48h, 2),
        api_5=round(api_5, 2),
        weather_class=wclass,
    )


def rainfall_normalized_rate(spill_hours: float, total_rain_mm: float) -> float:
    """Compute spill hours per mm of rainfall (flooring rain at 1.0 mm to avoid div-by-zero)."""
    return round(spill_hours / max(total_rain_mm, 1.0), 4)
