"""Tests for Phase 3 multi-spill 1D river advection-dispersion-decay engine."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from csodata.analytics.river_transport import (
    BACTERIA_T90_HOURS,
    build_outfall_frames,
    export_impacted_river_geojson,
    run_river_transport,
)
from csodata.geo import osgb_to_wgs84
from csodata.schema import (
    THAMES_HISTORY_ENDED,
    Asset,
    EnvMeasurement,
    MonitorObservation,
    SpillEvent,
    StatusCode,
)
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


def test_thames_discharge_in_both_sources_adds_its_load_once(tmp_path: Path) -> None:
    """The company can report the stop before our next poll, which still says discharging."""
    t_ref = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
    start = t_ref - timedelta(hours=6)
    history = _one_hour_spill("thames_hist:a1:x", "a1", start)
    history.status_current = THAMES_HISTORY_ENDED
    polled = SpillEvent(event_uid="live:a1:x", asset_uid="a1", start_utc=start, is_ongoing=True)
    latest_poll = MonitorObservation(
        asset_uid="a1",
        observed_at_utc=t_ref,
        status_code=StatusCode.DISCHARGING,
        status_start_utc=start,
        latest_event_start_utc=start,
        snapshot_id="s1",
    )

    loads = []
    for name, events, polls in (
        ("history", [history], []),
        ("both", [history, polled], [latest_poll]),
    ):
        with LakehouseStore(tmp_path / name) as store:
            _seed_two_branch_river(store)
            store.upsert_spill_events(events)
            store.insert_observations(polls)
            res = run_river_transport(store, hours=48, reference_time_utc=t_ref)
        assert res.events_modeled == 1
        loads.append(res.reach_pers)
    assert loads[0] == loads[1]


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

        # max_links=0 caps annual-only reaches, never reaches the 72 h model routed
        gj0 = export_impacted_river_geojson(store, res, max_links=0)
        lids0 = {f["properties"]["lid"] for f in gj0["features"]}
        assert set(res.reach_pers) <= lids0


def test_build_outfall_frames_tracks_recent_48h_and_interframe_spills(tmp_path: Path) -> None:
    timestamps = [
        "2026-12-18T04:00:00+00:00",  # 0
        "2026-12-18T05:00:00+00:00",  # 1
        "2026-12-18T06:00:00+00:00",  # 2
        "2026-12-19T06:00:00+00:00",  # 3 (+24h)
        "2026-12-20T05:01:00+00:00",  # 4 (47h 59m 25s after 05:01:35)
        "2026-12-20T06:00:00+00:00",  # 5 (>48h after 05:01:35)
    ]
    with LakehouseStore(tmp_path) as store:
        store.upsert_assets(
            [
                Asset(asset_uid="sev:SVT00832", company="severn_trent", source_asset_id="SVT00832"),
                Asset(asset_uid="sev:SHORT", company="severn_trent", source_asset_id="SHORT"),
                Asset(asset_uid="sev:OBS_ONLY", company="severn_trent", source_asset_id="OBS_ONLY"),
            ]
        )
        store.upsert_spill_events(
            [
                # Overlaps 05:00 tick (like SVT00832)
                SpillEvent(
                    event_uid="ev_svt",
                    asset_uid="sev:SVT00832",
                    start_utc=datetime(2026, 12, 18, 4, 59, 20, tzinfo=UTC),
                    end_utc=datetime(2026, 12, 18, 5, 1, 35, tzinfo=UTC),
                    duration_mins=2.25,
                ),
                # Starts and ends strictly between 05:00 and 06:00 ticks
                SpillEvent(
                    event_uid="ev_short",
                    asset_uid="sev:SHORT",
                    start_utc=datetime(2026, 12, 18, 5, 10, 0, tzinfo=UTC),
                    end_utc=datetime(2026, 12, 18, 5, 25, 0, tzinfo=UTC),
                    duration_mins=15.0,
                ),
            ]
        )
        # Re-spills at 2026-12-19T06:00Z: must be active (not recent) on frame 3
        store.upsert_spill_events(
            [
                SpillEvent(
                    event_uid="ev_svt_2",
                    asset_uid="sev:SVT00832",
                    start_utc=datetime(2026, 12, 19, 5, 50, 0, tzinfo=UTC),
                    end_utc=datetime(2026, 12, 19, 6, 10, 0, tzinfo=UTC),
                    duration_mins=20.0,
                )
            ]
        )
        # Asset with latest_event_end_utc in monitor_observations but no spill_events row
        store.insert_observations(
            [
                MonitorObservation(
                    asset_uid="sev:OBS_ONLY",
                    observed_at_utc=datetime(2026, 12, 19, 13, 0, 0, tzinfo=UTC),
                    status_code=StatusCode.NOT_DISCHARGING,
                    latest_event_end_utc=datetime(2026, 12, 18, 5, 1, 0, tzinfo=UTC),
                    snapshot_id="snap_obs",
                )
            ]
        )

        uids, active_frames, recent_frames = build_outfall_frames(store, timestamps)
        uid_set = {u: i for i, u in enumerate(uids)}

        svt = uid_set["sev:SVT00832"]
        short = uid_set["sev:SHORT"]
        obs_only = uid_set["sev:OBS_ONLY"]

        # 04:00: nothing active or recent
        assert svt not in active_frames[0] and svt not in recent_frames[0]
        # 05:00: SVT00832 is active, not recent
        assert svt in active_frames[1] and svt not in recent_frames[1]
        # 06:00: SVT00832, SHORT (inter-frame), and OBS_ONLY are all recent_48h, none active
        assert svt not in active_frames[2] and svt in recent_frames[2]
        assert short not in active_frames[1] and short not in active_frames[2]
        assert short in recent_frames[2]
        assert obs_only in recent_frames[2]
        # 2026-12-19 06:00: SVT00832 re-spilling -> active, excluded from recent
        assert svt in active_frames[3] and svt not in recent_frames[3]
        # 2026-12-20 05:01: still within 48h of ev_svt (and ev_svt_2), SHORT still within 48h
        assert svt in recent_frames[4] and short in recent_frames[4]
        # 2026-12-20 06:00: SHORT (>48h) and OBS_ONLY (>48h) aged out; SVT00832 kept by ev_svt_2
        assert short not in recent_frames[5]
        assert obs_only not in recent_frames[5]
        assert svt in recent_frames[5]


def _gauge_series(
    t_from: datetime, t_to: datetime, flow_at: Callable[[datetime], float]
) -> list[EnvMeasurement]:
    """Hourly gauge readings on the l_dn midpoint (OSGB 435000, 115000)."""
    lat, lon = osgb_to_wgs84(435000.0, 115000.0)
    out: list[EnvMeasurement] = []
    t = t_from
    while t <= t_to:
        out.append(
            EnvMeasurement(
                station_id="g1",
                provider="ea_flow",
                timestamp_utc=t,
                parameter="river_flow_m3s",
                value=flow_at(t),
                unit="m3/s",
                lat=lat,
                lon=lon,
            )
        )
        t += timedelta(hours=1)
    return out


def _one_hour_spill(uid: str, asset: str, start: datetime) -> SpillEvent:
    return SpillEvent(
        event_uid=uid,
        asset_uid=asset,
        start_utc=start,
        end_utc=start + timedelta(hours=1),
        duration_mins=60.0,
    )


def _mouth_lag(res: Any, asset: str) -> float:
    for c in res.mouth_fluxes["n_sea"]["top_contributors"]:
        if c["asset_uid"] == asset:
            return float(c["lag_h"])
    raise AssertionError(f"{asset} did not reach the mouth")


def test_high_gauged_flow_shortens_travel_time(tmp_path: Path) -> None:
    t_ref = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
    t_start = t_ref - timedelta(hours=48)
    lags = {}
    for label, q in (("low", 0.5), ("flood", 16.0)):
        with LakehouseStore(tmp_path / label) as store:
            _seed_two_branch_river(store)
            store.upsert_spill_events([_one_hour_spill("ev1", "a1", t_start + timedelta(hours=2))])
            readings = _gauge_series(t_start - timedelta(hours=96), t_ref, lambda _t, q=q: q)
            res = run_river_transport(
                store, hours=48, flow_readings=readings, reference_time_utc=t_ref
            )
            assert res.gauges_matched == 1
            assert res.gauges_with_history == 1
            lags[label] = _mouth_lag(res, "a1")
    assert lags["flood"] < 0.5 * lags["low"]


def test_rising_flow_speeds_water_released_later(tmp_path: Path) -> None:
    """Hour-by-hour flow: a spill after the river rises reaches the sea sooner."""
    t_ref = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
    t_start = t_ref - timedelta(hours=48)
    t_rise = t_start + timedelta(hours=20)
    with LakehouseStore(tmp_path) as store:
        _seed_two_branch_river(store)
        store.upsert_spill_events(
            [
                _one_hour_spill("ev_before", "a1", t_start + timedelta(hours=2)),
                _one_hour_spill("ev_after", "a2", t_start + timedelta(hours=30)),
            ]
        )
        readings = _gauge_series(
            t_start - timedelta(hours=96), t_ref, lambda t: 16.0 if t >= t_rise else 0.5
        )
        res = run_river_transport(store, hours=48, flow_readings=readings, reference_time_utc=t_ref)

        assert _mouth_lag(res, "a2") < 0.5 * _mouth_lag(res, "a1")
        # Persistent tracer is conserved: two 1-hour unit releases reach the mouth.
        mouth_dose = sum(res.mouth_fluxes["n_sea"]["pers_flux"])
        assert 1.85 <= mouth_dose <= 2.15
        # Every reach on the route still sees both spills.
        assert max(res.reach_spillers["l_dn"]) >= 1
        assert sum(res.reach_pers["l_dn"]) > 0.0


def test_steady_hourly_readings_match_a_single_reading(tmp_path: Path) -> None:
    t_ref = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
    t_start = t_ref - timedelta(hours=48)
    results = []
    for label in ("single", "hourly"):
        with LakehouseStore(tmp_path / label) as store:
            _seed_two_branch_river(store)
            store.upsert_spill_events([_one_hour_spill("ev1", "a1", t_start + timedelta(hours=2))])
            readings = _gauge_series(t_start - timedelta(hours=96), t_ref, lambda _t: 4.0)
            if label == "single":
                readings = readings[-1:]
            results.append(
                run_river_transport(
                    store, hours=48, flow_readings=readings, reference_time_utc=t_ref
                )
            )
    single, hourly = results
    assert single.mouth_fluxes["n_sea"]["pers_flux"] == hourly.mouth_fluxes["n_sea"]["pers_flux"]
    assert single.reach_pers == hourly.reach_pers
