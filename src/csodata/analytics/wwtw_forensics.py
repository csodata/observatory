"""Hardened WwTW forensics, EMMA spill-volume bounds, efficacy, and NH3 speciation."""

from __future__ import annotations

import json
import math
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from statistics import median
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np

from csodata.schema import ensure_utc
from csodata.storage import LakehouseStore

UK_WFD_MARINE_NH3_EQS_MG_L = 0.021
CONSERVATIVE_TRACERS = {"chloride", "conductivity"}
NON_CONSERVATIVE_TRACERS = {
    "total_nitrogen",
    "ammonia_n",
    "bod",
    "cod",
    "tss",
    "total_phosphorus",
    "orthophosphate",
    "kjeldahl_n",
}


@dataclass(frozen=True)
class DWFComplianceAudit:
    """EA Q90 Dry Weather Flow compliance and rain-screened exceedance summary."""

    evidence_tier: str
    dwf_consent_m3d: float
    unit: str
    days_total: int
    days_exceeding_consent: int
    pct_days_exceeding: float
    q90_m3d: float
    q90_ratio_to_consent: float
    dry_days_n: int
    dry_days_exceeding_consent: int
    dry_median_m3d: float | None
    caveats: tuple[str, ...]


@dataclass(frozen=True)
class EarlySpillAudit:
    """Hammond et al. (2021) rule-based audit of MCERTS FFT against permitted PFR."""

    evidence_tier: str
    fft_consent_ls: float
    mcerts_uncertainty_pct: float
    lower_band_ls: float
    tank_lag_mins: int
    total_spill_steps_checked: int
    confirmed_early_spill_hours: float
    within_mcerts_band_hours: float
    compliant_above_pfr_hours: float
    affected_spill_events: int
    min_fft_during_spill_ls: float | None
    max_shortfall_pct: float | None
    caveats: tuple[str, ...]


@dataclass(frozen=True)
class DiurnalDilutionResult:
    """Rain-screened dry-weather diurnal baseline & upper-bound wastewater fraction."""

    evidence_tier: str
    tz_name: str
    n_dry_baseline_days: int
    n_spill_steps: int
    mean_upper_bound_pct: float | None
    median_upper_bound_pct: float | None
    min_upper_bound_pct: float | None
    max_upper_bound_pct: float | None
    diurnal_distortion_index: float | None
    tanker_distortion_suspected: bool
    caveats: tuple[str, ...]


@dataclass(frozen=True)
class EMMASpillEstimate:
    """Exact two-component End-Member Mixing Analysis with Monte Carlo bounds."""

    evidence_tier: str
    determinand: str
    tracer_class: str  # conservative | non_conservative | unknown
    sampling_mode: str
    q_dry_m3: float
    q_fe_wet_m3: float
    c_dry: float
    c_wet: float
    c_runoff_range: tuple[float, float]
    f_ww_point_pct: float | None
    q_total_point_m3: float | None
    q_spill_point_m3: float | None
    f_ww_p05_pct: float | None
    f_ww_p50_pct: float | None
    f_ww_p95_pct: float | None
    q_total_p05_m3: float | None
    q_total_p50_m3: float | None
    q_total_p95_m3: float | None
    q_spill_p05_m3: float | None
    q_spill_p50_m3: float | None
    q_spill_p95_m3: float | None
    fraction_valid_draws: float
    fraction_negative_spill_draws: float
    physical_consistency_flag: str  # consistent | non_physical_qt_below_qfe | invalid_endmembers
    caveats: tuple[str, ...]


@dataclass(frozen=True)
class AmmoniaSpeciationResult:
    """Emerson et al. (1975) un-ionized NH3-N equilibrium with salinity adjustment."""

    evidence_tier: str
    tan_mg_l: float
    temp_c: float
    ph: float
    salinity_psu: float
    pka: float
    unionized_fraction: float
    nh3_n_mg_l: float
    eqs_mg_l: float
    eqs_ratio: float
    exceeds_marine_eqs: bool


@dataclass(frozen=True)
class TreatmentEfficacyReport:
    """Paired Crude/FE removal efficacy, hydraulic degradation, NH3 & RO screening."""

    evidence_tier: str
    determinand: str
    n_paired_dates: int
    records: list[dict[str, Any]]
    mean_efficacy_pct: float | None
    min_efficacy_pct: float | None
    max_efficacy_pct: float | None
    flow_efficacy_slope_per_m3d: float | None
    flow_efficacy_pearson_r: float | None
    ro_recovery: float | None
    ro_rejection: float | None
    ro_concentration_factor: float | None
    caveats: tuple[str, ...]


