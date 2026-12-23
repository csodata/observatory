"""Tests for Phase 2 OS Open Rivers GeoPackage WKB parser, DAG builder & snapping."""

from __future__ import annotations

import sqlite3
import struct
from pathlib import Path

import pytest

from csodata.ingest.rivers import (
    estimate_reach_velocity_ms,
    ingest_orn_v2,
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


def test_os_open_rivers_hydro_node_category_underscore(tmp_path: Path) -> None:
    gpkg = tmp_path / "os_underscore.gpkg"
    conn = sqlite3.connect(gpkg)
    conn.execute("CREATE TABLE hydro_node (id TEXT, hydro_node_category TEXT, geom BLOB)")
    conn.execute(
        "CREATE TABLE watercourse_link ("
        "id TEXT, start_node TEXT, end_node TEXT, flow_direction TEXT, "
        "watercourse_name TEXT, form TEXT, length REAL, geom BLOB)"
    )
    conn.executemany(
        "INSERT INTO hydro_node VALUES (?, ?, ?)",
        [
            ("n1", "source", _gpkg_point(435000.0, 120000.0)),
            ("n2", "outlet", _gpkg_point(435000.0, 118000.0)),
        ],
    )
    conn.execute(
        "INSERT INTO watercourse_link VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            "l1",
            "n1",
            "n2",
            "in direction",
            "Coastal Burn",
            "inlandRiver",
            2000.0,
            _gpkg_linestring([(435000.0, 120000.0), (435000.0, 118000.0)]),
        ),
    )
    conn.commit()
    conn.close()

    with LakehouseStore(tmp_path) as store:
        stats = ingest_os_open_rivers(store, gpkg)
        assert stats.sea_outlets == 1
        assert stats.reachable_links == 1
        cat = store.conn.execute(
            "SELECT category FROM river_nodes WHERE node_id = 'n2'"
        ).fetchall()[0][0]
        assert cat == "outlet"


def test_ingest_orn_v2_and_hybrid_mersey_corridor(tmp_path: Path) -> None:
    # 1. Synthetic ORN GeoPackage with an inland-stranded Weaver link + Mersey Estuary tidal link
    orn_gpkg = tmp_path / "orn.gpkg"
    oconn = sqlite3.connect(orn_gpkg)
    oconn.execute(
        "CREATE TABLE ORN ("
        "OBJECTID INTEGER, Fnode INTEGER, Tnode INTEGER, name1 TEXT, "
        "form TEXT, flow TEXT, Shape BLOB)"
    )
    oconn.executemany(
        "INSERT INTO ORN VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            # Inland-stranded River Weaver ending at (350240, 379830)
            (
                101,
                1,
                2,
                "River Weaver",
                "inlandRiver",
                "in direction",
                _gpkg_linestring([(352000.0, 378000.0), (350240.0, 379830.0)]),
            ),
            # Tidal Mersey Estuary starting at Eastham Locks (336669, 381934) -> sea (334160, 387895)
            (
                102,
                3,
                4,
                "River Mersey",
                "tidalRiver",
                "in direction",
                _gpkg_linestring([(336669.0, 381934.0), (334160.0, 387895.0)]),
            ),
        ],
    )
    oconn.commit()
    oconn.close()

    # 2. Synthetic OS Open Rivers GeoPackage with reversed Manchester Ship Canal + Eastham source-source break
    os_gpkg = tmp_path / "os.gpkg"
    sconn = sqlite3.connect(os_gpkg)
    sconn.execute("CREATE TABLE hydro_node (id TEXT, hydro_node_category TEXT, geom BLOB)")
    sconn.execute(
        "CREATE TABLE watercourse_link ("
        "id TEXT, start_node TEXT, end_node TEXT, flow_direction TEXT, "
        "watercourse_name TEXT, form TEXT, length REAL, geom BLOB)"
    )
    sconn.executemany(
        "INSERT INTO watercourse_link VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [
            # East segment near Weaver (oriented west->east in raw OS, must be flipped east->west!)
            (
                "msc_east",
                "m_west",
                "m_east",
                "in direction",
                "Manchester Ship Canal",
                "canal",
                14000.0,
                _gpkg_linestring([(337014.0, 380930.0), (350200.0, 379950.0)]),
            ),
            # Eastham Locks segment after 184m source<->source gap
            (
                "msc_lock",
                "m_lock_src",
                "m_eastham",
                "in direction",
                "Manchester Ship Canal",
                "canal",
                900.0,
                _gpkg_linestring([(336930.0, 381094.0), (336669.0, 381934.0)]),
            ),
        ],
    )
    sconn.commit()
    sconn.close()

    with LakehouseStore(tmp_path) as store:
        stats = ingest_orn_v2(store, orn_gpkg, os_gpkg_path=os_gpkg)
        assert stats.source == "orn_v2_hybrid"
        assert stats.hybrid_links_added >= 4
        assert stats.reachable_links == stats.links_stored

        # River Weaver must now reach the Mersey Estuary mouth (orn_n:4), not stop inland!
        w_row = store.conn.execute(
            "SELECT outlet_node_id, dist_to_sea_m FROM river_links WHERE link_id = 'orn:101'"
        ).fetchall()[0]
        assert w_row is not None
        assert w_row[0] == "orn_n:4"
        assert float(w_row[1]) > 20000.0

        # Form-aware velocity check: tidalRiver & lake must be slower than inlandRiver
        assert estimate_reach_velocity_ms(50.0, "tidalRiver") < estimate_reach_velocity_ms(
            50.0, "inlandRiver"
        )
        assert estimate_reach_velocity_ms(50.0, "lake") < estimate_reach_velocity_ms(
            50.0, "inlandRiver"
        )

        # Asset near the restored Manchester Ship Canal should snap cleanly
        store.upsert_assets(
            [
                Asset(
                    asset_uid="uu:msc1",
                    company="united_utilities",
                    source_asset_id="msc1",
                    osgb_easting=345000.0,
                    osgb_northing=380300.0,
                    receiving_water="Manchester Ship Canal",
                    hydro_receptor_class="river",
                    hydro_routing_eligible=True,
                )
            ]
        )
        snap_stats = snap_assets_to_rivers(store)
        assert snap_stats.snapped_total == 1
        snap_out = store.conn.execute(
            "SELECT outlet_node_id FROM asset_river_snap WHERE asset_uid = 'uu:msc1'"
        ).fetchall()[0][0]
        assert snap_out == "orn_n:4"


