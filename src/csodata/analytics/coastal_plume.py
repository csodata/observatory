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
* Repeatability: each particle draws its random numbers from its own source, release hour
  and number, so nothing else in the run affects its path. A later build that sees the same
  release and currents gets the same path, and can use the stored field (``plume_cache.py``).
* Receptors: exposure is the value of that field at the receptor's water cell, read
  through the smoothing kernel of that one cell. Sources near a receptor release
  extra particles that count only here, which cuts random noise at little cost.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import mmap
import multiprocessing
import os
import pickle
import struct
import tempfile
import zlib
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import numpy as np
from pyproj import Transformer, proj_version_str
from scipy import ndimage

from csodata.analytics.marine_forcing import (
    FORCING_AMM15,
    FORCING_OPEN_METEO,
    FORCING_SYNTHETIC,
    GriddedCurrents,
    fetch_amm15_currents,
)
from csodata.analytics.plume_cache import (
    Floors,
    HourStore,
    TileHour,
    from_codes,
    hour_path,
    prune_hours,
    to_codes,
)
from csodata.analytics.point_forcing import VARIABLES, sync_point_forcing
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
OPEN_SEA_BLOCK_M = 1000.0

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
# Part of every stored field's digest. Raise it when the field's method changes in a way
# that the constants above do not show.
FIELD_VERSION = 1
# Stored fields keep values this many times fainter than the map draws, so that they still
# serve when the highest value, which sets what is drawn, comes down.
FLOOR_MARGIN = 3.0
PEAK_SAMPLE_HOURS = 12


