"""Typer CLI entrypoint for csodata v2."""

from __future__ import annotations

import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import typer
from rich.console import Console
from rich.markup import escape
from rich.table import Table

from csodata.analytics.coastal_plume import (
    EARLIER_FIELD_FILES,
    EARLIER_PARTICLES_FILE,
    PARTICLE_LIFETIME_H,
    PLUME_BACT_FILE,
    PLUME_FIELD_FILE,
    PLUME_PARTICLES_FILE,
    encode_particles,
    encode_plume_field,
    simulate_coastal_plumes,
    worker_count,
)
from csodata.analytics.coastal_study import describe_bwq_linkage, run_coastal_deep_dive
from csodata.analytics.monthly_report import generate_monthly_report
from csodata.analytics.pipeline import run_forensic_analysis
from csodata.analytics.receptors import classify_all_assets
from csodata.analytics.river_mouths import apply_river_mouths
from csodata.analytics.river_transport import (
    EARLIER_TIMELINE_FILE,
    ROUTING_LOOKBACK_HOURS,
    build_outfall_frames,
    build_reach_frames,
    export_impacted_river_geojson,
    run_river_transport,
    timeline_hours,
)
from csodata.analytics.spatial_and_capacity import run_paper1_supplements
from csodata.analytics.timestamp_revisions import (
    combine,
    history_dir,
    read_history,
    scan_revisions,
    write_history,
)
from csodata.analytics.wwtw_forensics import (
    build_wwtw_forensics_bundle,
    run_wwtw_forensics,
)
from csodata.export.fair import export_fair_bundle
from csodata.export.web_bundle import export_web_bundles
from csodata.ingest.adapters import ADAPTERS
from csodata.ingest.bathing_samples import (
    SAMPLES_ASSET,
    fetch_solent_samples,
    load_samples,
    write_samples,
)
from csodata.ingest.consents import (
    sync_ea_consented_discharges,
    sync_nrw_consented_discharges,
)
from csodata.ingest.ea_registry import apply_ea_crosswalk, sync_ea_annual_returns
from csodata.ingest.environment import (
    enrich_company_environment,
    fetch_ea_flow_history,
    fetch_ea_latest_river_flows,
    fetch_ea_river_flow_stations,
    flow_station_coords,
)
from csodata.ingest.legacy_beachbuoy import (
    DEFAULT_LEGACY_URL,
    generate_legacy_reaudit_report,
    import_legacy_beachbuoy,
)
from csodata.ingest.poller import poll_companies
from csodata.ingest.radar import (
    EARLIER_RAIN_FILE,
    RAIN_RADAR_FILE,
    encode_rain_radar,
    max_map_bytes,
    parse_hour,
    sync_radar_hours,
)
from csodata.ingest.reconstructor import reconstruct_all_live_events
from csodata.ingest.rivers import (
    download_orn_v2,
    download_os_open_rivers,
    ingest_orn_v2,
    ingest_os_open_rivers,
    snap_assets_to_rivers,
)
from csodata.ingest.sector_rain import (
    RAIN_ASSET,
    fetch_sector_rain,
    load_sector_rain,
    write_sector_rain,
)
from csodata.ingest.sensors import apply_sensor_crosswalk, import_sensor_csv
from csodata.ingest.source_copy import SourceCopy, read_source_copy, refresh_source_copy
from csodata.ingest.thames_history import backfill_thames_history
from csodata.ingest.wwtw_flows import (
    fetch_ea_hydrology_wq_samples,
    fetch_ea_national_ammonium_sondes,
    import_ea_dwf_permits,
    import_mcerts_flow_csv,
    import_osm_quality_csv,
)
from csodata.ml.anomaly import train_and_score_company
from csodata.storage import LakehouseStore
from csodata.sync import (
    pull_from_gh_release,
    pull_monitor_list,
    pull_revision_files,
    push_revision_files,
    sync_to_gh_release,
    sync_to_s3,
)

app = typer.Typer(
    name="csodata",
    help="UK Forensic & Coastal Combined Sewer Overflow (CSO) Observatory CLI.",
    no_args_is_help=True,
)
console = Console()


def _warn(title: str, message: str) -> None:
    """Print a warning. In GitHub Actions it also shows on the summary page of the run."""
    if os.environ.get("GITHUB_ACTIONS") == "true":
        text = message.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
        typer.echo(f"::warning title={title}::{text}")
    else:
        console.print(f"{title}: {message}", style="yellow", markup=False)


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
    table.add_column("Monitors", justify="right")
    table.add_column("Missing", justify="right")
    table.add_column("Discharging", justify="right")
    table.add_column("Offline", justify="right")

    for o in outcomes:
        table.add_row(
            o.company,
            o.status,
            str(o.asset_count),
            str(o.missing_count),
            str(o.discharging_count),
            str(o.offline_count),
        )
    console.print(table)
    # Below the table, because a workflow log is 80 characters wide and would cut them short.
    for o in outcomes:
        if o.note:
            _warn(f"{o.company} poll {o.status}", o.note)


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
        apply_sensor_crosswalk(store)
    console.print(
        f"[green]Synced {stats.rows_stored:,} UK annual return rows; matched {stats.assets_matched:,} "
        f"live assets ({stats.coastal_assets_identified:,} coastal/shellfish).[/green]"
    )


