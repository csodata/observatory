"""Ordnance Survey Open Rivers (GB) GeoPackage loader, DAG builder, and outfall snapping."""

from __future__ import annotations

import heapq
import json
import re
import shutil
import sqlite3
import struct
import subprocess
import zipfile
from collections import Counter, defaultdict
from dataclasses import dataclass
from math import hypot
from pathlib import Path
from typing import Any

import httpx
import numpy as np
import pyarrow as pa
from pyproj import Transformer
from scipy.spatial import cKDTree

from csodata.geo import is_valid_osgb, is_valid_uk_latlon, wgs84_to_osgb
from csodata.ingest.bathing_waters import OfficialWaters
from csodata.storage import LakehouseStore

OS_OPEN_RIVERS_URL = (
    "https://api.os.uk/downloads/v1/products/OpenRivers/downloads"
    "?area=GB&format=GeoPackage&redirect"
)
ORN_V2_URL = "https://openrivers.net/download/ORN_v2_GeoPackage.zip"

_STOPWORDS = {
    "river",
    "brook",
    "beck",
    "burn",
    "stream",
    "water",
    "watercourse",
    "tributary",
    "trib",
    "of",
    "the",
    "and",
    "via",
    "sws",
    "unnamed",
    "upper",
    "lower",
    "middle",
    "main",
    "estuary",
    "tidal",
    "drain",
    "ditch",
    "dyke",
    "culvert",
    "surface",
    "sewer",
    "outfall",
    "to",
    "a",
    "in",
    "at",
    "near",
}


@dataclass(frozen=True)
class RiverIngestStats:
    nodes_stored: int
    links_stored: int
    sea_outlets: int
    reachable_links: int
    source: str = "os_open_rivers"
    hybrid_links_added: int = 0
    inland_sinks: int = 0


def estimate_reach_velocity_ms(
    q_m3s: float | np.ndarray, form: str | None = None
) -> float | np.ndarray:
    """Estimate reach-form-aware flow/flushing velocity (m/s) from discharge Q (m3/s)."""
    fl = (form or "inlandRiver").strip().lower()
    if "tidal" in fl:
        # Net subtidal seaward flushing velocity (slower than fluvial due to tidal oscillation)
        v = np.clip(0.12 * (np.asarray(q_m3s, dtype=float) ** 0.25), 0.08, 0.35)
    elif fl == "lake":
        # Reservoir / lake detention through-flow
        v = np.clip(0.06 * (np.asarray(q_m3s, dtype=float) ** 0.20), 0.04, 0.18)
    elif "canal" in fl:
        # Slack-water navigation / canalised reach
        v = np.clip(0.08 * (np.asarray(q_m3s, dtype=float) ** 0.20), 0.05, 0.25)
    else:
        # Leopold-Maddock downstream hydraulic geometry for free-flowing rivers
        v = np.clip(0.35 * (np.asarray(q_m3s, dtype=float) ** 0.34), 0.15, 1.60)
    if np.ndim(q_m3s) == 0:
        return float(v)
    return v


@dataclass(frozen=True)
class SnapStats:
    eligible_assets: int
    snapped_total: int
    snapped_high_conf: int
    snapped_medium_conf: int
    unsnapped: int


def download_os_open_rivers(
    cache_dir: Path = Path("data/cache"),
    force: bool = False,
) -> Path:
    """Download and extract the GB OS Open Rivers GeoPackage (OGL v3.0, keyless)."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    gpkg_path = cache_dir / "oprvrs_gb.gpkg"
    zip_path = cache_dir / "oprvrs_gpkg_gb.zip"

    if gpkg_path.exists() and not force:
        return gpkg_path

    if not zip_path.exists() or force:
        headers = {"User-Agent": "csodata-observatory/2.0 (+https://github.com/csodata)"}
        with (
            httpx.Client(timeout=180.0, headers=headers, follow_redirects=True) as client,
            client.stream("GET", OS_OPEN_RIVERS_URL) as resp,
        ):
                resp.raise_for_status()
                tmp_zip = zip_path.with_suffix(".zip.part")
                with tmp_zip.open("wb") as fh:
                    for chunk in resp.iter_bytes(chunk_size=1024 * 256):
                        fh.write(chunk)
                tmp_zip.replace(zip_path)

    with zipfile.ZipFile(zip_path, "r") as zf:
        gpkg_members = [m for m in zf.namelist() if m.lower().endswith(".gpkg")]
        if not gpkg_members:
            raise RuntimeError(f"No .gpkg file found inside {zip_path}")
        member = gpkg_members[0]
        tmp_gpkg = gpkg_path.with_suffix(".gpkg.part")
        with zf.open(member) as src, tmp_gpkg.open("wb") as dst:
            while True:
                buf = src.read(1024 * 512)
                if not buf:
                    break
                dst.write(buf)
        tmp_gpkg.replace(gpkg_path)

    return gpkg_path


def _extract_orn_slim_table(src_gpkg: Path, dst_gpkg: Path) -> None:
    """Copy only the ORN polyline table into a compact (~55 MB) SQLite GeoPackage."""
    tmp_dst = dst_gpkg.with_suffix(".gpkg.part")
    if tmp_dst.exists():
        tmp_dst.unlink()

    src_conn = sqlite3.connect(f"file:{src_gpkg}?mode=ro", uri=True)
    dst_conn = sqlite3.connect(str(tmp_dst))
    try:
        orn_tbl = _find_table(src_conn, "ORN", "orn")
        cols = {r[1] for r in src_conn.execute(f"PRAGMA table_info('{orn_tbl}')").fetchall()}
        wanted = [
            "OBJECTID",
            "Fnode",
            "Tnode",
            "CatchID",
            "Dist2Mth",
            "Strahler",
            "US_Accum",
            "name1",
            "form",
            "flow",
            "Shape",
        ]
        sel_cols = [_pick_col(cols, c) or "NULL" for c in wanted]

        dst_conn.execute("PRAGMA journal_mode=OFF;")
        dst_conn.execute("PRAGMA synchronous=OFF;")
        dst_conn.execute(
            """
            CREATE TABLE ORN (
                OBJECTID INTEGER PRIMARY KEY,
                Fnode INTEGER,
                Tnode INTEGER,
                CatchID INTEGER,
                Dist2Mth REAL,
                Strahler INTEGER,
                US_Accum REAL,
                name1 TEXT,
                form TEXT,
                flow TEXT,
                Shape BLOB
            )
            """
        )
        cur = src_conn.execute(f"SELECT {', '.join(sel_cols)} FROM '{orn_tbl}'")
        while True:
            batch = cur.fetchmany(5000)
            if not batch:
                break
            dst_conn.executemany(
                "INSERT INTO ORN VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                batch,
            )
        dst_conn.commit()
    finally:
        src_conn.close()
        dst_conn.close()

    tmp_dst.replace(dst_gpkg)


def _extract_zip_member(zip_path: Path, member: str, dst_path: Path) -> None:
    """Extract a zip member to `dst_path`, falling back to unzip/7z for Deflate64."""
    try:
        with zipfile.ZipFile(zip_path, "r") as zf, zf.open(member) as src, dst_path.open("wb") as dst:
            while True:
                buf = src.read(1024 * 512)
                if not buf:
                    break
                dst.write(buf)
        return
    except NotImplementedError:
        pass

    unzip_bin = shutil.which("unzip")
    sevenz_bin = shutil.which("7z")
    if unzip_bin:
        cmd = [unzip_bin, "-p", str(zip_path), member]
    elif sevenz_bin:
        cmd = [sevenz_bin, "e", "-so", str(zip_path), member]
    else:
        raise RuntimeError(
            f"Unsupported zip compression in {zip_path} and neither 'unzip' nor '7z' is available."
        )
    with dst_path.open("wb") as dst:
        subprocess.run(cmd, stdout=dst, check=True)


def download_orn_v2(
    cache_dir: Path = Path("data/cache"),
    force: bool = False,
) -> Path:
    """Download and extract a slim ORN-only OpenRiversNetwork v2 GeoPackage (OGL v3.0, keyless)."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    slim_path = cache_dir / "orn_v2_slim.gpkg"
    full_path = cache_dir / "orn_v2.gpkg"
    zip_path = cache_dir / "orn_v2_gpkg.zip"

    if slim_path.exists() and not force:
        return slim_path

    if full_path.exists() and not force:
        _extract_orn_slim_table(full_path, slim_path)
        return slim_path

    if not zip_path.exists() or force:
        headers = {"User-Agent": "csodata-observatory/2.0 (+https://github.com/csodata)"}
        with (
            httpx.Client(timeout=300.0, headers=headers, follow_redirects=True) as client,
            client.stream("GET", ORN_V2_URL) as resp,
        ):
            resp.raise_for_status()
            tmp_zip = zip_path.with_suffix(".zip.part")
            with tmp_zip.open("wb") as fh:
                for chunk in resp.iter_bytes(chunk_size=1024 * 256):
                    fh.write(chunk)
            tmp_zip.replace(zip_path)

    tmp_full = cache_dir / "orn_v2_full.gpkg.part"
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            gpkg_members = [m for m in zf.namelist() if m.lower().endswith(".gpkg")]
            if not gpkg_members:
                raise RuntimeError(f"No .gpkg file found inside {zip_path}")
            member = gpkg_members[0]
        _extract_zip_member(zip_path, member, tmp_full)
        _extract_orn_slim_table(tmp_full, slim_path)
    finally:
        if tmp_full.exists():
            tmp_full.unlink()
        if zip_path.exists():
            zip_path.unlink()

    return slim_path


