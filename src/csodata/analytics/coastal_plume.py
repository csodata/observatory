"""Unified 2D Lagrangian coastal & river-mouth plume dispersion model (Phase 4)."""

from __future__ import annotations

import asyncio
import json
import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import numpy as np
from pyproj import Transformer
from scipy.ndimage import label

from csodata.analytics.river_transport import RiverTransportResult
from csodata.analytics.tidal import M2_TIDAL_PERIOD_HOURS
from csodata.geo import UK_EASTING_MAX, UK_NORTHING_MAX, wgs84_to_osgb
from csodata.ingest.adapters import request_json_with_retry
from csodata.schema import ensure_utc
from csodata.storage import LakehouseStore

OPEN_METEO_MARINE_URL = "https://marine-api.open-meteo.com/v1/marine"
OPEN_METEO_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

S2_TIDAL_PERIOD_HOURS = 12.0
OKUBO_KH_M2_S = 12.0  # Horizontal eddy diffusivity (screening-level coastal dispersion)
INITIAL_PUFF_SIGMA_M = 250.0
BACT_DECAY_DAY_K = math.log(10.0) / 8.0   # T90 = 8h daytime solar UV die-off
BACT_DECAY_NIGHT_K = math.log(10.0) / 30.0  # T90 = 30h nighttime survival
COASTLINE_PATH = Path(__file__).parents[1] / "export" / "assets" / "uk_coastline.geojson"