@app.command("import-sensors")
def import_sensors(
    csv_path: Path = typer.Argument(..., exists=True, readable=True, help="Path to EIR/FOI sensor CSV."),
    company: str = typer.Option("", "--company", "-c", help="Optional company key (e.g. thames_water)."),
    source_ref: str = typer.Option("", "--source-ref", help="EIR/FOI reference label."),
    data_dir: Path = typer.Option(Path("data"), "--data-dir"),
) -> None:
    """Import disclosed CSO sensor/logger hardware CSV (from EIR/FOI) and cross-walk to assets."""
    with LakehouseStore(data_dir) as store:
        stats = import_sensor_csv(
            store,
            csv_path=csv_path,
            company=company or None,
            source_eir_ref=source_ref or None,
        )
    console.print(
        f"[green]Imported {stats.rows_stored:,} sensor records (from {stats.rows_read:,} CSV rows); "
        f"matched {stats.assets_matched:,} live assets.[/green]"
    )
    if stats.by_sensor_type:
        tbl = Table(title="Imported Sensor Types")
        tbl.add_column("Canonical Type")
        tbl.add_column("Count", justify="right")
        for stype, cnt in stats.by_sensor_type.items():
            tbl.add_row(stype, f"{cnt:,}")
        console.print(tbl)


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
    for (permit, location), n in stats.unplaced.items():
        console.print(
            f"[yellow]Not stored: {n:,} discharges at '{location}' (permit {permit}). "
            "Neither the polls nor the status feed show which monitor it is.[/yellow]"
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
    days: int = typer.Option(
        14, "--days", help="Number of recent UTC days to pull (0 for the monitor list only)."
    ),
    data_dir: Path = typer.Option(Path("data"), "--data-dir"),
) -> None:
    """Pull archived observations, and the list of monitors, from GitHub Releases into DuckDB."""
    if backend != "gh-release":
        raise typer.BadParameter("Only 'gh-release' is currently supported for pull-snapshots")
    with LakehouseStore(data_dir) as store:
        rows = pull_from_gh_release(store, repo=repo or None, days=days)
        monitors = pull_monitor_list(store, repo=repo or None)
    console.print(
        f"[green]Pulled {rows:,} archived observation rows and a list of {monitors:,} monitors "
        "into DuckDB.[/green]"
    )
    if not monitors:
        _warn(
            "Monitor list not loaded",
            "no list from the last 48 hours was found, so the next poll may not notice monitors "
            "that a feed leaves out.",
        )


@app.command()
def revisions(
    pull: bool = typer.Option(False, "--pull", help="First download the stored history from GitHub Releases."),
    push: bool = typer.Option(False, "--push", help="Upload changed monthly files. Implies --pull."),
    repo: str = typer.Option("", "--repo", help="GitHub repo owner/name."),
    data_dir: Path = typer.Option(Path("data"), "--data-dir"),
) -> None:
    """Find discharge times that feeds changed, and add them to the monthly history files."""
    with LakehouseStore(data_dir) as store:
        directory = history_dir(store)
        if pull or push:
            # A failed download stops here, so an upload can never replace the history.
            pull_revision_files(directory, repo=repo or None)
        history = combine(read_history(directory), scan_revisions(store))
        changed = write_history(directory, history)
    if push:
        push_revision_files(changed, repo=repo or None)
    console.print(
        f"[green]{len(history.rows):,} revised times on record; "
        f"{len(changed)} monthly file(s) changed{' and uploaded' if push else ''}.[/green]"
    )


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
    out_md: Path = typer.Option(Path("reports/solent_coastal_deep_dive.md"), "--out-md"),
    data_dir: Path = typer.Option(Path("data"), "--data-dir"),
) -> None:
    """Run Track 3: Solent & Southern Coast 2020-2023 rainfall, tidal & E. coli deep-dive.

    Uses rainfall and samples kept in the package, and makes no requests.
    """
    with LakehouseStore(data_dir) as store:
        res = run_coastal_deep_dive(
            store,
            out_md=out_md,
            out_json=data_dir / "exports" / "coastal_study.json",
        )
    console.print(
        f"[green]Coastal study complete:[/green] dry-day={res['genuine_dry_day_pct']}%, "
        f"'non-impacting' >=1 tidal cycle={res['non_impacting_ge_1_tidal_cycle_pct']}%, "
        f"report={out_md}"
    )
    linkage = res["solent_bwq_linkage"]
    colour = "green" if linkage["total_samples_2021_2023"] else "yellow"
    console.print(f"[{colour}]Bathing water samples:[/{colour}] {escape(describe_bwq_linkage(linkage))}")


@app.command("sync-sector-rain")
def sync_sector_rain_cmd(
    refresh: bool = typer.Option(False, "--refresh", help="Fetch again even if the file is held."),
    out: Path = typer.Option(RAIN_ASSET, "--out", help="Defaults to the file in the package."),
) -> None:
    """Fetch the 2020-2023 Open-Meteo rainfall for the coastal study, once. Not part of the site build."""
    import httpx

    if not refresh:
        try:
            load_sector_rain(out)
        except ValueError:
            pass
        else:
            console.print(f"Rainfall held in {out}. Nothing requested.")
            return

    async def _fetch() -> dict[str, list[float]]:
        headers = {"User-Agent": "csodata-observatory/2.0 (+https://github.com/csodata)"}
        async with httpx.AsyncClient(timeout=45.0, headers=headers, follow_redirects=True) as client:
            return await fetch_sector_rain(client)

    try:
        series = asyncio.run(_fetch())
    except (httpx.HTTPError, ValueError) as exc:
        console.print(f"[red]Rainfall not fetched, nothing written:[/red] {escape(f'{type(exc).__name__}: {exc}')}")
        raise typer.Exit(1) from exc
    write_sector_rain(series, out)
    console.print(f"[green]Rainfall for {len(series)} sectors written to {out}[/green]")


