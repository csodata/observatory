"""Tests for ML sensor-health anomaly detection (false positives & false negatives)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from csodata.ml.anomaly import SensorHealthModel


def test_ml_temporal_fit_and_synthetic_fault_detection() -> None:
    t0 = datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
    rows = []
    for i in range(240):
        is_storm = (i % 24) in (10, 11, 12, 13)
        rows.append(
            {
                "timestamp_utc": t0 + timedelta(hours=i),
                "hour_utc": i % 24,
                "rain_1h_mm": 5.0 if is_storm else 0.0,
                "rain_6h_mm": 12.0 if is_storm else 0.0,
                "rain_24h_mm": 15.0 if is_storm else 0.0,
                "api_5": 18.0 if is_storm else 1.0,
                "neighbour_spilling_frac": 0.9 if is_storm else 0.0,
                "is_spilling": 1 if is_storm else 0,
                "status_code": 1 if is_storm else 0,
            }
        )

    model = SensorHealthModel()
    metrics = model.fit_temporal(rows)
    assert metrics["roc_auc"] > 0.9

    # Synthetic false positive: claims spilling with 0 rain and 0 neighbour activity
    fp = model.score_observation(
        {
            "hour_utc": 3,
            "rain_1h_mm": 0.0,
            "rain_6h_mm": 0.0,
            "rain_24h_mm": 0.0,
            "api_5": 0.5,
            "neighbour_spilling_frac": 0.0,
            "is_spilling": 1,
            "status_code": 1,
        }
    )
    assert fp.flag == "suspected_false_positive"
    assert fp.false_positive_risk > 0.8

    # Synthetic false negative: claims NOT spilling during heavy storm when 95% of neighbours spill
    fn = model.score_observation(
        {
            "hour_utc": 12,
            "rain_1h_mm": 6.0,
            "rain_6h_mm": 14.0,
            "rain_24h_mm": 18.0,
            "api_5": 20.0,
            "neighbour_spilling_frac": 0.95,
            "is_spilling": 0,
            "status_code": 0,
        }
    )
    assert fn.flag == "suspected_false_negative"
    assert fn.false_negative_risk > 0.8
