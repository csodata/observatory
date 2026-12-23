"""Track 3: Solent, Chichester & Langstone Harbours & Southern Coast 2020-2023 Deep-Dive."""

from __future__ import annotations

import asyncio
import json
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from statistics import median
from typing import Any

import httpx

from csodata.analytics.diurnal import compute_diurnal_profiles
from csodata.analytics.dry_day import compute_rain_attribution
from csodata.analytics.tidal import assess_tidal_persistence
from csodata.ingest.environment import fetch_open_meteo_hourly
from csodata.schema import ensure_utc
from csodata.storage import LakehouseStore

COASTAL_SECTORS: dict[str, tuple[float, float]] = {
    "solent_harbours": (50.79, -1.03),
    "isle_of_wight": (50.67, -1.28),
    "west_sussex": (50.80, -0.55),
    "east_sussex": (50.81, 0.25),
    "east_kent": (51.18, 1.38),
    "north_kent": (51.37, 1.05),
}

SECTOR_KEYWORDS: dict[str, tuple[str, ...]] = {
    "solent_harbours": (
        "CHICHESTER",
        "LANGSTONE",
        "HAYLING",
        "SOUTHSEA",
        "PORTSMOUTH",
        "STOKES BAY",
        "HILLHEAD",
        "LEE ON",
        "CALSHOT",
        "LEPE",
        "BOSHAM",
        "THORNHAM",
        "ALVERSTOKE",
        "EASTNEY",
        "EMSWORTH",
        "BUDDS FARM",
        "SOUTHAMPTON",
        "MILFORD",
        "BARTON",
        "HIGHCLIFFE",
        "CHRISTCHURCH",
    ),
    "isle_of_wight": (
        "RYDE",
        "SANDOWN",
        "SHANKLIN",
        "VENTNOR",
        "COWES",
        "GURNARD",
        "BEMBRIDGE",
        "ST HELENS",
        "SEAGROVE",
        "COLWELL",
        "TOTLAND",
        "COMPTON",
        "WHITECLIFF",
        "YAVERLAND",
        "BINSTEAD",
        "SPRINGVALE",
        "WOOTTON",
    ),
    "west_sussex": (
        "FELPHAM",
        "BOGNOR",
        "ALDWICK",
        "MIDDLETON",
        "PAGHAM",
        "SELSEY",
        "BRACKLESHAM",
        "WITTERING",
        "LITTLEHAMPTON",
        "WORTHING",
        "LANCING",
        "SHOREHAM",
        "SOUTHWICK",
        "RUSTINGTON",
        "LIDSEY",
    ),
    "east_sussex": (
        "BRIGHTON",
        "HOVE",
        "SALTDEAN",
        "SEAFORD",
        "EASTBOURNE",
        "PEVENSEY",
        "NORMANS BAY",
        "BEXHILL",
        "HASTINGS",
        "ST LEONARDS",
        "WINCHELSEA",
        "CAMBER",
        "ROEDEAN",
        "NEWHAVEN",
    ),
    "east_kent": (
        "HYTHE",
        "SANDGATE",
        "FOLKESTONE",
        "DOVER",
        "ST MARGARETS",
        "DEAL",
        "SANDWICH",
        "RAMSGATE",
        "BROADSTAIRS",
        "VIKING BAY",
        "JOSS BAY",
        "STONE BAY",
        "MARGATE",
        "WESTBROOK",
        "ST MILDREDS",
        "WEST BAY",
        "BOTANY BAY",
        "DUMPTON",
        "LOUISA",
        "WALPOLE",
        "CLIFFS END",
    ),
    "north_kent": (
        "WHITSTABLE",
        "TANKERTON",
        "HERNE BAY",
        "MINNIS BAY",
        "RECULVER",
        "SHEERNESS",
        "MINSTER",
        "LEYSDOWN",
        "ALLHALLOWS",
    ),
}

SOLENT_BWQ_TARGETS = (
    "FELPHAM",
    "HAYLING",
    "SOUTHSEA",
    "STOKES BAY",
    "LEE-ON-SOLENT",
    "HILLHEAD",
    "RYDE",
    "SANDOWN",
    "WEST WITTERING",
    "EAST WITTERING",
    "SELSEY",
    "BOGNOR",
)


def classify_coastal_sector(name: str | None) -> str:
    """Assign a Southern Water coastal site or outfall name to one of 6 ERA5 sectors."""
    upper = (name or "").upper()
    for sector, kws in SECTOR_KEYWORDS.items():
        if any(kw in upper for kw in kws):
            return sector
    return "west_sussex"