@app.command("sync-solent-samples")
def sync_solent_samples_cmd(
    refresh: bool = typer.Option(False, "--refresh", help="Fetch again even if the file is held."),
    out: Path = typer.Option(SAMPLES_ASSET, "--out", help="Defaults to the file in the package."),
    data_dir: Path = typer.Option(Path("data"), "--data-dir"),
) -> None:
    """Fetch the 2021-2023 Environment Agency samples for the Solent study, once.

    Not part of the site build. Needs the list of waters that sync-protected-waters keeps.
    """
    import httpx

    held, _ = load_samples(out)
    if held and not refresh:
        console.print(f"{len(held):,} samples held in {out}. Nothing requested.")
        return
    waters = read_source_copy(data_dir / "cache" / "protected_waters.json").rows
    if not waters:
        console.print("[red]No list of bathing waters held. Run sync-protected-waters first.[/red]")
        raise typer.Exit(1)

    async def _fetch() -> list[dict]:
        headers = {"User-Agent": "csodata-observatory/2.0 (+https://github.com/csodata)"}
        async with httpx.AsyncClient(timeout=35.0, headers=headers, follow_redirects=True) as client:
            return await fetch_solent_samples(client, waters)

    try:
        rows = asyncio.run(_fetch())
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        console.print(f"[red]Samples not fetched, nothing written:[/red] {escape(f'{type(exc).__name__}: {exc}')}")
        raise typer.Exit(1) from exc
    write_samples(rows, out)
    console.print(f"[green]{len(rows):,} samples written to {out}[/green]")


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
        mouth_stats = apply_river_mouths(store)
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
        f"mouths corrected {mouth_stats['applied']:,}/{mouth_stats['mouths']:,}, "
        f"snapped {snap_stats.snapped_total:,}/{snap_stats.eligible_assets:,} eligible outfalls "
        f"(high={snap_stats.snapped_high_conf:,}, med={snap_stats.snapped_medium_conf:,}); "
        f"non-river inland={rec_summary['non_river_inland_assets']:,}."
    )


@app.command("build-water-mask")
def build_water_mask(
    shapefile: Path = typer.Argument(
        ...,
        exists=True,
        readable=True,
        help="land_polygons.shp from osmdata.openstreetmap.de land-polygons-split-4326.zip.",
    ),
    data_dir: Path = typer.Option(Path("data"), "--data-dir"),
    package: bool = typer.Option(
        False,
        "--package",
        help="Also write the packaged copy (src/csodata/export/assets) that scheduled builds use.",
    ),
    islands: list[Path] = typer.Option(
        [],
        "--islands",
        exists=True,
        readable=True,
        help="Overpass JSON of natural=coastline ways, for islands missing from the extract.",
    ),
) -> None:
    """Rasterise OSM land polygons to the 100 m GB mask used by the coastal plume model."""
    from csodata.analytics.water_mask import (
        MASK_CELL_M,
        MASK_SOURCE_OSM,
        add_islands,
        build_osm_land_grid,
        coastline_rings,
        mask_cache_path,
        missing_land,
        save_mask,
    )

    grid, coast = build_osm_land_grid(shapefile, cell_m=MASK_CELL_M)
    for path in islands:
        add_islands(grid, coast, coastline_rings(path), MASK_CELL_M)
    absent = missing_land(grid, MASK_CELL_M)
    if absent:
        console.print(
            f"[red]Nothing written:[/red] the source has no land at {', '.join(absent)}. "
            "Use a newer extract, or pass the island's coastline with --islands."
        )
        raise typer.Exit(code=1)
    out = mask_cache_path(data_dir)
    save_mask(out, grid, MASK_CELL_M, MASK_SOURCE_OSM, coast=coast)
    if package:
        from csodata.analytics.water_mask import PACKAGED_MASK_PATH

        save_mask(PACKAGED_MASK_PATH, grid, MASK_CELL_M, MASK_SOURCE_OSM, coast=coast)
        console.print(f"[green]Packaged copy written:[/green] {PACKAGED_MASK_PATH}")
    console.print(
        f"[green]Water mask written:[/green] {out} ({grid.shape[1]}x{grid.shape[0]} cells, "
        f"{grid.mean() * 100:.1f}% land)"
    )


@app.command("build-river-mouths")
def build_river_mouths(
    official: list[Path] = typer.Option(
        [],
        "--official",
        exists=True,
        readable=True,
        help="WGS84 GeoJSON of WFD transitional water bodies (EA or NRW). Repeat for each file.",
    ),
    source: str = typer.Option("orn", "--source", help="River network: 'orn' | 'os'."),
    out: Path | None = typer.Option(None, "--out", help="Output file. Default: the packaged copy."),
    data_dir: Path = typer.Option(Path("data"), "--data-dir"),
) -> None:
    """Find where each river meets the sea and write the packaged river mouths.

    Reads the supplied network from the cached GeoPackages into a temporary store, so
    the lakehouse is not changed. Run `sync-rivers` afterwards to apply the result.
    """
    import tempfile

    from csodata.analytics.river_mouths import (
        PACKAGED_MOUTHS_PATH,
        build_shore_grids,
        find_river_mouths,
        rasterise_official,
        save_mouths,
    )
    from csodata.analytics.water_mask import find_mask_path, load_mask

    mask_path = find_mask_path(data_dir)
    mask = load_mask(mask_path) if mask_path is not None else None
    if mask is None:
        raise typer.BadParameter("No shoreline mask found. Run build-water-mask first.")
    land, cell_m, _source, _coast = mask
    cache_dir = data_dir / "cache"
    os_path = download_os_open_rivers(cache_dir=cache_dir)
    with tempfile.TemporaryDirectory() as tmp, LakehouseStore(Path(tmp)) as store:
        if source.strip().lower() == "orn":
            ingest_orn_v2(store, download_orn_v2(cache_dir=cache_dir), os_gpkg_path=os_path)
        else:
            ingest_os_open_rivers(store, os_path)
        grids = build_shore_grids(land, cell_m)
        body = rasterise_official(official, land.shape, cell_m) if official else None
        mouths = find_river_mouths(store, grids, body)
    target = out or PACKAGED_MOUTHS_PATH
    save_mouths(target, mouths)
    over_1km = sum(m.main_stem and m.moved_m > 1000.0 for m in mouths)
    console.print(
        f"[green]River mouths written:[/green] {target} ({len(mouths):,} mouths, "
        f"{over_1km:,} rivers moved more than 1 km)"
    )