def _parse_wkb_geometry(buf: bytes, pos: int) -> tuple[str, Any, int]:
    """Parse an ISO WKB / EWKB geometry starting at `pos`, returning (kind, coords, next_pos)."""
    bo = "<" if buf[pos] == 1 else ">"
    raw_type = struct.unpack_from(bo + "I", buf, pos + 1)[0]
    pos += 5

    has_ewkb_srid = bool(raw_type & 0x20000000)
    has_ewkb_z = bool(raw_type & 0x80000000)
    has_ewkb_m = bool(raw_type & 0x40000000)
    if has_ewkb_srid:
        pos += 4

    wkb_no_flags = raw_type & 0x0FFFFFFF
    iso_dim_code = wkb_no_flags // 1000
    base_type = wkb_no_flags % 1000

    dims = 2
    if has_ewkb_z or iso_dim_code in (1, 3):
        dims += 1
    if has_ewkb_m or iso_dim_code in (2, 3):
        dims += 1

    if base_type == 1:  # Point
        x, y = struct.unpack_from(bo + "2d", buf, pos)
        pos += dims * 8
        return "Point", (float(x), float(y)), pos

    if base_type == 2:  # LineString
        n_pts = struct.unpack_from(bo + "I", buf, pos)[0]
        pos += 4
        pts: list[tuple[float, float]] = []
        step = dims * 8
        for _ in range(n_pts):
            x, y = struct.unpack_from(bo + "2d", buf, pos)
            pts.append((float(x), float(y)))
            pos += step
        return "LineString", pts, pos

    if base_type == 5:  # MultiLineString
        n_lines = struct.unpack_from(bo + "I", buf, pos)[0]
        pos += 4
        merged: list[tuple[float, float]] = []
        for _ in range(n_lines):
            _, sub_pts, pos = _parse_wkb_geometry(buf, pos)
            if sub_pts:
                if merged and merged[-1] == sub_pts[0]:
                    merged.extend(sub_pts[1:])
                else:
                    merged.extend(sub_pts)
        return "MultiLineString", merged, pos

    raise ValueError(f"Unsupported WKB geometry type: {base_type} (raw={raw_type})")


def parse_gpkg_wkb(blob: bytes | memoryview | None) -> tuple[str, Any] | None:
    """Parse an OGC GeoPackage binary geometry blob into ('Point', (x, y)) or ('LineString', [...])."""
    if blob is None:
        return None
    raw = bytes(blob)
    if len(raw) < 13:
        return None

    if raw[:2] == b"GP":
        flags = raw[3]
        if (flags >> 5) & 0x01:  # empty geometry bit
            return None
        env_ind = (flags >> 1) & 0x07
        env_sizes = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}
        if env_ind not in env_sizes:
            raise ValueError(f"Invalid GeoPackage envelope indicator: {env_ind}")
        offset = 8 + env_sizes[env_ind]
    else:
        # Allow raw WKB fallback
        offset = 0

    kind, coords, _ = _parse_wkb_geometry(raw, offset)
    if kind == "MultiLineString":
        kind = "LineString"
    return kind, coords


def simplify_polyline(
    coords: list[tuple[float, float]], tol_m: float = 40.0
) -> list[tuple[float, float]]:
    """Iterative Ramer-Douglas-Peucker simplification in planar OSGB36 metres."""
    if len(coords) <= 2 or tol_m <= 0.0:
        return coords

    keep = [False] * len(coords)
    keep[0] = True
    keep[-1] = True
    stack = [(0, len(coords) - 1)]

    while stack:
        start, end = stack.pop()
        if end - start <= 1:
            continue
        ax, ay = coords[start]
        bx, by = coords[end]
        dx = bx - ax
        dy = by - ay
        seg_len_sq = dx * dx + dy * dy

        max_d = -1.0
        max_idx = -1
        for i in range(start + 1, end):
            px, py = coords[i]
            if seg_len_sq == 0.0:
                d = hypot(px - ax, py - ay)
            else:
                t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / seg_len_sq))
                proj_x = ax + t * dx
                proj_y = ay + t * dy
                d = hypot(px - proj_x, py - proj_y)
            if d > max_d:
                max_d = d
                max_idx = i

        if max_d > tol_m and max_idx != -1:
            keep[max_idx] = True
            stack.append((start, max_idx))
            stack.append((max_idx, end))

    return [pt for pt, k in zip(coords, keep, strict=True) if k]


def _pick_col(cols: set[str], *candidates: str) -> str | None:
    lower_map = {c.lower(): c for c in cols}
    for cand in candidates:
        if cand.lower() in lower_map:
            return lower_map[cand.lower()]
    return None


def _find_table(conn: sqlite3.Connection, *candidates: str) -> str:
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE type IN ('table', 'view')"
    ).fetchall()
    by_lower = {r[0].lower(): r[0] for r in rows}
    for cand in candidates:
        if cand.lower() in by_lower:
            return by_lower[cand.lower()]
    raise RuntimeError(f"Could not find any of tables {candidates} in GeoPackage")


