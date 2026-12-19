"""Tests for EA 12/24h spill counting, dry-day attribution, tidal cycles, and storm blackouts."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from csodata.analytics.audit import compute_ea_12_24_spills, detect_storm_blackouts
from csodata.analytics.dry_day import compute_rain_attribution
from csodata.analytics.tidal import assess_tidal_persistence
from csodata.schema import StatusCode


def test_ea_12_24_hour_worked_examples() -> None:
    t0 = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
    # Two short discharges 4h apart -> within initial 12h block -> 1 spill
    assert compute_ea_12_24_spills([(t0, t0 + timedelta(hours=1)), (t0 + timedelta(hours=4), t0 + timedelta(hours=5))]) == 1

    # Continuous 40h spill -> 12h (1) + 24h (2) + 4h tail in next 24h (3) = 3 spills
    assert compute_ea_12_24_spills([(t0, t0 + timedelta(hours=40))]) == 3

    # Two spills separated by 25h dry gap -> resets -> 2 spills
    assert compute_ea_12_24_spills([(t0, t0 + timedelta(hours=1)), (t0 + timedelta(hours=26), t0 + timedelta(hours=27))]) == 2


def test_dry_day_and_infiltration_tail() -> None:
    t0 = datetime(2026, 7, 15, 8, 0, tzinfo=UTC)
    # Completely dry -> dry_day
    res_dry = compute_rain_attribution(t0, {})
    assert res_dry.weather_class == "dry_day"

    # Heavy rain 3 days ago, dry last 48h -> infiltration_tail
    rain = {t0 - timedelta(hours=72): 25.0}
    res_inf = compute_rain_attribution(t0, rain)
    assert res_inf.weather_class == "infiltration_tail"

    # Heavy rain today -> storm
    res_storm = compute_rain_attribution(t0, {t0 - timedelta(hours=2): 6.5})
    assert res_storm.weather_class == "storm"


def test_tidal_persistence_and_storm_blackout() -> None:
    t0 = datetime(2026, 8, 1, 6, 0, tzinfo=UTC)
    # 25-hour spill spans > 2 M2 tidal cycles (~12.42h each)
    assess = assess_tidal_persistence(
        t0, t0 + timedelta(hours=25), company_claimed_impacting=False
    )
    assert assess.spanned_full_cycle is True
    assert assess.tidal_cycles_spanned > 2.0
    assert assess.exposure_score == 1.0

    blackouts = detect_storm_blackouts(
        [
            {
                "asset_uid": "southern_water:SWS00001",
                "observed_at_utc": t0 + timedelta(minutes=15),
                "status_code": StatusCode.OFFLINE,
            }
        ],
        hourly_rain_mm={t0: 8.2},
        rain_threshold_mm=5.0,
    )
    assert len(blackouts) == 1
