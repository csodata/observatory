"""Tests for UK-wide spatial autocorrelation (Moran's I, LISA) and WwTW DWF capacity analytics."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from csodata.analytics.spatial_and_capacity import (
    analyze_dwf_capacity_covariates,
    compute_global_morans_i,
    compute_lisa_clusters,
)
from csodata.schema import Asset
from csodata.storage import LakehouseStore


def test_global_morans_i_clustered_vs_constant() -> None:
    """Strongly clustered points produce positive Moran's I; constant values return 0."""
    rng = np.random.default_rng(0)
    # Two well-separated clusters: low values near (0, 0), high values near (10000, 10000)
    low_pts = rng.normal(loc=0.0, scale=100.0, size=(15, 2))
    high_pts = rng.normal(loc=10000.0, scale=100.0, size=(15, 2))
    coords = np.vstack([low_pts, high_pts])
    values = np.array([1.0] * 15 + [100.0] * 15, dtype=float)

    res = compute_global_morans_i(coords, values, k=4, n_perm=199, seed=42)
    assert res.n == 30
    assert res.k_neighbors == 4
    assert res.morans_i > 0.8
    assert res.z_score > 4.0
    assert res.p_value < 0.01

    const_res = compute_global_morans_i(coords, np.full(30, 5.0), k=4, n_perm=49, seed=42)
    assert const_res.morans_i == 0.0
    assert const_res.z_score == 0.0
    assert const_res.p_value == 1.0


def test_global_morans_i_requires_at_least_two_points() -> None:
    """Spatial weights raise ValueError when fewer than two coordinates are given."""
    with pytest.raises(ValueError, match="at least 2 points"):
        compute_global_morans_i(np.array([[0.0, 0.0]]), np.array([1.0]))


def test_lisa_clusters_identifies_hh_and_ll_hotspots() -> None:
    """Two distinct clusters yield significant HH and LL LISA classifications."""
    rng = np.random.default_rng(1)
    low_pts = rng.normal(loc=0.0, scale=50.0, size=(12, 2))
    high_pts = rng.normal(loc=20000.0, scale=50.0, size=(12, 2))
    coords = np.vstack([low_pts, high_pts])
    values = np.array([2.0] * 12 + [200.0] * 12, dtype=float)

    summary, labels = compute_lisa_clusters(coords, values, k=5, n_perm=199, alpha=0.05, seed=7)
    assert summary.n == 24
    assert len(labels) == 24
    assert summary.cluster_counts["HH"] > 0
    assert summary.cluster_counts["LL"] > 0
    assert summary.hh_pct > 0.0
    assert summary.ll_pct > 0.0
    assert set(summary.cluster_counts.keys()) == {"HH", "LL", "HL", "LH", "NS"}
    assert sum(summary.cluster_counts.values()) == 24

    # Constant values collapse to all NS
    const_summary, const_labels = compute_lisa_clusters(
        coords, np.full(24, 10.0), k=5, n_perm=49, seed=7
    )
    assert const_summary.cluster_counts == {"NS": 24, "HH": 0, "LL": 0, "HL": 0, "LH": 0}
    assert np.all(const_labels == "NS")


def test_analyze_dwf_capacity_covariates_filters_and_bands(tmp_path: Path) -> None:
    """DWF capacity analysis separates WwTW vs network assets, excludes non-English, and bands DWF."""
    assets: list[Asset] = []
    # 12 English WwTW assets spanning all 4 DWF bands with hours rising with DWF
    dwf_values = [20.0, 50.0, 80.0, 150.0, 400.0, 800.0, 1500.0, 4000.0, 8000.0, 15000.0, 30000.0, 60000.0]
    for i, dwf in enumerate(dwf_values):
        assets.append(
            Asset(
                asset_uid=f"southern_water:WWTW{i}",
                company="southern_water",
                source_asset_id=f"WWTW{i}",
                site_name=f"WORKS {i}",
                asset_type="WwTW Storm Tank",
                dwf_consent_m3d=dwf,
                ea_latest_spills=10 + i * 5,
                ea_latest_hours=50.0 + i * 40.0,
                ea_latest_year=2025,
            )
        )
    # 4 English network CSOs with lower spill hours
    for i in range(4):
        assets.append(
            Asset(
                asset_uid=f"southern_water:NET{i}",
                company="southern_water",
                source_asset_id=f"NET{i}",
                site_name=f"CSO {i}",
                asset_type="Network CSO",
                dwf_consent_m3d=None,
                ea_latest_spills=2 + i,
                ea_latest_hours=10.0 + i * 5.0,
                ea_latest_year=2025,
            )
        )
    # Excluded non-English and legacy assets
    assets.append(
        Asset(
            asset_uid="welsh_water:WW1",
            company="welsh_water",
            source_asset_id="WW1",
            asset_type="WwTW",
            dwf_consent_m3d=5000.0,
            ea_latest_spills=99,
            ea_latest_hours=999.0,
            ea_latest_year=2025,
        )
    )
    assets.append(
        Asset(
            asset_uid="southern_water_legacy:LEG1",
            company="southern_water",
            source_asset_id="LEG1",
            asset_type="WwTW",
            dwf_consent_m3d=5000.0,
            ea_latest_spills=99,
            ea_latest_hours=999.0,
            ea_latest_year=2025,
        )
    )

    with LakehouseStore(tmp_path) as store:
        store.upsert_assets(assets)
        out = analyze_dwf_capacity_covariates(store)

    assert out["english_assets_total"] == 16
    mw = out["wwtw_vs_network_mann_whitney"]
    assert mw["wwtw_n"] == 12
    assert mw["network_n"] == 4
    assert mw["wwtw_mean_hours"] > mw["network_mean_hours"]
    assert mw["p_value"] < 0.01

    corr = out["wwtw_with_dwf"]
    assert corr["n"] == 12
    assert corr["spearman_rho_hours"] == pytest.approx(1.0, abs=0.001)
    assert corr["spearman_rho_spills"] == pytest.approx(1.0, abs=0.001)

    bands = {b["band"]: b for b in out["wwtw_dwf_bands"]}
    assert bands["<100 m3/d"]["n"] == 3
    assert bands["100-999 m3/d"]["n"] == 3
    assert bands["1,000-9,999 m3/d"]["n"] == 3
    assert bands[">=10,000 m3/d"]["n"] == 3
    assert out["network_with_dwf"]["n"] == 0
    assert out["network_with_dwf"]["spearman_rho_hours"] is None