def audit_dwf_compliance(
    daily_fe_m3: dict[date, float],
    dwf_consent_m3d: float,
    rainfall_daily_mm: dict[date, float] | None = None,
    dry_rain_threshold_mm: float = 0.25,
) -> DWFComplianceAudit:
    """Audit daily Final Effluent volumes against EA Q90 and permitted DWF."""
    if dwf_consent_m3d <= 0:
        raise ValueError("dwf_consent_m3d must be positive")
    valid = {d: float(v) for d, v in daily_fe_m3.items() if v is not None and v >= 0}
    if not valid:
        return DWFComplianceAudit(
            evidence_tier="derived",
            dwf_consent_m3d=dwf_consent_m3d,
            unit="m3/day",
            days_total=0,
            days_exceeding_consent=0,
            pct_days_exceeding=0.0,
            q90_m3d=0.0,
            q90_ratio_to_consent=0.0,
            dry_days_n=0,
            dry_days_exceeding_consent=0,
            dry_median_m3d=None,
            caveats=("No valid daily Final Effluent observations supplied.",),
        )

    vals = np.array(sorted(valid.values()), dtype=float)
    q90 = float(np.percentile(vals, 10.0))
    exceed = sum(1 for v in vals if v > dwf_consent_m3d)

    dry_vals: list[float] = []
    if rainfall_daily_mm is not None:
        for d, v in valid.items():
            r0 = rainfall_daily_mm.get(d)
            r1 = rainfall_daily_mm.get(d - timedelta(days=1))
            if r0 is not None and r1 is not None and r0 < dry_rain_threshold_mm and r1 < dry_rain_threshold_mm:
                dry_vals.append(v)

    dry_exceed = sum(1 for v in dry_vals if v > dwf_consent_m3d)
    caveats = [
        "EA Q90 is the 10th percentile of daily Final Effluent flows (exceeded 90% of days).",
        "Total FE includes any unmeasured imported tanker volumes at tanker-receiving works.",
    ]
    return DWFComplianceAudit(
        evidence_tier="derived",
        dwf_consent_m3d=round(dwf_consent_m3d, 2),
        unit="m3/day",
        days_total=len(vals),
        days_exceeding_consent=exceed,
        pct_days_exceeding=round(100.0 * exceed / len(vals), 2),
        q90_m3d=round(q90, 2),
        q90_ratio_to_consent=round(q90 / dwf_consent_m3d, 4),
        dry_days_n=len(dry_vals),
        dry_days_exceeding_consent=dry_exceed,
        dry_median_m3d=round(float(median(dry_vals)), 2) if dry_vals else None,
        caveats=tuple(caveats),
    )


def detect_early_spills_fft(
    fft_15min: list[tuple[datetime, float]],
    spill_intervals: list[tuple[datetime, datetime]],
    fft_consent_ls: float,
    *,
    mcerts_uncertainty_pct: float = 8.0,
    tank_lag_mins: int = 30,
) -> EarlySpillAudit:
    """Detect active EDM spills occurring while FFT < permitted PFR (Hammond et al., 2021)."""
    if fft_consent_ls <= 0:
        raise ValueError("fft_consent_ls must be positive")
    lower_band = fft_consent_ls * (1.0 - mcerts_uncertainty_pct / 100.0)
    lag = timedelta(minutes=tank_lag_mins)

    trimmed_intervals: list[tuple[int, datetime, datetime]] = []
    for idx, (s_raw, e_raw) in enumerate(spill_intervals):
        s = ensure_utc(s_raw)
        e = ensure_utc(e_raw)
        assert s is not None and e is not None
        if e <= s:
            continue
        if (e - s) > 2 * lag:
            trimmed_intervals.append((idx, s + lag, e - lag))
        else:
            trimmed_intervals.append((idx, s, e))

    confirmed_steps = 0
    band_steps = 0
    compliant_steps = 0
    affected_events: set[int] = set()
    min_fft: float | None = None

    for ts_raw, val in fft_15min:
        if val is None or val <= 0:
            continue
        ts = ensure_utc(ts_raw)
        assert ts is not None
        matched_idx = None
        for idx, ws, we in trimmed_intervals:
            if ws <= ts <= we:
                matched_idx = idx
                break
        if matched_idx is None:
            continue

        if min_fft is None or val < min_fft:
            min_fft = float(val)

        if val < lower_band:
            confirmed_steps += 1
            affected_events.add(matched_idx)
        elif val < fft_consent_ls:
            band_steps += 1
        else:
            compliant_steps += 1

    total_checked = confirmed_steps + band_steps + compliant_steps
    max_shortfall = (
        round((1.0 - min_fft / fft_consent_ls) * 100.0, 2)
        if min_fft is not None and min_fft < fft_consent_ls
        else None
    )
    return EarlySpillAudit(
        evidence_tier="derived",
        fft_consent_ls=round(fft_consent_ls, 2),
        mcerts_uncertainty_pct=mcerts_uncertainty_pct,
        lower_band_ls=round(lower_band, 2),
        tank_lag_mins=tank_lag_mins,
        total_spill_steps_checked=total_checked,
        confirmed_early_spill_hours=round(confirmed_steps * 0.25, 2),
        within_mcerts_band_hours=round(band_steps * 0.25, 2),
        compliant_above_pfr_hours=round(compliant_steps * 0.25, 2),
        affected_spill_events=len(affected_events),
        min_fft_during_spill_ls=round(min_fft, 2) if min_fft is not None else None,
        max_shortfall_pct=max_shortfall,
        caveats=(
            f"Accounts for ±{mcerts_uncertainty_pct:.1f}% MCERTS flow uncertainty at 95% CI.",
            f"Excludes ±{tank_lag_mins} min event boundaries to avoid storm-tank drawdown artefacts.",
        ),
    )


