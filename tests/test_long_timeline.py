"""The 8 day map timeline, and the stored results that keep it affordable to build."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

from csodata.analytics import coastal_plume as cp
from csodata.analytics import plume_cache as pc
from csodata.analytics import point_forcing as pf
from csodata.analytics import river_transport as rt
from csodata.geo import osgb_to_wgs84
from csodata.ingest import radar
from csodata.schema import Asset, EnvMeasurement, SpillEvent
from csodata.storage import LakehouseStore
from test_river_transport import _seed_two_branch_river

T_REF = datetime(2026, 12, 23, 9, 0, tzinfo=UTC)


def _spill(uid: str, asset: str, start_h: float, hours: float, ongoing: bool = False) -> SpillEvent:
    start = T_REF - timedelta(hours=start_h)
    return SpillEvent(
        event_uid=uid,
        asset_uid=asset,
        start_utc=start,
        end_utc=None if ongoing else start + timedelta(hours=hours),
        is_ongoing=ongoing,
        duration_mins=hours * 60.0,
    )


# -- timeline length ---------------------------------------------------------


def test_timeline_starts_no_earlier_than_polling() -> None:
    assert rt.timeline_hours(192, 72, T_REF - timedelta(days=30), T_REF) == 192
    assert rt.timeline_hours(192, 72, T_REF - timedelta(hours=100, minutes=20), T_REF) == 100
    assert rt.timeline_hours(192, 72, T_REF - timedelta(hours=5), T_REF) == 72
    assert rt.timeline_hours(192, 72, None, T_REF) == 192


# -- rivers ------------------------------------------------------------------


def _gauge(hours: int) -> list[EnvMeasurement]:
    """A gauge on the lower reach whose flow rises and falls, so parcels are timed singly."""
    lat, lon = osgb_to_wgs84(435_000.0, 115_000.0)  # the middle of l_dn
    return [
        EnvMeasurement(
            station_id="g",
            provider="ea_flow",
            timestamp_utc=T_REF - timedelta(hours=h),
            parameter="river_flow_m3s",
            value=3.0 + 2.0 * np.sin(h / 9.0),
            unit="m3/s",
            lat=lat,
            lon=lon,
        )
        for h in range(hours)
    ]


def test_longer_river_timeline_agrees_with_the_short_one(tmp_path: Path) -> None:
    spills = [
        _spill("old", "a1", 150, 20),
        _spill("mid", "a2", 60, 9.3),
        _spill("now", "a1", 11.7, 0, ongoing=True),
    ]
    with LakehouseStore(tmp_path) as store:
        _seed_two_branch_river(store)
        store.upsert_spill_events(spills)
        args = {"flow_readings": _gauge(400), "reference_time_utc": T_REF}
        short = rt.run_river_transport(store, hours=72, **args)
        long = rt.run_river_transport(store, hours=192, stats_hours=72, lead_hours=48, **args)
        geo = rt.export_impacted_river_geojson(store, long)

    assert short.gauges_with_history == long.gauges_with_history == 1
    assert long.stats_from == 120 and long.timestamps[120:] == short.timestamps
    for lid, series in short.reach_pers.items():
        assert np.allclose(long.reach_pers[lid][120:], series, atol=2e-3)
        assert long.reach_spillers[lid][120:] == short.reach_spillers[lid]
    # Totals and rankings are still those of the last 72 hours.
    (a,), (b,) = short.mouth_fluxes.values(), long.mouth_fluxes.values()
    assert b["total_pers_dose"] == pytest.approx(a["total_pers_dose"], abs=0.02)
    assert [c["asset_uid"] for c in b["top_contributors"]] == [c["asset_uid"] for c in a["top_contributors"]]
    assert long.top_basins[0]["active_72h_dose"] == pytest.approx(
        short.top_basins[0]["active_72h_dose"], abs=0.02
    )
    assert max(long.reach_pers["l1"][:120]) > 0.5  # the old spill shows on the longer timeline
    props = {f["properties"]["lid"]: f["properties"] for f in geo["features"]}
    assert props["l_dn"]["pkp"] == round(max(long.reach_pers["l_dn"][120:]), 3)
    # The mouth also has what arrived before the timeline, for the coastal model.
    assert len(b["pers_lead"]) == 48 and len(b["pers_flux"]) == 193


def test_past_hours_hold_still_while_a_spill_goes_on(tmp_path: Path) -> None:
    """An hour later, hours well before the end must be the same, or no map can be reused."""

    def mouth(at: datetime, end: datetime) -> np.ndarray:
        with LakehouseStore(tmp_path / f"{at:%H}") as store:
            _seed_two_branch_river(store)
            start = T_REF - timedelta(hours=40, minutes=7)
            store.upsert_spill_events(
                [
                    SpillEvent(
                        event_uid="e",
                        asset_uid="a1",
                        start_utc=start,
                        end_utc=end,
                        duration_mins=(end - start).total_seconds() / 60.0,
                    )
                ]
            )
            res = rt.run_river_transport(
                store, hours=72, flow_readings=_gauge(400), reference_time_utc=at
            )
        return np.array(res.mouth_fluxes["n_sea"]["pers_flux"])

    now = mouth(T_REF, T_REF)
    later = mouth(T_REF + timedelta(hours=1), T_REF + timedelta(hours=1))
    assert now[40:-6].max() > 0.9
    assert np.allclose(later[:-7], now[1:-6], atol=1e-3)


def test_batches_never_share_a_reach_and_add_up_to_the_whole() -> None:
    # Two rivers: 0 -> 1 -> 2 and 3 -> 4
    next_idx = [1, 2, None, 4, None]
    events = [{"link": i % 5, "n": i} for i in range(20)]
    batches = rt._event_batches(next_idx, events, 3)
    assert len(batches) == 2
    assert {frozenset(e["link"] for e in b) for b in batches} == {frozenset({0, 1, 2}), frozenset({3, 4})}
    assert sorted(e["n"] for b in batches for e in b) == list(range(20))


def test_separate_processes_give_the_same_rivers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with LakehouseStore(tmp_path) as store:
        _seed_two_branch_river(store)
        store.upsert_spill_events([_spill("a", "a1", 30, 5), _spill("b", "a2", 20, 5)])
        one = rt.run_river_transport(store, hours=48, reference_time_utc=T_REF)
        monkeypatch.setattr(rt, "PARALLEL_MIN_EVENTS", 1)
        two = rt.run_river_transport(store, hours=48, reference_time_utc=T_REF, workers=2)
    assert one == two


def test_cumulative_load_restarts_at_the_statistics_window(tmp_path: Path) -> None:
    with LakehouseStore(tmp_path) as store:
        _seed_two_branch_river(store)
        store.upsert_spill_events([_spill("old", "a1", 40, 5), _spill("new", "a1", 12, 5)])
        res = rt.run_river_transport(store, hours=48, stats_hours=24, reference_time_utc=T_REF)
    frames, totals = rt.build_reach_frames(res, {"l1": 7})
    assert res.stats_from == 24 and len(frames) == 49
    ((fid, before),) = totals
    assert fid == 7 and before == pytest.approx(sum(res.reach_pers["l1"][:24]), abs=0.02)
    last_hour = max(i for i, f in enumerate(frames) if f)
    assert frames[last_hour][0][4] == pytest.approx(sum(res.reach_pers["l1"][24 : last_hour + 1]), abs=0.05)


# -- coast -------------------------------------------------------------------


def _coast(store: LakehouseStore) -> None:
    store.upsert_assets(
        [
            Asset(
                asset_uid=uid,
                company="southern_water",
                source_asset_id=uid,
                site_name=uid,
                lat=lat,
                lon=lon,
                osgb_easting=e,
                osgb_northing=n,
                hydro_receptor_class="coastal_sea",
                hydro_routing_eligible=False,
            )
            for uid, lat, lon, e, n in (
                ("solent", 50.78, -1.056, 464900.0, 97800.0),
                ("whitby", 54.5, -0.6, 490600.0, 512500.0),
            )
        ]
    )


def _rivers(end: datetime, hours: int = 12, stats: int = 6, lead: int = 5) -> rt.RiverTransportResult:
    return rt.RiverTransportResult(
        timestamps=[(end - timedelta(hours=h)).isoformat() for h in range(hours, -1, -1)],
        reach_bact={},
        reach_pers={},
        reach_spillers={},
        reach_cum_pers={},
        reach_contributors={},
        mouth_fluxes={},
        annual_2025={},
        top_basins=[],
        gauges_matched=0,
        events_modeled=0,
        stats_from=hours - stats,
        lead_hours=lead,
    )


def _files(res: dict) -> list[dict[str, bytes]]:
    return [
        cp.encode_plume_field(res["plume_field"]),
        cp.encode_plume_field(res["plume_field_earlier"], cp.EARLIER_FIELD_FILES),
    ]


def test_stored_fields_give_the_same_map_as_a_fresh_run(tmp_path: Path) -> None:
    cache = tmp_path / "plume"
    with LakehouseStore(tmp_path / "lake") as store:
        _coast(store)
        store.upsert_spill_events([_spill("s", "solent", 16, 9), _spill("w", "whitby", 16, 12)])

        def run(end: datetime, cached: bool) -> dict:
            return cp.simulate_coastal_plumes(
                store, _rivers(end), fetch_live_marine=False, cache_dir=cache if cached else None
            )

        first = run(T_REF - timedelta(hours=1), True)
        assert first["tile_hours_computed"] == first["tile_hours"] > 0

        # An hour on: only the new hour is worked out, and the map is that of a fresh run.
        second, fresh = run(T_REF, True), run(T_REF, False)
        assert 0 < second["tile_hours_computed"] <= second["tile_hours"] // 6
        assert _files(second) == _files(fresh)
        assert second["particle_frames"] == fresh["particle_frames"]
        assert run(T_REF, True)["tile_hours_computed"] == 0

        # A revised discharge changes its own coast only, and only from when it happened.
        store.upsert_spill_events([_spill("s2", "solent", 3, 1)])
        third, fresh = run(T_REF, True), run(T_REF, False)
        assert 0 < third["tile_hours_computed"] < third["tile_hours"] // 3
        assert _files(third) == _files(fresh) != _files(second)

        # A damaged file is worked out again.
        victim = next((cache / "hours").glob("*.bin"))
        victim.write_bytes(victim.read_bytes()[:-20])
        assert _files(run(T_REF, True)) == _files(fresh)

    names = sorted(p.stem for p in (cache / "hours").glob("*.bin"))
    assert len(names) == 13 and names[-1] == f"{T_REF:%Y%m%dT%H}"  # hours that left are removed


def test_first_hour_shown_holds_earlier_releases(tmp_path: Path) -> None:
    with LakehouseStore(tmp_path) as store:
        _coast(store)
        store.upsert_spill_events([_spill("s", "solent", 16, 2)])  # over before the timeline
        with_lead = cp.simulate_coastal_plumes(store, _rivers(T_REF), fetch_live_marine=False)
        without = cp.simulate_coastal_plumes(store, _rivers(T_REF, lead=0), fetch_live_marine=False)
    assert with_lead["particle_frames_earlier"][0]
    assert not without["particle_frames_earlier"][0]
    assert len(with_lead["particle_frames"]) == 7 and len(with_lead["particle_frames_earlier"]) == 6


def test_separate_processes_give_the_same_coast(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    with LakehouseStore(tmp_path) as store:
        _coast(store)
        store.upsert_spill_events([_spill("s", "solent", 10, 9), _spill("w", "whitby", 10, 9)])
        one = cp.simulate_coastal_plumes(store, _rivers(T_REF), fetch_live_marine=False, workers=1)
        monkeypatch.setattr(cp, "PARALLEL_MIN_PARTICLES", 1)
        two = cp.simulate_coastal_plumes(store, _rivers(T_REF), fetch_live_marine=False, workers=2)
    assert _files(one) == _files(two)
    assert one["particle_frames"] == two["particle_frames"]
    assert one["shoreline_contacts"] == two["shoreline_contacts"]


def test_path_test_never_misses_land() -> None:
    """The shortcuts for steps far from land must agree with sampling every step."""
    rng = np.random.default_rng(4)
    grid = np.zeros((120, 130), dtype=bool)
    grid[40:44, 20:90] = True
    grid[rng.integers(0, 120, 25), rng.integers(0, 130, 25)] = True
    mask = cp.LandMask(grid=grid, cell_m=100.0)
    x0, y0 = rng.uniform(0, 13_000, 20_000), rng.uniform(0, 12_000, 20_000)
    step, angle = rng.uniform(0, 1_500, 20_000), rng.uniform(0, 2 * np.pi, 20_000)
    x1, y1 = x0 + step * np.cos(angle), y0 + step * np.sin(angle)
    frac = np.arange(1, 121) / 120
    wet = ~mask.land_at(
        x0[:, None] + (x1 - x0)[:, None] * frac, y0[:, None] + (y1 - y0)[:, None] * frac
    ).any(axis=1)
    got = mask.path_is_water(x0, y0, x1, y1)
    wet_start = ~mask.land_at(x0, y0)
    # Finer sampling can clip a cell corner that half-cell samples step over.
    assert not (wet & ~got).any()
    assert (got & ~wet & wet_start).mean() < 0.01
    clipped = np.flatnonzero(got & ~wet & wet_start)
    inside = mask.land_at(
        x0[clipped, None] + (x1 - x0)[clipped, None] * frac,
        y0[clipped, None] + (y1 - y0)[clipped, None] * frac,
    ).sum(axis=1)
    assert (inside * step[clipped] / 120).max(initial=0.0) <= 50.0  # under half a cell of land


def test_hour_store_round_trip_and_floors(tmp_path: Path) -> None:
    values = np.array([3.0, 0.02, 1e-9, 0.0])
    codes = pc.to_codes(values, 1e-6)
    assert codes[2:].tolist() == [0, 0]
    assert np.allclose(pc.from_codes(codes)[:2], values[:2], rtol=0.012)
    tile = pc.TileHour(np.array([4, 5, 90], np.int32), codes[:3], codes[1:], (1e-3, 1e-4))
    store = pc.HourStore(tmp_path / "hours" / "h.bin", {"abc": tile})
    store.save()
    back = pc.HourStore.load(store.path).entries["abc"]
    for name in ("pix", "pers", "bact"):
        assert np.array_equal(getattr(back, name), getattr(tile, name))
    # Once the map can draw values fainter than were kept, the entry no longer serves.
    assert back.covers((2e-3, 1e-4)) and not back.covers((2e-3, 5e-5))


# -- currents and wind -------------------------------------------------------


async def test_settled_forcing_hours_never_change(tmp_path: Path) -> None:
    cell, asked = (50.75, -1.0), []
    value = [1.0]

    async def fetch(cells: list[pf.Cell], past_days: int) -> dict:
        asked.append(past_days)
        first = (now - timedelta(days=past_days)).replace(hour=0)
        stamps = [f"{first + timedelta(hours=h):%Y-%m-%dT%H:00}" for h in range(24 * (past_days + 2))]
        return {c: {v: dict.fromkeys(stamps, value[0]) for v in pf.VARIABLES} for c in cells}

    async def sync(currents: bool = True) -> pf.PointForcing:
        return await pf.sync_point_forcing(
            [cell], now - timedelta(hours=100), now, tmp_path / "f.npz", fetch, now, currents
        )

    now = T_REF
    assert np.isfinite((await sync()).values[:, 0, :101]).all() and asked == [6]
    now += timedelta(hours=1)
    value[0] = 2.0
    assert ((await sync()).values[0, 0, :101] == 1.0).all() and len(asked) == 1  # nothing due

    now += timedelta(hours=6)
    row = (await sync()).values[0, 0, :101]
    assert asked[1:] == [pf.RECENT_DAYS]
    assert (row[:76] == 1.0).all() and (row[77:] == 2.0).all()  # only the last day is revised


async def test_a_failed_feed_is_asked_for_again(tmp_path: Path) -> None:
    cell, calls = (50.75, -1.0), []

    async def fetch(cells: list[pf.Cell], past_days: int) -> dict:
        calls.append(past_days)
        stamps = [f"{T_REF - timedelta(hours=h):%Y-%m-%dT%H:00}" for h in range(-24, 200)]
        names = pf.FEEDS["wind"] if len(calls) == 1 else pf.VARIABLES  # currents fail at first
        return {c: {v: dict.fromkeys(stamps, 0.5) for v in names} for c in cells}

    async def sync(currents: bool) -> np.ndarray:
        out = await pf.sync_point_forcing(
            [cell], T_REF - timedelta(hours=50), T_REF, tmp_path / "f.npz", fetch, T_REF, currents
        )
        return out.values[0, 0, :51]

    assert np.isnan(await sync(True)).all()
    assert (await sync(True) == 0.5).all() and len(calls) == 2
    await sync(True)
    assert len(calls) == 2


# -- rain --------------------------------------------------------------------


def test_longer_rain_file_has_a_limit_in_proportion() -> None:
    assert radar.max_map_bytes(73) == radar.max_map_bytes(10) == radar.MAX_MAP_BYTES
    assert radar.max_map_bytes(120) == pytest.approx(radar.MAX_MAP_BYTES * 120 / 73, abs=1)


# -- coastal study inputs ----------------------------------------------------


@pytest.mark.parametrize("fails", [False, True])
async def test_only_a_full_set_of_samples_is_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fails: bool
) -> None:
    from csodata.analytics import coastal_study as study

    async def no_wait(_: float) -> None:
        return None

    async def fake_get(client: object, url: str, params: dict) -> dict | None:
        if url.endswith("bathing-water.json"):
            names = ("SOUTHSEA EAST", "RYDE")
            return {"result": {"items": [{"name": n, "_about": n} for n in names]}}
        if fails and params["bwq_bathingWater"] == "RYDE":
            return None
        when = {"inXSDDateTime": {"_value": "2022-06-01T09:00:00"}}
        return {"result": {"items": [{"sampleDateTime": when, "escherichiaColiCount": 10}]}}

    monkeypatch.setattr(study.asyncio, "sleep", no_wait)
    monkeypatch.setattr(study, "_get_json_polite", fake_get)
    path = tmp_path / "samples.json"
    assert len(await study._fetch_solent_bwq_samples(path)) == (1 if fails else 2)
    assert path.exists() is not fails
