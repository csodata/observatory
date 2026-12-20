"""UK-wide spatial autocorrelation (Global Moran's I, LISA) and WwTW DWF capacity analytics."""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from scipy.spatial import cKDTree
from scipy.stats import mannwhitneyu, spearmanr

from csodata.geo import wgs84_to_osgb
from csodata.storage import LakehouseStore


@dataclass(frozen=True)
class MoranResult:
    """Global Moran's I spatial autocorrelation result."""

    n: int
    k_neighbors: int
    morans_i: float
    expected_i: float
    z_score: float
    p_value: float
    n_permutations: int


@dataclass(frozen=True)
class LISASummary:
    """Local Indicators of Spatial Association (LISA) cluster summary."""

    n: int
    k_neighbors: int
    alpha: float
    n_permutations: int
    cluster_counts: dict[str, int]
    hh_pct: float
    ll_pct: float


def _build_knn_indices(coords_m: np.ndarray, k: int) -> np.ndarray:
    """Build (N, k) nearest-neighbour index array excluding self."""
    n = coords_m.shape[0]
    if n <= 1:
        raise ValueError("Need at least 2 points for spatial weights")
    eff_k = min(k, n - 1)
    tree = cKDTree(coords_m)
    _, idxs = tree.query(coords_m, k=eff_k + 1)
    # Exclude self (column 0)
    return idxs[:, 1 : eff_k + 1]


def compute_global_morans_i(
    coords_m: np.ndarray,
    values: np.ndarray,
    *,
    k: int = 8,
    n_perm: int = 999,
    seed: int = 42,
) -> MoranResult:
    """Compute Global Moran's I with row-standardized k-NN weights and permutation test."""
    vals = np.asarray(values, dtype=float)
    pts = np.asarray(coords_m, dtype=float)
    n = len(vals)
    nn_idx = _build_knn_indices(pts, k)
    eff_k = nn_idx.shape[1]

    z = vals - np.mean(vals)
    denom = float(np.dot(z, z))
    if denom <= 0:
        return MoranResult(
            n=n,
            k_neighbors=eff_k,
            morans_i=0.0,
            expected_i=round(-1.0 / max(1, n - 1), 6),
            z_score=0.0,
            p_value=1.0,
            n_permutations=n_perm,
        )

    # Row-standardized k-NN: S0 = N, so Moran's I = (z . mean_neighbor_z) / (z . z / N)
    lag_z = np.mean(z[nn_idx], axis=1)
    obs_i = float(np.dot(z, lag_z) / denom)
    expected_i = -1.0 / (n - 1)

    rng = np.random.default_rng(seed)
    perm_is = np.empty(n_perm, dtype=float)
    for p in range(n_perm):
        zp = rng.permutation(z)
        lag_zp = np.mean(zp[nn_idx], axis=1)
        perm_is[p] = float(np.dot(zp, lag_zp) / denom)

    perm_std = float(np.std(perm_is))
    z_score = (obs_i - float(np.mean(perm_is))) / perm_std if perm_std > 0 else 0.0
    p_val = float((np.sum(np.abs(perm_is) >= abs(obs_i)) + 1) / (n_perm + 1))

    return MoranResult(
        n=n,
        k_neighbors=eff_k,
        morans_i=round(obs_i, 5),
        expected_i=round(expected_i, 6),
        z_score=round(z_score, 2),
        p_value=round(p_val, 5),
        n_permutations=n_perm,
    )


