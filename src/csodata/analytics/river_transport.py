"""Multi-spill 1D river advection-dispersion-decay & annual catchment rollup (Phase 3)."""

from __future__ import annotations

import json
import math
import multiprocessing
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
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
# Events that ended longer than this before the first modelled hour are left out.
EVENT_LOOKBACK_HOURS = 72.0
# Each spill is split into release parcels this long. The last one is shorter.
PARCEL_HOURS = 0.5
# Below this many events, starting other processes takes longer than it saves.
PARALLEL_MIN_EVENTS = 3000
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
    # First timestamp that contributors, totals and basin rankings cover.
    stats_from: int = 0
    # Hours before the first timestamp for which river mouths also carry a flux
    # (``pers_lead`` and ``bact_lead``), so the sea is not empty when the timeline starts.
    lead_hours: int = 0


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
    # Hours after the window start from which flow counts towards the reference discharge
    reference_from_h: float = -math.inf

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
        if f.size > 1:
            skip = max(0, math.ceil(self.reference_from_h - self.grid_h0)) if (
                math.isfinite(self.reference_from_h)
            ) else 0
            f = f[min(skip, f.size - 1) :]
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
    lead: int = 0,
) -> np.ndarray | None:
    """Hourly concentration from parcels arriving at given times.

    Each parcel carries ``weight`` release-hours of unit-strength spill. Parcels are
    binned at FINE_STEP_HOURS and spread by a Gaussian of ``sigma_h``. A steady
    release therefore reads 1.0, matching the analytic pulse. The result runs from
    ``lead`` hours before the window start to ``hours`` after it. Returns None when no
    parcel reaches that span.
    """
    kernel = _gaussian_kernel(sigma_h)
    half = (kernel.size - 1) // 2
    steps_per_hour = int(round(1.0 / FINE_STEP_HOURS))
    span = (hours + lead) * steps_per_hour + 1
    n_fine = span + 2 * half
    idx = np.rint(arrive_h / FINE_STEP_HOURS).astype(np.int64) + lead * steps_per_hour + half
    keep = (idx >= 0) & (idx < n_fine)
    if not np.any(keep):
        return None
    hist = np.bincount(idx[keep], weights=weights[keep], minlength=n_fine) / FINE_STEP_HOURS
    conv = np.convolve(hist, kernel, mode="same")
    return conv[half : half + span : steps_per_hour]


def _sigma_hours(lag_h: float, tidal: bool) -> float:
    if tidal:
        return max(0.45, 0.28 * math.sqrt(max(0.05, lag_h)))
    return max(0.30, 0.18 * math.sqrt(max(0.05, lag_h)))


@dataclass
class _Network:
    """What routing needs, in a form that is cheap to send to another process."""

    flow: FlowField
    next_idx: list[int | None]
    tidal: list[bool]
    outlet: list[str | None]
    basin_name: list[str | None]
    hours: int
    lead: int
    stats_from: int


@dataclass
class _Reach:
    bact: np.ndarray
    pers: np.ndarray
    spillers: np.ndarray
    contributors: list[dict[str, Any]]  # the four largest, by dose in the statistics window


@dataclass
class _Mouth:
    bact: np.ndarray  # from ``lead`` hours before the window
    pers: np.ndarray
    spillers: np.ndarray
    contributors: list[dict[str, Any]]


