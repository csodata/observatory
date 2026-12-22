"""Find discharge times that a company feed changed after first reporting them.

Compares what each feed supplied from one poll to the next. Values this project
filled in itself are never compared. The rules were set against 159 polls of all
11 feeds (19 to 22 Dec 2026), where most changes of start time turned out to be
the next discharge, often published 20 to 60 minutes after it began:

* A later start is the next discharge, not a revision, unless both the old and
  new versions are finished and overlap.
* The first value supplied, and a value blanked by the feed, are not revisions.
* A feed that drops its latest discharge and shows an older one again has
  withdrawn it.
* A feed that goes back to the times it showed before has reversed the change.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from csodata.schema import ensure_utc
from csodata.storage import LakehouseStore

RULE_VERSION = 1
TOLERANCE_SECS = 60.0

START_CHANGED = "start_changed"
END_CHANGED = "end_changed"
BOTH_CHANGED = "both_changed"
WITHDRAWN = "withdrawn"

# How a change affects the discharge as reported.
SHORTER, LONGER, MOVED = "shorter", "longer", "moved"


@dataclass
class TimestampRevision:
    revision_id: str
    asset_uid: str
    company: str
    kind: str
    effect: str
    old_start_utc: datetime
    old_end_utc: datetime | None
    # For a withdrawal, the older discharge the feed went back to.
    new_start_utc: datetime
    new_end_utc: datetime | None
    # None when either version was still running or the discharge was withdrawn,
    # unless only the start moved.
    duration_change_mins: float | None
    previous_poll_utc: datetime
    observed_at_utc: datetime
    reversed_at_utc: datetime | None = None
    rule_version: int = RULE_VERSION


@dataclass
class RevisionScan:
    revisions: list[TimestampRevision]
    # Distinct discharges that began in the scanned period, by company.
    discharges: Counter[str]
    first_poll_utc: datetime | None
    last_poll_utc: datetime | None
    polls: int


def _same(a: datetime | None, b: datetime | None) -> bool:
    if a is None or b is None:
        return a is b
    return abs((a - b).total_seconds()) <= TOLERANCE_SECS


def classify_change(
    old_start: datetime,
    old_end: datetime | None,
    new_start: datetime,
    new_end: datetime | None,
    old_id: str | None = None,
    new_id: str | None = None,
) -> str | None:
    """Kind of revision between two consecutive reports, or None if it is not one."""
    different_id = bool(old_id and new_id and old_id != new_id)
    earlier = new_start < old_start
    if _same(old_start, new_start) and not different_id:
        # A first end time is the discharge finishing.
        return None if old_end is None or _same(old_end, new_end) else END_CHANGED
    if different_id:
        return WITHDRAWN if earlier else None
    if earlier:
        if new_end is not None and new_end <= old_start:
            return WITHDRAWN
        return START_CHANGED if old_end is None or _same(old_end, new_end) else BOTH_CHANGED
    # Later start: a revision only when two finished versions overlap.
    if old_end is None or new_end is None or new_start >= old_end:
        return None
    return START_CHANGED if _same(old_end, new_end) else BOTH_CHANGED


def _effect(
    kind: str,
    old: tuple[datetime, datetime | None],
    new: tuple[datetime, datetime | None],
) -> tuple[str, float | None]:
    if kind == WITHDRAWN:
        return WITHDRAWN, None
    (os, oe), (ns, ne) = old, new
    if oe is not None and ne is None:
        return LONGER, None  # Reported as finished, then as still running.
    change = (os - ns).total_seconds() / 60.0
    if oe is not None and ne is not None:
        change += (ne - oe).total_seconds() / 60.0
    if abs(change) * 60.0 <= TOLERANCE_SECS:
        return MOVED, round(change, 1)
    return (LONGER if change > 0 else SHORTER), round(change, 1)


def _iso(dt: datetime | None) -> str:
    return dt.astimezone(UTC).isoformat(timespec="seconds") if dt else ""


def _revision_id(asset_uid: str, kind: str, observed_at: datetime, *times: datetime | None) -> str:
    raw = "|".join([asset_uid, kind, _iso(observed_at), *(_iso(t) for t in times)])
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _changes(store: LakehouseStore) -> list[dict[str, Any]]:
    """Every poll at which a monitor's reported discharge differs from the previous report."""
    return store.query_df(
        """
        WITH reports AS (
            SELECT asset_uid, observed_at_utc AS t,
                   latest_event_start_utc AS s,
                   -- Some feeds keep the previous end while a new discharge runs.
                   CASE WHEN latest_event_end_utc >= latest_event_start_utc
                        THEN latest_event_end_utc END AS e,
                   json_extract_string(extra_json, '$.discharge_id') AS did
            FROM monitor_observations
            WHERE latest_event_start_utc IS NOT NULL
        ), paired AS (
            SELECT *, LAG(t) OVER w AS pt, LAG(s) OVER w AS ps,
                   LAG(e) OVER w AS pe, LAG(did) OVER w AS pdid
            FROM reports
            WINDOW w AS (PARTITION BY asset_uid ORDER BY t)
        )
        SELECT * FROM paired
        WHERE pt IS NOT NULL
          AND (ABS(EPOCH(s) - EPOCH(ps)) > ?
               OR (e IS NULL) <> (pe IS NULL)
               OR ABS(EPOCH(e) - EPOCH(pe)) > ?
               OR did IS DISTINCT FROM pdid)
        ORDER BY asset_uid, t
        """,
        [TOLERANCE_SECS, TOLERANCE_SECS],
    ).to_dicts()


