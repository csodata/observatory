"""Tests for Phase 4 unified 2D coastal & river-mouth plume dispersion model."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from csodata.analytics.coastal_plume import (
    okubo_sigma_m,
    simulate_coastal_plumes,
    tidal_velocity_vector,
)
from csodata.analytics.river_transport import RiverTransportResult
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
