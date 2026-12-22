"""Monthly forensic audit report generator (keeps scheduled GitHub Actions active)."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

from csodata.analytics.timestamp_revisions import scan_revisions
from csodata.storage import LakehouseStore


def _resolve_target_month(
    store: LakehouseStore,
    year_month: str | None,
    previous_month: bool,
) -> str:
    if year_month:
        return year_month

    now = datetime.now(UTC)
    if previous_month:
        prev_day = now.replace(day=1) - timedelta(days=1)
        prev_ym = prev_day.strftime("%Y-%m")
        cnt = int(
            store.conn.execute(
                """
                SELECT COUNT(*) FROM monitor_observations
                WHERE strftime(observed_at_utc AT TIME ZONE 'UTC', '%Y-%m') = ?
                """,
                [prev_ym],
            ).fetchall()[0][0]
        )
        if cnt > 0:
            return prev_ym

        latest = store.conn.sql(
            """
            SELECT MAX(strftime(observed_at_utc AT TIME ZONE 'UTC', '%Y-%m'))
            FROM monitor_observations
            """
        ).limit(1).fetchall()[0][0]
        if latest:
            return str(latest)

    return now.strftime("%Y-%m")


def generate_monthly_report(
    store: LakehouseStore,
    year_month: str | None = None,
    previous_month: bool = False,
    out_dir: Path = Path("reports/monthly"),
) -> Path:
    """Generate a compact monthly Markdown forensic report and update the index."""
    ym = _resolve_target_month(store, year_month, previous_month)
    out_dir.mkdir(parents=True, exist_ok=True)

    obs_totals = store.conn.execute(
        """
        SELECT
            COUNT(*) AS total_obs,
            COUNT(DISTINCT observed_at_utc) AS distinct_polls,
            COUNT(DISTINCT asset_uid) AS distinct_assets
        FROM monitor_observations
        WHERE strftime(observed_at_utc AT TIME ZONE 'UTC', '%Y-%m') = ?
        """,
        [ym],
    ).fetchall()[0]

    company_obs_df = store.query_df(
        """
        SELECT
            a.company,
            COUNT(DISTINCT o.asset_uid) AS assets_observed,
            COUNT(*) AS observations,
            SUM(CASE WHEN o.status_code = 1 THEN 1 ELSE 0 END) AS discharging_obs,
            SUM(CASE WHEN o.status_code = -1 THEN 1 ELSE 0 END) AS offline_obs
        FROM monitor_observations o
        JOIN assets a ON o.asset_uid = a.asset_uid
        WHERE strftime(o.observed_at_utc AT TIME ZONE 'UTC', '%Y-%m') = ?
          AND a.asset_uid NOT LIKE 'southern_water_legacy:%'
        GROUP BY a.company
        ORDER BY observations DESC, a.company
        """,
        [ym],
    )

    events_df = store.query_df(
        """
        SELECT
            a.company,
            COUNT(*) AS reconstructed_events,
            ROUND(SUM(COALESCE(e.duration_mins, 0.0)) / 60.0, 1) AS total_hours,
            SUM(CASE WHEN e.weather_class = 'dry_day' THEN 1 ELSE 0 END) AS dry_day_events,
            SUM(CASE WHEN COALESCE(e.tidal_cycles_spanned, 0.0) >= 1.0 THEN 1 ELSE 0 END) AS coastal_multi_tidal
        FROM spill_events e
        JOIN assets a ON e.asset_uid = a.asset_uid
        WHERE strftime(e.start_utc AT TIME ZONE 'UTC', '%Y-%m') = ?
          AND e.event_uid NOT LIKE 'legacy_beachbuoy:%'
        GROUP BY a.company
        """,
        [ym],
    )
    events_by_company = {r["company"]: r for r in events_df.to_dicts()}
    revised = Counter(
        r.company
        for r in scan_revisions(store).revisions
        if r.reversed_at_utc is None and r.observed_at_utc.strftime("%Y-%m") == ym
    )

    generated_at = datetime.now(UTC).isoformat()
    lines = [
        f"# Monthly Forensic CSO Audit — {ym}",
        "",
        f"Generated (UTC): `{generated_at}`",
        "",
        "## Summary",
        "",
        f"- **Archived poll observations:** `{int(obs_totals[0] or 0):,}`",
        f"- **Distinct poll runs:** `{int(obs_totals[1] or 0):,}`",
        f"- **Distinct live UK assets observed:** `{int(obs_totals[2] or 0):,}`",
        "",
        "## Per-Company Breakdown",
        "",
        "| Company | Assets | Obs | Discharging Obs | Offline Obs | Events | Hours | Dry-Day | >=1 Tidal Cycle | Revised times |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]

    for row in company_obs_df.to_dicts():
        comp = row["company"]
        ev = events_by_company.get(comp, {})
        lines.append(
            f"| {comp} | {int(row['assets_observed']):,} | {int(row['observations']):,} | "
            f"{int(row['discharging_obs']):,} | {int(row['offline_obs']):,} | "
            f"{int(ev.get('reconstructed_events') or 0):,} | "
            f"{float(ev.get('total_hours') or 0.0):,.1f} | "
            f"{int(ev.get('dry_day_events') or 0):,} | "
            f"{int(ev.get('coastal_multi_tidal') or 0):,} | "
            f"{revised[comp]:,} |"
        )

    report_path = out_dir / f"{ym}.md"
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    # Update index README.md
    report_files = sorted(out_dir.glob("????-??.md"), reverse=True)
    idx_lines = [
        "# Monthly Forensic CSO Audits",
        "",
        "Automated monthly summaries generated from the 15-minute bitemporal Parquet archive.",
        "",
    ]
    for rf in report_files:
        idx_lines.append(f"- [{rf.stem}]({rf.name})")
    (out_dir / "README.md").write_text("\n".join(idx_lines) + "\n", encoding="utf-8")

    return report_path
