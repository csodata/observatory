"""EIR/FOI CSO sensor & logger hardware CSV importer and asset cross-walk."""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from csodata.schema import SensorHardwareRecord
from csodata.storage import LakehouseStore

SENSOR_TYPES: tuple[str, ...] = (
    "ultrasonic",
    "radar",
    "float_switch",
    "tilt_switch",
    "optical",
    "pressure_transducer",
    "conductivity_probe",
    "pump_run",
    "flow_meter",
    "hybrid",
    "other",
)

_HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    "unique_id": (
        "unique_id",
        "uid",
        "asset_id",
        "site_id",
        "ea_unique_id",
        "edm_id",
        "monitor_id",
    ),
    "permit_ref": (
        "permit_ref",
        "permit_number",
        "ea_permit_reference",
        "permit_id",
        "permit",
        "licence_number",
    ),
    "site_name": ("site_name", "asset_name", "overflow_name", "location_name"),
    "company": ("company", "water_company", "water_company_name", "wasc"),
    "sensor_type": (
        "sensor_type",
        "monitor_type",
        "technology",
        "measurement_principle",
        "sensing_principle",
        "sensor",
        "edm_type",
    ),
    "telemetry_mode": ("telemetry_mode", "telemetry", "comms_type", "logger_type"),
    "manufacturer": ("manufacturer", "make", "vendor", "supplier"),
    "model": ("model", "model_number", "instrument_model"),
    "mcerts_certified": ("mcerts_certified", "mcerts", "mcerts_status"),
    "installed_year": ("installed_year", "commission_year", "install_year"),
    "source_eir_ref": ("source_eir_ref", "eir_ref", "foi_ref", "source"),
    "notes": ("notes", "comments", "remarks"),
}

_YEAR_RE = re.compile(r"\b(19\d{2}|20\d{2})\b")


@dataclass
class SensorImportStats:
    rows_read: int
    rows_stored: int
    assets_matched: int
    by_sensor_type: dict[str, int]


def _clean(val: Any) -> str | None:
    if val is None:
        return None
    s = str(val).strip()
    if not s or s.lower() in {"na", "n/a", "#n/a", "none", "null", "unknown", "-"}:
        return None
    return s


def normalize_sensor_type(raw: str | None) -> str:
    """Map raw WaSC/EIR sensor descriptions to the canonical taxonomy."""
    s = _clean(raw)
    if not s:
        return "other"
    low = s.lower()
    if any(k in low for k in ("hybrid", "dual", "combined")):
        return "hybrid"
    if any(k in low for k in ("ballcock", "ball cock", "ball-cock", "float")):
        return "float_switch"
    if any(k in low for k in ("tilt", "tipping")):
        return "tilt_switch"
    if any(k in low for k in ("optical", "infrared", "photoelectric", "ir ", "ir-", "opto")):
        return "optical"
    if any(k in low for k in ("ultrasonic", "sonic", "acoustic")):
        return "ultrasonic"
    if any(k in low for k in ("radar", "mmwave", "microwave")):
        return "radar"
    if any(k in low for k in ("pressure", "hydrostatic", "transducer", "piezo")):
        return "pressure_transducer"
    if any(k in low for k in ("conductivity", "electrode", "capacitance", "probe")):
        return "conductivity_probe"
    if any(k in low for k in ("pump", "starter", "current", "amp")):
        return "pump_run"
    if any(k in low for k in ("flow", "magflow", "flume", "v-notch", "area velocity")):
        return "flow_meter"
    return "other"


def normalize_telemetry_mode(raw: str | None) -> str | None:
    """Normalize telemetry mode strings to telemetry | local_logger | scada | unknown."""
    s = _clean(raw)
    if not s:
        return None
    low = s.lower()
    if "scada" in low:
        return "scada"
    if any(k in low for k in ("non-telemetry", "non telemetry", "local", "manual", "download")):
        return "local_logger"
    if any(k in low for k in ("telemetry", "cellular", "4g", "gprs", "nb-iot", "lte", "gsm")):
        return "telemetry"
    return "unknown"


def _parse_bool(raw: Any) -> bool | None:
    s = _clean(raw)
    if not s:
        return None
    low = s.lower()
    if low in {"yes", "y", "true", "1", "certified"}:
        return True
    if low in {"no", "n", "false", "0"}:
        return False
    return None


def _parse_year(raw: Any) -> int | None:
    s = _clean(raw)
    if not s:
        return None
    m = _YEAR_RE.search(s)
    if not m:
        return None
    y = int(m.group(1))
    return y if 1990 <= y <= 2035 else None


def _resolve_columns(fieldnames: list[str]) -> dict[str, str]:
    """Map normalized CSV header names to canonical SensorHardwareRecord field keys."""
    norm_to_raw = {
        re.sub(r"[\s\-]+", "_", fn.strip().lower()): fn
        for fn in fieldnames
        if fn and fn.strip()
    }
    resolved: dict[str, str] = {}
    for canonical, aliases in _HEADER_ALIASES.items():
        for alias in aliases:
            if alias in norm_to_raw:
                resolved[canonical] = norm_to_raw[alias]
                break
    return resolved


def apply_sensor_crosswalk(store: LakehouseStore) -> int:
    """Join sensor_hardware onto assets via unique_id (Pass 1) then permit_ref (Pass 2)."""
    cnt = int(
        store.conn.sql("SELECT COUNT(*) FROM sensor_hardware").limit(1).fetchall()[0][0]
    )
    if cnt == 0:
        return 0

    # Pass 1: exact unique_id match (scoped by company when provided)
    store.conn.execute(
        """
        WITH ranked AS (
            SELECT
                *,
                ROW_NUMBER() OVER (
                    PARTITION BY unique_id, COALESCE(company, '')
                    ORDER BY installed_year DESC NULLS LAST, record_uid
                ) AS rn
            FROM sensor_hardware
            WHERE unique_id IS NOT NULL
        )
        UPDATE assets AS a
        SET
            sensor_type = s.sensor_type,
            sensor_telemetry_mode = COALESCE(s.telemetry_mode, a.sensor_telemetry_mode),
            sensor_manufacturer = COALESCE(s.manufacturer, a.sensor_manufacturer),
            sensor_model = COALESCE(s.model, a.sensor_model),
            sensor_source = COALESCE(s.source_eir_ref, a.sensor_source)
        FROM ranked AS s
        WHERE s.rn = 1
          AND a.source_asset_id = s.unique_id
          AND (s.company IS NULL OR a.company = s.company)
          AND a.asset_uid NOT LIKE 'southern_water_legacy:%'
        """
    )

    # Pass 2: permit_ref fallback for assets still missing sensor_type
    store.conn.execute(
        """
        WITH ranked AS (
            SELECT
                *,
                ROW_NUMBER() OVER (
                    PARTITION BY permit_ref, COALESCE(company, '')
                    ORDER BY installed_year DESC NULLS LAST, record_uid
                ) AS rn
            FROM sensor_hardware
            WHERE permit_ref IS NOT NULL
        )
        UPDATE assets AS a
        SET
            sensor_type = s.sensor_type,
            sensor_telemetry_mode = COALESCE(s.telemetry_mode, a.sensor_telemetry_mode),
            sensor_manufacturer = COALESCE(s.manufacturer, a.sensor_manufacturer),
            sensor_model = COALESCE(s.model, a.sensor_model),
            sensor_source = COALESCE(s.source_eir_ref, a.sensor_source)
        FROM ranked AS s
        WHERE s.rn = 1
          AND a.sensor_type IS NULL
          AND a.ea_permit_id = s.permit_ref
          AND (s.company IS NULL OR a.company = s.company)
          AND a.asset_uid NOT LIKE 'southern_water_legacy:%'
        """
    )

    matched = int(
        store.conn.sql(
            "SELECT COUNT(*) FROM assets WHERE sensor_type IS NOT NULL"
        ).limit(1).fetchall()[0][0]
    )
    return matched


def import_sensor_csv(
    store: LakehouseStore,
    csv_path: str | Path,
    company: str | None = None,
    source_eir_ref: str | None = None,
) -> SensorImportStats:
    """Read an EIR/FOI sensor hardware CSV, normalize types, store, and cross-walk to assets."""
    path = Path(csv_path)
    records: list[SensorHardwareRecord] = []
    by_type: dict[str, int] = {}
    rows_read = 0

    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames:
            return SensorImportStats(0, 0, 0, {})
        col_map = _resolve_columns(list(reader.fieldnames))

        def get(row: dict[str, Any], key: str) -> str | None:
            col = col_map.get(key)
            return _clean(row.get(col)) if col else None

        for idx, row in enumerate(reader):
            rows_read += 1
            uid = get(row, "unique_id")
            perm = get(row, "permit_ref")
            site = get(row, "site_name")
            if not uid and not perm and not site:
                continue

            comp = get(row, "company") or _clean(company)
            raw_type = get(row, "sensor_type")
            norm_type = normalize_sensor_type(raw_type)
            tel_mode = normalize_telemetry_mode(get(row, "telemetry_mode"))
            eir_ref = get(row, "source_eir_ref") or _clean(source_eir_ref) or path.name

            key_part = uid or perm or f"{site}_{idx}"
            rec_uid = f"{comp or 'uk'}:{key_part}"

            records.append(
                SensorHardwareRecord(
                    record_uid=rec_uid,
                    company=comp,
                    unique_id=uid,
                    permit_ref=perm,
                    site_name=site,
                    sensor_type=norm_type,
                    raw_sensor_type=raw_type,
                    telemetry_mode=tel_mode,
                    manufacturer=get(row, "manufacturer"),
                    model=get(row, "model"),
                    mcerts_certified=_parse_bool(get(row, "mcerts_certified")),
                    installed_year=_parse_year(get(row, "installed_year")),
                    source_eir_ref=eir_ref,
                    notes=get(row, "notes"),
                )
            )
            by_type[norm_type] = by_type.get(norm_type, 0) + 1

    stored = store.upsert_sensor_hardware(records)
    matched = apply_sensor_crosswalk(store)
    return SensorImportStats(
        rows_read=rows_read,
        rows_stored=stored,
        assets_matched=matched,
        by_sensor_type=dict(sorted(by_type.items(), key=lambda x: -x[1])),
    )