def scan_revisions(store: LakehouseStore) -> RevisionScan:
    """Find revisions, and count discharges, across all polls in the store."""
    found: list[TimestampRevision] = []
    current_asset: str | None = None
    # Latest unreversed revision of the current monitor.
    pending: TimestampRevision | None = None

    for row in _changes(store):
        uid = row["asset_uid"]
        if uid != current_asset:
            current_asset, pending = uid, None
        observed, previous = ensure_utc(row["t"]), ensure_utc(row["pt"])
        old_s, new_s = ensure_utc(row["ps"]), ensure_utc(row["s"])
        old_e, new_e = ensure_utc(row["pe"]), ensure_utc(row["e"])
        assert observed and previous and old_s and new_s

        # A withdrawn discharge may have finished by the time it comes back.
        if (
            pending
            and _same(pending.old_start_utc, new_s)
            and (pending.kind == WITHDRAWN or _same(pending.old_end_utc, new_e))
        ):
            pending.reversed_at_utc = observed
            pending = None
            continue

        kind = classify_change(old_s, old_e, new_s, new_e, row["pdid"], row["did"])
        if kind is None:
            continue
        effect, change = _effect(kind, (old_s, old_e), (new_s, new_e))
        pending = TimestampRevision(
            revision_id=_revision_id(uid, kind, observed, old_s, old_e, new_s, new_e),
            asset_uid=uid,
            company=uid.split(":", 1)[0],
            kind=kind,
            effect=effect,
            old_start_utc=old_s,
            old_end_utc=old_e,
            new_start_utc=new_s,
            new_end_utc=new_e,
            duration_change_mins=change,
            previous_poll_utc=previous,
            observed_at_utc=observed,
        )
        found.append(pending)

    first, last, polls = store.conn.execute(
        "SELECT MIN(observed_at_utc), MAX(observed_at_utc), COUNT(DISTINCT observed_at_utc) "
        "FROM monitor_observations"
    ).fetchall()[0]
    discharges: Counter[str] = Counter()
    if first is not None:
        for company, n in store.conn.execute(
            """
            SELECT SPLIT_PART(asset_uid, ':', 1),
                   COUNT(DISTINCT (asset_uid, DATE_TRUNC('minute', latest_event_start_utc)))
            FROM monitor_observations
            WHERE latest_event_start_utc >= ?
            GROUP BY 1
            """,
            [first],
        ).fetchall():
            discharges[company] = int(n)
    return RevisionScan(found, discharges, ensure_utc(first), ensure_utc(last), int(polls or 0))


