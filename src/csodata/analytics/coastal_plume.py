"""Water-bounded 2D Lagrangian coastal & river-mouth plume model (plume v2).

Method (see ``docs/design/plume-model.md``):

* Shoreline: a 100 m OSGB land mask rasterised from OpenStreetMap land polygons
  (``water_mask.py``), the same shoreline the basemap draws. Without the cache the
  model falls back to the bundled generalised coastline at 1 km.
* Transport: particles (not puffs) advected by surface currents (AMM15 when
  available, else Open-Meteo point currents, else a synthetic M2+S2 tide) plus a
  wind drift, and spread by a random walk with horizontal diffusivity K_h. Inside
  ``NEARSHORE_M`` of land the cross-shore part of K_h is reduced (surf-zone
  anisotropy) with the Visser (1997) drift correction so particles do not pile up
  where diffusivity is low.
* Boundary: a step that would cross land is reflected about the local shore
  normal; if the reflection also crosses land the particle stays put. Mass is
  conserved and every such contact is counted.
* Field: particle mass is deposited on the water cells of the mask and smoothed
  by masked (no-flux) diffusion, so concentration never crosses or sits on land.
* Receptors: exposure is the value of that field at the receptor's water cell, read
  through the smoothing kernel of that one cell. Sources near a receptor release
  extra particles that count only here, which cuts random noise at little cost.
"""

from __future__ import annotations

import asyncio
import json
import math
import struct
import zlib
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import numpy as np
from pyproj import Transformer
from scipy import ndimage

from csodata.analytics.marine_forcing import (
    FORCING_AMM15,
    FORCING_OPEN_METEO,
    FORCING_SYNTHETIC,
    GriddedCurrents,
    fetch_amm15_currents,
)
from csodata.analytics.river_transport import RiverTransportResult
from csodata.analytics.tidal import M2_TIDAL_PERIOD_HOURS
from csodata.analytics.water_mask import (
    MASK_SOURCE_GENERALISED,
    OSM_ATTRIBUTION,
    find_mask_path,
    load_mask,
)
from csodata.geo import UK_EASTING_MAX, UK_NORTHING_MAX, wgs84_to_osgb
from csodata.ingest.adapters import request_json_with_retry
from csodata.schema import ensure_utc
from csodata.storage import LakehouseStore

OPEN_METEO_MARINE_URL = "https://marine-api.open-meteo.com/v1/marine"
OPEN_METEO_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

S2_TIDAL_PERIOD_HOURS = 12.0
OKUBO_KH_M2_S = 12.0  # Horizontal eddy diffusivity (screening-level coastal dispersion)
INITIAL_PUFF_SIGMA_M = 250.0
RELEASE_SIGMA_M = 50.0
BACT_DECAY_DAY_K = math.log(10.0) / 8.0  # T90 = 8h daytime solar UV die-off
BACT_DECAY_NIGHT_K = math.log(10.0) / 30.0  # T90 = 30h nighttime survival
COASTLINE_PATH = Path(__file__).parents[1] / "export" / "assets" / "uk_coastline.geojson"

PARTICLE_LIFETIME_H = 72.0
PARTICLES_PER_SOURCE_HOUR = 8  # drawn on the map
# Sources within this range of a bathing or shellfish water release more particles, used
# only for the per-water index. See "Random noise" in docs/design/plume-model.md.
RECEPTOR_PARTICLES_PER_SOURCE_HOUR = 96
RECEPTOR_SOURCE_RANGE_M = 20_000.0
SUBSTEPS_PER_HOUR = 4
WIND_DRIFT_AMM15 = 0.015
WIND_DRIFT_FALLBACK = 0.03
NEARSHORE_M = 500.0
CROSS_SHORE_K_FACTOR = 0.1
DISTANCE_CAP_M = 600.0

FIELD_YOUNG_AGE_H = 6.0
FIELD_YOUNG_ITERS = 8  # at 1 mask cell: sigma ~ 2 cells
FIELD_OLD_ITERS = 18  # at 2 mask cells: sigma ~ 3 coarse cells
FIELD_TILE_M = 50_000.0
# Explicit diffusion moves mass at most one cell per iteration: 18 coarse (200 m) cells
# = 3.6 km, so a 4 km halo makes each tile's core exact at the seams.
FIELD_HALO_M = 4_000.0
EXPORT_DLON = 0.0015
EXPORT_DLAT = 0.0009
EXPORT_LOG_DECADES = 2.5  # matches the map colour range; fainter tails are not exported
PARTICLE_SAMPLE_PER_FRAME = 1500
RECEPTOR_SEARCH_M = 1000.0
RNG_SEED = 20261221


# ---------------------------------------------------------------------------
# Land mask
# ---------------------------------------------------------------------------


