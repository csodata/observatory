"""Tests for Phase 1 hydrological receptor taxonomy & classification."""

from __future__ import annotations

from pathlib import Path

from csodata.analytics.receptors import classify_all_assets, classify_hydro_receptor
from csodata.schema import Asset
from csodata.storage import LakehouseStore


def test_wfd_prefix_classification() -> None:
    assert classify_hydro_receptor("GB107042022670", "R. Test", "River Test") == ("river", True)
    assert classify_hydro_receptor("GB205030000123", "Black Sluice", "Drain") == (
        "drainage_channel",
        True,
    )
    assert classify_hydro_receptor("GB301010000111", "Windermere", "Windermere") == (
        "lake_reservoir",
        False,
    )
    assert classify_hydro_receptor("GB40601G600100", "Upper Lee Chalk", "Groundwater") == (
        "groundwater_land",
        False,
    )
    assert classify_hydro_receptor("GB510704100000", "ADUR", "River Adur") == (
        "estuary_tidal",
        True,
    )
    assert classify_hydro_receptor("GB640704620000", "Solent", "Solent") == (
        "coastal_sea",
        False,
    )
    assert classify_hydro_receptor("GB709000000123", "Grand Union Canal", "Canal") == (
        "canal",
        False,
    )


def test_text_fallback_and_sea_lochs() -> None:
    # Groundwater / soakaways without WFD ID
    assert classify_hydro_receptor(None, None, "GROUNDWATER VIA INFILTRATION") == (
        "groundwater_land",
        False,
    )
    assert classify_hydro_receptor(None, None, "Soakaway????") == ("groundwater_land", False)

    # Canals without WFD ID
    assert classify_hydro_receptor(None, None, "Manchester Ship Canal via sws") == (
        "canal",
        False,
    )

    # Scottish sea lochs must be coastal_sea, not freshwater lake
    assert classify_hydro_receptor(None, None, "Loch Fyne") == ("coastal_sea", False)
    assert classify_hydro_receptor(None, None, "Loch Lomond") == ("lake_reservoir", False)

    # Surface water sewer into named river
    assert classify_hydro_receptor(None, None, "RIVER AVON VIA SWS") == ("river", True)


def test_classify_all_assets_duckdb(tmp_path: Path) -> None:
    with LakehouseStore(tmp_path) as store:
        store.upsert_assets(
            [
                Asset(
                    asset_uid="test:1",
                    company="southern_water",
                    source_asset_id="1",
                    receiving_water="River Test",
                    wfd_waterbody_id="GB107042022670",
                    ea_latest_year=2025,
                    ea_latest_spills=10,
                    ea_latest_hours=50.0,
                ),
                Asset(
                    asset_uid="test:2",
                    company="southern_water",
                    source_asset_id="2",
                    receiving_water="Soakaway",
                    wfd_waterbody_id="GB40601G600100",
                    ea_latest_year=2025,
                    ea_latest_spills=2,
                    ea_latest_hours=5.0,
                ),
            ]
        )
        summary = classify_all_assets(store, out_json=tmp_path / "hydro_receptors.json")
        assert summary["total_live_assets"] == 2
        assert summary["routing_eligible_assets"] == 1
        assert summary["non_river_inland_assets"] == 1