def merge_revisions(*sources: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Combine revision rows by ID, oldest first, across overlapping scans.

    A scan that starts between a change and its reversal reports the reversal
    as a change, so an exact undo of an earlier row is folded into that row.
    """
    by_id: dict[str, dict[str, Any]] = {}
    for source in sources:
        for row in source:
            kept = by_id.get(row["revision_id"])
            if kept is None:
                by_id[row["revision_id"]] = dict(row)
            elif kept.get("reversed_at_utc") is None:
                kept["reversed_at_utc"] = row.get("reversed_at_utc")

    out: list[dict[str, Any]] = []
    latest: dict[str, dict[str, Any]] = {}
    for row in sorted(by_id.values(), key=lambda r: (r["observed_at_utc"], r["revision_id"])):
        prev = latest.get(row["asset_uid"])
        if (
            prev is not None
            and prev.get("reversed_at_utc") in (None, row["observed_at_utc"])
            and _same(prev["old_start_utc"], row["new_start_utc"])
            and _same(prev["old_end_utc"], row["new_end_utc"])
            and _same(prev["new_start_utc"], row["old_start_utc"])
            and _same(prev["new_end_utc"], row["old_end_utc"])
        ):
            prev["reversed_at_utc"] = row["observed_at_utc"]
            continue
        latest[row["asset_uid"]] = row
        out.append(row)
    return out


def revision_rows(scan: RevisionScan) -> list[dict[str, Any]]:
    return [asdict(r) for r in scan.revisions]


_TS = pa.timestamp("us", tz="UTC")
_SCHEMA = pa.schema(
    [
        ("revision_id", pa.string()),
        ("asset_uid", pa.string()),
        ("company", pa.string()),
        ("kind", pa.string()),
        ("effect", pa.string()),
        ("old_start_utc", _TS),
        ("old_end_utc", _TS),
        ("new_start_utc", _TS),
        ("new_end_utc", _TS),
        ("duration_change_mins", pa.float64()),
        ("previous_poll_utc", _TS),
        ("observed_at_utc", _TS),
        ("reversed_at_utc", _TS),
        ("rule_version", pa.int64()),
    ]
)


@dataclass
class RevisionHistory:
    rows: list[dict[str, Any]]
    # First and last poll covered by the files.
    first_poll_utc: datetime | None = None
    last_poll_utc: datetime | None = None


def history_dir(store: LakehouseStore) -> Path:
    return store.root_dir / "revisions"


def read_history(directory: Path) -> RevisionHistory:
    """Read every monthly revision file in a directory."""
    rows: list[dict[str, Any]] = []
    firsts: list[datetime] = []
    lasts: list[datetime] = []
    for path in sorted(directory.glob("revisions-????-??.parquet")):
        table = pq.read_table(path)
        rows.extend(table.to_pylist())
        meta = table.schema.metadata or {}
        if b"first_poll_utc" in meta:
            firsts.append(datetime.fromisoformat(meta[b"first_poll_utc"].decode()))
            lasts.append(datetime.fromisoformat(meta[b"last_poll_utc"].decode()))
    return RevisionHistory(rows, min(firsts, default=None), max(lasts, default=None))


def combine(history: RevisionHistory, scan: RevisionScan) -> RevisionHistory:
    """Add a scan to the stored history."""
    firsts = [t for t in (history.first_poll_utc, scan.first_poll_utc) if t]
    lasts = [t for t in (history.last_poll_utc, scan.last_poll_utc) if t]
    return RevisionHistory(
        merge_revisions(history.rows, revision_rows(scan)),
        min(firsts, default=None),
        max(lasts, default=None),
    )


def write_history(directory: Path, history: RevisionHistory) -> list[Path]:
    """Write one file per month. Returns the files whose content changed."""
    if history.first_poll_utc is None or history.last_poll_utc is None:
        return []
    directory.mkdir(parents=True, exist_ok=True)
    by_month: dict[str, list[dict[str, Any]]] = {}
    for row in history.rows:
        by_month.setdefault(row["observed_at_utc"].astimezone(UTC).strftime("%Y-%m"), []).append(row)
    # The latest month always has a file, to record how far the polls reach.
    by_month.setdefault(history.last_poll_utc.astimezone(UTC).strftime("%Y-%m"), [])

    changed: list[Path] = []
    for month, rows in sorted(by_month.items()):
        path = directory / f"revisions-{month}.parquet"
        table = pa.Table.from_pylist(rows, schema=_SCHEMA).replace_schema_metadata(
            {
                "first_poll_utc": history.first_poll_utc.isoformat(),
                "last_poll_utc": history.last_poll_utc.isoformat(),
            }
        )
        if path.exists():
            before = pq.read_table(path)
            is_latest = month == max(by_month)
            if before.equals(table, check_metadata=is_latest):
                continue
        pq.write_table(table, path, compression="zstd")
        changed.append(path)
    return changed
