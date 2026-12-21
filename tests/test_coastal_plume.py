"""Tests for Phase 4 unified 2D coastal & river-mouth plume dispersion model."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np

from csodata.analytics.coastal_plume import (
    LandMask,
    _coalesce_puffs_for_export,
    build_gb_land_mask,
    okubo_sigma_m,
    simulate_coastal_plumes,
    tidal_velocity_vector,
)
from csodata.analytics.river_transport import RiverTransportResult
from csodata.geo import wgs84_to_osgb
from csodata.schema import Asset, SpillEvent
from csodata.storage import LakehouseStore


def test_tidal_reversal_and_okubo_growth() -> None:
    u0, _ = tidal_velocity_vector(0.0, 1.0, 0.0)
    u_quarter, _ = tidal_velocity_vector(12.4206 / 4.0, 1.0, 0.0)
    u_three_quarter, _ = tidal_velocity_vector(12.4206 * 0.75, 1.0, 0.0)
    assert abs(u0) < 0.05
    assert u_quarter > 0.4
    assert u_three_quarter < -0.4

    s0 = okubo_sigma_m(0.0)
    s6 = okubo_sigma_m(6.0)
    s24 = okubo_sigma_m(24.0)
    assert s0 < s6 < s24


def test_unified_coastal_and_river_mouth_plumes(tmp_path: Path) -> None:
    t0 = datetime(2026, 12, 19, 0, 0, tzinfo=UTC)
    timestamps = [(t0 + timedelta(hours=i)).isoformat() for i in range(13)]

    with LakehouseStore(tmp_path) as store:
        # Land node inland + direct coastal CSO + designated bathing water
        store.conn.execute(
            "INSERT INTO river_nodes VALUES ('land1', 460000.0, 105000.0, 50.84, -1.14, 'source', FALSE)"
        )
        store.upsert_assets(
            [
                Asset(
                    asset_uid="coast:1",
                    company="southern_water",
                    source_asset_id="c1",
                    site_name="Southsea Seafront CSO",
                    lat=50.78,
                    lon=-1.08,
                    osgb_easting=464800.0,
                    osgb_northing=98200.0,
                    hydro_receptor_class="coastal_sea",
                    hydro_routing_eligible=False,
                    bathing_water_name="Southsea East",
                )
            ]
        )
        store.upsert_spill_events(
            [
                SpillEvent(
                    event_uid="ev_c1",
                    asset_uid="coast:1",
                    start_utc=t0,
                    end_utc=t0 + timedelta(hours=4),
                    duration_mins=240.0,
                )
            ]
        )

        # Synthetic river mouth flux nearby
        riv_res = RiverTransportResult(
            timestamps=timestamps,
            reach_bact={},
            reach_pers={},
            reach_spillers={},
            reach_cum_pers={},
            reach_contributors={},
            mouth_fluxes={
                "mouth_1": {
                    "outlet_node_id": "mouth_1",
                    "basin_id": "mouth_1",
                    "basin_name": "River Meon",
                    "easting": 464500.0,
                    "northing": 98300.0,
                    "lat": 50.781,
                    "lon": -1.085,
                    "bact_flux": [0.8 if i < 4 else 0.0 for i in range(13)],
                    "pers_flux": [1.0 if i < 4 else 0.0 for i in range(13)],
                    "max_spillers": 1,
                    "total_pers_dose": 4.0,
                    "top_contributors": [],
                }
            },
            annual_2025={},
            top_basins=[],
            gauges_matched=0,
            events_modeled=1,
        )

        res = simulate_coastal_plumes(store, riv_res, fetch_live_marine=False)
        assert res["marine_sources"] == 2
        assert res["river_mouth_sources"] == 1
        assert res["direct_coastal_sources"] == 1
        assert len(res["puff_frames"]) == 13
        assert len(res["puff_frames"][4]) > 0

        assert len(res["bathing_water_attribution"]) == 1
        bw = res["bathing_water_attribution"][0]
        assert bw["receptor_name"] == "Southsea East"
        assert abs(bw["direct_coastal_pct"] + bw["inland_river_pct"] - 100.0) < 0.2
        assert bw["direct_coastal_pct"] > 0.0
        assert bw["inland_river_pct"] > 0.0

        mask = build_gb_land_mask(store)
        for frame in res["puff_frames"]:
            for lon, lat, *_ in frame:
                easting, northing = wgs84_to_osgb(lat, lon)
                assert easting is not None and northing is not None
                assert not mask.is_land(easting, northing)


def test_small_sources_not_starved_by_large_rivers(tmp_path: Path) -> None:
    t0 = datetime(2026, 12, 16, 0, 0, tzinfo=UTC)
    n_hours = 36
    timestamps = [(t0 + timedelta(hours=i)).isoformat() for i in range(n_hours)]

    with LakehouseStore(tmp_path) as store:
        store.conn.execute(
            "INSERT INTO river_nodes VALUES ('land_n', 450000.0, 110000.0, 50.88, -1.29, 'source', FALSE)"
        )
        store.upsert_assets(
            [
                Asset(
                    asset_uid="coast:solent1",
                    company="southern_water",
                    source_asset_id="sc1",
                    site_name="Solent Direct CSO",
                    lat=50.78,
                    lon=-1.18,
                    osgb_easting=458000.0,
                    osgb_northing=98200.0,
                    hydro_receptor_class="coastal_sea",
                    hydro_routing_eligible=False,
                )
            ]
        )
        store.upsert_spill_events(
            [
                SpillEvent(
                    event_uid="ev_solent",
                    asset_uid="coast:solent1",
                    start_utc=t0,
                    end_utc=t0 + timedelta(hours=35),
                    duration_mins=2100.0,
                )
            ]
        )

        riv_res = RiverTransportResult(
            timestamps=timestamps,
            reach_bact={},
            reach_pers={},
            reach_spillers={},
            reach_cum_pers={},
            reach_contributors={},
            mouth_fluxes={
                "huge_river": {
                    "outlet_node_id": "huge_river",
                    "basin_id": "huge_river",
                    "basin_name": "Huge River",
                    "easting": 250000.0,
                    "northing": 200000.0,
                    "lat": 51.68,
                    "lon": -4.17,
                    "bact_flux": [25.0 for _ in range(n_hours)],
                    "pers_flux": [30.0 for _ in range(n_hours)],
                    "max_spillers": 25,
                    "total_pers_dose": 30.0 * n_hours,
                    "top_contributors": [],
                },
                "small_meon": {
                    "outlet_node_id": "small_meon",
                    "basin_id": "small_meon",
                    "basin_name": "River Meon",
                    "easting": 453430.0,
                    "northing": 102358.0,
                    "lat": 50.8183,
                    "lon": -1.2429,
                    "bact_flux": [0.5 if i >= n_hours - 4 else 0.0 for i in range(n_hours)],
                    "pers_flux": [0.8 if i >= n_hours - 4 else 0.0 for i in range(n_hours)],
                    "max_spillers": 1,
                    "total_pers_dose": 3.2,
                    "top_contributors": [],
                },
            },
            annual_2025={},
            top_basins=[],
            gauges_matched=0,
            events_modeled=2,
        )

        # Even with a tight export cap of 20 puffs/frame, both small river and direct coastal remain
        res = simulate_coastal_plumes(store, riv_res, fetch_live_marine=False, max_puffs_per_frame=20)
        last_frame = res["puff_frames"][-1]
        assert len(last_frame) > 0
        near_small_river = [
            p for p in last_frame if p[5] == 1 and 50.6 <= p[1] <= 51.0 and -1.6 <= p[0] <= -0.9
        ]
        near_direct_cso = [
            p for p in last_frame if p[5] == 0 and 50.6 <= p[1] <= 51.0 and -1.6 <= p[0] <= -0.9
        ]
        assert len(near_small_river) > 0
        assert len(near_direct_cso) > 0


def test_land_mask_keeps_narrow_strait_open_and_advects(tmp_path: Path) -> None:
    t0 = datetime(2026, 12, 19, 0, 0, tzinfo=UTC)
    n_hours = 8
    timestamps = [(t0 + timedelta(hours=i)).isoformat() for i in range(n_hours)]

    with LakehouseStore(tmp_path) as store:
        # North shore (N=104000..108000) and South shore (N=94000..98000) separated by a 4 km strait
        for x in range(450000, 460000, 1000):
            for y in (104000, 105000, 106000, 96000, 97000, 98000):
                store.conn.execute(
                    "INSERT INTO river_nodes VALUES (?, ?, ?, 50.8, -1.2, 'source', FALSE)",
                    [f"n_{x}_{y}", float(x), float(y)],
                )
        # Sea outlet on the north shore edge
        store.conn.execute(
            "INSERT INTO river_nodes VALUES ('strait_out', 454500.0, 103200.0, 50.825, -1.227, 'outlet', TRUE)"
        )

        riv_res = RiverTransportResult(
            timestamps=timestamps,
            reach_bact={},
            reach_pers={},
            reach_spillers={},
            reach_cum_pers={},
            reach_contributors={},
            mouth_fluxes={
                "strait_out": {
                    "outlet_node_id": "strait_out",
                    "basin_id": "strait_out",
                    "basin_name": "Strait River",
                    "easting": 454500.0,
                    "northing": 103200.0,
                    "lat": 50.825,
                    "lon": -1.227,
                    "bact_flux": [1.0 if i == 0 else 0.0 for i in range(n_hours)],
                    "pers_flux": [1.0 if i == 0 else 0.0 for i in range(n_hours)],
                    "max_spillers": 1,
                    "total_pers_dose": 1.0,
                    "top_contributors": [],
                }
            },
            annual_2025={},
            top_basins=[],
            gauges_matched=0,
            events_modeled=1,
        )

        res = simulate_coastal_plumes(store, riv_res, fetch_live_marine=False)
        p0 = res["puff_frames"][0][0]
        p_end = res["puff_frames"][-1][0]
        # Puff should advect away from its initial position rather than being frozen on land
        assert (p0[0], p0[1]) != (p_end[0], p_end[1])


def test_coalesce_preserves_mass_and_source_type() -> None:
    puffs = [
        [453400.0, 102300.0, 0.8, 1.0, 0.5, 1, 1.0, 0.0, 0.0, -1.0, 51, -1, 0],
        [453800.0, 102500.0, 0.4, 2.0, 2.5, 1, 1.0, 0.0, 0.0, -1.0, 51, -1, 0],
        [453500.0, 102400.0, 0.9, 1.5, 1.0, 0, 1.0, 0.0, 0.0, -1.0, 51, -1, 1],
    ]
    merged = _coalesce_puffs_for_export(puffs, bin_m=1500.0)
    assert len(merged) == 2
    by_rm = {m[5]: m for m in merged}
    assert abs(by_rm[1][3] - 1.2) < 1e-9
    assert abs(by_rm[1][4] - 3.0) < 1e-9
    assert abs(by_rm[0][3] - 0.9) < 1e-9
    assert abs(by_rm[0][4] - 1.5) < 1e-9


def test_coalesce_does_not_export_a_land_centroid() -> None:
    grid = np.zeros((3, 3), dtype=bool)
    grid[:, 1] = True
    mask = LandMask(grid=grid, water_regions=np.ones((3, 3), dtype=np.int32), cell_m=1000.0)
    puffs = [
        [500.0, 1500.0, 1.0, 1.0, 1.0, 1, 1.0, 0.0, 0.0, -1.0, 51, -1, 0],
        [2500.0, 1500.0, 1.0, 1.0, 1.0, 1, 1.0, 0.0, 0.0, -1.0, 51, -1, 1],
    ]

    merged = _coalesce_puffs_for_export(puffs, bin_m=3000.0, land_mask=mask)

    assert len(merged) == 1
    assert not mask.is_land(merged[0][0], merged[0][1])
