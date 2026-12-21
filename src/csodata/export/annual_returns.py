"""Match live monitors to their annual-return records, shared by every export.

The feed ID matches the annual-return ``unique_id`` for most companies. Welsh
Water's do not ("DCWW777" in the feed, "DCWW_777" in the returns, and they are
different monitors), so the permit number is the fallback. A permit is used only
when it names exactly one annual-return record: where several records share a
permit, any choice could give two monitors the same figures and double-count
them in place totals.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from typing import Any


class AnnualReturnIndex:
    """Annual-return rows grouped by ``unique_id``, with a permit fallback."""

    def __init__(self, rows: Iterable[Mapping[str, Any]]) -> None:
        self._by_uid: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
        uids_by_permit: dict[str, set[str]] = defaultdict(set)
        for r in rows:
            uid = r.get("unique_id")
            if not uid:
                continue
            self._by_uid[str(uid)].append(r)
            permit = r.get("permit_ref")
            if permit:
                uids_by_permit[str(permit).strip()].add(str(uid))
        self._uid_by_permit = {p: next(iter(u)) for p, u in uids_by_permit.items() if len(u) == 1}

    def unique_id_for(self, source_asset_id: str | None, permit: str | None) -> str | None:
        """The annual-return ``unique_id`` for a monitor, or None if not safely matched."""
        if source_asset_id and str(source_asset_id) in self._by_uid:
            return str(source_asset_id)
        if permit:
            return self._uid_by_permit.get(str(permit).strip())
        return None

    def rows_for(self, source_asset_id: str | None, permit: str | None) -> list[Mapping[str, Any]]:
        """All annual-return rows for a monitor, one per year, oldest first."""
        uid = self.unique_id_for(source_asset_id, permit)
        if not uid:
            return []
        by_year: dict[int, Mapping[str, Any]] = {}
        for r in self._by_uid[uid]:
            by_year.setdefault(int(r["annual_return_year"]), r)
        return [by_year[y] for y in sorted(by_year)]
