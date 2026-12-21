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