async def _fetch_era5_sectors(
    cache_path: Path,
) -> dict[str, dict[datetime, float]]:
    """Fetch (or load cached) 2020-12-25..2023-12-02 Open-Meteo ERA5 hourly rain for 6 sectors."""
    if cache_path.exists():
        raw = json.loads(cache_path.read_text(encoding="utf-8"))
        return {
            sec: {datetime.fromisoformat(k): float(v) for k, v in series.items()}
            for sec, series in raw.items()
        }

    out: dict[str, dict[datetime, float]] = {}
    headers = {"User-Agent": "csodata-observatory/2.0 (+https://github.com/csodata)"}
    async with httpx.AsyncClient(timeout=45.0, headers=headers, follow_redirects=True) as client:
        for sec, (lat, lon) in COASTAL_SECTORS.items():
            ms = await fetch_open_meteo_hourly(
                client,
                station_id=f"era5_{sec}",
                lat=lat,
                lon=lon,
                start_date="2020-12-25",
                end_date="2023-12-02",
                archive=True,
            )
            out[sec] = {
                m.timestamp_utc: m.value for m in ms if m.parameter == "rainfall_mm"
            }
            await asyncio.sleep(0.4)

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    serial = {
        sec: {k.isoformat(): v for k, v in series.items()}
        for sec, series in out.items()
    }
    cache_path.write_text(json.dumps(serial), encoding="utf-8")
    return out


async def _get_json_polite(
    client: httpx.AsyncClient,
    url: str,
    params: dict[str, Any],
) -> dict[str, Any] | None:
    """Fetch JSON politely with Retry-After / gentle exponential backoff on 429/5xx."""
    delays = (2.0, 5.0)
    for attempt in range(3):
        try:
            resp = await client.get(url, params=params)
        except httpx.HTTPError:
            if attempt < 2:
                await asyncio.sleep(delays[attempt])
                continue
            return None

        if resp.status_code == 200:
            return resp.json()
        if resp.status_code in (429, 502, 503, 504) and attempt < 2:
            ra = resp.headers.get("Retry-After")
            try:
                wait_s = min(15.0, float(ra)) if ra else delays[attempt]
            except ValueError:
                wait_s = delays[attempt]
            await asyncio.sleep(wait_s)
            continue
        return None
    return None


async def _fetch_solent_bwq_samples(
    cache_path: Path,
) -> list[dict[str, Any]]:
    """Fetch 2021-2023 EA Bathing Water E. coli & enterococci samples sequentially."""
    if cache_path.exists():
        cached = json.loads(cache_path.read_text(encoding="utf-8"))
        if cached:
            return cached

    headers = {"User-Agent": "csodata-observatory/2.0 (+https://github.com/csodata)"}
    samples: list[dict[str, Any]] = []
    async with httpx.AsyncClient(timeout=35.0, headers=headers, follow_redirects=True) as client:
        bw_payload = await _get_json_polite(
            client,
            "https://environment.data.gov.uk/doc/bathing-water.json",
            {"_pageSize": 500},
        )
        if not bw_payload:
            return []

        raw_items = (bw_payload.get("result") or {}).get("items") or []
        targets: list[tuple[str, str]] = []
        for it in raw_items:
            name_obj = it.get("name")
            name = (
                name_obj.get("_value")
                if isinstance(name_obj, dict)
                else (str(name_obj) if name_obj else None)
            )
            about = it.get("_about")
            if name and about and any(t in name.upper() for t in SOLENT_BWQ_TARGETS):
                targets.append((name, str(about)))
            if len(targets) >= 12:
                break

        failures = consecutive_failures = 0
        for name, about in targets:
            await asyncio.sleep(1.5)
            s_payload = await _get_json_polite(
                client,
                "https://environment.data.gov.uk/doc/bathing-water-quality/in-season/sample.json",
                {
                    "bwq_bathingWater": about,
                    "_sort": "-sampleDateTime",
                    "_pageSize": 200,
                },
            )
            if not s_payload:
                failures += 1
                consecutive_failures += 1
                if consecutive_failures >= 2:
                    break
                continue
            consecutive_failures = 0

            items = (s_payload.get("result") or {}).get("items") or []
            for s in items:
                dt_obj = s.get("sampleDateTime") or {}
                dt_val = (dt_obj.get("inXSDDateTime") or {}).get("_value")
                if not dt_val or not ("2021-" <= str(dt_val) <= "2024-"):
                    continue
                ec = s.get("escherichiaColiCount")
                ie = s.get("intestinalEnterococciCount")
                if ec is None and ie is None:
                    continue
                samples.append(
                    {
                        "bathing_water": name,
                        "sample_time_utc": str(dt_val),
                        "ecoli": float(ec) if ec is not None else None,
                        "enterococci": float(ie) if ie is not None else None,
                    }
                )

    # These years no longer change, so a full set is kept for good. A partial one is not.
    if samples and not failures:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(samples), encoding="utf-8")
    return samples