def ingest_os_open_rivers(
    store: LakehouseStore,
    gpkg_path: Path,
    simplify_tol_m: float = 40.0,
) -> RiverIngestStats:
    """Ingest OS Open Rivers GeoPackage into DuckDB as a cycle-free directed river DAG."""
    gconn = sqlite3.connect(str(gpkg_path))
    try:
        node_tbl = _find_table(gconn, "hydro_node", "HydroNode")
        link_tbl = _find_table(gconn, "watercourse_link", "WatercourseLink")

        node_cols = {r[1] for r in gconn.execute(f"PRAGMA table_info('{node_tbl}')").fetchall()}
        link_cols = {r[1] for r in gconn.execute(f"PRAGMA table_info('{link_tbl}')").fetchall()}

        n_id_col = _pick_col(node_cols, "id", "identifier", "fid")
        n_cat_col = _pick_col(
            node_cols, "hydro_node_category", "hydronode_category", "hydroNodeCategory", "category"
        )
        n_geom_col = _pick_col(node_cols, "geom", "geometry")
        if not n_id_col or not n_geom_col:
            raise RuntimeError(f"Missing required columns on {node_tbl}: {sorted(node_cols)}")

        l_id_col = _pick_col(link_cols, "id", "identifier", "fid")
        l_start_col = _pick_col(link_cols, "start_node", "startNode")
        l_end_col = _pick_col(link_cols, "end_node", "endNode")
        l_dir_col = _pick_col(link_cols, "flow_direction", "flowDirection")
        l_name_col = _pick_col(link_cols, "watercourse_name", "name1", "watercourseName")
        l_form_col = _pick_col(link_cols, "form")
        l_len_col = _pick_col(link_cols, "length")
        l_geom_col = _pick_col(link_cols, "geom", "geometry")
        if not all((l_id_col, l_start_col, l_end_col, l_geom_col)):
            raise RuntimeError(f"Missing required columns on {link_tbl}: {sorted(link_cols)}")

        # 1. Load HydroNodes
        n_sel = [n_id_col, n_geom_col] + ([n_cat_col] if n_cat_col else [])
        nodes_raw: dict[str, dict[str, Any]] = {}
        for row in gconn.execute(f"SELECT {', '.join(n_sel)} FROM '{node_tbl}'"):
            nid = str(row[0])
            parsed = parse_gpkg_wkb(row[1])
            if not parsed or parsed[0] != "Point":
                continue
            ex, ny = parsed[1]
            cat = str(row[2]) if n_cat_col and row[2] is not None else None
            is_outlet = bool(cat and "outlet" in cat.lower())
            nodes_raw[nid] = {
                "node_id": nid,
                "easting": float(ex),
                "northing": float(ny),
                "category": cat,
                "is_sea_outlet": is_outlet,
            }

        # 2. Load WatercourseLinks & orient along flow_direction
        l_sel_cols = [l_id_col, l_start_col, l_end_col, l_geom_col]
        opt_idx: dict[str, int] = {}
        for key, col in (
            ("dir", l_dir_col),
            ("name", l_name_col),
            ("form", l_form_col),
            ("len", l_len_col),
        ):
            if col:
                opt_idx[key] = len(l_sel_cols)
                l_sel_cols.append(col)

        links_raw: list[dict[str, Any]] = []
        adj_rev: dict[str, list[tuple[int, str, float]]] = defaultdict(list)
        out_links: dict[str, list[int]] = defaultdict(list)
        in_links: dict[str, list[int]] = defaultdict(list)

        for row in gconn.execute(f"SELECT {', '.join(l_sel_cols)} FROM '{link_tbl}'"):
            lid = str(row[0])
            s_node = str(row[1]) if row[1] is not None else None
            e_node = str(row[2]) if row[2] is not None else None
            if not s_node or not e_node or s_node == e_node:
                continue
            parsed = parse_gpkg_wkb(row[3])
            if not parsed or parsed[0] != "LineString" or len(parsed[1]) < 2:
                continue
            coords: list[tuple[float, float]] = parsed[1]

            flow_dir = (
                str(row[opt_idx["dir"]]).strip().lower()
                if "dir" in opt_idx and row[opt_idx["dir"]] is not None
                else "indirection"
            )
            if "opposite" in flow_dir:
                s_node, e_node = e_node, s_node
                coords = list(reversed(coords))

            w_name = (
                str(row[opt_idx["name"]]).strip()
                if "name" in opt_idx and row[opt_idx["name"]] is not None
                else None
            )
            if w_name == "":
                w_name = None
            form = (
                str(row[opt_idx["form"]]).strip()
                if "form" in opt_idx and row[opt_idx["form"]] is not None
                else None
            )

            length_m: float | None = None
            if "len" in opt_idx and row[opt_idx["len"]] is not None:
                try:
                    length_m = float(row[opt_idx["len"]])
                except (TypeError, ValueError):
                    length_m = None
            if length_m is None or length_m <= 0.0:
                length_m = sum(
                    hypot(coords[i + 1][0] - coords[i][0], coords[i + 1][1] - coords[i][1])
                    for i in range(len(coords) - 1)
                )
            length_m = max(1.0, float(length_m))

            idx = len(links_raw)
            is_canal = bool(form and "canal" in form.lower())
            # Penalize canals in reverse Dijkstra so rivers prefer natural channels
            routing_cost = length_m * (20.0 if is_canal else 1.0)

            links_raw.append(
                {
                    "link_id": lid,
                    "start_node": s_node,
                    "end_node": e_node,
                    "watercourse_name": w_name,
                    "form": form,
                    "length_m": round(length_m, 2),
                    "is_canal": is_canal,
                    "coords": coords,
                }
            )
            out_links[s_node].append(idx)
            in_links[e_node].append(idx)
            adj_rev[e_node].append((idx, s_node, routing_cost))
    finally:
        gconn.close()

    # Mark zero-out-degree tidal terminal nodes as sea outlets too
    for nid, nd in nodes_raw.items():
        if not nd["is_sea_outlet"] and not out_links.get(nid):
            inc = in_links.get(nid, [])
            if any("tidal" in (links_raw[i]["form"] or "").lower() for i in inc):
                nd["is_sea_outlet"] = True

    # 3. Reverse Dijkstra, DAG construction, hydraulic travel time & DuckDB persistence
    return _finalize_river_dag_and_persist(
        store=store,
        nodes_raw=nodes_raw,
        links_raw=links_raw,
        out_links=out_links,
        in_links=in_links,
        adj_rev=adj_rev,
        simplify_tol_m=simplify_tol_m,
        source="os_open_rivers",
        hybrid_links_added=0,
        inland_sinks=0,
        canal_penalty=20.0,
    )


