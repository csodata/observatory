"""High-resolution GB land/water mask built from OpenStreetMap land polygons.

The coastal plume model needs the same shoreline the reader sees on the basemap
(Carto, derived from OpenStreetMap). The OSM "land polygons" extract from
osmdata.openstreetmap.de (ODbL) is rasterised once onto a 100 m OSGB36 grid and
cached as a bit-packed ``.npz`` under ``<data>/cache/water_mask/``.

No GIS stack is needed: the shapefile reader below handles the one record type
the extract uses (Polygon, type 5) and skips records by bounding box via the
``.shx`` index, so only the GB part of the 1.3 GB file is read.
"""

from __future__ import annotations

import json
import math
import struct
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from pyproj import Transformer

from csodata.geo import UK_EASTING_MAX, UK_NORTHING_MAX

MASK_CELL_M = 100.0
MASK_FILENAME = "gb_land_100m.npz"
MASK_SOURCE_OSM = "osm_land_polygons_100m"
MASK_SOURCE_GENERALISED = "generalised_coastline_1km"
OSM_ATTRIBUTION = "Land polygons © OpenStreetMap contributors (ODbL), via osmdata.openstreetmap.de"

# WGS84 box that covers the whole OSGB36 grid (0..700 km E, 0..1300 km N).
GB_LON_MIN, GB_LON_MAX = -11.0, 2.5
GB_LAT_MIN, GB_LAT_MAX = 49.0, 61.5


# The mask ships with the package (about 0.7 MB) so scheduled builds need no download.
# A locally rebuilt mask under <data>/cache/water_mask/ takes precedence.
PACKAGED_MASK_PATH = Path(__file__).parents[1] / "export" / "assets" / MASK_FILENAME


def mask_cache_path(data_dir: Path) -> Path:
    """Location of the locally rebuilt mask for a lakehouse data directory."""
    return Path(data_dir) / "cache" / "water_mask" / MASK_FILENAME


def find_mask_path(data_dir: Path) -> Path | None:
    """The mask to use: a local rebuild if present, else the packaged copy."""
    for path in (mask_cache_path(data_dir), PACKAGED_MASK_PATH):
        if path.exists():
            return path
    return None


@dataclass
class ShpPolygon:
    """One polygon record: rings of (lon, lat) vertex arrays."""

    rings: list[np.ndarray]


def iter_shapefile_polygons(
    shp_path: Path,
    bbox: tuple[float, float, float, float] = (GB_LON_MIN, GB_LAT_MIN, GB_LON_MAX, GB_LAT_MAX),
):
    """Yield polygon records from a shapefile whose bounding box meets ``bbox``.

    ``bbox`` is (min_x, min_y, max_x, max_y) in the file's coordinates.
    """
    shp_path = Path(shp_path)
    shx_path = shp_path.with_suffix(".shx")
    shx = np.fromfile(shx_path, dtype=">i4", offset=100).reshape(-1, 2)
    offsets = shx[:, 0].astype(np.int64) * 2  # 16-bit words -> bytes
    bx0, by0, bx1, by1 = bbox
    with shp_path.open("rb") as fh:
        for off in offsets:
            fh.seek(int(off) + 8)
            head = fh.read(4 + 32)
            if len(head) < 36:
                continue
            shape_type = struct.unpack("<i", head[:4])[0]
            if shape_type != 5:
                continue
            xmin, ymin, xmax, ymax = struct.unpack("<4d", head[4:36])
            if xmax < bx0 or xmin > bx1 or ymax < by0 or ymin > by1:
                continue
            n_parts, n_points = struct.unpack("<2i", fh.read(8))
            parts = np.frombuffer(fh.read(4 * n_parts), dtype="<i4")
            pts = np.frombuffer(fh.read(16 * n_points), dtype="<f8").reshape(-1, 2)
            bounds = [*parts.tolist(), n_points]
            rings = [pts[bounds[i] : bounds[i + 1]] for i in range(n_parts)]
            yield ShpPolygon(rings=rings)


def mark_edge_cells(coast: np.ndarray, rings_xy: list[np.ndarray], cell_m: float) -> None:
    """Mark every cell that a polygon edge passes through (sampled at a quarter cell)."""
    ny, nx = coast.shape
    step = 0.25 * cell_m
    for ring in rings_xy:
        if len(ring) < 2 or not np.isfinite(ring).all():
            continue
        p0 = ring
        p1 = np.roll(ring, -1, axis=0)
        seg = np.hypot(*(p1 - p0).T)
        counts = np.maximum(1, np.ceil(seg / step).astype(np.int64)) + 1
        idx = np.repeat(np.arange(len(seg)), counts)
        cum = np.cumsum(counts) - counts
        frac = (np.arange(int(counts.sum())) - np.repeat(cum, counts)) / np.repeat(counts - 1, counts)
        pts = p0[idx] + (p1[idx] - p0[idx]) * frac[:, None]
        ix = np.floor(pts[:, 0] / cell_m).astype(np.int64)
        iy = np.floor(pts[:, 1] / cell_m).astype(np.int64)
        ok = (ix >= 0) & (iy >= 0) & (ix < nx) & (iy < ny)
        coast[iy[ok], ix[ok]] = True


