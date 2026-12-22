"""Where each river meets the sea, and where its tidal reach begins.

The supplied river network (OS Open Rivers, via the Open Rivers Network) draws some
rivers on past their mouths. The Exe, for example, ends 2 km seaward of the Exmouth
narrows. The river model then released the whole load in open sea.

``find_river_mouths`` walks each network upstream from its supplied end and places a
mouth on every branch, using the packaged 100 m shoreline mask:

``override``   a reviewed position in ``MOUTH_OVERRIDES``
``narrows``    the river first reaches water that a circle of ``CLOSING_RADIUS_M``
               cannot enter (behind a spit, in a harbour, or between banks)
``entrance``   the narrowest point of an inlet that widens again behind it, such as the
               Exmouth narrows or a harbour entrance. The narrow water starts further
               out, so the load is still released there, on the seaward side
``shoreline``  the river crosses the shore directly from open water
``official``   the seaward limit of the official transitional water body, used where
               the line runs more than ``MAX_OVERSHOOT_M`` through open water, which
               means a wide outer estuary and not an overshoot

``apply_river_mouths`` then trims the stored network to those mouths, so routing,
distances to the sea and the map all agree. The mouths are computed once and shipped
in ``river_mouths_gb.json``, so scheduled builds need no download.
"""

from __future__ import annotations

import json
import math
from collections import defaultdict
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pyarrow as pa
from pyproj import Transformer
from scipy import ndimage

from csodata.geo import osgb_to_wgs84
from csodata.storage import LakehouseStore

PACKAGED_MOUTHS_PATH = Path(__file__).parents[1] / "export" / "assets" / "river_mouths_gb.json"

CLOSING_RADIUS_M = 1000.0
STEP_M = 50.0
# Longer runs through open water are wide outer estuaries (Severn, Solway, Thames).
MAX_OVERSHOOT_M = 4000.0
OFFICIAL_SEARCH_M = 30_000.0
# A crossing counts only if the river then stays landward for most of this distance,
# so a single sandbank cell is not taken for the shore.
PERSIST_M = 1000.0
PERSIST_SHARE = 0.75
MIN_MOVE_M = 100.0
# An entrance is the narrowest point within this distance of the first narrow water, if
# the water behind it is wider by this factor and by at least one 100 m cell.
ENTRANCE_SEARCH_M = 1200.0
ENTRANCE_BEHIND_M = 4000.0
ENTRANCE_WIDENING = 1.5
ENTRANCE_MAX_HALF_WIDTH_M = 400.0
# A stored mouth is applied only if its link still passes this close to it.
MATCH_TOLERANCE_M = 150.0

# Exceptions from the review of every move over 300 m on rivers with 40 km or more
# upstream (22 Dec 2026): supplied outlet node -> "supplied" to keep the supplied end.
MOUTH_OVERRIDES: dict[str, str] = {
    "orn_n:150297": "supplied",  # Chichester Channel: already ends at the harbour entrance
    "orn_n:101252": "supplied",  # Clyde: an even channel with no narrows to choose
}

ATTRIBUTION = (
    "Derived from OpenStreetMap land polygons (ODbL), the Open Rivers Network (contains OS data) "
    "and WFD transitional water bodies (Environment Agency and Natural Resources Wales, OGL v3.0)."
)


@dataclass
class RiverMouth:
    """One mouth: the point on ``link_id`` where the river meets the sea."""

    outlet_node_id: str  # supplied end of the network this branch belongs to
    link_id: str
    link_fraction: float  # share of the link, from its start, that lies landward
    easting: float
    northing: float
    method: str
    moved_m: float  # distance along the river from the supplied end
    main_stem: bool
    tidal_limit_easting: float | None = None
    tidal_limit_northing: float | None = None
    river_name: str | None = None
    upstream_km: float = 0.0
    # Where the model releases the load, if not at the mouth itself.
    release_easting: float | None = None
    release_northing: float | None = None