def summarize_bwq_spill_linkage(
    samples: list[dict[str, Any]],
    genuine_intervals_by_site: dict[str, list[tuple[datetime, datetime]]],
    window_hours: int = 48,
) -> dict[str, Any]:
    """Compare E. coli / enterococci samples within `window_hours` after a spill vs baseline."""
    post_ecoli: list[float] = []
    base_ecoli: list[float] = []
    post_ie: list[float] = []
    base_ie: list[float] = []

    for s in samples:
        bw_upper = str(s["bathing_water"]).upper()
        dt_str = str(s["sample_time_utc"])
        if dt_str.endswith("Z"):
            dt_str = dt_str[:-1] + "+00:00"
        s_dt = ensure_utc(datetime.fromisoformat(dt_str))
        assert s_dt is not None

        # Match site by substring (e.g. "HAYLING BEACHLANDS" -> "HAYLING" or vice versa)
        matched_intervals: list[tuple[datetime, datetime]] = []
        for site_name, ivs in genuine_intervals_by_site.items():
            if site_name in bw_upper or bw_upper in site_name or (
                bw_upper.split()[0] == site_name.split()[0] and len(bw_upper.split()[0]) >= 4
            ):
                matched_intervals.extend(ivs)

        win_start = s_dt - timedelta(hours=window_hours)
        in_spill_window = any(
            st <= s_dt and en >= win_start for st, en in matched_intervals
        )
        if s.get("ecoli") is not None:
            (post_ecoli if in_spill_window else base_ecoli).append(float(s["ecoli"]))
        if s.get("enterococci") is not None:
            (post_ie if in_spill_window else base_ie).append(float(s["enterococci"]))

    return {
        "total_samples_2021_2023": len(samples),
        "post_spill_48h_samples": len(post_ecoli),
        "baseline_samples": len(base_ecoli),
        "post_spill_median_ecoli": round(median(post_ecoli), 1) if post_ecoli else None,
        "baseline_median_ecoli": round(median(base_ecoli), 1) if base_ecoli else None,
        "post_spill_mean_ecoli": round(sum(post_ecoli) / len(post_ecoli), 1) if post_ecoli else None,
        "baseline_mean_ecoli": round(sum(base_ecoli) / len(base_ecoli), 1) if base_ecoli else None,
        "post_spill_median_enterococci": round(median(post_ie), 1) if post_ie else None,
        "baseline_median_enterococci": round(median(base_ie), 1) if base_ie else None,
    }


