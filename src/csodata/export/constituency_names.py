"""Westminster constituency name and nation normalisation for web exports.

Asset records carry constituency names from two kinds of source:

* ONS 2024 boundary names for England, with a "Co Const" or "Boro Const"
  suffix (for example "Forest of Dean Co Const").
* Plain names for Wales and Scotland, and for some Welsh Water assets that
  sit in England. Some Welsh Water records still use pre-2024 boundary names
  (for example "Ogmore").

The nation is a property of the constituency, not of the water company: Welsh
Water serves parts of England. These helpers give one display name per
constituency, its nation, and whether the name belongs to the current (2024)
boundary set.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

_ENGLAND_SUFFIX_RE = re.compile(r"\s+(?:Co|Boro)\s+Const$", re.IGNORECASE)

# The 32 Welsh Westminster constituencies from the 2024 general election.
WALES_2024: frozenset[str] = frozenset(
    {
        "Aberafan Maesteg",
        "Alyn and Deeside",
        "Bangor Aberconwy",
        "Blaenau Gwent and Rhymney",
        "Brecon, Radnor and Cwm Tawe",
        "Bridgend",
        "Caerfyrddin",
        "Caerphilly",
        "Cardiff East",
        "Cardiff North",
        "Cardiff South and Penarth",
        "Cardiff West",
        "Ceredigion Preseli",
        "Clwyd East",
        "Clwyd North",
        "Dwyfor Meirionnydd",
        "Gower",
        "Llanelli",
        "Merthyr Tydfil and Aberdare",
        "Mid and South Pembrokeshire",
        "Monmouthshire",
        "Montgomeryshire and Glyndwr",
        "Montgomeryshire and Glyndŵr",
        "Neath and Swansea East",
        "Newport East",
        "Newport West and Islwyn",
        "Pontypridd",
        "Rhondda and Ogmore",
        "Swansea West",
        "Torfaen",
        "Vale of Glamorgan",
        "Wrexham",
        "Ynys Môn",
    }
)


def display_constituency_name(raw: str | None) -> str:
    """Strip ONS England suffixes ("Co Const", "Boro Const") and surrounding space."""
    if not raw:
        return ""
    return _ENGLAND_SUFFIX_RE.sub("", raw.strip())


def is_england_suffixed(raw: str | None) -> bool:
    return bool(raw) and bool(_ENGLAND_SUFFIX_RE.search(raw.strip()))


class ConstituencyResolver:
    """Resolve display name, nation and boundary set for raw constituency names.

    Build it with every (raw name, company) pair in the export, so that a plain
    name used by a Welsh Water record can be matched to the same English
    constituency that other records name with an ONS suffix.
    """

    def __init__(self, pairs: Iterable[tuple[str | None, str | None]]) -> None:
        self._england: set[str] = set()
        self._scotland: set[str] = set()
        for raw, company in pairs:
            if not raw:
                continue
            name = display_constituency_name(raw)
            if is_england_suffixed(raw):
                self._england.add(name.lower())
            elif company == "scottish_water":
                self._scotland.add(name.lower())
        self._wales = {n.lower() for n in WALES_2024}

    def resolve(self, raw: str | None) -> tuple[str, str, bool]:
        """Return (display name, nation, is_current_boundary) for a raw name."""
        name = display_constituency_name(raw)
        key = name.lower()
        # Scotland and Wales first: a few English records near the border carry
        # an ONS suffix on a Scottish seat (Berwickshire, Roxburgh and Selkirk).
        if key in self._scotland:
            return name, "Scotland", True
        if key in self._wales:
            return name, "Wales", True
        if key in self._england or is_england_suffixed(raw):
            return name, "England", True
        # A plain name that matches no current boundary. In this dataset these
        # are pre-2024 Welsh constituency names on Welsh Water records.
        return name, "Wales", False


# Senedd Cymru constituencies from May 2026. Each joins two 2024 Westminster
# constituencies. Derived from ONS lookups (National Statistics Postcode Lookup
# May 2026 for output area to Westminster 2024, and OA21_SENC26_WA_LU for output
# area to Senedd 2026), fetched 21 Dec 2026. The ONS 2026 boundary layers are
# published as map tiles only, so the join uses names rather than shapes.
SENEDD_2026_BY_WESTMINSTER_2024: dict[str, str] = {
        "Aberafan Maesteg": "Afan Ogwr Rhondda",
        "Alyn and Deeside": "Fflint Wrecsam",
        "Bangor Aberconwy": "Bangor Conwy Môn",
        "Blaenau Gwent and Rhymney": "Blaenau Gwent Caerffili Rhymni",
        "Brecon, Radnor and Cwm Tawe": "Brycheiniog Tawe Nedd",
        "Bridgend": "Pen-y-bont Bro Morgannwg",
        "Caerfyrddin": "Sir Gaerfyrddin",
        "Caerphilly": "Blaenau Gwent Caerffili Rhymni",
        "Cardiff East": "Caerdydd Ffynnon Taf",
        "Cardiff North": "Caerdydd Ffynnon Taf",
        "Cardiff South and Penarth": "Caerdydd Penarth",
        "Cardiff West": "Caerdydd Penarth",
        "Ceredigion Preseli": "Ceredigion Penfro",
        "Clwyd East": "Clwyd",
        "Clwyd North": "Clwyd",
        "Dwyfor Meirionnydd": "Gwynedd Maldwyn",
        "Gower": "Gŵyr Abertawe",
        "Llanelli": "Sir Gaerfyrddin",
        "Merthyr Tydfil and Aberdare": "Pontypridd Cynon Merthyr",
        "Mid and South Pembrokeshire": "Ceredigion Penfro",
        "Monmouthshire": "Sir Fynwy Torfaen",
        "Montgomeryshire and Glyndŵr": "Gwynedd Maldwyn",
        "Neath and Swansea East": "Brycheiniog Tawe Nedd",
        "Newport East": "Casnewydd Islwyn",
        "Newport West and Islwyn": "Casnewydd Islwyn",
        "Pontypridd": "Pontypridd Cynon Merthyr",
        "Rhondda and Ogmore": "Afan Ogwr Rhondda",
        "Swansea West": "Gŵyr Abertawe",
        "Torfaen": "Sir Fynwy Torfaen",
        "Vale of Glamorgan": "Pen-y-bont Bro Morgannwg",
        "Wrexham": "Fflint Wrecsam",
        "Ynys Môn": "Bangor Conwy Môn",
}


def _fold(name: str) -> str:
    """Lowercase and strip accents so "Glyndwr" matches "Glyndŵr"."""
    decomposed = unicodedata.normalize("NFKD", name)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower().strip()


_SENEDD_BY_FOLDED = {_fold(k): v for k, v in SENEDD_2026_BY_WESTMINSTER_2024.items()}


def senedd_2026_for(westminster_name: str | None) -> str | None:
    """Senedd 2026 constituency for a current Welsh Westminster constituency name."""
    if not westminster_name:
        return None
    return _SENEDD_BY_FOLDED.get(_fold(display_constituency_name(westminster_name)))
