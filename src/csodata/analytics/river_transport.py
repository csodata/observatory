"""Multi-spill 1D river advection-dispersion-decay & annual catchment rollup (Phase 3)."""

from __future__ import annotations

import json
import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np
from scipy.spatial import cKDTree
from scipy.special import erf

from csodata.geo import wgs84_to_osgb
from csodata.ingest.rivers import estimate_reach_velocity_ms
from csodata.schema import EnvMeasurement, ensure_utc
from csodata.storage import LakehouseStore

BACTERIA_T90_HOURS = 24.0
BACTERIA_K_PER_HOUR = math.log(10.0) / BACTERIA_T90_HOURS  # ~0.09594 h^-1

# Spill water released more than this long before the window start is not routed.
ROUTING_LOOKBACK_HOURS = 96.0
# Each spill is split into release parcels at most this long, and at most this many.
PARCEL_MIN_HOURS = 0.5
PARCEL_MAX_COUNT = 320
# Arrival-time histogram resolution (hours) before Gaussian dispersion is applied.
FINE_STEP_HOURS = 0.25
# Gauge-to-estimate flow ratios are clipped to this range, as for single readings.
GAUGE_RATIO_MIN = 0.2
GAUGE_RATIO_MAX = 8.0

FLOW_MODE_MULTIPLIER = {
    "low_flow": 0.5,
    "gauged": 1.0,
    "storm_flow": 2.0,
}


@dataclass(frozen=True)
class RiverTransportResult:
    timestamps: list[str]
    reach_bact: dict[str, list[float]]
    reach_pers: dict[str, list[float]]
    reach_spillers: dict[str, list[int]]
    reach_cum_pers: dict[str, list[float]]
    reach_contributors: dict[str, list[dict[str, Any]]]
    mouth_fluxes: dict[str, dict[str, Any]]
    annual_2025: dict[str, dict[str, Any]]
    top_basins: list[dict[str, Any]]
    gauges_matched: int
    events_modeled: int
    # Gauges whose readings span at least 6 h of the run, so flow varies hour by hour.
    gauges_with_history: int = 0


@dataclass
class FlowField:
    """Hourly river discharge per link, from a static estimate and gauge ratios.

    ``q_base`` is the ungauged estimate per link (m3/s). ``basin_factor`` holds, per
    basin with gauges, the median gauge-to-estimate ratio on an hourly grid whose
    first point is ``grid_h0`` hours after the window start. Links in basins without
    gauges keep their estimate. Times outside the grid hold the nearest value.
    """

    q_base: np.ndarray
    lengths_m: np.ndarray
    forms: list[str | None]
    basin_ids: list[str | None]
    grid_h0: float
    basin_factor: dict[str, np.ndarray]
    gauges_matched: int
    gauges_with_history: int

    def _factor(self, link: int, t_h: np.ndarray) -> np.ndarray:
        bid = self.basin_ids[link]
        f = self.basin_factor.get(bid) if bid else None
        if f is None:
            return np.ones_like(t_h)
        if f.size == 1:
            return np.full_like(t_h, float(f[0]))
        return np.interp(t_h - self.grid_h0, np.arange(f.size, dtype=float), f)

    def is_steady(self, link: int) -> bool:
        bid = self.basin_ids[link]
        f = self.basin_factor.get(bid) if bid else None
        return f is None or f.size == 1 or float(np.ptp(f)) < 1e-9

    def discharge(self, link: int, t_h: np.ndarray) -> np.ndarray:
        """Discharge (m3/s) on a link at times t_h (hours after the window start)."""
        q = self.q_base[link] * self._factor(link, t_h)
        if self.basin_ids[link] in self.basin_factor:
            q = np.clip(q, 0.05, 500.0)
        return q

    def reference_discharge(self, link: int) -> float:
        """Time-median discharge, used for dilution between links."""
        bid = self.basin_ids[link]
        f = self.basin_factor.get(bid) if bid else None
        if f is None:
            return float(self.q_base[link])
        return float(np.clip(self.q_base[link] * float(np.median(f)), 0.05, 500.0))

    def travel_hours(self, link: int, t_h: np.ndarray) -> np.ndarray:
        """Hours to traverse a whole link for water entering it at times t_h."""
        v = np.asarray(
            estimate_reach_velocity_ms(self.discharge(link, t_h), self.forms[link]), dtype=float
        )
        return (self.lengths_m[link] / v) / 3600.0