@app.command("model-transport")
def model_transport(
    hours: int = typer.Option(192, "--hours", help="Hours of timeline to model."),
    stats_hours: int = typer.Option(
        72,
        "--stats-hours",
        help="Latest hours that totals, rankings and the first map download cover. "
        "Earlier hours go to separate files.",
    ),
    flow_mode: str = typer.Option(
        "gauged", "--flow-mode", help="River flow regime: low_flow | gauged | storm_flow."
    ),
    offline_env: bool = typer.Option(
        False, "--offline-env", help="Skip live EA flow & Open-Meteo marine fetches."
    ),
    workers: int = typer.Option(0, "--workers", help="Parallel jobs. 0 uses every processor."),
    data_dir: Path = typer.Option(Path("data"), "--data-dir"),
) -> None:
    """Run multi-spill 1D river transport + unified 2D coastal plume dispersion."""
    import json
    import zlib

    import httpx

    flow_readings = []
    flow_history = []
    workers = workers or worker_count()
    # The model window ends at the latest monitor observation, which can be older than now.
    with LakehouseStore(data_dir) as store:
        first_poll, latest = store.conn.execute(
            "SELECT MIN(observed_at_utc), MAX(observed_at_utc) FROM monitor_observations "
            "WHERE asset_uid NOT LIKE 'southern_water_legacy:%'"
        ).fetchall()[0]
    model_end = latest or datetime.now(UTC)
    hours = timeline_hours(hours, stats_hours, first_poll, model_end)
    lead_hours = int(PARTICLE_LIFETIME_H)
    if not offline_env:
        async def _get_flows():
            headers = {"User-Agent": "csodata-observatory/2.0 (+https://github.com/csodata)"}
            async with httpx.AsyncClient(timeout=60.0, headers=headers, follow_redirects=True) as c:
                try:
                    stations = await fetch_ea_river_flow_stations(c, limit=1500)
                except httpx.HTTPError:
                    stations = []
                latest = await fetch_ea_latest_river_flows(c, stations=stations or None)
                # Hourly gauge flows from the earliest routed release to now, so river
                # speed follows the hydrograph instead of one reading.
                history = await fetch_ea_flow_history(
                    c,
                    model_end - timedelta(hours=hours + lead_hours + ROUTING_LOOKBACK_HOURS + 2),
                    datetime.now(UTC),
                    data_dir / "cache" / "ea_flow",
                    flow_station_coords(stations),
                )
                return latest, history

        flow_readings, flow_history = asyncio.run(_get_flows())
        console.print(
            f"EA flow: {len(flow_readings)} latest readings, "
            f"{len({m.station_id for m in flow_history})} gauges with hourly history"
        )

    with LakehouseStore(data_dir) as store:
        if flow_readings:
            store.upsert_env_timeseries(flow_readings)
        riv_res = run_river_transport(
            store,
            hours=hours,
            flow_mode=flow_mode,
            flow_readings=flow_history + flow_readings,
            stats_hours=stats_hours,
            lead_hours=lead_hours,
            workers=workers,
        )
        plume_res = simulate_coastal_plumes(
            store,
            riv_res,
            fetch_live_marine=not offline_env,
            cache_dir=data_dir / "cache" / "plume",
            workers=workers,
        )
        impacted_geo = export_impacted_river_geojson(store, riv_res)
        outfall_uids, outfall_frames, outfall_recent_frames = build_outfall_frames(
            store, riv_res.timestamps
        )

    exports_dir = data_dir / "exports"
    exports_dir.mkdir(parents=True, exist_ok=True)
    geo_path = exports_dir / "river_network_impacted.geojson"
    geo_path.write_text(json.dumps(impacted_geo, separators=(",", ":")), encoding="utf-8")

    lid_to_fid = {f["properties"]["lid"]: f["id"] for f in impacted_geo["features"]}
    since = riv_res.stats_from
    reach_frames, reach_totals = build_reach_frames(riv_res, lid_to_fid)

    earlier: dict[str, Any] | None = None
    if since:
        earlier = {
            "timestamps": riv_res.timestamps[:since],
            "reach_frames": reach_frames[:since],
            # Load that has passed each reach by the end of these hours. Add it to the main
            # file's totals, which start from zero, to add up over both.
            "reach_totals": reach_totals,
            "outfall_frames": outfall_frames[:since],
            "outfall_recent_frames": outfall_recent_frames[:since],
        }

    timeline = {
        "timestamps": riv_res.timestamps[since:],
        "flow_mode": flow_mode,
        "gauges_matched": riv_res.gauges_matched,
        "gauges_with_history": riv_res.gauges_with_history,
        "events_modeled": riv_res.events_modeled,
        "marine_sources": plume_res["marine_sources"],
        "river_mouth_sources": plume_res.get("river_mouth_sources", 0),
        "direct_coastal_sources": plume_res.get("direct_coastal_sources", 0),
        "land_repositioned_sources": plume_res.get("land_repositioned_sources", 0),
        "unplaceable_sources": plume_res.get("unplaceable_sources", 0),
        "shoreline_contacts": plume_res.get("shoreline_contacts", 0),
        "forcing_tier": plume_res.get("forcing_tier", "synthetic"),
        "mask_source": plume_res.get("mask_source", ""),
        "land_cells_nonzero": plume_res.get("land_cells_nonzero", 0),
        "reach_frames": reach_frames[since:],
        # Last frame only, for the static hero image; the map loads plume_particles.bin.
        "particle_snapshot": (plume_res["particle_frames"] or [[]])[-1],
        "outfall_uids": outfall_uids,
        "outfall_frames": outfall_frames[since:],
        "outfall_recent_frames": outfall_recent_frames[since:],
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
            )
            if m["total_pers_dose"] > 0.0
        ],
        "top_basins": riv_res.top_basins,
        "bathing_water_attribution": plume_res["bathing_water_attribution"],
    }
    layers: dict[str, bytes] = {}
    with ThreadPoolExecutor(2) as pool:
        fields = [
            pool.submit(encode_plume_field, plume_res[key], files)
            for key, files in (
                ("plume_field", (PLUME_FIELD_FILE, PLUME_BACT_FILE)),
                ("plume_field_earlier", EARLIER_FIELD_FILES),
            )
            if plume_res.get(key)
        ]
        for field in fields:
            layers |= field.result()
    if plume_res.get("plume_field"):
        layers[PLUME_PARTICLES_FILE] = encode_particles(plume_res["particle_frames"])
    if earlier is not None:
        layers[EARLIER_TIMELINE_FILE] = json.dumps(earlier, separators=(",", ":")).encode()
        if plume_res.get("plume_field_earlier"):
            layers[EARLIER_PARTICLES_FILE] = encode_particles(plume_res["particle_frames_earlier"])
        timeline["earlier_from"] = riv_res.timestamps[0]
        # What the map downloads for these hours, with the JSON compressed as it is served.
        plume_bytes = len(layers.get(EARLIER_FIELD_FILES[0], b""))
        json_bytes = len(zlib.compress(layers[EARLIER_TIMELINE_FILE], 6))
        timeline["earlier_mb"] = round((plume_bytes + json_bytes) / 1e6, 1)
    tl_path = exports_dir / "transport_timeline.json"
    tl_path.write_text(json.dumps(timeline, separators=(",", ":")), encoding="utf-8")
    for name in (
        PLUME_FIELD_FILE,
        PLUME_BACT_FILE,
        PLUME_PARTICLES_FILE,
        EARLIER_TIMELINE_FILE,
        *EARLIER_FIELD_FILES,
        EARLIER_PARTICLES_FILE,
    ):
        path = exports_dir / name
        if name in layers:
            path.write_bytes(layers[name])
        else:
            path.unlink(missing_ok=True)

    console.print(
        f"[green]Transport model complete:[/green] {hours} h timeline, "
        f"{riv_res.events_modeled:,} river events, "
        f"{len(impacted_geo['features']):,} impacted reaches, "
        f"{plume_res['marine_sources']:,} marine sources "
        f"({plume_res.get('river_mouth_sources', 0)} river mouths + "
        f"{plume_res.get('direct_coastal_sources', 0)} direct coastal); "
        f"{plume_res.get('land_repositioned_sources', 0):,} shoreline releases "
        f"repositioned; forcing tier {plume_res.get('forcing_tier', 'synthetic')}; "
        f"mask {plume_res.get('mask_source', '')}; "
        f"{plume_res.get('land_cells_nonzero', 0)} non-zero land cells; "
        f"{plume_res.get('tile_hours_computed', 0):,} of {plume_res.get('tile_hours', 0):,} "
        f"tile-hours worked out, the rest from the cache."
    )


