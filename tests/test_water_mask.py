"""Tests for the shoreline mask build."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from csodata.analytics import water_mask as wm
from csodata.geo import osgb_to_wgs84


def test_packaged_mask_has_every_checked_island() -> None:
    loaded = wm.load_mask(wm.PACKAGED_MASK_PATH)
    assert loaded is not None
    assert wm.missing_land(loaded[0], loaded[1]) == []


def test_missing_land_names_the_gap() -> None:
    grid = np.ones((13001, 7001), dtype=bool)
    grid[3600:3960, 2260:2660] = False
    assert "Anglesey" in wm.missing_land(grid, 100.0)
    assert "Isle of Wight" not in wm.missing_land(grid, 100.0)


def test_islands_are_joined_from_coastline_ways_and_open_lines_ignored(tmp_path: Path) -> None:
    def way(nodes: list[int], pts: list[tuple[float, float]]) -> dict[str, object]:
        geom = []
        for e, n in pts:
            lat, lon = osgb_to_wgs84(e, n)
            geom.append({"lat": lat, "lon": lon})
        return {"type": "way", "nodes": nodes, "geometry": geom}

    sw, se, ne, nw = (10_000, 10_000), (14_000, 10_000), (14_000, 13_000), (10_000, 13_000)
    sw, se, ne, nw = ((e + 300_000, n + 200_000) for e, n in (sw, se, ne, nw))
    path = tmp_path / "coast.json"
    path.write_text(
        json.dumps(
            {
                "elements": [
                    way([3, 4, 1], [ne, nw, sw]),
                    way([1, 2, 3], [sw, se, ne]),
                    way([7, 8], [(330_000, 200_000), (340_000, 230_000)]),
                ]
            }
        )
    )
    rings = wm.coastline_rings(path)
    assert len(rings) == 1
    grid = np.zeros((2400, 3400), dtype=bool)
    coast = np.zeros_like(grid)
    wm.add_islands(grid, coast, rings, 100.0)
    assert abs(int(grid.sum()) - 1200) <= 80  # 4 km by 3 km
    assert grid[2115, 3120] and coast[2098:2102, 3120].any()
    assert not coast[2115, 3120]
