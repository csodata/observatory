"""Environment Agency bathing water samples for the Solent study, seasons 2021 to 2023.

These seasons are over, so the samples were fetched once and are kept in the package. Site
builds read that file and ask for nothing. `csodata sync-solent-samples --refresh` renews it.
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from csodata.ingest.adapters import request_json_with_retry

SAMPLES_URL = "https://environment.data.gov.uk/doc/bathing-water-quality/in-season/sample.json"
WATER_URI = "http://environment.data.gov.uk/id/bathing-water/"
SAMPLES_ASSET = Path(__file__).parents[1] / "export" / "assets" / "solent_bwq_samples_2021_2023.json"
PAGE_SIZE = 500

SOLENT_WATERS = (
    "Felpham",
    "Bognor Regis East",
    "Bognor Regis (Aldwick)",
    "Selsey",
    "West Wittering",
    "Hayling Eastoke",
    "Hayling Beachlands Central",
    "Hayling Beachlands West",
    "Southsea East",
    "Stokes Bay",
    "Lee-on-Solent",
    "Hillhead",
    "Ryde",
    "Sandown",
)


def current_samples(water: str, records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One row per sample. The EA adds a record each time it revises one, and keeps the old ones.

    The latest record counts. A sample whose latest record is a withdrawal is left out.
    """
    latest: dict[str, tuple[str, dict[str, Any]]] = {}
    for record in records:
        sample, _, record_date = str(record["_about"]).partition("/recordDate/")
        if sample not in latest or record_date > latest[sample][0]:
            latest[sample] = (record_date, record)

    rows: list[dict[str, Any]] = []
    for _, record in latest.values():
        if str(record["recordStatus"]).endswith("/withdrawal"):
            continue
        row = {"bathing_water": water, "sample_time": record["sampleDateTime"]["inXSDDateTime"]["_value"]}
        for name, field in (("ecoli", "escherichiaColi"), ("enterococci", "intestinalEnterococci")):
            count = record.get(f"{field}Count")
            qualifier = record.get(f"{field}Qualifier") or {}
            row[name] = float(count) if count is not None else None
            row[f"{name}_qualifier"] = qualifier.get("countQualifierNotation")
        if row["ecoli"] is not None or row["enterococci"] is not None:
            rows.append(row)
    return sorted(rows, key=lambda r: r["sample_time"])


async def fetch_solent_samples(
    client: httpx.AsyncClient, waters: list[dict[str, Any]], pause_s: float = 1.5
) -> list[dict[str, Any]]:
    """Samples at every water in SOLENT_WATERS. Raises if any is missing, so a part is never kept."""
    ids = {str(w["name"]): str(w["id"]) for w in waters if w.get("name") and w.get("id")}
    missing = [name for name in SOLENT_WATERS if name not in ids]
    if missing:
        raise ValueError(f"not in the list of bathing waters: {', '.join(missing)}")

    rows: list[dict[str, Any]] = []
    for name in SOLENT_WATERS:
        payload = await request_json_with_retry(
            client,
            SAMPLES_URL,
            params={
                "bwq_bathingWater": WATER_URI + ids[name],
                # The filter must name inXSDDateTime. On sampleDateTime alone it matches nothing.
                "min-sampleDateTime.inXSDDateTime": "2021-01-01T00:00:00",
                "max-sampleDateTime.inXSDDateTime": "2023-12-31T23:59:59",
                "_properties": "recordStatus",
                "_pageSize": PAGE_SIZE,
            },
        )
        result = payload["result"]
        if "next" in result:
            raise ValueError(f"{name}: more than {PAGE_SIZE} records, so some were not returned")
        found = current_samples(name, result["items"])
        if not found:
            raise ValueError(f"{name}: the answer held no samples")
        rows.extend(found)
        await asyncio.sleep(pause_s)
    return rows


def write_samples(rows: list[dict[str, Any]], path: Path = SAMPLES_ASSET) -> None:
    """Write the file with its source and licence, one sample to a line."""
    head = {
        "source": "Environment Agency Bathing Water Quality API, in-season samples",
        "url": SAMPLES_URL,
        "licence": "Open Government Licence v3.0",
        "credit": "Contains Environment Agency information © Environment Agency and database right",
        "units": "cfu/100 ml",
        "sample_time_note": "As published. The source does not state the time zone.",
        "fetched_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    lines = ",\n".join("  " + json.dumps(row, ensure_ascii=False) for row in rows)
    text = json.dumps(head, indent=1, ensure_ascii=False)[:-2] + f',\n "rows": [\n{lines}\n ]\n}}\n'
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def load_samples(path: Path = SAMPLES_ASSET) -> tuple[list[dict[str, Any]], str | None]:
    """The samples held, and why there are none if there are none."""
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))["rows"]
    except FileNotFoundError:
        return [], f"{path.name} is missing"
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return [], f"{path.name} could not be read ({type(exc).__name__})"
    return (rows, None) if rows else ([], f"{path.name} holds no samples")
