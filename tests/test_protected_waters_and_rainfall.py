"""Tests for Met Office UK annual rainfall, protected waters retrofit, and GeoJSON export."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
import respx
from typer.testing import CliRunner

from csodata.cli import app
from csodata.export.entity_index import build_entity_index
from csodata.export.web_bundle import build_ea_trends, export_web_bundles
from csodata.ingest import adapters, bathing_waters
from csodata.ingest.bathing_waters import OfficialWaters
from csodata.ingest.ea_registry import apply_ea_crosswalk
from csodata.ingest.environment import (
    EA_BWQ_ROOT,
    MET_OFFICE_UK_RAINFALL_URL,
    NRW_BWQ_ROOT,
    parse_met_office_uk_rainfall_txt,
)
from csodata.ingest.protected_waters import (
    build_protected_waters_geojson,
    retrofit_bathing_waters_by_proximity,
)
from csodata.schema import Asset, EAAnnualReturn, MonitorObservation, StatusCode
from csodata.storage import LakehouseStore


def test_parse_met_office_uk_rainfall_txt_computes_1991_2020_lta() -> None:
    lines = [
        "UK areal series, started 1836",
        "year   jan   feb   ann",
    ]
    # 1991-2020: 30 years each with 1000.0 mm -> LTA = 1000.0
    for yr in range(1991, 2021):
        lines.append(f"{yr}  90.0  80.0  1000.0")
    lines.append("2023  100.0  90.0  1200.0")
    lines.append("2024  110.0  95.0  1100.0")
    lines.append("2025   80.0  70.0   900.0")
    lines.append("2026   80.0  ---    ---")

    rows = parse_met_office_uk_rainfall_txt("\n".join(lines), from_year=2020)
    by_yr = {r["year"]: r for r in rows}
    assert set(by_yr.keys()) == {2020, 2023, 2024, 2025}
    assert by_yr[2023]["lta_mm"] == 1000.0
    assert by_yr[2023]["pct_of_lta_1991_2020"] == 120.0
    assert by_yr[2025]["pct_of_lta_1991_2020"] == 90.0


def test_ea_crosswalk_carries_forward_bathing_and_proximity_retrofit(tmp_path: Path) -> None:
    with LakehouseStore(tmp_path) as store:
        store.upsert_assets(
            [
                Asset(
                    asset_uid="sw:A1",
                    company="southern_water",
                    source_asset_id="A1",
                    site_name="Outfall A1",
                    lat=50.79,
                    lon=-1.09,
                ),
                Asset(
                    asset_uid="ww:W1",
                    company="welsh_water",
                    source_asset_id="W1",
                    site_name="Welsh Coastal W1",
                    lat=51.61,
                    lon=-3.95,
                    water_type="coastal",
                    hydro_receptor_class="coastal_sea",
                ),
            ]
        )
        # 2023 has bathing_water, 2025 omits it -> should carry forward
        store.upsert_ea_annual_returns(
            [
                EAAnnualReturn(
                    unique_id="A1",
                    annual_return_year=2023,
                    water_company_name="Southern Water",
                    bathing_water="Southsea East",
                    counted_spills_12_24hr=5,
                    total_duration_hrs=10.0,
                ),
                EAAnnualReturn(
                    unique_id="A1",
                    annual_return_year=2025,
                    water_company_name="Southern Water",
                    bathing_water=None,
                    counted_spills_12_24hr=3,
                    total_duration_hrs=6.0,
                ),
            ]
        )
        apply_ea_crosswalk(store)
        a1 = store.query_df(
            "SELECT bathing_water_name FROM assets WHERE asset_uid = 'sw:A1'"
        ).to_dicts()[0]
        assert a1["bathing_water_name"] == "Southsea East"

        # Proximity retrofit for Welsh asset
        bw_catalog = [
            {
                "id": "ukw-001",
                "kind": "bathing",
                "name": "Swansea Bay",
                "lat": 51.612,
                "lon": -3.952,
                "classification": "Good",
                "country": "Wales",
            }
        ]
        n = retrofit_bathing_waters_by_proximity(store, OfficialWaters(bw_catalog), max_km=2.0)
        assert n == 1
        w1 = store.query_df(
            "SELECT bathing_water_name, water_type FROM assets WHERE asset_uid = 'ww:W1'"
        ).to_dicts()[0]
        assert w1["bathing_water_name"] == "Swansea Bay"
        assert w1["water_type"] == "coastal"


def test_protected_waters_geojson_dedup_shellfish_and_export(tmp_path: Path) -> None:
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    (cache_dir / "met_office_uk_rainfall.json").write_text(
        json.dumps(
            [
                {
                    "year": 2025,
                    "rainfall_mm": 900.0,
                    "lta_mm": 1000.0,
                    "pct_of_lta_1991_2020": 90.0,
                    "source": "Met Office HadUK-Grid (UK annual)",
                }
            ]
        ),
        encoding="utf-8",
    )
    (cache_dir / "protected_waters.json").write_text(
        json.dumps(
            [
                {
                    "id": "ukbw-1",
                    "kind": "bathing",
                    "name": "Southsea East",
                    "lat": 50.78,
                    "lon": -1.08,
                    "classification": "Excellent",
                    "country": "England",
                    "source": "EA Bathing Water Quality API",
                }
            ]
        ),
        encoding="utf-8",
    )

    now = datetime(2026, 12, 20, 10, 0, tzinfo=UTC)
    with LakehouseStore(tmp_path) as store:
        store.upsert_assets(
            [
                Asset(
                    asset_uid="uu:S1",
                    company="united_utilities",
                    source_asset_id="S1",
                    site_name="Solway 1",
                    lat=54.85,
                    lon=-3.40,
                    shellfish_water_name="SOLWAY",
                    ea_latest_year=2025,
                    ea_latest_spills=10,
                    ea_latest_hours=20.0,
                ),
                Asset(
                    asset_uid="uu:S2",
                    company="united_utilities",
                    source_asset_id="S2",
                    site_name="Solway 2",
                    lat=54.87,
                    lon=-3.42,
                    shellfish_water_name="Solway",
                    ea_latest_year=2025,
                    ea_latest_spills=5,
                    ea_latest_hours=12.5,
                ),
            ]
        )
        store.insert_observations(
            [
                MonitorObservation(
                    asset_uid="uu:S1",
                    observed_at_utc=now,
                    status_code=StatusCode.DISCHARGING,
                    snapshot_id="snap1",
                ),
                MonitorObservation(
                    asset_uid="uu:S2",
                    observed_at_utc=now,
                    status_code=StatusCode.NOT_DISCHARGING,
                    snapshot_id="snap1",
                ),
            ]
        )
        store.upsert_ea_annual_returns(
            [
                EAAnnualReturn(
                    unique_id="S1",
                    annual_return_year=2025,
                    water_company_name="United Utilities",
                    counted_spills_12_24hr=10,
                    total_duration_hrs=20.0,
                )
            ]
        )

        geo = build_protected_waters_geojson(store)
        feats = geo["features"]
        sf = [f for f in feats if f["properties"]["kind"] == "shellfish"]
        assert len(sf) == 1
        assert sf[0]["properties"]["name"] == "Solway"
        assert sf[0]["properties"]["outfalls"] == 2
        assert sf[0]["properties"]["discharging"] == 1
        assert sf[0]["properties"]["spills_2025"] == 15
        assert sf[0]["properties"]["hours_2025"] == 32.5

        trends = build_ea_trends(store)
        assert len(trends["uk_rainfall_by_year"]) == 1
        assert trends["uk_rainfall_by_year"][0]["pct_of_lta_1991_2020"] == 90.0

        out_dir = tmp_path / "web_out"
        outputs = export_web_bundles(store, out_dir=out_dir)
        assert "protected_waters_geojson" in outputs
        assert (out_dir / "protected_waters.geojson").exists()


def test_rainfall_is_exported_without_a_synced_copy(tmp_path: Path) -> None:
    """The packaged figures fill in when the Met Office has never answered."""
    with LakehouseStore(tmp_path) as store:
        rows = build_ea_trends(store)["uk_rainfall_by_year"]
    assert [r["year"] for r in rows] == [2020, 2021, 2022, 2023, 2024, 2025]
    for r in rows:
        assert r["pct_of_lta_1991_2020"] == round(r["rainfall_mm"] / r["lta_mm"] * 100, 1)

    # A synced copy wins. An empty or broken one does not.
    synced = tmp_path / "cache" / "met_office_uk_rainfall.json"
    synced.parent.mkdir(parents=True, exist_ok=True)
    packaged = [r["year"] for r in rows]
    for text, years in (
        ('{"fetched_at": "2031-01-05T09:00:00+00:00", "rows": [{"year": 2030}]}', [2030]),
        ('[{"year": 2030}]', [2030]),
        ('{"rows": []}', packaged),
        ("[]", packaged),
        ("{", packaged),
    ):
        synced.write_text(text, encoding="utf-8")
        with LakehouseStore(tmp_path) as store:
            assert [r["year"] for r in build_ea_trends(store)["uk_rainfall_by_year"]] == years


def test_recent_48h_anchored_to_observed_at_not_wall_clock(tmp_path: Path) -> None:
    """Historical snapshots must classify recent_48h relative to observed_at_utc, not now()."""
    obs_time = datetime(2025, 1, 10, 12, 0, tzinfo=UTC)
    ended_32h_prior = datetime(2025, 1, 9, 4, 0, tzinfo=UTC)
    ended_60h_prior = datetime(2025, 1, 8, 0, 0, tzinfo=UTC)

    with LakehouseStore(tmp_path) as store:
        store.upsert_assets(
            [
                Asset(
                    asset_uid="sev:RECENT",
                    company="severn_trent",
                    source_asset_id="RECENT",
                    site_name="Recent CSO",
                    lat=52.6,
                    lon=-1.8,
                    bathing_water_name="Test Beach",
                    constituency="Test Const",
                ),
                Asset(
                    asset_uid="sev:OLD",
                    company="severn_trent",
                    source_asset_id="OLD",
                    site_name="Old CSO",
                    lat=52.61,
                    lon=-1.81,
                    bathing_water_name="Test Beach",
                    constituency="Test Const",
                ),
            ]
        )
        store.insert_observations(
            [
                MonitorObservation(
                    asset_uid="sev:RECENT",
                    observed_at_utc=obs_time,
                    status_code=StatusCode.NOT_DISCHARGING,
                    latest_event_end_utc=ended_32h_prior,
                    snapshot_id="snap_hist",
                ),
                MonitorObservation(
                    asset_uid="sev:OLD",
                    observed_at_utc=obs_time,
                    status_code=StatusCode.NOT_DISCHARGING,
                    latest_event_end_utc=ended_60h_prior,
                    snapshot_id="snap_hist",
                ),
            ]
        )

        out_dir = tmp_path / "web_out"
        export_web_bundles(store, out_dir=out_dir)
        gj = json.loads((out_dir / "uk_outfalls.geojson").read_text(encoding="utf-8"))
        by_id = {f["properties"]["id"]: f["properties"]["s"] for f in gj["features"]}
        assert by_id["RECENT"] == "recent_48h"
        assert by_id["OLD"] == "not_discharging"

        summary = json.loads((out_dir / "summary_stats.json").read_text(encoding="utf-8"))
        assert summary["total_recent_48h"] == 1

        eidx = build_entity_index(store)
        const = [e for e in eidx["entities"]["constituency"] if e["name"] == "Test Const"][0]
        assert const["recent_48h"] == 1

        pw = build_protected_waters_geojson(store)
        bw = [f for f in pw["features"] if f["properties"]["name"] == "Test Beach"][0]
        assert bw["properties"]["recent_48h"] == 1


def _official_list(*waters: tuple[str, float, float, str]) -> httpx.Response:
    """The parts of an official bathing water list that are read. England and Wales use one format."""
    items = [
        {
            "eubwidNotation": f"ukx-{i}",
            "name": {"_value": name},
            "samplingPoint": {"lat": lat, "long": lon},
            "latestComplianceAssessment": {"complianceClassification": {"name": {"_value": grade}}},
        }
        for i, (name, lat, lon, grade) in enumerate(waters)
    ]
    return httpx.Response(200, json={"result": {"items": items}})


def _met_office(last_year: int) -> httpx.Response:
    lines = ["year   jan   ann", *(f"{y}  90.0  1000.0" for y in range(1991, last_year + 1))]
    # A part year has no annual figure.
    return httpx.Response(200, text="\n".join([*lines, f"{last_year + 1}  80.0"]))


WELSH_WATERS = (
    ("Marine Lake, Rhyl", 53.3129, -3.5009, "Good"),
    ("Kinmel Bay (Sandy Cove)", 53.3165, -3.5256, "Good"),
    ("Watch House Bay", 51.388, -3.286, "Poor"),
)
WATERS = (("Southsea East", 50.78, -1.08, "Excellent"), ("Sandy Lane, Chester", 53.1866, -2.8848, "Poor"))


def _sync(root: Path) -> tuple[int, str]:
    result = CliRunner().invoke(
        app, ["sync-protected-waters", "--max-age-hours", "24", "--data-dir", str(root)]
    )
    return result.exit_code, " ".join(result.output.split())


def _beaches(root: Path) -> dict[str, dict]:
    with LakehouseStore(root) as store:
        index = build_entity_index(store)
    return {e["name"]: e for e in index["entities"]["beach"]}


@pytest.fixture
def lakehouse(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Two monitors as a fresh build has them: one bathing water recorded, one not."""

    async def _no_wait(_s: float) -> None:
        return None

    monkeypatch.setattr(adapters.asyncio, "sleep", _no_wait)
    with LakehouseStore(tmp_path) as store:
        store.upsert_assets(
            [
                Asset(
                    asset_uid="southern_water:A1",
                    company="southern_water",
                    source_asset_id="A1",
                    site_name="Outfall A1",
                    lat=50.79,
                    lon=-1.09,
                    bathing_water_name="Southsea East",
                ),
                Asset(
                    asset_uid="welsh_water:DCWW332",
                    company="welsh_water",
                    source_asset_id="DCWW332",
                    site_name="Sandy Lane",
                    lat=53.187,
                    lon=-2.886,
                ),
            ]
        )
    return tmp_path


