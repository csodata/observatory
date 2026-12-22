"""Tests for river mouth positions and for trimming the network to them."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from pyproj import Transformer

from csodata.analytics import river_mouths as rm
from csodata.analytics.coastal_plume import build_gb_land_mask
from csodata.storage import LakehouseStore

CELL = 100.0
E0, N0 = 400_000.0, 200_000.0
EXE_NARROWS = (299_973.0, 80_224.0)


def _rect(grid: np.ndarray, e0: float, e1: float, n0: float, n1: float, value: bool) -> None:
    grid[int((N0 + n0) / CELL) : int((N0 + n1) / CELL), int((E0 + e0) / CELL) : int((E0 + e1) / CELL)] = value


def _seed(store: LakehouseStore, links: list[tuple[str, str | None, str, list[tuple[float, float]]]]) -> None:
    """Links as (id, next id, form, points downstream), in metres from (E0, N0)."""
    to_wgs = Transformer.from_crs("EPSG:27700", "EPSG:4326", always_xy=True)
    length = {i: float(np.hypot(*np.diff(np.array(p), axis=0).T).sum()) for i, _, _, p in links}
    nxt = {i: n for i, n, _, _ in links}

    def to_sea(i: str | None) -> float:
        return 0.0 if i is None else length[i] + to_sea(nxt[i])

    def upstream(i: str) -> float:
        return length[i] + sum(upstream(k) for k, n in nxt.items() if n == i)

    for i, n, form, pts in links:
        geom = [
            [round(v, 7) for v in to_wgs.transform(E0 + x, N0 + y)] for x, y in pts
        ]
        end = "sea" if n is None else f"end_{i}"
        for node, (x, y) in ((f"start_{i}", pts[0]), (end, pts[-1])):
            store.conn.execute(
                "INSERT OR IGNORE INTO river_nodes VALUES (?, ?, ?, 51.7, -2.0, NULL, ?)",
                [node, E0 + x, N0 + y, node == "sea"],
            )
        store.conn.execute(
            """
            INSERT INTO river_links (link_id, start_node, end_node, next_link_id, watercourse_name,
                form, length_m, upstream_length_m, dist_to_sea_m, travel_to_sea_h, outlet_node_id,
                basin_id, basin_name, geom_wgs84_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'sea', 'sea', 'River Test', ?)
            """,
            [i, f"start_{i}", end, n, i, form, length[i], upstream(i), to_sea(i), to_sea(i) / 1000.0,
             json.dumps(geom)],
        )


def _land() -> np.ndarray:
    grid = np.zeros((2500, 4600), dtype=bool)
    _rect(grid, -10_000, 10_000, 0, 20_000, True)  # coast along n = 0, sea to the south
    return grid


def _spit_grid() -> np.ndarray:
    grid = _land()
    _rect(grid, -700, 700, 0, 6_000, False)  # estuary 1.4 km wide
    _rect(grid, -700, -200, 0, 300, True)  # spits leave a 400 m gap
    _rect(grid, 200, 700, 0, 300, True)
    return grid


def test_line_drawn_past_a_spit_is_cut_at_the_gap(tmp_path: Path) -> None:
    grids = rm.build_shore_grids(_spit_grid(), CELL)
    with LakehouseStore(tmp_path) as store:
        _seed(
            store,
            [
                ("upper", "lower", "inlandRiver", [(0, 9_000), (0, 6_000)]),
                ("lower", None, "tidalRiver", [(0, 6_000), (0, -2_500)]),
            ],
        )
        (m,) = rm.find_river_mouths(store, grids)
    assert N0 <= m.northing <= N0 + 300.0  # in the gap itself
    assert m.moved_m == pytest.approx(2_650.0, abs=150.0)
    assert m.tidal_limit_northing == pytest.approx(N0 + 6_000, abs=5.0)


def test_wide_funnel_uses_the_official_boundary_or_stays(tmp_path: Path) -> None:
    grid = _land()
    for k in range(80):  # 8 km funnel, 6 km wide at the coast, closing inland
        half = 3_000 - 35 * k
        _rect(grid, -half, half, 100 * k, 100 * (k + 1), False)
    official = np.zeros_like(grid)
    _rect(official, -3_000, 3_000, 0, 8_000, True)
    grids = rm.build_shore_grids(grid, CELL)
    with LakehouseStore(tmp_path) as store:
        _seed(store, [("r", None, "tidalRiver", [(0, 12_000), (0, -2_000)])])
        assert rm.find_river_mouths(store, grids) == []
        (m,) = rm.find_river_mouths(store, grids, official)
    assert m.method == "official"
    assert m.northing == pytest.approx(N0, abs=100.0)


def test_one_sandbank_cell_is_not_the_shore(tmp_path: Path) -> None:
    grid = _spit_grid()
    _rect(grid, -100, 100, -1_600, -1_500, True)
    grids = rm.build_shore_grids(grid, CELL)
    with LakehouseStore(tmp_path) as store:
        _seed(store, [("r", None, "tidalRiver", [(0, 6_000), (0, -2_500)])])
        (m,) = rm.find_river_mouths(store, grids)
    assert abs(m.northing - N0) < 600.0


def test_network_is_skipped_where_the_mask_lacks_its_land(tmp_path: Path) -> None:
    grids = rm.build_shore_grids(_spit_grid(), CELL)
    with LakehouseStore(tmp_path) as store:
        _seed(
            store,
            [
                ("lost", "main", "inlandRiver", [(4_000, -6_000), (0, -2_000)]),
                ("top", "main", "tidalRiver", [(0, 6_000), (0, -2_000)]),
                ("main", None, "tidalRiver", [(0, -2_000), (0, -2_500)]),
            ],
        )
        assert rm.find_river_mouths(store, grids) == []


def test_apply_trims_links_distances_and_side_streams(tmp_path: Path) -> None:
    grids = rm.build_shore_grids(_spit_grid(), CELL)
    with LakehouseStore(tmp_path) as store:
        _seed(
            store,
            [
                ("upper", "main", "inlandRiver", [(0, 12_000), (0, 6_000)]),
                ("main", "tail", "tidalRiver", [(0, 6_000), (0, -1_000)]),
                ("side", "tail", "inlandRiver", [(2_000, 3_000), (2_000, 0), (0, -1_000)]),
                ("tail", None, "tidalRiver", [(0, -1_000), (0, -2_500)]),
            ],
        )
        mouths = rm.find_river_mouths(store, grids)
        assert {m.link_id: m.main_stem for m in mouths} == {"main": True, "side": False}
        stats = rm.apply_river_mouths(store, mouths)
        assert (stats["applied"], stats["unmatched"], stats["links_removed"]) == (2, 0, 1)
        rows = {
            r["link_id"]: r for r in store.query_df("SELECT * FROM river_links").to_dicts()
        }
        nodes = {r["node_id"]: r for r in store.query_df("SELECT * FROM river_nodes").to_dicts()}

    main = next(m for m in mouths if m.main_stem)
    assert rows["tail"]["dist_to_sea_m"] is None
    assert rows["main"]["next_link_id"] is None
    assert rows["main"]["outlet_node_id"] == "mouth:main"
    assert rows["main"]["basin_id"] == "sea"  # the main stem keeps its basin
    assert rows["side"]["basin_id"] == "mouth:side"
    # Everything upstream is nearer the sea by the length cut off, in distance and time.
    assert rows["upper"]["dist_to_sea_m"] == pytest.approx(14_500.0 - main.moved_m, abs=2.0)
    assert rows["upper"]["travel_to_sea_h"] == pytest.approx((14_500.0 - main.moved_m) / 1000, abs=0.02)
    assert rows["main"]["length_m"] == pytest.approx(rows["main"]["dist_to_sea_m"], abs=2.0)
    assert nodes["mouth:main"]["is_sea_outlet"]
    end = json.loads(rows["main"]["geom_wgs84_json"])[-1]
    assert end == [round(nodes["mouth:main"]["lon"], 4), round(nodes["mouth:main"]["lat"], 4)]


def test_mouths_that_no_longer_match_the_network_are_ignored(tmp_path: Path) -> None:
    with LakehouseStore(tmp_path) as store:
        _seed(store, [("r", None, "tidalRiver", [(0, 6_000), (0, -2_500)])])
        gone = rm.RiverMouth("sea", "other", 0.5, E0, N0, "narrows", 2_000.0, True)
        moved = rm.RiverMouth("sea", "r", 0.5, E0 + 900, N0, "narrows", 2_000.0, True)
        for m in (gone, moved):
            assert rm.apply_river_mouths(store, [m])["unmatched"] == 1
        row = store.conn.execute("SELECT dist_to_sea_m FROM river_links").fetchone()
    assert row == (8_500.0,)


def _packaged(name: str) -> rm.RiverMouth | None:
    found = [m for m in rm.load_mouths() if m.main_stem and m.river_name == name]
    return max(found, key=lambda m: m.upstream_km, default=None)


def test_packaged_exe_mouth_is_at_the_narrows_and_releases_there(tmp_path: Path) -> None:
    exe = _packaged("River Exe")
    assert exe is not None
    assert np.hypot(exe.easting - EXE_NARROWS[0], exe.northing - EXE_NARROWS[1]) < 300.0
    # Landward of outfall SBB00736 (easting 301110), which the supplied line ran past.
    assert exe.easting < 301_110.0
    with LakehouseStore(tmp_path) as store:
        mask = build_gb_land_mask(store)
    assert exe.release_easting is not None and exe.release_northing is not None
    assert exe.release_easting > exe.easting
    e, n = mask.find_water_release(
        exe.release_easting,
        exe.release_northing,
        *mask.outward_normal(exe.release_easting, exe.release_northing),
    )
    assert np.hypot(e - exe.easting, n - exe.northing) < 500.0


@pytest.mark.parametrize(
    ("link_id", "e", "n"),
    [("Portsmouth", 462_820.0, 99_340.0), ("Langstone", 468_700.0, 99_520.0), ("Poole", 403_410.0, 87_230.0)],
)
def test_wide_harbours_end_at_their_entrance(link_id: str, e: float, n: float) -> None:
    near = [m for m in rm.load_mouths() if np.hypot(m.easting - e, m.northing - n) < 200.0]
    assert [m.method for m in near] == ["entrance"], link_id
    assert near[0].release_northing < near[0].northing  # released to the south, at sea


def test_inlet_that_already_ends_in_its_channel_moves_only_to_the_entrance(tmp_path: Path) -> None:
    grid = _land()
    _rect(grid, -1_500, 1_500, 800, 6_000, False)  # a harbour the 1 km circle fits inside
    _rect(grid, -150, 150, 200, 800, False)
    _rect(grid, -400, 400, 0, 200, False)
    grids = rm.build_shore_grids(grid, CELL)
    with LakehouseStore(tmp_path) as store:
        _seed(store, [("r", None, "tidalRiver", [(0, 5_000), (0, 150)])])
        (m,) = rm.find_river_mouths(store, grids)
        rm.apply_river_mouths(store, [m])
        row = store.conn.execute("SELECT method, release_northing FROM river_mouths").fetchone()
    assert m.method == "entrance"
    assert N0 + 200 <= m.northing <= N0 + 800
    assert row == ("entrance", pytest.approx(N0 + 150, abs=1.0))


@pytest.mark.parametrize("name", ["River Dart", "Afon Conwy", "River Tamar", "River Thames", "Afon Hafren"])
def test_rivers_that_already_end_well_stay_put(name: str) -> None:
    m = _packaged(name)
    assert m is None or m.moved_m < 600.0