def compute_lisa_clusters(
    coords_m: np.ndarray,
    values: np.ndarray,
    *,
    k: int = 8,
    n_perm: int = 499,
    alpha: float = 0.05,
    seed: int = 42,
) -> tuple[LISASummary, np.ndarray]:
    """Compute Local Moran's I_i and classify HH / LL / HL / LH / NS clusters."""
    vals = np.asarray(values, dtype=float)
    pts = np.asarray(coords_m, dtype=float)
    n = len(vals)
    nn_idx = _build_knn_indices(pts, k)
    eff_k = nn_idx.shape[1]

    std = float(np.std(vals))
    if std <= 0:
        labels = np.full(n, "NS", dtype=object)
        return (
            LISASummary(
                n=n,
                k_neighbors=eff_k,
                alpha=alpha,
                n_permutations=n_perm,
                cluster_counts={"NS": n, "HH": 0, "LL": 0, "HL": 0, "LH": 0},
                hh_pct=0.0,
                ll_pct=0.0,
            ),
            labels,
        )

    z = (vals - np.mean(vals)) / std
    lag_z = np.mean(z[nn_idx], axis=1)
    obs_local_i = z * lag_z

    # Conditional randomisation: permute neighbour values vectorised in batches
    rng = np.random.default_rng(seed)
    exceed_counts = np.zeros(n, dtype=np.int32)
    for _ in range(n_perm):
        zp = rng.permutation(z)
        lag_perm = np.mean(zp[nn_idx], axis=1)
        perm_local = z * lag_perm
        exceed_counts += (np.abs(perm_local) >= np.abs(obs_local_i))

    p_vals = (exceed_counts + 1.0) / (n_perm + 1.0)
    labels = np.full(n, "NS", dtype=object)
    sig = p_vals < alpha
    labels[sig & (z > 0) & (lag_z > 0)] = "HH"
    labels[sig & (z < 0) & (lag_z < 0)] = "LL"
    labels[sig & (z > 0) & (lag_z < 0)] = "HL"
    labels[sig & (z < 0) & (lag_z > 0)] = "LH"

    cnt = Counter(labels.tolist())
    counts = {k_lbl: int(cnt.get(k_lbl, 0)) for k_lbl in ("HH", "LL", "HL", "LH", "NS")}
    return (
        LISASummary(
            n=n,
            k_neighbors=eff_k,
            alpha=alpha,
            n_permutations=n_perm,
            cluster_counts=counts,
            hh_pct=round(100.0 * counts["HH"] / n, 2),
            ll_pct=round(100.0 * counts["LL"] / n, 2),
        ),
        labels,
    )


def analyze_dwf_capacity_covariates(store: LakehouseStore) -> dict[str, Any]:
    """Evaluate how EA permitted DWF (m3/d) relates to spill hours across English assets."""
    df = store.query_df(
        """
        SELECT asset_uid, company, site_name, asset_type, dwf_consent_m3d,
               ea_latest_spills, ea_latest_hours, ea_latest_year
        FROM assets
        WHERE asset_uid NOT LIKE 'southern_water_legacy:%'
          AND company NOT IN ('welsh_water', 'hafren_dyfrdwy', 'scottish_water')
          AND ea_latest_hours IS NOT NULL
        """
    )
    rows = df.to_dicts()
    wwtw_dwf: list[dict[str, Any]] = []
    net_dwf: list[dict[str, Any]] = []
    wwtw_all_hrs: list[float] = []
    net_all_hrs: list[float] = []

    for r in rows:
        at = str(r.get("asset_type") or "").lower()
        is_wwtw = ("wwtw" in at) or ("storm tank" in at) or ("inlet" in at)
        hrs = float(r["ea_latest_hours"])
        if is_wwtw:
            wwtw_all_hrs.append(hrs)
        else:
            net_all_hrs.append(hrs)
        if r.get("dwf_consent_m3d") is not None and float(r["dwf_consent_m3d"]) > 0:
            (wwtw_dwf if is_wwtw else net_dwf).append(r)

    mw_stat, mw_p = (
        mannwhitneyu(wwtw_all_hrs, net_all_hrs, alternative="greater")
        if wwtw_all_hrs and net_all_hrs
        else (0.0, 1.0)
    )

    def _corr_stats(subset: list[dict[str, Any]]) -> dict[str, Any]:
        if len(subset) < 10:
            return {"n": len(subset), "spearman_rho_hours": None, "p_value_hours": None}
        log_dwf = np.log10([float(r["dwf_consent_m3d"]) for r in subset])
        hrs = np.array([float(r["ea_latest_hours"]) for r in subset], dtype=float)
        spills = np.array([float(r.get("ea_latest_spills") or 0.0) for r in subset], dtype=float)
        rho_h, p_h = spearmanr(log_dwf, hrs)
        rho_s, p_s = spearmanr(log_dwf, spills)
        return {
            "n": len(subset),
            "median_dwf_m3d": round(float(np.median([float(r["dwf_consent_m3d"]) for r in subset])), 1),
            "median_hours": round(float(np.median(hrs)), 1),
            "mean_hours": round(float(np.mean(hrs)), 1),
            "spearman_rho_hours": round(float(rho_h), 4),
            "p_value_hours": float(f"{p_h:.3e}"),
            "spearman_rho_spills": round(float(rho_s), 4),
            "p_value_spills": float(f"{p_s:.3e}"),
        }

    # DWF size bands across WwTW assets
    bands = [
        ("<100 m3/d", 0.0, 100.0),
        ("100-999 m3/d", 100.0, 1000.0),
        ("1,000-9,999 m3/d", 1000.0, 10000.0),
        (">=10,000 m3/d", 10000.0, float("inf")),
    ]
    band_rows: list[dict[str, Any]] = []
    for label, lo, hi in bands:
        sub = [
            r for r in wwtw_dwf
            if lo <= float(r["dwf_consent_m3d"]) < hi
        ]
        hrs_arr = [float(r["ea_latest_hours"]) for r in sub]
        sp_arr = [float(r.get("ea_latest_spills") or 0.0) for r in sub]
        band_rows.append(
            {
                "band": label,
                "n": len(sub),
                "mean_hours": round(float(np.mean(hrs_arr)), 1) if hrs_arr else None,
                "median_hours": round(float(np.median(hrs_arr)), 1) if hrs_arr else None,
                "mean_spills": round(float(np.mean(sp_arr)), 1) if sp_arr else None,
            }
        )

    return {
        "english_assets_total": len(rows),
        "wwtw_vs_network_mann_whitney": {
            "wwtw_n": len(wwtw_all_hrs),
            "wwtw_mean_hours": round(float(np.mean(wwtw_all_hrs)), 1) if wwtw_all_hrs else None,
            "network_n": len(net_all_hrs),
            "network_mean_hours": round(float(np.mean(net_all_hrs)), 1) if net_all_hrs else None,
            "u_stat": round(float(mw_stat), 1),
            "p_value": float(f"{mw_p:.3e}"),
        },
        "wwtw_with_dwf": _corr_stats(wwtw_dwf),
        "network_with_dwf": _corr_stats(net_dwf),
        "wwtw_dwf_bands": band_rows,
    }


