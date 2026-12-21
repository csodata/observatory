"""Tests for static unclustered live map and Open Graph card rendering."""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from csodata.export.static_map import render_static_live_maps


def test_render_static_live_maps(tmp_path: Path) -> None:
    outfalls = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [-1.09, 50.8]},
                "properties": {"s": "discharging"},
            },
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [-3.18, 51.48]},
                "properties": {"s": "recent_48h"},
            },
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [-4.25, 55.86]},
                "properties": {"s": "offline"},
            },
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [-0.12, 51.5]},
                "properties": {"s": "not_discharging"},
            },
        ],
    }
    summary = {
        "generated_at_utc": "2026-12-20T23:22:42+00:00",
        "total_monitors": 4,
        "total_discharging": 1,
        "total_recent_48h": 1,
        "total_offline": 1,
        "companies": [{"company": "southern_water"}],
    }
    (tmp_path / "uk_outfalls.geojson").write_text(json.dumps(outfalls), encoding="utf-8")
    (tmp_path / "summary_stats.json").write_text(json.dumps(summary), encoding="utf-8")

    outputs = render_static_live_maps(tmp_path)
    assert set(outputs.keys()) == {"live_map_dark_png", "live_map_light_png", "og_share_png"}

    for key, expected_size in [
        ("live_map_dark_png", (900, 1020)),
        ("live_map_light_png", (900, 1020)),
        ("og_share_png", (1200, 630)),
    ]:
        p = Path(outputs[key])
        assert p.exists()
        assert p.stat().st_size > 1024
        with Image.open(p) as im:
            assert im.size == expected_size
            assert im.format == "PNG"