@respx.mock
def test_sync_grades_bathing_waters_and_asks_once_a_day(lakehouse: Path) -> None:
    ea = respx.get(EA_BWQ_ROOT).mock(return_value=_official_list(*WATERS))
    nrw = respx.get(NRW_BWQ_ROOT).mock(return_value=_official_list(*WELSH_WATERS))
    met = respx.get(MET_OFFICE_UK_RAINFALL_URL).mock(return_value=_met_office(2026))
    for _build in range(3):
        code, _ = _sync(lakehouse)
        assert code == 0
    assert (ea.call_count, nrw.call_count, met.call_count) == (1, 1, 1)

    beaches = _beaches(lakehouse)
    assert {n: b["classification"] for n, b in beaches.items()} == {
        "Southsea East": "Excellent",
        "Sandy Lane, Chester": "Poor",
    }
    # Chester is in England, though the monitors near it belong to Welsh Water.
    assert beaches["Sandy Lane, Chester"]["country"] == "England"

    # The fetched rainfall replaces the packaged years, so a new year needs no release.
    with LakehouseStore(lakehouse) as store:
        years = [r["year"] for r in build_ea_trends(store)["uk_rainfall_by_year"]]
    assert years == [2020, 2021, 2022, 2023, 2024, 2025, 2026]


