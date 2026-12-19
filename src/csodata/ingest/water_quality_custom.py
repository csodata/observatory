"""Forward-compatible importer for Environment Act Sec. 82 sondes & citizen-science CSVs."""

from __future__ import annotations

import csv
from datetime import UTC, datetime
from pathlib import Path

from csodata.schema import EnvMeasurement
from csodata.storage import LakehouseStore

SEC82_PARAMETERS = {
    "ph": "pH",
    "temperature": "degC",
    "turbidity": "NTU",
    "dissolved_oxygen": "mg/L",
    "ammonia": "mg/L",
    "conductivity": "uS/cm",
}


def import_water_quality_csv(
    store: LakehouseStore,
    csv_path: str | Path,
    provider: str = "sec82_sonde",
) -> int:
    """Import standardized water-quality CSV rows into env_timeseries.

    Expected columns: station_id, timestamp_utc, parameter, value, [unit], [qa_flag], [lat], [lon].
    """
    measurements: list[EnvMeasurement] = []
    with Path(csv_path).open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            ts_str = row["timestamp_utc"].strip()
            if ts_str.endswith("Z"):
                ts_str = ts_str[:-1] + "+00:00"
            dt = datetime.fromisoformat(ts_str)
            dt = dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)

            param = row["parameter"].strip().lower()
            unit = (row.get("unit") or "").strip() or SEC82_PARAMETERS.get(param, "unknown")
            lat = float(row["lat"]) if row.get("lat") else None
            lon = float(row["lon"]) if row.get("lon") else None

            measurements.append(
                EnvMeasurement(
                    station_id=row["station_id"].strip(),
                    provider=provider,
                    timestamp_utc=dt,
                    parameter=param,
                    value=float(row["value"]),
                    unit=unit,
                    qa_flag=(row.get("qa_flag") or "raw").strip(),
                    lat=lat,
                    lon=lon,
                )
            )
    return store.upsert_env_timeseries(measurements)