def build_flow_field(
    links: list[dict[str, Any]],
    flow_readings: list[EnvMeasurement],
    t_start: datetime,
    grid_h0: float,
    grid_h1: float,
    flow_mode: str = "gauged",
) -> FlowField:
    """Estimate each link's discharge and scale it hour by hour from EA flow gauges.

    Each gauge is snapped to the nearest link midpoint within 600 m. Its readings are
    interpolated onto an hourly grid from ``grid_h0`` to ``grid_h1`` (hours after
    ``t_start``), holding the first and last values beyond them, and divided by that
    link's ungauged estimate. A basin's factor for each hour is the median over its
    gauges. With only one reading per gauge the factor is constant, which is the
    previous static behaviour.
    """
    n = len(links)
    mult = FLOW_MODE_MULTIPLIER.get(flow_mode, 1.0)
    up_lens = np.array(
        [max(100.0, float(lk.get("upstream_length_m") or lk["length_m"])) for lk in links],
        dtype=float,
    )
    lengths = np.array([max(1.0, float(lk["length_m"])) for lk in links], dtype=float)
    # Default ungauged discharge scaled from upstream cumulative river length
    q_base = np.clip(0.00012 * (up_lens ** 0.95) * mult, 0.08, 120.0)
    forms = [lk.get("form") for lk in links]
    basin_ids = [str(lk["basin_id"]) if lk.get("basin_id") else None for lk in links]

    grid = np.arange(grid_h0, grid_h1 + 1.0, 1.0)
    gauges_matched = 0
    gauges_with_history = 0
    basin_ratios: dict[str, list[np.ndarray]] = defaultdict(list)

    by_station: dict[str, list[EnvMeasurement]] = defaultdict(list)
    for m in flow_readings:
        if m.lat is None or m.lon is None or m.value <= 0.0:
            continue
        by_station[m.station_id].append(m)

    if by_station and n:
        pts = np.array(
            [
                [
                    (float(lk["se"]) + float(lk["ee"])) * 0.5,
                    (float(lk["sn"]) + float(lk["en"])) * 0.5,
                ]
                for lk in links
            ],
            dtype=float,
        )
        tree = cKDTree(pts)
        for readings in by_station.values():
            ref = readings[0]
            ge, gn = wgs84_to_osgb(ref.lat, ref.lon)
            if ge is None or gn is None:
                continue
            dist, idx = tree.query([ge, gn], distance_upper_bound=600.0)
            if not np.isfinite(dist) or idx >= n:
                continue
            bid = basin_ids[idx]
            if not bid:
                continue
            gauges_matched += 1
            pairs = sorted(
                (
                    ((ensure_utc(m.timestamp_utc) or t_start) - t_start).total_seconds() / 3600.0,
                    float(m.value),
                )
                for m in readings
            )
            t_obs = np.array([p[0] for p in pairs], dtype=float)
            q_obs = np.array([p[1] for p in pairs], dtype=float)
            ratio = np.clip(q_obs / max(0.05, float(q_base[idx])), GAUGE_RATIO_MIN, GAUGE_RATIO_MAX)
            if t_obs.size == 1 or float(t_obs[-1] - t_obs[0]) < 6.0:
                basin_ratios[bid].append(np.full(1, float(np.median(ratio))))
                continue
            gauges_with_history += 1
            basin_ratios[bid].append(np.interp(grid, t_obs, ratio))

    basin_factor: dict[str, np.ndarray] = {}
    for bid, series in basin_ratios.items():
        if all(s.size == 1 for s in series):
            basin_factor[bid] = np.array([float(np.median([s[0] for s in series]))])
        else:
            stacked = np.vstack([np.broadcast_to(s, grid.shape) for s in series])
            basin_factor[bid] = np.median(stacked, axis=0)

    return FlowField(
        q_base=q_base,
        lengths_m=lengths,
        forms=forms,
        basin_ids=basin_ids,
        grid_h0=float(grid_h0),
        basin_factor=basin_factor,
        gauges_matched=gauges_matched,
        gauges_with_history=gauges_with_history,
    )


_KERNEL_CACHE: dict[int, np.ndarray] = {}


def _gaussian_kernel(sigma_h: float) -> np.ndarray:
    """Normalised Gaussian on the fine grid, cached by sigma in 0.05 h steps."""
    key = max(1, int(round(sigma_h / 0.05)))
    k = _KERNEL_CACHE.get(key)
    if k is None:
        sig = key * 0.05
        half = int(math.ceil(4.0 * sig / FINE_STEP_HOURS))
        x = np.arange(-half, half + 1, dtype=float) * FINE_STEP_HOURS
        k = np.exp(-0.5 * (x / sig) ** 2)
        k /= k.sum()
        _KERNEL_CACHE[key] = k
    return k


def _parcel_series(
    arrive_h: np.ndarray,
    weights: np.ndarray,
    sigma_h: float,
    hours: int,
) -> np.ndarray | None:
    """Hourly concentration from parcels arriving at given times.

    Each parcel carries ``weight`` release-hours of unit-strength spill. Parcels are
    binned at FINE_STEP_HOURS and spread by a Gaussian of ``sigma_h``. A steady
    release therefore reads 1.0, matching the analytic pulse. Returns None when no
    parcel reaches the window.
    """
    kernel = _gaussian_kernel(sigma_h)
    half = (kernel.size - 1) // 2
    steps_per_hour = int(round(1.0 / FINE_STEP_HOURS))
    n_fine = hours * steps_per_hour + 1 + 2 * half
    idx = np.rint(arrive_h / FINE_STEP_HOURS).astype(np.int64) + half
    keep = (idx >= 0) & (idx < n_fine)
    if not np.any(keep):
        return None
    hist = np.bincount(idx[keep], weights=weights[keep], minlength=n_fine) / FINE_STEP_HOURS
    conv = np.convolve(hist, kernel, mode="same")
    return conv[half : half + hours * steps_per_hour + 1 : steps_per_hour]


def _sigma_hours(lag_h: float, tidal: bool) -> float:
    if tidal:
        return max(0.45, 0.28 * math.sqrt(max(0.05, lag_h)))
    return max(0.30, 0.18 * math.sqrt(max(0.05, lag_h)))