def _finalize_river_dag_and_persist(
    store: LakehouseStore,
    nodes_raw: dict[str, dict[str, Any]],
    links_raw: list[dict[str, Any]],
    out_links: dict[str, list[int]],
    in_links: dict[str, list[int]],
    adj_rev: dict[str, list[tuple[int, str, float]]],
    simplify_tol_m: float,
    source: str,
    hybrid_links_added: int,
    inland_sinks: int,
    canal_penalty: float = 20.0,
) -> RiverIngestStats:
    """Run Reverse Dijkstra from sea outlets, build cycle-free DAG, and persist to DuckDB."""
    node_dist: dict[str, float] = {}
    node_cost: dict[str, float] = {}
    node_outlet: dict[str, str] = {}
    heap: list[tuple[float, float, str, str]] = []

    for nid, nd in nodes_raw.items():
        if nd["is_sea_outlet"]:
            node_cost[nid] = 0.0
            node_dist[nid] = 0.0
            node_outlet[nid] = nid
            heapq.heappush(heap, (0.0, 0.0, nid, nid))

    while heap:
        cost, dist, u, outlet = heapq.heappop(heap)
        if cost > node_cost.get(u, float("inf")):
            continue
        for l_idx, prev_node, edge_cost in adj_rev.get(u, []):
            new_cost = cost + edge_cost
            if new_cost < node_cost.get(prev_node, float("inf")):
                new_dist = dist + links_raw[l_idx]["length_m"]
                node_cost[prev_node] = new_cost
                node_dist[prev_node] = new_dist
                node_outlet[prev_node] = outlet
                heapq.heappush(heap, (new_cost, new_dist, prev_node, outlet))

    # Select single primary outgoing link per node (strictly decreasing cost -> cycle-free DAG)
    best_out_link: dict[str, int] = {}
    for u, candidates in out_links.items():
        if nodes_raw.get(u, {}).get("is_sea_outlet"):
            continue
        u_cost = node_cost.get(u)
        if u_cost is None:
            continue
        best_idx = None
        best_score = float("inf")
        for idx in candidates:
            v = links_raw[idx]["end_node"]
            v_cost = node_cost.get(v)
            if v_cost is None or v_cost >= u_cost:
                continue
            edge_cost = links_raw[idx]["length_m"] * (
                canal_penalty if links_raw[idx]["is_canal"] else 1.0
            )
            score = edge_cost + v_cost
            if score < best_score:
                best_score = score
                best_idx = idx
        if best_idx is not None:
            best_out_link[u] = best_idx

    # Assign next_link_id, dist_to_sea_m, outlet_node_id
    reachable_indices: list[int] = []
    for idx, lk in enumerate(links_raw):
        s_node = lk["start_node"]
        e_node = lk["end_node"]
        nxt_idx = best_out_link.get(e_node)
        lk["next_link_id"] = links_raw[nxt_idx]["link_id"] if nxt_idx is not None else None
        lk["_nxt_idx"] = nxt_idx

        e_dist = node_dist.get(e_node)
        if e_dist is not None and s_node in node_dist:
            lk["dist_to_sea_m"] = round(e_dist + lk["length_m"], 2)
            lk["outlet_node_id"] = node_outlet[e_node]
            lk["basin_id"] = node_outlet[e_node]
            reachable_indices.append(idx)
        else:
            lk["dist_to_sea_m"] = None
            lk["outlet_node_id"] = None
            lk["basin_id"] = None

    # Topological pass (headwaters -> sea) for upstream_length_m & Strahler order
    reachable_indices.sort(key=lambda i: -(links_raw[i]["dist_to_sea_m"] or 0.0))
    up_len = [0.0] * len(links_raw)
    child_orders: list[list[int]] = [[] for _ in links_raw]
    strahler = [1] * len(links_raw)

    for idx in reachable_indices:
        orders = child_orders[idx]
        if orders:
            mx = max(orders)
            strahler[idx] = mx + 1 if orders.count(mx) >= 2 else mx
        up_len[idx] += links_raw[idx]["length_m"]
        nxt = links_raw[idx]["_nxt_idx"]
        if nxt is not None:
            up_len[nxt] += up_len[idx]
            child_orders[nxt].append(strahler[idx])

    # Reverse topological pass (sea -> headwaters) for form-aware hydraulic travel_to_sea_h
    travel_to_sea_h: list[float | None] = [None] * len(links_raw)
    for idx in reversed(reachable_indices):
        lk = links_raw[idx]
        up_m = max(100.0, float(up_len[idx] or lk["length_m"]))
        q = float(np.clip(0.00012 * (up_m ** 0.95), 0.08, 120.0))
        v = float(estimate_reach_velocity_ms(q, lk.get("form")))
        tau_h = (max(1.0, float(lk["length_m"])) / v) / 3600.0
        nxt = lk["_nxt_idx"]
        nxt_h = (
            float(travel_to_sea_h[nxt])
            if nxt is not None and travel_to_sea_h[nxt] is not None
            else 0.0
        )
        travel_to_sea_h[idx] = round(tau_h + nxt_h, 2)

    # Name each basin by its dominant main-stem watercourse near the outlet
    basin_name_votes: dict[str, Counter[str]] = defaultdict(Counter)
    for idx in reachable_indices:
        lk = links_raw[idx]
        bid = lk["basin_id"]
        if bid and lk["watercourse_name"]:
            # Weight by Strahler order and length so main stem wins over minor tributaries
            basin_name_votes[bid][lk["watercourse_name"]] += lk["length_m"] * strahler[idx]

    basin_names: dict[str, str] = {}
    for bid, votes in basin_name_votes.items():
        basin_names[bid] = votes.most_common(1)[0][0]

    # Vectorized OSGB36 -> WGS84 transforms for nodes & simplified link geometries
    transformer = Transformer.from_crs("EPSG:27700", "EPSG:4326", always_xy=True)

    node_rows: list[dict[str, Any]] = []
    if nodes_raw:
        n_list = list(nodes_raw.values())
        e_arr = np.array([n["easting"] for n in n_list], dtype=float)
        n_arr = np.array([n["northing"] for n in n_list], dtype=float)
        lons, lats = transformer.transform(e_arr, n_arr)
        for i, nd in enumerate(n_list):
            lat_v = float(lats[i])
            lon_v = float(lons[i])
            node_rows.append(
                {
                    "node_id": nd["node_id"],
                    "easting": round(nd["easting"], 1),
                    "northing": round(nd["northing"], 1),
                    "lat": round(lat_v, 5) if is_valid_uk_latlon(lat_v, lon_v) else None,
                    "lon": round(lon_v, 5) if is_valid_uk_latlon(lat_v, lon_v) else None,
                    "category": nd["category"],
                    "is_sea_outlet": nd["is_sea_outlet"],
                }
            )

    link_rows: list[dict[str, Any]] = []
    for idx, lk in enumerate(links_raw):
        simp = simplify_polyline(lk["coords"], tol_m=simplify_tol_m)
        xs = np.array([p[0] for p in simp], dtype=float)
        ys = np.array([p[1] for p in simp], dtype=float)
        w_lons, w_lats = transformer.transform(xs, ys)
        wgs_coords = [
            [round(float(lo), 4), round(float(la), 4)]
            for lo, la in zip(w_lons, w_lats, strict=True)
        ]
        bid = lk["basin_id"]
        link_rows.append(
            {
                "link_id": lk["link_id"],
                "start_node": lk["start_node"],
                "end_node": lk["end_node"],
                "next_link_id": lk["next_link_id"],
                "watercourse_name": lk["watercourse_name"],
                "form": lk["form"],
                "length_m": lk["length_m"],
                "strahler_order": strahler[idx],
                "upstream_length_m": round(up_len[idx], 1),
                "dist_to_sea_m": lk["dist_to_sea_m"],
                "travel_to_sea_h": travel_to_sea_h[idx],
                "outlet_node_id": lk["outlet_node_id"],
                "basin_id": bid,
                "basin_name": basin_names.get(bid, f"Coastal Basin {bid[:8]}") if bid else None,
                "mouth_bw_sf_name": None,
                "mouth_bw_sf_km": None,
                "geom_wgs84_json": json.dumps(wgs_coords, separators=(",", ":")),
            }
        )

    store.conn.execute("DELETE FROM river_nodes;")
    if node_rows:
        n_tbl = pa.Table.from_pylist(node_rows)
        store.conn.register("_tmp_rnodes", n_tbl)
        store.conn.execute("INSERT INTO river_nodes SELECT * FROM _tmp_rnodes")
        store.conn.unregister("_tmp_rnodes")

    store.conn.execute("DELETE FROM river_links;")
    if link_rows:
        l_tbl = pa.Table.from_pylist(link_rows)
        store.conn.register("_tmp_rlinks", l_tbl)
        store.conn.execute(
            """
            INSERT INTO river_links (
                link_id, start_node, end_node, next_link_id, watercourse_name, form,
                length_m, strahler_order, upstream_length_m, dist_to_sea_m,
                travel_to_sea_h, outlet_node_id, basin_id, basin_name,
                mouth_bw_sf_name, mouth_bw_sf_km, geom_wgs84_json
            )
            SELECT
                link_id, start_node, end_node, next_link_id, watercourse_name, form,
                length_m, strahler_order, upstream_length_m, dist_to_sea_m,
                travel_to_sea_h, outlet_node_id, basin_id, basin_name,
                mouth_bw_sf_name, mouth_bw_sf_km, geom_wgs84_json
            FROM _tmp_rlinks
            """
        )
        store.conn.unregister("_tmp_rlinks")

    sea_outlets = sum(1 for n in node_rows if n["is_sea_outlet"])
    return RiverIngestStats(
        nodes_stored=len(node_rows),
        links_stored=len(link_rows),
        sea_outlets=sea_outlets,
        reachable_links=len(reachable_indices),
        source=source,
        hybrid_links_added=hybrid_links_added,
        inland_sinks=inland_sinks,
    )


def _add_synthetic_link(
    nodes_raw: dict[str, dict[str, Any]],
    links_raw: list[dict[str, Any]],
    out_links: dict[str, list[int]],
    in_links: dict[str, list[int]],
    adj_rev: dict[str, list[tuple[int, str, float]]],
    link_id: str,
    s_node: str,
    e_node: str,
    watercourse_name: str | None,
    form: str,
    coords: list[tuple[float, float]] | None = None,
    canal_penalty: float = 2.0,
) -> int:
    """Append a link into the raw graph structures and return its index."""
    if coords is None:
        sn = nodes_raw[s_node]
        en = nodes_raw[e_node]
        coords = [(sn["easting"], sn["northing"]), (en["easting"], en["northing"])]
    length_m = max(
        1.0,
        sum(
            hypot(coords[i + 1][0] - coords[i][0], coords[i + 1][1] - coords[i][1])
            for i in range(len(coords) - 1)
        ),
    )
    is_canal = "canal" in form.lower()
    routing_cost = length_m * (canal_penalty if is_canal else 1.0)
    idx = len(links_raw)
    links_raw.append(
        {
            "link_id": link_id,
            "start_node": s_node,
            "end_node": e_node,
            "watercourse_name": watercourse_name,
            "form": form,
            "length_m": round(length_m, 2),
            "is_canal": is_canal,
            "coords": coords,
        }
    )
    out_links[s_node].append(idx)
    in_links[e_node].append(idx)
    adj_rev[e_node].append((idx, s_node, routing_cost))
    return idx