def estimate_diurnal_wastewater_fraction(
    flow_15min: list[tuple[datetime, float]],
    spill_intervals: list[tuple[datetime, datetime]],
    dry_dates: set[date],
    *,
    tz_name: str = "Europe/London",
) -> DiurnalDilutionResult:
    """Estimate upper-bound hydraulic wastewater fraction using a rain-screened DWF diurnal curve."""
    tz = ZoneInfo(tz_name)
    dry_bins: dict[int, list[float]] = defaultdict(list)
    used_dry_dates: set[date] = set()

    for ts_raw, val in flow_15min:
        if val is None or val <= 0:
            continue
        ts = ensure_utc(ts_raw)
        assert ts is not None
        local_dt = ts.astimezone(tz)
        if local_dt.date() in dry_dates:
            bin_idx = (local_dt.hour * 60 + local_dt.minute) // 15
            dry_bins[bin_idx].append(float(val))
            used_dry_dates.add(local_dt.date())

    baseline = {b: float(median(vals)) for b, vals in dry_bins.items() if vals}

    # Diurnal distortion: ratio of 95th-5th percentile step-to-step change to median baseline
    distortion_idx: float | None = None
    tanker_suspected = False
    if len(baseline) >= 24:
        sorted_vals = [baseline[b] for b in sorted(baseline)]
        med_base = float(median(sorted_vals))
        diffs = [abs(sorted_vals[i] - sorted_vals[i - 1]) for i in range(1, len(sorted_vals))]
        if med_base > 0 and diffs:
            p95_diff = float(np.percentile(diffs, 95.0))
            distortion_idx = round(p95_diff / med_base, 3)
            tanker_suspected = distortion_idx > 0.25

    norm_intervals: list[tuple[datetime, datetime]] = []
    for s_raw, e_raw in spill_intervals:
        s = ensure_utc(s_raw)
        e = ensure_utc(e_raw)
        if s is not None and e is not None and e > s:
            norm_intervals.append((s, e))

    ratios_pct: list[float] = []
    for ts_raw, val in flow_15min:
        if val is None or val <= 0:
            continue
        ts = ensure_utc(ts_raw)
        assert ts is not None
        if not any(s <= ts <= e for s, e in norm_intervals):
            continue
        local_dt = ts.astimezone(tz)
        bin_idx = (local_dt.hour * 60 + local_dt.minute) // 15
        b_val = baseline.get(bin_idx)
        if b_val is None or b_val <= 0:
            continue
        frac = min(1.0, b_val / float(val))
        ratios_pct.append(frac * 100.0)

    return DiurnalDilutionResult(
        evidence_tier="modelled",
        tz_name=tz_name,
        n_dry_baseline_days=len(used_dry_dates),
        n_spill_steps=len(ratios_pct),
        mean_upper_bound_pct=round(sum(ratios_pct) / len(ratios_pct), 2) if ratios_pct else None,
        median_upper_bound_pct=round(float(median(ratios_pct)), 2) if ratios_pct else None,
        min_upper_bound_pct=round(min(ratios_pct), 2) if ratios_pct else None,
        max_upper_bound_pct=round(max(ratios_pct), 2) if ratios_pct else None,
        diurnal_distortion_index=distortion_idx,
        tanker_distortion_suspected=tanker_suspected,
        caveats=(
            "Model estimate: omits unmeasured Q_spill from the denominator (Q_FTW = Q_FFT + Q_spill), so values are hydraulic upper bounds during active spills.",
            "Winter groundwater infiltration can raise winter baseflow above a summer dry-weather baseline.",
        ),
    )


def estimate_spill_volume_emma(
    q_dry_m3: float,
    q_fe_wet_m3: float,
    c_dry: float,
    c_wet: float,
    c_runoff_range: tuple[float, float],
    *,
    determinand: str = "chloride",
    sampling_mode: str = "grab",
    mcerts_uncertainty_pct: float = 8.0,
    n_mc: int = 5000,
    seed: int = 42,
) -> EMMASpillEstimate:
    """Exact two-component End-Member Mixing Analysis with Monte Carlo uncertainty."""
    det = determinand.strip().lower()
    if det in CONSERVATIVE_TRACERS:
        tracer_class = "conservative"
    elif det in NON_CONSERVATIVE_TRACERS:
        tracer_class = "non_conservative"
    else:
        tracer_class = "unknown"

    c_r_lo, c_r_hi = float(c_runoff_range[0]), float(c_runoff_range[1])
    if c_r_hi < c_r_lo:
        c_r_lo, c_r_hi = c_r_hi, c_r_lo
    c_r_mid = 0.5 * (c_r_lo + c_r_hi)

    caveats: list[str] = []
    if tracer_class == "non_conservative":
        caveats.append(
            f"Non-conservative tracer ({det}): subject to in-sewer first-flush sediment scour and biological transformation; prefer chloride or conductivity."
        )
    elif det == "chloride":
        caveats.append(
            "Chloride is conservative in sewers, except during winter road-salting events (verify air temperature >= 2 degC)."
        )
    if sampling_mode == "grab":
        caveats.append(
            "Grab sampling introduces +/-25% diurnal concentration uncertainty (Ort et al., 2010); 24h flow-proportional composite sampling is preferred."
        )
    caveats.append(
        "Event-day estimate only; do not linearly extrapolate a single storm day to an annual spill total."
    )

    # Point estimate
    denom_pt = c_wet - c_r_mid
    num_pt = c_dry - c_r_mid
    if denom_pt <= 0 or num_pt <= 0 or c_dry <= c_wet:
        f_ww_pt = None
        q_tot_pt = None
        q_spill_pt = None
        consistency = "invalid_endmembers"
    else:
        f_ww_pt = round((denom_pt / num_pt) * 100.0, 2)
        q_tot_pt = round(q_dry_m3 * (num_pt / denom_pt), 2)
        q_spill_pt = round(q_tot_pt - q_fe_wet_m3, 2)
        consistency = "consistent" if q_tot_pt >= q_fe_wet_m3 else "non_physical_qt_below_qfe"

    # Monte Carlo propagation
    rng = np.random.default_rng(seed)
    flow_sigma = (mcerts_uncertainty_pct / 100.0) / 1.96
    conc_cv = 0.25 if sampling_mode == "grab" else (0.08 if sampling_mode == "composite_24h" else 0.20)

    qd_draws = np.clip(rng.normal(q_dry_m3, q_dry_m3 * flow_sigma, n_mc), 1e-3, None)
    qfe_draws = np.clip(rng.normal(q_fe_wet_m3, q_fe_wet_m3 * flow_sigma, n_mc), 1e-3, None)
    cr_draws = rng.uniform(c_r_lo, c_r_hi, n_mc)
    cd_draws = np.clip(rng.normal(c_dry, c_dry * conc_cv, n_mc), 1e-6, None)
    cm_draws = np.clip(rng.normal(c_wet, c_wet * conc_cv, n_mc), 1e-6, None)

    valid_mask = (cm_draws > cr_draws) & (cd_draws > cm_draws) & (cd_draws > cr_draws)
    frac_valid = float(np.mean(valid_mask))

    if np.sum(valid_mask) >= 10:
        f_draws = ((cm_draws[valid_mask] - cr_draws[valid_mask]) / (cd_draws[valid_mask] - cr_draws[valid_mask])) * 100.0
        qt_draws = qd_draws[valid_mask] * (cd_draws[valid_mask] - cr_draws[valid_mask]) / (cm_draws[valid_mask] - cr_draws[valid_mask])
        qs_draws = qt_draws - qfe_draws[valid_mask]
        frac_neg_spill = float(np.mean(qs_draws < 0))
        f_p05, f_p50, f_p95 = [round(float(x), 2) for x in np.percentile(f_draws, [5, 50, 95])]
        qt_p05, qt_p50, qt_p95 = [round(float(x), 2) for x in np.percentile(qt_draws, [5, 50, 95])]
        qs_p05, qs_p50, qs_p95 = [round(float(x), 2) for x in np.percentile(qs_draws, [5, 50, 95])]
    else:
        frac_neg_spill = 0.0
        f_p05 = f_p50 = f_p95 = None
        qt_p05 = qt_p50 = qt_p95 = None
        qs_p05 = qs_p50 = qs_p95 = None

    return EMMASpillEstimate(
        evidence_tier="modelled",
        determinand=det,
        tracer_class=tracer_class,
        sampling_mode=sampling_mode,
        q_dry_m3=round(q_dry_m3, 2),
        q_fe_wet_m3=round(q_fe_wet_m3, 2),
        c_dry=round(c_dry, 3),
        c_wet=round(c_wet, 3),
        c_runoff_range=(c_r_lo, c_r_hi),
        f_ww_point_pct=f_ww_pt,
        q_total_point_m3=q_tot_pt,
        q_spill_point_m3=q_spill_pt,
        f_ww_p05_pct=f_p05,
        f_ww_p50_pct=f_p50,
        f_ww_p95_pct=f_p95,
        q_total_p05_m3=qt_p05,
        q_total_p50_m3=qt_p50,
        q_total_p95_m3=qt_p95,
        q_spill_p05_m3=qs_p05,
        q_spill_p50_m3=qs_p50,
        q_spill_p95_m3=qs_p95,
        fraction_valid_draws=round(frac_valid, 4),
        fraction_negative_spill_draws=round(frac_neg_spill, 4),
        physical_consistency_flag=consistency,
        caveats=tuple(caveats),
    )


