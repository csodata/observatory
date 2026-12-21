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
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np
from pyproj import Transformer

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


def fetch_amm15_currents(
    start: datetime,
    end: datetime,
    lon_min: float,
    lat_min: float,
    lon_max: float,
    lat_max: float,
    cache_dir: Path | None = None,
) -> tuple[GriddedCurrents | None, str]:
    """Fetch AMM15 surface currents for a box and window.

    Returns ``(currents, reason)``; ``currents`` is ``None`` when the optional
    client or credentials are missing or the request fails, and ``reason`` says why.
    """
    if not copernicus_credentials_available():
        return None, "no Copernicus Marine credentials"
    try:
        import copernicusmarine  # type: ignore[import-not-found]
    except ImportError:
        return None, "copernicusmarine package not installed (uv sync --extra marine)"

    key = (
        f"{start:%Y%m%dT%H}_{end:%Y%m%dT%H}_"
        f"{lon_min:.2f}_{lat_min:.2f}_{lon_max:.2f}_{lat_max:.2f}"
    )
    cache_path = (cache_dir / f"amm15_{key}.npz") if cache_dir else None
    if cache_path is not None and cache_path.exists():
        with np.load(cache_path) as d:
            return (
                GriddedCurrents(
                    e0=float(d["e0"]),
                    n0=float(d["n0"]),
                    cell_m=float(d["cell_m"]),
                    times_s=d["times_s"],
                    u=d["u"],
                    v=d["v"],
                ),
                "cache",
            )
    try:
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
        grid = regrid_lonlat_to_osgb(
            ds["longitude"].values, ds["latitude"].values, times, uo, vo
        )
    except Exception as exc:  # noqa: BLE001
        return None, f"AMM15 request failed: {type(exc).__name__}"
    if cache_path is not None:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(
            cache_path,
            e0=grid.e0,
            n0=grid.n0,
            cell_m=grid.cell_m,
            times_s=grid.times_s,
            u=grid.u,
            v=grid.v,
        )
    return grid, "amm15"
