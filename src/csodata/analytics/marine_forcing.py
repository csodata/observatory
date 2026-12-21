"""Surface current forcing for the coastal plume model.

Primary source: the Met Office AMM15 shelf model via Copernicus Marine
(product NWSHELF_ANALYSISFORECAST_PHY_004_013, dataset
``cmems_mod_nws_phy-cur_anfc_1.5km-2D_PT1H-i``): hourly surface ``uo``/``vo`` on
a 1.5 km grid, tides included. It needs a free Copernicus Marine account; the
client reads ``COPERNICUSMARINE_SERVICE_USERNAME`` / ``..._PASSWORD`` or the file
written by ``copernicusmarine login``. The ``copernicusmarine`` package is an
optional extra (``uv sync --extra marine``).

When AMM15 is unavailable the caller falls back to Open-Meteo point currents,
and to a synthetic M2+S2 tide only for hours with no current value.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
from pyproj import Transformer
from scipy import ndimage

FORCING_AMM15 = "amm15"
FORCING_OPEN_METEO = "open_meteo"
FORCING_SYNTHETIC = "synthetic"

AMM15_PRODUCT_ID = "NWSHELF_ANALYSISFORECAST_PHY_004_013"
AMM15_DATASET_ID = "cmems_mod_nws_phy-cur_anfc_1.5km-2D_PT1H-i"
REGRID_CELL_M = 1500.0


def copernicus_credentials_available() -> bool:
    """Whether Copernicus Marine credentials are configured (values are not read)."""
    if os.environ.get("COPERNICUSMARINE_SERVICE_USERNAME") and os.environ.get(
        "COPERNICUSMARINE_SERVICE_PASSWORD"
    ):
        return True
    cred_dir = Path(
        os.environ.get("COPERNICUSMARINE_CONFIGURATION_FILE_DIRECTORY", Path.home() / ".copernicusmarine")
    )
    return (cred_dir / ".copernicusmarine-credentials").exists()


@dataclass
class GriddedCurrents:
    """Surface currents on a regular OSGB36 grid (m/s, east/north components)."""

    e0: float
    n0: float
    cell_m: float
    times_s: np.ndarray  # (T,) unix seconds, ascending
    u: np.ndarray  # (T, ny, nx) float32
    v: np.ndarray

    def sample(self, xs: np.ndarray, ys: np.ndarray, t_s: float) -> tuple[np.ndarray, np.ndarray]:
        """Bilinear in space, linear in time. Zero outside the grid or time range."""
        xs = np.asarray(xs, dtype=float)
        ys = np.asarray(ys, dtype=float)
        if self.times_s.size == 0:
            return np.zeros_like(xs), np.zeros_like(xs)
        if t_s <= self.times_s[0]:
            i0, i1, ft = 0, 0, 0.0
        elif t_s >= self.times_s[-1]:
            i0 = i1 = len(self.times_s) - 1
            ft = 0.0
        else:
            i1 = int(np.searchsorted(self.times_s, t_s))
            i0 = i1 - 1
            ft = float((t_s - self.times_s[i0]) / (self.times_s[i1] - self.times_s[i0]))
        _, ny, nx = self.u.shape
        gx = (xs - self.e0) / self.cell_m
        gy = (ys - self.n0) / self.cell_m
        inside = (gx >= 0) & (gy >= 0) & (gx <= nx - 1) & (gy <= ny - 1)
        gx = np.clip(gx, 0, nx - 1)
        gy = np.clip(gy, 0, ny - 1)
        x0 = np.minimum(np.floor(gx).astype(np.int64), max(nx - 2, 0))
        y0 = np.minimum(np.floor(gy).astype(np.int64), max(ny - 2, 0))
        x1 = np.minimum(x0 + 1, nx - 1)
        y1 = np.minimum(y0 + 1, ny - 1)
        fx = gx - x0
        fy = gy - y0

        def _bilinear(arr: np.ndarray) -> np.ndarray:
            return (
                arr[y0, x0] * (1 - fx) * (1 - fy)
                + arr[y0, x1] * fx * (1 - fy)
                + arr[y1, x0] * (1 - fx) * fy
                + arr[y1, x1] * fx * fy
            )

        u = _bilinear(self.u[i0]) * (1 - ft) + _bilinear(self.u[i1]) * ft
        v = _bilinear(self.v[i0]) * (1 - ft) + _bilinear(self.v[i1]) * ft
        return np.where(inside, u, 0.0), np.where(inside, v, 0.0)


def regrid_lonlat_to_osgb(
    lons: np.ndarray,
    lats: np.ndarray,
    times_s: np.ndarray,
    uo: np.ndarray,
    vo: np.ndarray,
    cell_m: float = REGRID_CELL_M,
) -> GriddedCurrents:
    """Resample a regular lon/lat current grid (T, lat, lon) onto a regular OSGB grid.

    Land/missing values (NaN) become zero. Vectors keep their east/north
    components; OSGB grid convergence (under about 4 degrees over GB) is ignored.
    """
    lons = np.asarray(lons, dtype=float)
    lats = np.asarray(lats, dtype=float)
    if lats[0] > lats[-1]:
        lats = lats[::-1]
        uo = uo[:, ::-1, :]
        vo = vo[:, ::-1, :]
    uo = np.nan_to_num(np.asarray(uo, dtype=np.float32))
    vo = np.nan_to_num(np.asarray(vo, dtype=np.float32))

    to_osgb = Transformer.from_crs("EPSG:4326", "EPSG:27700", always_xy=True)
    corner_lon = np.array([lons[0], lons[-1], lons[0], lons[-1]])
    corner_lat = np.array([lats[0], lats[0], lats[-1], lats[-1]])
    ce, cn = to_osgb.transform(corner_lon, corner_lat)
    e0 = float(np.floor(np.min(ce) / cell_m) * cell_m)
    n0 = float(np.floor(np.min(cn) / cell_m) * cell_m)
    nx = int(np.ceil((np.max(ce) - e0) / cell_m)) + 1
    ny = int(np.ceil((np.max(cn) - n0) / cell_m)) + 1

    to_wgs = Transformer.from_crs("EPSG:27700", "EPSG:4326", always_xy=True)
    ge, gn = np.meshgrid(e0 + np.arange(nx) * cell_m, n0 + np.arange(ny) * cell_m)
    glon, glat = to_wgs.transform(ge.ravel(), gn.ravel())
    glon = np.asarray(glon)
    glat = np.asarray(glat)

    dlon = (lons[-1] - lons[0]) / max(len(lons) - 1, 1)
    dlat = (lats[-1] - lats[0]) / max(len(lats) - 1, 1)
    fx = (glon - lons[0]) / dlon if dlon else np.zeros_like(glon)
    fy = (glat - lats[0]) / dlat if dlat else np.zeros_like(glat)
    inside = (fx >= 0) & (fy >= 0) & (fx <= len(lons) - 1) & (fy <= len(lats) - 1)
    fx = np.clip(fx, 0, len(lons) - 1)
    fy = np.clip(fy, 0, len(lats) - 1)
    x0 = np.minimum(np.floor(fx).astype(np.int64), max(len(lons) - 2, 0))
    y0 = np.minimum(np.floor(fy).astype(np.int64), max(len(lats) - 2, 0))
    x1 = np.minimum(x0 + 1, len(lons) - 1)
    y1 = np.minimum(y0 + 1, len(lats) - 1)
    wx = fx - x0
    wy = fy - y0

    def _resample(arr: np.ndarray) -> np.ndarray:
        out = (
            arr[:, y0, x0] * (1 - wx) * (1 - wy)
            + arr[:, y0, x1] * wx * (1 - wy)
            + arr[:, y1, x0] * (1 - wx) * wy
            + arr[:, y1, x1] * wx * wy
        )
        out = np.where(inside[None, :], out, 0.0)
        return out.reshape(arr.shape[0], ny, nx).astype(np.float32)

    return GriddedCurrents(
        e0=e0,
        n0=n0,
        cell_m=cell_m,
        times_s=np.asarray(times_s, dtype=float),
        u=_resample(uo),
        v=_resample(vo),
    )


# Fixed box covering the OSGB grid: cached hours stay reusable whatever the sources.
AMM15_BOX = (-11.0, 49.0, 2.5, 61.5)
# AMM15 "anfc" forecast hours are replaced by analysis daily: refetch an hour
# once when its cached copy is a day old and the hour is within the last two days.
AMM15_REFRESH_WITHIN_H = 48
AMM15_REFRESH_AFTER_H = 24
# Currents are kept only within this distance of land (particles live near the coast).
AMM15_COASTAL_BAND_M = 40_000.0


def _hour_path(cache_dir: Path, hour: datetime) -> Path:
    return cache_dir / f"amm15_{hour:%Y%m%dT%H}.npz"


def _needs_fetch(path: Path, hour: datetime, now: datetime) -> bool:
    if not path.exists():
        return True
    try:
        with np.load(path) as d:
            fetched_at = float(d["fetched_at"])
    except Exception:  # noqa: BLE001
        return True
    hour_age_h = (now.timestamp() - hour.timestamp()) / 3600.0
    copy_age_h = (now.timestamp() - fetched_at) / 3600.0
    return hour_age_h < AMM15_REFRESH_WITHIN_H and copy_age_h > AMM15_REFRESH_AFTER_H


def _open_amm15(start: datetime, end: datetime) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Download AMM15 surface currents for the fixed box: (lons, lats, times_s, uo, vo)."""
    import copernicusmarine  # type: ignore[import-not-found]

    lon_min, lat_min, lon_max, lat_max = AMM15_BOX
    ds = copernicusmarine.open_dataset(
        dataset_id=AMM15_DATASET_ID,
        variables=["uo", "vo"],
        minimum_longitude=lon_min,
        maximum_longitude=lon_max,
        minimum_latitude=lat_min,
        maximum_latitude=lat_max,
        start_datetime=start.strftime("%Y-%m-%dT%H:%M:%S"),
        end_datetime=end.strftime("%Y-%m-%dT%H:%M:%S"),
    )
    uo = np.asarray(ds["uo"].values, dtype=np.float32)
    vo = np.asarray(ds["vo"].values, dtype=np.float32)
    while uo.ndim > 3:  # drop a singleton depth axis if present
        uo = uo[:, 0]
        vo = vo[:, 0]
    times = ds["time"].values.astype("datetime64[s]").astype(np.int64).astype(float)
    return ds["longitude"].values, ds["latitude"].values, times, uo, vo