def rasterize_rings(
    grid: np.ndarray,
    rings_xy: list[np.ndarray],
    cell_m: float,
) -> None:
    """OR one polygon (even-odd fill, holes included) into a boolean grid in place.

    ``rings_xy`` are projected (easting, northing) arrays. A cell is filled when
    its centre is inside the polygon. Each polygon is filled into its own
    bounding-box window, then ORed, so overlapping split polygons cannot cancel.
    """
    if not rings_xy:
        return
    ny, nx = grid.shape
    all_pts = np.concatenate(rings_xy)
    finite = np.isfinite(all_pts).all(axis=1)
    if not finite.any():
        return
    all_pts = all_pts[finite]
    r0 = max(0, int(math.floor(all_pts[:, 1].min() / cell_m - 0.5)))
    r1 = min(ny, int(math.ceil(all_pts[:, 1].max() / cell_m - 0.5)) + 1)
    c0 = max(0, int(math.floor(all_pts[:, 0].min() / cell_m - 0.5)))
    c1 = min(nx, int(math.ceil(all_pts[:, 0].max() / cell_m - 0.5)) + 1)
    if r1 <= r0 or c1 <= c0:
        return
    toggles = np.zeros((r1 - r0, c1 - c0 + 1), dtype=np.int32)

    for ring in rings_xy:
        if len(ring) < 3 or not np.isfinite(ring).all():
            continue
        x1, y1 = ring[:, 0], ring[:, 1]
        x2, y2 = np.roll(x1, -1), np.roll(y1, -1)
        lo = np.minimum(y1, y2)
        hi = np.maximum(y1, y2)
        # Rows whose centre y_c = (i + 0.5) * cell satisfies lo <= y_c < hi.
        i_start = np.ceil(lo / cell_m - 0.5).astype(np.int64)
        i_end = np.ceil(hi / cell_m - 0.5).astype(np.int64)  # exclusive
        i_start = np.maximum(i_start, r0)
        i_end = np.minimum(i_end, r1)
        counts = np.maximum(0, i_end - i_start)
        total = int(counts.sum())
        if total == 0:
            continue
        edge_idx = np.repeat(np.arange(len(counts)), counts)
        first = np.repeat(i_start, counts)
        cum = np.cumsum(counts) - counts
        rows = first + (np.arange(total) - np.repeat(cum, counts))
        yc = (rows + 0.5) * cell_m
        ex1, ey1, ex2, ey2 = x1[edge_idx], y1[edge_idx], x2[edge_idx], y2[edge_idx]
        xc = ex1 + (yc - ey1) * (ex2 - ex1) / (ey2 - ey1)
        cols = np.ceil(xc / cell_m - 0.5).astype(np.int64)
        cols = np.clip(cols, c0, c1) - c0
        np.add.at(toggles, (rows - r0, cols), 1)

    inside = (np.cumsum(toggles, axis=1)[:, :-1] % 2).astype(bool)
    grid[r0:r1, c0:c1] |= inside


def build_osm_land_grid(
    shp_path: Path, cell_m: float = MASK_CELL_M
) -> tuple[np.ndarray, np.ndarray]:
    """Rasterise OSM land polygons onto the OSGB36 GB grid.

    Returns ``(land, coast)``: ``land`` is True where the cell centre is on land;
    ``coast`` is True for cells a shoreline passes through (partly land, partly water).
    The split polygons share straight tile edges inland; those are not shoreline, but
    they only ever fall inside land cells, which the display excludes anyway.
    """
    nx = int(UK_EASTING_MAX // cell_m) + 1
    ny = int(UK_NORTHING_MAX // cell_m) + 1
    grid = np.zeros((ny, nx), dtype=bool)
    coast = np.zeros((ny, nx), dtype=bool)
    transformer = Transformer.from_crs("EPSG:4326", "EPSG:27700", always_xy=True)
    for poly in iter_shapefile_polygons(shp_path):
        rings_xy = []
        for ring in poly.rings:
            e, n = transformer.transform(ring[:, 0], ring[:, 1])
            rings_xy.append(np.column_stack([np.asarray(e), np.asarray(n)]))
        rasterize_rings(grid, rings_xy, cell_m)
        mark_edge_cells(coast, rings_xy, cell_m)
    return grid, coast


# One inland point on the mainland and on each large or modelled island (lon, lat). The
# OSM extract leaves out an island whose coastline is broken on the day it is made:
# Anglesey is absent from the 16 Dec 2026 extract.
LAND_CHECKPOINTS: dict[str, tuple[float, float]] = {
    "mainland": (-1.50, 52.50),
    "Anglesey": (-4.31, 53.256),
    "Holy Island": (-4.64, 53.30),
    "Isle of Wight": (-1.29, 50.69),
    "Hayling Island": (-0.98, 50.80),
    "Portsea Island": (-1.07, 50.81),
    "Isle of Sheppey": (0.83, 51.40),
    "Canvey Island": (0.58, 51.525),
    "Mersea Island": (0.93, 51.79),
    "Walney Island": (-3.25, 54.10),
    "Isle of Man": (-4.50, 54.20),
    "Arran": (-5.23, 55.58),
    "Bute": (-5.07, 55.84),
    "Islay": (-6.20, 55.75),
    "Jura": (-5.90, 56.00),
    "Mull": (-5.95, 56.45),
    "Tiree": (-6.88, 56.50),
    "Skye": (-6.25, 57.30),
    "South Uist": (-7.33, 57.25),
    "North Uist": (-7.35, 57.60),
    "Lewis": (-6.50, 58.20),
    "Orkney Mainland": (-3.10, 59.00),
    "Hoy": (-3.30, 58.85),
    "Shetland Mainland": (-1.30, 60.30),
}


def missing_land(grid: np.ndarray, cell_m: float) -> list[str]:
    """Names of the checkpoints that the mask shows as water."""
    to_osgb = Transformer.from_crs("EPSG:4326", "EPSG:27700", always_xy=True)
    out = []
    for name, (lon, lat) in LAND_CHECKPOINTS.items():
        e, n = to_osgb.transform(lon, lat)
        if not grid[int(n // cell_m), int(e // cell_m)]:
            out.append(name)
    return out


def coastline_rings(path: Path) -> list[np.ndarray]:
    """Closed (lon, lat) island rings from an Overpass ``natural=coastline`` JSON file.

    Ways are joined end to end. Lines that do not close, such as a stretch of mainland,
    are left out.
    """
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    by_start = {w["nodes"][0]: w for w in data["elements"] if w["type"] == "way"}
    rings = []
    while by_start:
        first, way = by_start.popitem()
        pts = list(way["geometry"])
        end = way["nodes"][-1]
        while end != first and end in by_start:
            way = by_start.pop(end)
            pts += way["geometry"][1:]
            end = way["nodes"][-1]
        if end == first and len(pts) >= 4:
            rings.append(np.array([[p["lon"], p["lat"]] for p in pts], dtype=float))
    return rings


def add_islands(grid: np.ndarray, coast: np.ndarray, rings: list[np.ndarray], cell_m: float) -> None:
    """Add closed (lon, lat) island rings to the land and shoreline grids in place."""
    to_osgb = Transformer.from_crs("EPSG:4326", "EPSG:27700", always_xy=True)
    for ring in rings:
        xy = np.column_stack(to_osgb.transform(ring[:, 0], ring[:, 1]))
        rasterize_rings(grid, [xy], cell_m)
        mark_edge_cells(coast, [xy], cell_m)


def save_mask(
    path: Path, grid: np.ndarray, cell_m: float, source: str, coast: np.ndarray | None = None
) -> None:
    """Write a bit-packed mask cache."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if coast is None:
        coast = np.zeros_like(grid)
    np.savez_compressed(
        path,
        packed=np.packbits(grid, axis=None),
        coast_packed=np.packbits(coast, axis=None),
        shape=np.array(grid.shape, dtype=np.int64),
        cell_m=np.array([cell_m]),
        source=np.array([source]),
    )


def load_mask(path: Path) -> tuple[np.ndarray, float, str, np.ndarray | None] | None:
    """Load a cached mask as ``(land, cell_m, source, coast)``, or ``None`` if absent."""
    path = Path(path)
    if not path.exists():
        return None
    with np.load(path, allow_pickle=False) as data:
        shape = tuple(int(v) for v in data["shape"])
        n = shape[0] * shape[1]
        grid = np.unpackbits(data["packed"], count=n).reshape(shape).astype(bool)
        coast = (
            np.unpackbits(data["coast_packed"], count=n).reshape(shape).astype(bool)
            if "coast_packed" in data.files
            else None
        )
        cell_m = float(data["cell_m"][0])
        source = str(data["source"][0])
    return grid, cell_m, source, coast