def _stitch_mersey_ship_canal_corridor(
    nodes_raw: dict[str, dict[str, Any]],
    links_raw: list[dict[str, Any]],
    out_links: dict[str, list[int]],
    in_links: dict[str, list[int]],
    adj_rev: dict[str, list[tuple[int, str, float]]],
    os_gpkg_path: Path,
) -> int:
    """Restore Mersey/Irwell/Bollin/Weaver connectivity via the Manchester Ship Canal from OS Open Rivers."""
    # Find non-tidal ORN terminals in the Mersey / Ship Canal corridor (OSGB36 box)
    corridor_terms: list[str] = []
    for nid, nd in nodes_raw.items():
        if out_links.get(nid) or not in_links.get(nid):
            continue
        if not (340000.0 <= nd["easting"] <= 376000.0 and 374000.0 <= nd["northing"] <= 398000.0):
            continue
        inc = in_links[nid]
        if any("tidal" in (links_raw[i].get("form") or "").lower() for i in inc):
            continue
        corridor_terms.append(nid)

    if not corridor_terms:
        return 0

    added = 0

    # 1. Connect inland Irwell/Upper Mersey terminal onto the natural River Mersey if within 2.5 km
    mersey_starts: list[tuple[float, float, str]] = []
    for lk in links_raw:
        nm = (lk.get("watercourse_name") or "").lower()
        sn = nodes_raw[lk["start_node"]]
        if (
            "mersey" in nm
            and "tidal" not in (lk.get("form") or "").lower()
            and 358000.0 <= sn["easting"] <= 368500.0
            and 386000.0 <= sn["northing"] <= 391500.0
        ):
            mersey_starts.append((sn["easting"], sn["northing"], lk["start_node"]))

    stitched_terms: set[str] = set()
    if mersey_starts:
        for t in corridor_terms:
            nd = nodes_raw[t]
            # Only bridge major east-side inland terminals (east of 365000) to River Mersey
            if nd["easting"] < 365000.0:
                continue
            best_m = None
            for me, mn, m_nid in mersey_starts:
                if m_nid == t:
                    continue
                d = hypot(me - nd["easting"], mn - nd["northing"])
                if d <= 2500.0 and (best_m is None or d < best_m[0]):
                    best_m = (d, m_nid)
            if best_m is not None:
                _add_synthetic_link(
                    nodes_raw,
                    links_raw,
                    out_links,
                    in_links,
                    adj_rev,
                    link_id=f"orn_hyb:mersey_{len(links_raw)}",
                    s_node=t,
                    e_node=best_m[1],
                    watercourse_name="River Mersey",
                    form="inlandRiver",
                )
                stitched_terms.add(t)
                added += 1

    # 2. Load Manchester Ship Canal trunk west of Partington/Warburton from OS Open Rivers
    os_conn = sqlite3.connect(f"file:{os_gpkg_path}?mode=ro", uri=True)
    try:
        link_tbl = _find_table(os_conn, "watercourse_link", "WatercourseLink")
        l_cols = {r[1] for r in os_conn.execute(f"PRAGMA table_info('{link_tbl}')").fetchall()}
        l_id_col = _pick_col(l_cols, "id", "identifier", "fid")
        l_start_col = _pick_col(l_cols, "start_node", "startNode")
        l_end_col = _pick_col(l_cols, "end_node", "endNode")
        l_name_col = _pick_col(l_cols, "watercourse_name", "name1", "watercourseName")
        l_geom_col = _pick_col(l_cols, "geom", "geometry")
        if not all((l_id_col, l_start_col, l_end_col, l_name_col, l_geom_col)):
            return added

        msc_nodes: dict[str, tuple[float, float]] = {}
        msc_in: dict[str, list[int]] = defaultdict(list)
        msc_out: dict[str, list[int]] = defaultdict(list)

        q = (
            f"SELECT {l_id_col}, {l_start_col}, {l_end_col}, {l_name_col}, {l_geom_col} "
            f"FROM '{link_tbl}' WHERE LOWER({l_name_col}) LIKE '%manchester ship%'"
        )
        for row in os_conn.execute(q):
            lid, sn_raw, en_raw, w_name, blob = row
            if not sn_raw or not en_raw or sn_raw == en_raw:
                continue
            parsed = parse_gpkg_wkb(blob)
            if not parsed or parsed[0] != "LineString" or len(parsed[1]) < 2:
                continue
            coords = parsed[1]
            # Keep trunk west of Warburton/Partington (E <= 369000)
            if max(p[0] for p in coords) > 369000.0:
                continue

            s_node = f"os_msc_n:{sn_raw}"
            e_node = f"os_msc_n:{en_raw}"
            # Orient strictly east-to-west toward Mersey Estuary
            if coords[0][0] < coords[-1][0]:
                s_node, e_node = e_node, s_node
                coords = list(reversed(coords))

            for nid, pt in ((s_node, coords[0]), (e_node, coords[-1])):
                if nid not in nodes_raw:
                    nodes_raw[nid] = {
                        "node_id": nid,
                        "easting": float(pt[0]),
                        "northing": float(pt[1]),
                        "category": "junction",
                        "is_sea_outlet": False,
                    }
                msc_nodes[nid] = (float(pt[0]), float(pt[1]))

            idx = _add_synthetic_link(
                nodes_raw,
                links_raw,
                out_links,
                in_links,
                adj_rev,
                link_id=f"os_msc:{lid}",
                s_node=s_node,
                e_node=e_node,
                watercourse_name=str(w_name).strip() if w_name else "Manchester Ship Canal",
                form="canal",
                coords=coords,
            )
            msc_out[s_node].append(idx)
            msc_in[e_node].append(idx)
            added += 1
    finally:
        os_conn.close()

    if not msc_nodes:
        return added

    # 3. Bridge lock breaks along the MSC (e.g. Eastham Locks 184m source<->source gap) east-to-west
    msc_terms = [n for n in msc_nodes if not msc_out.get(n)]
    msc_srcs = [n for n in msc_nodes if not msc_in.get(n)]
    for t in msc_terms:
        te, tn = msc_nodes[t]
        best_s = None
        for s in msc_srcs:
            if s == t:
                continue
            se, sn = msc_nodes[s]
            if se > te + 50.0:  # must flow westward
                continue
            d = hypot(se - te, sn - tn)
            if d <= 350.0 and (best_s is None or d < best_s[0]):
                best_s = (d, s)
        if best_s is not None:
            _add_synthetic_link(
                nodes_raw,
                links_raw,
                out_links,
                in_links,
                adj_rev,
                link_id=f"orn_hyb:msc_lock_{len(links_raw)}",
                s_node=t,
                e_node=best_s[1],
                watercourse_name="Manchester Ship Canal",
                form="canal",
            )
            msc_out[t].append(len(links_raw) - 1)
            msc_in[best_s[1]].append(len(links_raw) - 1)
            added += 1

    # 4. Connect westernmost MSC terminal (Eastham Locks) to nearest ORN tidalRiver node
    tidal_orn = [
        (nd["easting"], nd["northing"], nid)
        for nid, nd in nodes_raw.items()
        if nid.startswith("orn_n:")
        and any(
            "tidal" in (links_raw[i].get("form") or "").lower()
            for i in (in_links.get(nid, []) + out_links.get(nid, []))
        )
        and nd["easting"] <= 345000.0
        and nd["northing"] >= 375000.0
    ]
    if tidal_orn:
        for t in [n for n in msc_nodes if not msc_out.get(n)]:
            te, tn = msc_nodes[t]
            best_t = None
            for oe, on, o_nid in tidal_orn:
                d = hypot(oe - te, on - tn)
                if d <= 250.0 and (best_t is None or d < best_t[0]):
                    best_t = (d, o_nid)
            if best_t is not None:
                c_idx = _add_synthetic_link(
                    nodes_raw,
                    links_raw,
                    out_links,
                    in_links,
                    adj_rev,
                    link_id=f"orn_hyb:msc_estuary_{len(links_raw)}",
                    s_node=t,
                    e_node=best_t[1],
                    watercourse_name="Manchester Ship Canal",
                    form="canal",
                )
                msc_out[t].append(c_idx)
                added += 1

    # 5. Stitch remaining inland ORN terminals (e.g. Bollin, Weaver) within 400m onto nearest MSC node
    msc_list = list(msc_nodes.items())
    for t in corridor_terms:
        if t in stitched_terms:
            continue
        nd = nodes_raw[t]
        best_n = None
        for m_nid, (me, mn) in msc_list:
            d = hypot(me - nd["easting"], mn - nd["northing"])
            if d <= 400.0 and (best_n is None or d < best_n[0]):
                best_n = (d, m_nid)
        if best_n is not None:
            inc = in_links.get(t, [])
            rname = links_raw[inc[0]].get("watercourse_name") if inc else None
            _add_synthetic_link(
                nodes_raw,
                links_raw,
                out_links,
                in_links,
                adj_rev,
                link_id=f"orn_hyb:msc_trib_{len(links_raw)}",
                s_node=t,
                e_node=best_n[1],
                watercourse_name=rname,
                form="inlandRiver",
            )
            added += 1

    return added


