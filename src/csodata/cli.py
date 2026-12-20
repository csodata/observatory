"""Typer CLI entrypoint for csodata v2."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import typer
from rich.console import Console
from rich.table import Table

from csodata.analytics.coastal_plume import simulate_coastal_plumes
from csodata.analytics.coastal_study import run_coastal_deep_dive
from csodata.analytics.monthly_report import generate_monthly_report
from csodata.analytics.pipeline import run_forensic_analysis
from csodata.analytics.receptors import classify_all_assets
from csodata.analytics.river_transport import (
    export_impacted_river_geojson,
    run_river_transport,
)
from csodata.export.fair import export_fair_bundle
from csodata.export.web_bundle import export_web_bundles
from csodata.ingest.adapters import ADAPTERS
from csodata.ingest.ea_registry import apply_ea_crosswalk, sync_ea_annual_returns
from csodata.ingest.environment import (
    enrich_company_environment,
    fetch_ea_latest_river_flows,
)
from csodata.ingest.legacy_beachbuoy import (
    DEFAULT_LEGACY_URL,
    generate_legacy_reaudit_report,
    import_legacy_beachbuoy,
)
from csodata.ingest.poller import poll_companies
from csodata.ingest.reconstructor import reconstruct_all_live_events
from csodata.ingest.rivers import (
    download_orn_v2,
    download_os_open_rivers,
    ingest_orn_v2,
    ingest_os_open_rivers,
    snap_assets_to_rivers,
)
from csodata.ingest.thames_history import backfill_thames_history
from csodata.ml.anomaly import train_and_score_company
from csodata.storage import LakehouseStore
from csodata.sync import pull_from_gh_release, sync_to_gh_release, sync_to_s3

app = typer.Typer(
    name="csodata",
    help="UK Forensic & Coastal Combined Sewer Overflow (CSO) Observatory CLI.",
    no_args_is_help=True,
)
console = Console()


@app.command()
def poll(
    company: list[str] | None = typer.Option(
        None, "--company", "-c", help="Specific company key(s) to poll (defaults to all 11)."
    ),
    data_dir: Path = typer.Option(Path("data"), "--data-dir", help="Lakehouse directory."),
) -> None:
    """Poll live EDM feeds across all 11 UK water companies and store Parquet snapshots."""
    targets = company or list(ADAPTERS.keys())
    with LakehouseStore(data_dir) as store:
        outcomes = asyncio.run(poll_companies(store, targets))

    table = Table(title="Live UK CSO Poll Results")
    table.add_column("Company")
    table.add_column("Status")
    table.add_column("Assets", justify="right")
    table.add_column("Discharging", justify="right")
    table.add_column("Offline", justify="right")
    table.add_column("Notes")

    for o in outcomes:
        table.add_row(
            o.company,
            o.status,
            str(o.asset_count),
            str(o.discharging_count),
            str(o.offline_count),
            o.error or o.snapshot_id,
        )
    console.print(table)


@app.command()
def reconstruct(
    data_dir: Path = typer.Option(Path("data"), "--data-dir", help="Lakehouse directory."),
) -> None:
    """Reconstruct continuous SpillEvents from bitemporal monitor_observations."""
    with LakehouseStore(data_dir) as store:
        n = reconstruct_all_live_events(store)
    console.print(f"[green]Reconstructed/updated {n} live spill events.[/green]")


@app.command("import-legacy")
def import_legacy(
    source: str = typer.Option(
        DEFAULT_LEGACY_URL, "--source", help="Path or URL to csodata/tools CSO-all.json."
    ),
    data_dir: Path = typer.Option(Path("data"), "--data-dir", help="Lakehouse directory."),
) -> None:
    """Losslessly import the 2020-2023 Southern Water Beachbuoy archive."""
    cache = data_dir / "cache" / "legacy_CSO-all.json"
    with LakehouseStore(data_dir) as store:
        stats = import_legacy_beachbuoy(store, source=source, cache_path=cache)
    console.print(
        f"[green]Imported {stats.unique_events:,} unique events "
        f"(from {stats.raw_records:,} raw rows; {len(stats.duplicate_event_ids)} dup IDs), "
        f"{stats.receptor_rows:,} receptor rows, {stats.assets_upserted} assets.[/green]"
    )


@app.command("reaudit-legacy")
def reaudit_legacy(
    data_dir: Path = typer.Option(Path("data"), "--data-dir", help="Lakehouse directory."),
    out_md: Path = typer.Option(
        Path("reports/legacy_beachbuoy_reaudit.md"), "--out-md", help="Markdown report path."
    ),
    out_json: Path = typer.Option(
        Path("web/public/data/legacy_reaudit.json"), "--out-json", help="JSON summary path."
    ),
) -> None:
    """Generate the forensic re-audit report comparing csodata/tools vs normalized data."""
    with LakehouseStore(data_dir) as store:
        res = generate_legacy_reaudit_report(store, out_md=out_md, out_json=out_json)
    console.print(
        f"[green]Wrote {out_md} and {out_json} "
        f"(Genuine outfall mins: {res['corrected_genuine_outfall_minutes']:,.0f}, "
        f"Inflation in original: +{res['historic_spills_inflation_pct']}%).[/green]"
    )


@app.command("enrich-env")
def enrich_env(
    company: str = typer.Option("southern_water", "--company", "-c"),
    days: int = typer.Option(2, "--days"),
    data_dir: Path = typer.Option(Path("data"), "--data-dir"),
) -> None:
    """Fetch EA rainfall/tide station metadata and Open-Meteo precipitation."""
    with LakehouseStore(data_dir) as store:
        stats = asyncio.run(enrich_company_environment(store, company=company, days=days))
    console.print(f"[green]Environmental enrichment complete: {stats}[/green]")


@app.command("export-web")
def export_web(
    data_dir: Path = typer.Option(Path("data"), "--data-dir"),
    out_dir: Path = typer.Option(Path("web/public/data"), "--out-dir"),
) -> None:
    """Export compact GeoJSON/JSON bundles for the static web observatory."""
    with LakehouseStore(data_dir) as store:
        paths = export_web_bundles(store, out_dir=out_dir)
    console.print(f"[green]Exported web bundles: {paths}[/green]")


@app.command("export-fair")
def export_fair(
    data_dir: Path = typer.Option(Path("data"), "--data-dir"),
    out_dir: Path = typer.Option(Path("data/exports"), "--out-dir"),
) -> None:
    """Export FAIR Parquet, RFC-4180 CSVs, and Frictionless datapackage.json."""
    with LakehouseStore(data_dir) as store:
        paths = export_fair_bundle(store, out_dir=out_dir)
    console.print(f"[green]Exported FAIR bundle: {paths}[/green]")


@app.command("sync-ea")
def sync_ea(
    year: str = typer.Option("2025", "--year", help="Return year (e.g. 2025 or 'all')."),
    england_only: bool = typer.Option(
        False, "--england-only", help="Sync England EA only (skip Wales & Scotland)."
    ),
    data_dir: Path = typer.Option(Path("data"), "--data-dir"),
) -> None:
    """Fetch UK Annual Returns (England EA + Wales + Scotland) and cross-walk assets."""
    with LakehouseStore(data_dir) as store:
        stats = asyncio.run(
            sync_ea_annual_returns(
                store,
                year=year,
                include_wales_scotland=not england_only,
            )
        )
    console.print(
        f"[green]Synced {stats.rows_stored:,} UK annual return rows; matched {stats.assets_matched:,} "
        f"live assets ({stats.coastal_assets_identified:,} coastal/shellfish).[/green]"
    )


@app.command("backfill-thames")
def backfill_thames(
    since_days: int = typer.Option(14, "--since-days", help="Lookback days for Thames /alerts."),
    data_dir: Path = typer.Option(Path("data"), "--data-dir"),
) -> None:
    """Backfill historical Thames Water Start/Stop alerts into SpillEvents."""
    with LakehouseStore(data_dir) as store:
        stats = asyncio.run(backfill_thames_history(store, since_days=since_days))
    console.print(
        f"[green]Fetched {stats.alerts_fetched:,} alerts ({stats.pages_fetched} pages); "
        f"paired {stats.events_paired:,} events ({stats.open_events} ongoing).[/green]"
    )


@app.command()
def analyze(
    days: int = typer.Option(7, "--days", help="Lookback days for rainfall & tide telemetry."),
    offline_env: bool = typer.Option(False, "--offline-env", help="Use cached env_timeseries only."),
    data_dir: Path = typer.Option(Path("data"), "--data-dir"),
) -> None:
    """Run full forensic enrichment: 12/24h blocks, dry-day attribution, tidal cycles, blackouts."""
    with LakehouseStore(data_dir) as store:
        summary = run_forensic_analysis(
            store,
            days=days,
            fetch_live_env=not offline_env,
            out_json=data_dir / "exports" / "forensic_audit.json",
        )
    console.print(f"[green]Forensic analysis complete:[/green] {summary}")


@app.command("train-anomaly")
def train_anomaly(
    company: str = typer.Option("thames_water", "--company", "-c"),
    days: int = typer.Option(14, "--days"),
    data_dir: Path = typer.Option(Path("data"), "--data-dir"),
) -> None:
    """Train temporal SensorHealthModel on real spill+rain data and flag anomalies."""
    with LakehouseStore(data_dir) as store:
        report = asyncio.run(
            train_and_score_company(
                store,
                company=company,
                days=days,
                out_json=data_dir / "exports" / "anomaly_report.json",
            )
        )
    console.print(f"[green]Anomaly model validation:[/green] {report['validation_metrics']}")
    console.print(
        f"Suspected FP hours: {report['suspected_false_positive_hours']} | "
        f"Suspected FN hours: {report['suspected_false_negative_hours']}"
    )


@app.command("sync-snapshots")
def sync_snapshots(
    backend: str = typer.Option("gh-release", "--backend", help="Storage backend: 'gh-release' or 's3'."),
    bucket: str = typer.Option("", "--bucket", help="S3/R2 bucket (or R2_BUCKET env)."),
    repo: str = typer.Option("", "--repo", help="GitHub repo owner/name for gh-release."),
    date: str = typer.Option("", "--date", help="UTC date YYYY-MM-DD (defaults to today)."),
    data_dir: Path = typer.Option(Path("data"), "--data-dir"),
) -> None:
    """Sync local snapshots to persistent GitHub Releases or object storage."""
    if backend == "s3":
        stats = sync_to_s3(data_dir / "snapshots", bucket=bucket or None)
    elif backend == "gh-release":
        with LakehouseStore(data_dir) as store:
            stats = sync_to_gh_release(store, repo=repo or None, date_str=date or None)
    else:
        raise typer.BadParameter("backend must be 's3' or 'gh-release'")
    console.print(
        f"[green]Synced ({stats.backend}): uploaded={stats.uploaded}, "
        f"skipped={stats.skipped} -> {stats.target}[/green]"
    )


@app.command("pull-snapshots")
def pull_snapshots(
    backend: str = typer.Option("gh-release", "--backend", help="Storage backend: 'gh-release'."),
    repo: str = typer.Option("", "--repo", help="GitHub repo owner/name."),
    days: int = typer.Option(14, "--days", help="Number of recent UTC days to pull."),
    data_dir: Path = typer.Option(Path("data"), "--data-dir"),
) -> None:
    """Pull archived Parquet observations from GitHub Releases into DuckDB."""
    if backend != "gh-release":
        raise typer.BadParameter("Only 'gh-release' is currently supported for pull-snapshots")
    with LakehouseStore(data_dir) as store:
        rows = pull_from_gh_release(store, repo=repo or None, days=days)
    console.print(f"[green]Pulled {rows:,} archived observation rows into DuckDB.[/green]")


@app.command("monthly-report")
def monthly_report(
    month: str = typer.Option("", "--month", help="Target YYYY-MM (optional)."),
    previous_month: bool = typer.Option(
        False,
        "--previous-month",
        help="Report on previous UTC month (falls back to latest available).",
    ),
    out_dir: Path = typer.Option(Path("reports/monthly"), "--out-dir"),
    data_dir: Path = typer.Option(Path("data"), "--data-dir"),
) -> None:
    """Generate a compact monthly forensic Markdown report and update index."""
    with LakehouseStore(data_dir) as store:
        path = generate_monthly_report(
            store,
            year_month=month or None,
            previous_month=previous_month,
            out_dir=out_dir,
        )
    console.print(f"[green]Generated monthly report: {path}[/green]")


@app.command("coastal-study")
def coastal_study(
    offline: bool = typer.Option(False, "--offline", help="Use cached ERA5/BWQ files only."),
    out_md: Path = typer.Option(Path("reports/solent_coastal_deep_dive.md"), "--out-md"),
    data_dir: Path = typer.Option(Path("data"), "--data-dir"),
) -> None:
    """Run Track 3: Solent & Southern Coast 2020-2023 ERA5, tidal & E. coli deep-dive."""
    with LakehouseStore(data_dir) as store:
        res = run_coastal_deep_dive(
            store,
            fetch_live=not offline,
            out_md=out_md,
            out_json=data_dir / "exports" / "coastal_study.json",
        )
    console.print(
        f"[green]Coastal study complete:[/green] dry-day={res['genuine_dry_day_pct']}%, "
        f"'non-impacting' >=1 tidal cycle={res['non_impacting_ge_1_tidal_cycle_pct']}%, "
        f"report={out_md}"
    )


@app.command("sync-rivers")
def sync_rivers(
    source: str = typer.Option(
        "orn",
        "--source",
        help="Hydrography source: 'orn' (OpenRiversNetwork v2 + MSC hybrid) | 'os' (OS Open Rivers).",
    ),
    force_download: bool = typer.Option(
        False, "--force-download", help="Re-download river network GeoPackage."
    ),
    data_dir: Path = typer.Option(Path("data"), "--data-dir"),
) -> None:
    """Download GB river network, classify hydrological receptors, and snap outfalls."""
    src_mode = source.strip().lower()
    if src_mode not in ("orn", "os"):
        raise typer.BadParameter("source must be 'orn' or 'os'")

    cache_dir = data_dir / "cache"
    if src_mode == "orn":
        orn_path = download_orn_v2(cache_dir=cache_dir, force=force_download)
        os_path = download_os_open_rivers(cache_dir=cache_dir, force=False)
    else:
        os_path = download_os_open_rivers(cache_dir=cache_dir, force=force_download)

    with LakehouseStore(data_dir) as store:
        ea_cnt = int(
            store.conn.sql("SELECT COUNT(*) FROM ea_annual_returns").limit(1).fetchall()[0][0]
        )
        if ea_cnt > 0:
            apply_ea_crosswalk(store)
        rec_summary = classify_all_assets(
            store, out_json=data_dir / "exports" / "hydro_receptors.json"
        )
        if src_mode == "orn":
            riv_stats = ingest_orn_v2(store, orn_path, os_gpkg_path=os_path)
        else:
            riv_stats = ingest_os_open_rivers(store, os_path)
        snap_stats = snap_assets_to_rivers(store)

    reach_pct = (
        round(riv_stats.reachable_links / riv_stats.links_stored * 100.0, 2)
        if riv_stats.links_stored
        else 0.0
    )
    console.print(
        f"[green]Rivers synced ({riv_stats.source}):[/green] {riv_stats.links_stored:,} links "
        f"({riv_stats.reachable_links:,} / {reach_pct}% sea-connected, "
        f"{riv_stats.sea_outlets:,} sea outlets, hybrid={riv_stats.hybrid_links_added:,}, "
        f"inland_sinks={riv_stats.inland_sinks:,}), "
        f"snapped {snap_stats.snapped_total:,}/{snap_stats.eligible_assets:,} eligible outfalls "
        f"(high={snap_stats.snapped_high_conf:,}, med={snap_stats.snapped_medium_conf:,}); "
        f"non-river inland={rec_summary['non_river_inland_assets']:,}."
    )


@app.command("model-transport")
def model_transport(
    hours: int = typer.Option(72, "--hours", help="Hourly lookback window to simulate."),
    flow_mode: str = typer.Option(
        "gauged", "--flow-mode", help="River flow regime: low_flow | gauged | storm_flow."
    ),
    offline_env: bool = typer.Option(
        False, "--offline-env", help="Skip live EA flow & Open-Meteo marine fetches."
    ),
    data_dir: Path = typer.Option(Path("data"), "--data-dir"),
) -> None:
    """Run multi-spill 1D river transport + unified 2D coastal plume dispersion."""
    import json

    import httpx

    flow_readings = []
    if not offline_env:
        async def _get_flows():
            headers = {"User-Agent": "csodata-observatory/2.0 (+https://github.com/csodata)"}
            async with httpx.AsyncClient(timeout=25.0, headers=headers, follow_redirects=True) as c:
                return await fetch_ea_latest_river_flows(c)

        flow_readings = asyncio.run(_get_flows())

    with LakehouseStore(data_dir) as store:
        if flow_readings:
            store.upsert_env_timeseries(flow_readings)
        riv_res = run_river_transport(
            store,
            hours=hours,
            flow_mode=flow_mode,
            flow_readings=flow_readings,
        )
        plume_res = simulate_coastal_plumes(
            store,
            riv_res,
            fetch_live_marine=not offline_env,
        )
        impacted_geo = export_impacted_river_geojson(store, riv_res)

    exports_dir = data_dir / "exports"
    exports_dir.mkdir(parents=True, exist_ok=True)
    geo_path = exports_dir / "river_network_impacted.geojson"
    geo_path.write_text(json.dumps(impacted_geo, separators=(",", ":")), encoding="utf-8")

    # Build compact columnar timeline JSON keyed by feature index
    lid_to_fid = {f["properties"]["lid"]: f["id"] for f in impacted_geo["features"]}
    n_frames = len(riv_res.timestamps)
    reach_frames: list[list[list[Any]]] = [[] for _ in range(n_frames)]
    for lid, b_series in riv_res.reach_bact.items():
        fid = lid_to_fid.get(lid)
        if fid is None:
            continue
        p_series = riv_res.reach_pers[lid]
        s_series = riv_res.reach_spillers[lid]
        d_series = riv_res.reach_cum_pers[lid]
        for t_i in range(n_frames):
            if p_series[t_i] >= 0.04 or s_series[t_i] > 0:
                reach_frames[t_i].append(
                    [
                        fid,
                        round(b_series[t_i], 2),
                        round(p_series[t_i], 2),
                        s_series[t_i],
                        round(d_series[t_i], 2),
                    ]
                )

    timeline = {
        "timestamps": riv_res.timestamps,
        "flow_mode": flow_mode,
        "gauges_matched": riv_res.gauges_matched,
        "events_modeled": riv_res.events_modeled,
        "marine_sources": plume_res["marine_sources"],
        "river_mouth_sources": plume_res.get("river_mouth_sources", 0),
        "direct_coastal_sources": plume_res.get("direct_coastal_sources", 0),
        "reach_frames": reach_frames,
        "puff_frames": plume_res["puff_frames"],
        "reach_contributors": riv_res.reach_contributors,
        "river_mouths": [
            {
                "outlet_node_id": m["outlet_node_id"],
                "basin_id": m["basin_id"],
                "basin_name": m["basin_name"],
                "lat": m["lat"],
                "lon": m["lon"],
                "max_spillers": m["max_spillers"],
                "total_pers_dose": m["total_pers_dose"],
                "top_contributors": m["top_contributors"],
            }
            for m in sorted(
                riv_res.mouth_fluxes.values(), key=lambda x: -x["total_pers_dose"]
            )[:50]
        ],
        "top_basins": riv_res.top_basins,
        "bathing_water_attribution": plume_res["bathing_water_attribution"],
    }
    tl_path = exports_dir / "transport_timeline.json"
    tl_path.write_text(json.dumps(timeline, separators=(",", ":")), encoding="utf-8")

    console.print(
        f"[green]Transport model complete:[/green] {riv_res.events_modeled:,} river events, "
        f"{len(impacted_geo['features']):,} impacted reaches, "
        f"{plume_res['marine_sources']:,} marine sources "
        f"({plume_res.get('river_mouth_sources', 0)} river mouths + "
        f"{plume_res.get('direct_coastal_sources', 0)} direct coastal)."
    )


if __name__ == "__main__":
    app()