@app.command("sync-radar")
def sync_radar(
    data_dir: Path = typer.Option(Path("data"), "--data-dir"),
) -> None:
    """Build the map's rain layer from Met Office radar, for the hours on the transport timeline."""
    import json

    import httpx

    exports_dir = data_dir / "exports"
    out_path = exports_dir / RAIN_RADAR_FILE
    earlier_out = exports_dir / EARLIER_RAIN_FILE
    earlier_out.unlink(missing_ok=True)
    tl_path = exports_dir / "transport_timeline.json"
    if not tl_path.exists():
        console.print("[red]No transport timeline.[/red] Run model-transport first.")
        raise typer.Exit(1)
    earlier_path = exports_dir / EARLIER_TIMELINE_FILE
    timestamps, earlier = (
        [str(t) for t in json.loads(p.read_text(encoding="utf-8"))["timestamps"]] if p.exists() else []
        for p in (tl_path, earlier_path)
    )

    async def _sync():
        async with httpx.AsyncClient(timeout=60.0) as client:
            return await sync_radar_hours(
                client, [parse_hour(t) for t in earlier + timestamps], data_dir / "cache" / "radar"
            )

    hours, fetched = asyncio.run(_sync())
    if not hours:
        # An old file would show rain from other hours, so leave none.
        out_path.unlink(missing_ok=True)
        console.print("[red]No radar for any hour on the timeline.[/red]")
        raise typer.Exit(1)
    sizes = []
    for path, stamps in ((out_path, timestamps), (earlier_out, earlier)):
        if not stamps:
            continue
        raw = encode_rain_radar(stamps, hours)
        path.write_bytes(raw)
        sizes.append(f"{len(raw) / 1000:,.0f} KB")
        if len(raw) > max_map_bytes(len(stamps)):
            console.print(f"[yellow]{path.name} is over its size limit for the map.[/yellow]")
    console.print(
        f"[green]Rain radar:[/green] {len(hours)} of {len(earlier) + len(timestamps)} hours "
        f"({fetched} fetched), {' + '.join(sizes)}"
    )


def _describe_copy(label: str, copy: SourceCopy) -> str:
    """One line for the build log: the rows held from a source, and any failed request."""
    held = "No copy held."
    if copy.rows:
        when = f"{copy.fetched_at:%Y-%m-%d %H:%M} UTC" if copy.fetched_at else "at an unknown time"
        held = f"{len(copy.rows):,} rows, fetched {when}."
    if copy.error:
        when = f"{copy.asked_at:%Y-%m-%d %H:%M} UTC" if copy.asked_at else "an unknown time"
        return f"[yellow]{label}: the request at {when} failed ({escape(copy.error)}).[/yellow] {held}"
    return f"[green]{label}:[/green] {held}"


@app.command("sync-protected-waters")
def sync_protected_waters_cmd(
    max_km: float = typer.Option(2.0, "--max-km", help="Max distance (km) for bathing-water proximity retrofit."),
    max_age_hours: float = typer.Option(
        0.0, "--max-age-hours", help="Ask a source again only when its last request is this old."
    ),
    data_dir: Path = typer.Option(Path("data"), "--data-dir"),
) -> None:
    """Fetch EA and NRW bathing waters and Met Office UK rainfall, and link unlabelled coastal assets.

    Exits with 1 when the last request to a source failed, after using any copy it holds.
    """
    import httpx

    from csodata.ingest.bathing_waters import ENGLAND, WALES, OfficialWaters, fetch_official_list
    from csodata.ingest.environment import fetch_met_office_uk_rainfall
    from csodata.ingest.protected_waters import retrofit_bathing_waters_by_proximity

    cache_dir = data_dir / "cache"
    max_age = timedelta(hours=max_age_hours)

    async def _refresh() -> dict[str, SourceCopy]:
        headers = {"User-Agent": "csodata-observatory/2.0 (+https://github.com/csodata)"}
        async with httpx.AsyncClient(timeout=30.0, headers=headers, follow_redirects=True) as client:
            return {
                "EA bathing waters": await refresh_source_copy(
                    cache_dir / ENGLAND.file,
                    lambda: fetch_official_list(client, ENGLAND),
                    max_age,
                    packaged=ENGLAND.packaged,
                ),
                "NRW bathing waters": await refresh_source_copy(
                    cache_dir / WALES.file,
                    lambda: fetch_official_list(client, WALES),
                    max_age,
                    packaged=WALES.packaged,
                ),
                "Met Office UK rainfall by year": await refresh_source_copy(
                    cache_dir / "met_office_uk_rainfall.json",
                    lambda: fetch_met_office_uk_rainfall(client),
                    max_age,
                ),
            }

    copies = asyncio.run(_refresh())
    with LakehouseStore(data_dir) as store:
        retrofitted = retrofit_bathing_waters_by_proximity(
            store, OfficialWaters.held(cache_dir), max_km=max_km
        )

    for label, copy in copies.items():
        console.print(_describe_copy(label, copy))
    console.print(
        f"{retrofitted:,} coastal/Welsh assets with no listed bathing water given one "
        f"within {max_km:.1f} km."
    )
    if any(copy.error for copy in copies.values()):
        raise typer.Exit(1)