@dataclass
class _Accumulator:
    """Load at one reach or mouth, and who sent it."""

    n: int
    stats_from: int

    def __post_init__(self) -> None:
        self.bact = np.zeros(self.n)
        self.pers = np.zeros(self.n)
        self.masks: dict[str, np.ndarray] = {}
        self.sent: dict[str, dict[str, Any]] = {}

    def add(
        self, uid: str, name: str, pers: np.ndarray, bact: np.ndarray, unit: np.ndarray, lag_h: float
    ) -> dict[str, Any]:
        self.bact += bact
        self.pers += pers
        active = unit >= 0.05
        if uid in self.masks:
            self.masks[uid] |= active
        else:
            self.masks[uid] = active
        entry = self.sent.get(uid)
        if entry is None:
            entry = {"asset_uid": uid, "site_name": name, "lag_h": round(lag_h, 1), "dose_pers": 0.0}
            self.sent[uid] = entry
        entry["dose_pers"] += float(np.sum(pers[self.stats_from :]))
        return entry

    def spillers(self) -> np.ndarray:
        return np.sum(list(self.masks.values()), axis=0, dtype=np.int32)

    def largest(self, n: int) -> list[dict[str, Any]]:
        sent = [c for c in self.sent.values() if c["dose_pers"] > 0.0]
        return sorted(sent, key=lambda c: -c["dose_pers"])[:n]


def _route_events(
    net: _Network, events: list[dict[str, Any]]
) -> tuple[dict[int, _Reach], dict[str, _Mouth]]:
    """Route each event down to the sea, and add up the load on every reach and mouth.

    Events are dicts with ``link``, ``asset_uid``, ``site_name``, ``start_h``, ``end_h``
    (hours after the window start), ``rem_frac`` and ``basin_id``.
    """
    flow, next_idx, tidal_of = net.flow, net.next_idx, net.tidal
    hours, lead = net.hours, net.lead
    t_hours = np.arange(0, hours + 1, dtype=float)
    t_mouth = np.arange(-lead, hours + 1, dtype=float)
    first_release = -(lead + ROUTING_LOOKBACK_HOURS)
    reaches: dict[int, _Accumulator] = {}
    mouths: dict[str, _Accumulator] = {}
    sqrt2 = math.sqrt(2.0)

    for ev in events:
        start_idx, asset_uid, site_name = ev["link"], ev["asset_uid"], ev["site_name"]
        s_h, e_h = ev["start_h"], ev["end_h"]
        q_src = max(0.2, flow.reference_discharge(start_idx))

        # Release parcels. While every link so far has steady flow, all parcels share
        # one lag and the analytic block pulse is used. Once a link's flow varies in
        # time, each parcel is timed separately: water entering a link during high
        # flow crosses it faster than water entering at low flow. Parcels are counted
        # from the start of the spill, so they stay the same as a spill goes on.
        rel_s = max(s_h, first_release)
        rel_e = max(e_h, rel_s + 0.25)
        n_par = max(1, math.ceil((rel_e - rel_s) / PARCEL_HOURS - 1e-9))
        edges = np.minimum(rel_s + np.arange(n_par + 1, dtype=float) * PARCEL_HOURS, rel_e)
        t0 = 0.5 * (edges[:-1] + edges[1:])
        w_par = np.diff(edges)
        w_sum = float(w_par.sum())
        cum = np.zeros(n_par)
        steady = True
        steady_lag = 0.0

        cur: int | None = start_idx
        visited = 0
        last_outlet = net.outlet[start_idx]
        last_basin_name = net.basin_name[start_idx]
        last_basin = flow.basin_ids[start_idx]

        while cur is not None and visited < 5000:
            visited += 1
            frac = ev["rem_frac"] if visited == 1 else 1.0
            tidal = tidal_of[cur]
            p_unit: np.ndarray | None = None
            b_unit: np.ndarray | None = None

            if steady and flow.is_steady(cur):
                step_tau = float(flow.travel_hours(cur, np.zeros(1))[0]) * frac
                lag = steady_lag + 0.5 * step_tau
                denom = sqrt2 * _sigma_hours(lag, tidal)
                p_unit = 0.5 * (
                    erf((t_hours - (s_h + lag)) / denom) - erf((t_hours - (e_h + lag)) / denom)
                )
                b_unit = math.exp(-BACTERIA_K_PER_HOUR * lag) * p_unit
                steady_lag += step_tau
            else:
                if steady:
                    steady = False
                    cum = np.full(n_par, steady_lag)
                tau = flow.travel_hours(cur, t0 + cum) * frac
                lag_mid = cum + 0.5 * tau
                lag = float(np.dot(lag_mid, w_par)) / w_sum
                sigma = _sigma_hours(lag, tidal)
                arrive = t0 + lag_mid
                if float(arrive.min()) <= hours + 4.0 * sigma and float(arrive.max()) >= -4.0 * sigma:
                    p_unit = _parcel_series(arrive, w_par, sigma, hours)
                    if p_unit is not None:
                        b_w = w_par * np.exp(-BACTERIA_K_PER_HOUR * lag_mid)
                        b_unit = _parcel_series(arrive, b_w, sigma, hours)
                cum = cum + tau

            if p_unit is not None and b_unit is not None and float(np.max(p_unit)) >= 1e-4:
                dil = min(1.0, q_src / max(0.2, flow.reference_discharge(cur)))
                if cur not in reaches:
                    reaches[cur] = _Accumulator(hours + 1, net.stats_from)
                reaches[cur].add(asset_uid, site_name, dil * p_unit, dil * b_unit, p_unit, lag)

            last_outlet = net.outlet[cur] or last_outlet
            last_basin = flow.basin_ids[cur] or last_basin
            last_basin_name = net.basin_name[cur] or last_basin_name
            cur = next_idx[cur]

        # Accumulate undiluted river-mouth flux at the terminal sea outlet
        if not last_outlet:
            continue
        lag = steady_lag if steady else float(np.dot(cum, w_par)) / w_sum
        sigma_m = max(0.35, 0.18 * math.sqrt(max(0.05, lag)))
        if steady:
            denom_m = sqrt2 * sigma_m
            pers_m: np.ndarray | None = 0.5 * (
                erf((t_mouth - (s_h + lag)) / denom_m) - erf((t_mouth - (e_h + lag)) / denom_m)
            )
            bact_m: np.ndarray | None = math.exp(-BACTERIA_K_PER_HOUR * lag) * pers_m
        else:
            decay = np.exp(-BACTERIA_K_PER_HOUR * cum)
            pers_m = _parcel_series(t0 + cum, w_par, sigma_m, hours, lead)
            bact_m = _parcel_series(t0 + cum, w_par * decay, sigma_m, hours, lead)
        if pers_m is None or bact_m is None or float(np.max(pers_m)) < 1e-4:
            continue
        if last_outlet not in mouths:
            mouths[last_outlet] = _Accumulator(lead + hours + 1, lead + net.stats_from)
        entry = mouths[last_outlet].add(asset_uid, site_name, pers_m, bact_m, pers_m, lag)
        entry.setdefault("basin_id", last_basin)
        entry.setdefault("basin_name", last_basin_name)

    return (
        {i: _Reach(a.bact, a.pers, a.spillers(), a.largest(4)) for i, a in reaches.items()},
        {
            # A mouth quiet in the statistics window still names its basin.
            m: _Mouth(a.bact, a.pers, a.spillers(), a.largest(6) or list(a.sent.values())[:1])
            for m, a in mouths.items()
        },
    )