def _river_link(link_id: str, start: str, end: str, nxt: str | None, name: str, km_to_sea: float) -> dict:
    return {
        "link_id": link_id,
        "start_node": start,
        "end_node": end,
        "next_link_id": nxt,
        "watercourse_name": name,
        "form": "inlandRiver",
        "length_m": 10_000.0,
        "dist_to_sea_m": km_to_sea * 1000.0,
        "travel_to_sea_h": km_to_sea / 2.0,
        "outlet_node_id": "n_humber_mouth",
        "basin_id": "n_humber_mouth",
        "basin_name": "River Trent",
        "geom_wgs84_json": "[]",
    }


def _humber_store(tmp_path: Path) -> LakehouseStore:
    """The Trent and the Nidd share a basin (the Humber) but meet far below both sites."""
    store = LakehouseStore(tmp_path)
    links = [
        _river_link("nidd_up", "n1", "n2", "nidd_town", "River Nidd", 60.0),
        _river_link("nidd_town", "n2", "n3", "ouse", "River Nidd", 50.0),
        _river_link("ouse", "n3", "n5", "humber", "River Ouse", 40.0),
        _river_link("trent", "n4", "n5", "humber", "River Trent", 40.0),
        _river_link("humber", "n5", "n_humber_mouth", None, "River Humber", 30.0),
    ]
    cols = list(links[0])
    store.conn.executemany(
        f"INSERT INTO river_links ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})",
        [[lk[c] for c in cols] for lk in links],
    )
    store.conn.execute(
        "INSERT INTO river_nodes (node_id, easting, northing, is_sea_outlet) VALUES ('n_humber_mouth', 540000, 410000, TRUE)"
    )

    def asset(uid: str, e: float, n: float, water: str | None = None) -> Asset:
        return Asset(
            asset_uid=uid,
            company="yorkshire_water",
            source_asset_id=uid,
            osgb_easting=e,
            osgb_northing=n,
            bathing_water_name=water,
            hydro_receptor_class="river",
            hydro_routing_eligible=True,
        )

    lido = "Nidd at the Lido, Knaresborough"
    store.upsert_assets(
        [
            asset("yw:above_town", 420000.0, 460000.0),
            asset("yw:town", 435000.0, 457000.0, lido),
            asset("yw:same_reach_above", 434000.0, 457200.0),
            asset("yw:same_reach_below", 437000.0, 456500.0),
            asset("st:burton", 424000.0, 323000.0),
            asset("aw:beach", 543000.0, 406000.0, "Cleethorpes"),
        ]
    )
    snaps = [
        ("yw:above_town", "nidd_up", 2000.0, 58.0, "River Nidd"),
        ("yw:town", "nidd_town", 5000.0, 45.0, "River Nidd"),
        ("yw:same_reach_above", "nidd_town", 1000.0, 49.0, "River Nidd"),
        ("yw:same_reach_below", "nidd_town", 8000.0, 42.0, "River Nidd"),
        ("st:burton", "trent", 1000.0, 39.0, "River Trent"),
    ]
    store.conn.executemany(
        "INSERT INTO asset_river_snap (asset_uid, link_id, snap_distance_m, chainage_m, snap_confidence,"
        " dist_to_sea_km, outlet_node_id, basin_id, river_name)"
        " VALUES (?, ?, 10.0, ?, 'high', ?, 'n_humber_mouth', 'n_humber_mouth', ?)",
        snaps,
    )
    return store