def run_river_transport(
    store: LakehouseStore,
    hours: int = 72,
    flow_mode: str = "gauged",
    flow_readings: list[EnvMeasurement] | None = None,
    reference_time_utc: datetime | None = None,
) -> RiverTransportResult:
    """Run linear-superposition 1D advection-dispersion-decay across all snapped river spills."""
    links_df = store.query_df(
        """
        SELECT
            l.link_id,
            l.next_link_id,
            l.watercourse_name,
            l.form,
            l.length_m,
            l.strahler_order,
            l.upstream_length_m,
            l.dist_to_sea_m,
            l.outlet_node_id,
            l.basin_id,
            l.basin_name,
            ns.easting AS se,
            ns.northing AS sn,
            ne.easting AS ee,
            ne.northing AS en
        FROM river_links l
        JOIN river_nodes ns ON l.start_node = ns.node_id
        JOIN river_nodes ne ON l.end_node = ne.node_id
        WHERE l.dist_to_sea_m IS NOT NULL
        """
    )
    if links_df.is_empty():
        now = ensure_utc(reference_time_utc) or datetime.now(UTC)
        ts_list = [
            (now - timedelta(hours=hours - i)).replace(minute=0, second=0, microsecond=0).isoformat()
            for i in range(hours + 1)
        ]
        return RiverTransportResult(
            timestamps=ts_list,
            reach_bact={},
            reach_pers={},
            reach_spillers={},
            reach_cum_pers={},
            reach_contributors={},
            mouth_fluxes={},
            annual_2025={},
            top_basins=[],
            gauges_matched=0,
            events_modeled=0,
        )

    links = links_df.to_dicts()
    link_idx_by_id = {lk["link_id"]: i for i, lk in enumerate(links)}
    next_idx = [
        link_idx_by_id.get(lk["next_link_id"]) if lk["next_link_id"] else None
        for lk in links
    ]

    # Load outlet node coordinates cleanly
    outlets_df = store.query_df(
        "SELECT node_id, easting, northing, lat, lon FROM river_nodes WHERE is_sea_outlet = TRUE"
    )
    outlet_coords: dict[str, dict[str, Any]] = {
        r["node_id"]: r for r in outlets_df.to_dicts()
    }
    # At an entrance the coastal model releases the load on the seaward side.
    release_xy: dict[str, tuple[float, float]] = {
        r["node_id"]: (float(r["release_easting"]), float(r["release_northing"]))
        for r in store.query_df(
            "SELECT node_id, release_easting, release_northing FROM river_mouths "
            "WHERE release_easting IS NOT NULL AND release_northing IS NOT NULL"
        ).to_dicts()
    }

    is_tidal_arr = ["tidal" in (lk.get("form") or "").lower() for lk in links]

    # Determine hourly timeline grid [t_0 .. t_H]
    if reference_time_utc is None:
        max_obs_row = store.conn.execute(
            "SELECT MAX(observed_at_utc) FROM monitor_observations"
        ).fetchone()
        max_obs = ensure_utc(max_obs_row[0]) if max_obs_row and max_obs_row[0] else None
        t_end = (max_obs or datetime.now(UTC)).replace(minute=0, second=0, microsecond=0)
    else:
        t_end = ensure_utc(reference_time_utc)  # type: ignore[assignment]
        assert t_end is not None
        t_end = t_end.replace(minute=0, second=0, microsecond=0)

    t_start = t_end - timedelta(hours=hours)
    t_lookback = t_start - timedelta(hours=72)
    t_hours = np.arange(0, hours + 1, dtype=float)
    timestamps = [(t_start + timedelta(hours=int(h))).isoformat() for h in t_hours]

    # Hourly discharge per link. The grid runs from the earliest routed release to
    # well past the window end, so slow tidal routes still read flows (held at ends).
    flow = build_flow_field(
        links,
        flow_readings or [],
        t_start,
        grid_h0=-ROUTING_LOOKBACK_HOURS,
        grid_h1=float(hours) + 1.0,
        flow_mode=flow_mode,
    )
    gauges_matched = flow.gauges_matched

    # Fetch snapped live spill events overlapping [t_lookback, t_end]
    events_df = store.query_df(
        """
        SELECT
            e.event_uid,
            e.asset_uid,
            e.start_utc,
            e.end_utc,
            e.is_ongoing,
            a.site_name,
            a.company,
            a.hydro_receptor_class,
            s.link_id,
            s.chainage_m,
            s.dist_to_sea_km,
            s.outlet_node_id,
            s.basin_id
        FROM spill_events e
        JOIN assets a ON e.asset_uid = a.asset_uid
        JOIN asset_river_snap s ON e.asset_uid = s.asset_uid
        WHERE e.event_uid NOT LIKE 'legacy_beachbuoy:%'
          AND (e.end_utc >= ? OR e.is_ongoing = TRUE OR e.end_utc IS NULL)
          AND e.start_utc <= ?
        """,
        [t_lookback, t_end],
    )
    events = events_df.to_dicts()

    # Also synthesize active events for currently discharging snapped assets lacking an open spill_event.
    # Thames Water's history can hold a stop that our latest poll has not seen. That discharge is
    # stored but not open, so it must not be added again.
    seen_ongoing = {ev["asset_uid"] for ev in events if ev.get("is_ongoing")}
    live_active_df = store.query_df(
        """
        WITH latest_obs AS (
            SELECT
                asset_uid,
                observed_at_utc,
                status_code,
                status_start_utc,
                latest_event_start_utc,
                ROW_NUMBER() OVER (PARTITION BY asset_uid ORDER BY observed_at_utc DESC) AS rn
            FROM monitor_observations
        )
        SELECT
            o.asset_uid,
            COALESCE(o.status_start_utc, o.observed_at_utc) AS start_utc,
            a.site_name,
            a.company,
            a.hydro_receptor_class,
            s.link_id,
            s.chainage_m,
            s.dist_to_sea_km,
            s.outlet_node_id,
            s.basin_id
        FROM latest_obs o
        JOIN assets a ON o.asset_uid = a.asset_uid
        JOIN asset_river_snap s ON o.asset_uid = s.asset_uid
        WHERE o.rn = 1 AND o.status_code = 1
          AND NOT EXISTS (
              SELECT 1 FROM spill_events e
              WHERE e.asset_uid = o.asset_uid AND e.start_utc = o.latest_event_start_utc
          )
        """
    )
    for row in live_active_df.to_dicts():
        if row["asset_uid"] not in seen_ongoing:
            events.append(
                {
                    "event_uid": f"ongoing:{row['asset_uid']}",
                    "asset_uid": row["asset_uid"],
                    "start_utc": row["start_utc"],
                    "end_utc": t_end,
                    "is_ongoing": True,
                    "site_name": row["site_name"],
                    "company": row["company"],
                    "hydro_receptor_class": row["hydro_receptor_class"],
                    "link_id": row["link_id"],
                    "chainage_m": row["chainage_m"],
                    "dist_to_sea_km": row["dist_to_sea_km"],
                    "outlet_node_id": row["outlet_node_id"],
                    "basin_id": row["basin_id"],
                }
            )

    n_steps = len(t_hours)
    reach_bact_arr: dict[int, np.ndarray] = {}
    reach_pers_arr: dict[int, np.ndarray] = {}
    reach_spiller_masks: dict[tuple[int, str], np.ndarray] = {}
    reach_contrib_map: dict[int, dict[str, dict[str, Any]]] = defaultdict(dict)

    mouth_bact_arr: dict[str, np.ndarray] = {}
    mouth_pers_arr: dict[str, np.ndarray] = {}
    mouth_spiller_masks: dict[tuple[str, str], np.ndarray] = {}
    mouth_contrib_map: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)

    sqrt2 = math.sqrt(2.0)
    events_modeled = 0

    def _add_reach(
        cur: int,
        asset_uid: str,
        site_name: str,
        p_unit: np.ndarray,
        b_unit: np.ndarray,
        lag_h: float,
        dil: float,
    ) -> None:
        p_vec = dil * p_unit
        b_vec = dil * b_unit
        if cur not in reach_bact_arr:
            reach_bact_arr[cur] = np.zeros(n_steps, dtype=float)
            reach_pers_arr[cur] = np.zeros(n_steps, dtype=float)
        reach_bact_arr[cur] += b_vec
        reach_pers_arr[cur] += p_vec

        mask_key = (cur, asset_uid)
        active_mask = p_unit >= 0.05
        if mask_key not in reach_spiller_masks:
            reach_spiller_masks[mask_key] = active_mask
        else:
            reach_spiller_masks[mask_key] |= active_mask

        c_entry = reach_contrib_map[cur].get(asset_uid)
        dose_add = float(np.sum(p_vec))
        peak_add = float(np.max(p_vec))
        if c_entry is None:
            reach_contrib_map[cur][asset_uid] = {
                "asset_uid": asset_uid,
                "site_name": site_name,
                "lag_h": round(lag_h, 1),
                "peak_pers": peak_add,
                "dose_pers": dose_add,
            }
        else:
            c_entry["peak_pers"] = max(c_entry["peak_pers"], peak_add)
            c_entry["dose_pers"] += dose_add

    for ev in events:
        # Near-mouth estuarine outfalls (<=0.5 km) are routed directly as marine sources in Phase 4
        if (
            ev.get("hydro_receptor_class") == "estuary_tidal"
            and float(ev.get("dist_to_sea_km") or 0.0) <= 0.5
        ):
            continue

        start_idx = link_idx_by_id.get(ev["link_id"])
        if start_idx is None:
            continue

        s_dt = ensure_utc(ev["start_utc"])
        e_dt = ensure_utc(ev["end_utc"]) or t_end
        if s_dt is None:
            continue
        if e_dt < s_dt:
            e_dt = s_dt + timedelta(minutes=15)

        s_h = (s_dt - t_start).total_seconds() / 3600.0
        e_h = (e_dt - t_start).total_seconds() / 3600.0
        if e_h < -72.0 or s_h > hours:
            continue

        events_modeled += 1
        asset_uid = str(ev["asset_uid"])
        site_name = str(ev.get("site_name") or asset_uid)
        q_src = max(0.2, flow.reference_discharge(start_idx))

        # Fraction of initial link remaining downstream of the outfall snap point
        lk0 = links[start_idx]
        len0 = max(1.0, float(lk0["length_m"]))
        rem_frac = max(0.05, min(1.0, 1.0 - float(ev.get("chainage_m") or 0.0) / len0))

        # Release parcels. While every link so far has steady flow, all parcels share
        # one lag and the analytic block pulse is used. Once a link's flow varies in
        # time, each parcel is timed separately: water entering a link during high
        # flow crosses it faster than water entering at low flow.
        rel_s = max(s_h, -ROUTING_LOOKBACK_HOURS)
        rel_e = max(e_h, rel_s + 0.25)
        n_par = max(1, min(PARCEL_MAX_COUNT, math.ceil((rel_e - rel_s) / PARCEL_MIN_HOURS)))
        dt_par = (rel_e - rel_s) / n_par
        t0 = rel_s + (np.arange(n_par, dtype=float) + 0.5) * dt_par
        w_par = np.full(n_par, dt_par)
        cum = np.zeros(n_par)
        steady = True
        steady_lag = 0.0

        cur: int | None = start_idx
        visited = 0
        last_outlet: str | None = lk0.get("outlet_node_id")
        last_basin: str | None = lk0.get("basin_id")
        last_basin_name: str | None = lk0.get("basin_name")

        while cur is not None and visited < 5000:
            visited += 1
            frac = rem_frac if visited == 1 else 1.0
            dil = min(1.0, q_src / max(0.2, flow.reference_discharge(cur)))
            tidal = is_tidal_arr[cur]

            if steady and flow.is_steady(cur):
                step_tau = float(flow.travel_hours(cur, np.zeros(1))[0]) * frac
                eval_t_h = steady_lag + 0.5 * step_tau
                denom = sqrt2 * _sigma_hours(eval_t_h, tidal)
                pulse = 0.5 * (
                    erf((t_hours - (s_h + eval_t_h)) / denom)
                    - erf((t_hours - (e_h + eval_t_h)) / denom)
                )
                if float(np.max(pulse)) >= 1e-4:
                    decay_b = math.exp(-BACTERIA_K_PER_HOUR * eval_t_h)
                    _add_reach(cur, asset_uid, site_name, pulse, decay_b * pulse, eval_t_h, dil)
                steady_lag += step_tau
            else:
                if steady:
                    steady = False
                    cum = np.full(n_par, steady_lag)
                tau = flow.travel_hours(cur, t0 + cum) * frac
                lag_mid = cum + 0.5 * tau
                mean_lag = float(np.mean(lag_mid))
                sigma = _sigma_hours(mean_lag, tidal)
                arrive = t0 + lag_mid
                if float(arrive.min()) <= hours + 4.0 * sigma and float(arrive.max()) >= -4.0 * sigma:
                    p_unit = _parcel_series(arrive, w_par, sigma, hours)
                    if p_unit is not None and float(np.max(p_unit)) >= 1e-4:
                        b_w = w_par * np.exp(-BACTERIA_K_PER_HOUR * lag_mid)
                        b_unit = _parcel_series(arrive, b_w, sigma, hours)
                        _add_reach(
                            cur,
                            asset_uid,
                            site_name,
                            p_unit,
                            b_unit if b_unit is not None else np.zeros(n_steps),
                            mean_lag,
                            dil,
                        )
                cum = cum + tau

            if links[cur].get("outlet_node_id"):
                last_outlet = str(links[cur]["outlet_node_id"])
            if links[cur].get("basin_id"):
                last_basin = str(links[cur]["basin_id"])
            if links[cur].get("basin_name"):
                last_basin_name = str(links[cur]["basin_name"])
            cur = next_idx[cur]

        # Accumulate undiluted river-mouth flux at the terminal sea outlet
        if last_outlet:
            if steady:
                cum_t_h = steady_lag
                sigma_m = max(0.35, 0.18 * math.sqrt(max(0.05, cum_t_h)))
                denom_m = sqrt2 * sigma_m
                pulse_m = 0.5 * (
                    erf((t_hours - (s_h + cum_t_h)) / denom_m)
                    - erf((t_hours - (e_h + cum_t_h)) / denom_m)
                )
                bact_m = math.exp(-BACTERIA_K_PER_HOUR * cum_t_h) * pulse_m
            else:
                cum_t_h = float(np.mean(cum))
                sigma_m = max(0.35, 0.18 * math.sqrt(max(0.05, cum_t_h)))
                pm = _parcel_series(t0 + cum, w_par, sigma_m, hours)
                bm = _parcel_series(
                    t0 + cum, w_par * np.exp(-BACTERIA_K_PER_HOUR * cum), sigma_m, hours
                )
                pulse_m = pm if pm is not None else np.zeros(n_steps)
                bact_m = bm if bm is not None else np.zeros(n_steps)
            if float(np.max(pulse_m)) >= 1e-4:
                if last_outlet not in mouth_bact_arr:
                    mouth_bact_arr[last_outlet] = np.zeros(n_steps, dtype=float)
                    mouth_pers_arr[last_outlet] = np.zeros(n_steps, dtype=float)
                mouth_bact_arr[last_outlet] += bact_m
                mouth_pers_arr[last_outlet] += pulse_m

                mkey = (last_outlet, asset_uid)
                amask = pulse_m >= 0.05
                if mkey not in mouth_spiller_masks:
                    mouth_spiller_masks[mkey] = amask
                else:
                    mouth_spiller_masks[mkey] |= amask

                mc = mouth_contrib_map[last_outlet].get(asset_uid)
                mdose = float(np.sum(pulse_m))
                if mc is None:
                    mouth_contrib_map[last_outlet][asset_uid] = {
                        "asset_uid": asset_uid,
                        "site_name": site_name,
                        "lag_h": round(cum_t_h, 1),
                        "dose_pers": mdose,
                        "basin_id": last_basin,
                        "basin_name": last_basin_name,
                    }
                else:
                    mc["dose_pers"] += mdose

    # Summarize reach outputs
    reach_spiller_counts: dict[int, np.ndarray] = {}
    for (r_idx, _uid), mask in reach_spiller_masks.items():
        if r_idx not in reach_spiller_counts:
            reach_spiller_counts[r_idx] = mask.astype(np.int32)
        else:
            reach_spiller_counts[r_idx] += mask.astype(np.int32)

    reach_bact: dict[str, list[float]] = {}
    reach_pers: dict[str, list[float]] = {}
    reach_spillers: dict[str, list[int]] = {}
    reach_cum_pers: dict[str, list[float]] = {}
    reach_contributors: dict[str, list[dict[str, Any]]] = {}

    for r_idx, p_arr in reach_pers_arr.items():
        lid = links[r_idx]["link_id"]
        b_arr = reach_bact_arr[r_idx]
        s_arr = reach_spiller_counts.get(r_idx, np.zeros(n_steps, dtype=np.int32))
        reach_bact[lid] = [round(float(v), 4) for v in b_arr]
        reach_pers[lid] = [round(float(v), 4) for v in p_arr]
        reach_spillers[lid] = [int(v) for v in s_arr]
        reach_cum_pers[lid] = [round(float(v), 3) for v in np.cumsum(p_arr)]

        contribs = sorted(
            reach_contrib_map[r_idx].values(),
            key=lambda c: -c["dose_pers"],
        )[:4]
        total_dose = max(1e-9, sum(c["dose_pers"] for c in contribs))
        if float(np.max(p_arr)) >= 0.05:
            reach_contributors[lid] = [
                {
                    "asset_uid": c["asset_uid"],
                    "site_name": c["site_name"],
                    "lag_h": c["lag_h"],
                    "share_pct": round(c["dose_pers"] / total_dose * 100.0, 1),
                }
                for c in contribs
            ]

    # Summarize river mouth fluxes
    mouth_spiller_counts: dict[str, np.ndarray] = {}
    for (m_id, _uid), mask in mouth_spiller_masks.items():
        if m_id not in mouth_spiller_counts:
            mouth_spiller_counts[m_id] = mask.astype(np.int32)
        else:
            mouth_spiller_counts[m_id] += mask.astype(np.int32)

    mouth_fluxes: dict[str, dict[str, Any]] = {}
    for m_id, p_arr in mouth_pers_arr.items():
        oc = outlet_coords.get(m_id)
        if not oc or oc.get("lat") is None or oc.get("lon") is None:
            continue
        contribs = sorted(
            mouth_contrib_map[m_id].values(),
            key=lambda c: -c["dose_pers"],
        )
        b_name = contribs[0].get("basin_name") if contribs else None
        b_id = contribs[0].get("basin_id") if contribs else m_id
        mouth_fluxes[m_id] = {
            "outlet_node_id": m_id,
            "basin_id": b_id,
            "basin_name": b_name or f"River Mouth {m_id[:8]}",
            "easting": release_xy.get(m_id, (float(oc["easting"]), 0.0))[0],
            "northing": release_xy.get(m_id, (0.0, float(oc["northing"])))[1],
            "lat": float(oc["lat"]),
            "lon": float(oc["lon"]),
            "bact_flux": [round(float(v), 4) for v in mouth_bact_arr[m_id]],
            "pers_flux": [round(float(v), 4) for v in p_arr],
            "max_spillers": int(np.max(mouth_spiller_counts.get(m_id, [0]))),
            "total_pers_dose": round(float(np.sum(p_arr)), 2),
            "top_contributors": [
                {
                    "asset_uid": c["asset_uid"],
                    "site_name": c["site_name"],
                    "lag_h": c["lag_h"],
                }
                for c in contribs[:6]
            ],
        }

    # 2025 Annual Cumulative River Load Rollup
    annual_df = store.query_df(
        """
        SELECT
            s.link_id,
            COUNT(*) AS outfalls,
            COALESCE(SUM(a.ea_latest_spills), 0) AS spills,
            COALESCE(SUM(a.ea_latest_hours), 0.0) AS hours
        FROM asset_river_snap s
        JOIN assets a ON s.asset_uid = a.asset_uid
        WHERE a.ea_latest_year = 2025
          AND COALESCE(a.ea_latest_hours, 0.0) > 0.0
        GROUP BY s.link_id
        """
    )
    annual_hrs_arr = np.zeros(len(links), dtype=float)
    annual_spills_arr = np.zeros(len(links), dtype=np.int64)
    annual_outfalls_arr = np.zeros(len(links), dtype=np.int64)

    for row in annual_df.to_dicts():
        idx = link_idx_by_id.get(row["link_id"])
        if idx is None:
            continue
        hrs_v = float(row["hours"])
        sp_v = int(row["spills"])
        out_v = int(row["outfalls"])
        cur = idx
        steps = 0
        while cur is not None and steps < 5000:
            steps += 1
            annual_hrs_arr[cur] += hrs_v
            annual_spills_arr[cur] += sp_v
            annual_outfalls_arr[cur] += out_v
            cur = next_idx[cur]

    annual_2025: dict[str, dict[str, Any]] = {}
    basin_summary: dict[str, dict[str, Any]] = {}
    for i, lk in enumerate(links):
        ah = float(annual_hrs_arr[i])
        if ah <= 0.0 and i not in reach_pers_arr:
            continue
        lid = lk["link_id"]
        annual_2025[lid] = {
            "hours": round(ah, 1),
            "spills": int(annual_spills_arr[i]),
            "outfalls": int(annual_outfalls_arr[i]),
        }
        bid = lk.get("basin_id")
        if bid:
            bs = basin_summary.setdefault(
                str(bid),
                {
                    "basin_id": str(bid),
                    "basin_name": lk.get("basin_name") or f"Basin {str(bid)[:8]}",
                    "annual_2025_hours": 0.0,
                    "annual_2025_spills": 0,
                    "annual_2025_outfalls": 0,
                    "active_72h_dose": 0.0,
                    "max_concurrent_spillers": 0,
                    "outlet_lat": outlet_coords.get(str(lk.get("outlet_node_id")), {}).get("lat"),
                    "outlet_lon": outlet_coords.get(str(lk.get("outlet_node_id")), {}).get("lon"),
                },
            )
            if ah > bs["annual_2025_hours"]:
                bs["annual_2025_hours"] = round(ah, 1)
                bs["annual_2025_spills"] = int(annual_spills_arr[i])
                bs["annual_2025_outfalls"] = int(annual_outfalls_arr[i])
            if i in reach_pers_arr:
                bs["active_72h_dose"] = max(
                    bs["active_72h_dose"], round(float(np.sum(reach_pers_arr[i])), 2)
                )
                bs["max_concurrent_spillers"] = max(
                    bs["max_concurrent_spillers"],
                    int(np.max(reach_spiller_counts.get(i, [0]))),
                )

    top_basins = sorted(
        basin_summary.values(),
        key=lambda b: (-b["active_72h_dose"], -b["annual_2025_hours"]),
    )[:30]

    return RiverTransportResult(
        timestamps=timestamps,
        reach_bact=reach_bact,
        reach_pers=reach_pers,
        reach_spillers=reach_spillers,
        reach_cum_pers=reach_cum_pers,
        reach_contributors=reach_contributors,
        mouth_fluxes=mouth_fluxes,
        annual_2025=annual_2025,
        top_basins=top_basins,
        gauges_matched=gauges_matched,
        events_modeled=events_modeled,
        gauges_with_history=flow.gauges_with_history,
    )