def _event_batches(
    next_idx: list[int | None], events: list[dict[str, Any]], n_batches: int
) -> list[list[dict[str, Any]]]:
    """Split events so that no two batches share a reach, with about equal work in each."""
    last = np.array([i if n is None else n for i, n in enumerate(next_idx)], dtype=np.int64)
    # Follow the network to its end by doubling the step each time.
    for _ in range(14):
        last = last[last]
    by_end: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for ev in events:
        by_end[int(last[ev["link"]])].append(ev)
    batches: list[list[dict[str, Any]]] = [[] for _ in range(n_batches)]
    for group in sorted(by_end.values(), key=len, reverse=True):
        min(batches, key=len).extend(group)
    return [b for b in batches if b]


def _route_all(
    net: _Network, events: list[dict[str, Any]], workers: int
) -> tuple[dict[int, _Reach], dict[str, _Mouth]]:
    """``_route_events`` over all events, in several processes when there are many."""
    if workers <= 1 or len(events) < PARALLEL_MIN_EVENTS:
        reaches, mouths = _route_events(net, events)
    else:
        reaches, mouths = {}, {}
        batches = _event_batches(net.next_idx, events, workers)
        # "spawn" because this process has threads, which "fork" does not copy safely.
        with ProcessPoolExecutor(
            len(batches), mp_context=multiprocessing.get_context("spawn")
        ) as pool:
            for r, m in pool.map(_route_events, [net] * len(batches), batches):
                reaches.update(r)
                mouths.update(m)
    # The same order however the events were split.
    return dict(sorted(reaches.items())), dict(sorted(mouths.items()))