@app.command("package-bathing-waters")
def package_bathing_waters_cmd() -> None:
    """Fetch the EA and NRW bathing water lists into the package, for builds that cannot.

    Not part of the site build. Run it once a year, when the new grades are out. If either
    source fails, neither copy changes.
    """
    import httpx

    from csodata.ingest.bathing_waters import (
        BATHING_WATER_LISTS,
        fetch_official_list,
        write_packaged_list,
    )

    async def _fetch() -> list[list[dict]]:
        headers = {"User-Agent": "csodata-observatory/2.0 (+https://github.com/csodata)"}
        async with httpx.AsyncClient(timeout=30.0, headers=headers, follow_redirects=True) as client:
            return [await fetch_official_list(client, lst) for lst in BATHING_WATER_LISTS]

    try:
        lists = asyncio.run(_fetch())
    except (httpx.HTTPError, ValueError) as exc:
        console.print(f"[red]Nothing written:[/red] {escape(f'{type(exc).__name__}: {exc}')}")
        raise typer.Exit(1) from exc
    if not all(lists):
        console.print("[red]Nothing written:[/red] a source gave an empty list.")
        raise typer.Exit(1)
    for lst, rows in zip(BATHING_WATER_LISTS, lists, strict=True):
        write_packaged_list(lst, rows)
        years = sorted({r["classification_year"] for r in rows if r["classification_year"]})
        console.print(f"[green]{lst.country}:[/green] {len(rows):,} waters, grades for {years}, in {lst.packaged}")


@app.command("import-consents")
def import_consents_cmd(
    csv_path: Path = typer.Argument(..., help="Path to EA/NRW Consented Discharges CSV."),
    agency: str = typer.Option("EA", "--agency", help="Source regulatory agency (EA or NRW)."),
    data_dir: Path = typer.Option(Path("data"), "--data-dir"),
) -> None:
    """Import EA/NRW Consented Discharges public register CSV and cross-walk onto assets."""
    from csodata.ingest.consents import import_consents_csv

    with LakehouseStore(data_dir) as store:
        stats = import_consents_csv(store, csv_path, source_agency=agency)
    console.print(
        f"[green]Consents imported:[/green] {stats.records_loaded:,} permits loaded, "
        f"{stats.assets_matched:,} assets matched, "
        f"{stats.coord_discrepancies_gt_500m:,} coordinate discrepancies (>500 m)."
    )


@app.command("sync-boundaries")
def sync_boundaries_cmd(
    aonb_geojson: Path | None = typer.Option(None, "--aonb-geojson", help="Optional local AONB GeoJSON."),
    senedd_geojson: Path | None = typer.Option(None, "--senedd-geojson", help="Optional local Senedd GeoJSON."),
    buffer_m: float = typer.Option(200.0, "--buffer-m", help="AONB boundary buffer in metres."),
    data_dir: Path = typer.Option(Path("data"), "--data-dir"),
) -> None:
    """Download/load AONB (National Landscapes) and Welsh Senedd boundaries and join onto assets."""
    from csodata.ingest.boundaries import sync_boundaries

    with LakehouseStore(data_dir) as store:
        stats = asyncio.run(
            sync_boundaries(
                store,
                cache_dir=data_dir / "cache",
                aonb_geojson=aonb_geojson,
                senedd_geojson=senedd_geojson,
                aonb_buffer_m=buffer_m,
            )
        )
    console.print(
        f"[green]Boundaries synced:[/green] {stats.aonb_features:,} AONBs ({stats.aonb_assets_matched:,} assets matched <= {buffer_m:.0f} m), "
        f"{stats.senedd_features:,} Senedd constituencies ({stats.senedd_assets_matched:,} assets matched)."
    )


@app.command("sync-ea-consents")
def sync_ea_consents_cmd(
    force: bool = typer.Option(False, "--force", help="Re-download the EA Consented Discharges ZIP."),
    data_dir: Path = typer.Option(Path("data"), "--data-dir"),
) -> None:
    """Download/extract the official EA Consented Discharges with Conditions archive and cross-walk."""
    with LakehouseStore(data_dir) as store:
        stats = sync_ea_consented_discharges(store, force=force)
    console.print(f"[green]Synced EA consents: {stats}[/green]")


@app.command("import-dwf-permits")
def import_dwf_permits_cmd(
    csv_path: Path = typer.Argument(..., help="Path to EA Consented Discharges / WwTW permit CSV."),
    data_dir: Path = typer.Option(Path("data"), "--data-dir"),
) -> None:
    """Import WwTW DWF, FFT (PFR), storm tank capacity, and UV flags onto assets."""
    with LakehouseStore(data_dir) as store:
        stats = import_ea_dwf_permits(store, csv_path)
    console.print(f"[green]Imported WwTW permits: {stats}[/green]")