def _labels(store: LakehouseStore) -> dict[str, tuple[str | None, float | None]]:
    return {
        uid: (name, km)
        for uid, name, km in store.conn.execute(
            "SELECT asset_uid, downstream_bw_sf_name, downstream_bw_sf_km FROM asset_river_snap"
        ).fetchall()
    }


def test_designated_water_label_follows_the_river_not_the_basin(tmp_path: Path) -> None:
    from csodata.ingest.rivers import link_rivers_to_protected_waters

    lido = "Nidd at the Lido, Knaresborough"
    with _humber_store(tmp_path) as store:
        link_rivers_to_protected_waters(store, max_mouth_km=10.0)
        got = _labels(store)

        # Upstream of Knaresborough on the Nidd: the river path passes the recorded overflow.
        assert got["yw:above_town"] == (lido, 0.0)
        assert got["yw:same_reach_above"] == (lido, 0.0)
        # The Trent never reaches the Nidd, although both drain to the Humber.
        assert got["st:burton"] == ("Cleethorpes", 5.0)
        # Below the overflow on the same reach, that water has already been passed.
        assert got["yw:same_reach_below"] == ("Cleethorpes", 5.0)

        reach = dict(
            store.conn.execute("SELECT link_id, mouth_bw_sf_name FROM river_links").fetchall()
        )
        assert reach["nidd_up"] == lido
        assert reach["trent"] == reach["ouse"] == reach["humber"] == "Cleethorpes"

        # Nothing is named when no designated water is near enough to the mouth.
        link_rivers_to_protected_waters(store, max_mouth_km=2.0)
        got = _labels(store)
        assert got["st:burton"] == (None, None)
        assert got["yw:above_town"] == (lido, 0.0)


def test_river_paths_list_everything_upstream_as_one_run(tmp_path: Path) -> None:
    from csodata.export.river_paths import build_river_paths

    with _humber_store(tmp_path) as store:
        store.conn.execute("UPDATE river_nodes SET lon = 0.1, lat = 53.55")
        paths = build_river_paths(store)
        at = {uid: i for i, uid in enumerate(paths["monitors"])}

        # Every monitor is listed before those upstream of it, and rivers before their tributaries.
        assert all(below < i for i, below in enumerate(paths["next"]))
        assert all(into < i for i, (_, into) in enumerate(paths["rivers"]))

        def upstream(uid: str) -> set[str]:
            size = [1] * len(at)
            for i in range(len(at) - 1, -1, -1):
                if paths["next"][i] >= 0:
                    size[paths["next"][i]] += size[i]
            i = at[uid]
            return set(paths["monitors"][i + 1 : i + size[i]])

        assert upstream("yw:same_reach_below") == {"yw:town", "yw:same_reach_above", "yw:above_town"}
        assert upstream("yw:town") == {"yw:same_reach_above", "yw:above_town"}
        assert upstream("yw:above_town") == set()
        # The Trent joins below every Nidd overflow, so neither is upstream of the other.
        assert upstream("st:burton") == set()
        assert paths["next"][at["st:burton"]] == paths["next"][at["yw:same_reach_below"]] == -1
        # Overflows on the coast are not on a river.
        assert "aw:beach" not in at

        def flows_through(uid: str) -> list[str]:
            out, r = [], paths["river"][at[uid]]
            while r >= 0:
                name, r = paths["rivers"][r]
                out.append(paths["names"][name])
            return out

        assert flows_through("yw:town") == ["River Nidd", "River Ouse", "River Humber"]
        assert flows_through("st:burton") == ["River Trent", "River Humber"]
        assert paths["mouths"] == [[0.1, 53.55]]
        assert set(paths["mouth"]) == {0}

        only = build_river_paths(store, monitors=["yw:above_town", "yw:town"])
        assert only["monitors"] == ["yw:town", "yw:above_town"]
        assert only["next"] == [-1, 0]