def test_map_counts_a_monitor_towards_every_water_its_record_names(tmp_path: Path) -> None:
    """Official waters must not read "0 monitors" because a record names two waters."""
    now = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)
    names = {"A1": "Southsea East; Eastney", "A2": "Southsea East"}
    with LakehouseStore(tmp_path) as store:
        store.upsert_assets(
            [
                Asset(
                    asset_uid=f"southern_water:{uid}",
                    company="southern_water",
                    source_asset_id=uid,
                    site_name=uid,
                    lat=50.79,
                    lon=-1.09,
                    bathing_water_name=name,
                    shellfish_water_name="Langstone Harbour; Portsmouth Harbour",
                )
                for uid, name in names.items()
            ]
        )
        store.insert_observations(
            [
                MonitorObservation(
                    asset_uid=f"southern_water:{uid}",
                    observed_at_utc=now,
                    status_code=StatusCode.DISCHARGING,
                    snapshot_id="s",
                )
                for uid in names
            ]
        )
        official = {"name": "Southsea East", "lat": 50.78, "lon": -1.08, "classification": "Sufficient"}
        waters = OfficialWaters([official])
        features = build_protected_waters_geojson(store, waters)["features"]
        pages = build_entity_index(store, waters)["entities"]

    on_map = {f["properties"]["name"]: f["properties"] for f in features}
    assert {n: (p["outfalls"], p["discharging"], p["classification"]) for n, p in on_map.items()} == {
        "Southsea East": (2, 2, "Sufficient"),
        "Eastney": (1, 1, "Designated"),
        "Langstone Harbour": (2, 2, "Shellfish water"),
        "Portsmouth Harbour": (2, 2, "Shellfish water"),
    }
    # The place pages count the same monitors.
    for e in pages["beach"] + pages["shellfish"]:
        assert (e["assets"], e["discharging"]) == (on_map[e["name"]]["outfalls"], on_map[e["name"]]["discharging"])