@app.command("import-mcerts")
def import_mcerts_cmd(
    csv_path: Path = typer.Argument(..., help="Path to 15-min MCERTS FFT/FFW or daily FE CSV."),
    asset_uid: str | None = typer.Option(None, "--asset-uid"),
    permit_ref: str | None = typer.Option(None, "--permit-ref"),
    stream_type: str = typer.Option("fft", "--stream-type", help="fft | ffw | ftw | fe_daily"),
    sub_catchment: str = typer.Option("main", "--sub-catchment"),
    unit: str = typer.Option("l_s", "--unit", help="l_s | m3_d"),
    source_eir_ref: str | None = typer.Option(None, "--source-eir-ref"),
    data_dir: Path = typer.Option(Path("data"), "--data-dir"),
) -> None:
    """Import 15-minute MCERTS flow telemetry or daily FE volumes into DuckDB."""
    with LakehouseStore(data_dir) as store:
        stats = import_mcerts_flow_csv(
            store,
            csv_path,
            asset_uid=asset_uid,
            permit_ref=permit_ref,
            stream_type=stream_type,
            sub_catchment=sub_catchment,
            unit=unit,
            source_eir_ref=source_eir_ref,
        )
    console.print(f"[green]Imported MCERTS flows: {stats}[/green]")


@app.command("import-osm-samples")
def import_osm_samples_cmd(
    csv_path: Path = typer.Argument(..., help="Path to paired Crude Influent / Final Effluent OSM CSV."),
    asset_uid: str | None = typer.Option(None, "--asset-uid"),
    permit_ref: str | None = typer.Option(None, "--permit-ref"),
    source_ref: str | None = typer.Option(None, "--source-ref"),
    data_dir: Path = typer.Option(Path("data"), "--data-dir"),
) -> None:
    """Import paired Crude Influent and Final Effluent quality samples into DuckDB."""
    with LakehouseStore(data_dir) as store:
        stats = import_osm_quality_csv(
            store,
            csv_path,
            asset_uid=asset_uid,
            permit_ref=permit_ref,
            source_ref=source_ref,
        )
    console.print(f"[green]Imported OSM samples: {stats}[/green]")


@app.command("analyze-wwtw")
def analyze_wwtw_cmd(
    asset_uid: str = typer.Option(..., "--asset-uid", help="Target WwTW asset_uid."),
    out_json: Path = typer.Option(Path("data/exports/wwtw_forensics.json"), "--out-json"),
    out_md: Path = typer.Option(Path("reports/wwtw_forensics.md"), "--out-md"),
    ro_recovery: float | None = typer.Option(None, "--ro-recovery", help="Optional RO recovery (e.g. 0.75)."),
    temp_c: float = typer.Option(10.0, "--temp-c", help="Receiving water temperature (degC)."),
    ph: float = typer.Option(8.1, "--ph", help="Receiving water pH."),
    salinity_psu: float = typer.Option(33.0, "--salinity-psu", help="Receiving water salinity (PSU)."),
    data_dir: Path = typer.Option(Path("data"), "--data-dir"),
) -> None:
    """Run hardened WwTW forensics (Q90 DWF, FFT<PFR early spills, efficacy, NH3, RO)."""
    with LakehouseStore(data_dir) as store:
        res = run_wwtw_forensics(
            store,
            asset_uid,
            out_json=out_json,
            out_md=out_md,
            ro_recovery=ro_recovery,
            temp_c=temp_c,
            ph=ph,
            salinity_psu=salinity_psu,
        )
    console.print(f"[green]WwTW forensics complete for {res['asset']['asset_uid']}[/green]")


@app.command("analyze-spatial-capacity")
def analyze_spatial_capacity_cmd(
    out_json: Path = typer.Option(Path("data/exports/paper1_spatial_capacity.json"), "--out-json"),
    data_dir: Path = typer.Option(Path("data"), "--data-dir"),
) -> None:
    """Compute UK Global Moran's I, LISA hotspots, and WwTW DWF capacity statistics for Paper 1."""
    with LakehouseStore(data_dir) as store:
        res = run_paper1_supplements(store, out_json=out_json)
    m = res["spatial_autocorrelation"]["global_morans_i_log1p_hours"]
    d = res["dwf_capacity_covariates"]["wwtw_with_dwf"]
    console.print(
        f"[green]Spatial & capacity analysis complete:[/green] "
        f"Moran I(log1p)={m['morans_i']} (z={m['z_score']}, p={m['p_value']}, n={m['n']:,}); "
        f"WwTW DWF n={d['n']:,} (rho={d['spearman_rho_hours']}, p={d['p_value_hours']})"
    )


@app.command("sync-nrw-consents")
def sync_nrw_consents_cmd(
    force: bool = typer.Option(False, "--force", help="Re-download NRW DataMapWales permits CSV."),
    data_dir: Path = typer.Option(Path("data"), "--data-dir"),
) -> None:
    """Download/import NRW Wales Water Company consented discharges and cross-walk."""
    with LakehouseStore(data_dir) as store:
        stats = sync_nrw_consented_discharges(store, force=force)
    console.print(f"[green]Synced NRW consents: {stats}[/green]")


@app.command("sync-national-wq")
def sync_national_wq_cmd(
    max_stations: int = typer.Option(40, "--max-stations"),
    limit: int = typer.Option(50, "--limit"),
    data_dir: Path = typer.Option(Path("data"), "--data-dir"),
) -> None:
    """Fetch national EA Hydrology continuous ammonium sonde readings across England."""
    import httpx

    async def _run():
        headers = {"User-Agent": "csodata-observatory/2.0 (+https://github.com/csodata)"}
        async with httpx.AsyncClient(timeout=30.0, headers=headers, follow_redirects=True) as client:
            return await fetch_ea_national_ammonium_sondes(
                client, max_stations=max_stations, limit_per_measure=limit
            )

    stations, samples = asyncio.run(_run())
    with LakehouseStore(data_dir) as store:
        inserted = store.upsert_wwtw_samples(samples)
    console.print(
        f"[green]Synced {len(stations)} national EA ammonium sondes ({inserted:,} readings).[/green]"
    )