def ingest_orn_v2(
    store: LakehouseStore,
    gpkg_path: Path,
    os_gpkg_path: Path | None = None,
    simplify_tol_m: float = 40.0,
) -> RiverIngestStats:
    """Ingest OpenRiversNetwork v2 (ORN) + optional OS Open Rivers Mersey/MSC hybrid into DuckDB."""
    gconn = sqlite3.connect(f"file:{gpkg_path}?mode=ro", uri=True)
    try:
        orn_tbl = _find_table(gconn, "ORN", "orn")
        cols = {r[1] for r in gconn.execute(f"PRAGMA table_info('{orn_tbl}')").fetchall()}

        c_id = _pick_col(cols, "OBJECTID", "objectid", "fid", "id")
        c_fn = _pick_col(cols, "Fnode", "fnode", "start_node")
        c_tn = _pick_col(cols, "Tnode", "tnode", "end_node")
        c_name = _pick_col(cols, "name1", "watercourse_name")
        c_form = _pick_col(cols, "form")
        c_flow = _pick_col(cols, "flow", "flow_direction")
        c_geom = _pick_col(cols, "Shape", "geom", "geometry")
        if not all((c_id, c_fn, c_tn, c_geom)):
            raise RuntimeError(f"Missing required columns on {orn_tbl}: {sorted(cols)}")

        sel_cols = [c_id, c_fn, c_tn, c_geom]
        opt_idx: dict[str, int] = {}
        for key, col in (("name", c_name), ("form", c_form), ("flow", c_flow)):
            if col:
                opt_idx[key] = len(sel_cols)
                sel_cols.append(col)

        nodes_raw: dict[str, dict[str, Any]] = {}
        links_raw: list[dict[str, Any]] = []
        adj_rev: dict[str, list[tuple[int, str, float]]] = defaultdict(list)
        out_links: dict[str, list[int]] = defaultdict(list)
        in_links: dict[str, list[int]] = defaultdict(list)

        for row in gconn.execute(f"SELECT {', '.join(sel_cols)} FROM '{orn_tbl}'"):
            oid = str(row[0])
            fn_raw = row[1]
            tn_raw = row[2]
            if fn_raw is None or tn_raw is None:
                continue
            s_node = f"orn_n:{fn_raw}"
            e_node = f"orn_n:{tn_raw}"
            if s_node == e_node:
                continue

            parsed = parse_gpkg_wkb(row[3])
            if not parsed or parsed[0] != "LineString" or len(parsed[1]) < 2:
                continue
            coords: list[tuple[float, float]] = parsed[1]

            flow_dir = (
                str(row[opt_idx["flow"]]).strip().lower()
                if "flow" in opt_idx and row[opt_idx["flow"]] is not None
                else "in direction"
            )
            if "opposite" in flow_dir:
                s_node, e_node = e_node, s_node
                coords = list(reversed(coords))

            w_name = (
                str(row[opt_idx["name"]]).strip()
                if "name" in opt_idx and row[opt_idx["name"]] is not None
                else None
            )
            if not w_name:
                w_name = None

            form_raw = (
                str(row[opt_idx["form"]]).strip()
                if "form" in opt_idx and row[opt_idx["form"]] is not None
                else "inlandRiver"
            )
            form = "canal" if form_raw.lower() == "canal" else (form_raw or "inlandRiver")

            length_m = sum(
                hypot(coords[i + 1][0] - coords[i][0], coords[i + 1][1] - coords[i][1])
                for i in range(len(coords) - 1)
            )
            length_m = max(1.0, float(length_m))

            for nid, pt in ((s_node, coords[0]), (e_node, coords[-1])):
                if nid not in nodes_raw:
                    nodes_raw[nid] = {
                        "node_id": nid,
                        "easting": float(pt[0]),
                        "northing": float(pt[1]),
                        "category": None,
                        "is_sea_outlet": False,
                    }

            is_canal = form == "canal"
            routing_cost = length_m * (2.0 if is_canal else 1.0)
            idx = len(links_raw)
            links_raw.append(
                {
                    "link_id": f"orn:{oid}",
                    "start_node": s_node,
                    "end_node": e_node,
                    "watercourse_name": w_name,
                    "form": form,
                    "length_m": round(length_m, 2),
                    "is_canal": is_canal,
                    "coords": coords,
                }
            )
            out_links[s_node].append(idx)
            in_links[e_node].append(idx)
            adj_rev[e_node].append((idx, s_node, routing_cost))
    finally:
        gconn.close()

    hybrid_added = 0
    if os_gpkg_path is not None and os_gpkg_path.exists():
        hybrid_added = _stitch_mersey_ship_canal_corridor(
            nodes_raw, links_raw, out_links, in_links, adj_rev, os_gpkg_path
        )

    # Classify true sea outlets vs deep-inland karst sinks
    term_nodes = [
        nid for nid in nodes_raw if not out_links.get(nid) and bool(in_links.get(nid))
    ]
    inland_sinks = 0
    if len(links_raw) < 100:
        for nid in term_nodes:
            nodes_raw[nid]["category"] = "outlet"
            nodes_raw[nid]["is_sea_outlet"] = True
    else:
        mid_pts = np.array(
            [
                [
                    (nodes_raw[lk["start_node"]]["easting"] + nodes_raw[lk["end_node"]]["easting"])
                    * 0.5,
                    (
                        nodes_raw[lk["start_node"]]["northing"]
                        + nodes_raw[lk["end_node"]]["northing"]
                    )
                    * 0.5,
                ]
                for lk in links_raw
            ],
            dtype=float,
        )
        mid_tree = cKDTree(mid_pts)
        tidal_pts = [
            mid_pts[i]
            for i, lk in enumerate(links_raw)
            if "tidal" in (lk.get("form") or "").lower()
        ]
        tidal_tree = cKDTree(np.array(tidal_pts, dtype=float)) if tidal_pts else None

        for nid in term_nodes:
            inc = in_links[nid]
            has_tidal = any("tidal" in (links_raw[i].get("form") or "").lower() for i in inc)
            if has_tidal:
                nodes_raw[nid]["category"] = "outlet"
                nodes_raw[nid]["is_sea_outlet"] = True
                continue

            ex = nodes_raw[nid]["easting"]
            ny = nodes_raw[nid]["northing"]
            d_tidal = float(tidal_tree.query([ex, ny])[0]) if tidal_tree is not None else 0.0
            is_deep_inland = False
            if d_tidal > 10_000.0:
                sectors: set[int] = set()
                for i in mid_tree.query_ball_point([ex, ny], r=10_000.0):
                    dx = mid_pts[i, 0] - ex
                    dy = mid_pts[i, 1] - ny
                    if dx * dx + dy * dy < 1000.0 * 1000.0:
                        continue
                    sec = int((np.arctan2(dy, dx) + np.pi) / (np.pi / 6.0)) % 12
                    sectors.add(sec)
                    if len(sectors) == 12:
                        is_deep_inland = True
                        break

            if is_deep_inland:
                nodes_raw[nid]["category"] = "inland_sink"
                nodes_raw[nid]["is_sea_outlet"] = False
                inland_sinks += 1
            else:
                nodes_raw[nid]["category"] = "outlet"
                nodes_raw[nid]["is_sea_outlet"] = True

    return _finalize_river_dag_and_persist(
        store=store,
        nodes_raw=nodes_raw,
        links_raw=links_raw,
        out_links=out_links,
        in_links=in_links,
        adj_rev=adj_rev,
        simplify_tol_m=simplify_tol_m,
        source="orn_v2_hybrid" if hybrid_added > 0 else "orn_v2",
        hybrid_links_added=hybrid_added,
        inland_sinks=inland_sinks,
        canal_penalty=2.0,
    )