def compute_unionized_ammonia(
    tan_mg_l: float,
    temp_c: float,
    ph: float,
    salinity_psu: float = 0.0,
) -> AmmoniaSpeciationResult:
    """Compute un-ionized NH3-N using Emerson et al. (1975) with estuarine salinity adjustment."""
    if tan_mg_l < 0:
        raise ValueError("tan_mg_l must be non-negative")
    t_k = temp_c + 273.15
    pka0 = 0.09018 + (2729.92 / t_k)
    if salinity_psu > 0:
        ionic_strength = (19.9273 * salinity_psu) / (1000.0 - 1.005109 * salinity_psu)
        pka = pka0 + 0.1552 * ionic_strength
    else:
        pka = pka0

    f_nh3 = 1.0 / (1.0 + math.pow(10.0, pka - ph))
    nh3_n = tan_mg_l * f_nh3
    return AmmoniaSpeciationResult(
        evidence_tier="derived",
        tan_mg_l=round(tan_mg_l, 4),
        temp_c=temp_c,
        ph=ph,
        salinity_psu=salinity_psu,
        pka=round(pka, 4),
        unionized_fraction=round(f_nh3, 6),
        nh3_n_mg_l=round(nh3_n, 4),
        eqs_mg_l=UK_WFD_MARINE_NH3_EQS_MG_L,
        eqs_ratio=round(nh3_n / UK_WFD_MARINE_NH3_EQS_MG_L, 2),
        exceeds_marine_eqs=nh3_n > UK_WFD_MARINE_NH3_EQS_MG_L,
    )


def compute_ro_concentrate(
    c_feed: float,
    recovery: float,
    rejection: float = 0.95,
) -> dict[str, float]:
    """Mass-conserving Reverse Osmosis concentrate concentration screening."""
    if not (0.0 < recovery < 1.0):
        raise ValueError("recovery must be strictly between 0 and 1")
    if not (0.0 <= rejection <= 1.0):
        raise ValueError("rejection must be between 0 and 1")
    c_perm = (1.0 - rejection) * c_feed
    c_roc = (c_feed - recovery * c_perm) / (1.0 - recovery)
    cf = c_roc / c_feed if c_feed > 0 else 0.0
    return {
        "c_feed": round(c_feed, 4),
        "c_permeate": round(c_perm, 4),
        "c_concentrate": round(c_roc, 4),
        "concentration_factor": round(cf, 3),
    }


