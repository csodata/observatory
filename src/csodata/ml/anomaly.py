"""Interpretable rainfall-response ML engine for false-positive & false-negative scoring."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from math import cos, pi, sin
from pathlib import Path
from typing import Any

import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import brier_score_loss, roc_auc_score

from csodata.analytics.dry_day import compute_rain_attribution
from csodata.ingest.environment import fetch_open_meteo_hourly
from csodata.schema import ensure_utc

FEATURE_NAMES = [
    "rain_1h_mm",
    "rain_6h_mm",
    "rain_24h_mm",
    "api_5",
    "hour_sin",
    "hour_cos",
    "neighbour_spilling_frac",
]


def build_feature_matrix(rows: list[dict[str, Any]]) -> np.ndarray:
    """Build deterministic feature matrix from hourly observation records."""
    feats = []
    for r in rows:
        hour = float(r.get("hour_utc", 0))
        angle = 2.0 * pi * hour / 24.0
        feats.append(
            [
                float(r.get("rain_1h_mm", 0.0)),
                float(r.get("rain_6h_mm", 0.0)),
                float(r.get("rain_24h_mm", 0.0)),
                float(r.get("api_5", 0.0)),
                sin(angle),
                cos(angle),
                float(r.get("neighbour_spilling_frac", 0.0)),
            ]
        )
    return np.asarray(feats, dtype=np.float64)


@dataclass
class AnomalyScores:
    false_positive_risk: float
    false_negative_risk: float
    flag: str  # normal | suspected_false_positive | suspected_false_negative


class SensorHealthModel:
    """Calibrated rainfall-response baseline with temporal train/test validation."""

    def __init__(self, max_iter: int = 80, random_state: int = 42) -> None:
        self.clf = HistGradientBoostingClassifier(
            max_iter=max_iter,
            max_depth=4,
            learning_rate=0.08,
            random_state=random_state,
        )
        self.is_fitted = False
        self.validation_metrics: dict[str, float] = {}

    def fit_temporal(
        self, rows: list[dict[str, Any]], train_frac: float = 0.75
    ) -> dict[str, float]:
        """Train on earlier chronological rows and evaluate on held-out later rows."""
        ordered = sorted(rows, key=lambda r: r["timestamp_utc"])
        split = max(1, int(len(ordered) * train_frac))
        train_rows = ordered[:split]
        test_rows = ordered[split:]

        x_train = build_feature_matrix(train_rows)
        y_train = np.asarray([int(r["is_spilling"]) for r in train_rows], dtype=np.int32)
        self.clf.fit(x_train, y_train)
        self.is_fitted = True

        metrics: dict[str, float] = {}
        if test_rows:
            x_test = build_feature_matrix(test_rows)
            y_test = np.asarray([int(r["is_spilling"]) for r in test_rows], dtype=np.int32)
            probs = self.clf.predict_proba(x_test)[:, 1]
            metrics["brier"] = round(float(brier_score_loss(y_test, probs)), 4)
            if len(np.unique(y_test)) > 1:
                metrics["roc_auc"] = round(float(roc_auc_score(y_test, probs)), 4)
        self.validation_metrics = metrics
        return metrics

    def score_observation(self, row: dict[str, Any]) -> AnomalyScores:
        """Score a single observation for false-positive or false-negative anomaly risk."""
        if not self.is_fitted:
            raise RuntimeError("SensorHealthModel must be fitted before scoring")

        x = build_feature_matrix([row])
        p_spill = float(self.clf.predict_proba(x)[0, 1])
        reported_spilling = int(row.get("is_spilling", 0)) == 1
        reported_offline = int(row.get("status_code", 0)) == -1
        rain_24h = float(row.get("rain_24h_mm", 0.0))
        nbr_frac = float(row.get("neighbour_spilling_frac", 0.0))

        fp_risk = 0.0
        fn_risk = 0.0
        flag = "normal"

        if reported_spilling:
            if p_spill < 0.15 and rain_24h < 0.25:
                fp_risk = round(1.0 - p_spill, 4)
                flag = "suspected_false_positive"
        else:
            if (p_spill > 0.80 and nbr_frac >= 0.5) or (reported_offline and rain_24h >= 5.0):
                fn_risk = round(max(p_spill, nbr_frac), 4)
                flag = "suspected_false_negative"

        return AnomalyScores(
            false_positive_risk=fp_risk,
            false_negative_risk=fn_risk,
            flag=flag,
        )


async def train_and_score_company(
    store: Any,
    company: str = "thames_water",
    days: int = 14,
    max_assets: int = 40,
    out_json: Path | None = Path("data/exports/anomaly_report.json"),
) -> dict[str, Any]:
    """Build hourly panel from real spill_events + rainfall, fit SensorHealthModel, and score."""
    import httpx

    events_df = store.query_df(
        """
        SELECT e.event_uid, e.asset_uid, e.start_utc, e.end_utc, a.lat, a.lon, a.site_name
        FROM spill_events e
        JOIN assets a ON e.asset_uid = a.asset_uid
        WHERE a.company = ?
          AND e.event_uid NOT LIKE 'legacy_beachbuoy:%'
        """,
        [company],
    )
    if events_df.is_empty():
        raise ValueError(f"No live/backfilled spill_events found for company={company}")

    events = events_df.to_dicts()
    now = datetime.now(UTC)
    # Determine actual event time span so multi-month backfills cover all storms
    ev_starts = [ensure_utc(ev["start_utc"]) for ev in events if ev.get("start_utc") is not None]
    min_ev = min(ev_starts) if ev_starts else now - timedelta(days=days)
    window_start = max(
        min_ev.replace(minute=0, second=0, microsecond=0),
        (now - timedelta(days=days)).replace(minute=0, second=0, microsecond=0),
    )
    window_end = now.replace(minute=0, second=0, microsecond=0)

    # Top active assets in window
    counts: dict[str, int] = {}
    asset_names: dict[str, str] = {}
    asset_coords: dict[str, tuple[float, float]] = {}
    lats: list[float] = []
    lons: list[float] = []
    for ev in events:
        uid = ev["asset_uid"]
        counts[uid] = counts.get(uid, 0) + 1
        asset_names[uid] = ev.get("site_name") or uid
        if ev.get("lat") is not None and ev.get("lon") is not None:
            lat_f, lon_f = float(ev["lat"]), float(ev["lon"])
            asset_coords[uid] = (lat_f, lon_f)
            lats.append(lat_f)
            lons.append(lon_f)

    top_assets = [
        uid for uid, _ in sorted(counts.items(), key=lambda kv: -kv[1])[:max_assets]
    ]
    mlat = sum(lats) / len(lats) if lats else 51.50
    mlon = sum(lons) / len(lons) if lons else -0.45

    # Fetch up to 4 spatial grid cells across the company region
    grid_pts: dict[str, tuple[float, float]] = {}
    for uid in top_assets:
        if uid in asset_coords:
            la, lo = asset_coords[uid]
            gk = f"grid_{int(round(la))}_{int(round(lo))}"
            grid_pts.setdefault(gk, (float(round(la)), float(round(lo))))
    if not grid_pts:
        grid_pts[f"{company}_centroid"] = (mlat, mlon)
    grid_list = list(grid_pts.items())[:4]

    start_d = (window_start - timedelta(days=5)).strftime("%Y-%m-%d")
    end_d = window_end.strftime("%Y-%m-%d")
    rain_by_grid: dict[str, dict[datetime, float]] = {}
    async with httpx.AsyncClient(timeout=45.0, follow_redirects=True) as client:
        for gk, (gla, glo) in grid_list:
            meteo = await fetch_open_meteo_hourly(
                client,
                station_id=gk,
                lat=gla,
                lon=glo,
                start_date=start_d,
                end_date=end_d,
                archive=True,
            )
            rain_by_grid[gk] = {
                m.timestamp_utc: m.value for m in meteo if m.parameter == "rainfall_mm"
            }

    # Build hourly intervals per asset
    asset_intervals: dict[str, list[tuple[datetime, datetime]]] = {u: [] for u in top_assets}
    for ev in events:
        uid = ev["asset_uid"]
        if uid not in asset_intervals:
            continue
        s = ensure_utc(ev["start_utc"])
        e = ensure_utc(ev["end_utc"]) or now
        if s is not None:
            asset_intervals[uid].append((s, e))

    hours: list[datetime] = []
    cur = window_start
    while cur <= window_end:
        hours.append(cur)
        cur += timedelta(hours=1)

    # Precompute hourly rainfall features per grid cell
    rain_feats_by_grid: dict[str, dict[datetime, tuple[float, float, float, float]]] = {}
    for gk, r_series in rain_by_grid.items():
        feats_map: dict[datetime, tuple[float, float, float, float]] = {}
        for h in hours:
            r1 = r_series.get(h, 0.0)
            r6 = sum(r_series.get(h - timedelta(hours=k), 0.0) for k in range(6))
            attr = compute_rain_attribution(h, r_series)
            feats_map[h] = (r1, r6, attr.rain_24h_mm, attr.api_5)
        rain_feats_by_grid[gk] = feats_map
    default_feats = next(iter(rain_feats_by_grid.values()), {})

    active_by_hour: dict[datetime, set[str]] = {h: set() for h in hours}
    for uid, ivs in asset_intervals.items():
        for h in hours:
            h_end = h + timedelta(hours=1)
            if any(s < h_end and e > h for s, e in ivs):
                active_by_hour[h].add(uid)

    panel_rows: list[dict[str, Any]] = []
    n_assets = max(1, len(top_assets) - 1)
    for uid in top_assets:
        if uid in asset_coords:
            la, lo = asset_coords[uid]
            gk = f"grid_{int(round(la))}_{int(round(lo))}"
        else:
            gk = ""
        feats_map = rain_feats_by_grid.get(gk, default_feats)
        for h in hours:
            r1, r6, r24, api5 = feats_map.get(h, (0.0, 0.0, 0.0, 0.0))
            is_spilling = 1 if uid in active_by_hour[h] else 0
            other_active = len(active_by_hour[h]) - is_spilling
            panel_rows.append(
                {
                    "asset_uid": uid,
                    "site_name": asset_names[uid],
                    "timestamp_utc": h,
                    "hour_utc": h.hour,
                    "rain_1h_mm": r1,
                    "rain_6h_mm": r6,
                    "rain_24h_mm": r24,
                    "api_5": api5,
                    "neighbour_spilling_frac": other_active / n_assets,
                    "is_spilling": is_spilling,
                    "status_code": is_spilling,
                }
            )

    model = SensorHealthModel()
    metrics = model.fit_temporal(panel_rows, train_frac=0.75)

    fp_hits: dict[str, int] = {}
    fn_hits: dict[str, int] = {}
    for row in panel_rows:
        sc = model.score_observation(row)
        if sc.flag == "suspected_false_positive":
            fp_hits[row["asset_uid"]] = fp_hits.get(row["asset_uid"], 0) + 1
        elif sc.flag == "suspected_false_negative":
            fn_hits[row["asset_uid"]] = fn_hits.get(row["asset_uid"], 0) + 1

    # Persist asset-level max FP risk onto spill_events for this company
    for uid, cnt in fp_hits.items():
        risk = round(min(1.0, cnt / 24.0), 3)
        store.conn.execute(
            "UPDATE spill_events SET false_positive_score = ? WHERE asset_uid = ?",
            [risk, uid],
        )

    report = {
        "company": company,
        "days": days,
        "trained_at_utc": now.isoformat(),
        "assets_modeled": len(top_assets),
        "panel_rows": len(panel_rows),
        "validation_metrics": metrics,
        "suspected_false_positive_hours": sum(fp_hits.values()),
        "suspected_false_negative_hours": sum(fn_hits.values()),
        "top_suspected_false_positives": [
            {"asset_uid": u, "site_name": asset_names[u], "flagged_hours": c}
            for u, c in sorted(fp_hits.items(), key=lambda kv: -kv[1])[:10]
        ],
        "top_suspected_false_negatives": [
            {"asset_uid": u, "site_name": asset_names[u], "flagged_hours": c}
            for u, c in sorted(fn_hits.items(), key=lambda kv: -kv[1])[:10]
        ],
    }
    if out_json is not None:
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report
