"""Official lists of designated bathing waters in England and Wales, and the names on them.

Records name waters in their own way: several in one field, with ";", "," or "and" between
them, and often by an older name. ``OfficialWaters.split`` gives the names on the lists.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from csodata.geo import is_valid_uk_latlon
from csodata.ingest.environment import EA_BWQ_ROOT, NRW_BWQ_ROOT, fetch_bathing_waters
from csodata.ingest.source_copy import read_newest_copy

Row = dict[str, Any]

# Dated copies for builds that hold no newer one: both services can refuse the hosted build.
PACKAGED_DIR = Path(__file__).parents[1] / "export" / "assets"


@dataclass(frozen=True)
class BathingWaterList:
    country: str
    source: str
    url: str
    file: str  # the copy held in data/cache
    packaged_file: str  # the copy kept in the package
    credit: str

    @property
    def packaged(self) -> Path:
        return PACKAGED_DIR / self.packaged_file


ENGLAND = BathingWaterList(
    "England",
    "EA Bathing Water Quality API",
    EA_BWQ_ROOT,
    "protected_waters.json",
    "bathing_waters_england.json",
    "Contains Environment Agency information © Environment Agency and database right",
)
WALES = BathingWaterList(
    "Wales",
    "NRW Bathing Water Quality API",
    NRW_BWQ_ROOT,
    "nrw_bathing_waters.json",
    "bathing_waters_wales.json",
    "Contains Natural Resources Wales information © Natural Resources Wales and Database Right. "
    "All rights Reserved.",
)
BATHING_WATER_LISTS = (ENGLAND, WALES)

# Other names that records use, by the ID on the list. An ID stays the same when a water is
# renamed. Add a name only with proof that it is the same water, not because it looks alike.
OTHER_NAMES: dict[str, tuple[str, ...]] = {
    # England: Defra's yearly classification reports give the name for each ID, 2018 to 2026.
    # https://www.gov.uk/government/publications/bathing-waters-in-england-compliance-reports
    "ukf3102-09600": ("Ingoldmells South",),  # to 2024
    "ukj3307-16300": ("Eastoke",),  # to 2025, as are the rest
    "ukj3307-16350": ("Beachlands Central",),
    "ukj3307-16400": ("Beachlands West",),
    "ukk4305-24700": ("Dartmouth Castle and Sugary Cove",),
    # Now Seabrook. Sandgate Granville Parade (13350) is another water, new in 2026.
    "ukj4208-13400": ("Sandgate",),
    # Wales: NRW's list to 2013 has these two names for the same IDs.
    # https://datamap.gov.wales/layers/inspire-nrw:EUBathingWaterCompliance
    "ukl1302-40600": ("Rhyl",),
    "ukl1302-40700": ("Prestatyn",),
    # Wales: NRW's profile of each water uses the other name, or describes the place.
    "ukl1403-37900": ("Amroth",),
    "ukl1402-38630": ("Poppit Sands",),
    "ukl1403-38300": ("Broadhaven Beach",),  # recorded for the Walton West works beside it
    "ukl1302-40550": ("Marine Lake",),  # recorded for overflows in Rhyl
}

_SEPARATOR = re.compile(r"(\s*[;,\r\n]\s*(?:and\s+)?|\s+and\s+|\s*&\s*)", re.IGNORECASE)


def _key(name: str) -> str:
    """Letters and digits only, so "St. Annes North" and "St Annes North" are the same."""
    return " ".join(re.findall(r"[a-z0-9]+", re.sub("['’]", "", name.lower())))


async def fetch_official_list(client: httpx.AsyncClient, source: BathingWaterList) -> list[Row]:
    """Waters on one list that have a position, with their latest annual grade."""
    rows: list[Row] = []
    for it in await fetch_bathing_waters(client, source.url, page_size=600):
        name, lat, lon = (it.get("name") or "").strip(), it.get("lat"), it.get("long")
        if not name or lat is None or lon is None or not is_valid_uk_latlon(float(lat), float(lon)):
            continue
        rows.append(
            {
                "id": it.get("eubwid") or f"{source.country.lower()}-{_key(name).replace(' ', '-')}",
                "kind": "bathing",
                "name": name,
                "lat": round(float(lat), 5),
                "lon": round(float(lon), 5),
                "classification": it.get("classification"),
                "classification_year": it.get("classification_year"),
                "country": source.country,
                "source": source.source,
            }
        )
    return rows


def write_packaged_list(source: BathingWaterList, rows: list[Row], now: datetime | None = None) -> None:
    """Replace the copy of a list kept in the package, one water to a line."""
    head = {
        "source": source.source,
        "url": source.url,
        "licence": "Open Government Licence v3.0",
        "credit": source.credit,
        "refresh": "Run `uv run csodata package-bathing-waters` once each year's grades are published.",
        "fetched_at": (now or datetime.now(UTC)).isoformat(timespec="seconds"),
    }
    fields = "".join(f" {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)},\n" for k, v in head.items())
    lines = ",\n".join(
        "  " + json.dumps(row, ensure_ascii=False) for row in sorted(rows, key=lambda r: str(r["id"]))
    )
    source.packaged.write_text(f'{{\n{fields} "rows": [\n{lines}\n ]\n}}\n', encoding="utf-8")


class OfficialWaters:
    """The waters on the lists held, found by any name that records use for them."""

    def __init__(self, rows: Iterable[Row], complete: bool = False) -> None:
        self.rows = list(rows)
        # Every list is held, so a name that is not found is on none of them.
        self.complete = complete
        self._by_name = {_key(r["name"]): r for r in self.rows if r.get("name")}
        for row in self.rows:
            for name in self.other_names(row):
                self._by_name.setdefault(_key(name), row)

    @classmethod
    def held(cls, cache_dir: Path) -> OfficialWaters:
        """Each list as last fetched, or as packaged if that is newer or none was fetched."""
        copies = [read_newest_copy(cache_dir / x.file, x.packaged).rows for x in BATHING_WATER_LISTS]
        return cls((row for rows in copies for row in rows), complete=all(copies))

    @staticmethod
    def other_names(row: Row) -> tuple[str, ...]:
        return OTHER_NAMES.get(str(row.get("id")), ())

    def find(self, name: str) -> Row | None:
        return self._by_name.get(_key(name))

    def is_unlisted(self, name: str) -> bool:
        """True only when every list is held and none has the name."""
        return self.complete and self.find(name) is None

    def split(self, recorded: object) -> list[str]:
        """The separate waters in a recorded field, by their names on the lists.

        Official names can hold a comma ("Marine Lake, Rhyl"), so the longest run of parts
        that makes a listed name is taken first. Text that matches nothing is split at ";" only.
        """
        parts = _SEPARATOR.split(str(recorded or "").strip())
        names: list[str] = []
        unmatched = ""

        def add(name: str) -> None:
            if name and name not in names:
                names.append(name)

        def add_unmatched() -> None:
            nonlocal unmatched
            for name in unmatched.split(";"):
                add(name.strip(" ,\r\n"))
            unmatched = ""

        i = 0
        while i < len(parts):  # text at even places, separators at odd ones
            for end in range(len(parts), i, -2):
                row = self.find("".join(parts[i:end]))
                if row is not None:
                    add_unmatched()
                    add(row["name"])
                    i = end + 1
                    break
            else:
                unmatched += "".join(parts[i : i + 2])
                i += 2
        add_unmatched()
        return names
