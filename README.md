# csodata v2 — UK Forensic & Coastal CSO Observatory

A reproducible, near-zero-cost Python lakehouse and static web observatory for auditing Combined Sewer Overflow (CSO) discharges across **all 11 UK water companies**, built as the successor to [`csodata/tools`](https://github.com/csodata/tools) and the foundational Portsmouth study:

> Ford, A. T., Boakes, R., Richardson, J., & Owens, M. (2025). *A comprehensive analysis of combined stormwater overflow (CSO) discharges to coastal waters and data communications by a UK water company between 2021 and 2023.* Environmental Science: Water Research & Technology, 11(11), 2516–2528. DOI: [10.1039/D4EW00693C](https://doi.org/10.1039/D4EW00693C)

## Key Capabilities

- **All 11 UK WaSCs (Live + Bitemporal Archiving):** Concurrent async polling across Southern, Thames, Wessex, South West, Anglian, United Utilities, Severn Trent, Yorkshire, Northumbrian, Welsh (Dŵr Cymru), and Scottish Water into immutable SHA-256-hashed Parquet snapshots + DuckDB.
- **Deterministic Event Reconstruction:** Captures `0→1→0` spills, short spills missed between polls via advancing `LatestEventStart`/`LatestEventEnd`, and offline (`-1`) interruptions.
- **Revised Times:** Lists discharge times that a company feed changed after first reporting them (`timestamp_revisions.json` and `.csv`, from `csodata revisions`), with company, location, and the first and revised times.
- **Legacy Beachbuoy Rescue & Forensic Re-Audit:** Losslessly normalizes the 2020–2023 `csodata/tools` archive (`21,025` raw rows → `21,022` unique events, `26,994` receptor-impact rows), fixing the `+46.8%` `historicSpillsList` double-count, `Europe/London` DST bugs, and multi-day diurnal smearing.
- **Regulatory, Dry-Day & Coastal/Tidal Analytics:** Exact EA 12/24-hour spill block counting, dry-day / infiltration-tail attribution (EA & Open-Meteo), M2 tidal-cycle persistence (`12.42h`), storm-blackout detection, and ML false-positive / false-negative scoring.
- **Zero-Server Static Web Observatory (`web/`):** Vite + TypeScript + MapLibre GL JS dashboard deployable to GitHub Pages or Cloudflare Pages at zero cost.

## Quickstart

```bash
# 1. Install Python dependencies (Python 3.12+ via uv)
uv sync --extra dev

# 2. Run lint & unit tests
uv run ruff check src tests
uv run pytest -v

# 3. Rescue & re-audit the 2020-2023 Southern Water Beachbuoy archive
uv run csodata import-legacy
uv run csodata reaudit-legacy

# 4. Poll all 11 UK water companies live, reconstruct events, and export FAIR + web bundles
uv run csodata poll
uv run csodata reconstruct
uv run csodata export-web
uv run csodata export-fair

# 5. Preview the interactive web observatory locally
cd web && npm install && npm run dev
```

## Automated Polling & GitHub Pages

- **15-Minute Polling (`.github/workflows/poll.yml`):** Scheduled on off-peak minutes (`7,22,37,52 * * * *`) to avoid `:00/:15/:30/:45` GitHub Actions scheduler congestion, persisting Zstd Parquet snapshots to GitHub Releases (or Cloudflare R2 when `R2_BUCKET` secrets are configured).
- **Missing Monitors:** Some companies empty and refill their feed at each update, so a poll can catch it part full. `csodata poll` compares each feed with the previous poll and with the feed's own count, and reads it up to three times. If monitors are still missing, the poll is recorded as `incomplete`, the poll table counts them and the workflow run shows a warning. The site shows them as offline / no data, with their last known status, for up to 48 hours.
- **6-Hourly Observatory Rebuild (`.github/workflows/pages.yml`):** Rebuilds and deploys `web/dist` to GitHub Pages (`https://csodata.github.io/observatory/`) with live observations, UK annual return cross-walks, 90-day Thames Water ML anomaly scoring, and coastal/Solent analytics.
- **Monthly Forensic Keepalive (`.github/workflows/monthly_report.yml`):** Commits monthly forensic reports (`reports/monthly/YYYY-MM.md`), resetting GitHub's 60-day scheduled-workflow inactivity timer.
- **On-Time Polling and Rebuilds:** GitHub Actions `schedule` triggers are best-effort and were observed running every few hours. A Cloudflare Worker in `ops/cron-trigger/` starts `poll.yml` every 15 minutes via `workflow_dispatch`, and every successful poll triggers the Pages rebuild through `workflow_run`. Setup steps are in `ops/cron-trigger/README.md`.