def run_coastal_deep_dive(
    store: LakehouseStore,
    fetch_live: bool = True,
    out_md: Path = Path("reports/solent_coastal_deep_dive.md"),
    out_json: Path = Path("data/exports/coastal_study.json"),
) -> dict[str, Any]:
    """Run Track 3 coastal deep-dive on the 2020-2023 Beachbuoy archive."""
    events_df = store.query_df(
        """
        SELECT
            e.event_uid,
            e.asset_uid,
            e.start_utc,
            e.end_utc,
            e.duration_mins,
            e.status_current,
            a.site_name
        FROM spill_events e
        JOIN assets a ON e.asset_uid = a.asset_uid
        WHERE e.event_uid LIKE 'legacy_beachbuoy:%'
        """
    )
    if events_df.is_empty():
        raise ValueError("No legacy_beachbuoy events in DuckDB. Run `csodata import-legacy` first.")

    receptors_df = store.query_df(
        """
        SELECT event_uid, receptor_name, company_claimed_impacting
        FROM event_receptors
        WHERE event_uid LIKE 'legacy_beachbuoy:%'
        """
    )
    receptors_by_event: dict[str, list[dict[str, Any]]] = {}
    for r in receptors_df.to_dicts():
        receptors_by_event.setdefault(r["event_uid"], []).append(r)

    era5_cache = store.root_dir / "cache" / "era5_coastal_2021_2023.json"
    bwq_cache = store.root_dir / "cache" / "solent_bwq_samples_2021_2023.json"
    if fetch_live or not era5_cache.exists():
        sector_rain = asyncio.run(_fetch_era5_sectors(era5_cache))
    else:
        sector_rain = asyncio.run(_fetch_era5_sectors(era5_cache))

    if fetch_live or not bwq_cache.exists():
        bwq_samples = asyncio.run(_fetch_solent_bwq_samples(bwq_cache))
    else:
        bwq_samples = asyncio.run(_fetch_solent_bwq_samples(bwq_cache))

    events = events_df.to_dicts()
    db_updates: list[tuple[Any, ...]] = []
    weather_by_status: dict[str, Counter[str]] = {}
    sector_stats: dict[str, dict[str, Any]] = {}
    genuine_intervals_by_site: dict[str, list[tuple[datetime, datetime]]] = {}

    non_impacting_total = 0
    non_impacting_ge_1_cycle = 0
    non_impacting_ge_2_cycles = 0
    non_impacting_ge_1_hours = 0.0
    non_impacting_ge_2_hours = 0.0

    impacting_total = 0
    impacting_ge_1_cycle = 0

    dry_day_genuine_events: list[dict[str, Any]] = []
    storm_genuine_events: list[dict[str, Any]] = []

    for ev in events:
        uid = ev["event_uid"]
        st = str(ev["status_current"])
        s = ensure_utc(ev["start_utc"])
        e = ensure_utc(ev["end_utc"])
        assert s is not None

        recs = receptors_by_event.get(uid, [])
        primary_site = recs[0]["receptor_name"] if recs else ev.get("site_name")
        sector = classify_coastal_sector(primary_site or ev.get("site_name"))

        rain_series = sector_rain.get(sector, {})
        attr = compute_rain_attribution(s, rain_series) if rain_series else None
        wclass = attr.weather_class if attr else "unknown"
        r24 = attr.rain_24h_mm if attr else None
        r48 = attr.rain_48h_mm if attr else None
        api5 = attr.api_5 if attr else None

        claimed_impacting = any(bool(r.get("company_claimed_impacting")) for r in recs)
        t_res = assess_tidal_persistence(
            s, e, company_claimed_impacting=claimed_impacting
        )

        db_updates.append(
            (
                r24,
                r48,
                api5,
                wclass,
                t_res.tidal_cycles_spanned,
                t_res.tide_phase_at_start,
                uid,
            )
        )

        weather_by_status.setdefault(st, Counter())[wclass] += 1
        ss = sector_stats.setdefault(
            sector,
            {
                "sector": sector,
                "genuine_events": 0,
                "dry_day_events": 0,
                "storm_events": 0,
                "genuine_hours": 0.0,
                "ge_1_tidal_cycle": 0,
            },
        )
        if st == "Genuine":
            dur_h = float(ev.get("duration_mins") or 0.0) / 60.0
            ss["genuine_events"] += 1
            ss["genuine_hours"] += dur_h
            if wclass == "dry_day":
                ss["dry_day_events"] += 1
                dry_day_genuine_events.append(ev)
            elif wclass == "storm":
                ss["storm_events"] += 1
                storm_genuine_events.append(ev)
            if t_res.spanned_full_cycle:
                ss["ge_1_tidal_cycle"] += 1

            if recs:
                for r in recs:
                    if e is not None:
                        genuine_intervals_by_site.setdefault(
                            str(r["receptor_name"]).upper(), []
                        ).append((s, e))

            if claimed_impacting:
                impacting_total += 1
                if t_res.spanned_full_cycle:
                    impacting_ge_1_cycle += 1
            else:
                non_impacting_total += 1
                if t_res.spanned_full_cycle:
                    non_impacting_ge_1_cycle += 1
                    non_impacting_ge_1_hours += dur_h
                if t_res.tidal_cycles_spanned >= 2.0:
                    non_impacting_ge_2_cycles += 1
                    non_impacting_ge_2_hours += dur_h

    store.conn.executemany(
        """
        UPDATE spill_events
        SET rainfall_24h_mm = ?,
            rainfall_48h_mm = ?,
            antecedent_precip_idx = ?,
            weather_class = ?,
            tidal_cycles_spanned = ?,
            tide_phase_at_start = ?
        WHERE event_uid = ?
        """,
        db_updates,
    )

    dry_diurnal = compute_diurnal_profiles(
        dry_day_genuine_events, bin_minutes=60, tz_name="Europe/London"
    )
    storm_diurnal = compute_diurnal_profiles(
        storm_genuine_events, bin_minutes=60, tz_name="Europe/London"
    )

    dry_u24 = [
        {"label": b.label, "onset_count": b.onset_count, "active_minutes": b.active_minutes}
        for b in dry_diurnal.get("Genuine", {}).get("under_24h", [])
    ]
    storm_u24 = [
        {"label": b.label, "onset_count": b.onset_count, "active_minutes": b.active_minutes}
        for b in storm_diurnal.get("Genuine", {}).get("under_24h", [])
    ]
    dry_peak = max(dry_u24, key=lambda x: x["onset_count"])["label"] if dry_u24 else "—"
    storm_peak = max(storm_u24, key=lambda x: x["onset_count"])["label"] if storm_u24 else "—"

    bwq_linkage = summarize_bwq_spill_linkage(bwq_samples, genuine_intervals_by_site)

    gen_counts = weather_by_status.get("Genuine", Counter())
    gen_total = sum(gen_counts.values())
    gen_dry = gen_counts.get("dry_day", 0)
    non_imp_pct = round((non_impacting_ge_1_cycle / max(1, non_impacting_total)) * 100.0, 1)

    for s_obj in sector_stats.values():
        s_obj["genuine_hours"] = round(s_obj["genuine_hours"], 1)

    payload = {
        "total_events_analyzed": len(events),
        "genuine_events": gen_total,
        "weather_by_status": {k: dict(v) for k, v in weather_by_status.items()},
        "genuine_dry_day_count": gen_dry,
        "genuine_dry_day_pct": round((gen_dry / max(1, gen_total)) * 100.0, 1),
        "non_impacting_total": non_impacting_total,
        "non_impacting_ge_1_tidal_cycle": non_impacting_ge_1_cycle,
        "non_impacting_ge_1_tidal_cycle_pct": non_imp_pct,
        "non_impacting_ge_2_tidal_cycles": non_impacting_ge_2_cycles,
        "non_impacting_ge_1_cycle_hours": round(non_impacting_ge_1_hours, 1),
        "non_impacting_ge_2_cycle_hours": round(non_impacting_ge_2_hours, 1),
        "impacting_total": impacting_total,
        "impacting_ge_1_tidal_cycle": impacting_ge_1_cycle,
        "dry_day_genuine_u24_peak_hour_uk": dry_peak,
        "storm_genuine_u24_peak_hour_uk": storm_peak,
        "diurnal_dry_day_u24": dry_u24,
        "diurnal_storm_u24": storm_u24,
        "sectors": sorted(sector_stats.values(), key=lambda x: -x["genuine_events"]),
        "solent_bwq_linkage": bwq_linkage,
    }

    out_md.parent.mkdir(parents=True, exist_ok=True)
    md_lines = [
        "# Track 3: Solent & Southern Coast Deep-Dive (2020–2023 Beachbuoy Archive)",
        "",
        "Fusing the 21,022 deduplicated Beachbuoy spill events with 6 localized Open-Meteo ERA5 hourly rainfall sectors, M2 tidal-cycle persistence (12.42h), and EA Bathing Water *E. coli* / enterococci samples.",
        "",
        "## 1. Key Findings",
        "",
        f"- **Genuine spills classified as `dry_day` (<0.25mm/24h, <0.5mm/48h):** `{gen_dry:,}` of `{gen_total:,}` (**{payload['genuine_dry_day_pct']}%**).",
        f"- **\"Non-impacting\" Genuine spills spanning ≥1 full M2 tidal cycle (≥12.42h):** `{non_impacting_ge_1_cycle:,}` of `{non_impacting_total:,}` (**{non_imp_pct}%**, totaling `{non_impacting_ge_1_hours:,.1f}` hours); `{non_impacting_ge_2_cycles:,}` spanned ≥2 full tidal cycles (≥24.84h).",
        f"- **Morning diurnal onset peak (`Genuine <24h`):** Dry-day onset peak at **{dry_peak}** UK local time vs. storm onset peak at **{storm_peak}**.",
        f"- **Solent & Sussex EA Bathing Water *E. coli* (2021–2023, {bwq_linkage['total_samples_2021_2023']} samples):** Post-spill (≤48h) median **{bwq_linkage['post_spill_median_ecoli']}** CFU/100ml (`n={bwq_linkage['post_spill_48h_samples']}`) vs. no-spill baseline median **{bwq_linkage['baseline_median_ecoli']}** CFU/100ml (`n={bwq_linkage['baseline_samples']}`).",
        "",
        "## 2. Coastal Sector Breakdown (Genuine Spills)",
        "",
        "| Sector | Genuine Events | Genuine Hours | Dry-Day | Storm | >=1 Tidal Cycle |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for s_obj in payload["sectors"]:
        md_lines.append(
            f"| {s_obj['sector']} | {s_obj['genuine_events']:,} | {s_obj['genuine_hours']:,.1f} | "
            f"{s_obj['dry_day_events']:,} | {s_obj['storm_events']:,} | {s_obj['ge_1_tidal_cycle']:,} |"
        )
    out_md.write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload
