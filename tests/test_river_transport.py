"""Tests for Phase 3 multi-spill 1D river advection-dispersion-decay engine."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from csodata.analytics.river_transport import (
    BACTERIA_T90_HOURS,
    export_impacted_river_geojson,
    run_river_transport,
)
from csodata.schema import Asset, SpillEvent
from csodata.storage import LakehouseStore


def _seed_two_branch_river(store: LakehouseStore) -> None:
    store.conn.executemany(
        "INSERT INTO river_nodes VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            ("n1", 435000.0, 130000.0, 51.06, -1.50, "source", False),
            ("n2", 437000.0, 128000.0, 51.04, -1.47, "source", False),
            ("n_conf", 435000.0, 120000.0, 50.97, -1.50, "junction", False),
            ("n_sea", 435000.0, 110000.0, 50.88, -1.50, "outlet", True),
        ],
    )
    geom1 = json.dumps([[-1.50, 51.06], [-1.50, 50.97]])
    geom2 = json.dumps([[-1.47, 51.04], [-1.50, 50.97]])
    geom_dn = json.dumps([[-1.50, 50.97], [-1.50, 50.88]])
    store.conn.executemany(
        """
        INSERT INTO river_links (
            link_id, start_node, end_node, next_link_id, watercourse_name, form,
            length_m, strahler_order, upstream_length_m, dist_to_sea_m,
            outlet_node_id, basin_id, basin_name, geom_wgs84_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            ("l1", "n1", "n_conf", "l_dn", "Upper Test", "inlandRiver", 10000.0, 1, 10000.0, 20000.0, "n_sea", "n_sea", "River Test", geom1),
            ("l2", "n2", "n_conf", "l_dn", "Tributary", "inlandRiver", 10000.0, 1, 10000.0, 20000.0, "n_sea", "n_sea", "River Test", geom2),
            ("l_dn", "n_conf", "n_sea", None, "Lower Test", "inlandRiver", 10000.0, 2, 30000.0, 10000.0, "n_sea", "n_sea", "River Test", geom_dn),
        ],
    )
    store.upsert_assets(
        [
            Asset(
                asset_uid="a1",
                company="southern_water",
                source_asset_id="a1",
                site_name="Upstream CSO 1",
                hydro_receptor_class="river",
                hydro_routing_eligible=True,
                ea_latest_year=2025,
                ea_latest_spills=20,
                ea_latest_hours=100.0,
            ),
            Asset(
                asset_uid="a2",
                company="southern_water",
                source_asset_id="a2",
                site_name="Upstream CSO 2",
                hydro_receptor_class="river",
                hydro_routing_eligible=True,
                ea_latest_year=2025,
                ea_latest_spills=15,
                ea_latest_hours=75.0,
            ),
        ]
    )
    store.conn.executemany(
        """
        INSERT INTO asset_river_snap (
            asset_uid, link_id, snap_distance_m, chainage_m, name_matched,
            snap_confidence, dist_to_sea_km, outlet_node_id, basin_id, river_name
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            ("a1", "l1", 20.0, 0.0, True, "high", 20.0, "n_sea", "n_sea", "Upper Test"),
            ("a2", "l2", 25.0, 0.0, True, "high", 20.0, "n_sea", "n_sea", "Tributary"),
        ],
    )


def test_multi_spill_superposition_decay_and_annual_rollup(tmp_path: Path) -> None:
    t_ref = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
    t_spill_start = t_ref - timedelta(hours=30)
    t_spill_end = t_spill_start + timedelta(hours=4)

    with LakehouseStore(tmp_path) as store:
        _seed_two_branch_river(store)
        store.upsert_spill_events(
            [
                SpillEvent(
                    event_uid="ev1",
                    asset_uid="a1",
                    start_utc=t_spill_start,
                    end_utc=t_spill_end,
                    duration_mins=240.0,
                ),
                SpillEvent(
                    event_uid="ev2",
                    asset_uid="a2",
                    start_utc=t_spill_start,
                    end_utc=t_spill_end,
                    duration_mins=240.0,
                ),
            ]
        )

        res = run_river_transport(
            store, hours=48, flow_mode="gauged", reference_time_utc=t_ref
        )
        assert res.events_modeled == 2
        assert "l_dn" in res.reach_pers
        assert "n_sea" in res.mouth_fluxes

        # Multi-spill superposition at confluence l_dn: both CSOs arrive together
        assert max(res.reach_spillers["l_dn"]) == 2
        assert len(res.reach_contributors["l_dn"]) == 2

        # Bacteria (T90=24h) must be strictly less than persistent (k=0)
        assert max(res.reach_bact["l_dn"]) < max(res.reach_pers["l_dn"])

        # Mass conservation at sea mouth for k=0 persistent tracer:
        # Two 4-hour unit spills -> integrated mouth flux ~ 8.0 unit-hours
        mouth_dose = sum(res.mouth_fluxes["n_sea"]["pers_flux"])
        assert 7.5 <= mouth_dose <= 8.5

        # Bacteria mouth dose should be attenuated by ~exp(-ln(10)/24 * T)
        bact_dose = sum(res.mouth_fluxes["n_sea"]["bact_flux"])
        assert 0.0 < bact_dose < mouth_dose
        assert BACTERIA_T90_HOURS == 24.0

        # 2025 annual rollup: 100h + 75h = 175h at downstream reach l_dn
        assert res.annual_2025["l_dn"]["hours"] == 175.0
        assert res.annual_2025["l_dn"]["spills"] == 35
        assert res.annual_2025["l_dn"]["outfalls"] == 2


def test_tidal_hydraulics_and_geojson_downstream_closure(tmp_path: Path) -> None:
    t_ref = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
    t_spill_start = t_ref - timedelta(hours=30)
    t_spill_end = t_spill_start + timedelta(hours=4)

    with LakehouseStore(tmp_path) as store:
        _seed_two_branch_river(store)
        # Convert l_dn to tidalRiver and verify downstream closure even with max_links=1
        store.conn.execute("UPDATE river_links SET form = 'tidalRiver' WHERE link_id = 'l_dn'")
        store.upsert_spill_events(
            [
                SpillEvent(
                    event_uid="ev1",
                    asset_uid="a1",
                    start_utc=t_spill_start,
                    end_utc=t_spill_end,
                    duration_mins=240.0,
                )
            ]
        )
        res = run_river_transport(store, hours=48, flow_mode="gauged", reference_time_utc=t_ref)
        # Slower tidal flushing means longer lag at river mouth (> 12h over 10km tidal reach)
        lag_h = res.mouth_fluxes["n_sea"]["top_contributors"][0]["lag_h"]
        assert lag_h > 12.0

        # Simulate l_dn not being in top-1 by score; closure must still retain l_dn
        res.reach_pers.pop("l_dn", None)
        gj = export_impacted_river_geojson(store, res, max_links=1)
        lids = {f["properties"]["lid"] for f in gj["features"]}
        assert "l1" in lids
        assert "l_dn" in lids  # retained via downstream path closure!