def export_impacted_river_geojson(
    store: LakehouseStore,
    result: RiverTransportResult,
    max_links: int = 12000,
) -> dict[str, Any]:
    """Build a compact FeatureCollection of impacted + high-annual-load river reaches."""
    rows = store.query_df(
        """
        SELECT
            link_id,
            next_link_id,
            watercourse_name,
            form,
            strahler_order,
            dist_to_sea_m,
            travel_to_sea_h,
            basin_id,
            basin_name,
            mouth_bw_sf_name,
            mouth_bw_sf_km,
            geom_wgs84_json
        FROM river_links
        WHERE dist_to_sea_m IS NOT NULL
        """
    ).to_dicts()

    row_by_lid = {r["link_id"]: r for r in rows}
    # Every reach the 72 h model routed a spill through is always exported, so an
    # outfall's path to the sea and its reach_frames are never dropped from the map.
    # max_links caps only the annual-load background reaches.
    modelled: list[tuple[float, dict[str, Any]]] = []
    annual_only: list[tuple[float, dict[str, Any]]] = []
    for r in rows:
        lid = r["link_id"]
        ann = result.annual_2025.get(lid)
        ah = float(ann["hours"]) if ann else 0.0
        if lid in result.reach_pers:
            modelled.append((ah, r))
        elif ah > 0.0:
            annual_only.append((ah, r))

    modelled.sort(key=lambda x: -x[0])
    annual_only.sort(key=lambda x: -x[0])
    candidates = modelled + annual_only[:max_links]

    # Downstream path closure: ensure every exported link's full path to the sea is included
    selected_lids = {r["link_id"] for _, r in candidates}
    for _, r in list(candidates):
        cur_nxt = r.get("next_link_id")
        hops = 0
        while cur_nxt and cur_nxt not in selected_lids and hops < 5000:
            hops += 1
            nxt_row = row_by_lid.get(cur_nxt)
            if nxt_row is None:
                break
            selected_lids.add(cur_nxt)
            candidates.append((0.0, nxt_row))
            cur_nxt = nxt_row.get("next_link_id")

    features: list[dict[str, Any]] = []
    for fid, (_score, r) in enumerate(candidates):
        lid = r["link_id"]
        ann = result.annual_2025.get(lid, {})
        b_series = result.reach_bact.get(lid)
        p_series = result.reach_pers.get(lid)
        d_series = result.reach_cum_pers.get(lid)
        s_series = result.reach_spillers.get(lid)

        props: dict[str, Any] = {
            "lid": lid,
            "nxt": r["next_link_id"],
            "n": r["watercourse_name"] or "Unnamed watercourse",
            "bn": r["basin_name"] or "Coastal Basin",
            "bid": r["basin_id"],
            "dk": round(float(r["dist_to_sea_m"]) / 1000.0, 2),
            "th": round(float(r["travel_to_sea_h"]), 1) if r.get("travel_to_sea_h") is not None else 0.0,
            "ord": int(r["strahler_order"] or 1),
            "f": r["form"] or "inlandRiver",
            "ah": ann.get("hours", 0.0),
            "as": ann.get("spills", 0),
            "ao": ann.get("outfalls", 0),
            "pkb": round(max(b_series), 3) if b_series else 0.0,
            "pkp": round(max(p_series), 3) if p_series else 0.0,
            "dp": d_series[-1] if d_series else 0.0,
            "ms": max(s_series) if s_series else 0,
        }
        if r.get("mouth_bw_sf_km") is not None:
            props["dmk"] = round(float(r["mouth_bw_sf_km"]), 1)
        if r.get("mouth_bw_sf_name"):
            props["dbw"] = str(r["mouth_bw_sf_name"])
        features.append(
            {
                "type": "Feature",
                "id": fid,
                "geometry": {
                    "type": "LineString",
                    "coordinates": json.loads(r["geom_wgs84_json"]),
                },
                "properties": props,
            }
        )

    return {"type": "FeatureCollection", "features": features}