def analyze_treatment_efficacy_and_ro(
    paired_samples: list[dict[str, Any]],
    flow_by_date: dict[date, float] | None = None,
    dwf_consent_m3d: float | None = None,
    *,
    determinand: str = "total_nitrogen",
    temp_c: float = 10.0,
    ph: float = 8.1,
    salinity_psu: float = 33.0,
    ro_recovery: float | None = None,
    ro_rejection: float = 0.95,
) -> TreatmentEfficacyReport:
    """Evaluate WwTW removal efficacy vs. hydraulic load, NH3 speciation, and RO concentrate."""
    records: list[dict[str, Any]] = []
    eff_vals: list[float] = []
    flow_pairs: list[tuple[float, float]] = []

    for row in paired_samples:
        c_crude = float(row["c_crude"])
        c_final = float(row["c_final"])
        if c_crude <= 0:
            continue
        eff = (1.0 - c_final / c_crude) * 100.0
        eff_vals.append(eff)

        d_raw = row["date"]
        d_obj = date.fromisoformat(d_raw) if isinstance(d_raw, str) else d_raw
        q_val = flow_by_date.get(d_obj) if flow_by_date else row.get("flow_m3d")
        if q_val is not None:
            flow_pairs.append((float(q_val), eff))

        rec: dict[str, Any] = {
            "date": d_obj.isoformat(),
            "sub_catchment": row.get("sub_catchment", "main"),
            "c_crude": round(c_crude, 3),
            "c_final": round(c_final, 3),
            "efficacy_pct": round(eff, 2),
            "flow_m3d": round(float(q_val), 2) if q_val is not None else None,
            "hydraulic_load_ratio": (
                round(float(q_val) / dwf_consent_m3d, 3)
                if q_val is not None and dwf_consent_m3d and dwf_consent_m3d > 0
                else None
            ),
        }
        if determinand == "ammonia_n":
            rec["crude_nh3"] = asdict(compute_unionized_ammonia(c_crude, temp_c, ph, salinity_psu))
            rec["final_nh3"] = asdict(compute_unionized_ammonia(c_final, temp_c, ph, salinity_psu))
        if ro_recovery is not None:
            rec["ro_concentrate"] = compute_ro_concentrate(c_final, ro_recovery, ro_rejection)
        records.append(rec)

    slope: float | None = None
    pearson_r: float | None = None
    if len(flow_pairs) >= 3:
        xs = np.array([p[0] for p in flow_pairs], dtype=float)
        ys = np.array([p[1] for p in flow_pairs], dtype=float)
        if np.std(xs) > 0 and np.std(ys) > 0:
            slope = round(float(np.polyfit(xs, ys, 1)[0]), 6)
            pearson_r = round(float(np.corrcoef(xs, ys)[0, 1]), 4)

    ro_cf = (
        round((1.0 - (1.0 - ro_rejection) * ro_recovery) / (1.0 - ro_recovery), 3)
        if ro_recovery is not None
        else None
    )
    caveats = [
        "Observed paired OSM grab/composite concentrations; hydraulic load degradation requires >=3 dates for regression.",
    ]
    if ro_recovery is not None:
        caveats.append(
            f"Model estimate: RO concentrate assumes {ro_recovery*100:.0f}% permeate recovery and {ro_rejection*100:.0f}% solute rejection."
        )

    return TreatmentEfficacyReport(
        evidence_tier="modelled" if ro_recovery is not None else "derived",
        determinand=determinand,
        n_paired_dates=len(records),
        records=records,
        mean_efficacy_pct=round(sum(eff_vals) / len(eff_vals), 2) if eff_vals else None,
        min_efficacy_pct=round(min(eff_vals), 2) if eff_vals else None,
        max_efficacy_pct=round(max(eff_vals), 2) if eff_vals else None,
        flow_efficacy_slope_per_m3d=slope,
        flow_efficacy_pearson_r=pearson_r,
        ro_recovery=ro_recovery,
        ro_rejection=ro_rejection if ro_recovery is not None else None,
        ro_concentration_factor=ro_cf,
        caveats=tuple(caveats),
    )


