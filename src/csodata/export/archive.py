"""Monthly archive of the published web data, with an optional Zenodo DOI.

The archive holds the files the public site served at the time, so a figure
cited from the site can be reproduced later. It is published as a GitHub release
(``data-YYYY-MM``) and, when a Zenodo token is configured, deposited as a new
version of one Zenodo record so that each month gets its own DOI.

The deposit goes through the Zenodo API rather than Zenodo's GitHub integration,
because that integration would also archive the monthly ``snapshots-YYYY-MM``
poll releases, which are created nearly empty.
"""

from __future__ import annotations

import json
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

# Licence for the project's own data work. Not taken from CITATION.cff, which
# describes the code (MIT). Source terms: docs/data-licences.md.
DATA_LICENCE = "cc-by-sa-4.0"
DATA_LICENCE_TITLE = "Creative Commons Attribution-ShareAlike 4.0 International"
DATA_LICENCE_URL = "https://creativecommons.org/licenses/by-sa/4.0/"
LICENCE_NOTE = (
    f"Licence: the project's own data work is under {DATA_LICENCE_TITLE}\n"
    f"({DATA_LICENCE_URL}). Source data keeps its own terms. Some sources are\n"
    "still being confirmed, including the Welsh Water feed and the river network.\n"
    "See https://github.com/csodata/observatory/blob/main/docs/data-licences.md\n"
)

ZENODO_API = "https://zenodo.org/api"
USER_AGENT = "csodata-archive/1.0 (+https://github.com/csodata/observatory)"

# Files served from <site>/data/ that make up a build. History shards are added
# from the company list in summary_stats.json.
ARCHIVE_FILES = [
    "summary_stats.json",
    "uk_outfalls.geojson",
    "entity_index.json",
    "ea_trends.json",
    "forensic_audit.json",
    "data_checks.json",
    "anomaly_report.json",
    "legacy_reaudit.json",
    "coastal_study.json",
    "hydro_receptors.json",
    "monitor_hardware.json",
    "notable_events.json",
    "monitor_activity.json",
    "protected_waters.geojson",
    "wwtw_forensics.json",
    "transport_timeline.json",
    "rainfall_timeline.json",
    "river_network_impacted.geojson",
    "river_paths.json",
    "river_hours.json",
    "timestamp_revisions.json",
    "timestamp_revisions.csv",
]


@dataclass
class ArchiveResult:
    zip_path: Path
    dataset_version: str
    files: list[str]


def build_archive(site_data_url: str, month: str, out_dir: Path, client: httpx.Client) -> ArchiveResult:
    """Download the live data files and zip them with a README naming the version."""
    base = site_data_url.rstrip("/")
    out_dir.mkdir(parents=True, exist_ok=True)
    stage = out_dir / f"csodata-data-{month}"
    stage.mkdir(exist_ok=True)

    summary = client.get(f"{base}/summary_stats.json").raise_for_status().json()
    version = str(summary.get("dataset_version") or summary.get("generated_at_utc") or "unknown")
    names = list(ARCHIVE_FILES) + [f"history/{c['company']}.json" for c in summary.get("companies", [])]

    fetched: list[str] = []
    for name in names:
        resp = client.get(f"{base}/{name}")
        if resp.status_code == 404:
            continue  # optional bundle not produced by this build
        resp.raise_for_status()
        target = stage / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(resp.content)
        fetched.append(name)

    readme = (
        f"UK Storm Overflow Observatory data archive, {month}\n"
        f"Dataset version: {version}\n"
        f"Source: {base}/\n\n"
        "These are the files the public site served when this archive was made.\n"
        "Field meanings: see 'Methods and data' on the site (data dictionary).\n"
        "Method: Ford et al. (2025), Environ. Sci.: Water Res. Technol., DOI 10.1039/D4EW00693C.\n\n"
        f"{LICENCE_NOTE}"
    )
    (stage / "README.txt").write_text(readme, encoding="utf-8")

    zip_path = out_dir / f"csodata-data-{month}.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for p in sorted(stage.rglob("*")):
            if p.is_file():
                zf.write(p, p.relative_to(stage.parent))
    return ArchiveResult(zip_path=zip_path, dataset_version=version, files=fetched)


def zenodo_metadata(month: str, version: str, citation: dict[str, Any]) -> dict[str, Any]:
    """Deposit metadata, taking creators from CITATION.cff."""
    creators = [
        {"name": f"{a['family-names']}, {a['given-names']}", **({"affiliation": a["affiliation"]} if a.get("affiliation") else {})}
        for a in citation.get("authors", [])
        if a.get("family-names") and a.get("given-names")
    ]
    return {
        "metadata": {
            "upload_type": "dataset",
            "title": f"UK Storm Overflow Observatory data, {month}",
            "version": version,
            "description": (
                "Monthly archive of the UK Storm Overflow Observatory web data: monitor status, "
                "annual returns, data-quality checks and model estimates, as served on the public site. "
                f"Dataset version {version}."
            ),
            "creators": creators,
            "license": DATA_LICENCE,
            "related_identifiers": [
                {"identifier": "10.1039/D4EW00693C", "relation": "isSupplementTo", "scheme": "doi"},
                {"identifier": str(citation.get("repository-code", "")), "relation": "isDerivedFrom", "scheme": "url"},
            ],
        }
    }


def deposit_to_zenodo(
    zip_path: Path,
    metadata: dict[str, Any],
    token: str,
    latest_deposition_id: str | None,
    client: httpx.Client,
    api: str = ZENODO_API,
) -> dict[str, Any]:
    """Create (or add a version to) a Zenodo record, upload the zip and publish it."""
    headers = {"Authorization": f"Bearer {token}", "User-Agent": USER_AGENT}
    if latest_deposition_id:
        r = client.post(f"{api}/deposit/depositions/{latest_deposition_id}/actions/newversion", headers=headers)
        r.raise_for_status()
        draft = client.get(r.json()["links"]["latest_draft"], headers=headers).raise_for_status().json()
        # A new version starts with the previous version's files; replace them.
        for f in draft.get("files", []):
            client.delete(f"{api}/deposit/depositions/{draft['id']}/files/{f['id']}", headers=headers).raise_for_status()
    else:
        draft = client.post(f"{api}/deposit/depositions", headers=headers, json={}).raise_for_status().json()

    with zip_path.open("rb") as fh:
        client.put(f"{draft['links']['bucket']}/{zip_path.name}", headers=headers, content=fh.read()).raise_for_status()
    client.put(f"{api}/deposit/depositions/{draft['id']}", headers=headers, json=metadata).raise_for_status()
    published = client.post(f"{api}/deposit/depositions/{draft['id']}/actions/publish", headers=headers)
    published.raise_for_status()
    return published.json()


def save_latest(path: Path, record: dict[str, Any], month: str) -> None:
    """Remember the latest deposition so next month's run can add a version to it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "latest_deposition_id": str(record.get("id")),
                "doi": record.get("doi"),
                "concept_doi": record.get("conceptdoi"),
                "month": month,
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
