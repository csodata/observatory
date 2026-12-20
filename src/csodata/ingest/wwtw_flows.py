"""Ingestion for WwTW DWF/FFT permits, 15-min MCERTS flows, and OSM/WIMS quality samples."""

from __future__ import annotations

import csv
import hashlib
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from csodata.ingest.adapters import request_json_with_retry
from csodata.schema import WWTWFlowObservation, WWTWQualitySample
from csodata.storage import LakehouseStore

EA_WIMS_MEASUREMENT_URL = (
    "https://environment.data.gov.uk/water-quality/data/measurement.json"
)
EA_HYDROLOGY_STATIONS_URL = (
    "https://environment.data.gov.uk/hydrology/id/stations.json"
)
EA_HYDROLOGY_MEASURES_URL = (
    "https://environment.data.gov.uk/hydrology/id/measures.json"
)

DETERMINAND_ALIASES: dict[str, str] = {
    "tn": "total_nitrogen",
    "total nitrogen": "total_nitrogen",
    "total_nitrogen": "total_nitrogen",
    "nitrogen total": "total_nitrogen",
    "nitrogen, total": "total_nitrogen",
    "nitrogen total as n": "total_nitrogen",
    "ammonia": "ammonia_n",
    "ammonia_n": "ammonia_n",
    "ammoniacal nitrogen": "ammonia_n",
    "ammoniacal nitrogen as n": "ammonia_n",
    "nh4-n": "ammonia_n",
    "tan": "ammonia_n",
    "cl": "chloride",
    "chloride": "chloride",
    "chloride ion": "chloride",
    "bod": "bod",
    "bod5": "bod",
    "bod atu": "bod",
    "bod5 atu": "bod",
    "cod": "cod",
    "chemical oxygen demand": "cod",
    "tss": "tss",
    "suspended solids": "tss",
    "solids, suspended at 105 c": "tss",
    "total suspended solids": "tss",
    "tp": "total_phosphorus",
    "total phosphorus": "total_phosphorus",
    "total_phosphorus": "total_phosphorus",
    "phosphorus": "total_phosphorus",
    "orthophosphate": "orthophosphate",
    "ortho-phosphate": "orthophosphate",
    "orthophosphate, reactive as p": "orthophosphate",
    "conductivity": "conductivity",
    "conductivity @ 25c": "conductivity",
    "conductivity at 25c": "conductivity",
    "electrical conductivity": "conductivity",
    "nitrate": "nitrate_n",
    "nitrate as n": "nitrate_n",
    "nitrite": "nitrite_n",
    "nitrite as n": "nitrite_n",
    "kjeldahl nitrogen": "kjeldahl_n",
    "nitrogen (kjeldahl)": "kjeldahl_n",
    "ammonium": "ammonium",
    "ph": "ph",
    "temperature": "temperature",
    "salinity": "salinity",
    "dissolved oxygen": "dissolved_oxygen",
    "turbidity": "turbidity",
    "chlorophyll": "chlorophyll",
}

_WIDE_COL_RE = re.compile(
    r"^(?P<det>[a-z0-9_]+)_(?P<pt>crude|influent|final|fe|effluent|storm)(?:_(?P<unit>mg_l|us_cm))?$",
    re.IGNORECASE,
)


def normalize_determinand(raw: str) -> str:
    """Normalize UK OSM/WIMS determinand names to canonical snake_case identifiers."""
    cleaned = re.sub(r"\s+", " ", raw.strip().lower())
    if cleaned in DETERMINAND_ALIASES:
        return DETERMINAND_ALIASES[cleaned]
    for alias, canon in DETERMINAND_ALIASES.items():
        if alias in cleaned:
            return canon
    return re.sub(r"[^a-z0-9]+", "_", cleaned).strip("_")


def parse_uk_timestamp(raw: str, default_tz: str = "Europe/London") -> datetime:
    """Parse ISO-8601 or UK DD/MM/YYYY timestamps and normalize to UTC."""
    s = raw.strip()
    if not s:
        raise ValueError("Empty timestamp string")
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=ZoneInfo(default_tz))
        return dt.astimezone(UTC)
    except ValueError:
        pass

    for fmt in (
        "%d/%m/%Y %H:%M:%S",
        "%d/%m/%Y %H:%M",
        "%d/%m/%y %H:%M:%S",
        "%d/%m/%y %H:%M",
        "%d/%m/%Y",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
    ):
        try:
            dt = datetime.strptime(s, fmt)
            return dt.replace(tzinfo=ZoneInfo(default_tz)).astimezone(UTC)
        except ValueError:
            continue
    raise ValueError(f"Unrecognized timestamp format: {raw!r}")


def _pick_col(row: dict[str, str], candidates: tuple[str, ...]) -> str | None:
    lower_map = {k.strip().lower(): v for k, v in row.items() if k is not None}
    for cand in candidates:
        if cand in lower_map and str(lower_map[cand]).strip() != "":
            return str(lower_map[cand]).strip()
    return None


def _parse_optional_float(val: str | None) -> float | None:
    if val is None or val == "":
        return None
    try:
        num = float(val.replace(",", ""))
    except ValueError:
        return None
    return num if num >= 0 else None


def _parse_optional_bool(val: str | None) -> bool | None:
    if val is None or val == "":
        return None
    low = val.strip().lower()
    if low in {"1", "true", "yes", "y"}:
        return True
    if low in {"0", "false", "no", "n"}:
        return False
    return None


def import_ea_dwf_permits(
    store: LakehouseStore,
    csv_path: str | Path,
) -> dict[str, int]:
    """Import EA Consented Discharges / WwTW permit CSV into `assets` permit columns."""
    updates: list[dict[str, Any]] = []
    rows_read = 0
    with Path(csv_path).open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            rows_read += 1
            asset_uid = _pick_col(row, ("asset_uid", "uid"))
            permit_ref = _pick_col(
                row,
                ("ea_permit_id", "permit_ref", "permit_number", "consent_number", "permit"),
            )
            dwf = _parse_optional_float(
                _pick_col(
                    row,
                    ("dwf_consent_m3d", "dwf", "dry_weather_flow", "max_daily_volume_m3d"),
                )
            )
            fft = _parse_optional_float(
                _pick_col(
                    row,
                    ("fft_consent_ls", "fft", "pfr", "pfr_ls", "pass_forward_flow_ls"),
                )
            )
            tank = _parse_optional_float(
                _pick_col(
                    row,
                    ("storm_tank_capacity_m3", "storm_tank_m3", "storm_containment_m3"),
                )
            )
            uv = _parse_optional_bool(_pick_col(row, ("uv_disinfection", "has_uv", "uv")))
            tanker = _parse_optional_bool(
                _pick_col(row, ("tanker_receiving_centre", "tanker_import", "receives_tankers"))
            )
            if not (asset_uid or permit_ref):
                continue
            if all(v is None for v in (dwf, fft, tank, uv, tanker)):
                continue
            updates.append(
                {
                    "asset_uid": asset_uid,
                    "ea_permit_id": permit_ref,
                    "dwf_consent_m3d": dwf,
                    "fft_consent_ls": fft,
                    "storm_tank_capacity_m3": tank,
                    "uv_disinfection": uv,
                    "tanker_receiving_centre": tanker,
                }
            )
    assets_updated = store.update_asset_wwtw_permits(updates)
    return {"rows_read": rows_read, "permit_rows_valid": len(updates), "assets_updated": assets_updated}


def import_mcerts_flow_csv(
    store: LakehouseStore,
    csv_path: str | Path,
    *,
    asset_uid: str | None = None,
    permit_ref: str | None = None,
    stream_type: str = "fft",
    sub_catchment: str = "main",
    unit: str = "l_s",
    uncertainty_pct: float = 8.0,
    source_eir_ref: str | None = None,
    tz_name: str = "Europe/London",
) -> dict[str, int]:
    """Import 15-min MCERTS FFT/FFW/FTW or daily FE CSV into `wwtw_flow_timeseries`."""
    rows: list[WWTWFlowObservation] = []
    dropouts = 0
    with Path(csv_path).open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            ts_raw = _pick_col(
                row, ("timestamp_utc", "timestamp", "datetime", "date_time", "date")
            )
            val_raw = _pick_col(row, ("value", "flow", "flow_ls", "flow_m3d", "rate"))
            if not ts_raw or val_raw is None:
                continue
            try:
                val = float(val_raw.replace(",", ""))
            except ValueError:
                continue

            row_uid = _pick_col(row, ("asset_uid",)) or asset_uid
            if not row_uid:
                raise ValueError("asset_uid must be provided either in CSV or as an argument")

            row_permit = _pick_col(row, ("permit_ref", "ea_permit_id", "permit")) or permit_ref
            row_stream = (_pick_col(row, ("stream_type", "stream")) or stream_type).lower()
            row_sub = (_pick_col(row, ("sub_catchment", "catchment")) or sub_catchment).lower()
            row_unit = _pick_col(row, ("unit",)) or unit
            qa_flag = (_pick_col(row, ("qa_flag", "quality")) or "ok").lower()
            if val <= 0 and qa_flag == "ok":
                qa_flag = "dropout"
                dropouts += 1

            ts_utc = parse_uk_timestamp(ts_raw, default_tz=tz_name)
            rows.append(
                WWTWFlowObservation(
                    asset_uid=row_uid,
                    permit_ref=row_permit,
                    stream_type=row_stream,
                    sub_catchment=row_sub,
                    timestamp_utc=ts_utc,
                    value=val,
                    unit=row_unit,
                    uncertainty_pct=uncertainty_pct,
                    qa_flag=qa_flag,
                    source_eir_ref=source_eir_ref,
                )
            )
    inserted = store.upsert_wwtw_flows(rows)
    return {"rows_imported": inserted, "dropouts_flagged": dropouts}


def _make_sample_uid(
    asset_uid: str,
    sample_point: str,
    sub_catchment: str,
    ts_utc: datetime,
    determinand: str,
) -> str:
    raw = f"{asset_uid}|{sample_point}|{sub_catchment}|{ts_utc.isoformat()}|{determinand}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def import_osm_quality_csv(
    store: LakehouseStore,
    csv_path: str | Path,
    *,
    asset_uid: str | None = None,
    permit_ref: str | None = None,
    source_ref: str | None = None,
    tz_name: str = "Europe/London",
) -> dict[str, int]:
    """Import paired Crude Influent / Final Effluent OSM chemistry CSV (long or wide)."""
    samples: list[WWTWQualitySample] = []
    with Path(csv_path).open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            ts_raw = _pick_col(
                row, ("timestamp_utc", "timestamp", "sample_datetime", "date_time", "date")
            )
            if not ts_raw:
                continue
            ts_utc = parse_uk_timestamp(ts_raw, default_tz=tz_name)
            row_uid = _pick_col(row, ("asset_uid",)) or asset_uid
            if not row_uid:
                raise ValueError("asset_uid must be provided either in CSV or as an argument")
            row_permit = _pick_col(row, ("permit_ref", "ea_permit_id", "permit")) or permit_ref
            row_sub = (_pick_col(row, ("sub_catchment", "catchment")) or "main").lower()
            mode = (_pick_col(row, ("sampling_mode", "sample_type", "mode")) or "unknown").lower()

            # Long-format row
            det_raw = _pick_col(row, ("determinand", "parameter"))
            val_raw = _pick_col(row, ("value", "result"))
            if det_raw and val_raw is not None:
                try:
                    val = float(val_raw.replace(",", ""))
                except ValueError:
                    continue
                sp = (_pick_col(row, ("sample_point", "location")) or "final_effluent").lower()
                det = normalize_determinand(det_raw)
                unit = _pick_col(row, ("unit",)) or ("uS/cm" if det == "conductivity" else "mg/L")
                samples.append(
                    WWTWQualitySample(
                        sample_uid=_make_sample_uid(row_uid, sp, row_sub, ts_utc, det),
                        asset_uid=row_uid,
                        permit_ref=row_permit,
                        sample_point=sp,
                        sub_catchment=row_sub,
                        timestamp_utc=ts_utc,
                        sampling_mode=mode,
                        determinand=det,
                        value=val,
                        unit=unit,
                        source_ref=source_ref,
                    )
                )
                continue

            # Wide-format row (e.g. tn_crude_mg_l, tn_final_mg_l, chloride_crude_mg_l)
            for col, cell in row.items():
                if not col or cell is None or str(cell).strip() == "":
                    continue
                m = _WIDE_COL_RE.match(col.strip())
                if not m:
                    continue
                try:
                    val = float(str(cell).replace(",", ""))
                except ValueError:
                    continue
                det = normalize_determinand(m.group("det"))
                pt_raw = m.group("pt").lower()
                if pt_raw in {"crude", "influent"}:
                    sp = "crude_influent"
                elif pt_raw in {"final", "fe", "effluent"}:
                    sp = "final_effluent"
                else:
                    sp = "storm_overflow"
                unit_tag = (m.group("unit") or "").lower()
                unit = "uS/cm" if (unit_tag == "us_cm" or det == "conductivity") else "mg/L"
                samples.append(
                    WWTWQualitySample(
                        sample_uid=_make_sample_uid(row_uid, sp, row_sub, ts_utc, det),
                        asset_uid=row_uid,
                        permit_ref=row_permit,
                        sample_point=sp,
                        sub_catchment=row_sub,
                        timestamp_utc=ts_utc,
                        sampling_mode=mode,
                        determinand=det,
                        value=val,
                        unit=unit,
                        source_ref=source_ref,
                    )
                )

    inserted = store.upsert_wwtw_samples(samples)
    return {"samples_imported": inserted}


async def fetch_ea_wims_samples(
    client: httpx.AsyncClient,
    sampling_point_id: str,
    *,
    asset_uid: str,
    permit_ref: str | None = None,
    sample_point: str = "receiving_water",
    start_date: str | None = None,
    end_date: str | None = None,
    limit: int = 500,
) -> list[WWTWQualitySample]:
    """Fetch water quality measurements from the EA WIMS Water Quality Archive API."""
    params: dict[str, Any] = {
        "samplingPoint": sampling_point_id,
        "_limit": limit,
        "_sort": "-sampleDateTime",
    }
    if start_date:
        params["startDate"] = start_date
    if end_date:
        params["endDate"] = end_date

    payload = await request_json_with_retry(client, EA_WIMS_MEASUREMENT_URL, params=params)
    items = payload.get("items") or []
    samples: list[WWTWQualitySample] = []
    for item in items:
        sample_obj = item.get("sample") or {}
        dt_str = sample_obj.get("sampleDateTime")
        result_val = item.get("result")
        if not dt_str or result_val is None:
            continue
        try:
            val = float(result_val)
            ts_utc = parse_uk_timestamp(str(dt_str), default_tz="UTC")
        except (TypeError, ValueError):
            continue

        det_obj = item.get("determinand") or {}
        det_label = str(det_obj.get("label") or det_obj.get("definition") or "unknown")
        det = normalize_determinand(det_label)
        unit_obj = det_obj.get("unit") or {}
        unit = str(unit_obj.get("label") or "mg/L")
        samples.append(
            WWTWQualitySample(
                sample_uid=_make_sample_uid(
                    asset_uid, sample_point, sampling_point_id.lower(), ts_utc, det
                ),
                asset_uid=asset_uid,
                permit_ref=permit_ref,
                sample_point=sample_point,
                sub_catchment=sampling_point_id.lower(),
                timestamp_utc=ts_utc,
                sampling_mode="grab",
                determinand=det,
                value=val,
                unit=unit,
                source_ref=f"ea_wims:{sampling_point_id}",
            )
        )
    return samples


_HYDRO_MEASURE_TAG_MAP = {
    "-amm-": ("ammonium", "mg/L"),
    "-cond-": ("conductivity", "uS/cm"),
    "-ph-": ("ph", "pH"),
    "-temp-": ("temperature", "degC"),
    "-sal-": ("salinity", "PSU"),
    "-do-": ("dissolved_oxygen", "mg/L"),
    "-turb-": ("turbidity", "NTU"),
    "-cphyll-": ("chlorophyll", "ug/L"),
}


async def fetch_ea_hydrology_wq_samples(
    client: httpx.AsyncClient,
    *,
    lat: float = 50.835,
    lon: float = -0.99,
    dist_km: float = 15.0,
    asset_uid: str = "solent_harbours",
    limit_per_measure: int = 100,
) -> tuple[list[dict[str, Any]], list[WWTWQualitySample]]:
    """Fetch continuous water-quality sonde readings from EA Hydrology API."""
    payload = await request_json_with_retry(
        client,
        EA_HYDROLOGY_STATIONS_URL,
        params={"lat": lat, "long": lon, "dist": dist_km, "_limit": 50},
    )
    station_items = payload.get("items") or []
    station_summaries: list[dict[str, Any]] = []
    samples: list[WWTWQualitySample] = []

    for st in station_items:
        notation = str(st.get("notation") or "").strip()
        label = str(st.get("label") or notation).strip()
        st_lat = st.get("lat")
        st_lon = st.get("long")
        measures = st.get("measures") or []
        wq_measures: list[tuple[str, str, str]] = []
        for m in measures:
            if not isinstance(m, dict):
                continue
            mid = str(m.get("@id") or "")
            if not mid:
                continue
            low_mid = mid.lower()
            matched_det: tuple[str, str] | None = None
            for tag, det_unit in _HYDRO_MEASURE_TAG_MAP.items():
                if tag in low_mid:
                    # Prefer mg/L over % for dissolved oxygen
                    if tag == "-do-" and low_mid.endswith("-pct"):
                        continue
                    matched_det = det_unit
                    break
            if matched_det is not None:
                https_mid = mid.replace("http://", "https://", 1)
                wq_measures.append((https_mid, matched_det[0], matched_det[1]))

        if not notation or not wq_measures:
            continue

        station_summaries.append(
            {
                "station_id": notation,
                "label": label,
                "lat": float(st_lat) if st_lat is not None else None,
                "lon": float(st_lon) if st_lon is not None else None,
                "measures_count": len(wq_measures),
            }
        )

        for mid, det, unit in wq_measures:
            try:
                r_payload = await request_json_with_retry(
                    client,
                    f"{mid}/readings.json",
                    params={"_limit": limit_per_measure, "_sort": "-dateTime"},
                )
            except Exception:  # noqa: BLE001
                continue
            for item in r_payload.get("items") or []:
                dt_raw = item.get("dateTime") or item.get("date")
                val_raw = item.get("value")
                if dt_raw is None or val_raw is None:
                    continue
                try:
                    val = float(val_raw)
                    ts_utc = parse_uk_timestamp(str(dt_raw), default_tz="Europe/London")
                except (TypeError, ValueError):
                    continue
                samples.append(
                    WWTWQualitySample(
                        sample_uid=_make_sample_uid(
                            asset_uid, "receiving_water", notation.lower(), ts_utc, det
                        ),
                        asset_uid=asset_uid,
                        permit_ref=None,
                        sample_point="receiving_water",
                        sub_catchment=notation.lower(),
                        timestamp_utc=ts_utc,
                        sampling_mode="continuous_sonde",
                        determinand=det,
                        value=val,
                        unit=unit,
                        source_ref=f"ea_hydrology:{notation}",
                    )
                )

    return station_summaries, samples


async def fetch_ea_national_ammonium_sondes(
    client: httpx.AsyncClient,
    *,
    max_stations: int = 40,
    limit_per_measure: int = 50,
) -> tuple[list[dict[str, Any]], list[WWTWQualitySample]]:
    """Fetch national EA Hydrology continuous ammonium sonde readings across England."""
    payload = await request_json_with_retry(
        client,
        EA_HYDROLOGY_MEASURES_URL,
        params={"observedProperty": "ammonium", "_limit": 500},
    )
    items = payload.get("items") or []
    stations_seen: dict[str, dict[str, Any]] = {}
    for m in items:
        mid = str(m.get("@id") or "")
        st = m.get("station") if isinstance(m.get("station"), dict) else {}
        st_id_url = str(st.get("@id") or "")
        notation = st_id_url.rstrip("/").split("/")[-1] if st_id_url else ""
        if not mid or not notation:
            continue
        if notation not in stations_seen:
            stations_seen[notation] = {
                "station_id": notation,
                "label": str(st.get("label") or m.get("label") or notation),
                "lat": float(st["lat"]) if st.get("lat") is not None else None,
                "lon": float(st["long"]) if st.get("long") is not None else None,
                "measure_url": mid.replace("http://", "https://", 1),
            }
        if len(stations_seen) >= max_stations:
            break

    station_summaries: list[dict[str, Any]] = []
    samples: list[WWTWQualitySample] = []
    for notation, info in stations_seen.items():
        try:
            r_payload = await request_json_with_retry(
                client,
                f"{info['measure_url']}/readings.json",
                params={"_limit": limit_per_measure, "_sort": "-dateTime"},
            )
        except Exception:  # noqa: BLE001
            continue
        r_items = r_payload.get("items") or []
        if not r_items:
            continue
        station_summaries.append(
            {
                "station_id": notation,
                "label": info["label"],
                "lat": info["lat"],
                "lon": info["lon"],
                "readings_fetched": len(r_items),
            }
        )
        for item in r_items:
            dt_raw = item.get("dateTime") or item.get("date")
            val_raw = item.get("value")
            if dt_raw is None or val_raw is None:
                continue
            try:
                val = float(val_raw)
                ts_utc = parse_uk_timestamp(str(dt_raw), default_tz="Europe/London")
            except (TypeError, ValueError):
                continue
            samples.append(
                WWTWQualitySample(
                    sample_uid=_make_sample_uid(
                        "uk_ea_sondes", "receiving_water", notation.lower(), ts_utc, "ammonium"
                    ),
                    asset_uid="uk_ea_sondes",
                    permit_ref=None,
                    sample_point="receiving_water",
                    sub_catchment=notation.lower(),
                    timestamp_utc=ts_utc,
                    sampling_mode="continuous_sonde",
                    determinand="ammonium",
                    value=val,
                    unit="mg/L",
                    source_ref=f"ea_hydrology_national:{notation}",
                )
            )
    return station_summaries, samples
