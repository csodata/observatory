"""Tests for Phase 4 unified 2D coastal & river-mouth plume dispersion model."""

from __future__ import annotations

import json
import struct
import zlib
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np

from csodata.analytics.coastal_plume import (
    PARTICLES_PER_SOURCE_HOUR,
    LandMask,
    SourceForcing,
    _plan_windows,
    _window_field,
    advance_particles,
    build_gb_land_mask,
    encode_plume_field,
    masked_diffusion,
    okubo_sigma_m,
    simulate_coastal_plumes,
    tidal_velocity_vector,
)
from csodata.analytics.marine_forcing import FORCING_SYNTHETIC, regrid_lonlat_to_osgb
from csodata.analytics.river_transport import RiverTransportResult
from csodata.analytics.water_mask import MASK_SOURCE_OSM, PACKAGED_MASK_PATH, load_mask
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


def _harbour_run(n_hours: int, sources: tuple[str, ...] = ("a", "b", "c"), seed: int = 1, **kwargs):
    """A run of steady sources in and outside Portsmouth Harbour, without a store."""
    from csodata.analytics import coastal_plume as cp

    loaded = load_mask(PACKAGED_MASK_PATH)
    assert loaded is not None
    mask = LandMask(grid=loaded[0], cell_m=loaded[1])
    t0 = datetime(2026, 12, 19, tzinfo=UTC)
    places = {"a": (50.815, -1.105), "b": (50.77, -1.09), "c": (50.86, -1.37)}
    rows = []
    for name in sources:
        e, n = wgs84_to_osgb(*places[name])
        rows.append(
            {
                "source_id": name,
                "source_name": name,
                "source_type": "direct_coastal",
                "release_e": e,
                "release_n": n,
                "flux": np.ones(n_hours),
            }
        )
    nan = np.full((len(rows), n_hours), np.nan)
    return cp._Run(
        mask=mask,
        sources=rows,
        forcing=SourceForcing(nan, nan, nan, nan, np.tile([1.0, 0.2], (len(rows), 1)), None, "synthetic", 0.03),
        kernels=[],
        t_dts=[t0 + timedelta(hours=i) for i in range(n_hours)],
        n_released=np.full(len(rows), 8),
        n_map=8,
        first_frame=0,
        first_stats=0,
        seed=seed,
        **kwargs,
    )


def test_a_source_moves_the_same_whatever_else_is_in_the_run() -> None:
    """What lets a later build use stored fields: no particle depends on another."""
    from csodata.analytics import coastal_plume as cp

    alone = cp._simulate_sources(_harbour_run(12, ("b",)), 0, 1).hours
    together = cp._simulate_sources(_harbour_run(12), 0, 3).hours
    for one, all_three in zip(alone, together, strict=True):
        n = one.x.size  # hours are ordered by source, so "b" is the middle third
        assert np.array_equal(one.x, all_three.x[n : 2 * n])
        assert np.array_equal(one.y, all_three.y[n : 2 * n])

    # A run that starts later moves the releases they share in the same way.
    late = _harbour_run(12, ("b",))
    late.t_dts, late.sources[0]["flux"] = late.t_dts[4:], np.ones(8)
    hour = cp._simulate_sources(late, 0, 1).hours[-1]
    assert np.array_equal(hour.x, alone[-1].x[-hour.x.size :])