@dataclass
class LandMask:
    """OSGB36 boolean land mask (True = land) with vectorised lookups."""

    grid: np.ndarray  # shape (ny, nx)
    cell_m: float = 1000.0
    source: str = MASK_SOURCE_GENERALISED
    coast: np.ndarray | None = None  # cells a shoreline passes through (display exclusion)
    _dist: np.ndarray | None = field(default=None, repr=False)

    # -- point lookups -----------------------------------------------------
    def land_at(self, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
        """Vectorised land test. Points outside the grid count as water."""
        xs = np.asarray(xs, dtype=float)
        ys = np.asarray(ys, dtype=float)
        ix = np.floor(xs / self.cell_m).astype(np.int64)
        iy = np.floor(ys / self.cell_m).astype(np.int64)
        ny, nx = self.grid.shape
        inside = (ix >= 0) & (iy >= 0) & (ix < nx) & (iy < ny)
        out = np.zeros(xs.shape, dtype=bool)
        out[inside] = self.grid[iy[inside], ix[inside]]
        return out

    def is_land(self, easting: float, northing: float) -> bool:
        return bool(self.land_at(np.array([easting]), np.array([northing]))[0])

    def is_clear_water(self, easting: float, northing: float, radius_cells: int = 1) -> bool:
        """Return whether a point and its immediate neighbourhood are water."""
        ix = int(easting // self.cell_m)
        iy = int(northing // self.cell_m)
        ny, nx = self.grid.shape
        y0, y1 = max(0, iy - radius_cells), min(ny, iy + radius_cells + 1)
        x0, x1 = max(0, ix - radius_cells), min(nx, ix + radius_cells + 1)
        if y0 >= y1 or x0 >= x1:
            return True
        return not bool(self.grid[y0:y1, x0:x1].any())

    def path_is_water(
        self, x0: np.ndarray, y0: np.ndarray, x1: np.ndarray, y1: np.ndarray
    ) -> np.ndarray:
        """Vectorised segment test sampled at half-cell spacing (endpoint included)."""
        x0 = np.asarray(x0, dtype=float)
        y0 = np.asarray(y0, dtype=float)
        x1 = np.asarray(x1, dtype=float)
        y1 = np.asarray(y1, dtype=float)
        if x0.size == 0:
            return np.zeros(0, dtype=bool)
        length = np.hypot(x1 - x0, y1 - y0)
        steps = max(1, int(math.ceil(float(length.max()) / (0.5 * self.cell_m))))
        frac = np.arange(1, steps + 1, dtype=float) / steps
        xs = x0[:, None] + (x1 - x0)[:, None] * frac[None, :]
        ys = y0[:, None] + (y1 - y0)[:, None] * frac[None, :]
        return ~self.land_at(xs, ys).any(axis=1)

    def is_water_path(self, start_e: float, start_n: float, end_e: float, end_n: float) -> bool:
        return bool(
            self.path_is_water(
                np.array([start_e]), np.array([start_n]), np.array([end_e]), np.array([end_n])
            )[0]
        )

    # -- distance to shore and shore normal ----------------------------------
    def _distance_cells(self) -> np.ndarray:
        """Capped distance from each cell to land, in cells (0 on land), uint8."""
        if self._dist is None:
            cap = max(1, int(round(DISTANCE_CAP_M / self.cell_m)))
            dist = np.full(self.grid.shape, cap + 1, dtype=np.uint8)
            dist[self.grid] = 0
            grown = self.grid
            cross = ndimage.generate_binary_structure(2, 1)
            square = ndimage.generate_binary_structure(2, 2)
            for k in range(1, cap + 1):
                # Alternate 4- and 8-neighbour growth: an octagonal distance estimate.
                grown = ndimage.binary_dilation(grown, structure=cross if k % 2 else square)
                dist[grown & (dist > k)] = k
            self._dist = dist
        return self._dist

    def distance_m(self, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
        """Approximate distance to land (m), capped at about ``DISTANCE_CAP_M``."""
        dist = self._distance_cells()
        ix = np.clip(np.floor(np.asarray(xs) / self.cell_m).astype(np.int64), 0, dist.shape[1] - 1)
        iy = np.clip(np.floor(np.asarray(ys) / self.cell_m).astype(np.int64), 0, dist.shape[0] - 1)
        return dist[iy, ix].astype(float) * self.cell_m

    def normal_xy(self, xs: np.ndarray, ys: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Unit vectors pointing away from land (zero where undefined, e.g. open sea)."""
        dist = self._distance_cells().astype(np.int16)
        ny, nx = dist.shape
        ix = np.clip(np.floor(np.asarray(xs) / self.cell_m).astype(np.int64), 2, nx - 3)
        iy = np.clip(np.floor(np.asarray(ys) / self.cell_m).astype(np.int64), 2, ny - 3)
        gx = np.zeros(ix.shape, dtype=float)
        gy = np.zeros(ix.shape, dtype=float)
        for d in (1, 2):
            gx += (dist[iy, ix + d] - dist[iy, ix - d]) / d
            gy += (dist[iy + d, ix] - dist[iy - d, ix]) / d
        mag = np.hypot(gx, gy)
        ok = mag > 1e-9
        nxv = np.where(ok, gx / np.where(ok, mag, 1.0), 0.0)
        nyv = np.where(ok, gy / np.where(ok, mag, 1.0), 0.0)
        return nxv, nyv

    def outward_normal(self, easting: float, northing: float) -> tuple[float, float]:
        """Estimate a unit vector from land toward open water for source placement."""
        radius = max(4, int(round(800.0 / self.cell_m)))
        ix = int(easting // self.cell_m)
        iy = int(northing // self.cell_m)
        ny, nx = self.grid.shape
        y0, y1 = max(0, iy - radius), min(ny, iy + radius + 1)
        x0, x1 = max(0, ix - radius), min(nx, ix + radius + 1)
        if y0 >= y1 or x0 >= x1:
            return (0.0, -1.0)
        win = ~self.grid[y0:y1, x0:x1]
        dy, dx = np.mgrid[y0 - iy : y1 - iy, x0 - ix : x1 - ix]
        r = np.hypot(dx, dy)
        w = np.where(win & (r > 0), 1.0 / np.where(r > 0, r, 1.0), 0.0)
        gx = float((dx * w).sum())
        gy = float((dy * w).sum())
        mag = math.hypot(gx, gy)
        if mag < 1e-6:
            return (0.0, -1.0)
        return (gx / mag, gy / mag)

    def find_water_release(
        self,
        easting: float,
        northing: float,
        nx: float,
        ny: float,
        search_m: float = 3000.0,
    ) -> tuple[float, float]:
        """Nearest open-water release point for a coastal or river-mouth source."""
        if self.is_clear_water(easting, northing):
            return (easting, northing)
        step_m = 0.5 * self.cell_m
        for step in range(1, int(search_m / step_m) + 1):
            ce = easting + nx * step * step_m
            cn = northing + ny * step * step_m
            if self.is_clear_water(ce, cn):
                return (ce, cn)
        radius = max(6, int(math.ceil(search_m / self.cell_m)))
        ix = int(easting // self.cell_m)
        iy = int(northing // self.cell_m)
        gy_n, gx_n = self.grid.shape
        y0, y1 = max(0, iy - radius), min(gy_n, iy + radius + 1)
        x0, x1 = max(0, ix - radius), min(gx_n, ix + radius + 1)
        if y0 >= y1 or x0 >= x1:
            return (easting, northing)
        land = self.grid[y0:y1, x0:x1]
        clear = ~ndimage.binary_dilation(land, structure=np.ones((3, 3), dtype=bool))
        for candidates in (clear, ~land):
            cy, cx = np.nonzero(candidates)
            if cy.size:
                d2 = (cy + y0 - iy) ** 2 + (cx + x0 - ix) ** 2
                k = int(np.argmin(d2))
                return ((cx[k] + x0 + 0.5) * self.cell_m, (cy[k] + y0 + 0.5) * self.cell_m)
        return (easting, northing)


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
    """Load the 100 m OSM mask (local rebuild or packaged), else the generalised 1 km fallback.

    The fallback is reinforced with inland river nodes and carved at sea
    outlets, as before. The OSM mask needs neither: river nodes lie inside
    tidal estuaries that OSM maps as water.
    """
    mask_path = find_mask_path(store.root_dir)
    cached = load_mask(mask_path) if mask_path is not None else None
    if cached is not None:
        grid, mask_cell, source, coast = cached
        return LandMask(grid=grid, cell_m=mask_cell, source=source, coast=coast)

    nx = int(UK_EASTING_MAX // cell_m) + 1
    ny = int(UK_NORTHING_MAX // cell_m) + 1
    coastline_grid = _build_coastline_grid(cell_m)
    grid = coastline_grid if coastline_grid is not None else np.zeros((ny, nx), dtype=bool)

    rows = store.query_df(
        "SELECT easting, northing FROM river_nodes WHERE is_sea_outlet = FALSE"
    ).to_dicts()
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

    return LandMask(grid=grid, cell_m=cell_m, source=MASK_SOURCE_GENERALISED)


# ---------------------------------------------------------------------------
# Forcing helpers
# ---------------------------------------------------------------------------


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
    ) + u_s2 * math.sin(2.0 * math.pi * t_hours_unix / S2_TIDAL_PERIOD_HOURS + phase_offset)
    return speed * tangent_x, speed * tangent_y


def okubo_sigma_m(age_hours: float, sigma_0: float = INITIAL_PUFF_SIGMA_M) -> float:
    """Gaussian spread sigma (m) after ``age_hours`` with constant K_h."""
    tau_s = max(0.0, age_hours) * 3600.0
    return math.sqrt(sigma_0 * sigma_0 + 2.0 * OKUBO_KH_M2_S * tau_s)


def _grid_key(lat: float, lon: float, grid_deg: float) -> tuple[float, float]:
    return (round(round(lat / grid_deg) * grid_deg, 4), round(round(lon / grid_deg) * grid_deg, 4))


async def fetch_marine_and_wind_grid(
    coords: list[tuple[float, float]],
    forecast_days: int = 4,
    grid_deg: float = 0.25,
    include_currents: bool = True,
) -> dict[tuple[float, float], dict[str, dict[str, float]]]:
    """Fetch Open-Meteo Marine surface currents and 10 m wind on ``grid_deg`` cells."""
    cells = sorted({_grid_key(lat, lon, grid_deg) for lat, lon in coords})
    if not cells:
        return {}

    out: dict[tuple[float, float], dict[str, dict[str, float]]] = {}
    sem = asyncio.Semaphore(4)
    headers = {"User-Agent": "csodata-observatory/2.0 (+https://github.com/csodata)"}

    async with httpx.AsyncClient(timeout=20.0, headers=headers, follow_redirects=True) as client:

        async def _fetch_cell(glat: float, glon: float) -> None:
            cell_data: dict[str, dict[str, float]] = {
                "u_cur": {},
                "v_cur": {},
                "u_wind": {},
                "v_wind": {},
            }
            async with sem:
                if include_currents:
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
                        for ts, vel_kmh, deg in zip(
                            mh.get("time") or [],
                            mh.get("ocean_current_velocity") or [],
                            mh.get("ocean_current_direction") or [],
                            strict=False,
                        ):
                            if vel_kmh is None or deg is None:
                                continue
                            spd_ms = float(vel_kmh) / 3.6
                            rad = math.radians(float(deg))
                            # Oceanographic "going to" convention
                            cell_data["u_cur"][str(ts)] = spd_ms * math.sin(rad)
                            cell_data["v_cur"][str(ts)] = spd_ms * math.cos(rad)
                    except Exception:  # noqa: BLE001
                        pass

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
                    for ts, wspd_kmh, wdeg in zip(
                        wh.get("time") or [],
                        wh.get("wind_speed_10m") or [],
                        wh.get("wind_direction_10m") or [],
                        strict=False,
                    ):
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


@dataclass
class SourceForcing:
    """Per-source hourly forcing aligned to the model timestamps (NaN = missing)."""

    u_cur: np.ndarray  # (n_src, n_steps)
    v_cur: np.ndarray
    u_wind: np.ndarray
    v_wind: np.ndarray
    tangent: np.ndarray  # (n_src, 2) alongshore unit vector for the synthetic tide
    gridded: GriddedCurrents | None
    tier: str
    wind_factor: float
    reason: str = ""

    def velocity(
        self,
        xs: np.ndarray,
        ys: np.ndarray,
        src: np.ndarray,
        step_idx: int,
        t_unix_s: float,
    ) -> tuple[np.ndarray, np.ndarray]:
        uw = np.nan_to_num(self.u_wind[src, step_idx])
        vw = np.nan_to_num(self.v_wind[src, step_idx])
        if self.gridded is not None:
            uc, vc = self.gridded.sample(xs, ys, t_unix_s)
        else:
            uc = self.u_cur[src, step_idx]
            vc = self.v_cur[src, step_idx]
            missing = np.isnan(uc) | np.isnan(vc)
            if missing.any():
                # Synthetic tide only where no current value exists: never on top of one.
                t_h = t_unix_s / 3600.0
                speed = 0.55 * math.sin(2.0 * math.pi * t_h / M2_TIDAL_PERIOD_HOURS) + 0.18 * math.sin(
                    2.0 * math.pi * t_h / S2_TIDAL_PERIOD_HOURS
                )
                tide_u = speed * self.tangent[src, 0]
                tide_v = speed * self.tangent[src, 1]
                uc = np.where(missing, tide_u, uc)
                vc = np.where(missing, tide_v, vc)
        return uc + self.wind_factor * uw, vc + self.wind_factor * vw


def _build_source_forcing(
    sources: list[dict[str, Any]],
    t_dts: list[datetime],
    fetch_live: bool,
    data_dir: Path,
    land_at: Any = None,
) -> SourceForcing:
    n_src = len(sources)
    n_steps = len(t_dts)
    u_cur = np.full((n_src, n_steps), np.nan)
    v_cur = np.full((n_src, n_steps), np.nan)
    u_wind = np.full((n_src, n_steps), np.nan)
    v_wind = np.full((n_src, n_steps), np.nan)
    tangent = np.array([[s["tx"], s["ty"]] for s in sources], dtype=float).reshape(n_src, 2)

    gridded: GriddedCurrents | None = None
    reason = "offline"
    if fetch_live:
        lats = [s["lat"] for s in sources]
        lons = [s["lon"] for s in sources]
        gridded, reason = fetch_amm15_currents(
            t_dts[0] - timedelta(hours=1),
            t_dts[-1] + timedelta(hours=1),
            cache_dir=data_dir / "cache" / "amm15",
            land_at=land_at,
        )
        try:
            weather = asyncio.run(
                fetch_marine_and_wind_grid(
                    list(zip(lats, lons, strict=True)), include_currents=gridded is None
                )
            )
        except Exception:  # noqa: BLE001
            weather = {}
        keys = [dt.strftime("%Y-%m-%dT%H:00") for dt in t_dts]
        for i, s in enumerate(sources):
            cell = weather.get(_grid_key(s["lat"], s["lon"], 0.25), {})
            for j, key in enumerate(keys):
                if key in cell.get("u_cur", {}):
                    u_cur[i, j] = cell["u_cur"][key]
                    v_cur[i, j] = cell["v_cur"][key]
                if key in cell.get("u_wind", {}):
                    u_wind[i, j] = cell["u_wind"][key]
                    v_wind[i, j] = cell["v_wind"][key]

    if gridded is not None:
        tier, wind_factor = FORCING_AMM15, WIND_DRIFT_AMM15
    elif np.isfinite(u_cur).any():
        tier, wind_factor = FORCING_OPEN_METEO, WIND_DRIFT_FALLBACK
    else:
        tier, wind_factor = FORCING_SYNTHETIC, WIND_DRIFT_FALLBACK
    return SourceForcing(
        u_cur=u_cur,
        v_cur=v_cur,
        u_wind=u_wind,
        v_wind=v_wind,
        tangent=tangent,
        gridded=gridded,
        tier=tier,
        wind_factor=wind_factor,
        reason=reason,
    )


# ---------------------------------------------------------------------------
# Particle transport
# ---------------------------------------------------------------------------


def advance_particles(
    mask: LandMask,
    px: np.ndarray,
    py: np.ndarray,
    dx: np.ndarray,
    dy: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Move particles by (dx, dy) without crossing land.

    A blocked step is reflected about the local shore normal; if the reflected
    step is also blocked (or no normal is defined) the particle stays put.
    Returns new positions and a boolean array of shoreline contacts.
    """
    cx = px + dx
    cy = py + dy
    ok = mask.path_is_water(px, py, cx, cy)
    contact = ~ok
    if contact.any():
        bx, by = px[contact], py[contact]
        ddx, ddy = dx[contact], dy[contact]
        nxv, nyv = mask.normal_xy(bx, by)
        dot = ddx * nxv + ddy * nyv
        toward = dot < 0
        rx = np.where(toward, ddx - 2.0 * dot * nxv, ddx)
        ry = np.where(toward, ddy - 2.0 * dot * nyv, ddy)
        undefined = (nxv == 0) & (nyv == 0)
        rx[undefined] = 0.0
        ry[undefined] = 0.0
        ok2 = mask.path_is_water(bx, by, bx + rx, by + ry)
        cx[contact] = np.where(ok2, bx + rx, bx)
        cy[contact] = np.where(ok2, by + ry, by)
    return cx, cy, contact


def random_walk_step(
    mask: LandMask,
    xs: np.ndarray,
    ys: np.ndarray,
    dt_s: float,
    rng: np.random.Generator,
    k_h: float = OKUBO_KH_M2_S,
) -> tuple[np.ndarray, np.ndarray]:
    """Random displacement with nearshore cross-shore damping and Visser drift.

    Away from the shore the walk is isotropic with diffusivity ``k_h``. Within
    ``NEARSHORE_M`` the cross-shore diffusivity ramps linearly from
    ``CROSS_SHORE_K_FACTOR * k_h`` at the waterline to ``k_h``. The Visser
    (1997) correction adds a seaward drift dK/dn * dt and evaluates K half a
    drift step ahead, which keeps a uniform concentration uniform.
    """
    n = xs.size
    std_iso = math.sqrt(2.0 * k_h * dt_s)
    zx = rng.standard_normal(n)
    zy = rng.standard_normal(n)
    if n == 0:
        return zx, zy
    dist = mask.distance_m(xs, ys)
    near = dist < NEARSHORE_M
    dx = zx * std_iso
    dy = zy * std_iso
    if near.any():
        nxv, nyv = mask.normal_xy(xs[near], ys[near])
        has_normal = (nxv != 0) | (nyv != 0)
        slope = (1.0 - CROSS_SHORE_K_FACTOR) / NEARSHORE_M  # dF/dn per metre
        drift = k_h * slope * dt_s  # dK/dn * dt (m), seaward
        d_eval = np.minimum(dist[near] + 0.5 * drift, NEARSHORE_M)
        factor = CROSS_SHORE_K_FACTOR + (1.0 - CROSS_SHORE_K_FACTOR) * d_eval / NEARSHORE_M
        z_along = zx[near] * (-nyv) + zy[near] * nxv
        z_cross = zx[near] * nxv + zy[near] * nyv
        cross = z_cross * std_iso * np.sqrt(factor) + drift
        along = z_along * std_iso
        ndx = along * (-nyv) + cross * nxv
        ndy = along * nxv + cross * nyv
        dx_near = np.where(has_normal, ndx, dx[near])
        dy_near = np.where(has_normal, ndy, dy[near])
        dx[near] = dx_near
        dy[near] = dy_near
    return dx, dy


# ---------------------------------------------------------------------------
# Masked concentration field
# ---------------------------------------------------------------------------


def masked_diffusion(values: np.ndarray, water: np.ndarray, iterations: int) -> np.ndarray:
    """Explicit no-flux diffusion restricted to ``water`` cells (mass conserving).

    Flux moves only between edge-adjacent water cells, so mass cannot cross a
    land cell however thin; mass already in a non-water cell stays where it is.
    Each iteration adds a variance of 0.5 cell^2 per axis.
    """
    c = np.asarray(values, dtype=np.float64).copy()
    w = water.astype(np.float64)
    alpha = 0.25
    # Pair weights: alpha where both neighbours are water. Leading axes are layers.
    wx = alpha * (w[:, 1:] * w[:, :-1])
    wy = alpha * (w[1:, :] * w[:-1, :])
    for _ in range(iterations):
        fx = wx * (c[..., :, 1:] - c[..., :, :-1])
        fy = wy * (c[..., 1:, :] - c[..., :-1, :])
        c[..., :, :-1] += fx
        c[..., :, 1:] -= fx
        c[..., :-1, :] += fy
        c[..., 1:, :] -= fy
    return c


@dataclass
class FieldWindow:
    """A tile of mask cells: the field is computed on core + halo, exported on the core."""

    ix0: int
    iy0: int
    nx: int
    ny: int
    core: tuple[int, int, int, int]  # (x0, y0, x1, y1) in window cell indices, end-exclusive
    water: np.ndarray  # fine water mask (ny, nx)
    display: np.ndarray  # water cells no shoreline passes through (export footprint)
    coarse_water: np.ndarray  # 2x2 block water mask
    pixel_cell: np.ndarray = field(default_factory=lambda: np.zeros(0, dtype=np.int64))
    lon0: float = 0.0
    lat1: float = 0.0
    width: int = 0
    height: int = 0


def _plan_windows(mask: LandMask, xs: np.ndarray, ys: np.ndarray) -> list[FieldWindow]:
    """Fixed tiles of ``FIELD_TILE_M`` that hold particles within their core plus halo."""
    if xs.size == 0:
        return []
    tile, halo = FIELD_TILE_M, FIELD_HALO_M
    keys: set[tuple[int, int]] = set()
    for ddx in (-halo, halo):
        for ddy in (-halo, halo):
            tx = np.floor((xs + ddx) / tile).astype(np.int64)
            ty = np.floor((ys + ddy) / tile).astype(np.int64)
            keys.update(zip(tx.tolist(), ty.tolist(), strict=True))
    gy_n, gx_n = mask.grid.shape
    cell = mask.cell_m
    windows: list[FieldWindow] = []
    for tx, ty in sorted(keys):
        core_x0 = int(round(tx * tile / cell))
        core_y0 = int(round(ty * tile / cell))
        core_x1 = min(gx_n, int(round((tx + 1) * tile / cell)))
        core_y1 = min(gy_n, int(round((ty + 1) * tile / cell)))
        if core_x1 <= max(core_x0, 0) or core_y1 <= max(core_y0, 0):
            continue
        h = int(round(halo / cell))
        ix0 = max(0, core_x0 - h)
        iy0 = max(0, core_y0 - h)
        ix1 = min(gx_n, core_x1 + h)
        iy1 = min(gy_n, core_y1 + h)
        # Even sizes so 2x2 coarse blocks tile exactly.
        ix1 -= (ix1 - ix0) % 2
        iy1 -= (iy1 - iy0) % 2
        if ix1 - ix0 < 2 or iy1 - iy0 < 2:
            continue
        water = ~mask.grid[iy0:iy1, ix0:ix1]
        if not water.any():
            continue
        blocks = water.reshape((iy1 - iy0) // 2, 2, (ix1 - ix0) // 2, 2).sum(axis=(1, 3))
        display = water.copy()
        if mask.coast is not None:
            display &= ~mask.coast[iy0:iy1, ix0:ix1]
        windows.append(
            FieldWindow(
                ix0=ix0,
                iy0=iy0,
                nx=ix1 - ix0,
                ny=iy1 - iy0,
                core=(
                    max(core_x0, 0) - ix0,
                    max(core_y0, 0) - iy0,
                    min(core_x1, ix1) - ix0,
                    min(core_y1, iy1) - iy0,
                ),
                water=water,
                display=display,
                coarse_water=blocks >= 2,
            )
        )
    return windows


def _diffuse_cropped(
    rows: np.ndarray,
    cols: np.ndarray,
    masses: np.ndarray,
    water: np.ndarray,
    iterations: int,
) -> tuple[np.ndarray, tuple[slice, slice]]:
    """Deposit and diffuse on the particles' bounding box padded by the diffusion reach.

    Explicit diffusion moves mass at most one cell per iteration, so the crop is exact.
    """
    pad = iterations + 1
    ny, nx = water.shape
    y0, y1 = max(0, int(rows.min()) - pad), min(ny, int(rows.max()) + pad + 1)
    x0, x1 = max(0, int(cols.min()) - pad), min(nx, int(cols.max()) + pad + 1)
    grid = np.zeros((masses.shape[0], y1 - y0, x1 - x0), dtype=np.float64)
    for k in range(masses.shape[0]):
        np.add.at(grid[k], (rows - y0, cols - x0), masses[k])
    out = masked_diffusion(grid, water[y0:y1, x0:x1], iterations)
    return out, (slice(y0, y1), slice(x0, x1))


def _upsample2(coarse: np.ndarray) -> np.ndarray:
    """Bilinear 2x upsampling of (layers, ny, nx), conserving each layer's total."""
    fine = ndimage.zoom(coarse, (1, 2, 2), order=1, mode="nearest", grid_mode=True)
    fine = np.maximum(fine, 0.0)
    for k in range(coarse.shape[0]):
        tot_c = float(coarse[k].sum())
        tot_f = float(fine[k].sum())
        if tot_f > 0:
            fine[k] *= tot_c / tot_f
    return fine


def _window_field(
    win: FieldWindow,
    cell_m: float,
    xs: np.ndarray,
    ys: np.ndarray,
    masses: np.ndarray,
    young: np.ndarray,
) -> np.ndarray:
    """Masked concentration (mass per fine cell) for one window, one layer per mass row.

    ``masses`` has shape (layers, particles); the result has shape (layers, ny, nx).
    """
    masses = np.atleast_2d(masses)
    n_layers = masses.shape[0]
    out = np.zeros((n_layers, win.ny, win.nx), dtype=np.float64)
    ix = np.floor(xs / cell_m).astype(np.int64) - win.ix0
    iy = np.floor(ys / cell_m).astype(np.int64) - win.iy0
    inside = (ix >= 0) & (iy >= 0) & (ix < win.nx) & (iy < win.ny)
    if not inside.any():
        return out
    ix, iy, m, yg = ix[inside], iy[inside], masses[:, inside], young[inside]
    if yg.any():
        part, (sy, sx) = _diffuse_cropped(iy[yg], ix[yg], m[:, yg], win.water, FIELD_YOUNG_ITERS)
        out[:, sy, sx] += part
    old = ~yg
    if old.any():
        part, (sy, sx) = _diffuse_cropped(
            iy[old] // 2, ix[old] // 2, m[:, old], win.coarse_water, FIELD_OLD_ITERS
        )
        fine = _upsample2(part)
        fy = slice(sy.start * 2, sy.stop * 2)
        fx = slice(sx.start * 2, sx.stop * 2)
        out[:, fy, fx] += fine
    out[:, ~win.water] = 0.0
    return out


def _prepare_window_pixels(win: FieldWindow, cell_m: float) -> None:
    """Map a regular WGS84 pixel grid over the window to fine water cells (-1 = none)."""
    to_wgs = Transformer.from_crs("EPSG:27700", "EPSG:4326", always_xy=True)
    to_osgb = Transformer.from_crs("EPSG:4326", "EPSG:27700", always_xy=True)
    cx0, cy0, cx1, cy1 = win.core
    e0, e1 = (win.ix0 + cx0) * cell_m, (win.ix0 + cx1) * cell_m
    n0, n1 = (win.iy0 + cy0) * cell_m, (win.iy0 + cy1) * cell_m
    lons, lats = to_wgs.transform([e0, e1, e0, e1], [n0, n0, n1, n1])
    lon0 = math.floor(min(lons) / EXPORT_DLON) * EXPORT_DLON
    lon1 = math.ceil(max(lons) / EXPORT_DLON) * EXPORT_DLON
    lat0 = math.floor(min(lats) / EXPORT_DLAT) * EXPORT_DLAT
    lat1 = math.ceil(max(lats) / EXPORT_DLAT) * EXPORT_DLAT
    width = int(round((lon1 - lon0) / EXPORT_DLON))
    height = int(round((lat1 - lat0) / EXPORT_DLAT))
    col = np.arange(width)
    row = np.arange(height)
    plon = lon0 + (col + 0.5) * EXPORT_DLON
    plat = lat1 - (row + 0.5) * EXPORT_DLAT  # row 0 = north edge
    glon, glat = np.meshgrid(plon, plat)
    flat_display = win.display.ravel()

    def _cells(
        lon_arr: np.ndarray, lat_arr: np.ndarray, bounds: tuple[int, int, int, int]
    ) -> np.ndarray:
        x0, y0, x1, y1 = bounds
        pe, pn = to_osgb.transform(lon_arr.ravel(), lat_arr.ravel())
        ix = np.floor(np.asarray(pe) / cell_m).astype(np.int64) - win.ix0
        iy = np.floor(np.asarray(pn) / cell_m).astype(np.int64) - win.iy0
        ok = (ix >= x0) & (iy >= y0) & (ix < x1) & (iy < y1)
        out = np.full(ix.shape, -1, dtype=np.int64)
        out[ok] = iy[ok] * win.nx + ix[ok]
        out[(out >= 0) & ~flat_display[np.maximum(out, 0)]] = -1
        return out

    # The centre decides which tile draws a pixel. Corners may lie in the halo: testing
    # them against the core dropped every pixel on a tile join from both tiles.
    cell = _cells(glon, glat, win.core)
    # A pixel is drawn only if its whole footprint (all four corners) is in
    # water cells that no shoreline crosses, so it can never cover land.
    for sx in (-0.5, 0.5):
        for sy in (-0.5, 0.5):
            corner = _cells(glon + sx * EXPORT_DLON, glat + sy * EXPORT_DLAT, (0, 0, win.nx, win.ny))
            cell[corner < 0] = -1
    win.pixel_cell = cell
    win.lon0 = lon0
    win.lat1 = lat1
    win.width = width
    win.height = height


PLUME_FIELD_FILE = "plume_field.bin"
PLUME_BACT_FILE = "plume_field_bact.bin"
PLUME_PARTICLES_FILE = "plume_particles.bin"
FIELD_Q_LEVELS = 63  # codes 1..63 (0 = no value): about 10% steps over 2.5 decades


def _varint(values: np.ndarray) -> bytes:
    """Unsigned LEB128 encoding of non-negative integers."""
    out = bytearray()
    for v in np.asarray(values, dtype=np.int64).tolist():
        while v >= 0x80:
            out.append((v & 0x7F) | 0x80)
            v >>= 7
        out.append(v)
    return bytes(out)


def _quantise(vals: np.ndarray, v_max: float, decades: float) -> np.ndarray:
    with np.errstate(divide="ignore"):
        rel = np.log10(np.maximum(vals, 1e-30) / v_max)
    q = 1 + np.round((rel + decades) / decades * (FIELD_Q_LEVELS - 1))
    q = np.where(rel < -decades, 0, np.clip(q, 1, FIELD_Q_LEVELS))
    return q.astype(np.int16)


def _delta_bytes(q: np.ndarray) -> bytes:
    """Neighbour deltas modulo 256: smooth fields compress far better this way."""
    return (np.diff(q, prepend=0).astype(np.int16) & 0xFF).astype(np.uint8).tobytes()


def encode_plume_field(field_result: dict[str, Any]) -> dict[str, bytes]:
    """Encode the sparse per-frame field as two deflate-compressed files.

    ``plume_field.bin`` holds the header, the cell indices and the persistent
    tracer; ``plume_field_bact.bin`` holds the E. coli tracer for the same
    cells and is fetched only when that tracer is shown.

    Main file, before compression: u32 header length, UTF-8 JSON header, the
    index section, then the persistent section (lengths in the header). For
    each frame and window, the index section has a LEB128 run count, then
    (start delta, run length) pairs; the value sections have one byte per cell,
    the code minus the previous cell's code, modulo 256. A code q > 0 decodes to
    ``v_max * 10 ** ((q - 1) / (levels - 1) * decades - decades)``.
    """
    header = {k: v for k, v in field_result.items() if k != "frames"}
    v_max_p = field_result["v_max_pers"] or 1.0
    v_max_b = field_result["v_max_bact"] or 1.0
    decades = field_result["log_decades"]
    index_sec = bytearray()
    pers_sec = bytearray()
    bact_sec = bytearray()
    for frame in field_result["frames"]:
        for idx, pers, bact in frame:
            order = np.argsort(idx)
            idx, pers, bact = np.asarray(idx)[order], pers[order], bact[order]
            qp = _quantise(pers, v_max_p, decades)
            qb = _quantise(bact, v_max_b, decades)
            keep = (qp > 0) | (qb > 0)
            idx, qp, qb = idx[keep].astype(np.int64), qp[keep], qb[keep]
            if idx.size == 0:
                index_sec += b"\x00"
                continue
            breaks = np.flatnonzero(np.diff(idx) != 1) + 1
            starts = idx[np.r_[0, breaks]]
            ends = idx[np.r_[breaks - 1, idx.size - 1]]
            pairs = np.empty(2 * starts.size, dtype=np.int64)
            pairs[0::2] = np.diff(starts, prepend=0)
            pairs[1::2] = ends - starts + 1
            index_sec += _varint(np.array([starts.size])) + _varint(pairs)
            pers_sec += _delta_bytes(qp)
            bact_sec += _delta_bytes(qb)
    header.update(
        {
            "encoding": "runs-leb128+delta-q",
            "q_levels": FIELD_Q_LEVELS,
            "index_bytes": len(index_sec),
            "pers_bytes": len(pers_sec),
            "bact_file": PLUME_BACT_FILE,
        }
    )
    head = json.dumps(header, separators=(",", ":")).encode("utf-8")
    main = struct.pack("<I", len(head)) + head + bytes(index_sec) + bytes(pers_sec)
    return {
        PLUME_FIELD_FILE: zlib.compress(main, level=9),
        PLUME_BACT_FILE: zlib.compress(bytes(bact_sec), level=9),
    }


def encode_particles(particle_frames: list[list[list[float]]]) -> bytes:
    """Sampled particles per frame: u32 count, then int32 lon x1e4, int32 lat x1e4, u8 origin."""
    out = bytearray()
    for frame in particle_frames:
        arr = np.asarray(frame, dtype=float).reshape(-1, 3)
        out += struct.pack("<I", arr.shape[0])
        out += np.round(arr[:, 0] * 1e4).astype("<i4").tobytes()
        out += np.round(arr[:, 1] * 1e4).astype("<i4").tobytes()
        out += arr[:, 2].astype(np.uint8).tobytes()
    return zlib.compress(bytes(out), level=9)


# ---------------------------------------------------------------------------
# Sources and receptors
# ---------------------------------------------------------------------------


def _gather_direct_sources(
    store: LakehouseStore, t_dts: list[datetime]
) -> list[dict[str, Any]]:
    """Direct coastal and near-mouth estuarine CSOs active in the window, with hourly flux."""
    t0, t_end = t_dts[0], t_dts[-1]
    n_steps = len(t_dts)
    direct_rows = store.query_df(
        """
        SELECT
            e.asset_uid, e.start_utc, e.end_utc, e.is_ongoing, a.site_name, a.lat, a.lon,
            a.osgb_easting, a.osgb_northing, a.hydro_receptor_class, s.dist_to_sea_km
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
    ).to_dicts()

    seen_ongoing = {str(r["asset_uid"]) for r in direct_rows if r.get("is_ongoing")}
    live_rows = store.query_df(
        """
        WITH latest_obs AS (
            SELECT asset_uid, observed_at_utc, status_code, status_start_utc,
                ROW_NUMBER() OVER (PARTITION BY asset_uid ORDER BY observed_at_utc DESC) AS rn
            FROM monitor_observations
        )
        SELECT
            o.asset_uid, COALESCE(o.status_start_utc, o.observed_at_utc) AS start_utc,
            a.site_name, a.lat, a.lon, a.osgb_easting, a.osgb_northing,
            a.hydro_receptor_class, s.dist_to_sea_km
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
    ).to_dicts()
    for row in live_rows:
        if str(row["asset_uid"]) not in seen_ongoing:
            direct_rows.append({**row, "end_utc": t_end, "is_ongoing": True})

    series: dict[str, dict[str, Any]] = {}
    for r in direct_rows:
        uid = str(r["asset_uid"])
        s_dt = ensure_utc(r["start_utc"])
        e_dt = ensure_utc(r["end_utc"]) or t_end
        if s_dt is None:
            continue
        e_dt = max(e_dt, s_dt)
        if uid not in series:
            ex, ny = r.get("osgb_easting"), r.get("osgb_northing")
            if ex is None or ny is None:
                ex, ny = wgs84_to_osgb(r["lat"], r["lon"])
            if ex is None or ny is None:
                continue
            series[uid] = {
                "source_id": uid,
                "source_name": r.get("site_name") or uid,
                "source_type": "direct_coastal",
                "easting": float(ex),
                "northing": float(ny),
                "lat": float(r["lat"]),
                "lon": float(r["lon"]),
                "flux": np.zeros(n_steps, dtype=float),
            }
        arr = series[uid]["flux"]
        for i, dt in enumerate(t_dts):
            win_start = dt - timedelta(hours=1)
            if e_dt >= win_start and s_dt <= dt:
                ov_s = max(s_dt, win_start)
                ov_e = min(e_dt, dt)
                frac = max(0.25, (ov_e - ov_s).total_seconds() / 3600.0)
                arr[i] = max(arr[i], min(1.0, frac))
    return list(series.values())


def _load_receptors(store: LakehouseStore) -> list[dict[str, Any]]:
    rows = store.query_df(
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
        ORDER BY 1
        """
    ).to_dicts()
    receptors: list[dict[str, Any]] = []
    for r in rows:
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
                }
            )
    return receptors


def _nearest_water_cell(mask: LandMask, easting: float, northing: float) -> tuple[int, int] | None:
    """(row, col) of the water cell nearest a point, within ``RECEPTOR_SEARCH_M``."""
    ix = int(easting // mask.cell_m)
    iy = int(northing // mask.cell_m)
    ny, nx = mask.grid.shape
    r = int(math.ceil(RECEPTOR_SEARCH_M / mask.cell_m))
    y0, y1 = max(0, iy - r), min(ny, iy + r + 1)
    x0, x1 = max(0, ix - r), min(nx, ix + r + 1)
    if y0 >= y1 or x0 >= x1:
        return None
    wy, wx = np.nonzero(~mask.grid[y0:y1, x0:x1])
    if wy.size == 0:
        return None
    d2 = (wy + y0 - iy) ** 2 + (wx + x0 - ix) ** 2
    k = int(np.argmin(d2))
    if d2[k] > r * r:
        return None
    return int(wy[k] + y0), int(wx[k] + x0)


@dataclass
class ReceptorKernel:
    """Weight of a unit of particle mass in each nearby cell on one receptor's field value.

    The field is linear in particle mass and masked diffusion is symmetric, so diffusing a
    unit mass from the receptor's cell gives the weight of every cell on that receptor.
    This equals ``_window_field`` at the cell without computing the rest of the field.
    """

    row0: int  # south-west corner (mask cells, even so 2x2 coarse blocks line up)
    col0: int
    young: np.ndarray  # (n, n) fine cells
    old: np.ndarray  # (n / 2, n / 2) coarse cells


def _receptor_kernel(mask: LandMask, row: int, col: int) -> ReceptorKernel:
    half = 2 * (FIELD_OLD_ITERS + 2)
    row0, col0 = (row - half) // 2 * 2, (col - half) // 2 * 2
    n = 2 * half + 4
    ny, nx = mask.grid.shape
    rows, cols = np.arange(row0, row0 + n), np.arange(col0, col0 + n)
    in_y, in_x = (rows >= 0) & (rows < ny), (cols >= 0) & (cols < nx)
    water = np.zeros((n, n), dtype=bool)
    water[np.ix_(in_y, in_x)] = ~mask.grid[np.ix_(rows[in_y], cols[in_x])]
    unit = np.zeros((n, n))
    unit[row - row0, col - col0] = 1.0
    young = masked_diffusion(unit, water, FIELD_YOUNG_ITERS)

    # Old particles: transpose of the bilinear 2x upsampling (weights 3/4 and 1/4 per
    # axis; a coarse cell's mass is shared by four fine cells), then coarse diffusion.
    coarse_water = water.reshape(n // 2, 2, n // 2, 2).sum(axis=(1, 3)) >= 2
    (cy, odd_y), (cx, odd_x) = divmod(row - row0, 2), divmod(col - col0, 2)
    coarse = np.zeros((n // 2, n // 2))
    for yy, wy in ((cy, 0.75), (cy + (1 if odd_y else -1), 0.25)):
        for xx, wx in ((cx, 0.75), (cx + (1 if odd_x else -1), 0.25)):
            coarse[yy, xx] += wy * wx / 4.0
    return ReceptorKernel(row0, col0, young, masked_diffusion(coarse, coarse_water, FIELD_OLD_ITERS))


def _add_receptor_loads(
    loads: np.ndarray,
    kernels: list[ReceptorKernel | None],
    cell_m: float,
    xs: np.ndarray,
    ys: np.ndarray,
    ages: np.ndarray,
    src: np.ndarray,
    masses: np.ndarray,
) -> None:
    """Add one hour's field value at each receptor to ``loads`` (receptors, sources)."""
    if xs.size == 0:
        return
    iy = np.floor(ys / cell_m).astype(np.int64)
    order = np.argsort(iy, kind="stable")
    iy = iy[order]
    ix = np.floor(xs / cell_m).astype(np.int64)[order]
    for r_i, ker in enumerate(kernels):
        if ker is None:
            continue
        n = ker.young.shape[0]
        lo, hi = np.searchsorted(iy, [ker.row0, ker.row0 + n])
        k = lo + np.flatnonzero((ix[lo:hi] >= ker.col0) & (ix[lo:hi] < ker.col0 + n))
        if k.size == 0:
            continue
        dy, dx, p = iy[k] - ker.row0, ix[k] - ker.col0, order[k]
        weight = np.where(
            ages[p] < FIELD_YOUNG_AGE_H, ker.young[dy, dx], ker.old[dy // 2, dx // 2]
        )
        loads[r_i] += np.bincount(src[p], weights=weight * masses[p], minlength=loads.shape[1])


# ---------------------------------------------------------------------------
# Model run
# ---------------------------------------------------------------------------


def _empty_result(**extra: Any) -> dict[str, Any]:
    return {
        "particle_frames": [],
        "plume_field": None,
        "bathing_water_attribution": [],
        "marine_sources": 0,
        **extra,
    }


def simulate_coastal_plumes(
    store: LakehouseStore,
    river_result: RiverTransportResult,
    fetch_live_marine: bool = True,
    particles_per_source_hour: int = PARTICLES_PER_SOURCE_HOUR,
    land_mask: LandMask | None = None,
    receptor_particles_per_source_hour: int = RECEPTOR_PARTICLES_PER_SOURCE_HOUR,
    seed: int = RNG_SEED,
) -> dict[str, Any]:
    """Run the water-bounded particle model for direct coastal CSOs and river mouths.

    Every source releases ``particles_per_source_hour`` particles for the map. Sources near
    a receptor release ``receptor_particles_per_source_hour`` in all: the extra ones follow
    the same physics but count only towards ``bathing_water_attribution``.
    """
    timestamps = river_result.timestamps
    if not timestamps:
        return _empty_result()

    t_dts: list[datetime] = []
    for ts in timestamps:
        dt = ensure_utc(datetime.fromisoformat(ts))
        assert dt is not None
        t_dts.append(dt)
    n_steps = len(t_dts)

    sources: list[dict[str, Any]] = _gather_direct_sources(store, t_dts)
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
        return _empty_result(particle_frames=[[] for _ in range(n_steps)])
    # Random draws are taken in source order, which SQL does not guarantee.
    sources.sort(key=lambda s: s["source_id"])

    mask = land_mask if land_mask is not None else build_gb_land_mask(store)
    land_repositioned_sources = 0
    unplaceable_sources = 0
    placed: list[dict[str, Any]] = []
    for src in sources:
        nx, ny = mask.outward_normal(src["easting"], src["northing"])
        src["tx"], src["ty"] = -ny, nx
        src["release_e"], src["release_n"] = mask.find_water_release(
            src["easting"], src["northing"], nx, ny
        )
        if mask.is_land(src["release_e"], src["release_n"]):
            unplaceable_sources += 1
            continue
        if (src["release_e"], src["release_n"]) != (src["easting"], src["northing"]):
            land_repositioned_sources += 1
        placed.append(src)
    sources = placed
    base_meta = {
        "land_repositioned_sources": land_repositioned_sources,
        "unplaceable_sources": unplaceable_sources,
        "mask_source": mask.source,
    }
    if not sources:
        return _empty_result(particle_frames=[[] for _ in range(n_steps)], **base_meta)

    forcing = _build_source_forcing(
        sources, t_dts, fetch_live_marine, store.root_dir, land_at=mask.land_at
    )
    receptors = _load_receptors(store)
    receptor_cells = [_nearest_water_cell(mask, r["easting"], r["northing"]) for r in receptors]
    kernels = [_receptor_kernel(mask, *cell) if cell else None for cell in receptor_cells]
    receptor_loads = np.zeros((len(receptors), len(sources)))
    n_map = particles_per_source_hour
    n_released = np.full(len(sources), n_map, dtype=np.int64)
    cell_rc = np.array([c for c in receptor_cells if c], dtype=float).reshape(-1, 2)
    cell_n, cell_e = ((cell_rc + 0.5) * mask.cell_m).T
    for s_i, src in enumerate(sources):
        d_m = np.hypot(cell_e - src["release_e"], cell_n - src["release_n"])
        if d_m.min(initial=np.inf) <= RECEPTOR_SOURCE_RANGE_M:
            n_released[s_i] = max(n_map, receptor_particles_per_source_hour)
    rng = np.random.default_rng(seed)
    to_wgs = Transformer.from_crs("EPSG:27700", "EPSG:4326", always_xy=True)

    # Particle state. bact and pers are the mass a particle carries on the map, so its
    # share of the receptor index is pers * n_map / n_released[source].
    px = np.zeros(0)
    py = np.zeros(0)
    bact = np.zeros(0)
    pers = np.zeros(0)
    age = np.zeros(0)
    src_idx = np.zeros(0, dtype=np.int64)
    is_rm = np.zeros(0, dtype=np.int8)
    on_map = np.zeros(0, dtype=bool)
    shoreline_contacts = 0
    snapshots: list[dict[str, np.ndarray]] = []
    dt_sub = 3600.0 / SUBSTEPS_PER_HOUR

    for step_idx, dt in enumerate(t_dts):
        t_unix = dt.timestamp()
        k_bact = BACT_DECAY_DAY_K if 7 <= dt.hour <= 18 else BACT_DECAY_NIGHT_K

        if px.size:
            age = age + 1.0
            bact = bact * math.exp(-k_bact)
            alive = (age <= PARTICLE_LIFETIME_H) & (pers >= 0.01 / n_map)
            px, py, bact, pers, age, src_idx, is_rm, on_map = (
                a[alive] for a in (px, py, bact, pers, age, src_idx, is_rm, on_map)
            )
            for sub in range(SUBSTEPS_PER_HOUR):
                t_sub = t_unix - 3600.0 + sub * dt_sub
                u1, v1 = forcing.velocity(px, py, src_idx, step_idx, t_sub)
                mx = px + 0.5 * dt_sub * u1
                my = py + 0.5 * dt_sub * v1
                u2, v2 = forcing.velocity(mx, my, src_idx, step_idx, t_sub + 0.5 * dt_sub)
                rx, ry = random_walk_step(mask, px, py, dt_sub, rng)
                px, py, contact = advance_particles(
                    mask, px, py, u2 * dt_sub + rx, v2 * dt_sub + ry
                )
                shoreline_contacts += int((contact & on_map).sum())

        # Emit this hour's particles
        new_x: list[np.ndarray] = []
        new_y: list[np.ndarray] = []
        new_b: list[np.ndarray] = []
        new_p: list[np.ndarray] = []
        new_s: list[np.ndarray] = []
        new_r: list[np.ndarray] = []
        new_m: list[np.ndarray] = []
        for s_i, src in enumerate(sources):
            if src["source_type"] == "river_mouth":
                b_m = float(src["bact_flux"][step_idx])
                p_m = float(src["pers_flux"][step_idx])
                rm = 1
            else:
                b_m = p_m = float(src["flux"][step_idx])
                rm = 0
            if p_m < 0.01:
                continue
            n_per = int(n_released[s_i])
            jx = src["release_e"] + rng.normal(0.0, RELEASE_SIGMA_M, n_per)
            jy = src["release_n"] + rng.normal(0.0, RELEASE_SIGMA_M, n_per)
            bad = ~mask.path_is_water(
                np.full(n_per, src["release_e"]), np.full(n_per, src["release_n"]), jx, jy
            )
            jx[bad] = src["release_e"]
            jy[bad] = src["release_n"]
            new_x.append(jx)
            new_y.append(jy)
            new_b.append(np.full(n_per, b_m / n_map))
            new_p.append(np.full(n_per, p_m / n_map))
            new_s.append(np.full(n_per, s_i, dtype=np.int64))
            new_r.append(np.full(n_per, rm, dtype=np.int8))
            new_m.append(np.arange(n_per) < n_map)
        if new_x:
            px = np.concatenate([px, *new_x])
            py = np.concatenate([py, *new_y])
            bact = np.concatenate([bact, *new_b])
            pers = np.concatenate([pers, *new_p])
            age = np.concatenate([age, np.full(sum(a.size for a in new_x), 0.5)])
            src_idx = np.concatenate([src_idx, *new_s])
            is_rm = np.concatenate([is_rm, *new_r])
            on_map = np.concatenate([on_map, *new_m])

        _add_receptor_loads(
            receptor_loads,
            kernels,
            mask.cell_m,
            px,
            py,
            age,
            src_idx,
            pers * (n_map / n_released)[src_idx],
        )
        snapshots.append(
            {
                "x": px[on_map],
                "y": py[on_map],
                "bact": bact[on_map],
                "pers": pers[on_map],
                "age": age[on_map],
                "rm": is_rm[on_map],
            }
        )

    # Field windows over every particle position in the run
    all_x = np.concatenate([s["x"] for s in snapshots]) if snapshots else np.zeros(0)
    all_y = np.concatenate([s["y"] for s in snapshots]) if snapshots else np.zeros(0)
    windows = _plan_windows(mask, all_x, all_y)
    for win in windows:
        _prepare_window_pixels(win, mask.cell_m)

    frames_sparse: list[list[tuple[np.ndarray, np.ndarray, np.ndarray]]] = []
    particle_frames: list[list[list[float]]] = []
    v_max_p = 0.0
    v_max_b = 0.0
    land_cells_nonzero = 0
    for snap in snapshots:
        young = snap["age"] < FIELD_YOUNG_AGE_H
        frame_sparse: list[tuple[np.ndarray, np.ndarray, np.ndarray]] = []
        for win in windows:
            layers = np.vstack(
                [
                    snap["pers"] * (snap["rm"] == 0),
                    snap["pers"] * (snap["rm"] == 1),
                    snap["bact"],
                ]
            )
            f_direct, f_river, f_bact = _window_field(
                win, mask.cell_m, snap["x"], snap["y"], layers, young
            )
            f_pers = f_direct + f_river
            land_cells_nonzero += int(((f_pers > 0) & ~win.water).sum())

            valid = win.pixel_cell >= 0
            pix_idx = np.nonzero(valid)[0]
            cells = win.pixel_cell[valid]
            vp = f_pers.ravel()[cells]
            vb = f_bact.ravel()[cells]
            nz = (vp > 0) | (vb > 0)
            frame_sparse.append(
                (pix_idx[nz].astype(np.int64), vp[nz].astype(np.float32), vb[nz].astype(np.float32))
            )
            if nz.any():
                v_max_p = max(v_max_p, float(vp[nz].max()))
                v_max_b = max(v_max_b, float(vb[nz].max()))
        frames_sparse.append(frame_sparse)

        # Sampled particle dots for the optional layer (always in water)
        n = snap["x"].size
        if n:
            pick = (
                np.sort(rng.choice(n, PARTICLE_SAMPLE_PER_FRAME, replace=False))
                if n > PARTICLE_SAMPLE_PER_FRAME
                else np.arange(n)
            )
            lons, lats = to_wgs.transform(snap["x"][pick], snap["y"][pick])
            particle_frames.append(
                [
                    [round(float(lo), 4), round(float(la), 4), int(rm)]
                    for lo, la, rm in zip(lons, lats, snap["rm"][pick], strict=True)
                ]
            )
        else:
            particle_frames.append([])

    bw_attr: list[dict[str, Any]] = []
    river_source = np.array([src["source_type"] == "river_mouth" for src in sources])
    for rec, load in zip(receptors, receptor_loads, strict=True):
        tot = float(load.sum())
        if tot <= 0:
            continue
        river = float(load[river_source].sum())
        by_name: dict[str, float] = {}
        for s_i in np.flatnonzero(load):
            name = sources[s_i]["source_name"]
            by_name[name] = by_name.get(name, 0.0) + float(load[s_i])
        top_src = sorted(by_name.items(), key=lambda x: -x[1])[:4]
        bw_attr.append(
            {
                "receptor_name": rec["name"],
                "receptor_type": rec["type"],
                "lat": rec["lat"],
                "lon": rec["lon"],
                "total_exposure": round(tot, 4),
                "direct_coastal_pct": round((tot - river) / tot * 100.0, 1),
                "inland_river_pct": round(river / tot * 100.0, 1),
                "top_sources": [name for name, _ in top_src],
            }
        )
    bw_attr.sort(key=lambda x: -x["total_exposure"])

    plume_field = {
        "version": 2,
        "timestamps": timestamps,
        "dlon": EXPORT_DLON,
        "dlat": EXPORT_DLAT,
        "windows": [
            {"lon0": round(w.lon0, 6), "lat1": round(w.lat1, 6), "w": w.width, "h": w.height}
            for w in windows
        ],
        "v_max_pers": v_max_p,
        "v_max_bact": v_max_b,
        "log_decades": EXPORT_LOG_DECADES,
        "units": "relative CSO-hour index per 100 m cell",
        "forcing_tier": forcing.tier,
        "forcing_note": forcing.reason,
        "mask_source": mask.source,
        "mask_attribution": OSM_ATTRIBUTION if mask.source != MASK_SOURCE_GENERALISED else "",
        "land_cells_nonzero": land_cells_nonzero,
        "frames": frames_sparse,
    }

    return {
        "particle_frames": particle_frames,
        "plume_field": plume_field,
        "bathing_water_attribution": bw_attr[:200],
        "marine_sources": len(sources),
        "river_mouth_sources": sum(1 for s in sources if s["source_type"] == "river_mouth"),
        "direct_coastal_sources": sum(1 for s in sources if s["source_type"] == "direct_coastal"),
        "shoreline_contacts": shoreline_contacts,
        "forcing_tier": forcing.tier,
        "land_cells_nonzero": land_cells_nonzero,
        **base_meta,
    }
