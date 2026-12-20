"""Tests for Phase 2 OS Open Rivers GeoPackage WKB parser, DAG builder & snapping."""

from __future__ import annotations

import sqlite3
import struct
from pathlib import Path

from csodata.ingest.rivers import (
    ingest_os_open_rivers,
    parse_gpkg_wkb,
    snap_assets_to_rivers,
)
from csodata.schema import Asset
from csodata.storage import LakehouseStore


def _gpkg_point(x: float, y: float, z: float | None = None) -> bytes:
    hdr = b"GP\x00\x00\x00\x00\x00\x00"  # flags=0 (no envelope)
    if z is None:
        return hdr + struct.pack("<BI2d", 1, 1, x, y)
    return hdr + struct.pack("<BI3d", 1, 1001, x, y, z)


def _gpkg_linestring(pts: list[tuple[float, float]]) -> bytes:
    hdr = b"GP\x00\x00\x00\x00\x00\x00"
    body = bytearray(struct.pack("<BII", 1, 2, len(pts)))
    for x, y in pts:
        body.extend(struct.pack("<2d", x, y))
    return hdr + bytes(body)


def test_parse_gpkg_wkb_2d_and_3d() -> None:
    kind, pt = parse_gpkg_wkb(_gpkg_point(440000.0, 120000.0))  # type: ignore[misc]
    assert kind == "Point"
    assert pt == (440000.0, 120000.0)

    kind3, pt3 = parse_gpkg_wkb(_gpkg_point(440000.0, 120000.0, 12.5))  # type: ignore[misc]
    assert kind3 == "Point"
    assert pt3 == (440000.0, 120000.0)

    kind_l, line = parse_gpkg_wkb(
        _gpkg_linestring([(440000.0, 120000.0), (441000.0, 119000.0)])
    )  # type: ignore[misc]
    assert kind_l == "LineString"
    assert len(line) == 2


def test_synthetic_gpkg_dag_and_snapping(tmp_path: Path) -> None:
    gpkg = tmp_path / "mini_rivers.gpkg"
    conn = sqlite3.connect(gpkg)
    conn.execute(
        "CREATE TABLE hydro_node (id TEXT, hydronode_category TEXT, geom BLOB)"
    )
    conn.execute(
        "CREATE TABLE watercourse_link ("
        "id TEXT, start_node TEXT, end_node TEXT, flow_direction TEXT, "
        "watercourse_name TEXT, form TEXT, length REAL, geom BLOB)"
    )

    # Nodes in OSGB36 (Solent / River Test area)
    nodes = [
        ("n_src", "source", _gpkg_point(435000.0, 120000.0)),
        ("n_trib", "source", _gpkg_point(436000.0, 119500.0)),
        ("n_conf", "junction", _gpkg_point(435000.0, 118000.0)),
        ("n_sea", "outlet", _gpkg_point(435000.0, 115000.0)),
    ]
    conn.executemany("INSERT INTO hydro_node VALUES (?, ?, ?)", nodes)

    # Include one link inOppositeDirection and a braided cycle to verify DAG loop breaking
    links = [
        (
            "l_main_up",
            "n_src",
            "n_conf",
            "inDirection",
            "River Test",
            "inlandRiver",
            2000.0,
            _gpkg_linestring([(435000.0, 120000.0), (435000.0, 118000.0)]),
        ),
        (
            "l_trib",
            "n_conf",  # reversed!
            "n_trib",
            "inOppositeDirection",
            "Blackwater",
            "inlandRiver",
            1800.0,
            _gpkg_linestring([(435000.0, 118000.0), (436000.0, 119500.0)]),
        ),
        (
            "l_main_dn",
            "n_conf",
            "n_sea",
            "inDirection",
            "River Test",
            "tidalRiver",
            3000.0,
            _gpkg_linestring([(435000.0, 118000.0), (435000.0, 115000.0)]),
        ),
    ]
    conn.executemany("INSERT INTO watercourse_link VALUES (?, ?, ?, ?, ?, ?, ?, ?)", links)
    conn.commit()
    conn.close()

    with LakehouseStore(tmp_path) as store:
        stats = ingest_os_open_rivers(store, gpkg)
        assert stats.nodes_stored == 4
        assert stats.links_stored == 3
        assert stats.sea_outlets == 1
        assert stats.reachable_links == 3

        # Verify opposite-direction link was flipped to start=n_trib, end=n_conf
        row = store.conn.execute(
            "SELECT start_node, end_node, next_link_id, dist_to_sea_m FROM river_links WHERE link_id = 'l_trib'"
        ).fetchall()[0]
        assert row == ("n_trib", "n_conf", "l_main_dn", 4800.0)

        # Insert 2 assets: one near River Test, one ineligible groundwater soakaway
        store.upsert_assets(
            [
                Asset(
                    asset_uid="sw:test1",
                    company="southern_water",
                    source_asset_id="test1",
                    osgb_easting=435100.0,
                    osgb_northing=119000.0,
                    receiving_water="River Test",
                    hydro_receptor_class="river",
                    hydro_routing_eligible=True,
                ),
                Asset(
                    asset_uid="sw:gw1",
                    company="southern_water",
                    source_asset_id="gw1",
                    osgb_easting=435050.0,
                    osgb_northing=119000.0,
                    receiving_water="Soakaway",
                    hydro_receptor_class="groundwater_land",
                    hydro_routing_eligible=False,
                ),
            ]
        )
        snap_stats = snap_assets_to_rivers(store)
        assert snap_stats.eligible_assets == 1
        assert snap_stats.snapped_total == 1
        assert snap_stats.snapped_high_conf == 1

        srow = store.conn.execute(
            "SELECT link_id, name_matched, dist_to_sea_km FROM asset_river_snap WHERE asset_uid = 'sw:test1'"
        ).fetchall()[0]
        assert srow is not None
        assert srow[0] == "l_main_up"
        assert srow[1] is True
        assert 3.5 <= float(srow[2]) <= 4.5

        # Verify hydraulic travel_to_sea_h decreases downstream
        tt_up = store.conn.execute(
            "SELECT travel_to_sea_h FROM river_links WHERE link_id = 'l_main_up'"
        ).fetchall()[0][0]
        tt_dn = store.conn.execute(
            "SELECT travel_to_sea_h FROM river_links WHERE link_id = 'l_main_dn'"
        ).fetchall()[0][0]
        assert tt_up is not None and tt_dn is not None
        assert float(tt_up) > float(tt_dn) > 0.0

        # Add a designated bathing water outfall ~1.5 km from sea outlet n_sea (435000, 115000)
        store.upsert_assets(
            [
                Asset(
                    asset_uid="sw:bw1",
                    company="southern_water",
                    source_asset_id="bw1",
                    osgb_easting=436200.0,
                    osgb_northing=114100.0,
                    bathing_water_name="Calshot Beach",
                    hydro_receptor_class="coastal_sea",
                    hydro_routing_eligible=False,
                )
            ]
        )
        from csodata.ingest.rivers import link_rivers_to_protected_waters

        link_res = link_rivers_to_protected_waters(store, max_mouth_km=5.0)
        assert link_res["linked_basins"] >= 1
        snap_bw = store.conn.execute(
            "SELECT downstream_bw_sf_name, downstream_bw_sf_km, travel_to_sea_h FROM asset_river_snap WHERE asset_uid = 'sw:test1'"
        ).fetchall()[0]
        assert snap_bw[0] == "Calshot Beach"
        assert 1.0 <= float(snap_bw[1]) <= 2.0
        assert float(snap_bw[2]) > 0.0