def test_particle_draws_are_standard_normal_and_unrelated() -> None:
    from csodata.analytics.coastal_plume import particle_keys, particle_normals, source_key

    keys = np.concatenate([particle_keys(source_key("s", 1), h, 96) for h in range(500_000, 501_000)])
    assert np.unique(keys).size == keys.size
    x0, y0 = particle_normals(keys, 0)
    x1, _ = particle_normals(keys, 1)
    for z in (x0, y0, x1):
        assert abs(z.mean()) < 0.015 and abs(z.std() - 1.0) < 0.015
        assert abs((np.abs(z) > 1.96).mean() - 0.05) < 0.005
    for a, b in ((x0, y0), (x0, x1), (x0[:-1], x0[1:]), (x0[:-96], x0[96:])):
        assert abs(np.corrcoef(a, b)[0, 1]) < 0.015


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
        assert len(res["particle_frames"]) == 13
        assert len(res["particle_frames"][4]) > 0
        assert res["forcing_tier"] == FORCING_SYNTHETIC
        assert res["land_cells_nonzero"] == 0

        assert len(res["bathing_water_attribution"]) == 1
        bw = res["bathing_water_attribution"][0]
        assert bw["receptor_name"] == "Southsea East"
        assert abs(bw["direct_coastal_pct"] + bw["inland_river_pct"] - 100.0) < 0.2
        assert bw["direct_coastal_pct"] > 0.0
        assert bw["inland_river_pct"] > 0.0

        mask = build_gb_land_mask(store)
        for frame in res["particle_frames"]:
            for lon, lat, *_ in frame:
                easting, northing = wgs84_to_osgb(lat, lon)
                assert easting is not None and northing is not None
                # Dots are rounded to 0.0001 degrees, up to 7 m, which can cross a cell edge.
                near = np.array([-7.0, 0.0, 7.0])
                dx, dy = np.meshgrid(near, near)
                assert not mask.land_at(easting + dx, northing + dy).all()