def _coastal_band(grid: GriddedCurrents, land_at: Callable[[np.ndarray, np.ndarray], np.ndarray] | None) -> np.ndarray:
    _, ny, nx = grid.u.shape
    if land_at is None:
        return np.ones((ny, nx), dtype=bool)
    ge, gn = np.meshgrid(grid.e0 + np.arange(nx) * grid.cell_m, grid.n0 + np.arange(ny) * grid.cell_m)
    land = np.asarray(land_at(ge.ravel(), gn.ravel())).reshape(ny, nx)
    reach = int(np.ceil(AMM15_COASTAL_BAND_M / grid.cell_m))
    yy, xx = np.mgrid[-reach : reach + 1, -reach : reach + 1]
    disk = (xx * xx + yy * yy) <= reach * reach
    return ndimage.binary_dilation(land, structure=disk)


def fetch_amm15_currents(
    start: datetime,
    end: datetime,
    cache_dir: Path,
    land_at: Callable[[np.ndarray, np.ndarray], np.ndarray] | None = None,
    now: datetime | None = None,
    opener: Callable[..., tuple[np.ndarray, ...]] | None = None,
) -> tuple[GriddedCurrents | None, str]:
    """AMM15 surface currents for [start, end], downloading only hours not already cached.

    Each hour is cached as ``amm15_YYYYMMDDTHH.npz``: int16 mm/s on the 1.5 km OSGB
    grid, zero beyond ``AMM15_COASTAL_BAND_M`` from land. Returns ``(currents, reason)``;
    ``currents`` is ``None`` (and the caller falls back) when an hour is missing and
    cannot be fetched.
    """
    now = now or datetime.now(UTC)
    first = start.replace(minute=0, second=0, microsecond=0)
    hours: list[datetime] = []
    h = first
    while h <= end:
        hours.append(h)
        h += timedelta(hours=1)
    cache_dir.mkdir(parents=True, exist_ok=True)
    need = [hr for hr in hours if _needs_fetch(_hour_path(cache_dir, hr), hr, now)]
    downloaded = 0

    if need:
        if opener is None:
            if not copernicus_credentials_available():
                missing = [hr for hr in need if not _hour_path(cache_dir, hr).exists()]
                if missing:
                    return None, "no Copernicus Marine credentials"
                need = []  # stale but usable copies; nothing new can be fetched
            else:
                try:
                    import copernicusmarine  # type: ignore[import-not-found]  # noqa: F401
                except ImportError:
                    return None, "copernicusmarine package not installed (uv sync --extra marine)"
                opener = _open_amm15
        # Contiguous runs of hours, one request each.
        runs: list[list[datetime]] = []
        for hr in need:
            if runs and hr - runs[-1][-1] == timedelta(hours=1):
                runs[-1].append(hr)
            else:
                runs.append([hr])
        band: np.ndarray | None = None
        for run in runs:
            try:
                lons, lats, times, uo, vo = opener(run[0], run[-1])  # type: ignore[misc]
            except Exception as exc:  # noqa: BLE001
                return None, f"AMM15 request failed: {type(exc).__name__}"
            for k, t_s in enumerate(np.asarray(times, dtype=float)):
                one = regrid_lonlat_to_osgb(lons, lats, np.array([t_s]), uo[k : k + 1], vo[k : k + 1])
                if band is None:
                    band = _coastal_band(one, land_at)
                hour = datetime.fromtimestamp(t_s, UTC)
                np.savez_compressed(
                    _hour_path(cache_dir, hour),
                    e0=one.e0,
                    n0=one.n0,
                    cell_m=one.cell_m,
                    time_s=t_s,
                    fetched_at=now.timestamp(),
                    u_mm=np.where(band, np.round(one.u[0] * 1000.0), 0).astype(np.int16),
                    v_mm=np.where(band, np.round(one.v[0] * 1000.0), 0).astype(np.int16),
                )
                downloaded += 1

    # Prune hours older than a day before this window.
    cutoff = first - timedelta(hours=24)
    for old in cache_dir.glob("amm15_*.npz"):
        try:
            stamp = datetime.strptime(old.stem[6:], "%Y%m%dT%H").replace(tzinfo=UTC)
        except ValueError:
            old.unlink(missing_ok=True)  # pre-hourly cache format
            continue
        if stamp < cutoff:
            old.unlink(missing_ok=True)

    us, vs, ts = [], [], []
    meta: tuple[float, float, float] | None = None
    for hr in hours:
        path = _hour_path(cache_dir, hr)
        if not path.exists():
            continue  # hour outside the product's range; neighbours are interpolated
        with np.load(path) as d:
            meta = (float(d["e0"]), float(d["n0"]), float(d["cell_m"]))
            us.append(d["u_mm"].astype(np.float32) / 1000.0)
            vs.append(d["v_mm"].astype(np.float32) / 1000.0)
            ts.append(float(d["time_s"]))
    if meta is None:
        return None, "AMM15 returned no hours for this window"
    grid = GriddedCurrents(
        e0=meta[0],
        n0=meta[1],
        cell_m=meta[2],
        times_s=np.array(ts),
        u=np.stack(us),
        v=np.stack(vs),
    )
    return grid, f"amm15 ({downloaded} hours downloaded, {len(ts) - downloaded} from cache)"