@respx.mock
def test_failed_sync_uses_the_last_copy_and_exits_1(lakehouse: Path) -> None:
    cache = lakehouse / "cache"
    cache.mkdir()
    held = [
        {"id": "ukx-0", "name": n, "lat": lat, "lon": lon, "classification": g, "country": "England"}
        for n, lat, lon, g in WATERS
    ]
    (cache / "protected_waters.json").write_text(
        json.dumps(
            {"fetched_at": "2026-12-01T09:00:00+00:00", "asked_at": "2026-12-01T09:00:00+00:00", "rows": held}
        ),
        encoding="utf-8",
    )
    ea = respx.get(EA_BWQ_ROOT).mock(return_value=httpx.Response(429))
    respx.get(NRW_BWQ_ROOT).mock(return_value=_official_list(*WELSH_WATERS))
    respx.get(MET_OFFICE_UK_RAINFALL_URL).mock(return_value=_met_office(2025))

    code, output = _sync(lakehouse)
    assert code == 1
    assert "failed (HTTP 429)" in output and "2 rows, fetched 2026-12-01 09:00 UTC" in output
    assert _beaches(lakehouse)["Sandy Lane, Chester"]["classification"] == "Poor"

    # Later builds that day warn again, without asking again.
    asked = ea.call_count
    assert _sync(lakehouse)[0] == 1
    assert ea.call_count == asked


