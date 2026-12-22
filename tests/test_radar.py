"""Met Office radar: hourly averaging, missing data, caching and the packed map layer."""

import io
import json
import zlib
from datetime import UTC, datetime, timedelta

import h5py
import httpx
import numpy as np
import pytest
from pyproj import Transformer

from csodata.ingest import radar
from csodata.ingest.radar import (
    GRID_H,
    GRID_W,
    NODATA_CODE,
    RainHour,
    encode_rain_radar,
    hour_from_scans,
    pack_mm,
    read_scan,
    sync_radar_hours,
    unpack_mm,
)

T0 = datetime(2026, 12, 22, 12, tzinfo=UTC)
W, H, X0, Y1 = 60, 60, 400_000.0, 220_000.0


def cell_of(x: float, y: float) -> tuple[int, int]:
    lon, lat = Transformer.from_crs(27700, 4326, always_xy=True).transform(x, y)
    return int((radar.LAT1 - lat) / radar.DLAT), int((lon - radar.LON0) / radar.DLON)


def scan(rate: float | np.ndarray, nodata_rows: int = 0) -> bytes:
    """A small ODIM file, 60 x 60 km, in the layout the Met Office publishes."""
    data = np.broadcast_to(np.asarray(rate, dtype=np.float32), (H, W)).copy()
    data[:nodata_rows] = -1.0
    lon, lat = Transformer.from_crs(27700, 4326, always_xy=True).transform(X0, Y1)
    buf = io.BytesIO()
    with h5py.File(buf, "w") as f:
        f["dataset1/data1/data"] = data
        f.create_group("dataset1/data1/what").attrs.update(
            quantity=np.bytes_("RATE"), gain=1.0, offset=0.0, nodata=-1.0, undetect=0.0
        )
        f.create_group("where").attrs.update(UL_lon=lon, UL_lat=lat, xscale=1000.0, yscale=1000.0)
    return buf.getvalue()


def test_scan_is_placed_from_the_file_corner():
    _, geom = read_scan(scan(1.0))
    assert (geom.x0, geom.y1, geom.cell_m) == (X0, Y1, 1000.0)


def test_rain_lands_in_the_right_cell():
    field = np.zeros((H, W), dtype=np.float32)
    field[28:33, 38:43] = 25.0  # a shower centred at 440.5 km E, 189.5 km N
    hour = hour_from_scans([scan(field)] * 4)
    r, c = np.unravel_index(np.nanargmax(hour.mm), hour.mm.shape)
    want = cell_of(440_500, 189_500)
    assert abs(r - want[0]) <= 1 and abs(c - want[1]) <= 1


def test_hour_is_the_mean_of_its_scans():
    hour = hour_from_scans([scan(0.0), scan(2.0), scan(4.0), scan(2.0)])
    assert hour.scans == 4
    assert hour.mm[cell_of(430_500, 190_500)] == pytest.approx(2.0)


def test_no_data_is_never_dry():
    hour = hour_from_scans([scan(0.0, nodata_rows=30)] * 4)
    assert np.isnan(hour.mm[cell_of(430_500, 205_500)])  # inside the no-data rows
    assert hour.mm[cell_of(430_500, 175_500)] == 0.0  # seen by the radar, and dry
    assert np.isnan(hour.mm[0, 0])  # outside the composite


def test_an_hour_needs_three_readable_scans():
    assert hour_from_scans([scan(1.0)] * 3).scans == 3
    assert hour_from_scans([scan(1.0)] * 2) is None
    assert hour_from_scans([scan(1.0), scan(1.0), b"not a radar file"]) is None


@pytest.mark.parametrize("levels", radar.LEVEL_CHOICES)
def test_packed_values_round_trip(levels):
    mm = np.array([0.0, 0.04, 0.1, 0.5, 2.0, 5.0, 40.0, 500.0, np.nan], dtype=np.float32)
    codes = pack_mm(mm, levels)
    assert codes[0] == codes[1] == 0
    assert codes[-1] == NODATA_CODE and codes[:-1].max() < levels
    back = unpack_mm(codes, levels)
    half_step = (radar.MM_MAX / radar.MM_MIN) ** (0.5 / (levels - 2))
    assert np.all(back[2:7] / mm[2:7] <= half_step * 1.001)
    assert np.all(mm[2:7] / back[2:7] <= half_step * 1.001)
    assert back[7] == pytest.approx(radar.MM_MAX)
    assert np.isnan(back[-1])


def decode(raw: bytes) -> tuple[dict, np.ndarray]:
    data = zlib.decompress(raw)
    n = int.from_bytes(data[:4], "little")
    head = json.loads(data[4 : 4 + n])
    codes = np.frombuffer(data[4 + n :], np.uint8).reshape(-1, head["h"], head["w"])
    return head, codes


def test_missing_hour_is_flagged_and_blank():
    stamps = [(T0 + timedelta(hours=i)).isoformat() for i in range(2)]
    dry = RainHour(np.zeros((GRID_H, GRID_W), np.float32), 4)
    head, codes = decode(encode_rain_radar(stamps, {T0: dry}))
    assert head["timestamps"] == stamps
    assert head["scans"] == [4, 0]
    assert (codes[0] == 0).all() and (codes[1] == NODATA_CODE).all()


def test_file_uses_fewer_levels_to_stay_inside_the_limit(monkeypatch):
    rng = np.random.default_rng(1)
    hour = RainHour(rng.lognormal(0, 1, (GRID_H, GRID_W)).astype(np.float32), 4)
    full = encode_rain_radar([T0.isoformat()], {T0: hour})
    assert decode(full)[0]["levels"] == 128
    monkeypatch.setattr(radar, "MAX_MAP_BYTES", len(full) - 1)
    smaller = encode_rain_radar([T0.isoformat()], {T0: hour})
    assert decode(smaller)[0]["levels"] < 128 and len(smaller) < len(full)


async def test_cache_fetches_each_full_hour_once(tmp_path):
    calls: list[str] = []
    late = radar.scan_key(T0)  # the last scan of the newest hour is not out yet
    published = {"late": False}

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req.url.path)
        if req.url.path.endswith(late) and not published["late"]:
            return httpx.Response(404)
        return httpx.Response(200, content=scan(1.0))

    ends = [T0 - timedelta(hours=1), T0, T0 + timedelta(hours=1)]
    now = T0 + timedelta(minutes=5)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        hours, fetched = await sync_radar_hours(client, ends, tmp_path, now)
        assert fetched == 2 and set(hours) == set(ends[:2])  # the future hour is not asked for
        assert hours[T0].scans == 3

        calls.clear()
        published["late"] = True
        hours, fetched = await sync_radar_hours(client, ends, tmp_path, now)
        assert fetched == 1 and len(calls) == 4  # only the incomplete hour again
        assert hours[T0].scans == 4

        calls.clear()
        _, fetched = await sync_radar_hours(client, ends, tmp_path, now)
        assert fetched == 0 and not calls


async def test_failed_refresh_keeps_the_cached_hour(tmp_path):
    ok = httpx.MockTransport(
        lambda r: httpx.Response(404)
        if r.url.path.endswith(radar.scan_key(T0))
        else httpx.Response(200, content=scan(1.0))
    )
    async with httpx.AsyncClient(transport=ok) as client:
        await sync_radar_hours(client, [T0], tmp_path, T0)
    down = httpx.MockTransport(lambda r: httpx.Response(503))
    async with httpx.AsyncClient(transport=down) as client:
        hours, fetched = await sync_radar_hours(client, [T0], tmp_path, T0)
    assert fetched == 0 and hours[T0].scans == 3
