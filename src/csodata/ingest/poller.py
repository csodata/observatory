"""Concurrent async poller for all 11 UK water companies."""

from __future__ import annotations

import asyncio
import json
from collections import defaultdict
from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import httpx

from csodata.ingest.adapters import ADAPTERS, AdapterResult
from csodata.schema import RawSnapshot
from csodata.storage import LakehouseStore, sha256_bytes

# Seconds to wait before reading a feed again when monitors are missing from it. On 23 December
# 2026 a refill left Severn Trent's layer empty for about 6 seconds, and Yorkshire Water's part
# full for more than 8.
REREAD_WAITS_S = (10.0, 20.0)

# How long after its feed last listed it a monitor is still reported as missing.
KEEP_MISSING = timedelta(hours=48)


@dataclass
class PollOutcome:
    company: str
    status: str  # ok | incomplete | error
    asset_count: int
    discharging_count: int
    offline_count: int
    snapshot_id: str
    missing_count: int = 0
    note: str | None = None


def _last_listed(store: LakehouseStore, since: datetime) -> dict[str, dict[str, datetime]]:
    """When each company's feed last listed each of its monitors, from the polls in the store."""
    rows = store.conn.execute(
        """
        SELECT asset_uid, MAX(observed_at_utc)
        FROM monitor_observations
        WHERE observed_at_utc >= ?
        GROUP BY asset_uid
        """,
        [since],
    ).fetchall()
    by_company: dict[str, dict[str, datetime]] = defaultdict(dict)
    for uid, at in rows:
        by_company[uid.split(":", 1)[0]][uid] = at
    return by_company


def _monitors(result: AdapterResult) -> set[str]:
    return {a.asset_uid for a in result.assets}


def _count_missing(result: AdapterResult, known: Collection[str]) -> int:
    """Known monitors that a read lacks, or its shortfall on the feed's own count if larger.

    Rows are no guide. A company can list one monitor twice with none missing, and a feed read
    while it is part full has no repeats and agrees with its own count.
    """
    got = _monitors(result)
    return max(len(set(known) - got), (result.listed or 0) - len(got))


async def _poll_one(
    client: httpx.AsyncClient,
    sem: asyncio.Semaphore,
    company: str,
    observed_at_utc: datetime,
    expected: Collection[str],
) -> tuple[AdapterResult | Exception, int]:
    """Read one feed, and read it again while monitors are missing. Keeps the fullest read.

    `expected` holds the monitors in the company's previous poll. Returns the read, or why there
    is none, and the number of times the feed was read.
    """
    adapter = ADAPTERS[company]
    snapshot_id = f"{company}_{observed_at_utc.strftime('%Y%m%dT%H%M%SZ')}"
    best: AdapterResult | None = None
    reads = 0
    for wait in (0.0, *REREAD_WAITS_S):
        await asyncio.sleep(wait)
        try:
            async with sem:
                result = await adapter.fetch(client, snapshot_id, observed_at_utc)
        except Exception as exc:  # noqa: BLE001 - isolate single-company failures
            if best is None:
                return exc, reads
            break
        reads += 1
        if best is None or len(_monitors(result)) >= len(_monitors(best)):
            best = result
        if best.assets and not _count_missing(best, expected):
            break
    assert best is not None
    if not best.assets:
        return RuntimeError("the feed listed no monitors"), reads
    return best, reads


def _missing_note(missing: int, total: int, reads: int, last_listed: Collection[datetime]) -> str:
    """For example "548 of 2,177 monitors missing after 3 reads, last listed 23 Dec 10:02 UTC"."""
    note = f"{missing:,} of {total:,} monitors missing"
    if reads > 1:
        note += f" after {reads} reads"
    if last_listed:
        first, last = (
            t.astimezone(UTC).strftime("%d %b %H:%M") for t in (min(last_listed), max(last_listed))
        )
        note += f", last listed {last} UTC" if first == last else f", last listed {first} to {last} UTC"
    return note