def run_wwtw_forensics(
    store: LakehouseStore,
    asset_uid: str,
    *,
    out_json: Path | None = None,
    out_md: Path | None = None,
    ro_recovery: float | None = None,
    temp_c: float = 10.0,
    ph: float = 8.1,
    salinity_psu: float = 33.0,
) -> dict[str, Any]:
    """Run available WwTW forensic analyses for an asset in DuckDB and export reports."""
    asset_df = store.query_df(
        """
        SELECT asset_uid, site_name, ea_permit_id, dwf_consent_m3d, fft_consent_ls,
               storm_tank_capacity_m3, uv_disinfection, tanker_receiving_centre
        FROM assets
        WHERE asset_uid = ?
        """,
        [asset_uid],
    )
    if asset_df.is_empty():
        raise ValueError(f"Asset not found in DuckDB: {asset_uid}")
    asset_meta = asset_df.to_dicts()[0]

    flows_df = store.query_df(
        """
        SELECT stream_type, sub_catchment, timestamp_utc, value, unit, qa_flag
        FROM wwtw_flow_timeseries
        WHERE asset_uid = ?
        ORDER BY timestamp_utc
        """,
        [asset_uid],
    )
    samples_df = store.query_df(
        """
        SELECT sample_point, sub_catchment, timestamp_utc, sampling_mode, determinand, value, unit
        FROM wwtw_quality_samples
        WHERE asset_uid = ?
        ORDER BY timestamp_utc
        """,
        [asset_uid],
    )
    spills_df = store.query_df(
        """
        SELECT start_utc, end_utc
        FROM spill_events
        WHERE asset_uid = ? AND end_utc IS NOT NULL
        ORDER BY start_utc
        """,
        [asset_uid],
    )
    spill_intervals = [
        (r["start_utc"], r["end_utc"]) for r in spills_df.to_dicts()
    ]

    daily_fe: dict[date, float] = {}
    fft_series: list[tuple[datetime, float]] = []
    for r in flows_df.to_dicts():
        ts = ensure_utc(r["timestamp_utc"])
        assert ts is not None
        if r["stream_type"] == "fe_daily" and r["qa_flag"] != "dropout":
            daily_fe[ts.date()] = float(r["value"])
        elif r["stream_type"] == "fft" and r["qa_flag"] != "dropout":
            fft_series.append((ts, float(r["value"])))

    dwf_audit = None
    if daily_fe and asset_meta.get("dwf_consent_m3d"):
        dwf_audit = asdict(
            audit_dwf_compliance(daily_fe, float(asset_meta["dwf_consent_m3d"]))
        )

    early_spill_audit = None
    if fft_series and spill_intervals and asset_meta.get("fft_consent_ls"):
        early_spill_audit = asdict(
            detect_early_spills_fft(
                fft_series, spill_intervals, float(asset_meta["fft_consent_ls"])
            )
        )

    # Group paired crude/final samples by (date, sub_catchment, determinand)
    grouped: dict[tuple[str, date, str], dict[str, float]] = defaultdict(dict)
    for r in samples_df.to_dicts():
        ts = ensure_utc(r["timestamp_utc"])
        assert ts is not None
        key = (str(r["determinand"]), ts.date(), str(r["sub_catchment"]))
        if r["sample_point"] == "crude_influent":
            grouped[key]["c_crude"] = float(r["value"])
        elif r["sample_point"] == "final_effluent":
            grouped[key]["c_final"] = float(r["value"])

    # Also match consolidated final_effluent ('main') with sub-catchment crude if needed
    main_fe: dict[tuple[str, date], float] = {
        (det, dt): vals["c_final"]
        for (det, dt, sub), vals in grouped.items()
        if sub == "main" and "c_final" in vals
    }
    paired_by_det: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for (det, dt, sub), vals in grouped.items():
        if "c_crude" not in vals:
            continue
        c_final = vals.get("c_final") or main_fe.get((det, dt))
        if c_final is None:
            continue
        paired_by_det[det].append(
            {"date": dt, "sub_catchment": sub, "c_crude": vals["c_crude"], "c_final": c_final}
        )

    efficacy_reports = {
        det: asdict(
            analyze_treatment_efficacy_and_ro(
                recs,
                flow_by_date=daily_fe or None,
                dwf_consent_m3d=asset_meta.get("dwf_consent_m3d"),
                determinand=det,
                temp_c=temp_c,
                ph=ph,
                salinity_psu=salinity_psu,
                ro_recovery=ro_recovery,
            )
        )
        for det, recs in sorted(paired_by_det.items())
    }

    payload: dict[str, Any] = {
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "asset": asset_meta,
        "dwf_compliance_audit": dwf_audit,
        "early_spill_fft_audit": early_spill_audit,
        "treatment_efficacy": efficacy_reports,
    }

    if out_json is not None:
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")

    if out_md is not None:
        out_md.parent.mkdir(parents=True, exist_ok=True)
        lines = [
            f"# WwTW Forensics Report: {asset_meta.get('site_name') or asset_uid}",
            "",
            f"- **Asset UID:** `{asset_uid}` | **Permit:** `{asset_meta.get('ea_permit_id') or '—'}`",
            f"- **DWF Consent:** `{asset_meta.get('dwf_consent_m3d') or '—'}` m³/d | **FFT (PFR) Consent:** `{asset_meta.get('fft_consent_ls') or '—'}` L/s",
            "",
        ]
        if dwf_audit:
            lines += [
                "## DWF Compliance Audit (`Derived`)",
                f"- Days analysed: `{dwf_audit['days_total']}` | Exceeding DWF consent: `{dwf_audit['days_exceeding_consent']}` (`{dwf_audit['pct_days_exceeding']}%`)",
                f"- EA Q90: `{dwf_audit['q90_m3d']}` m³/d (`{dwf_audit['q90_ratio_to_consent']}×` consent)",
                "",
            ]
        if early_spill_audit:
            lines += [
                "## MCERTS FFT Early-Spill Audit (`Derived`)",
                f"- Confirmed early-spill hours (`FFT < PFR - 8%`): `{early_spill_audit['confirmed_early_spill_hours']}` h across `{early_spill_audit['affected_spill_events']}` events",
                f"- Within ±8% MCERTS band: `{early_spill_audit['within_mcerts_band_hours']}` h | Above PFR: `{early_spill_audit['compliant_above_pfr_hours']}` h",
                "",
            ]
        if efficacy_reports:
            lines.append("## Treatment Efficacy (`Derived` / `Modelled`)")
            for det, rep in efficacy_reports.items():
                lines.append(
                    f"- **{det}**: `n={rep['n_paired_dates']}` paired dates, mean efficacy `{rep['mean_efficacy_pct']}%` "
                    f"(range `{rep['min_efficacy_pct']}%–{rep['max_efficacy_pct']}%`)"
                )
        out_md.write_text("\n".join(lines) + "\n", encoding="utf-8")

    return payload