def build_outfall_frames(
    store: LakehouseStore,
    timestamps: list[str],
) -> tuple[list[str], list[list[int]], list[list[int]]]:
    """Build dictionary-encoded active and recent-48h outfall frames matching `timestamps`.

    Combines reconstructed `spill_events` overlapping `[t_start - 48h, t_end]` with live
    `latest_obs` across *all* outfalls (river, estuarine, and coastal), returning
    `(outfall_uids, outfall_frames, outfall_recent_frames)` where each entry in
    `outfall_frames[i]` is an active discharging index into `outfall_uids` and each entry
    in `outfall_recent_frames[i]` is a non-active index that ended a discharge within the
    preceding 48 hours (`end_utc < t_i <= end_utc + 48h`).
    """
    if not timestamps:
        return [], [], []

    frame_dts = [ensure_utc(datetime.fromisoformat(ts)) for ts in timestamps]
    t_start = frame_dts[0]
    t_end = frame_dts[-1]
    recent_lookback = t_start - timedelta(hours=48)
    n_frames = len(frame_dts)

    intervals: list[tuple[str, datetime, datetime]] = []
    ended_events: list[tuple[str, datetime]] = []
    seen_ongoing: set[str] = set()
    seen_ended: set[tuple[str, datetime]] = set()

    ev_df = store.query_df(
        """
        SELECT asset_uid, start_utc, end_utc, is_ongoing
        FROM spill_events
        WHERE asset_uid NOT LIKE 'southern_water_legacy:%'
          AND start_utc <= ?
          AND COALESCE(end_utc, ?) >= ?
        """,
        [t_end, t_end, recent_lookback],
    )
    for row in ev_df.to_dicts():
        uid = row["asset_uid"]
        s_dt = ensure_utc(row["start_utc"])
        e_dt = ensure_utc(row["end_utc"]) if row["end_utc"] is not None else t_end
        if row["is_ongoing"]:
            seen_ongoing.add(uid)
            e_dt = max(e_dt, t_end)
            intervals.append((uid, s_dt, e_dt))
        else:
            intervals.append((uid, s_dt, e_dt))
            if row["end_utc"] is not None:
                key = (uid, e_dt)
                if key not in seen_ended:
                    seen_ended.add(key)
                    ended_events.append(key)

    live_df = store.query_df(
        """
        WITH latest_obs AS (
            SELECT
                asset_uid,
                status_code,
                status_start_utc,
                observed_at_utc,
                latest_event_end_utc,
                ROW_NUMBER() OVER (PARTITION BY asset_uid ORDER BY observed_at_utc DESC) AS rn
            FROM monitor_observations
            WHERE asset_uid NOT LIKE 'southern_water_legacy:%'
        )
        SELECT
            asset_uid,
            status_code,
            COALESCE(status_start_utc, observed_at_utc) AS start_utc,
            latest_event_end_utc
        FROM latest_obs
        WHERE rn = 1 AND status_code IN (0, 1)
        """
    )
    for row in live_df.to_dicts():
        uid = row["asset_uid"]
        st = int(row["status_code"])
        if st == 1 and uid not in seen_ongoing and row["start_utc"] is not None:
            intervals.append((uid, ensure_utc(row["start_utc"]), t_end))
        ev_end_raw = row.get("latest_event_end_utc")
        if ev_end_raw is not None:
            ev_end = ensure_utc(ev_end_raw)
            if recent_lookback <= ev_end <= t_end:
                key = (uid, ev_end)
                if key not in seen_ended:
                    seen_ended.add(key)
                    ended_events.append(key)

    if not intervals and not ended_events:
        return [], [[] for _ in range(n_frames)], [[] for _ in range(n_frames)]

    active_sets: list[set[int]] = [set() for _ in range(n_frames)]
    recent_sets: list[set[int]] = [set() for _ in range(n_frames)]
    uid_to_idx: dict[str, int] = {}
    outfall_uids: list[str] = []

    def _get_idx(uid: str) -> int:
        idx = uid_to_idx.get(uid)
        if idx is None:
            idx = len(outfall_uids)
            uid_to_idx[uid] = idx
            outfall_uids.append(uid)
        return idx

    for uid, s_dt, e_dt in intervals:
        if e_dt < t_start or s_dt > t_end:
            continue
        for i, fdt in enumerate(frame_dts):
            if s_dt <= fdt <= e_dt:
                active_sets[i].add(_get_idx(uid))

    for uid, e_dt in ended_events:
        cutoff_end = e_dt + timedelta(hours=48)
        for i, fdt in enumerate(frame_dts):
            if e_dt < fdt <= cutoff_end:
                recent_sets[i].add(_get_idx(uid))

    for i in range(n_frames):
        if active_sets[i] and recent_sets[i]:
            recent_sets[i].difference_update(active_sets[i])

    return (
        outfall_uids,
        [sorted(s) for s in active_sets],
        [sorted(s) for s in recent_sets],
    )