def worker_count() -> int:
    """Threads for the model: the processors this process may use, at most eight."""
    count = getattr(os, "process_cpu_count", os.cpu_count)() or 1
    return max(1, min(8, count))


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
    _open: np.ndarray | None = field(default=None, repr=False)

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

    def _open_sea(self) -> np.ndarray:
        """Blocks of ``OPEN_SEA_BLOCK_M`` with no land in them or in the eight around them."""
        if self._open is None:
            k = max(1, int(round(OPEN_SEA_BLOCK_M / self.cell_m)))
            ny, nx = self.grid.shape
            padded = np.pad(self.grid, ((0, -ny % k), (0, -nx % k)))
            land = padded.reshape(padded.shape[0] // k, k, padded.shape[1] // k, k).any(axis=(1, 3))
            self._open = ~ndimage.binary_dilation(land, structure=np.ones((3, 3), dtype=bool))
        return self._open

    def path_is_water(
        self, x0: np.ndarray, y0: np.ndarray, x1: np.ndarray, y1: np.ndarray
    ) -> np.ndarray:
        """Vectorised segment test sampled at half-cell spacing (endpoint included).

        The number of samples depends only on a segment's own length, so the answer for
        one segment never depends on the others.
        """
        x0 = np.asarray(x0, dtype=float)
        y0 = np.asarray(y0, dtype=float)
        dx = np.asarray(x1, dtype=float) - x0
        dy = np.asarray(y1, dtype=float) - y0
        out = np.ones(x0.shape, dtype=bool)
        if x0.size == 0:
            return out
        length = np.hypot(dx, dy)
        # Most steps start too far from land to reach it. First by the distance grid, whose
        # value d means land is more than d - 1 cells away, centre to centre.
        near = self._distance_cells()
        ix = np.clip(np.floor(x0 / self.cell_m).astype(np.int64), 0, near.shape[1] - 1)
        iy = np.clip(np.floor(y0 / self.cell_m).astype(np.int64), 0, near.shape[0] - 1)
        reach = length >= (near[iy, ix] - 2.5) * self.cell_m
        # Then by blocks: a step shorter than a block that starts in open sea.
        open_sea = self._open_sea()
        block = max(1, int(round(OPEN_SEA_BLOCK_M / self.cell_m))) * self.cell_m
        bx = np.floor(x0 / block).astype(np.int64)
        by = np.floor(y0 / block).astype(np.int64)
        inside = (bx >= 0) & (by >= 0) & (bx < open_sea.shape[1]) & (by < open_sea.shape[0])
        clear = np.zeros(x0.shape, dtype=bool)
        clear[inside] = open_sea[by[inside], bx[inside]]
        check = np.flatnonzero(reach & (~clear | (length >= block)))
        # At least one sample per half cell, in multiples of four to keep the groups few.
        steps = np.maximum(1, np.ceil(length[check] / (2.0 * self.cell_m))).astype(np.int64) * 4
        for n in np.unique(steps):
            i = check[steps == n]
            frac = np.arange(1, n + 1, dtype=float) / n
            xs = x0[i, None] + dx[i, None] * frac
            ys = y0[i, None] + dy[i, None] * frac
            out[i] = ~self.land_at(xs, ys).any(axis=1)
        return out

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

    def prepare(self) -> None:
        """Work out the lookup grids now, before threads share this mask."""
        self._distance_cells()
        self._open_sea()

    def distance_m(self, xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
        """Approximate distance to land (m), capped at about ``DISTANCE_CAP_M``."""
        dist = self._distance_cells()
        ix = np.clip(np.floor(np.asarray(xs) / self.cell_m).astype(np.int64), 0, dist.shape[1] - 1)
        iy = np.clip(np.floor(np.asarray(ys) / self.cell_m).astype(np.int64), 0, dist.shape[0] - 1)
        return dist[iy, ix].astype(float) * self.cell_m

    def normal_xy(self, xs: np.ndarray, ys: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Unit vectors pointing away from land (zero where undefined, e.g. open sea)."""
        dist = self._distance_cells()
        ny, nx = dist.shape
        ix = np.clip(np.floor(np.asarray(xs) / self.cell_m).astype(np.int64), 2, nx - 3)
        iy = np.clip(np.floor(np.asarray(ys) / self.cell_m).astype(np.int64), 2, ny - 3)
        gx = np.zeros(ix.shape, dtype=float)
        gy = np.zeros(ix.shape, dtype=float)
        for d in (1, 2):
            gx += (dist[iy, ix + d].astype(np.int16) - dist[iy, ix - d]) / d
            gy += (dist[iy + d, ix].astype(np.int16) - dist[iy - d, ix]) / d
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
    forecast_days: int = 2,
    grid_deg: float = 0.25,
    include_currents: bool = True,
    past_days: int = 3,
) -> dict[tuple[float, float], dict[str, dict[str, float]]]:
    """Fetch Open-Meteo Marine surface currents and 10 m wind on ``grid_deg`` cells.

    A cell lacks the keys of a feed whose request failed or was not made.
    """
    cells = sorted({_grid_key(lat, lon, grid_deg) for lat, lon in coords})
    if not cells:
        return {}

    out: dict[tuple[float, float], dict[str, dict[str, float]]] = {}
    sem = asyncio.Semaphore(4)
    headers = {"User-Agent": "csodata-observatory/2.0 (+https://github.com/csodata)"}

    async with httpx.AsyncClient(timeout=20.0, headers=headers, follow_redirects=True) as client:

        async def _fetch_cell(glat: float, glon: float) -> None:
            cell_data: dict[str, dict[str, float]] = {}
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
                                "past_days": past_days,
                                "forecast_days": forecast_days,
                                "timezone": "UTC",
                            },
                            max_retries=2,
                            base_delay=1.0,
                        )
                        cell_data["u_cur"], cell_data["v_cur"] = {}, {}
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
                            "past_days": past_days,
                            "forecast_days": forecast_days,
                            "timezone": "UTC",
                        },
                        max_retries=2,
                        base_delay=1.0,
                    )
                    cell_data["u_wind"], cell_data["v_wind"] = {}, {}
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
        include_currents = gridded is None

        async def _fetch(
            cells: list[tuple[float, float]], past_days: int
        ) -> dict[tuple[float, float], dict[str, dict[str, float]]]:
            return await fetch_marine_and_wind_grid(
                cells, include_currents=include_currents, past_days=past_days
            )

        keys = [_grid_key(lat, lon, 0.25) for lat, lon in zip(lats, lons, strict=True)]
        point = asyncio.run(
            sync_point_forcing(
                keys,
                t_dts[0],
                t_dts[-1],
                data_dir / "cache" / "open_meteo" / "point_forcing.npz",
                _fetch,
                datetime.now(UTC),
                currents=include_currents,
            )
        )
        row = {cell: i for i, cell in enumerate(point.cells)}
        rows = np.array([row[k] for k in keys], dtype=np.int64)
        per_source = dict(zip(VARIABLES, point.values[:, rows, :n_steps], strict=True))
        u_wind, v_wind = per_source["u_wind"], per_source["v_wind"]
        if include_currents:
            u_cur, v_cur = per_source["u_cur"], per_source["v_cur"]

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

_GOLDEN = np.uint64(0x9E3779B97F4A7C15)
_RELEASE_DRAW = 0  # draw numbers from 1 on belong to the substeps after release


def _mix64(z: np.ndarray) -> np.ndarray:
    """SplitMix64 finaliser: scatters 64-bit integers so that near inputs look unrelated."""
    z = (z ^ (z >> np.uint64(30))) * np.uint64(0xBF58476D1CE4E5B9)
    z = (z ^ (z >> np.uint64(27))) * np.uint64(0x94D049BB133111EB)
    return z ^ (z >> np.uint64(31))


def source_key(source_id: str, seed: int) -> int:
    digest = hashlib.blake2b(f"{seed}:{source_id}".encode(), digest_size=8).digest()
    return int.from_bytes(digest, "little")


def particle_keys(source: int, release_hour: int, n: int) -> np.ndarray:
    """One 64-bit key per particle, from its source, release hour and number alone."""
    base = np.array([source ^ (release_hour * 0xD1342543DE82EF95 & 0xFFFFFFFFFFFFFFFF)], np.uint64)
    return _mix64(_mix64(base) + np.arange(1, n + 1, dtype=np.uint64) * _GOLDEN)


def particle_normals(keys: np.ndarray, draw: np.ndarray | int) -> tuple[np.ndarray, np.ndarray]:
    """Two independent standard normal values per particle for draw number ``draw``.

    A particle's draws do not depend on which other particles are in the run, unlike draws
    taken in turn from one stream.
    """
    at = np.atleast_1d(np.asarray(draw, dtype=np.uint64)) * np.uint64(2)
    a = _mix64(keys + (at + np.uint64(1)) * _GOLDEN)
    b = _mix64(keys + (at + np.uint64(2)) * _GOLDEN)
    r = np.sqrt(-2.0 * np.log(((a >> np.uint64(11)).astype(float) + 0.5) * 2.0**-53))
    angle = (b >> np.uint64(11)).astype(float) * (2.0 * math.pi * 2.0**-53)
    return r * np.cos(angle), r * np.sin(angle)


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
    zx: np.ndarray,
    zy: np.ndarray,
    k_h: float = OKUBO_KH_M2_S,
) -> tuple[np.ndarray, np.ndarray]:
    """Random displacement with nearshore cross-shore damping and Visser drift.

    ``zx`` and ``zy`` are standard normal values, one pair per particle.

    Away from the shore the walk is isotropic with diffusivity ``k_h``. Within
    ``NEARSHORE_M`` the cross-shore diffusivity ramps linearly from
    ``CROSS_SHORE_K_FACTOR * k_h`` at the waterline to ``k_h``. The Visser
    (1997) correction adds a seaward drift dK/dn * dt and evaluates K half a
    drift step ahead, which keeps a uniform concentration uniform.
    """
    std_iso = math.sqrt(2.0 * k_h * dt_s)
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
    fx = np.empty_like(c[..., :, 1:])
    fy = np.empty_like(c[..., 1:, :])
    for _ in range(iterations):
        np.subtract(c[..., :, 1:], c[..., :, :-1], out=fx)
        np.subtract(c[..., 1:, :], c[..., :-1, :], out=fy)
        fx *= wx
        fy *= wy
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
    key: tuple[int, int] = (0, 0)  # tile column and row on the national grid
    digest: str = ""  # of everything about the tile that shapes its field
    pixel_cell: np.ndarray = field(default_factory=lambda: np.zeros(0, dtype=np.int64))
    lon0: float = 0.0
    lat1: float = 0.0
    width: int = 0
    height: int = 0
    # Pixels that are drawn, and the cell under each
    pix: np.ndarray = field(default_factory=lambda: np.zeros(0, dtype=np.int32))
    pix_cell: np.ndarray = field(default_factory=lambda: np.zeros(0, dtype=np.int32))


def _tile_members(
    mask: LandMask, xs: np.ndarray, ys: np.ndarray
) -> dict[tuple[int, int], np.ndarray]:
    """Particles in each tile's core plus halo, as ascending indices by tile key."""
    if xs.size == 0:
        return {}
    cells = int(round(FIELD_TILE_M / mask.cell_m))
    halo = int(round(FIELD_HALO_M / mask.cell_m))
    ix = np.floor(xs / mask.cell_m).astype(np.int64)
    iy = np.floor(ys / mask.cell_m).astype(np.int64)
    x_lo, x_hi = (ix - halo) // cells, (ix + halo) // cells
    y_lo, y_hi = (iy - halo) // cells, (iy + halo) // cells
    parts_x, parts_y, parts_i = [], [], []
    for tx, x_new in ((x_lo, None), (x_hi, x_hi != x_lo)):
        for ty, y_new in ((y_lo, None), (y_hi, y_hi != y_lo)):
            use = np.ones(ix.size, dtype=bool)
            if x_new is not None:
                use &= x_new
            if y_new is not None:
                use &= y_new
            i = np.flatnonzero(use)
            parts_x.append(tx[i])
            parts_y.append(ty[i])
            parts_i.append(i)
    tx, ty, i = (np.concatenate(p) for p in (parts_x, parts_y, parts_i))
    order = np.lexsort((i, ty, tx))
    tx, ty, i = tx[order], ty[order], i[order]
    starts = np.flatnonzero(np.r_[True, (np.diff(tx) != 0) | (np.diff(ty) != 0)])
    return {
        (int(tx[a]), int(ty[a])): i[a:b]
        for a, b in zip(starts, np.r_[starts[1:], tx.size], strict=True)
    }


def _plan_windows(mask: LandMask, xs: np.ndarray, ys: np.ndarray) -> list[FieldWindow]:
    """Fixed tiles of ``FIELD_TILE_M`` that hold particles within their core plus halo."""
    windows = (_window_at(mask, *key) for key in sorted(_tile_members(mask, xs, ys)))
    return [w for w in windows if w is not None]


def _window_at(mask: LandMask, tx: int, ty: int) -> FieldWindow | None:
    """The tile in column ``tx`` and row ``ty``, or None if it holds no water."""
    gy_n, gx_n = mask.grid.shape
    cell = mask.cell_m
    core_x0 = int(round(tx * FIELD_TILE_M / cell))
    core_y0 = int(round(ty * FIELD_TILE_M / cell))
    core_x1 = min(gx_n, int(round((tx + 1) * FIELD_TILE_M / cell)))
    core_y1 = min(gy_n, int(round((ty + 1) * FIELD_TILE_M / cell)))
    if core_x1 <= max(core_x0, 0) or core_y1 <= max(core_y0, 0):
        return None
    h = int(round(FIELD_HALO_M / cell))
    ix0 = max(0, core_x0 - h)
    iy0 = max(0, core_y0 - h)
    ix1 = min(gx_n, core_x1 + h)
    iy1 = min(gy_n, core_y1 + h)
    # Even sizes so 2x2 coarse blocks tile exactly.
    ix1 -= (ix1 - ix0) % 2
    iy1 -= (iy1 - iy0) % 2
    if ix1 - ix0 < 2 or iy1 - iy0 < 2:
        return None
    water = ~mask.grid[iy0:iy1, ix0:ix1]
    if not water.any():
        return None
    blocks = water.reshape((iy1 - iy0) // 2, 2, (ix1 - ix0) // 2, 2).sum(axis=(1, 3))
    display = water.copy()
    if mask.coast is not None:
        display &= ~mask.coast[iy0:iy1, ix0:ix1]
    core = (
        max(core_x0, 0) - ix0,
        max(core_y0, 0) - iy0,
        min(core_x1, ix1) - ix0,
        min(core_y1, iy1) - iy0,
    )
    shape = (FIELD_VERSION, proj_version_str, cell, ix0, iy0, water.shape, core)
    grid = (EXPORT_DLON, EXPORT_DLAT, FIELD_YOUNG_ITERS, FIELD_OLD_ITERS)
    digest = hashlib.blake2b(repr((shape, grid)).encode(), digest_size=16)
    digest.update(np.packbits(water).tobytes())
    digest.update(np.packbits(display).tobytes())
    return FieldWindow(
        ix0=ix0,
        iy0=iy0,
        nx=ix1 - ix0,
        ny=iy1 - iy0,
        core=core,
        water=water,
        display=display,
        coarse_water=blocks >= 2,
        key=(tx, ty),
        digest=digest.hexdigest(),
    )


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
    win.pix = np.flatnonzero(cell >= 0).astype(np.int32)
    win.pix_cell = cell[win.pix].astype(np.int32)
    win.lon0 = lon0
    win.lat1 = lat1
    win.width = width
    win.height = height


def _load_or_prepare_pixels(win: FieldWindow, cell_m: float, cache_dir: Path | None) -> None:
    """``_prepare_window_pixels``, from the cache when the tile has not changed."""
    path = None if cache_dir is None else cache_dir / "tiles" / f"{win.digest}.npz"
    if path is not None:
        try:
            with np.load(path) as d:
                win.pix, win.pix_cell = (np.cumsum(d[k], dtype=np.int32) for k in ("pix", "cell"))
                win.lon0, win.lat1 = (float(v) for v in d["corner"])
                win.width, win.height = (int(v) for v in d["size"])
            return
        except (OSError, KeyError, ValueError):
            pass  # not cached yet, or unreadable: work it out
    _prepare_window_pixels(win, cell_m)
    win.pixel_cell = np.zeros(0, dtype=np.int64)  # pix and pix_cell hold all that is needed
    if path is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp.npz")
        np.savez_compressed(
            tmp,
            pix=np.diff(win.pix, prepend=0),  # differences compress far better
            cell=np.diff(win.pix_cell, prepend=0),
            corner=[win.lon0, win.lat1],
            size=[win.width, win.height],
        )
        tmp.replace(path)


@dataclass
class ParticleHour:
    """Particles on the map at one hour, ordered by source, then release hour, then number."""

    x: np.ndarray
    y: np.ndarray
    pers: np.ndarray
    bact: np.ndarray
    age: np.ndarray
    rm: np.ndarray  # 1 = from a river mouth


def _tile_hour(
    win: FieldWindow,
    cell_m: float,
    hour: ParticleHour,
    members: np.ndarray,
    store: HourStore,
    drawn: Floors | None,
) -> tuple[str, TileHour, bool]:
    """The field on one tile for one hour: its digest, the field, and whether it is new.

    It comes from ``store`` when nothing in the tile changed. ``drawn`` is the smallest
    value of each tracer that the map can show, or None when only the highest is wanted.
    """
    xs, ys = hour.x[members], hour.y[members]
    masses = np.vstack([hour.pers[members], hour.bact[members]])
    young = hour.age[members] < FIELD_YOUNG_AGE_H
    # The field depends on the cells that particles are in, not on where they are inside them.
    digest = hashlib.blake2b(win.digest.encode(), digest_size=16)
    for part in (
        np.floor(xs / cell_m).astype(np.int32),
        np.floor(ys / cell_m).astype(np.int32),
        young,
        masses.astype(np.float32),
    ):
        digest.update(part.tobytes())
    key = digest.hexdigest()
    found = store.entries.get(key)
    if found is not None and (drawn is None or found.covers(drawn)):
        return key, found, False
    pers, bact = _window_field(win, cell_m, xs, ys, masses, young).reshape(2, -1)[:, win.pix_cell]
    floors = (drawn[0] / FLOOR_MARGIN, drawn[1] / FLOOR_MARGIN) if drawn else (0.0, 0.0)
    codes = to_codes(pers, floors[0]), to_codes(bact, floors[1])
    kept = (codes[0] > 0) | (codes[1] > 0)
    return key, TileHour(win.pix[kept], codes[0][kept], codes[1][kept], floors), True


PLUME_FIELD_FILE = "plume_field.bin"
PLUME_BACT_FILE = "plume_field_bact.bin"
PLUME_PARTICLES_FILE = "plume_particles.bin"
# The same three layers for the hours before the statistics window.
EARLIER_FIELD_FILES = ("plume_field_earlier.bin", "plume_field_bact_earlier.bin")
EARLIER_PARTICLES_FILE = "plume_particles_earlier.bin"
FIELD_Q_LEVELS = 63  # codes 1..63 (0 = no value): about 10% steps over 2.5 decades


def _varint(values: np.ndarray) -> bytes:
    """Unsigned LEB128 encoding of non-negative integers."""
    v = np.asarray(values, dtype=np.uint64)
    size = np.ones(v.shape, dtype=np.int64)
    for k in range(1, 10):
        size += v >= np.uint64(1 << (7 * k))
    at = np.cumsum(size) - size
    out = np.zeros(int(size.sum()), dtype=np.uint8)
    for k in range(int(size.max(initial=0))):
        more = size > k
        low = (v[more] >> np.uint64(7 * k)) & np.uint64(0x7F)
        out[at[more] + k] = low + np.where(size[more] > k + 1, 0x80, 0).astype(np.uint64)
    return out.tobytes()


def _quantise(vals: np.ndarray, v_max: float, decades: float) -> np.ndarray:
    with np.errstate(divide="ignore"):
        rel = np.log10(np.maximum(vals, 1e-30) / v_max)
    q = 1 + np.round((rel + decades) / decades * (FIELD_Q_LEVELS - 1))
    q = np.where(rel < -decades, 0, np.clip(q, 1, FIELD_Q_LEVELS))
    return q.astype(np.int16)


def _delta_bytes(q: np.ndarray) -> bytes:
    """Neighbour deltas modulo 256: smooth fields compress far better this way."""
    return (np.diff(q, prepend=0).astype(np.int16) & 0xFF).astype(np.uint8).tobytes()


def encode_plume_field(
    field_result: dict[str, Any], files: tuple[str, str] = (PLUME_FIELD_FILE, PLUME_BACT_FILE)
) -> dict[str, bytes]:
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
            "bact_file": files[1],
        }
    )
    head = json.dumps(header, separators=(",", ":")).encode("utf-8")
    main = struct.pack("<I", len(head)) + head + bytes(index_sec) + bytes(pers_sec)
    # Compression is most of the work, and runs well on threads.
    with ThreadPoolExecutor(2) as pool:
        packed = pool.map(lambda raw: zlib.compress(raw, level=9), (main, bytes(bact_sec)))
        return dict(zip(files, packed, strict=True))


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


@dataclass
class _Run:
    """What every batch of sources shares."""

    mask: LandMask
    sources: list[dict[str, Any]]
    forcing: SourceForcing
    kernels: list[ReceptorKernel | None]
    t_dts: list[datetime]
    n_released: np.ndarray
    n_map: int
    first_frame: int  # earlier hours only build up the particles already at sea
    first_stats: int  # receptor loads and shoreline contacts count from here
    seed: int


@dataclass
class _Batch:
    hours: list[ParticleHour]
    loads: np.ndarray  # (receptors, sources in the batch)
    contacts: int


def _hourly_flux(src: dict[str, Any], step: int) -> tuple[float, float]:
    """(E. coli, persistent) release in one hour."""
    if src["source_type"] == "river_mouth":
        return float(src["bact_flux"][step]), float(src["pers_flux"][step])
    flux = float(src["flux"][step])
    return flux, flux


def _simulate_sources(run: _Run, first: int, last: int) -> _Batch:
    """Move the particles of ``sources[first:last]``. Batches do not affect each other."""
    mask, n_map = run.mask, run.n_map
    keys_of = [source_key(src["source_id"], run.seed) for src in run.sources[first:last]]
    loads = np.zeros((len(run.kernels), last - first))
    hours: list[ParticleHour] = []
    contacts = 0
    dt_sub = 3600.0 / SUBSTEPS_PER_HOUR
    # The extra particles only serve the receptor index, so earlier releases need none.
    extra_from = run.first_stats - int(PARTICLE_LIFETIME_H)

    # Particle state. bact and pers are the mass a particle carries on the map, so its
    # share of the receptor index is pers * n_map / n_released[source].
    px, py, bact, pers, age = (np.zeros(0) for _ in range(5))
    src_idx = np.zeros(0, dtype=np.int64)
    is_rm = np.zeros(0, dtype=np.int8)
    on_map = np.zeros(0, dtype=bool)
    keys = np.zeros(0, dtype=np.uint64)

    for step_idx, dt in enumerate(run.t_dts):
        t_unix = dt.timestamp()
        k_bact = BACT_DECAY_DAY_K if 7 <= dt.hour <= 18 else BACT_DECAY_NIGHT_K

        if px.size:
            age = age + 1.0
            bact = bact * math.exp(-k_bact)
            alive = age <= PARTICLE_LIFETIME_H
            px, py, bact, pers, age, src_idx, is_rm, on_map, keys = (
                a[alive] for a in (px, py, bact, pers, age, src_idx, is_rm, on_map, keys)
            )
        if px.size:
            for sub in range(SUBSTEPS_PER_HOUR):
                t_sub = t_unix - 3600.0 + sub * dt_sub
                mx, my = px, py
                if run.forcing.gridded is not None:  # else the current is the same everywhere
                    u1, v1 = run.forcing.velocity(px, py, src_idx, step_idx, t_sub)
                    mx = px + 0.5 * dt_sub * u1
                    my = py + 0.5 * dt_sub * v1
                u2, v2 = run.forcing.velocity(mx, my, src_idx, step_idx, t_sub + 0.5 * dt_sub)
                # age is 1.5 in the first hour after release, so draws run 1, 2, 3, ...
                draw = (age - 1.5) * SUBSTEPS_PER_HOUR + sub + _RELEASE_DRAW + 1
                rx, ry = random_walk_step(mask, px, py, dt_sub, *particle_normals(keys, draw))
                px, py, contact = advance_particles(mask, px, py, u2 * dt_sub + rx, v2 * dt_sub + ry)
                if step_idx >= run.first_stats:
                    contacts += int((contact & on_map).sum())

        # Release this hour's particles
        new: list[tuple[np.ndarray, ...]] = []
        for s_i in range(first, last):
            src = run.sources[s_i]
            b_m, p_m = _hourly_flux(src, step_idx)
            if p_m < 0.01:
                continue
            n_per = int(run.n_released[s_i]) if step_idx >= extra_from else n_map
            key = particle_keys(keys_of[s_i - first], int(t_unix // 3600), n_per)
            zx, zy = particle_normals(key, _RELEASE_DRAW)
            x0, y0 = np.full(n_per, src["release_e"]), np.full(n_per, src["release_n"])
            jx, jy = x0 + RELEASE_SIGMA_M * zx, y0 + RELEASE_SIGMA_M * zy
            bad = ~mask.path_is_water(x0, y0, jx, jy)
            new.append(
                (
                    np.where(bad, x0, jx),
                    np.where(bad, y0, jy),
                    np.full(n_per, b_m / n_map),
                    np.full(n_per, p_m / n_map),
                    np.full(n_per, 0.5),
                    np.full(n_per, s_i, dtype=np.int64),
                    np.full(n_per, src["source_type"] == "river_mouth", dtype=np.int8),
                    np.arange(n_per) < n_map,
                    key,
                )
            )
        if new:
            state = (px, py, bact, pers, age, src_idx, is_rm, on_map, keys)
            px, py, bact, pers, age, src_idx, is_rm, on_map, keys = (
                np.concatenate(col) for col in zip(state, *new, strict=True)
            )

        if step_idx >= run.first_stats:
            _add_receptor_loads(
                loads,
                run.kernels,
                mask.cell_m,
                px,
                py,
                age,
                src_idx - first,
                pers * (n_map / run.n_released)[src_idx],
            )
        if step_idx >= run.first_frame:
            # Older releases come first, so this order is the same in every build.
            shown = np.flatnonzero(on_map)
            shown = shown[np.argsort(src_idx[shown], kind="stable")]
            hours.append(
                ParticleHour(
                    x=px[shown].astype(np.float32),
                    y=py[shown].astype(np.float32),
                    pers=pers[shown].astype(np.float32),
                    bact=bact[shown].astype(np.float32),
                    age=age[shown].astype(np.float32),
                    rm=is_rm[shown],
                )
            )
    return _Batch(hours, loads, contacts)


def _source_batches(run: _Run, n_batches: int) -> list[tuple[int, int]]:
    """Split the sources into runs of about equal work."""
    active = np.array(
        [
            sum(_hourly_flux(src, i)[1] >= 0.01 for i in range(len(run.t_dts))) * n + 1
            for src, n in zip(run.sources, run.n_released, strict=True)
        ],
        dtype=float,
    )
    done = np.cumsum(active) / active.sum()
    cuts = np.searchsorted(done, np.arange(1, n_batches) / n_batches) + 1
    edges = np.unique(np.clip(np.r_[0, cuts, active.size], 0, active.size))
    return [(int(a), int(b)) for a, b in zip(edges[:-1], edges[1:], strict=True)]


# Below this many released particles, starting other processes takes longer than it saves.
PARALLEL_MIN_PARTICLES = 200_000
_shared_run: _Run | None = None


def _share_run(run: _Run, path: Path) -> tuple[bytes, list[tuple[int, int]]]:
    """Write the arrays of ``run`` to ``path``, for other processes to map without copying."""
    buffers: list[pickle.PickleBuffer] = []
    head = pickle.dumps(run, protocol=5, buffer_callback=buffers.append)
    spans = []
    with path.open("wb") as f:
        for buf in buffers:
            f.write(b"\0" * (-f.tell() % 64))
            raw = buf.raw()
            spans.append((f.tell(), raw.nbytes))
            f.write(raw)
        f.write(b"\0")  # an empty file cannot be mapped
    return head, spans


def _open_shared_run(path: Path, head: bytes, spans: list[tuple[int, int]]) -> None:
    global _shared_run
    with path.open("rb") as f:
        view = memoryview(mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ))
    _shared_run = pickle.loads(head, buffers=[view[a : a + n] for a, n in spans])


def _simulate_shared(batch: tuple[int, int]) -> _Batch:
    assert _shared_run is not None
    return _simulate_sources(_shared_run, *batch)


def _simulate_all(run: _Run, workers: int) -> _Batch:
    """All sources, in several processes when there are many particles."""
    releases = sum(
        int(n) * sum(_hourly_flux(src, i)[1] >= 0.01 for i in range(len(run.t_dts)))
        for src, n in zip(run.sources, run.n_released, strict=True)
    )
    if workers <= 1 or releases < PARALLEL_MIN_PARTICLES:
        return _simulate_sources(run, 0, len(run.sources))
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "run.bin"
        head, spans = _share_run(run, path)
        with ProcessPoolExecutor(
            workers,
            # "spawn" because this process has threads, which "fork" does not copy safely.
            mp_context=multiprocessing.get_context("spawn"),
            initializer=_open_shared_run,
            initargs=(path, head, spans),
        ) as pool:
            parts = list(pool.map(_simulate_shared, _source_batches(run, 4 * workers)))
    return _Batch(
        [_join_hours(list(h)) for h in zip(*(p.hours for p in parts), strict=True)],
        np.hstack([p.loads for p in parts]),
        sum(p.contacts for p in parts),
    )


def _join_hours(parts: list[ParticleHour]) -> ParticleHour:
    names = ("x", "y", "pers", "bact", "age", "rm")
    return ParticleHour(*(np.concatenate([getattr(p, n) for p in parts]) for n in names))


def simulate_coastal_plumes(
    store: LakehouseStore,
    river_result: RiverTransportResult,
    fetch_live_marine: bool = True,
    particles_per_source_hour: int = PARTICLES_PER_SOURCE_HOUR,
    land_mask: LandMask | None = None,
    receptor_particles_per_source_hour: int = RECEPTOR_PARTICLES_PER_SOURCE_HOUR,
    seed: int = RNG_SEED,
    cache_dir: Path | None = None,
    workers: int | None = None,
) -> dict[str, Any]:
    """Run the water-bounded particle model for direct coastal CSOs and river mouths.

    Every source releases ``particles_per_source_hour`` particles for the map. Sources near
    a receptor release ``receptor_particles_per_source_hour`` in all: the extra ones follow
    the same physics but count only towards ``bathing_water_attribution``.

    ``river_result`` sets the hours. Its ``lead_hours`` run first and are not returned, so
    the first hour shown already holds what was released before it. Statistics cover the
    hours from ``stats_from``. Hours before that come back as the ``earlier`` layers.

    With ``cache_dir``, fields that an earlier run worked out are used again when nothing
    that shapes them has changed. The result is the same with or without the cache.
    """
    timestamps = river_result.timestamps
    if not timestamps:
        return _empty_result()
    lead, stats_from = river_result.lead_hours, river_result.stats_from

    shown: list[datetime] = []
    for ts in timestamps:
        dt = ensure_utc(datetime.fromisoformat(ts))
        assert dt is not None
        shown.append(dt)
    t_dts = [shown[0] - timedelta(hours=h) for h in range(lead, 0, -1)] + shown
    n_shown = len(shown)

    sources: list[dict[str, Any]] = _gather_direct_sources(store, t_dts)
    for m_id, mf in river_result.mouth_fluxes.items():
        pers_flux = np.r_[mf.get("pers_lead", np.zeros(lead)), mf["pers_flux"]]
        if pers_flux.sum() <= 0.01:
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
                "bact_flux": np.r_[mf.get("bact_lead", np.zeros(lead)), mf["bact_flux"]],
                "pers_flux": pers_flux,
            }
        )
    no_frames: dict[str, Any] = {
        "particle_frames": [[] for _ in range(n_shown - stats_from)],
        "particle_frames_earlier": [[] for _ in range(stats_from)],
    }
    if not sources:
        return _empty_result(**no_frames)
    # Stored fields depend on the order of their sources, which SQL does not guarantee.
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
        return _empty_result(**no_frames, **base_meta)

    forcing = _build_source_forcing(
        sources, t_dts, fetch_live_marine, store.root_dir, land_at=mask.land_at
    )
    receptors = _load_receptors(store)
    receptor_cells = [_nearest_water_cell(mask, r["easting"], r["northing"]) for r in receptors]
    kernels = [_receptor_kernel(mask, *cell) if cell else None for cell in receptor_cells]
    n_map = particles_per_source_hour
    n_released = np.full(len(sources), n_map, dtype=np.int64)
    cell_rc = np.array([c for c in receptor_cells if c], dtype=float).reshape(-1, 2)
    cell_n, cell_e = ((cell_rc + 0.5) * mask.cell_m).T
    for s_i, src in enumerate(sources):
        d_m = np.hypot(cell_e - src["release_e"], cell_n - src["release_n"])
        if d_m.min(initial=np.inf) <= RECEPTOR_SOURCE_RANGE_M:
            n_released[s_i] = max(n_map, receptor_particles_per_source_hour)
    run = _Run(
        mask=mask,
        sources=sources,
        forcing=forcing,
        kernels=kernels,
        t_dts=t_dts,
        n_released=n_released,
        n_map=n_map,
        first_frame=lead,
        first_stats=lead + stats_from,
        seed=seed,
    )
    mask.prepare()
    workers = workers or worker_count()

    moved = _simulate_all(run, workers)
    receptor_loads, shoreline_contacts, particles = moved.loads, moved.contacts, moved.hours

    with ThreadPoolExecutor(workers) as pool:
        members = list(pool.map(lambda h: _tile_members(mask, h.x, h.y), particles))
        tile_keys = sorted(set().union(*members))
        found = pool.map(lambda key: _window_at(mask, *key), tile_keys)
        windows = [w for w in found if w is not None]
        list(pool.map(lambda w: _load_or_prepare_pixels(w, mask.cell_m, cache_dir), windows))

        def hour_tiles(i: int, drawn: Floors | None) -> Iterator[tuple[int, str, TileHour, bool]]:
            hours = HourStore.load(hour_path(cache_dir, shown[i]))
            for k, win in enumerate(windows):
                here = members[i].get(win.key)
                if here is not None:
                    yield k, *_tile_hour(win, mask.cell_m, particles[i], here, hours, drawn)

        def peaks(i: int) -> list[float]:
            top_p = top_b = 0
            for _, _, tile, _ in hour_tiles(i, None):
                top_p = max(top_p, int(tile.pers.max(initial=0)))
                top_b = max(top_b, int(tile.bact.max(initial=0)))
            return from_codes(np.array([top_p, top_b])).tolist()

        # The map leaves out values far below the highest one, and so can the cache. The
        # highest value in a few of the hours can only be too low, which is safe to use.
        sampled = list(pool.map(peaks, range(n_shown - 1, stats_from - 1, -PEAK_SAMPLE_HOURS)))
        faintest = 10.0**-EXPORT_LOG_DECADES
        drawn = (max(p[0] for p in sampled) * faintest, max(p[1] for p in sampled) * faintest)

        def field_hour(i: int) -> tuple[list[tuple[np.ndarray, np.ndarray, np.ndarray]], int, int]:
            nothing = (np.zeros(0, np.int32), np.zeros(0, np.float32), np.zeros(0, np.float32))
            frame = [nothing] * len(windows)
            out = HourStore(hour_path(cache_dir, shown[i]))
            computed = 0
            for k, digest, tile, new in hour_tiles(i, drawn):
                out.entries[digest] = tile
                computed += new
                pers = from_codes(tile.pers).astype(np.float32)
                bact = from_codes(tile.bact).astype(np.float32)
                seen = (pers >= drawn[0]) | (bact >= drawn[1])
                frame[k] = (tile.pix[seen], pers[seen], bact[seen])
            if computed:
                out.save()
            return frame, len(out.entries), computed

        fields = list(pool.map(field_hour, range(n_shown)))
    prune_hours(cache_dir, shown)
    # Checked against the mask, because the pixel lists may come from the cache.
    land_pixels = sum(int((~w.water.ravel()[w.pix_cell]).sum()) for w in windows)
    frames_sparse = [f for f, _, _ in fields]

    # Sampled particle dots for the optional layer (always in water)
    to_wgs = Transformer.from_crs("EPSG:27700", "EPSG:4326", always_xy=True)
    particle_frames: list[list[list[float]]] = []
    for dt, hour in zip(shown, particles, strict=True):
        n = hour.x.size
        pick = np.arange(n)
        if n > PARTICLE_SAMPLE_PER_FRAME:
            rng = np.random.default_rng([seed, int(dt.timestamp() // 3600)])
            pick = np.sort(rng.choice(n, PARTICLE_SAMPLE_PER_FRAME, replace=False))
        lons, lats = to_wgs.transform(hour.x[pick], hour.y[pick])
        particle_frames.append(
            [
                [round(float(lo), 4), round(float(la), 4), int(rm)]
                for lo, la, rm in zip(lons, lats, hour.rm[pick], strict=True)
            ]
        )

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

    def peak(frames: list[list[tuple[np.ndarray, ...]]], tracer: int) -> float:
        return max((float(t[tracer].max(initial=0.0)) for f in frames for t in f), default=0.0)

    def field_result(part: slice, scale_frames: list[Any]) -> dict[str, Any]:
        return {
            "version": 2,
            "timestamps": timestamps[part],
            "dlon": EXPORT_DLON,
            "dlat": EXPORT_DLAT,
            "windows": [
                {"lon0": round(w.lon0, 6), "lat1": round(w.lat1, 6), "w": w.width, "h": w.height}
                for w in windows
            ],
            "v_max_pers": peak(scale_frames, 1),
            "v_max_bact": peak(scale_frames, 2),
            "log_decades": EXPORT_LOG_DECADES,
            "units": "relative CSO-hour index per 100 m cell",
            "forcing_tier": forcing.tier,
            "forcing_note": forcing.reason,
            "mask_source": mask.source,
            "mask_attribution": OSM_ATTRIBUTION if mask.source != MASK_SOURCE_GENERALISED else "",
            "land_cells_nonzero": land_pixels,
            "frames": frames_sparse[part],
        }

    recent, earlier = slice(stats_from, None), slice(0, stats_from)
    return {
        "particle_frames": particle_frames[recent],
        "particle_frames_earlier": particle_frames[earlier],
        "plume_field": field_result(recent, frames_sparse[recent]),
        # Shown only together with the recent hours, so scaled to the highest value of both.
        "plume_field_earlier": field_result(earlier, frames_sparse) if stats_from else None,
        "bathing_water_attribution": bw_attr[:200],
        "marine_sources": len(sources),
        "river_mouth_sources": sum(1 for s in sources if s["source_type"] == "river_mouth"),
        "direct_coastal_sources": sum(1 for s in sources if s["source_type"] == "direct_coastal"),
        "shoreline_contacts": shoreline_contacts,
        "forcing_tier": forcing.tier,
        "land_cells_nonzero": land_pixels,
        "tile_hours": sum(n for _, n, _ in fields),
        "tile_hours_computed": sum(n for _, _, n in fields),
        **base_meta,
    }