@dataclass
class LandMask:
    """Coastline-derived OSGB36 boolean land mask with connected-water regions."""

    grid: np.ndarray  # shape (ny, nx), True = land
    water_regions: np.ndarray
    cell_m: float = 1000.0

    def is_land(self, easting: float, northing: float) -> bool:
        ix = int(easting // self.cell_m)
        iy = int(northing // self.cell_m)
        ny, nx = self.grid.shape
        if ix < 0 or ix >= nx or iy < 0 or iy >= ny:
            return False
        return bool(self.grid[iy, ix])

    def is_clear_water(
        self, easting: float, northing: float, radius_cells: int = 1
    ) -> bool:
        """Return whether a point and its immediate neighbourhood are water."""
        ix = int(easting // self.cell_m)
        iy = int(northing // self.cell_m)
        ny, nx = self.grid.shape
        for dy in range(-radius_cells, radius_cells + 1):
            for dx in range(-radius_cells, radius_cells + 1):
                jx, jy = ix + dx, iy + dy
                if 0 <= jx < nx and 0 <= jy < ny and self.grid[jy, jx]:
                    return False
        return True

    def water_region(self, easting: float, northing: float) -> int:
        """Identify the connected-water region containing a point."""
        ix = int(easting // self.cell_m)
        iy = int(northing // self.cell_m)
        ny, nx = self.grid.shape
        if ix < 0 or ix >= nx or iy < 0 or iy >= ny:
            return 0
        return int(self.water_regions[iy, ix])

    def is_water_path(self, start_e: float, start_n: float, end_e: float, end_n: float) -> bool:
        """Sample a short segment so a puff cannot jump across a land cell."""
        steps = max(2, int(math.ceil(math.hypot(end_e - start_e, end_n - start_n) / 200.0)))
        for step in range(1, steps + 1):
            fraction = step / steps
            easting = start_e + (end_e - start_e) * fraction
            northing = start_n + (end_n - start_n) * fraction
            if self.is_land(easting, northing):
                return False
        return True

    def outward_normal(self, easting: float, northing: float) -> tuple[float, float]:
        """Estimate unit vector pointing from land toward open sea."""
        ix = int(easting // self.cell_m)
        iy = int(northing // self.cell_m)
        ny, nx = self.grid.shape
        gx, gy = 0.0, 0.0
        for dy in range(-4, 5):
            for dx in range(-4, 5):
                if dx == 0 and dy == 0:
                    continue
                jx, jy = ix + dx, iy + dy
                if 0 <= jx < nx and 0 <= jy < ny and not self.grid[jy, jx]:
                    w = 1.0 / math.hypot(dx, dy)
                    gx += dx * w
                    gy += dy * w
        mag = math.hypot(gx, gy)
        if mag < 1e-6:
            return (0.0, -1.0)
        return (gx / mag, gy / mag)

    def find_water_release(
        self, easting: float, northing: float, nx: float, ny: float
    ) -> tuple[float, float]:
        """Find nearest open-water release coordinate for a coastal or mouth source."""
        if self.is_clear_water(easting, northing):
            return (easting, northing)
        step_m = 0.5 * self.cell_m
        for step in range(1, 11):
            ce = easting + nx * (step * step_m)
            cn = northing + ny * (step * step_m)
            if self.is_clear_water(ce, cn):
                return (ce, cn)
        ix = int(easting // self.cell_m)
        iy = int(northing // self.cell_m)
        grid_ny, grid_nx = self.grid.shape
        best: tuple[float, float] | None = None
        best_d2 = float("inf")
        for dy in range(-6, 7):
            for dx in range(-6, 7):
                jx, jy = ix + dx, iy + dy
                candidate = ((jx + 0.5) * self.cell_m, (jy + 0.5) * self.cell_m)
                if (
                    0 <= jx < grid_nx
                    and 0 <= jy < grid_ny
                    and self.is_clear_water(*candidate)
                ):
                    d2 = float(dx * dx + dy * dy)
                    if d2 < best_d2:
                        best_d2 = d2
                        best = candidate
        if best is not None:
            return best
        best_d2 = float("inf")
        for dy in range(-6, 7):
            for dx in range(-6, 7):
                jx, jy = ix + dx, iy + dy
                if (
                    0 <= jx < grid_nx
                    and 0 <= jy < grid_ny
                    and not self.grid[jy, jx]
                ):
                    d2 = float(dx * dx + dy * dy)
                    if d2 < best_d2:
                        best_d2 = d2
                        best = ((jx + 0.5) * self.cell_m, (jy + 0.5) * self.cell_m)
        return best if best is not None else (easting, northing)


def _rasterize_polygon(
    grid: np.ndarray,
    rings: list[list[list[float]]],
    transformer: Transformer,
    cell_m: float,
) -> None:
    """Fill a projected polygon (including holes) using scanline rasterization."""
    projected: list[list[tuple[float, float]]] = []
    for ring in rings:
        points = [transformer.transform(float(lon), float(lat)) for lon, lat, *_ in ring]
        projected.append([(float(easting), float(northing)) for easting, northing in points])

    if not projected:
        return
    northings = [point[1] for ring in projected for point in ring]
    if not northings:
        return
    ny, nx = grid.shape
    min_row = max(0, int(min(northings) // cell_m))
    max_row = min(ny - 1, int(max(northings) // cell_m))
    for iy in range(min_row, max_row + 1):
        y = (iy + 0.5) * cell_m
        intersections: list[float] = []
        for ring in projected:
            for idx, (x1, y1) in enumerate(ring):
                x2, y2 = ring[(idx + 1) % len(ring)]
                if (y1 > y) == (y2 > y):
                    continue
                intersections.append(x1 + (y - y1) * (x2 - x1) / (y2 - y1))
        intersections.sort()
        for idx in range(0, len(intersections) - 1, 2):
            x_start = int(max(0.0, intersections[idx]) // cell_m)
            x_end = min(nx, int(math.ceil(intersections[idx + 1] / cell_m)))
            if x_end > x_start:
                grid[iy, x_start:x_end] = True


def _build_coastline_grid(cell_m: float) -> np.ndarray | None:
    """Rasterize the bundled generalized GB coastline into an OSGB grid."""
    if not COASTLINE_PATH.exists():
        return None
    coastline = json.loads(COASTLINE_PATH.read_text(encoding="utf-8"))
    nx = int(UK_EASTING_MAX // cell_m) + 1
    ny = int(UK_NORTHING_MAX // cell_m) + 1
    grid = np.zeros((ny, nx), dtype=bool)
    transformer = Transformer.from_crs("EPSG:4326", "EPSG:27700", always_xy=True)
    for feature in coastline.get("features", []):
        if feature.get("properties", {}).get("iso") not in {"GBR", "IMN"}:
            continue
        geometry = feature.get("geometry") or {}
        if geometry.get("type") == "Polygon":
            polygons = [geometry.get("coordinates") or []]
        elif geometry.get("type") == "MultiPolygon":
            polygons = geometry.get("coordinates") or []
        else:
            continue
        for polygon in polygons:
            _rasterize_polygon(grid, polygon, transformer, cell_m)
    return grid


def build_gb_land_mask(store: LakehouseStore, cell_m: float = 1000.0) -> LandMask:
    """Build a GB land mask from coastline geometry with river-node reinforcement."""
    nx = int(UK_EASTING_MAX // cell_m) + 1
    ny = int(UK_NORTHING_MAX // cell_m) + 1
    coastline_grid = _build_coastline_grid(cell_m)
    grid = coastline_grid if coastline_grid is not None else np.zeros((ny, nx), dtype=bool)

    rows = store.query_df(
        "SELECT easting, northing FROM river_nodes WHERE is_sea_outlet = FALSE"
    ).to_dicts()
    if rows:
        for r in rows:
            ix = int(float(r["easting"]) // cell_m)
            iy = int(float(r["northing"]) // cell_m)
            if 0 <= ix < nx and 0 <= iy < ny:
                grid[iy, ix] = True

    outlet_rows = store.query_df(
        "SELECT easting, northing FROM river_nodes WHERE is_sea_outlet = TRUE"
    ).to_dicts()
    for r in outlet_rows:
        ix = int(float(r["easting"]) // cell_m)
        iy = int(float(r["northing"]) // cell_m)
        if 0 <= ix < nx and 0 <= iy < ny:
            grid[iy, ix] = False

    labels, _ = label(~grid, structure=np.ones((3, 3), dtype=np.uint8))
    return LandMask(grid=grid, water_regions=labels, cell_m=cell_m)


def tidal_velocity_vector(
    t_hours_unix: float,
    tangent_x: float,
    tangent_y: float,
    u_m2: float = 0.55,
    u_s2: float = 0.18,
    phase_offset: float = 0.0,
) -> tuple[float, float]:
    """Compute M2 + S2 alongshore tidal stream velocity (m/s)."""
    speed = u_m2 * math.sin(
        2.0 * math.pi * t_hours_unix / M2_TIDAL_PERIOD_HOURS + phase_offset
    ) + u_s2 * math.sin(
        2.0 * math.pi * t_hours_unix / S2_TIDAL_PERIOD_HOURS + phase_offset
    )
    return speed * tangent_x, speed * tangent_y


def okubo_sigma_m(age_hours: float, sigma_0: float = INITIAL_PUFF_SIGMA_M) -> float:
    """Compute Okubo horizontal dispersion radius sigma (m) after `age_hours`."""
    tau_s = max(0.0, age_hours) * 3600.0
    return math.sqrt(sigma_0 * sigma_0 + 2.0 * OKUBO_KH_M2_S * tau_s)


async def fetch_marine_and_wind_grid(
    coords: list[tuple[float, float]],
    forecast_days: int = 4,
) -> dict[tuple[int, int], dict[str, dict[str, float]]]:
    """Fetch Open-Meteo Marine ocean currents + 10m wind on 1-degree coastal grid cells."""
    cells = sorted({(int(round(lat)), int(round(lon))) for lat, lon in coords})
    if not cells:
        return {}

    out: dict[tuple[int, int], dict[str, dict[str, float]]] = {}
    sem = asyncio.Semaphore(4)
    headers = {"User-Agent": "csodata-observatory/2.0 (+https://github.com/csodata)"}

    async with httpx.AsyncClient(timeout=20.0, headers=headers, follow_redirects=True) as client:

        async def _fetch_cell(glat: int, glon: int) -> None:
            cell_data: dict[str, dict[str, float]] = {
                "u_cur": {},
                "v_cur": {},
                "u_wind": {},
                "v_wind": {},
            }
            async with sem:
                # 1. Marine current
                try:
                    m_json = await request_json_with_retry(
                        client,
                        OPEN_METEO_MARINE_URL,
                        params={
                            "latitude": glat,
                            "longitude": glon,
                            "hourly": "ocean_current_velocity,ocean_current_direction",
                            "past_days": 3,
                            "forecast_days": forecast_days,
                            "timezone": "UTC",
                        },
                        max_retries=2,
                        base_delay=1.0,
                    )
                    mh = m_json.get("hourly") or {}
                    times = mh.get("time") or []
                    vels = mh.get("ocean_current_velocity") or []
                    dirs = mh.get("ocean_current_direction") or []
                    for ts, vel_kmh, deg in zip(times, vels, dirs, strict=False):
                        if vel_kmh is None or deg is None:
                            continue
                        spd_ms = float(vel_kmh) / 3.6
                        rad = math.radians(float(deg))
                        # Oceanographic "going to" convention
                        cell_data["u_cur"][str(ts)] = spd_ms * math.sin(rad)
                        cell_data["v_cur"][str(ts)] = spd_ms * math.cos(rad)
                except Exception:  # noqa: BLE001
                    pass

                # 2. 10m wind
                try:
                    w_json = await request_json_with_retry(
                        client,
                        OPEN_METEO_FORECAST_URL,
                        params={
                            "latitude": glat,
                            "longitude": glon,
                            "hourly": "wind_speed_10m,wind_direction_10m",
                            "past_days": 3,
                            "forecast_days": forecast_days,
                            "timezone": "UTC",
                        },
                        max_retries=2,
                        base_delay=1.0,
                    )
                    wh = w_json.get("hourly") or {}
                    times = wh.get("time") or []
                    wspds = wh.get("wind_speed_10m") or []
                    wdirs = wh.get("wind_direction_10m") or []
                    for ts, wspd_kmh, wdeg in zip(times, wspds, wdirs, strict=False):
                        if wspd_kmh is None or wdeg is None:
                            continue
                        spd_ms = float(wspd_kmh) / 3.6
                        # Meteorological "coming from" -> add 180 deg for downwind drift
                        rad = math.radians(float(wdeg) + 180.0)
                        cell_data["u_wind"][str(ts)] = spd_ms * math.sin(rad)
                        cell_data["v_wind"][str(ts)] = spd_ms * math.cos(rad)
                except Exception:  # noqa: BLE001
                    pass

            out[(glat, glon)] = cell_data

        await asyncio.gather(*[_fetch_cell(la, lo) for la, lo in cells])

    return out


def _coalesce_puffs_for_export(
    puffs: list[list[Any]],
    bin_m: float = 1500.0,
    land_mask: LandMask | None = None,
) -> list[tuple[float, float, float, float, float, int]]:
    """Merge nearby puffs of the same source type while conserving mass and second moment."""
    bins: dict[tuple[int, int, int, int], list[list[Any]]] = {}
    for p in puffs:
        region = land_mask.water_region(p[0], p[1]) if land_mask else 0
        key = (
            int(math.floor(p[0] / bin_m)),
            int(math.floor(p[1] / bin_m)),
            int(p[5]),
            region,
        )
        bins.setdefault(key, []).append(p)

    coalesced: list[tuple[float, float, float, float, float, int]] = []
    for (_gx, _gy, is_rm, _region), grp in bins.items():
        tot_p = sum(float(p[3]) for p in grp)
        tot_b = sum(float(p[2]) for p in grp)
        if tot_p < 0.01:
            continue
        mx = sum(float(p[0]) * float(p[3]) for p in grp) / tot_p
        my = sum(float(p[1]) * float(p[3]) for p in grp) / tot_p
        if land_mask and land_mask.is_land(mx, my):
            representative = max(grp, key=lambda puff: float(puff[3]))
            mx = float(representative[0])
            my = float(representative[1])
        var = 0.0
        for p in grp:
            sig_i = okubo_sigma_m(float(p[4]))
            dx = float(p[0]) - mx
            dy = float(p[1]) - my
            var += float(p[3]) * (sig_i * sig_i + dx * dx + dy * dy)
        sigma = math.sqrt(max(0.0, var / tot_p))
        coalesced.append((mx, my, sigma, tot_b, tot_p, is_rm))
    return coalesced


def simulate_coastal_plumes(
    store: LakehouseStore,
    river_result: RiverTransportResult,
    fetch_live_marine: bool = True,
    max_puffs_per_frame: int = 2500,
) -> dict[str, Any]:
    """Run unified 2D Lagrangian puff model for direct coastal CSOs + inland river mouths."""
    timestamps = river_result.timestamps
    if not timestamps:
        return {"puff_frames": [], "bathing_water_attribution": [], "marine_sources": 0}

    t_dts = [ensure_utc(datetime.fromisoformat(ts)) for ts in timestamps]
    t0 = t_dts[0]
    t_end = t_dts[-1]
    assert t0 is not None and t_end is not None
    n_steps = len(t_dts)

    # 1. Gather direct coastal & near-mouth estuarine CSOs active in window
    direct_df = store.query_df(
        """
        SELECT
            e.asset_uid,
            e.start_utc,
            e.end_utc,
            e.is_ongoing,
            a.site_name,
            a.lat,
            a.lon,
            a.osgb_easting,
            a.osgb_northing,
            a.hydro_receptor_class,
            s.dist_to_sea_km
        FROM spill_events e
        JOIN assets a ON e.asset_uid = a.asset_uid
        LEFT JOIN asset_river_snap s ON e.asset_uid = s.asset_uid
        WHERE e.event_uid NOT LIKE 'legacy_beachbuoy:%'
          AND a.lat IS NOT NULL AND a.lon IS NOT NULL
          AND (
              a.hydro_receptor_class = 'coastal_sea'
              OR (a.hydro_receptor_class = 'estuary_tidal' AND COALESCE(s.dist_to_sea_km, 0.0) <= 0.5)
          )
          AND (e.end_utc >= ? OR e.is_ongoing = TRUE OR e.end_utc IS NULL)
          AND e.start_utc <= ?
        """,
        [t0 - timedelta(hours=24), t_end],
    )
    direct_rows = direct_df.to_dicts()

    seen_ongoing_direct = {
        str(r["asset_uid"]) for r in direct_rows if r.get("is_ongoing")
    }
    live_direct_df = store.query_df(
        """
        WITH latest_obs AS (
            SELECT
                asset_uid,
                observed_at_utc,
                status_code,
                status_start_utc,
                ROW_NUMBER() OVER (PARTITION BY asset_uid ORDER BY observed_at_utc DESC) AS rn
            FROM monitor_observations
        )
        SELECT
            o.asset_uid,
            COALESCE(o.status_start_utc, o.observed_at_utc) AS start_utc,
            a.site_name,
            a.lat,
            a.lon,
            a.osgb_easting,
            a.osgb_northing,
            a.hydro_receptor_class,
            s.dist_to_sea_km
        FROM latest_obs o
        JOIN assets a ON o.asset_uid = a.asset_uid
        LEFT JOIN asset_river_snap s ON o.asset_uid = s.asset_uid
        WHERE o.rn = 1 AND o.status_code = 1
          AND a.lat IS NOT NULL AND a.lon IS NOT NULL
          AND (
              a.hydro_receptor_class = 'coastal_sea'
              OR (a.hydro_receptor_class = 'estuary_tidal' AND COALESCE(s.dist_to_sea_km, 0.0) <= 0.5)
          )
        """
    )
    for row in live_direct_df.to_dicts():
        if str(row["asset_uid"]) not in seen_ongoing_direct:
            direct_rows.append(
                {
                    "asset_uid": row["asset_uid"],
                    "start_utc": row["start_utc"],
                    "end_utc": t_end,
                    "is_ongoing": True,
                    "site_name": row["site_name"],
                    "lat": row["lat"],
                    "lon": row["lon"],
                    "osgb_easting": row["osgb_easting"],
                    "osgb_northing": row["osgb_northing"],
                    "hydro_receptor_class": row["hydro_receptor_class"],
                    "dist_to_sea_km": row["dist_to_sea_km"],
                }
            )

    direct_series: dict[str, dict[str, Any]] = {}
    for r in direct_rows:
        uid = str(r["asset_uid"])
        s_dt = ensure_utc(r["start_utc"])
        e_dt = ensure_utc(r["end_utc"]) or t_end
        if s_dt is None:
            continue
        if e_dt < s_dt:
            e_dt = s_dt
        if uid not in direct_series:
            ex, ny = r.get("osgb_easting"), r.get("osgb_northing")
            if ex is None or ny is None:
                ex, ny = wgs84_to_osgb(r["lat"], r["lon"])
            if ex is None or ny is None:
                continue
            direct_series[uid] = {
                "source_id": uid,
                "source_name": r.get("site_name") or uid,
                "source_type": "direct_coastal",
                "easting": float(ex),
                "northing": float(ny),
                "lat": float(r["lat"]),
                "lon": float(r["lon"]),
                "flux": np.zeros(n_steps, dtype=float),
            }
        arr = direct_series[uid]["flux"]
        for i, dt in enumerate(t_dts):
            assert dt is not None
            win_start = dt - timedelta(hours=1)
            if e_dt >= win_start and s_dt <= dt:
                ov_s = max(s_dt, win_start)
                ov_e = min(e_dt, dt)
                frac = max(0.25, (ov_e - ov_s).total_seconds() / 3600.0)
                arr[i] = max(arr[i], min(1.0, frac))

    # Combine with river-mouth fluxes from Phase 3
    sources: list[dict[str, Any]] = list(direct_series.values())
    for m_id, mf in river_result.mouth_fluxes.items():
        if mf["total_pers_dose"] <= 0.01:
            continue
        sources.append(
            {
                "source_id": m_id,
                "source_name": mf["basin_name"],
                "source_type": "river_mouth",
                "easting": float(mf["easting"]),
                "northing": float(mf["northing"]),
                "lat": float(mf["lat"]),
                "lon": float(mf["lon"]),
                "bact_flux": np.array(mf["bact_flux"], dtype=float),
                "pers_flux": np.array(mf["pers_flux"], dtype=float),
            }
        )

    if not sources:
        return {"puff_frames": [[] for _ in range(n_steps)], "bathing_water_attribution": [], "marine_sources": 0}

    # 2. Fetch marine & wind forcing
    forcing: dict[tuple[int, int], dict[str, dict[str, float]]] = {}
    if fetch_live_marine:
        grid_pts = [(s["lat"], s["lon"]) for s in sources]
        try:
            forcing = asyncio.run(fetch_marine_and_wind_grid(grid_pts))
        except Exception:  # noqa: BLE001
            forcing = {}

    land_mask = build_gb_land_mask(store)
    land_repositioned_sources = 0
    unplaceable_sources = 0
    placed_sources: list[dict[str, Any]] = []
    for src in sources:
        nx, ny = land_mask.outward_normal(src["easting"], src["northing"])
        src["nx"] = nx
        src["ny"] = ny
        # Alongshore tangent perpendicular to outward normal
        src["tx"] = -ny
        src["ty"] = nx
        # Place release in open water if source sits on a land cell
        src["release_e"], src["release_n"] = land_mask.find_water_release(
            src["easting"], src["northing"], nx, ny
        )
        if land_mask.is_land(src["release_e"], src["release_n"]):
            unplaceable_sources += 1
            continue
        if (src["release_e"], src["release_n"]) != (src["easting"], src["northing"]):
            land_repositioned_sources += 1
        placed_sources.append(src)
    sources = placed_sources
    if not sources:
        return {
            "puff_frames": [[] for _ in range(n_steps)],
            "bathing_water_attribution": [],
            "marine_sources": 0,
            "land_repositioned_sources": land_repositioned_sources,
            "unplaceable_sources": unplaceable_sources,
            "land_collision_holds": 0,
        }

    # 3. Bathing / Shellfish Water receptor points for exposure attribution
    bw_df = store.query_df(
        """
        SELECT
            COALESCE(bathing_water_name, shellfish_water_name) AS receptor_name,
            MAX(CASE WHEN bathing_water_name IS NOT NULL THEN 'bathing_water' ELSE 'shellfish_water' END) AS receptor_type,
            AVG(lat) AS lat,
            AVG(lon) AS lon
        FROM assets
        WHERE (bathing_water_name IS NOT NULL OR shellfish_water_name IS NOT NULL)
          AND lat IS NOT NULL AND lon IS NOT NULL
        GROUP BY 1
        """
    )
    receptors: list[dict[str, Any]] = []
    for r in bw_df.to_dicts():
        re, rn = wgs84_to_osgb(r["lat"], r["lon"])
        if re is not None and rn is not None:
            receptors.append(
                {
                    "name": str(r["receptor_name"]),
                    "type": str(r["receptor_type"]),
                    "lat": round(float(r["lat"]), 4),
                    "lon": round(float(r["lon"]), 4),
                    "easting": float(re),
                    "northing": float(rn),
                    "direct_load": 0.0,
                    "river_load": 0.0,
                    "top_sources": {},
                }
            )

    transformer = Transformer.from_crs("EPSG:27700", "EPSG:4326", always_xy=True)

    # Active puffs: [x_e, y_n, bact_m, pers_m, age_h, is_river_mouth, tx, ty, nx, ny, grid_lat, grid_lon, src_idx]
    puffs: list[list[Any]] = []
    puff_frames: list[list[list[float]]] = []
    land_collision_holds = 0

    for step_idx, dt in enumerate(t_dts):
        assert dt is not None
        ts_key = dt.strftime("%Y-%m-%dT%H:00")
        t_unix_h = dt.timestamp() / 3600.0
        is_day = 7 <= dt.hour <= 18
        k_bact = BACT_DECAY_DAY_K if is_day else BACT_DECAY_NIGHT_K
        decay_factor = math.exp(-k_bact * 1.0)

        # Advance existing puffs by 1 hour (4 x 15-min substeps)
        if puffs:
            next_puffs: list[list[Any]] = []
            for p in puffs:
                age_h = p[4] + 1.0
                pers_m = p[3]
                if age_h > 72.0 or pers_m < 0.01:
                    continue
                bact_m = p[2] * decay_factor
                px, py = p[0], p[1]
                tx, ty = p[6], p[7]
                cell = forcing.get((p[10], p[11]), {})
                u_cur = cell.get("u_cur", {}).get(ts_key, 0.0)
                v_cur = cell.get("v_cur", {}).get(ts_key, 0.0)
                u_wnd = cell.get("u_wind", {}).get(ts_key, 0.0)
                v_wnd = cell.get("v_wind", {}).get(ts_key, 0.0)

                for sub in range(4):
                    sub_t = t_unix_h + sub * 0.25
                    ut, vt = tidal_velocity_vector(sub_t, tx, ty)
                    ux = ut + u_cur + 0.03 * u_wnd
                    vy = vt + v_cur + 0.03 * v_wnd
                    cand_x = px + ux * 900.0
                    cand_y = py + vy * 900.0
                    if land_mask.is_water_path(px, py, cand_x, cand_y):
                        px, py = cand_x, cand_y
                        continue

                    local_nx, local_ny = land_mask.outward_normal(px, py)
                    local_tx, local_ty = -local_ny, local_nx
                    dot_t = ux * local_tx + vy * local_ty
                    coastal_x = px + dot_t * local_tx * 900.0 + local_nx * 120.0
                    coastal_y = py + dot_t * local_ty * 900.0 + local_ny * 120.0
                    if land_mask.is_water_path(px, py, coastal_x, coastal_y):
                        px, py = coastal_x, coastal_y
                    else:
                        land_collision_holds += 1

                p[0], p[1], p[2], p[3], p[4] = px, py, bact_m, pers_m, age_h
                next_puffs.append(p)
            puffs = next_puffs

        # Emit new puffs for this hour
        for s_idx, src in enumerate(sources):
            if src["source_type"] == "river_mouth":
                b_m = float(src["bact_flux"][step_idx])
                p_m = float(src["pers_flux"][step_idx])
                is_rm = 1
            else:
                val = float(src["flux"][step_idx])
                b_m = val
                p_m = val
                is_rm = 0
            if p_m < 0.01:
                continue
            puffs.append(
                [
                    src["release_e"],
                    src["release_n"],
                    b_m,
                    p_m,
                    0.5,
                    is_rm,
                    src["tx"],
                    src["ty"],
                    src["nx"],
                    src["ny"],
                    int(round(src["lat"])),
                    int(round(src["lon"])),
                    s_idx,
                ]
            )

        # Evaluate receptor exposure across all active puffs and coalesce for compact export
        if puffs:
            xs = np.array([p[0] for p in puffs], dtype=float)
            ys = np.array([p[1] for p in puffs], dtype=float)

            # Evaluate receptor exposure at this frame
            if receptors:
                sigmas = np.array([okubo_sigma_m(p[4]) for p in puffs], dtype=float)
                pers_arr = np.array([p[3] for p in puffs], dtype=float)
                is_rm_arr = np.array([p[5] == 1 for p in puffs], dtype=bool)
                src_idx_arr = [p[12] for p in puffs]
                for rec in receptors:
                    dx = xs - rec["easting"]
                    dy = ys - rec["northing"]
                    d2 = dx * dx + dy * dy
                    # Fast cutoff at 4*sigma (~10-20 km max)
                    mask = d2 <= (16.0 * sigmas * sigmas)
                    if not np.any(mask):
                        continue
                    w = pers_arr[mask] * np.exp(-d2[mask] / (2.0 * sigmas[mask] * sigmas[mask]))
                    rm_mask = is_rm_arr[mask]
                    rec["river_load"] += float(np.sum(w[rm_mask]))
                    rec["direct_load"] += float(np.sum(w[~rm_mask]))
                    for local_i, global_i in enumerate(np.flatnonzero(mask)):
                        s_name = sources[src_idx_arr[global_i]]["source_name"]
                        rec["top_sources"][s_name] = rec["top_sources"].get(s_name, 0.0) + float(w[local_i])

            # Mass-conserving spatial coalescing for export so no active source is ever starved
            bin_m = 1500.0
            coalesced = _coalesce_puffs_for_export(puffs, bin_m=bin_m, land_mask=land_mask)
            while len(coalesced) > max_puffs_per_frame and bin_m < 12000.0:
                bin_m *= 1.5
                coalesced = _coalesce_puffs_for_export(puffs, bin_m=bin_m, land_mask=land_mask)

            if coalesced:
                c_xs = np.array([c[0] for c in coalesced], dtype=float)
                c_ys = np.array([c[1] for c in coalesced], dtype=float)
                lons, lats = transformer.transform(c_xs, c_ys)
                frame_list: list[list[float]] = []
                for idx_c, c in enumerate(coalesced):
                    lon = round(float(lons[idx_c]), 4)
                    lat = round(float(lats[idx_c]), 4)
                    rounded_e, rounded_n = wgs84_to_osgb(lat, lon)
                    if (
                        rounded_e is not None
                        and rounded_n is not None
                        and land_mask.is_land(rounded_e, rounded_n)
                    ):
                        safe_nx, safe_ny = land_mask.outward_normal(c[0], c[1])
                        safe_e, safe_n = land_mask.find_water_release(
                            rounded_e, rounded_n, safe_nx, safe_ny
                        )
                        safe_lon, safe_lat = transformer.transform(safe_e, safe_n)
                        lon = round(float(safe_lon), 4)
                        lat = round(float(safe_lat), 4)
                    frame_list.append(
                        [
                            lon,
                            lat,
                            round(c[2], 0),
                            round(c[3], 3),
                            round(c[4], 3),
                            c[5],
                        ]
                    )
                puff_frames.append(frame_list)
            else:
                puff_frames.append([])
        else:
            puff_frames.append([])

    bw_attr: list[dict[str, Any]] = []
    for rec in receptors:
        tot = rec["direct_load"] + rec["river_load"]
        if tot < 0.02:
            continue
        top_src = sorted(rec["top_sources"].items(), key=lambda x: -x[1])[:4]
        bw_attr.append(
            {
                "receptor_name": rec["name"],
                "receptor_type": rec["type"],
                "lat": rec["lat"],
                "lon": rec["lon"],
                "total_exposure": round(tot, 2),
                "direct_coastal_pct": round(rec["direct_load"] / tot * 100.0, 1),
                "inland_river_pct": round(rec["river_load"] / tot * 100.0, 1),
                "top_sources": [name for name, _ in top_src],
            }
        )
    bw_attr.sort(key=lambda x: -x["total_exposure"])

    return {
        "puff_frames": puff_frames,
        "bathing_water_attribution": bw_attr[:200],
        "marine_sources": len(sources),
        "river_mouth_sources": sum(1 for s in sources if s["source_type"] == "river_mouth"),
        "direct_coastal_sources": sum(1 for s in sources if s["source_type"] == "direct_coastal"),
        "land_repositioned_sources": land_repositioned_sources,
        "unplaceable_sources": unplaceable_sources,
        "land_collision_holds": land_collision_holds,
    }