def build_wwtw_forensics_bundle(
    store: LakehouseStore,
    *,
    solent_stations: list[dict[str, Any]] | None = None,
    out_json: Path = Path("data/exports/wwtw_forensics.json"),
) -> dict[str, Any]:
    """Build the self-contained WwTW forensics & Solent sonde JSON bundle."""
    total_consents = int(
        store.query_df("SELECT COUNT(*) AS n FROM consented_discharges")["n"][0]
    )
    assets_with_dwf = int(
        store.query_df(
            """
            SELECT COUNT(*) AS n
            FROM assets
            WHERE asset_uid NOT LIKE 'southern_water_legacy:%'
              AND dwf_consent_m3d IS NOT NULL
            """
        )["n"][0]
    )
    assets_matched = int(
        store.query_df(
            """
            SELECT COUNT(*) AS n
            FROM assets
            WHERE asset_uid NOT LIKE 'southern_water_legacy:%'
              AND consent_source_agency IS NOT NULL
            """
        )["n"][0]
    )
    top_dwf_rows = store.query_df(
        """
        SELECT asset_uid, site_name, company, ea_permit_id, dwf_consent_m3d,
               ea_latest_year, ea_latest_spills, ea_latest_hours, receiving_water
        FROM assets
        WHERE asset_uid NOT LIKE 'southern_water_legacy:%'
          AND dwf_consent_m3d IS NOT NULL
          AND ea_latest_hours IS NOT NULL
        ORDER BY ea_latest_hours DESC
        LIMIT 15
        """
    ).to_dicts()
    for r in top_dwf_rows:
        if r.get("dwf_consent_m3d") is not None:
            r["dwf_consent_m3d"] = round(float(r["dwf_consent_m3d"]), 1)
        if r.get("ea_latest_hours") is not None:
            r["ea_latest_hours"] = round(float(r["ea_latest_hours"]), 1)

    # Budds Farm system permits + 2024-2025 EA returns
    bf_uids = (
        "southern_water:SWS00120",
        "southern_water:SWS00121",
        "southern_water:SWS00325",
        "southern_water:SWS00416",
    )
    bf_assets = store.query_df(
        """
        SELECT asset_uid, source_asset_id, site_name, ea_permit_id, asset_type,
               dwf_consent_m3d, fft_consent_ls, storm_tank_capacity_m3,
               uv_disinfection, tanker_receiving_centre, receiving_water
        FROM assets
        WHERE asset_uid IN ('southern_water:SWS00120', 'southern_water:SWS00121',
                            'southern_water:SWS00325', 'southern_water:SWS00416')
        ORDER BY asset_uid
        """
    ).to_dicts()
    bf_returns_df = store.query_df(
        """
        SELECT unique_id, annual_return_year, counted_spills_12_24hr, total_duration_hrs, edm_operation_pct
        FROM ea_annual_returns
        WHERE unique_id IN ('SWS00120', 'SWS00121', 'SWS00325', 'SWS00416')
          AND annual_return_year IN (2024, 2025)
        """
    )
    returns_by_key: dict[tuple[str, int], dict[str, Any]] = {
        (str(r["unique_id"]), int(r["annual_return_year"])): r
        for r in bf_returns_df.to_dicts()
    }
    sosca_2023 = {
        "SWS00120": {"spills": None, "hours": None},
        "SWS00121": {"spills": 94, "hours": 1253.0},
        "SWS00325": {"spills": 24, "hours": 107.5},
        "SWS00416": {"spills": 140, "hours": 1179.4},
    }
    permits_out: list[dict[str, Any]] = []
    for a in bf_assets:
        sid = str(a["source_asset_id"])
        r24 = returns_by_key.get((sid, 2024), {})
        r25 = returns_by_key.get((sid, 2025), {})
        r23 = sosca_2023.get(sid, {})
        permits_out.append(
            {
                "asset_uid": a["asset_uid"],
                "site_name": a["site_name"],
                "ea_permit_id": a["ea_permit_id"],
                "asset_type": a["asset_type"],
                "receiving_water": a["receiving_water"],
                "dwf_consent_m3d": a["dwf_consent_m3d"],
                "fft_consent_ls": a["fft_consent_ls"],
                "storm_tank_capacity_m3": a["storm_tank_capacity_m3"],
                "uv_disinfection": a["uv_disinfection"],
                "spills_2023": r23.get("spills"),
                "hours_2023": r23.get("hours"),
                "spills_2024": r24.get("counted_spills_12_24hr"),
                "hours_2024": round(float(r24["total_duration_hrs"]), 1) if r24.get("total_duration_hrs") is not None else None,
                "spills_2025": r25.get("counted_spills_12_24hr"),
                "hours_2025": round(float(r25["total_duration_hrs"]), 1) if r25.get("total_duration_hrs") is not None else None,
                "edm_pct_2025": round(float(r25["edm_operation_pct"]), 1) if r25.get("edm_operation_pct") is not None else None,
            }
        )
    _ = bf_uids  # keep explicit list reference clear

    # Budds Farm EMMA, efficacy, NH3 & RO audit (from published SOSCA 2023 primary tables)
    eastney_emma = asdict(
        estimate_spill_volume_emma(
            q_dry_m3=42619.08,
            q_fe_wet_m3=83209.40,
            c_dry=30.8,
            c_wet=18.5,
            c_runoff_range=(1.5, 4.0),
            determinand="total_nitrogen",
            sampling_mode="grab",
            n_mc=3000,
            seed=42,
        )
    )
    havant_emma = asdict(
        estimate_spill_volume_emma(
            q_dry_m3=47180.92,
            q_fe_wet_m3=122907.49,
            c_dry=54.4,
            c_wet=14.4,
            c_runoff_range=(0.0, 3.0),
            determinand="total_nitrogen",
            sampling_mode="grab",
            n_mc=3000,
            seed=42,
        )
    )
    eastney_eff = asdict(
        analyze_treatment_efficacy_and_ro(
            [
                {"date": "2023-06-27", "sub_catchment": "eastney", "c_crude": 30.8, "c_final": 10.8},
                {"date": "2023-01-12", "sub_catchment": "eastney", "c_crude": 18.5, "c_final": 7.75},
            ],
            determinand="total_nitrogen",
            ro_recovery=0.75,
            ro_rejection=0.95,
        )
    )
    havant_eff = asdict(
        analyze_treatment_efficacy_and_ro(
            [
                {"date": "2023-06-27", "sub_catchment": "havant", "c_crude": 54.4, "c_final": 10.8},
                {"date": "2023-01-12", "sub_catchment": "havant", "c_crude": 14.4, "c_final": 7.75},
            ],
            determinand="total_nitrogen",
            ro_recovery=0.75,
            ro_rejection=0.95,
        )
    )
    nh3_winter = asdict(compute_unionized_ammonia(11.8, temp_c=10.0, ph=8.1, salinity_psu=33.0))
    nh3_summer = asdict(compute_unionized_ammonia(11.8, temp_c=18.0, ph=8.1, salinity_psu=33.0))
    ro_tn = compute_ro_concentrate(7.75, recovery=0.75, rejection=0.95)

    # Solent EA Hydrology continuous WQ sondes
    wq_df = store.query_df(
        """
        SELECT sub_catchment, determinand, value, timestamp_utc, source_ref
        FROM wwtw_quality_samples
        WHERE source_ref LIKE 'ea_hydrology:%'
        ORDER BY timestamp_utc
        """
    )
    st_meta = {str(s["station_id"]).lower(): s for s in (solent_stations or [])}
    by_station: dict[str, dict[str, Any]] = {}
    for r in wq_df.to_dicts():
        sc = str(r["sub_catchment"]).lower()
        st_obj = by_station.setdefault(
            sc,
            {
                "station_id": sc.upper(),
                "label": (st_meta.get(sc) or {}).get("label") or sc.upper(),
                "lat": (st_meta.get(sc) or {}).get("lat"),
                "lon": (st_meta.get(sc) or {}).get("lon"),
                "n_readings": 0,
                "latest_timestamp_utc": None,
                "_vals": defaultdict(list),
            },
        )
        st_obj["n_readings"] += 1
        ts_iso = _iso_str(r["timestamp_utc"])
        if st_obj["latest_timestamp_utc"] is None or ts_iso > st_obj["latest_timestamp_utc"]:
            st_obj["latest_timestamp_utc"] = ts_iso
        st_obj["_vals"][str(r["determinand"])].append(float(r["value"]))

    solent_sonde_rows: list[dict[str, Any]] = []
    for st_obj in by_station.values():
        vals_map = st_obj.pop("_vals")
        amm = vals_map.get("ammonium", [])
        cond = vals_map.get("conductivity", [])
        phs = vals_map.get("ph", [])
        temps = vals_map.get("temperature", [])
        sals = vals_map.get("salinity", [])
        dos = vals_map.get("dissolved_oxygen", [])

        ph_med = round(float(median(phs)), 2) if phs else None
        temp_med = round(float(median(temps)), 2) if temps else None
        sal_med = round(float(median(sals)), 2) if sals else None

        peak_nh3_mg_l = None
        peak_eqs_ratio = None
        used_ref = False
        if amm:
            amm_max = max(amm)
            used_ref = ph_med is None or temp_med is None
            nh3_res = compute_unionized_ammonia(
                amm_max,
                temp_c=temp_med if temp_med is not None else 10.0,
                ph=ph_med if ph_med is not None else 8.1,
                salinity_psu=sal_med if sal_med is not None else 33.0,
            )
            peak_nh3_mg_l = nh3_res.nh3_n_mg_l
            peak_eqs_ratio = nh3_res.eqs_ratio

        solent_sonde_rows.append(
            {
                **st_obj,
                "ammonium_latest_mg_l": round(amm[-1], 3) if amm else None,
                "ammonium_max_mg_l": round(max(amm), 3) if amm else None,
                "conductivity_median_us_cm": round(float(median(cond)), 1) if cond else None,
                "ph_median": ph_med,
                "temp_median_c": temp_med,
                "salinity_median_psu": sal_med,
                "do_min_mg_l": round(min(dos), 2) if dos else None,
                "peak_nh3_n_mg_l": peak_nh3_mg_l,
                "peak_nh3_eqs_ratio": peak_eqs_ratio,
                "used_reference_ph_temp": used_ref,
            }
        )
    solent_sonde_rows.sort(key=lambda x: -(x["ammonium_max_mg_l"] or -1.0))

    # Optional national EA Hydrology ammonium sonde summary
    nat_wq_df = store.query_df(
        """
        SELECT sub_catchment, value, timestamp_utc
        FROM wwtw_quality_samples
        WHERE source_ref LIKE 'ea_hydrology_national:%'
          AND determinand = 'ammonium'
        """
    )
    nat_by_st: dict[str, list[float]] = defaultdict(list)
    for r in nat_wq_df.to_dicts():
        nat_by_st[str(r["sub_catchment"]).upper()].append(float(r["value"]))
    nat_top: list[dict[str, Any]] = []
    nat_exceed = 0
    for sid, vals in nat_by_st.items():
        pk = max(vals)
        nh3 = compute_unionized_ammonia(pk, temp_c=10.0, ph=7.8, salinity_psu=0.0)
        if nh3.exceeds_marine_eqs:
            nat_exceed += 1
        nat_top.append(
            {
                "station_id": sid,
                "n_readings": len(vals),
                "ammonium_max_mg_l": round(pk, 3),
                "derived_freshwater_nh3_n_mg_l": nh3.nh3_n_mg_l,
                "eqs_ratio": nh3.eqs_ratio,
            }
        )
    nat_top.sort(key=lambda x: -x["ammonium_max_mg_l"])

    bundle: dict[str, Any] = {
        "generated_at_utc": datetime.now(UTC).isoformat(),
        "national_dwf_summary": {
            "tier": "reported",
            "total_consents_loaded": total_consents,
            "assets_with_dwf_consent": assets_with_dwf,
            "assets_with_consent_match": assets_matched,
            "top_dwf_spillers_2025": top_dwf_rows,
        },
        "budds_farm_audit": {
            "permits": permits_out,
            "emma_audit": {"eastney": eastney_emma, "havant": havant_emma},
            "efficacy_and_toxicity": {
                "eastney": eastney_eff,
                "havant": havant_eff,
                "crude_nh3_winter_solent": nh3_winter,
                "crude_nh3_summer_solent": nh3_summer,
                "ro_concentrate_tn": ro_tn,
            },
        },
        "solent_sonde_wq": {
            "tier": "observed",
            "stations": solent_sonde_rows,
        },
        "national_sonde_summary": {
            "tier": "observed",
            "stations_synced": len(nat_by_st),
            "stations_exceeding_ref_eqs": nat_exceed,
            "top_stations": nat_top[:10],
        },
    }
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(bundle, indent=2, default=str), encoding="utf-8")
    return bundle


def _iso_str(val: Any) -> str:
    if isinstance(val, datetime):
        return val.astimezone(UTC).isoformat()
    return str(val)