@app.command("sync-solent-wq")
def sync_solent_wq_cmd(
    lat: float = typer.Option(50.835, "--lat"),
    lon: float = typer.Option(-0.99, "--lon"),
    dist_km: float = typer.Option(15.0, "--dist-km"),
    limit: int = typer.Option(100, "--limit"),
    out_json: Path = typer.Option(Path("data/exports/wwtw_forensics.json"), "--out-json"),
    data_dir: Path = typer.Option(Path("data"), "--data-dir"),
) -> None:
    """Fetch EA Hydrology continuous WQ sondes near Langstone/Chichester Harbours and build forensics JSON."""
    import json

    import httpx

    async def _run():
        headers = {"User-Agent": "csodata-observatory/2.0 (+https://github.com/csodata)"}
        async with httpx.AsyncClient(timeout=30.0, headers=headers, follow_redirects=True) as client:
            return await fetch_ea_hydrology_wq_samples(
                client, lat=lat, lon=lon, dist_km=dist_km, limit_per_measure=limit
            )

    stations, samples = asyncio.run(_run())
    cache_path = data_dir / "cache" / "solent_hydrology_wq_stations.json"
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(stations, indent=2), encoding="utf-8")

    with LakehouseStore(data_dir) as store:
        inserted = store.upsert_wwtw_samples(samples)
        bundle = build_wwtw_forensics_bundle(
            store, solent_stations=stations, out_json=out_json
        )
    console.print(
        f"[green]Synced {len(stations)} Solent WQ sondes ({inserted:,} readings) -> {out_json} "
        f"(DWF-matched UK assets: {bundle['national_dwf_summary']['assets_with_dwf_consent']:,})[/green]"
    )


@app.command("rainfall-normalise")
def rainfall_normalise(
    start_year: int = typer.Option(2021, "--start-year", help="First annual return year."),
    end_year: int = typer.Option(2025, "--end-year", help="Last annual return year."),
    target_year: int | None = typer.Option(
        None, "--target-year", help="Year for company/basin rankings (defaults to --end-year)."
    ),
    min_basin_assets: int = typer.Option(
        20, "--min-basin-assets", help="Minimum matched assets per river basin."
    ),
    cache_path: Path = typer.Option(
        Path("data/cache/era5_uk_grid_05deg_2021_2025.json"), "--cache-path"
    ),
    out_json: Path = typer.Option(
        Path("data/exports/paper1_rainfall_normalisation.json"), "--out-json"
    ),
    force: bool = typer.Option(False, "--force", help="Re-fetch ERA5 grid ignoring cache."),
    data_dir: Path = typer.Option(Path("data"), "--data-dir"),
) -> None:
    """Normalise UK annual return spill hours by asset-weighted 0.5-deg ERA5 rainfall."""
    from csodata.analytics.rainfall_normalisation import run_rainfall_normalisation

    with LakehouseStore(data_dir) as store:
        payload = run_rainfall_normalisation(
            store,
            start_year=start_year,
            end_year=end_year,
            target_year=target_year,
            min_basin_assets=min_basin_assets,
            cache_path=cache_path,
            out_json=out_json,
            force_fetch=force,
        )
    ols = payload["company_2025"]["ols"]
    console.print(
        f"[green]Rainfall normalisation complete -> {out_json}[/green] "
        f"(cells={payload['n_grid_cells']}, target={payload['target_year']}, "
        f"company R²={ols['r_squared']}, p={ols['p_value']}, "
        f"basins={payload['basin_2025']['all_basins_count']})"
    )



@app.command("archive-release")
def archive_release(
    site_data_url: str = typer.Option(
        "https://csodata.github.io/observatory/data", help="Published site data folder to archive."
    ),
    out_dir: Path = typer.Option(Path("dist/archive"), help="Where to write the zip and release notes."),
    latest_file: Path = typer.Option(
        Path("archive/zenodo_latest.json"), help="Remembers the latest Zenodo deposition between runs."
    ),
    month: str | None = typer.Option(None, help="Label, YYYY-MM. Defaults to the current UTC month."),
) -> None:
    """Zip the live site data for the month and, if ZENODO_TOKEN is set, deposit it on Zenodo."""
    import json as _json
    import os

    import httpx
    import yaml

    from csodata.export.archive import (
        LICENCE_NOTE,
        build_archive,
        deposit_to_zenodo,
        save_latest,
        zenodo_metadata,
    )

    label = month or datetime.now(UTC).strftime("%Y-%m")
    with httpx.Client(timeout=120.0, follow_redirects=True) as client:
        result = build_archive(site_data_url, label, out_dir, client)
        console.print(f"Archived {len(result.files)} files, dataset version {result.dataset_version}: {result.zip_path}")

        doi_line = "No Zenodo deposit (ZENODO_TOKEN not set)."
        token = os.environ.get("ZENODO_TOKEN", "").strip()
        if token and os.environ.get("DATA_LICENCES_CONFIRMED", "").strip().lower() != "true":
            doi_line = "No Zenodo deposit: source licences are still being confirmed (docs/data-licences.md)."
            console.print(doi_line)
        elif token:
            citation = yaml.safe_load(Path("CITATION.cff").read_text(encoding="utf-8")) if Path("CITATION.cff").exists() else {}
            latest_id = None
            if latest_file.exists():
                latest_id = _json.loads(latest_file.read_text(encoding="utf-8")).get("latest_deposition_id")
            record = deposit_to_zenodo(
                result.zip_path,
                zenodo_metadata(label, result.dataset_version, citation),
                token,
                latest_id,
                client,
            )
            save_latest(latest_file, record, label)
            doi_line = f"DOI: https://doi.org/{record.get('doi')} (all versions: https://doi.org/{record.get('conceptdoi')})"
            console.print(doi_line)

    (out_dir / "RELEASE_NOTES.md").write_text(
        f"Observatory data as served on the public site, {label}.\n\n"
        f"Dataset version `{result.dataset_version}`, {len(result.files)} files.\n\n{doi_line}\n\n{LICENCE_NOTE}",
        encoding="utf-8",
    )


if __name__ == "__main__":
    app()