def test_every_particle_of_a_run_is_in_water(tmp_path: Path) -> None:
    """The unrounded positions, for a source in a narrow harbour."""
    from csodata.analytics import coastal_plume as cp

    run = _harbour_run(n_hours=30)
    batch = cp._simulate_sources(run, 0, len(run.sources))
    assert sum(h.x.size for h in batch.hours) > 1000
    for hour in batch.hours:
        assert not run.mask.land_at(hour.x, hour.y).any()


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

        # A large river elsewhere must not crowd out the small river or the direct CSO
        res = simulate_coastal_plumes(store, riv_res, fetch_live_marine=False)
        last_frame = res["particle_frames"][-1]
        assert len(last_frame) > 0
        near_small_river = [
            p for p in last_frame if p[2] == 1 and 50.6 <= p[1] <= 51.0 and -1.6 <= p[0] <= -0.9
        ]
        near_direct_cso = [
            p for p in last_frame if p[2] == 0 and 50.6 <= p[1] <= 51.0 and -1.6 <= p[0] <= -0.9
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
        p0 = res["particle_frames"][0][0]
        p_end = res["particle_frames"][-1][0]
        # The particle should advect away from its initial position rather than being frozen on land
        assert (p0[0], p0[1]) != (p_end[0], p_end[1])


def test_empty_data_dir_uses_packaged_osm_mask(tmp_path: Path) -> None:
    """Scheduled builds start from a clean checkout: the mask must come from git."""
    assert PACKAGED_MASK_PATH.exists()
    with LakehouseStore(tmp_path) as store:
        mask = build_gb_land_mask(store)
    assert mask.source == MASK_SOURCE_OSM
    assert mask.cell_m == 100.0
    assert mask.coast is not None and mask.coast.any()


def test_osm_mask_matches_known_harbours_and_islands() -> None:
    loaded = load_mask(PACKAGED_MASK_PATH)
    assert loaded is not None
    grid, cell_m, _, _ = loaded
    mask = LandMask(grid=grid, cell_m=cell_m)
    land = {"Hayling Island": (50.79, -0.98), "Southsea": (50.79, -1.08)}
    water = {
        "Langstone Harbour": (50.82, -1.01),
        "Chichester Harbour channel": (50.795, -0.905),
        "Southampton Water": (50.86, -1.37),
        "Portsmouth Harbour": (50.815, -1.105),
    }
    for name, (lat, lon) in land.items():
        e, n = wgs84_to_osgb(lat, lon)
        assert mask.is_land(e, n), name
    for name, (lat, lon) in water.items():
        e, n = wgs84_to_osgb(lat, lon)
        assert not mask.is_land(e, n), name


def _shore_mask() -> LandMask:
    """100 m grid, 60 x 60 cells, land along the south edge (rows 0-9)."""
    grid = np.zeros((60, 60), dtype=bool)
    grid[:10, :] = True
    return LandMask(grid=grid, cell_m=100.0)


def test_particles_driven_onshore_never_end_on_land() -> None:
    mask = _shore_mask()
    rng = np.random.default_rng(1)
    px = rng.uniform(500.0, 5500.0, 400)
    py = rng.uniform(1050.0, 3000.0, 400)
    contacts = 0
    for _ in range(50):
        dx = rng.normal(0.0, 60.0, px.size)
        dy = np.full(px.size, -700.0)  # strong onshore push each step
        px, py, contact = advance_particles(mask, px, py, dx, dy)
        contacts += int(contact.sum())
        assert not mask.land_at(px, py).any()
    assert px.size == 400
    assert contacts > 0


def test_masked_diffusion_does_not_cross_a_one_cell_spit() -> None:
    water = np.ones((30, 30), dtype=bool)
    water[:, 15] = False  # one-cell land spit splitting the basin
    values = np.zeros((30, 30))
    values[10:20, 12] = 1.0
    out = masked_diffusion(values, water, 400)
    assert abs(out.sum() - values.sum()) < 1e-9
    assert out[:, 16:].max() == 0.0
    assert out[:, 15].max() == 0.0


def test_field_does_not_reach_across_a_peninsula() -> None:
    grid = np.zeros((200, 200), dtype=bool)
    grid[:150, 100:103] = True  # 300 m wide peninsula from the south, 15 km long
    mask = LandMask(grid=grid, cell_m=100.0)
    xs = np.full(50, 9_850.0)  # 150 m west of the peninsula
    ys = np.full(50, 8_000.0)
    windows = _plan_windows(mask, xs, ys)
    assert windows
    total_east = 0.0
    for win in windows:
        for young in (np.ones(50, bool), np.zeros(50, bool)):
            f = _window_field(win, mask.cell_m, xs, ys, np.ones(50), young)[0]
            east = (np.arange(win.nx) + win.ix0) >= 103
            rows = (np.arange(win.ny) + win.iy0) < 140
            total_east += float(f[np.ix_(rows, east)].sum())
            assert f[~win.water].max(initial=0.0) == 0.0
    assert total_east == 0.0


def test_fallback_forcing_never_adds_tide_on_top_of_a_current() -> None:
    forcing = SourceForcing(
        u_cur=np.array([[0.2], [np.nan]]),
        v_cur=np.array([[0.0], [np.nan]]),
        u_wind=np.zeros((2, 1)),
        v_wind=np.zeros((2, 1)),
        tangent=np.array([[1.0, 0.0], [1.0, 0.0]]),
        gridded=None,
        tier="open_meteo",
        wind_factor=0.03,
    )
    t_s = 12.4206 / 4.0 * 3600.0  # near M2 peak flow
    u, v = forcing.velocity(np.zeros(2), np.zeros(2), np.array([0, 1]), 0, t_s)
    assert abs(u[0] - 0.2) < 1e-12  # current only
    assert abs(u[1]) > 0.3  # synthetic tide where no current exists


def test_amm15_regrid_preserves_uniform_current() -> None:
    lons = np.linspace(-2.0, -0.5, 50)
    lats = np.linspace(50.3, 51.0, 52)
    times = np.array([0.0, 3600.0])
    uo = np.full((2, lats.size, lons.size), 0.3, dtype=np.float32)
    vo = np.full((2, lats.size, lons.size), -0.1, dtype=np.float32)
    uo[:, :, :3] = np.nan  # land columns
    grid = regrid_lonlat_to_osgb(lons, lats, times, uo, vo)
    e, n = wgs84_to_osgb(50.65, -1.2)
    u, v = grid.sample(np.array([e]), np.array([n]), 1800.0)
    assert abs(u[0] - 0.3) < 1e-5
    assert abs(v[0] + 0.1) < 1e-5


def _read_leb128(buf: bytes, off: int) -> tuple[int, int]:
    value = shift = 0
    while True:
        byte = buf[off]
        off += 1
        value |= (byte & 0x7F) << shift
        if byte < 0x80:
            return value, off
        shift += 7


def _decode_field(files: dict[str, bytes]) -> tuple[dict, list[list[tuple]]]:
    """Reference decoder mirroring web/src/plumeField.ts."""
    raw = zlib.decompress(files["plume_field.bin"])
    head_len = struct.unpack("<I", raw[:4])[0]
    header = json.loads(raw[4 : 4 + head_len])
    idx_sec = raw[4 + head_len : 4 + head_len + header["index_bytes"]]
    pers_sec = raw[4 + head_len + header["index_bytes"] :]
    bact_sec = zlib.decompress(files["plume_field_bact.bin"])
    n_win = len(header["windows"])
    frames, io, vo = [], 0, 0
    levels, dec = header["q_levels"], header["log_decades"]
    while io < len(idx_sec):
        frame = []
        for _ in range(n_win):
            n_runs, io = _read_leb128(idx_sec, io)
            cells, start = [], 0
            for _ in range(n_runs):
                d, io = _read_leb128(idx_sec, io)
                ln, io = _read_leb128(idx_sec, io)
                start += d
                cells.extend(range(start, start + ln))
            qp = np.cumsum(np.frombuffer(pers_sec[vo : vo + len(cells)], np.uint8).astype(np.int8))
            qb = np.cumsum(np.frombuffer(bact_sec[vo : vo + len(cells)], np.uint8).astype(np.int8))
            vo += len(cells)

            def dq(q: np.ndarray, vmax: float) -> np.ndarray:
                return np.where(q > 0, vmax * 10 ** ((q - 1) / (levels - 1) * dec - dec), 0.0)

            frame.append((cells, dq(qp, header["v_max_pers"]), dq(qb, header["v_max_bact"])))
        frames.append(frame)
    return header, frames


def test_plume_field_encoding_round_trips() -> None:
    field_result = {
        "version": 3,
        "windows": [{"lon0": -1.0, "lat1": 51.0, "w": 10, "h": 10}],
        "v_max_pers": 2.0,
        "v_max_bact": 1.0,
        "log_decades": 2.5,
        "frames": [
            [
                (
                    np.array([5, 1, 2, 3, 42]),
                    np.array([2.0, 0.02, 0.5, 0.4, 1e-9], dtype=np.float32),
                    np.array([1.0, 0.5, 0.0, 0.0, 0.0], dtype=np.float32),
                )
            ],
            [(np.zeros(0, dtype=np.int64), np.zeros(0, np.float32), np.zeros(0, np.float32))],
        ],
    }
    files = encode_plume_field(field_result)
    assert set(files) == {"plume_field.bin", "plume_field_bact.bin"}
    header, frames = _decode_field(files)
    assert "frames" not in header and header["windows"][0]["w"] == 10
    cells, pers, bact = frames[0][0]
    assert cells == [1, 2, 3, 5]  # sorted runs; the 1e-9 value is below 2.5 decades and dropped
    assert abs(pers[3] - 2.0) < 1e-9
    for got, want in zip(pers[:3], [0.02, 0.5, 0.4], strict=True):
        assert abs(got - want) / want < 0.06  # ~10% quantisation steps
    assert abs(bact[0] - 0.5) / 0.5 < 0.06 and bact[1] == 0.0
    assert frames[1][0][0] == []


def test_particle_encoding_round_trips() -> None:
    from csodata.analytics.coastal_plume import encode_particles

    raw = zlib.decompress(encode_particles([[[-1.2345, 50.5, 1], [-1.0, 50.25, 0]], []]))
    n = struct.unpack("<I", raw[:4])[0]
    assert n == 2
    lon = np.frombuffer(raw[4 : 4 + 4 * n], "<i4") / 1e4
    rm = np.frombuffer(raw[4 + 8 * n : 4 + 9 * n], np.uint8)
    assert lon.tolist() == [-1.2345, -1.0] and rm.tolist() == [1, 0]
    assert struct.unpack("<I", raw[4 + 9 * n : 8 + 9 * n])[0] == 0


def test_cropped_diffusion_matches_full_window() -> None:
    from csodata.analytics.coastal_plume import _diffuse_cropped

    rng = np.random.default_rng(3)
    water = rng.random((80, 90)) > 0.15
    rows = rng.integers(30, 45, 40)
    cols = rng.integers(35, 50, 40)
    keep = water[rows, cols]
    rows, cols = rows[keep], cols[keep]
    masses = rng.random((2, rows.size))
    full = np.zeros((2, 80, 90))
    for k in range(2):
        np.add.at(full[k], (rows, cols), masses[k])
    expected = masked_diffusion(full, water, 12)
    part, (sy, sx) = _diffuse_cropped(rows, cols, masses, water, 12)
    got = np.zeros_like(expected)
    got[:, sy, sx] = part
    assert np.allclose(got, expected)


def test_amm15_hourly_cache_downloads_only_missing_hours(tmp_path: Path) -> None:
    from csodata.analytics.marine_forcing import fetch_amm15_currents

    lons = np.linspace(-2.0, -0.5, 30)
    lats = np.linspace(50.3, 51.0, 30)
    requested: list[tuple[datetime, datetime]] = []

    def fake_opener(start: datetime, end: datetime):
        requested.append((start, end))
        n = int((end - start).total_seconds() // 3600) + 1
        times = np.array([start.timestamp() + 3600.0 * k for k in range(n)])
        uo = np.full((n, lats.size, lons.size), 0.25, dtype=np.float32)
        vo = np.full((n, lats.size, lons.size), -0.05, dtype=np.float32)
        return lons, lats, times, uo, vo

    t0 = datetime(2026, 12, 18, 0, tzinfo=UTC)
    now = t0 + timedelta(hours=80)
    cache = tmp_path / "amm15"
    grid, reason = fetch_amm15_currents(t0, t0 + timedelta(hours=5), cache, now=now, opener=fake_opener)
    assert grid is not None and grid.u.shape[0] == 6
    assert len(requested) == 1 and "6 hours downloaded" in reason

    # Same window again: everything comes from the cache.
    requested.clear()
    _, reason = fetch_amm15_currents(t0, t0 + timedelta(hours=5), cache, now=now, opener=fake_opener)
    assert requested == [] and "0 hours downloaded" in reason

    # Window moves on two hours: only the two new hours are fetched.
    _, reason = fetch_amm15_currents(
        t0 + timedelta(hours=2), t0 + timedelta(hours=7), cache, now=now, opener=fake_opener
    )
    assert requested == [(t0 + timedelta(hours=6), t0 + timedelta(hours=7))]

    e, n = wgs84_to_osgb(50.65, -1.2)
    u, v = grid.sample(np.array([e]), np.array([n]), t0.timestamp() + 1800.0)
    assert abs(u[0] - 0.25) < 1e-3 and abs(v[0] + 0.05) < 1e-3  # stored as int16 mm/s


def test_field_pixels_have_no_gap_where_tiles_meet() -> None:
    from csodata.analytics.coastal_plume import FIELD_TILE_M, _plan_windows, _prepare_window_pixels

    # Open water around the join of four tiles at (300 km E, 100 km N).
    mask = LandMask(grid=np.zeros((2000, 4000), dtype=bool), cell_m=100.0)
    join_e, join_n = 6 * FIELD_TILE_M, 2 * FIELD_TILE_M
    off = np.array([-500.0, 500.0])
    windows = _plan_windows(mask, join_e + np.tile(off, 2), join_n + np.repeat(off, 2))
    assert len(windows) == 4
    drawn: dict[tuple[int, int], int] = {}
    for win in windows:
        _prepare_window_pixels(win, mask.cell_m)
        rows, cols = np.nonzero(win.pixel_cell.reshape(win.height, win.width) >= 0)
        for r, c in zip(rows, cols, strict=True):
            key = (round(win.lon0 / 0.0015) + int(c), round(win.lat1 / 0.0009) - int(r))
            drawn[key] = drawn.get(key, 0) + 1
    from csodata.geo import osgb_to_wgs84

    lat, lon = osgb_to_wgs84(join_e, join_n)
    assert lat is not None and lon is not None
    cx, cy = int(lon // 0.0015), int(-(-lat // 0.0009))
    near = [drawn.get((cx + i, cy + j), 0) for i in range(-12, 13) for j in range(-12, 13)]
    assert near == [1] * len(near)  # each pixel drawn once, by exactly one tile


def test_receptor_kernel_matches_the_plume_field() -> None:
    from csodata.analytics.coastal_plume import _add_receptor_loads, _receptor_kernel

    rng = np.random.default_rng(5)
    grid = np.zeros((300, 300), dtype=bool)
    grid[:100, :] = True  # shore along the south
    grid[100:130, 150:152] = True  # a spit beside the receptors
    grid[rng.integers(100, 140, 60), rng.integers(100, 200, 60)] = True  # ragged shallows
    mask = LandMask(grid=grid, cell_m=100.0)
    xs = rng.uniform(11_000.0, 19_000.0, 3000)
    ys = rng.uniform(10_000.0, 16_000.0, 3000)
    keep = ~mask.land_at(xs, ys)
    xs, ys = xs[keep], ys[keep]
    masses = rng.random(xs.size)
    ages = rng.uniform(0.5, 12.0, xs.size)
    src = rng.integers(0, 3, xs.size)
    (win,) = _plan_windows(mask, xs, ys)
    field = _window_field(win, mask.cell_m, xs, ys, masses, ages < 6.0)[0]

    # Odd and even rows and columns: the old-particle field is computed on 2x2 blocks.
    cells = [(131, 148), (131, 153), (120, 160), (125, 145)]
    cells = [c for c in cells if not grid[c]]
    assert len(cells) >= 3
    loads = np.zeros((len(cells), 3))
    _add_receptor_loads(
        loads, [_receptor_kernel(mask, *c) for c in cells], mask.cell_m, xs, ys, ages, src, masses
    )
    expected = [field[r - win.iy0, c - win.ix0] for r, c in cells]
    assert min(expected) > 0.0
    assert np.allclose(loads.sum(axis=1), expected, rtol=1e-9)


def test_receptor_index_is_stable_between_seeds(tmp_path: Path) -> None:
    """Extra particles near a water cut seed noise without adding any to the map."""
    t0 = datetime(2026, 12, 19, 0, 0, tzinfo=UTC)
    n_hours, spill_hours = 13, 5
    map_counts: set[int] = set()
    riv_res = RiverTransportResult(
        timestamps=[(t0 + timedelta(hours=i)).isoformat() for i in range(n_hours)],
        reach_bact={},
        reach_pers={},
        reach_spillers={},
        reach_cum_pers={},
        reach_contributors={},
        mouth_fluxes={},
        annual_2025={},
        top_basins=[],
        gauges_matched=0,
        events_modeled=1,
    )
    with LakehouseStore(tmp_path) as store:
        for uid, easting, northing, water in (
            ("coast:spill", 464900.0, 97800.0, None),
            ("coast:water", 464800.0, 98200.0, "Southsea East"),
        ):
            store.upsert_assets(
                [
                    Asset(
                        asset_uid=uid,
                        company="southern_water",
                        source_asset_id=uid,
                        site_name=uid,
                        lat=50.78,
                        lon=-1.08 if water else -1.056,
                        osgb_easting=easting,
                        osgb_northing=northing,
                        hydro_receptor_class="coastal_sea",
                        hydro_routing_eligible=False,
                        bathing_water_name=water,
                    )
                ]
            )
        store.upsert_spill_events(
            [
                SpillEvent(
                    event_uid="ev",
                    asset_uid="coast:spill",
                    start_utc=t0,
                    end_utc=t0 + timedelta(hours=spill_hours),
                    duration_mins=spill_hours * 60.0,
                )
            ]
        )
        mask = build_gb_land_mask(store)

        def index(seed: int, **kwargs: int) -> float:
            res = simulate_coastal_plumes(
                store, riv_res, fetch_live_marine=False, land_mask=mask, seed=seed, **kwargs
            )
            map_counts.add(len(res["particle_frames"][-1]))
            (water,) = res["bathing_water_attribution"]
            assert water["top_sources"] == ["coast:spill"]
            return water["total_exposure"]

        few = np.array(
            [index(s, receptor_particles_per_source_hour=PARTICLES_PER_SOURCE_HOUR) for s in range(6)]
        )
        many = np.array([index(s) for s in range(6)])
        assert index(0) == many[0]  # one seed gives one answer

    assert len(map_counts) == 1  # the extra particles are not drawn
    assert many.max() / many.min() - 1.0 < 0.25
    assert many.std() / many.mean() < 0.6 * few.std() / few.mean()
    assert abs(many.mean() / few.mean() - 1.0) < 0.25  # less noise, same quantity
