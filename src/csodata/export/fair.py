"""FAIR open-data exporter: GeoParquet/Parquet, RFC-4180 CSV, Frictionless datapackage.json."""

from __future__ import annotations

import csv
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from csodata.export.archive import DATA_LICENCE_TITLE, DATA_LICENCE_URL
from csodata.storage import LakehouseStore


def write_rfc4180_csv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    """Write rows using strict RFC-4180 CSV quoting (fixing original JSON.stringify bug)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(
            f, fieldnames=fieldnames, quoting=csv.QUOTE_MINIMAL, lineterminator="\r\n"
        )
        writer.writeheader()
        for r in rows:
            writer.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in fieldnames})


def export_fair_bundle(
    store: LakehouseStore,
    out_dir: str | Path = "data/exports",
) -> dict[str, str]:
    """Export normalized assets, spill_events, and event_receptors as Parquet, CSV, and datapackage.json."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    outputs: dict[str, str] = {}
    resources: list[dict[str, Any]] = []

    for table_name in ("assets", "spill_events", "event_receptors"):
        df = store.query_df(f"SELECT * FROM {table_name}")
        rows = df.to_dicts()
        pq_path = out / f"{table_name}.parquet"
        csv_path = out / f"{table_name}.csv"

        if rows:
            arrow_tbl = df.to_arrow()
            pq.write_table(arrow_tbl, pq_path, compression="zstd")
            write_rfc4180_csv(csv_path, list(df.columns), rows)
        else:
            pq.write_table(pa.table({}), pq_path)
            csv_path.write_text("", encoding="utf-8")

        outputs[f"{table_name}_parquet"] = str(pq_path)
        outputs[f"{table_name}_csv"] = str(csv_path)
        resources.append(
            {
                "name": table_name,
                "path": f"{table_name}.parquet",
                "format": "parquet",
                "mediatype": "application/vnd.apache.parquet",
                "row_count": len(rows),
            }
        )

    datapackage = {
        "name": "csodata-uk-observatory",
        "title": "UK Forensic & Coastal CSO Observatory Dataset",
        "created": datetime.now(UTC).isoformat(),
        "licenses": [
            {
                "name": "CC-BY-SA-4.0",
                "title": DATA_LICENCE_TITLE,
                "path": DATA_LICENCE_URL,
            }
        ],
        "resources": resources,
    }
    dp_path = out / "datapackage.json"
    dp_path.write_text(json.dumps(datapackage, indent=2), encoding="utf-8")
    outputs["datapackage"] = str(dp_path)
    return outputs