@dataclass
class ShoreGrids:
    """Boolean and distance grids on the shoreline mask (row = northing cell)."""

    cell_m: float
    land: np.ndarray
    closed: np.ndarray  # water a circle of CLOSING_RADIUS_M cannot enter
    half_width_m: np.ndarray  # distance from each water cell to land

    def index(self, e: float, n: float) -> tuple[int, int] | None:
        ix, iy = int(e // self.cell_m), int(n // self.cell_m)
        ny, nx = self.land.shape
        return (iy, ix) if 0 <= iy < ny and 0 <= ix < nx else None

    def at(self, grid: np.ndarray, e: float, n: float, default: Any) -> Any:
        ij = self.index(e, n)
        return grid[ij] if ij is not None else default


def build_shore_grids(land: np.ndarray, cell_m: float) -> ShoreGrids:
    """Close the land mask with a circle and measure channel half-widths."""
    half_width = ndimage.distance_transform_edt(~land).astype(np.float32) * cell_m
    open_centres = half_width > CLOSING_RADIUS_M
    if open_centres.any():
        reach = ndimage.distance_transform_edt(~open_centres).astype(np.float32) * cell_m
        closed = (~land) & (reach > CLOSING_RADIUS_M)
    else:
        closed = ~land
    return ShoreGrids(cell_m=cell_m, land=land, closed=closed, half_width_m=half_width)


def rasterise_official(paths: list[Path], shape: tuple[int, int], cell_m: float) -> np.ndarray:
    """Cells inside an official transitional water body, from WGS84 GeoJSON files."""
    from csodata.analytics.water_mask import rasterize_rings

    grid = np.zeros(shape, dtype=bool)
    to_osgb = Transformer.from_crs("EPSG:4326", "EPSG:27700", always_xy=True)
    for path in paths:
        for feat in json.loads(Path(path).read_text(encoding="utf-8"))["features"]:
            if str(feat["properties"].get("water_body_type", "Transitional")) != "Transitional":
                continue
            geom = feat.get("geometry") or {}
            polys = geom.get("coordinates") or []
            if geom.get("type") == "Polygon":
                polys = [polys]
            for poly in polys:
                rings = []
                for ring in poly:
                    arr = np.asarray(ring, dtype=float)[:, :2]
                    rings.append(np.column_stack(to_osgb.transform(arr[:, 0], arr[:, 1])))
                rasterize_rings(grid, rings, cell_m)
    return grid


def _sample_upstream(xy: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Points every STEP_M from a link's end back to its start, with distance from the end."""
    rev = xy[::-1]
    seg = np.hypot(*np.diff(rev, axis=0).T)
    cum = np.concatenate([[0.0], np.cumsum(seg)])
    total = float(cum[-1])
    if total <= 0.0:
        return rev[:1], np.zeros(1)
    d = np.unique(np.append(np.arange(0.0, total, STEP_M), total))
    return np.column_stack([np.interp(d, cum, rev[:, 0]), np.interp(d, cum, rev[:, 1])]), d


class _Network:
    """Sea-connected links, their upstream neighbours and OSGB geometry."""

    def __init__(self, store: LakehouseStore) -> None:
        rows = store.query_df(
            """
            SELECT link_id, next_link_id, end_node, outlet_node_id, watercourse_name, form,
                   length_m, upstream_length_m, geom_wgs84_json
            FROM river_links WHERE dist_to_sea_m IS NOT NULL
            """
        ).to_dicts()
        self.links = {r["link_id"]: r for r in rows}
        self.upstream: dict[str, list[str]] = defaultdict(list)
        self.roots: dict[str, list[str]] = defaultdict(list)
        for r in rows:
            if r["next_link_id"] in self.links:
                self.upstream[r["next_link_id"]].append(r["link_id"])
            elif r["end_node"] == r["outlet_node_id"]:
                self.roots[r["outlet_node_id"]].append(r["link_id"])
        for ups in (*self.upstream.values(), *self.roots.values()):
            ups.sort(key=lambda i: -float(self.links[i]["upstream_length_m"] or 0.0))
        self._to_osgb = Transformer.from_crs("EPSG:4326", "EPSG:27700", always_xy=True)
        self._xy: dict[str, np.ndarray] = {}

    def xy(self, link_id: str) -> np.ndarray:
        if link_id not in self._xy:
            c = np.asarray(json.loads(self.links[link_id]["geom_wgs84_json"]), dtype=float)
            self._xy[link_id] = np.column_stack(self._to_osgb.transform(c[:, 0], c[:, 1]))
        return self._xy[link_id]

    def walk_main(self, link_id: str, max_m: float = math.inf):
        """Yield (link, points, distance from the first link's end) up the main stem."""
        base = 0.0
        cur: str | None = link_id
        while cur is not None and base < max_m:
            pts, d = _sample_upstream(self.xy(cur))
            yield cur, pts, d + base
            base += float(d[-1])
            ups = self.upstream.get(cur)
            cur = ups[0] if ups else None

    def tidal_limit(self, link_id: str) -> tuple[float, float] | None:
        """Start of the tidal reach that runs down to this link."""
        limit = None
        cur: str | None = link_id
        while cur is not None and "tidal" in str(self.links[cur]["form"] or "").lower():
            limit = (float(self.xy(cur)[0][0]), float(self.xy(cur)[0][1]))
            ups = self.upstream.get(cur)
            cur = ups[0] if ups else None
        return limit


def _near_open_sea(grids: ShoreGrids, e: float, n: float) -> bool:
    """Whether water wide enough for the circle lies within its radius."""
    ij = grids.index(e, n)
    if ij is None:
        return False
    r = int(CLOSING_RADIUS_M // grids.cell_m)
    y0, x0 = max(0, ij[0] - r), max(0, ij[1] - r)
    box = np.s_[y0 : ij[0] + r + 1, x0 : ij[1] + r + 1]
    return bool((~grids.land[box] & ~grids.closed[box]).any())


def _entrance_m(net: _Network, grids: ShoreGrids, root: str, start_m: float) -> float | None:
    """Distance from the supplied end to an entrance just upstream of ``start_m``."""
    best, best_d, behind = math.inf, None, 0.0
    for _, pts, dist in net.walk_main(root, max_m=start_m + ENTRANCE_BEHIND_M):
        for (e, n), d in zip(pts, dist, strict=True):
            if d < start_m:
                continue
            half = float(grids.at(grids.half_width_m, e, n, 0.0))
            if half <= 0.0 or d > start_m + ENTRANCE_BEHIND_M:
                break
            if half < best and d <= start_m + ENTRANCE_SEARCH_M:
                best, best_d, behind = half, float(d), 0.0
            behind = max(behind, half)
        else:
            continue
        break
    wider = max(ENTRANCE_WIDENING * best, best + grids.cell_m)
    return best_d if best <= ENTRANCE_MAX_HALF_WIDTH_M and behind >= wider else None


def _locate(
    net: _Network,
    root: str,
    outlet: str,
    landward: Callable[[float, float], str | None],
    entrance_m: float | None = None,
    at_narrows: bool = False,
) -> list[RiverMouth]:
    """First point on every branch from which the river stays landward.

    With ``entrance_m`` the main stem carries on to that distance from the supplied end,
    and the first point is kept as its release point. With ``at_narrows`` the supplied
    end is that first point.
    """
    release: tuple[float, float] | None = None
    if at_narrows:
        x, y = net.xy(root)[-1]
        release = (round(float(x), 1), round(float(y), 1))

    def persists(lid: str, from_m: float) -> bool:
        hits: list[bool] = []
        for _, pts, dist in net.walk_main(lid, max_m=from_m + PERSIST_M):
            hits += [
                landward(e, n) is not None
                for (e, n), d in zip(pts, dist, strict=True)
                if from_m <= d <= from_m + PERSIST_M
            ]
        return sum(hits) >= PERSIST_SHARE * len(hits)

    out: list[RiverMouth] = []
    stack: list[tuple[str, float, bool]] = [(root, 0.0, True)]
    while stack:
        lid, base, main = stack.pop()
        pts, d = _sample_upstream(net.xy(lid))
        length = float(d[-1]) or 1.0
        for (e, n), di in zip(pts, d, strict=True):
            if main and release is not None:
                if base + float(di) < (entrance_m or 0.0):
                    continue
                method = "entrance"
            else:
                method = landward(e, n)
                if method is None or not persists(lid, float(di)):
                    continue
                if main and entrance_m is not None and base + float(di) < entrance_m:
                    release = (round(float(e), 1), round(float(n), 1))
                    continue
            link = net.links[lid]
            out.append(
                RiverMouth(
                    outlet_node_id=outlet,
                    link_id=lid,
                    link_fraction=round(1.0 - float(di) / length, 5),
                    easting=round(float(e), 1),
                    northing=round(float(n), 1),
                    method=method,
                    moved_m=round(base + float(di), 1),
                    main_stem=main,
                    river_name=link["watercourse_name"],
                    upstream_km=round(float(link["upstream_length_m"] or 0.0) / 1000.0, 1),
                    release_easting=release[0] if main and release else None,
                    release_northing=release[1] if main and release else None,
                )
            )
            break
        else:
            for k, up in enumerate(net.upstream.get(lid, [])):
                stack.append((up, base + length, main and k == 0))
    return out


def find_river_mouths(
    store: LakehouseStore,
    grids: ShoreGrids,
    official: np.ndarray | None = None,
) -> list[RiverMouth]:
    """Mouths for every supplied end that lies in open water, seaward of its river.

    Supplied ends on land, or in closed water away from the open sea, are not returned:
    they keep their supplied position. A branch that joins seaward of the main mouth gets its own. A
    network with non-tidal links in open water is skipped, because the mask must be
    missing its land.
    """


    def closed_or_land(x: float, y: float) -> str | None:
        if grids.at(grids.land, x, y, False):
            return "shoreline"
        return "narrows" if grids.at(grids.closed, x, y, False) else None

    def with_official(x: float, y: float) -> str | None:
        if official is not None and grids.at(official, x, y, False):
            return "official"
        return closed_or_land(x, y)

    net = _Network(store)

    def _land_missing(roots: list[str]) -> bool:
        todo = list(roots)
        while todo:
            lid = todo.pop()
            if net.links[lid]["form"] == "inlandRiver":
                pts = net.xy(lid)
                x, y = pts[len(pts) // 2]
                if grids.at(grids.half_width_m, x, y, 0.0) > CLOSING_RADIUS_M:
                    return True
            todo += net.upstream.get(lid, [])
        return False

    def _locate_root(root: str, outlet: str) -> list[RiverMouth]:
        found = _locate(net, root, outlet, closed_or_land)
        main = next((m for m in found if m.main_stem), None)
        if main is not None and main.moved_m <= MAX_OVERSHOOT_M:
            entrance = _entrance_m(net, grids, root, main.moved_m)
            if entrance is None or entrance - main.moved_m < STEP_M:
                return found
            return _locate(net, root, outlet, closed_or_land, entrance)
        # A long run through open water moves only to an official estuary on the line.
        found = _locate(net, root, outlet, with_official)
        on_line = any(
            with_official(x, y) == "official"
            for _, pts, _d in net.walk_main(root, max_m=OFFICIAL_SEARCH_M)
            for x, y in pts
        )
        return found if on_line and any(m.main_stem for m in found) else []

    def _locate_entrance(root: str, outlet: str) -> list[RiverMouth]:
        """For a line that already ends in narrow water: only an entrance moves it."""
        entrance = _entrance_m(net, grids, root, 0.0)
        if entrance is None or entrance < MIN_MOVE_M:
            return []
        return _locate(net, root, outlet, closed_or_land, entrance, at_narrows=True)

    out: list[RiverMouth] = []
    for outlet, roots in net.roots.items():
        if MOUTH_OVERRIDES.get(outlet) == "supplied":
            continue
        # Lines that share an end are judged together, from the largest one.
        end = net.xy(roots[0])[-1]
        at_narrows = False
        if closed_or_land(*end) is not None:
            if not _near_open_sea(grids, *end):
                continue
            at_narrows = True
        if _land_missing(roots):
            continue
        group: list[RiverMouth] = []
        for k, root in enumerate(roots):
            found = _locate_entrance(root, outlet) if at_narrows else _locate_root(root, outlet)
            if not found:
                # No basis for moving this line: its mouth is the supplied end.
                x, y = net.xy(root)[-1]
                link = net.links[root]
                found = [
                    RiverMouth(
                        outlet, root, 1.0, round(float(x), 1), round(float(y), 1), "supplied", 0.0,
                        True, None, None, link["watercourse_name"],
                        round(float(link["upstream_length_m"] or 0.0) / 1000.0, 1),
                    )
                ]
            for m in found:
                m.main_stem = m.main_stem and k == 0
            group += found
        if not any(m.moved_m >= MIN_MOVE_M for m in group):
            continue
        for m in group:
            limit = net.tidal_limit(m.link_id)
            if limit is not None:
                m.tidal_limit_easting = round(limit[0], 1)
                m.tidal_limit_northing = round(limit[1], 1)
        out += group
    out.sort(key=lambda m: (m.outlet_node_id, not m.main_stem, m.link_id))
    return out


def save_mouths(path: Path, mouths: list[RiverMouth]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = ",\n".join(json.dumps(asdict(m), separators=(",", ":")) for m in mouths)
    head = json.dumps({"attribution": ATTRIBUTION, "closing_radius_m": CLOSING_RADIUS_M})
    path.write_text(f'{head[:-1]}, "mouths": [\n{rows}\n]}}\n', encoding="utf-8")


def load_mouths(path: Path = PACKAGED_MOUTHS_PATH) -> list[RiverMouth]:
    if not Path(path).exists():
        return []
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return [RiverMouth(**m) for m in data["mouths"]]


def _trim_geometry(
    coords: list[list[float]], xy: np.ndarray, frac: float, end_lonlat: tuple[float, float]
) -> list[list[float]]:
    """Keep the first ``frac`` of a line and finish it at ``end_lonlat``."""
    cum = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(xy, axis=0).T))])
    keep = [c for c, d in zip(coords, cum, strict=True) if d < frac * cum[-1] - 1.0]
    if not keep:
        keep = [coords[0]]
    return [*keep, [round(end_lonlat[0], 4), round(end_lonlat[1], 4)]]


def apply_river_mouths(store: LakehouseStore, mouths: list[RiverMouth] | None = None) -> dict[str, int]:
    """Trim the stored river network to the given mouths (default: the packaged set).

    Run it once on a freshly ingested network, before outfalls are snapped. Links
    seaward of a mouth lose their distance to the sea, which removes them from routing,
    snapping and the map. The main stem keeps its ``basin_id``. A branch that joined
    seaward of the main mouth becomes a basin of its own.
    """
    mouths = load_mouths() if mouths is None else mouths
    stats = {"mouths": len(mouths), "applied": 0, "unmatched": 0, "links_removed": 0}
    store.conn.execute("DELETE FROM river_mouths;")
    if not mouths:
        return stats
    net = _Network(store)
    full = {
        r["link_id"]: r
        for r in store.query_df(
            "SELECT link_id, dist_to_sea_m, travel_to_sea_h, basin_id, basin_name FROM river_links "
            "WHERE dist_to_sea_m IS NOT NULL"
        ).to_dicts()
    }
    # An outlet is trimmed only if every one of its mouths still fits the network.
    by_outlet: dict[str, list[RiverMouth]] = defaultdict(list)
    for m in mouths:
        by_outlet[m.outlet_node_id].append(m)

    node_rows: list[tuple[Any, ...]] = []
    link_updates: list[tuple[Any, ...]] = []
    trims: list[tuple[Any, ...]] = []
    removed: list[tuple[str]] = []
    mouth_rows: list[tuple[Any, ...]] = []
    for outlet, group in by_outlet.items():
        ok = all(
            m.link_id in net.links
            and net.links[m.link_id]["outlet_node_id"] == outlet
            and float(np.hypot(*(_sample_upstream(net.xy(m.link_id))[0] - (m.easting, m.northing)).T).min())
            <= MATCH_TOLERANCE_M
            for m in group
        )
        if not ok:
            stats["unmatched"] += len(group)
            continue
        landward: set[str] = set()
        for m in group:
            old = full[m.link_id]
            nxt = full.get(net.links[m.link_id]["next_link_id"] or "")
            cut_m = float(nxt["dist_to_sea_m"]) if nxt else 0.0
            cut_h = float(nxt["travel_to_sea_h"] or 0.0) if nxt else 0.0
            length = float(net.links[m.link_id]["length_m"])
            cut_m += length * (1.0 - m.link_fraction)
            cut_h += (float(old["travel_to_sea_h"] or 0.0) - cut_h) * (1.0 - m.link_fraction)
            node = f"mouth:{m.link_id}"
            basin = old["basin_id"] if m.main_stem else node
            names: dict[str, float] = defaultdict(float)
            todo, subtree = [m.link_id], []
            while todo:
                lid = todo.pop()
                subtree.append(lid)
                todo.extend(net.upstream.get(lid, []))
                lk = net.links[lid]
                if lk["watercourse_name"]:
                    names[lk["watercourse_name"]] += float(lk["length_m"])
            landward.update(subtree)
            name = old["basin_name"] if m.main_stem else (
                max(names, key=names.__getitem__) if names else f"Coastal Basin {m.link_id}"
            )
            for lid in subtree:
                f = full[lid]
                link_updates.append(
                    (
                        round(max(1.0, float(f["dist_to_sea_m"]) - cut_m), 2),
                        None
                        if f["travel_to_sea_h"] is None
                        else round(max(0.0, float(f["travel_to_sea_h"]) - cut_h), 2),
                        node,
                        basin,
                        name,
                        lid,
                    )
                )
            lat, lon = osgb_to_wgs84(m.easting, m.northing)
            node_rows.append((node, m.easting, m.northing, round(lat, 5), round(lon, 5), "mouth", True))
            geom = _trim_geometry(
                json.loads(net.links[m.link_id]["geom_wgs84_json"]),
                net.xy(m.link_id),
                m.link_fraction,
                (lon, lat),
            )
            trims.append(
                (
                    node,
                    round(max(1.0, length * m.link_fraction), 2),
                    json.dumps(geom, separators=(",", ":")),
                    m.link_id,
                )
            )
            limit = (None, None)
            if m.tidal_limit_easting is not None and m.tidal_limit_northing is not None:
                limit = (m.tidal_limit_easting, m.tidal_limit_northing)
            mouth_rows.append(
                (node, outlet, m.link_id, m.easting, m.northing, m.method, m.moved_m, m.main_stem, *limit,
                 m.release_easting, m.release_northing)
            )
        for root in net.roots.get(outlet, []):
            todo = [root]
            while todo:
                lid = todo.pop()
                if lid in landward:
                    continue
                removed.append((lid,))
                todo.extend(net.upstream.get(lid, []))
        stats["applied"] += len(group)

    c = store.conn
    if node_rows:
        c.execute("BEGIN")
        c.executemany("INSERT OR REPLACE INTO river_nodes VALUES (?, ?, ?, ?, ?, ?, ?)", node_rows)
        cols = ("dist_to_sea_m", "travel_to_sea_h", "outlet_node_id", "basin_id", "basin_name", "link_id")
        c.register(
            "_tmp_mouth_links",
            pa.table({k: list(v) for k, v in zip(cols, zip(*link_updates, strict=True), strict=True)}),
        )
        c.execute(
            """
            UPDATE river_links AS l SET
                dist_to_sea_m = t.dist_to_sea_m, travel_to_sea_h = t.travel_to_sea_h,
                outlet_node_id = t.outlet_node_id, basin_id = t.basin_id, basin_name = t.basin_name
            FROM _tmp_mouth_links AS t WHERE l.link_id = t.link_id
            """
        )
        c.unregister("_tmp_mouth_links")
        c.executemany(
            "UPDATE river_links SET end_node = ?, next_link_id = NULL, length_m = ?, "
            "geom_wgs84_json = ? WHERE link_id = ?",
            trims,
        )
        if removed:
            c.executemany(
                "UPDATE river_links SET dist_to_sea_m = NULL, travel_to_sea_h = NULL, "
                "next_link_id = NULL, outlet_node_id = NULL, basin_id = NULL, basin_name = NULL "
                "WHERE link_id = ?",
                removed,
            )
        c.executemany(
            "INSERT INTO river_mouths (node_id, supplied_outlet_node_id, link_id, easting, northing, "
            "method, moved_m, main_stem, tidal_limit_easting, tidal_limit_northing, release_easting, "
            "release_northing) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            mouth_rows,
        )
        c.execute("COMMIT")
    stats["links_removed"] = len(removed)
    return stats
