"""Match live monitors to their annual-return records, shared by every export.

The feed ID matches the annual-return ``unique_id`` for most companies. Welsh
Water's do not ("DCWW777" in the feed, "DCWW_777_AB0012301" in the returns, and
they are different monitors), so the permit number is the fallback. A permit is
used only when no year lists it on more than one record: where several records
share a permit, any choice could give two monitors the same figures and
double-count them in place totals.

The test is by year because a key can change between years. The 2021 and 2022
returns have no overflow ID, so each of their records has a key of its own.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from typing import Any


def _permit_key(permit: Any) -> str | None:
    """The permit as a lookup key, or None for "TBC", "Unlicensed" and other placeholders."""
    text = str(permit or "").strip()
    return text if any(ch.isdigit() for ch in text) else None


class AnnualReturnIndex:
    """Annual-return rows grouped by ``unique_id``, with a permit fallback."""

    def __init__(self, rows: Iterable[Mapping[str, Any]]) -> None:
        self._by_uid: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
        by_permit: dict[str, dict[int, list[Mapping[str, Any]]]] = defaultdict(
            lambda: defaultdict(list)
        )
        for r in rows:
            uid = r.get("unique_id")
            if not uid:
                continue
            self._by_uid[str(uid)].append(r)
            permit = _permit_key(r.get("permit_ref"))
            if permit:
                by_permit[permit][int(r["annual_return_year"])].append(r)
        self._by_permit: dict[str, list[Mapping[str, Any]]] = {}
        self.shared_permits: set[str] = set()
        for permit, years in by_permit.items():
            if all(len(recs) == 1 for recs in years.values()):
                self._by_permit[permit] = [years[y][0] for y in sorted(years)]
            else:
                self.shared_permits.add(permit)

    def is_shared(self, permit: str | None) -> bool:
        """Whether some year lists this permit on more than one record."""
        return _permit_key(permit) in self.shared_permits

    def unique_id_for(self, source_asset_id: str | None, permit: str | None) -> str | None:
        """The latest annual-return ``unique_id`` for a monitor, or None if not safely matched."""
        if source_asset_id and str(source_asset_id) in self._by_uid:
            return str(source_asset_id)
        rows = self._by_permit.get(_permit_key(permit) or "")
        return str(rows[-1]["unique_id"]) if rows else None

    def rows_for(self, source_asset_id: str | None, permit: str | None) -> list[Mapping[str, Any]]:
        """All annual-return rows for a monitor, one per year, oldest first."""
        if source_asset_id and str(source_asset_id) in self._by_uid:
            by_year: dict[int, Mapping[str, Any]] = {}
            for r in self._by_uid[str(source_asset_id)]:
                by_year.setdefault(int(r["annual_return_year"]), r)
            return [by_year[y] for y in sorted(by_year)]
        return list(self._by_permit.get(_permit_key(permit) or "", []))