@respx.mock
def test_failed_sync_with_no_copy_still_exports(lakehouse: Path) -> None:
    ea = respx.get(EA_BWQ_ROOT).mock(return_value=httpx.Response(429))
    respx.get(NRW_BWQ_ROOT).mock(return_value=httpx.Response(503))
    respx.get(MET_OFFICE_UK_RAINFALL_URL).mock(side_effect=httpx.ConnectError("refused"))
    code, output = _sync(lakehouse)
    assert code == 1
    assert output.count("No copy held") == 3

    with LakehouseStore(lakehouse) as store:
        export_web_bundles(store, out_dir=lakehouse / "web")
        assert len(build_ea_trends(store)["uk_rainfall_by_year"]) == 6
    index = json.loads((lakehouse / "web" / "entity_index.json").read_text(encoding="utf-8"))
    assert [(b["name"], "classification" in b) for b in index["entities"]["beach"]] == [("Southsea East", False)]

    # With no grades to show, the next build asks again.
    asked = ea.call_count
    _sync(lakehouse)
    assert ea.call_count > asked


@respx.mock
def test_packaged_grades_are_used_when_both_sources_refuse_and_none_is_held(
    lakehouse: Path, no_packaged_bathing_waters: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(bathing_waters, "PACKAGED_DIR", no_packaged_bathing_waters)
    ea = respx.get(EA_BWQ_ROOT).mock(return_value=httpx.Response(429))
    nrw = respx.get(NRW_BWQ_ROOT).mock(return_value=httpx.Response(429))
    respx.get(MET_OFFICE_UK_RAINFALL_URL).mock(return_value=_met_office(2025))

    code, output = _sync(lakehouse)
    assert code == 1
    assert output.count("failed (HTTP 429)") == 2 and "No copy held" not in output
    southsea = _beaches(lakehouse)["Southsea East"]
    assert southsea["classification"] and southsea["classification_year"] >= 2026

    # The refusal is remembered, so later builds that day warn without asking.
    asked = (ea.call_count, nrw.call_count)
    assert _sync(lakehouse)[0] == 1
    assert (ea.call_count, nrw.call_count) == asked


def test_packaged_lists_are_whole_dated_and_credited(no_packaged_bathing_waters: Path) -> None:
    for lst, fewest in ((bathing_waters.ENGLAND, 400), (bathing_waters.WALES, 100)):
        stored = json.loads((no_packaged_bathing_waters / lst.packaged_file).read_text(encoding="utf-8"))
        assert stored["credit"] == lst.credit and "Open Government Licence" in stored["licence"]
        assert datetime.fromisoformat(stored["fetched_at"]).tzinfo
        rows = stored["rows"]
        assert len({r["id"] for r in rows}) == len(rows) >= fewest
        assert all(r["classification"] and r["classification_year"] for r in rows)
        assert {r["country"] for r in rows} == {lst.country}


WELSH_RECORDS = {
    # name, position, recorded bathing water
    "DCWW54": (53.3093, -3.523, "Kinmel Bay (Sandy Cove), Marine Lake, Rhyl"),
    "DCWW193": (53.3219, -3.49, "Kinmel Bay (Sandy Cove)"),
    "DCWW328": (53.1875, -2.8785, "Lower Dee"),
    "DCWW335": (51.6978, -2.9013, "River Usk"),
}


@respx.mock
@pytest.mark.parametrize("nrw_answers", [True, False])
def test_welsh_waters_are_separate_graded_and_agree_with_the_map(tmp_path: Path, nrw_answers: bool) -> None:
    respx.get(EA_BWQ_ROOT).mock(return_value=_official_list(*WATERS))
    respx.get(NRW_BWQ_ROOT).mock(
        return_value=_official_list(*WELSH_WATERS) if nrw_answers else httpx.Response(404)
    )
    respx.get(MET_OFFICE_UK_RAINFALL_URL).mock(return_value=_met_office(2025))
    with LakehouseStore(tmp_path) as store:
        store.upsert_assets(
            [
                Asset(
                    asset_uid=f"welsh_water:{uid}",
                    company="welsh_water",
                    source_asset_id=uid,
                    site_name=uid,
                    lat=lat,
                    lon=lon,
                    bathing_water_name=name,
                    constituency="Chester North and Neston Co Const" if uid == "DCWW328" else None,
                )
                for uid, (lat, lon, name) in WELSH_RECORDS.items()
            ]
        )
    assert _sync(tmp_path)[0] == (0 if nrw_answers else 1)
    beaches = _beaches(tmp_path)
    with LakehouseStore(tmp_path) as store:
        on_map = {
            f["properties"]["name"]: f["properties"]
            for f in build_protected_waters_geojson(store)["features"]
            if f["properties"]["outfalls"]
        }
    assert {n: b["assets"] for n, b in beaches.items()} == {n: p["outfalls"] for n, p in on_map.items()}
    assert {n: b["country"] for n, b in beaches.items()} == {n: p["country"] for n, p in on_map.items()}

    if not nrw_answers:
        # Nothing shows which Welsh names are waters, so they stay as recorded and are not judged.
        assert set(beaches) == {name for _, _, name in WELSH_RECORDS.values()}
        assert not any("designated" in b for b in beaches.values())
        return
    assert {n: (b["assets"], b.get("classification")) for n, b in beaches.items()} == {
        "Kinmel Bay (Sandy Cove)": (2, "Good"),
        "Marine Lake, Rhyl": (1, "Good"),
        # The record names a place on neither list, so the listed water within 2 km is added.
        "Lower Dee": (1, None),
        "Sandy Lane, Chester": (1, "Poor"),
        "River Usk": (1, None),
    }
    assert {n for n, b in beaches.items() if b.get("designated") is False} == {"Lower Dee", "River Usk"}
    assert on_map["River Usk"]["classification"] == "Not designated"
    assert beaches["Lower Dee"]["country"] == "England"
    # A second run adds nothing.
    _sync(tmp_path)
    assert _beaches(tmp_path) == beaches