def run_river_transport(
    store: LakehouseStore,
    hours: int = 72,
    flow_mode: str = "gauged",
    flow_readings: list[EnvMeasurement] | None = None,
    reference_time_utc: datetime | None = None,
    stats_hours: int | None = None,
    lead_hours: int = 0,
    workers: int = 1,
) -> RiverTransportResult:
    """Run linear-superposition 1D advection-dispersion-decay across all snapped river spills.

    The timeline covers ``hours``. Contributors, totals and rankings cover the last
    ``stats_hours`` of it (all of it by default). River mouths also get a flux for
    ``lead_hours`` before the timeline, for the coastal model to start from.
    """
    stats_from = 0 if stats_hours is None else max(0, hours - stats_hours)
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
            stats_from=stats_from,
            lead_hours=lead_hours,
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
    t_lookback = t_start - timedelta(hours=lead_hours + EVENT_LOOKBACK_HOURS)
    t_hours = np.arange(0, hours + 1, dtype=float)
    timestamps = [(t_start + timedelta(hours=int(h))).isoformat() for h in t_hours]

    # Hourly discharge per link. The grid runs from the earliest routed release to
    # well past the window end, so slow tidal routes still read flows (held at ends).
    flow = build_flow_field(
        links,
        flow_readings or [],
        t_start,
        grid_h0=-(lead_hours + ROUTING_LOOKBACK_HOURS),
        grid_h1=float(hours) + 1.0,
        flow_mode=flow_mode,
    )
    # Dilution uses the median flow around the statistics window, however long the timeline.
    flow.reference_from_h = stats_from - ROUTING_LOOKBACK_HOURS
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

    routed: list[dict[str, Any]] = []
    for ev in events:
        # Near-mouth estuarine outfalls (<=0.5 km) are routed directly as marine sources in Phase 4
        if (
            ev.get("hydro_receptor_class") == "estuary_tidal"
            and float(ev.get("dist_to_sea_km") or 0.0) <= 0.5
        ):
            continue
        link = link_idx_by_id.get(ev["link_id"])
        s_dt = ensure_utc(ev["start_utc"])
        if link is None or s_dt is None:
            continue
        e_dt = ensure_utc(ev["end_utc"]) or t_end
        if e_dt < s_dt:
            e_dt = s_dt + timedelta(minutes=15)
        s_h = (s_dt - t_start).total_seconds() / 3600.0
        e_h = (e_dt - t_start).total_seconds() / 3600.0
        if e_h < -(lead_hours + EVENT_LOOKBACK_HOURS) or s_h > hours:
            continue
        # Fraction of the first link that lies downstream of the outfall
        len0 = max(1.0, float(links[link]["length_m"]))
        asset_uid = str(ev["asset_uid"])
        routed.append(
            {
                "link": link,
                "asset_uid": asset_uid,
                "site_name": str(ev.get("site_name") or asset_uid),
                "start_h": s_h,
                "end_h": e_h,
                "rem_frac": max(0.05, min(1.0, 1.0 - float(ev.get("chainage_m") or 0.0) / len0)),
            }
        )
    # Sums do not depend on the order that SQL returned the events in.
    routed.sort(key=lambda e: (e["link"], e["asset_uid"], e["start_h"], e["end_h"]))
    events_modeled = len(routed)

    def _text(value: Any) -> str | None:
        return str(value) if value else None

    net = _Network(
        flow=flow,
        next_idx=next_idx,
        tidal=["tidal" in (lk.get("form") or "").lower() for lk in links],
        outlet=[_text(lk.get("outlet_node_id")) for lk in links],
        basin_name=[_text(lk.get("basin_name")) for lk in links],
        hours=hours,
        lead=lead_hours,
        stats_from=stats_from,
    )
    reaches, mouths = _route_all(net, routed, workers)

    # Summarize reach outputs
    reach_bact: dict[str, list[float]] = {}
    reach_pers: dict[str, list[float]] = {}
    reach_spillers: dict[str, list[int]] = {}
    reach_cum_pers: dict[str, list[float]] = {}
    reach_contributors: dict[str, list[dict[str, Any]]] = {}

    for r_idx, reach in reaches.items():
        lid = links[r_idx]["link_id"]
        reach_bact[lid] = np.round(reach.bact, 4).tolist()
        reach_pers[lid] = np.round(reach.pers, 4).tolist()
        reach_spillers[lid] = reach.spillers.tolist()
        reach_cum_pers[lid] = np.round(np.cumsum(reach.pers), 3).tolist()
        total_dose = max(1e-9, sum(c["dose_pers"] for c in reach.contributors))
        if float(np.max(reach.pers[stats_from:])) >= 0.05:
            reach_contributors[lid] = [
                {
                    "asset_uid": c["asset_uid"],
                    "site_name": c["site_name"],
                    "lag_h": c["lag_h"],
                    "share_pct": round(c["dose_pers"] / total_dose * 100.0, 1),
                }
                for c in reach.contributors
            ]

    # Summarize river mouth fluxes
    mouth_fluxes: dict[str, dict[str, Any]] = {}
    for m_id, mouth in mouths.items():
        oc = outlet_coords.get(m_id)
        if not oc or oc.get("lat") is None or oc.get("lon") is None:
            continue
        first = mouth.contributors[0]
        in_stats = slice(lead_hours + stats_from, None)
        mouth_fluxes[m_id] = {
            "outlet_node_id": m_id,
            "basin_id": first.get("basin_id"),
            "basin_name": first.get("basin_name") or f"River Mouth {m_id[:8]}",
            "easting": release_xy.get(m_id, (float(oc["easting"]), 0.0))[0],
            "northing": release_xy.get(m_id, (0.0, float(oc["northing"])))[1],
            "lat": float(oc["lat"]),
            "lon": float(oc["lon"]),
            "bact_flux": np.round(mouth.bact[lead_hours:], 4).tolist(),
            "pers_flux": np.round(mouth.pers[lead_hours:], 4).tolist(),
            "bact_lead": np.round(mouth.bact[:lead_hours], 4).tolist(),
            "pers_lead": np.round(mouth.pers[:lead_hours], 4).tolist(),
            "max_spillers": int(np.max(mouth.spillers[in_stats])),
            "total_pers_dose": round(float(np.sum(mouth.pers[in_stats])), 2),
            "top_contributors": [
                {"asset_uid": c["asset_uid"], "site_name": c["site_name"], "lag_h": c["lag_h"]}
                for c in mouth.contributors
            ],
        }

    # 2025 Annual Cumulative River Load Rollup
    annual_df = store.query_df(
        """
        SELECT
            s.link_id,
            COUNT(*) AS outfalls,
            COALESCE(SUM(a.ea_latest_spills), 0) AS spills,
            COALESCE(SUM(a.ea_latest_events), 0) AS events,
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
    annual_events_arr = np.zeros(len(links), dtype=np.int64)
    annual_outfalls_arr = np.zeros(len(links), dtype=np.int64)

    for row in annual_df.to_dicts():
        idx = link_idx_by_id.get(row["link_id"])
        if idx is None:
            continue
        hrs_v = float(row["hours"])
        sp_v = int(row["spills"])
        ev_v = int(row["events"])
        out_v = int(row["outfalls"])
        cur = idx
        steps = 0
        while cur is not None and steps < 5000:
            steps += 1
            annual_hrs_arr[cur] += hrs_v
            annual_spills_arr[cur] += sp_v
            annual_events_arr[cur] += ev_v
            annual_outfalls_arr[cur] += out_v
            cur = next_idx[cur]

    annual_2025: dict[str, dict[str, Any]] = {}
    basin_summary: dict[str, dict[str, Any]] = {}
    for i, lk in enumerate(links):
        ah = float(annual_hrs_arr[i])
        if ah <= 0.0 and i not in reaches:
            continue
        lid = lk["link_id"]
        annual_2025[lid] = {
            "hours": round(ah, 1),
            "spills": int(annual_spills_arr[i]),
            "events": int(annual_events_arr[i]),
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
            if i in reaches:
                bs["active_72h_dose"] = max(
                    bs["active_72h_dose"], round(float(np.sum(reaches[i].pers[stats_from:])), 2)
                )
                bs["max_concurrent_spillers"] = max(
                    bs["max_concurrent_spillers"], int(np.max(reaches[i].spillers[stats_from:]))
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
        stats_from=stats_from,
        lead_hours=lead_hours,
    )


EARLIER_TIMELINE_FILE = "transport_earlier.json"


def timeline_hours(
    wanted: int, stats_hours: int, first_poll: datetime | None, end: datetime
) -> int:
    """Hours of timeline to show, no further back than polling goes.

    Before the first poll most companies' discharges are unknown, so those hours would look
    quieter than they were. The statistics window is always shown.
    """
    first = ensure_utc(first_poll)
    last = ensure_utc(end)
    if first is None or last is None:
        return max(wanted, stats_hours)
    last = last.replace(minute=0, second=0, microsecond=0)
    known = math.floor((last - first).total_seconds() / 3600.0)
    return max(stats_hours, min(wanted, known))


def build_reach_frames(
    result: RiverTransportResult, lid_to_fid: dict[str, int]
) -> tuple[list[list[list[Any]]], list[list[Any]]]:
    """Rows of ``[feature, bact, pers, spillers, cumulative pers]`` for each hour.

    The cumulative load starts from zero twice: at the first hour, and again at the start of
    the statistics window. The second list gives ``[feature, load]`` at that restart.
    """
    since = result.stats_from
    frames: list[list[list[Any]]] = [[] for _ in result.timestamps]
    totals: list[list[Any]] = []
    for lid, pers in result.reach_pers.items():
        fid = lid_to_fid.get(lid)
        if fid is None:
            continue
        bact, spillers, cum = (
            result.reach_bact[lid],
            result.reach_spillers[lid],
            result.reach_cum_pers[lid],
        )
        before = cum[since - 1] if since else 0.0
        if before >= 0.01:
            totals.append([fid, round(before, 2)])
        for i, p in enumerate(pers):
            if p >= 0.04 or spillers[i] > 0:
                total = cum[i] - (before if i >= since else 0.0)
                frames[i].append(
                    [fid, round(bact[i], 2), round(p, 2), spillers[i], round(total, 2)]
                )
    return frames, totals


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
    # Every reach the model routed a spill through is always exported, so an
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
        # Peaks and totals cover the statistics window, not the whole timeline.
        since = result.stats_from
        b_series = result.reach_bact.get(lid, [])[since:]
        p_series = result.reach_pers.get(lid, [])[since:]
        s_series = result.reach_spillers.get(lid, [])[since:]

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
            "ae": ann.get("events", 0),
            "ao": ann.get("outfalls", 0),
            "pkb": round(max(b_series), 3) if b_series else 0.0,
            "pkp": round(max(p_series), 3) if p_series else 0.0,
            "dp": round(sum(p_series), 3),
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