def _name_tokens(text: str | None) -> set[str]:
    if not text:
        return set()
    cleaned = re.sub(r"[^a-z0-9\s]", " ", text.lower())
    return {tok for tok in cleaned.split() if len(tok) >= 3 and tok not in _STOPWORDS}


def snap_assets_to_rivers(
    store: LakehouseStore,
    max_name_snap_m: float = 750.0,
    max_prox_snap_m: float = 450.0,
) -> SnapStats:
    """Snap hydro_routing_eligible live assets onto OS Open Rivers links in EPSG:27700."""
    # Backfill missing OSGB36 coordinates from WGS84 lat/lon
    missing_osgb = store.query_df(
        """
        SELECT asset_uid, lat, lon
        FROM assets
        WHERE asset_uid NOT LIKE 'southern_water_legacy:%'
          AND lat IS NOT NULL AND lon IS NOT NULL
          AND (osgb_easting IS NULL OR osgb_northing IS NULL)
        """
    ).to_dicts()
    if missing_osgb:
        osgb_updates = []
        for r in missing_osgb:
            e, n = wgs84_to_osgb(r["lat"], r["lon"])
            if e is not None and n is not None:
                osgb_updates.append((e, n, r["asset_uid"]))
        if osgb_updates:
            store.conn.executemany(
                "UPDATE assets SET osgb_easting = ?, osgb_northing = ? WHERE asset_uid = ?",
                osgb_updates,
            )

    links_df = store.query_df(
        """
        SELECT
            l.link_id,
            l.start_node,
            l.end_node,
            l.watercourse_name,
            l.form,
            l.length_m,
            l.dist_to_sea_m,
            l.outlet_node_id,
            l.basin_id,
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
        return SnapStats(0, 0, 0, 0, 0)

    links = links_df.to_dicts()
    link_is_canal = ["canal" in (lk.get("form") or "").lower() for lk in links]
    sample_pts: list[tuple[float, float]] = []
    sample_meta: list[tuple[int, float]] = []  # (link_idx, remaining_dist_to_end_m)

    for idx, lk in enumerate(links):
        se, sn = float(lk["se"]), float(lk["sn"])
        ee, en = float(lk["ee"]), float(lk["en"])
        length = float(lk["length_m"])
        n_samples = max(3, min(15, int(length // 150) + 2))
        for k in range(n_samples):
            frac = k / (n_samples - 1)
            px = se + frac * (ee - se)
            py = sn + frac * (en - sn)
            sample_pts.append((px, py))
            sample_meta.append((idx, (1.0 - frac) * length))

    tree = cKDTree(np.array(sample_pts, dtype=float))
    link_tokens = [_name_tokens(lk["watercourse_name"]) for lk in links]

    assets_df = store.query_df(
        """
        SELECT
            asset_uid,
            osgb_easting,
            osgb_northing,
            receiving_water,
            wfd_waterbody_name,
            hydro_receptor_class,
            hydro_routing_eligible
        FROM assets
        WHERE asset_uid NOT LIKE 'southern_water_legacy:%'
          AND hydro_routing_eligible = TRUE
          AND osgb_easting IS NOT NULL
          AND osgb_northing IS NOT NULL
        """
    ).to_dicts()

    snaps: list[dict[str, Any]] = []
    unknown_to_river: list[str] = []
    high_cnt = 0
    med_cnt = 0

    for a in assets_df:
        ae, an = float(a["osgb_easting"]), float(a["osgb_northing"])
        if not is_valid_osgb(ae, an):
            continue
        cand_indices = tree.query_ball_point([ae, an], r=max_name_snap_m)
        if not cand_indices:
            continue

        a_tokens = _name_tokens(a.get("receiving_water")) | _name_tokens(
            a.get("wfd_waterbody_name")
        )

        best_named_river: tuple[float, int, float] | None = None
        best_any_river: tuple[float, int, float] | None = None
        best_named_canal: tuple[float, int, float] | None = None
        best_any_canal: tuple[float, int, float] | None = None

        for s_idx in cand_indices:
            l_idx, rem_m = sample_meta[s_idx]
            sx, sy = sample_pts[s_idx]
            dist = hypot(ae - sx, an - sy)
            is_c = link_is_canal[l_idx]
            name_hit = bool(a_tokens and (a_tokens & link_tokens[l_idx]))
            if is_c:
                if best_any_canal is None or dist < best_any_canal[0]:
                    best_any_canal = (dist, l_idx, rem_m)
                if name_hit and (best_named_canal is None or dist < best_named_canal[0]):
                    best_named_canal = (dist, l_idx, rem_m)
            else:
                if best_any_river is None or dist < best_any_river[0]:
                    best_any_river = (dist, l_idx, rem_m)
                if name_hit and (best_named_river is None or dist < best_named_river[0]):
                    best_named_river = (dist, l_idx, rem_m)

        chosen: tuple[float, int, float] | None = None
        name_matched = False
        conf = "medium"
        if best_named_river is not None:
            chosen = best_named_river
            name_matched = True
            conf = "high"
            high_cnt += 1
        elif best_any_river is not None and best_any_river[0] <= max_prox_snap_m:
            chosen = best_any_river
            conf = "medium"
            med_cnt += 1
        elif best_named_canal is not None:
            chosen = best_named_canal
            name_matched = True
            conf = "high"
            high_cnt += 1
        elif best_any_canal is not None and best_any_canal[0] <= max_prox_snap_m:
            chosen = best_any_canal
            conf = "medium"
            med_cnt += 1
        else:
            continue

        dist_m, l_idx, rem_m = chosen
        lk = links[l_idx]
        chainage_from_start = max(0.0, float(lk["length_m"]) - rem_m)
        # dist_to_sea_m on link is from start_node to sea; subtract chainage_from_start
        dist_to_sea_km = max(0.0, (float(lk["dist_to_sea_m"]) - chainage_from_start) / 1000.0)
        snaps.append(
            {
                "asset_uid": a["asset_uid"],
                "link_id": lk["link_id"],
                "snap_distance_m": round(dist_m, 1),
                "chainage_m": round(chainage_from_start, 1),
                "name_matched": name_matched,
                "snap_confidence": conf,
                "dist_to_sea_km": round(dist_to_sea_km, 3),
                "travel_to_sea_h": None,
                "outlet_node_id": lk["outlet_node_id"],
                "basin_id": lk["basin_id"],
                "river_name": lk["watercourse_name"],
                "downstream_bw_sf_name": None,
                "downstream_bw_sf_km": None,
            }
        )
        if a["hydro_receptor_class"] == "unknown" and lk["form"] == "inlandRiver":
            unknown_to_river.append(a["asset_uid"])

    store.conn.execute("DELETE FROM asset_river_snap;")
    if snaps:
        s_tbl = pa.Table.from_pylist(snaps)
        store.conn.register("_tmp_snaps", s_tbl)
        store.conn.execute(
            """
            INSERT INTO asset_river_snap (
                asset_uid, link_id, snap_distance_m, chainage_m, name_matched,
                snap_confidence, dist_to_sea_km, travel_to_sea_h, outlet_node_id,
                basin_id, river_name, downstream_bw_sf_name, downstream_bw_sf_km
            )
            SELECT
                asset_uid, link_id, snap_distance_m, chainage_m, name_matched,
                snap_confidence, dist_to_sea_km, travel_to_sea_h, outlet_node_id,
                basin_id, river_name, downstream_bw_sf_name, downstream_bw_sf_km
            FROM _tmp_snaps
            """
        )
        store.conn.unregister("_tmp_snaps")

    if unknown_to_river:
        store.conn.executemany(
            "UPDATE assets SET hydro_receptor_class = 'river', water_type = 'inland_river' WHERE asset_uid = ?",
            [(uid,) for uid in unknown_to_river],
        )

    link_rivers_to_protected_waters(store, max_mouth_km=10.0)

    return SnapStats(
        eligible_assets=len(assets_df),
        snapped_total=len(snaps),
        snapped_high_conf=high_cnt,
        snapped_medium_conf=med_cnt,
        unsnapped=len(assets_df) - len(snaps),
    )


def link_rivers_to_protected_waters(
    store: LakehouseStore,
    max_mouth_km: float = 10.0,
) -> dict[str, int]:
    """Name the designated bathing or shellfish water that each reach leads to.

    1. The water named by the first overflow downstream that is recorded against one.
       Anything passing that overflow goes the same way. The distance is 0.0.
    2. Otherwise the water nearest to the river mouth within ``max_mouth_km``: a straight
       line from the mouth to the nearest overflow recorded against it.
    3. Otherwise nothing.

    A river basin can hold rivers that never meet above the water in question. The Trent
    and the Nidd both drain to the Humber, so sharing a basin is not evidence of a link.
    """
    recorded = store.query_df(
        """
        SELECT
            a.asset_uid,
            a.bathing_water_name,
            a.shellfish_water_name,
            a.osgb_easting AS e,
            a.osgb_northing AS n,
            s.link_id,
            s.chainage_m
        FROM assets a
        LEFT JOIN asset_river_snap s ON a.asset_uid = s.asset_uid
        WHERE a.asset_uid NOT LIKE 'southern_water_legacy:%'
          AND (a.bathing_water_name IS NOT NULL OR a.shellfish_water_name IS NOT NULL)
        """
    ).to_dicts()

    # Names as on the official lists, when copies are held. A water on neither is not designated.
    official = OfficialWaters.held(store.root_dir / "cache")
    for r in recorded:
        listed = [n for n in official.split(r["bathing_water_name"]) if not official.is_unlisted(n)]
        r["receptor_name"] = "; ".join(listed) or r["shellfish_water_name"]
    recorded = [r for r in recorded if r["receptor_name"]]

    # Recorded overflows on each reach, in order down the river.
    on_link: dict[str, list[tuple[float, str]]] = defaultdict(list)
    for r in recorded:
        if r["link_id"] is not None:
            on_link[r["link_id"]].append((float(r["chainage_m"]), str(r["receptor_name"])))
    for hits in on_link.values():
        hits.sort()

    link_rows = store.conn.execute(
        "SELECT link_id, next_link_id, COALESCE(outlet_node_id, basin_id) FROM river_links"
    ).fetchall()
    next_link = {lid: nxt for lid, nxt, _ in link_rows}
    outlet_of = {lid: outlet for lid, _, outlet in link_rows}

    # First recorded water met when walking downstream from the top of each reach.
    first_met: dict[str, str | None] = {}
    for start in next_link:
        walked: list[str] = []
        cur: str | None = start
        found: str | None = None
        while cur is not None and cur in next_link:
            if cur in first_met:
                found = first_met[cur]
                break
            if cur in on_link:
                found = first_met[cur] = on_link[cur][0][1]
                break
            first_met[cur] = None  # also ends the walk if the network ever loops
            walked.append(cur)
            cur = next_link[cur]
        for lid in walked:
            first_met[lid] = found

    # The water nearest to each river mouth.
    near_mouth: dict[str, tuple[str, float]] = {}
    placed = [r for r in recorded if r["e"] is not None and r["n"] is not None]
    outlets = store.query_df(
        "SELECT node_id, easting, northing FROM river_nodes WHERE is_sea_outlet = TRUE"
    ).to_dicts()
    if placed and outlets:
        tree = cKDTree(np.array([[r["e"], r["n"]] for r in placed], dtype=float))
        for o in outlets:
            d_m, idx = tree.query([float(o["easting"]), float(o["northing"])])
            if np.isfinite(d_m) and float(d_m) <= max_mouth_km * 1000.0:
                near_mouth[str(o["node_id"])] = (
                    str(placed[int(idx)]["receptor_name"]),
                    round(float(d_m) / 1000.0, 2),
                )

    def leads_to(link_id: str | None, outlet: str | None) -> tuple[str | None, float | None]:
        met = first_met.get(link_id) if link_id is not None else None
        if met is not None:
            return met, 0.0
        return near_mouth.get(outlet, (None, None)) if outlet is not None else (None, None)

    def write(table: str, key: str, name_col: str, km_col: str, rows: list[tuple[Any, ...]]) -> None:
        if not rows:
            return
        ids, names, kms = zip(*rows, strict=True)
        tmp = pa.table(
            {
                "id": pa.array(ids, pa.string()),
                "name": pa.array(names, pa.string()),
                "km": pa.array(kms, pa.float64()),
            }
        )
        store.conn.register("_tmp_leads_to", tmp)
        store.conn.execute(
            f"UPDATE {table} AS t SET {name_col} = w.name, {km_col} = w.km "  # noqa: S608
            f"FROM _tmp_leads_to AS w WHERE t.{key} = w.id"
        )
        store.conn.unregister("_tmp_leads_to")

    write(
        "river_links",
        "link_id",
        "mouth_bw_sf_name",
        "mouth_bw_sf_km",
        [(lid, *leads_to(lid, outlet_of[lid])) for lid in next_link],
    )

    asset_rows: list[tuple[Any, ...]] = []
    for uid, lid, chainage in store.conn.execute(
        "SELECT asset_uid, link_id, chainage_m FROM asset_river_snap"
    ).fetchall():
        # On a reach with recorded overflows, only those at or below this one count.
        below = next((name for c, name in on_link.get(lid, []) if c >= float(chainage)), None)
        if below is not None:
            asset_rows.append((uid, below, 0.0))
        elif lid in on_link:
            asset_rows.append((uid, *leads_to(next_link.get(lid), outlet_of.get(lid))))
        else:
            asset_rows.append((uid, *leads_to(lid, outlet_of.get(lid))))
    write(
        "asset_river_snap",
        "asset_uid",
        "downstream_bw_sf_name",
        "downstream_bw_sf_km",
        asset_rows,
    )

    store.conn.execute(
        """
        UPDATE asset_river_snap AS s
        SET travel_to_sea_h = CASE
            WHEN l.travel_to_sea_h IS NULL THEN NULL
            ELSE ROUND(GREATEST(0.0, l.travel_to_sea_h * (1.0 - LEAST(1.0, s.chainage_m / GREATEST(1.0, l.length_m)) * (l.length_m / GREATEST(1.0, l.dist_to_sea_m)))), 2)
        END
        FROM river_links AS l
        WHERE s.link_id = l.link_id
        """
    )

    linked_assets = int(
        store.conn.sql(
            "SELECT COUNT(*) FROM asset_river_snap WHERE downstream_bw_sf_name IS NOT NULL"
        ).limit(1).fetchall()[0][0]
    )
    return {
        "receptors": len({r["receptor_name"] for r in recorded}),
        "linked_basins": len(
            {outlet_of[lid] for lid in next_link if leads_to(lid, outlet_of[lid])[0] is not None}
        ),
        "linked_assets": linked_assets,
    }
