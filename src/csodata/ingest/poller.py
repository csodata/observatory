"""Concurrent async poller for all 11 UK water companies."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx

from csodata.ingest.adapters import ADAPTERS, AdapterResult
from csodata.schema import RawSnapshot
from csodata.storage import LakehouseStore, sha256_bytes


@dataclass
class PollOutcome:
    company: str
    status: str
    asset_count: int
    discharging_count: int
    offline_count: int
    snapshot_id: str
    error: str | None = None


async def _poll_one(
    client: httpx.AsyncClient,
    sem: asyncio.Semaphore,
    company: str,
    observed_at_utc: datetime,
) -> tuple[str, AdapterResult | Exception]:
    adapter = ADAPTERS[company]
    snapshot_id = f"{company}_{observed_at_utc.strftime('%Y%m%dT%H%M%SZ')}"
    async with sem:
        try:
            res = await adapter.fetch(client, snapshot_id, observed_at_utc)
            return company, res
        except Exception as exc:  # noqa: BLE001 - isolate single-company failures
            return company, exc


async def poll_companies(
    store: LakehouseStore,
    companies: list[str] | None = None,
    concurrency: int = 6,
) -> list[PollOutcome]:
    """Poll selected (or all 11) UK water companies concurrently and persist snapshots."""
    targets = companies or list(ADAPTERS.keys())
    unknown = [c for c in targets if c not in ADAPTERS]
    if unknown:
        raise ValueError(f"Unknown water company keys: {unknown}")

    observed_at_utc = datetime.now(UTC)
    sem = asyncio.Semaphore(concurrency)

    headers = {"User-Agent": "csodata-observatory/2.0 (+https://github.com/csodata)"}
    async with httpx.AsyncClient(timeout=45.0, headers=headers, follow_redirects=True) as client:
        tasks = [
            _poll_one(client, sem, company, observed_at_utc)
            for company in targets
        ]
        results = await asyncio.gather(*tasks)

    outcomes: list[PollOutcome] = []
    for company, result in results:
        snapshot_id = f"{company}_{observed_at_utc.strftime('%Y%m%dT%H%M%SZ')}"
        if isinstance(result, Exception):
            store.record_snapshot(
                RawSnapshot(
                    snapshot_id=snapshot_id,
                    source=company,
                    observed_at_utc=observed_at_utc,
                    payload_sha256="",
                    record_count=0,
                    status="error",
                    error_message=str(result),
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
                    error=str(result),
                )
            )
            continue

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
                status="ok",
            )
        )
        store.upsert_assets(result.assets)
        store.insert_observations(result.observations)

        discharging = sum(1 for o in result.observations if o.status_code == 1)
        offline = sum(1 for o in result.observations if o.status_code == -1)
        outcomes.append(
            PollOutcome(
                company=company,
                status="ok",
                asset_count=len(result.assets),
                discharging_count=discharging,
                offline_count=offline,
                snapshot_id=snapshot_id,
            )
        )

    return outcomes