def run_paper1_supplements(
    store: LakehouseStore,
    *,
    out_json: Path = Path("data/exports/paper1_spatial_capacity.json"),
    k: int = 8,
    n_perm_global: int = 499,
    n_perm_lisa: int = 199,
) -> dict[str, Any]:
    """Compute UK-wide Global Moran's I, LISA hotspots, and WwTW DWF capacity results."""
    df = store.query_df(
        """
        SELECT asset_uid, company, lat, lon, osgb_easting, osgb_northing, ea_latest_hours
        FROM assets
        WHERE asset_uid NOT LIKE 'southern_water_legacy:%'
          AND lat IS NOT NULL AND lon IS NOT NULL
          AND ea_latest_hours IS NOT NULL
        """
    )
    rows = df.to_dicts()
    coords: list[tuple[float, float]] = []
    hrs_vals: list[float] = []
    nations: list[str] = []
    for r in rows:
        e, n = r.get("osgb_easting"), r.get("osgb_northing")
        if e is None or n is None:
            e, n = wgs84_to_osgb(float(r["lat"]), float(r["lon"]))
        if e is None or n is None:
            continue
        coords.append((float(e), float(n)))
        hrs_vals.append(max(0.0, float(r["ea_latest_hours"])))
        comp = str(r["company"])
        if comp in ("welsh_water", "hafren_dyfrdwy"):
            nations.append("Wales")
        elif comp == "scottish_water":
            nations.append("Scotland")
        else:
            nations.append("England")

    coords_arr = np.array(coords, dtype=float)
    hrs_arr = np.array(hrs_vals, dtype=float)
    log_hrs_arr = np.log1p(hrs_arr)

    moran_raw = compute_global_morans_i(
        coords_arr, hrs_arr, k=k, n_perm=n_perm_global, seed=42
    )
    moran_log = compute_global_morans_i(
        coords_arr, log_hrs_arr, k=k, n_perm=n_perm_global, seed=42
    )
    lisa_summary, lisa_labels = compute_lisa_clusters(
        coords_arr, log_hrs_arr, k=k, n_perm=n_perm_lisa, alpha=0.05, seed=42
    )

    by_nation: dict[str, dict[str, Any]] = {}
    for nat in ("England", "Wales", "Scotland"):
        idx = [i for i, x in enumerate(nations) if x == nat]
        if not idx:
            continue
        sub_lbls = [lisa_labels[i] for i in idx]
        hh = sum(1 for x in sub_lbls if x == "HH")
        ll = sum(1 for x in sub_lbls if x == "LL")
        by_nation[nat] = {
            "n": len(idx),
            "hh_count": hh,
            "hh_pct": round(100.0 * hh / len(idx), 2),
            "ll_count": ll,
            "ll_pct": round(100.0 * ll / len(idx), 2),
        }

    dwf_cov = analyze_dwf_capacity_covariates(store)

    payload: dict[str, Any] = {
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "spatial_autocorrelation": {
            "global_morans_i_raw_hours": asdict(moran_raw),
            "global_morans_i_log1p_hours": asdict(moran_log),
            "lisa_log1p_hours": asdict(lisa_summary),
            "lisa_by_nation": by_nation,
        },
        "dwf_capacity_covariates": dwf_cov,
    }
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload
