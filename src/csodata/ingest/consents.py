"""EA / NRW Consented Discharges to Controlled Waters public register importer & cross-walk."""

from __future__ import annotations

import csv
import re
import shutil
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from csodata.geo import haversine_km, is_valid_uk_latlon, osgb_to_wgs84
from csodata.schema import ConsentedDischarge
from csodata.storage import LakehouseStore

EA_CONSENTED_DISCHARGES_ZIP_URL = (
    "https://environment.data.gov.uk/api/file/download"
    "?fileDataSetId=a54fdea1-7769-4b22-a518-10d51fed6f33"
    "&fileName=Consented%20Discharges%20to%20Controlled%20Waters%20with%20Conditions.zip"
)
NRW_CONSENTS_WFS_CSV_URL = (
    "https://datamap.gov.wales/geoserver/ows"
    "?service=WFS&version=2.0.0&request=GetFeature"
    "&typeName=geonode:nrw_water_quality_permits&outputFormat=csv"
)

# OSGB 100 km grid square letter lookup
_OSGB_GRID_LETTERS = {
    "SV": (0, 0), "SW": (1, 0), "SX": (2, 0), "SY": (3, 0), "SZ": (4, 0), "TV": (5, 0),
    "SR": (1, 1), "SS": (1, 1), "ST": (3, 1), "SU": (4, 1), "TQ": (5, 1), "TR": (6, 1),
    "SM": (1, 2), "SN": (2, 2), "SO": (3, 2), "SP": (4, 2), "TL": (5, 2), "TM": (6, 2),
    "SH": (2, 3), "SJ": (3, 3), "SK": (4, 3), "TF": (5, 3), "TG": (6, 3),
    "SC": (2, 4), "SD": (3, 4), "SE": (4, 4), "TA": (5, 4),
    "NW": (1, 5), "NX": (2, 5), "NY": (3, 5), "NZ": (4, 5),
    "NR": (1, 6), "NS": (2, 6), "NT": (3, 6), "NU": (4, 6),
    "NM": (1, 7), "NN": (2, 7), "NO": (3, 7),
    "NG": (1, 8), "NH": (2, 8), "NJ": (3, 8), "NK": (4, 8),
    "NB": (1, 9), "NC": (2, 9), "ND": (3, 9),
    "HY": (3, 10), "HZ": (4, 10), "HT": (3, 11), "HU": (4, 11), "HP": (4, 12),
}


def normalize_permit_ref(ref: str | None) -> str | None:
    """Normalize an EA/NRW/SEPA permit reference (uppercase, strip whitespace/punctuation)."""
    if not ref:
        return None
    cleaned = re.sub(r"[^A-Z0-9]", "", str(ref).strip().upper())
    return cleaned or None


def parse_osgb_ngr(ngr: str | None) -> tuple[float | None, float | None]:
    """Convert an OSGB National Grid Reference (e.g. 'SZ 63400 98200') to (easting, northing)."""
    if not ngr:
        return None, None
    s = re.sub(r"\s+", "", str(ngr).strip().upper())
    if len(s) < 4 or not s[:2].isalpha() or not s[2:].isdigit():
        return None, None
    digits = s[2:]
    if len(digits) % 2 != 0:
        return None, None
    sq = _OSGB_GRID_LETTERS.get(s[:2])
    if sq is None:
        return None, None
    half = len(digits) // 2
    scale = 10 ** (5 - half)
    e = sq[0] * 100_000 + int(digits[:half]) * scale
    n = sq[1] * 100_000 + int(digits[half:]) * scale
    return float(e), float(n)


def _pick(row: dict[str, str], keys: tuple[str, ...]) -> str | None:
    for k in keys:
        v = row.get(k)
        if v is not None and str(v).strip() not in ("", "NA", "N/A", "NULL", "None"):
            return str(v).strip()
    return None


def _to_float(val: str | None) -> float | None:
    if not val:
        return None
    try:
        return float(val.replace(",", ""))
    except ValueError:
        return None


def parse_consents_csv(path: str | Path, source_agency: str = "EA") -> list[ConsentedDischarge]:
    """Parse an EA or NRW Consented Discharges CSV into ConsentedDischarge records."""
    csv_path = Path(path)
    out_by_ref: dict[str, ConsentedDischarge] = {}
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for raw_row in reader:
            row = {k.strip().lower(): (v or "").strip() for k, v in raw_row.items() if k}
            raw_permit = _pick(
                row,
                ("permit_number", "permit_ref", "permit reference", "consent_number", "permit", "epr_reference"),
            )
            norm_ref = normalize_permit_ref(raw_permit)
            if not norm_ref:
                continue

            lat = _to_float(_pick(row, ("lat", "latitude")))
            lon = _to_float(_pick(row, ("lon", "lng", "longitude")))
            ngr = _pick(row, ("discharge_ngr", "ngr", "outlet_grid_ref", "grid_ref", "national_grid_reference"))
            if not is_valid_uk_latlon(lat, lon):
                e = _to_float(_pick(row, ("easting", "outlet_easting", "ngr_easting")))
                n = _to_float(_pick(row, ("northing", "outlet_northing", "ngr_northing")))
                if (e is None or n is None) and ngr:
                    e, n = parse_osgb_ngr(ngr)
                lat, lon = osgb_to_wgs84(e, n)

            rec = ConsentedDischarge(
                permit_ref=norm_ref,
                permit_version=_pick(row, ("permit_version", "version")),
                holder=_pick(row, ("holder", "permit_holder", "company", "operator")),
                site_name=_pick(row, ("site_name", "site", "discharge_site_name", "works_name")),
                effluent_type=_pick(row, ("effluent_type", "discharge_type", "type")),
                receiving_water=_pick(row, ("receiving_water", "receiving_water_name", "watercourse")),
                ngr=ngr,
                lat=lat,
                lon=lon,
                dwf_consent_m3d=_to_float(_pick(row, ("dwf_consent_m3d", "dry_weather_flow", "dwf", "dwf_m3d"))),
                max_flow_m3d=_to_float(_pick(row, ("max_flow_m3d", "max_daily_volume", "max_flow"))),
                issued_date=_pick(row, ("issued_date", "effective_date")),
                revoked_date=_pick(row, ("revoked_date", "revocation_date")),
                source_agency=source_agency,
            )
            out_by_ref[norm_ref] = rec
    return list(out_by_ref.values())


@dataclass(frozen=True)
class ConsentsImportStats:
    records_loaded: int
    assets_matched: int
    coord_discrepancies_gt_500m: int


def apply_consents_crosswalk(store: LakehouseStore) -> tuple[int, int]:
    """Match assets.ea_permit_id against consented_discharges, updating DWF, receiving water, and coord delta."""
    consents_df = store.query_df(
        """
        SELECT permit_ref, receiving_water, lat, lon, dwf_consent_m3d, source_agency
        FROM consented_discharges
        """
    )
    if consents_df.is_empty():
        return 0, 0
    by_ref = {r["permit_ref"]: r for r in consents_df.to_dicts()}

    assets_df = store.query_df(
        """
        SELECT asset_uid, ea_permit_id, lat, lon, dwf_consent_m3d
        FROM assets
        WHERE asset_uid NOT LIKE 'southern_water_legacy:%'
          AND ea_permit_id IS NOT NULL
        """
    )
    updates: list[tuple[Any, ...]] = []
    discrepancies = 0
    for a in assets_df.to_dicts():
        nref = normalize_permit_ref(a["ea_permit_id"])
        if not nref or nref not in by_ref:
            continue
        c = by_ref[nref]
        diff_m: float | None = None
        if (
            a.get("lat") is not None
            and a.get("lon") is not None
            and c.get("lat") is not None
            and c.get("lon") is not None
        ):
            diff_m = round(
                haversine_km(float(a["lat"]), float(a["lon"]), float(c["lat"]), float(c["lon"])) * 1000.0,
                1,
            )
            if diff_m > 500.0:
                discrepancies += 1
        dwf = a.get("dwf_consent_m3d") if a.get("dwf_consent_m3d") is not None else c.get("dwf_consent_m3d")
        updates.append(
            (
                dwf,
                c.get("receiving_water"),
                diff_m,
                c.get("source_agency"),
                a["asset_uid"],
            )
        )

    if updates:
        store.conn.executemany(
            """
            UPDATE assets
            SET dwf_consent_m3d = COALESCE(?, dwf_consent_m3d),
                consent_receiving_water = COALESCE(?, consent_receiving_water),
                consent_coord_diff_m = ?,
                consent_source_agency = COALESCE(?, consent_source_agency)
            WHERE asset_uid = ?
            """,
            updates,
        )
    return len(updates), discrepancies


def import_consents_csv(
    store: LakehouseStore,
    csv_path: str | Path,
    source_agency: str = "EA",
) -> ConsentsImportStats:
    """Import an EA/NRW Consented Discharges CSV and cross-walk onto assets."""
    records = parse_consents_csv(csv_path, source_agency=source_agency)
    loaded = store.upsert_consented_discharges(records)
    matched, disc = apply_consents_crosswalk(store)
    return ConsentsImportStats(
        records_loaded=loaded,
        assets_matched=matched,
        coord_discrepancies_gt_500m=disc,
    )


def parse_nrw_consents_csv(path: str | Path) -> list[ConsentedDischarge]:
    """Parse an NRW DataMapWales WFS water quality permits CSV into ConsentedDischarge records."""
    out_by_ref: dict[str, ConsentedDischarge] = {}
    with Path(path).open("r", encoding="utf-8-sig", newline="") as f:
        for raw_row in csv.DictReader(f):
            row = {k.strip().lower(): (v or "").strip() for k, v in raw_row.items() if k}
            status = (row.get("permit_status") or "").lower()
            if status and any(bad in status for bad in ("revoked", "surrendered", "expired")):
                continue
            nref = normalize_permit_ref(row.get("permit_number"))
            if not nref:
                continue

            ngr = _pick(row, ("outlet_ngr", "site_ngr"))
            e, n = parse_osgb_ngr(ngr)
            lat, lon = osgb_to_wgs84(e, n)

            det = (row.get("determinand") or "").lower()
            lim1 = _to_float(row.get("limit_1"))
            lim2 = _to_float(row.get("limit_2"))
            dwf: float | None = None
            mxd: float | None = None
            if "dry weather flow" in det or det == "dwf":
                dwf = lim1 or lim2
            elif "max" in det and ("daily" in det or "volume" in det):
                mxd = lim1 or lim2

            prev = out_by_ref.get(nref)
            if prev is None:
                out_by_ref[nref] = ConsentedDischarge(
                    permit_ref=nref,
                    holder=row.get("operator") or None,
                    site_name=row.get("site_name") or None,
                    effluent_type=row.get("discharge_type") or None,
                    receiving_water=row.get("receiving_waters") or None,
                    ngr=ngr,
                    lat=lat,
                    lon=lon,
                    dwf_consent_m3d=dwf,
                    max_flow_m3d=mxd,
                    issued_date=row.get("effective_date") or row.get("issue_date") or None,
                    source_agency="NRW",
                )
            else:
                out_by_ref[nref] = prev.model_copy(
                    update={
                        "dwf_consent_m3d": max(x for x in (prev.dwf_consent_m3d, dwf) if x is not None)
                        if (prev.dwf_consent_m3d is not None or dwf is not None)
                        else None,
                        "max_flow_m3d": max(x for x in (prev.max_flow_m3d, mxd) if x is not None)
                        if (prev.max_flow_m3d is not None or mxd is not None)
                        else None,
                        "receiving_water": prev.receiving_water or row.get("receiving_waters") or None,
                        "lat": prev.lat if prev.lat is not None else lat,
                        "lon": prev.lon if prev.lon is not None else lon,
                    }
                )
    return list(out_by_ref.values())


def sync_nrw_consented_discharges(
    store: LakehouseStore,
    cache_path: Path | None = None,
    force: bool = False,
) -> ConsentsImportStats:
    """Download/load NRW Water Company permits from DataMapWales WFS and cross-walk onto assets."""
    cp = cache_path or (store.root_dir / "cache" / "nrw_consented_discharges.csv")
    if not cp.exists() or force:
        cp.parent.mkdir(parents=True, exist_ok=True)
        headers = {"User-Agent": "csodata-observatory/2.0 (+https://github.com/csodata)"}
        url = (
            f"{NRW_CONSENTS_WFS_CSV_URL}"
            "&CQL_FILTER=operator%20LIKE%20%27%25DWR%20CYMRU%25%27"
            "%20OR%20operator%20LIKE%20%27%25WELSH%20WATER%25%27"
            "%20OR%20operator%20LIKE%20%27%25HAFREN%25%27"
        )
        tmp = cp.with_suffix(".csv.part")
        with (
            httpx.Client(timeout=120.0, follow_redirects=True, headers=headers) as client,
            client.stream("GET", url) as resp,
        ):
            resp.raise_for_status()
            with tmp.open("wb") as f:
                for chunk in resp.iter_bytes(65536):
                    f.write(chunk)
        tmp.replace(cp)

    records = parse_nrw_consents_csv(cp)
    loaded = store.upsert_consented_discharges(records)
    matched, disc = apply_consents_crosswalk(store)
    return ConsentsImportStats(
        records_loaded=loaded,
        assets_matched=matched,
        coord_discrepancies_gt_500m=disc,
    )


def download_ea_consented_discharges(
    cache_path: Path = Path("data/cache/ea_consented_discharges.zip"),
    force: bool = False,
) -> Path:
    """Stream-download the official EA Consented Discharges with Conditions ZIP."""
    if cache_path.exists() and not force:
        return cache_path
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = cache_path.with_suffix(".zip.part")
    headers = {"User-Agent": "csodata-observatory/2.0 (+https://github.com/csodata)"}
    with (
        httpx.Client(timeout=180.0, follow_redirects=True, headers=headers) as client,
        client.stream("GET", EA_CONSENTED_DISCHARGES_ZIP_URL) as resp,
    ):
        resp.raise_for_status()
        with tmp_path.open("wb") as f:
            for chunk in resp.iter_bytes(65536):
                f.write(chunk)
    tmp_path.replace(cache_path)
    return cache_path


def _parse_ea_accdb(accdb_path: Path) -> list[ConsentedDischarge]:
    """Stream-parse `consents_active` and `Effluents` from an EA .accdb using mdbtools."""
    if shutil.which("mdb-export") is None:
        raise RuntimeError(
            "mdbtools is required to extract EA .accdb archives; "
            "install via `brew install mdbtools` or `apt install mdbtools`."
        )

    # 1. Stream Effluents to index DWF (m3_d) and MAX_DAILY (m3_d) by (permit_ref, version)
    dwf_by_ver: dict[tuple[str, str], float] = {}
    max_by_ver: dict[tuple[str, str], float] = {}
    dwf_by_ref: dict[str, float] = {}
    max_by_ref: dict[str, float] = {}

    proc_eff = subprocess.Popen(
        ["mdb-export", str(accdb_path), "Effluents"],
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert proc_eff.stdout is not None
    for row in csv.DictReader(proc_eff.stdout):
        nref = normalize_permit_ref(row.get("PERMIT_REF"))
        if not nref:
            continue
        ver = str(row.get("VERSION") or "").strip()
        dwf = _to_float(row.get("DWF (m3_d)"))
        mxd = _to_float(row.get("MAX_DAILY (m3_d)"))
        if dwf is not None and dwf > 0:
            if ver:
                dwf_by_ver[(nref, ver)] = max(dwf_by_ver.get((nref, ver), 0.0), dwf)
            dwf_by_ref[nref] = max(dwf_by_ref.get(nref, 0.0), dwf)
        if mxd is not None and mxd > 0:
            if ver:
                max_by_ver[(nref, ver)] = max(max_by_ver.get((nref, ver), 0.0), mxd)
            max_by_ref[nref] = max(max_by_ref.get(nref, 0.0), mxd)
    rc_eff = proc_eff.wait()
    if rc_eff != 0:
        raise RuntimeError(f"mdb-export Effluents failed with exit code {rc_eff}")

    # 2. Stream consents_active and join effluent limits
    out_by_ref: dict[str, ConsentedDischarge] = {}
    proc_act = subprocess.Popen(
        ["mdb-export", str(accdb_path), "consents_active"],
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    assert proc_act.stdout is not None
    for row in csv.DictReader(proc_act.stdout):
        nref = normalize_permit_ref(row.get("PERMIT_NUMBER"))
        if not nref:
            continue
        ver = str(row.get("PERMIT_VERSION") or "").strip()
        ngr = (
            row.get("OUTLET_GRID_REF")
            or row.get("DISCHARGE_NGR")
            or row.get("EFFLUENT_GRID_REF")
            or ""
        ).strip() or None
        e, n = parse_osgb_ngr(ngr)
        lat, lon = osgb_to_wgs84(e, n)

        dwf = dwf_by_ver.get((nref, ver)) if ver else None
        if dwf is None:
            dwf = dwf_by_ref.get(nref)
        mxd = max_by_ver.get((nref, ver)) if ver else None
        if mxd is None:
            mxd = max_by_ref.get(nref)

        existing = out_by_ref.get(nref)
        # Prefer records with valid coordinates / DWF / higher version
        if existing is not None and existing.dwf_consent_m3d is not None and dwf is None:
            continue

        out_by_ref[nref] = ConsentedDischarge(
            permit_ref=nref,
            permit_version=ver or None,
            holder=(row.get("COMPANY_NAME") or "").strip() or None,
            site_name=(row.get("DISCHARGE_SITE_NAME") or "").strip() or None,
            effluent_type=(row.get("EFF_TYPE_DESCRIPTION") or "").strip() or None,
            receiving_water=(row.get("RECEIVING_WATER") or "").strip() or None,
            ngr=ngr,
            lat=lat,
            lon=lon,
            dwf_consent_m3d=dwf,
            max_flow_m3d=mxd,
            issued_date=(row.get("ISSUED_DATE") or "").strip() or None,
            revoked_date=(row.get("REVOCATION_DATE") or "").strip() or None,
            source_agency="EA",
        )
    rc_act = proc_act.wait()
    if rc_act != 0:
        raise RuntimeError(f"mdb-export consents_active failed with exit code {rc_act}")
    return list(out_by_ref.values())


def parse_ea_consents_zip(zip_path: str | Path) -> list[ConsentedDischarge]:
    """Parse an EA Consented Discharges ZIP containing CSV(s) or an .accdb database."""
    zp = Path(zip_path)
    with zipfile.ZipFile(zp) as zf:
        names = zf.namelist()
        accdb_members = [n for n in names if n.lower().endswith((".accdb", ".mdb"))]
        if accdb_members:
            with tempfile.TemporaryDirectory() as td:
                extracted = Path(zf.extract(accdb_members[0], td))
                return _parse_ea_accdb(extracted)

        csv_members = [n for n in names if n.lower().endswith(".csv")]
        if not csv_members:
            raise ValueError(f"No .accdb or .csv files found inside {zp}")
        merged: dict[str, ConsentedDischarge] = {}
        with tempfile.TemporaryDirectory() as td:
            for member in csv_members:
                extracted = Path(zf.extract(member, td))
                for rec in parse_consents_csv(extracted, source_agency="EA"):
                    prev = merged.get(rec.permit_ref)
                    if prev is None:
                        merged[rec.permit_ref] = rec
                    else:
                        merged[rec.permit_ref] = prev.model_copy(
                            update={
                                "dwf_consent_m3d": rec.dwf_consent_m3d or prev.dwf_consent_m3d,
                                "max_flow_m3d": rec.max_flow_m3d or prev.max_flow_m3d,
                                "receiving_water": prev.receiving_water or rec.receiving_water,
                                "lat": prev.lat if prev.lat is not None else rec.lat,
                                "lon": prev.lon if prev.lon is not None else rec.lon,
                            }
                        )
        return list(merged.values())


def sync_ea_consented_discharges(
    store: LakehouseStore,
    cache_path: Path | None = None,
    force: bool = False,
) -> ConsentsImportStats:
    """Download/load the official EA Consented Discharges ZIP and cross-walk onto assets."""
    zp = download_ea_consented_discharges(
        cache_path=cache_path or (store.root_dir / "cache" / "ea_consented_discharges.zip"),
        force=force,
    )
    records = parse_ea_consents_zip(zp)
    loaded = store.upsert_consented_discharges(records)
    matched, disc = apply_consents_crosswalk(store)
    return ConsentsImportStats(
        records_loaded=loaded,
        assets_matched=matched,
        coord_discrepancies_gt_500m=disc,
    )
