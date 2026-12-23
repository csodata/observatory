"""Stored copies of sources that change a few times a year, so each is asked about once a day."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

Rows = list[dict[str, Any]]


@dataclass(frozen=True)
class SourceCopy:
    """Rows held from a source, and how the latest request to it went."""

    rows: Rows
    fetched_at: datetime | None = None  # when these rows arrived
    asked_at: datetime | None = None  # the latest request, answered or not
    error: str | None = None  # why the latest request failed


def _time(stored: object) -> datetime | None:
    try:
        return datetime.fromisoformat(str(stored)).astimezone(UTC)
    except ValueError:
        return None


def _reason(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code}"
    return f"{type(exc).__name__}: {exc}".rstrip(": ")


def read_source_copy(path: Path) -> SourceCopy:
    """The copy at ``path``, or an empty one. A bare list is a copy with no dates."""
    try:
        stored = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return SourceCopy([])
    if not isinstance(stored, dict):
        stored = {"rows": stored}
    rows = stored.get("rows")
    return SourceCopy(
        rows if isinstance(rows, list) else [],
        fetched_at=_time(stored.get("fetched_at")),
        asked_at=_time(stored.get("asked_at")),
        error=stored.get("error"),
    )


def read_newest_copy(path: Path, packaged: Path) -> SourceCopy:
    """The copy at ``path``, with the rows of the ``packaged`` one if there are none or it is newer.

    A copy at ``path`` with rows but no date is kept, as its age is not known.
    """
    held, kept = read_source_copy(path), read_source_copy(packaged)
    older = held.fetched_at and kept.fetched_at and held.fetched_at < kept.fetched_at
    if kept.rows and (not held.rows or older):
        return replace(held, rows=kept.rows, fetched_at=kept.fetched_at)
    return held


def _write_source_copy(path: Path, copy: SourceCopy) -> None:
    payload = {
        "fetched_at": copy.fetched_at.isoformat() if copy.fetched_at else None,
        "asked_at": copy.asked_at.isoformat() if copy.asked_at else None,
        "error": copy.error,
        "rows": copy.rows,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmp.replace(path)


async def refresh_source_copy(
    path: Path,
    fetch: Callable[[], Awaitable[Rows]],
    max_age: timedelta = timedelta(0),
    now: datetime | None = None,
    packaged: Path | None = None,
) -> SourceCopy:
    """The copy at ``path``, asking the source first if the last request is ``max_age`` old.

    A failed request keeps the rows already held, and counts as a request: the source is
    not asked again until ``max_age`` has passed. With no rows held, the next call asks.
    Rows at ``packaged`` count as held.
    """
    now = now or datetime.now(UTC)
    held = read_newest_copy(path, packaged) if packaged else read_source_copy(path)
    if held.rows and held.asked_at is not None and now - held.asked_at < max_age:
        return held
    rows: Rows = []
    error = "the answer held no rows"
    try:
        rows = await fetch()
    except Exception as exc:  # noqa: BLE001 - whatever went wrong, the last copy still serves
        error = _reason(exc)
    if rows:
        held = SourceCopy(rows, fetched_at=now, asked_at=now)
    else:
        held = replace(held, asked_at=now, error=error)
    if held.rows:
        _write_source_copy(path, held)
    return held