def test_rivers_with_enough_monitors_get_a_page_unless_the_name_is_shared(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from csodata.export import entity_index
    from csodata.export.river_paths import build_river_paths, shared_river_names

    monkeypatch.setattr(entity_index, "RIVER_PAGES_BY_HOURS", 0)
    with _humber_store(tmp_path) as store:
        store.conn.execute("UPDATE assets SET lat = 54.0, lon = -1.5")
        # Two rivers of one name that never meet under it: one joins the Trent, the other the Ouse.
        for lid, into in (("derwent_a", "trent"), ("derwent_b", "ouse")):
            store.conn.execute(
                "INSERT INTO river_links SELECT * REPLACE (? AS link_id, ? AS next_link_id, 'River Derwent' AS watercourse_name)"
                " FROM river_links WHERE link_id = 'trent'",
                [lid, into],
            )
        for i, lid in enumerate(["derwent_a", "derwent_a", "derwent_b", "derwent_b"]):
            store.conn.execute("INSERT INTO assets SELECT * REPLACE (? AS asset_uid) FROM assets WHERE asset_uid = 'st:burton'", [f"d{i}"])
            store.conn.execute(
                "INSERT INTO asset_river_snap SELECT * REPLACE (? AS asset_uid, ? AS link_id, 'River Derwent' AS river_name)"
                " FROM asset_river_snap WHERE asset_uid = 'st:burton'",
                [f"d{i}", lid],
            )

        names = {u: n for u, n in store.conn.execute("SELECT asset_uid, river_name FROM asset_river_snap").fetchall()}
        assert shared_river_names(build_river_paths(store), names) == {"river derwent": 2}

        # The Nidd has four monitors. The Trent has one. The Derwents have four, on two rivers.
        rivers = entity_index.build_entity_index(store)["entities"]["river"]
        assert [r["name"] for r in rivers] == ["River Nidd"]

        # Pages kept from before the rule say how many rivers they add together.
        monkeypatch.setattr(entity_index, "RIVER_PAGES_BY_HOURS", 300)
        rivers = {r["name"]: r for r in entity_index.build_entity_index(store)["entities"]["river"]}
        assert set(rivers) == {"River Nidd", "River Trent", "River Derwent"}
        assert rivers["River Derwent"]["separate_rivers"] == 2
        assert "separate_rivers" not in rivers["River Nidd"]


def test_river_label_uses_listed_names_and_skips_waters_on_no_list(tmp_path: Path) -> None:
    from csodata.ingest.rivers import link_rivers_to_protected_waters

    cache = tmp_path / "cache"
    with _humber_store(tmp_path) as store:
        store.conn.execute(
            "UPDATE assets SET bathing_water_name = 'Nidd; at the Lido; Knaresborough' "
            "WHERE bathing_water_name LIKE 'Nidd%'"
        )
        cache.mkdir(exist_ok=True)
        (cache / "nrw_bathing_waters.json").write_text('[{"id": "w", "name": "Tywyn"}]')
        lido = '{"id": "n", "name": "Nidd at the Lido, Knaresborough"}'
        (cache / "protected_waters.json").write_text(f'[{lido}, {{"id": "c", "name": "Cleethorpes"}}]')
        link_rivers_to_protected_waters(store, max_mouth_km=10.0)
        assert _labels(store)["yw:above_town"] == ("Nidd at the Lido, Knaresborough", 0.0)
        assert _labels(store)["st:burton"] == ("Cleethorpes", 5.0)

        # Cleethorpes comes off the list: the river no longer leads to a designated water.
        (cache / "protected_waters.json").write_text(f"[{lido}]")
        link_rivers_to_protected_waters(store, max_mouth_km=10.0)
        assert _labels(store)["st:burton"][0] != "Cleethorpes"