async def poll_companies(
    store: LakehouseStore,
    companies: list[str] | None = None,
    concurrency: int = 6,
) -> list[PollOutcome]:
    """Poll selected (or all 11) UK water companies concurrently and persist snapshots.

    A company whose feed leaves out monitors that it listed in the last 48 hours, or fewer than it
    says it lists, is recorded as "incomplete". What arrived is kept.
    """
    targets = companies or list(ADAPTERS.keys())
    unknown = [c for c in targets if c not in ADAPTERS]
    if unknown:
        raise ValueError(f"Unknown water company keys: {unknown}")

    observed_at_utc = datetime.now(UTC)
    known = _last_listed(store, observed_at_utc - KEEP_MISSING)
    sem = asyncio.Semaphore(concurrency)

    def previous_poll(company: str) -> set[str]:
        """Monitors in the last poll. One missing for longer is not worth reading again for."""
        listed = known.get(company, {})
        latest = max(listed.values(), default=None)
        return {uid for uid, at in listed.items() if at == latest}

    headers = {"User-Agent": "csodata-observatory/2.0 (+https://github.com/csodata)"}
    async with httpx.AsyncClient(timeout=45.0, headers=headers, follow_redirects=True) as client:
        tasks = [
            _poll_one(client, sem, company, observed_at_utc, previous_poll(company))
            for company in targets
        ]
        results = await asyncio.gather(*tasks)

    outcomes: list[PollOutcome] = []
    for company, (result, reads) in zip(targets, results, strict=True):
        snapshot_id = f"{company}_{observed_at_utc.strftime('%Y%m%dT%H%M%SZ')}"
        last_listed = known.get(company, {})
        if isinstance(result, Exception):
            note = str(result) or type(result).__name__
            if last_listed:
                n = len(last_listed)
                note += f"; {_missing_note(n, n, reads, last_listed.values())}"
            store.record_snapshot(
                RawSnapshot(
                    snapshot_id=snapshot_id,
                    source=company,
                    observed_at_utc=observed_at_utc,
                    payload_sha256="",
                    record_count=0,
                    status="error",
                    error_message=note,
                )
            )
            outcomes.append(
                PollOutcome(
                    company=company,
                    status="error",
                    asset_count=0,
                    discharging_count=0,
                    offline_count=0,
                    snapshot_id=snapshot_id,
                    missing_count=len(last_listed),
                    note=note,
                )
            )
            continue

        # One record per monitor. A feed can list the same monitor twice.
        assets = {a.asset_uid: a for a in result.assets}
        observations = {o.asset_uid: o for o in result.observations}
        missing = _count_missing(result, last_listed)
        status, note = "ok", None
        if missing:
            status = "incomplete"
            absent = [at for uid, at in last_listed.items() if uid not in assets]
            note = _missing_note(missing, len(assets) + missing, reads, absent)

        raw_bytes = json.dumps(result.raw_rows, sort_keys=True, default=str).encode("utf-8")
        digest = sha256_bytes(raw_bytes)
        parquet_path = store.write_snapshot_parquet(
            source=company,
            snapshot_id=snapshot_id,
            observed_at_utc=observed_at_utc,
            rows=result.raw_rows,
        )
        store.record_snapshot(
            RawSnapshot(
                snapshot_id=snapshot_id,
                source=company,
                observed_at_utc=observed_at_utc,
                payload_sha256=digest,
                record_count=len(result.raw_rows),
                parquet_uri=str(parquet_path),
                status=status,
                error_message=note,
            )
        )
        store.upsert_assets(list(assets.values()))
        store.insert_observations(list(observations.values()))

        outcomes.append(
            PollOutcome(
                company=company,
                status=status,
                asset_count=len(assets),
                discharging_count=sum(1 for o in observations.values() if o.status_code == 1),
                offline_count=sum(1 for o in observations.values() if o.status_code == -1),
                snapshot_id=snapshot_id,
                missing_count=missing,
                note=note,
            )
        )

    return outcomes
