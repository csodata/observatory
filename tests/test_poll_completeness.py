"""A poll must notice when a feed lists some monitors twice and leaves others out.

The mocked layers do what two companies' layers did on 23 December 2026: they are emptied and
refilled at each update, so that successive requests can find different contents.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from collections.abc import Iterable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from typer.testing import CliRunner

from csodata import cli
from csodata.export.web_bundle import export_web_bundles
from csodata.ingest import adapters, poller
from csodata.ingest.adapters import ADAPTERS
from csodata.ingest.poller import PollOutcome, poll_companies
from csodata.schema import Asset, MonitorObservation, RawSnapshot, StatusCode
from csodata.storage import LakehouseStore
from csodata.sync import pull_monitor_list, sync_to_gh_release

COMPANY = "yorkshire_water"
IDS = [f"YWS{i:05d}" for i in range(1, 26)]


def rows(ids: Iterable[str], first_objectid: int = 1) -> list[dict[str, Any]]:
    """Rows as a refill adds them: OBJECTIDs run on in the order given."""
    return [
        {"OBJECTID": n, "Id": i, "Status": 0, "Latitude": 53.9, "Longitude": -1.5}
        for n, i in enumerate(ids, start=first_objectid)
    ]


FULL = rows(IDS)


class Layer:
    """An ArcGIS layer that returns up to ten rows a page.

    Each read is given as the contents that its successive requests find. The last one stays, and
    so does the last read. None is a request that the server refuses.
    """

    def __init__(self, *reads: list[list[dict[str, Any]] | None]) -> None:
        self.reads = reads
        self.queries: list[dict[str, str]] = []

    @property
    def read_count(self) -> int:
        return len({q["_ts"] for q in self.queries})

    def __call__(self, request: httpx.Request) -> httpx.Response:
        q = dict(request.url.params)
        self.queries.append(q)
        read = self.reads[min(self.read_count, len(self.reads)) - 1]
        nth = sum(x["_ts"] == q["_ts"] for x in self.queries) - 1
        found = read[min(nth, len(read) - 1)]
        if found is None:
            return httpx.Response(200, json={"error": {"code": 400, "message": "refused"}})
        if q.get("returnCountOnly") == "true":
            return httpx.Response(200, json={"count": len({r["Id"] for r in found})})
        order = q.get("orderByFields", "OBJECTID").split(",")
        found = sorted(found, key=lambda r: [r[f] for f in order])
        start = int(q["resultOffset"])
        body: dict[str, Any] = {"features": [{"attributes": r} for r in found[start : start + 10]]}
        if start + 10 < len(found):
            body["exceededTransferLimit"] = True
        return httpx.Response(200, json=body)


@pytest.fixture(autouse=True)
def waits(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Skip the waits between reads, and record them."""
    recorded: list[float] = []

    async def no_wait(seconds: float) -> None:
        if seconds:
            recorded.append(seconds)

    monkeypatch.setattr(adapters.asyncio, "sleep", no_wait)
    return recorded


@pytest.fixture
def store(tmp_path: Path) -> Iterator[LakehouseStore]:
    with LakehouseStore(tmp_path / "lake") as s:
        yield s


async def poll(store: LakehouseStore, layer: Layer) -> PollOutcome:
    with respx.mock:
        respx.get(url__startswith=ADAPTERS[COMPANY].query_url).mock(side_effect=layer)
        [outcome] = await poll_companies(store, [COMPANY])
    return outcome


def add_poll(
    store: LakehouseStore,
    at: datetime,
    ids: Iterable[str],
    company: str = COMPANY,
    status: StatusCode = StatusCode.NOT_DISCHARGING,
    **fields: Any,
) -> None:
    """Store an earlier poll."""
    store.insert_observations(
        [
            MonitorObservation(
                asset_uid=f"{company}:{i}",
                observed_at_utc=at,
                status_code=status,
                snapshot_id=f"{company}_{at:%Y%m%dT%H%M%SZ}",
                **fields,
            )
            for i in ids
        ]
    )


def stored_ids(store: LakehouseStore) -> set[str]:
    return {r[0] for r in store.conn.execute("SELECT source_asset_id FROM assets").fetchall()}


def snapshot(store: LakehouseStore) -> tuple[str, str | None, int]:
    [row] = store.conn.execute(
        "SELECT status, error_message, record_count FROM raw_snapshots"
    ).fetchall()
    return row


# ─── Reading the feed ───────────────────────────────────────────────────────


async def test_refill_between_pages_loses_no_monitor(store: LakehouseStore) -> None:
    """Page 1 is from before a refill, the rest from after it. In OBJECTID order, ten would go."""
    refilled = rows(reversed(IDS), first_objectid=1001)
    layer = Layer([FULL, refilled])

    outcome = await poll(store, layer)

    assert (outcome.status, outcome.asset_count, outcome.missing_count) == ("ok", 25, 0)
    assert stored_ids(store) == set(IDS)
    pages = [q for q in layer.queries if "resultOffset" in q]
    assert [q["resultOffset"] for q in pages] == ["0", "10", "20"]
    assert {q["orderByFields"] for q in pages} == {"Id,OBJECTID"}
    assert {q["resultType"] for q in pages} == {"standard"}
    assert layer.read_count == 1


async def test_overlapping_pages_are_read_again(store: LakehouseStore, waits: list[float]) -> None:
    """Page 1 starts at the sixth monitor, so five come twice and the first five not at all."""
    overlap = [rows(IDS[5:]), FULL]
    layer = Layer(overlap, [FULL])

    outcome = await poll(store, layer)

    assert (outcome.status, outcome.asset_count, outcome.note) == ("ok", 25, None)
    assert stored_ids(store) == set(IDS)
    assert layer.read_count == 2, "the second read needs a new cache key"
    assert waits == [poller.REREAD_WAITS_S[0]]


async def test_lasting_overlap_is_reported_and_kept(store: LakehouseStore) -> None:
    layer = Layer([rows(IDS[5:]), FULL])

    outcome = await poll(store, layer)

    assert (outcome.status, outcome.asset_count, outcome.missing_count) == ("incomplete", 20, 5)
    assert outcome.note == "5 of 25 monitors missing after 3 reads"
    assert snapshot(store) == ("incomplete", outcome.note, 25), "the 25 rows hid the loss before"
    assert stored_ids(store) == set(IDS[5:])


async def test_monitor_listed_twice_by_its_company_is_not_a_loss(store: LakehouseStore) -> None:
    """Anglian Water lists AWS00528 under two OBJECTIDs. Nothing is missing."""
    layer = Layer([rows([*IDS, IDS[3]])])

    outcome = await poll(store, layer)

    assert (outcome.status, outcome.asset_count, outcome.missing_count) == ("ok", 25, 0)
    assert layer.read_count == 1


async def test_part_full_feed_is_read_again(store: LakehouseStore) -> None:
    """Half a feed has no repeats and agrees with its own count. Only the last poll shows the gap."""
    add_poll(store, datetime.now(UTC) - timedelta(minutes=15), IDS)
    layer = Layer([rows(IDS[:10])], [FULL])

    outcome = await poll(store, layer)

    assert (outcome.status, outcome.asset_count) == ("ok", 25)
    assert layer.read_count == 2


async def test_feed_that_stays_part_full_is_reported(store: LakehouseStore) -> None:
    earlier = datetime.now(UTC) - timedelta(minutes=15)
    add_poll(store, earlier, IDS)

    outcome = await poll(store, Layer([rows(IDS[:10])]))

    assert (outcome.status, outcome.asset_count, outcome.missing_count) == ("incomplete", 10, 15)
    assert outcome.note == (
        f"15 of 25 monitors missing after 3 reads, last listed {earlier:%d %b %H:%M} UTC"
    )


async def test_fullest_read_is_kept(store: LakehouseStore) -> None:
    """The second read finds fewer monitors and the third is refused."""
    layer = Layer([rows(IDS[5:]), FULL], [rows(IDS[:4])], [None])

    outcome = await poll(store, layer)

    assert (outcome.status, outcome.asset_count, outcome.missing_count) == ("incomplete", 20, 5)
    assert stored_ids(store) == set(IDS[5:])
    assert layer.read_count == 3


async def test_empty_feed_is_an_error(store: LakehouseStore) -> None:
    add_poll(store, datetime.now(UTC) - timedelta(minutes=15), IDS)

    outcome = await poll(store, Layer([[]]))

    assert (outcome.status, outcome.missing_count) == ("error", 25)
    assert outcome.note is not None
    assert outcome.note.startswith("the feed listed no monitors; 25 of 25 monitors missing")
    assert snapshot(store)[0] == "error"


async def test_monitor_gone_for_longer_is_reported_without_reading_again(
    store: LakehouseStore,
) -> None:
    """Once a poll has confirmed that a monitor has gone, later polls need not wait for it."""
    now = datetime.now(UTC)
    add_poll(store, now - timedelta(days=3), ["YWS_OLD"])
    add_poll(store, now - timedelta(hours=20), ["YWS_GONE", *IDS])
    add_poll(store, now - timedelta(minutes=15), IDS)
    layer = Layer([FULL])

    outcome = await poll(store, layer)

    assert (outcome.status, outcome.missing_count) == ("incomplete", 1)
    assert outcome.note is not None and outcome.note.startswith("1 of 26 monitors missing, last")
    assert layer.read_count == 1


async def test_feed_without_a_count_is_checked_against_the_last_poll(
    store: LakehouseStore,
) -> None:
    earlier = datetime.now(UTC) - timedelta(minutes=15)
    add_poll(store, earlier, ["CSO1", "CSO2"], company="scottish_water")
    with respx.mock:
        respx.get(ADAPTERS["scottish_water"].URL).respond(json={"results": [{"ASSET_ID": "CSO1"}]})
        [outcome] = await poll_companies(store, ["scottish_water"])

    assert (outcome.status, outcome.asset_count, outcome.missing_count) == ("incomplete", 1, 1)


# ─── Telling the reader of the log ──────────────────────────────────────────


@pytest.mark.parametrize("on_github", [True, False])
def test_poll_command_reports_missing_monitors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, on_github: bool
) -> None:
    note = "548 of 2,177 monitors missing after 3 reads, last listed 23 Dec 10:02 UTC"

    async def fake_poll(*_: Any) -> list[PollOutcome]:
        return [
            PollOutcome("yorkshire_water", "incomplete", 1629, 1, 47, "s1", 548, note),
            PollOutcome("northumbrian_water", "ok", 1578, 2, 72, "s2"),
        ]

    monkeypatch.setattr(cli, "poll_companies", fake_poll)
    monkeypatch.setenv("GITHUB_ACTIONS", "true" if on_github else "")
    monkeypatch.setenv("COLUMNS", "80")
    out = CliRunner().invoke(cli.app, ["poll", "--data-dir", str(tmp_path)]).output

    [table_row] = [line for line in out.splitlines() if "│ yorkshire_water" in line]
    assert table_row.split("│")[2:6] == [" incomplete ", "     1629 ", "     548 ", "           1 "]
    if on_github:
        assert f"::warning title=yorkshire_water poll incomplete::{note}" in out.splitlines()
    else:
        assert "yorkshire_water poll incomplete: 548 of 2,177" in " ".join(out.split())
        assert "::warning" not in out
    assert "northumbrian_water poll" not in out


# ─── Starting from an empty database ────────────────────────────────────────


@pytest.fixture
def releases(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Stand in for the gh command: each release is a folder."""
    root = tmp_path / "releases"
    root.mkdir()

    def gh(cmd: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
        action, tag, *rest = cmd[2:]
        folder = root / tag
        ok = folder.exists()
        if action == "create":
            folder.mkdir()
            ok = True
        elif action == "upload":
            for f in rest[: rest.index("--clobber")]:
                shutil.copy(f, folder)
        elif action == "download":
            wanted = folder / rest[rest.index("-p") + 1]
            ok = wanted.exists()
            if ok:
                shutil.copy(wanted, rest[rest.index("-O") + 1])
        elif action == "view" and ok and "--json" in rest:
            names = "\n".join(f.name for f in folder.iterdir())
            return subprocess.CompletedProcess(cmd, 0, names, "")
        return subprocess.CompletedProcess(cmd, 0 if ok else 1, "", "")

    monkeypatch.setattr("csodata.sync.subprocess.run", gh)
    return root


async def test_scheduled_polls_pass_the_monitor_list_on(tmp_path: Path, releases: Path) -> None:
    """Each scheduled job starts empty, so the list in the release is all it knows."""
    first_ids = ["YWS_GONE", *IDS]
    with LakehouseStore(tmp_path / "job1") as job:
        add_poll(job, datetime.now(UTC) - timedelta(days=3), ["YWS_OLD"])
        job.upsert_assets(
            [Asset(asset_uid=f"{COMPANY}:YWS_OLD", company=COMPANY, source_asset_id="YWS_OLD")]
        )
        assert (await poll(job, Layer([rows(first_ids)]))).asset_count == 26
        sync_to_gh_release(job)

    with LakehouseStore(tmp_path / "job2") as job:
        assert pull_monitor_list(job) == 26, "a monitor last listed 3 days ago is not kept"
        assert stored_ids(job) == set(first_ids)
        outcome = await poll(job, Layer([FULL]))
        assert (outcome.status, outcome.missing_count) == ("incomplete", 1)
        sync_to_gh_release(job)

    # The site is built from the same list. It still has the missing monitor's name and place.
    with LakehouseStore(tmp_path / "build") as build:
        assert pull_monitor_list(build) == 26
        gone = build.conn.execute(
            "SELECT lat, in_latest_poll FROM assets JOIN latest_status USING (asset_uid) "
            "WHERE source_asset_id = 'YWS_GONE'"
        ).fetchall()
        assert gone == [(53.9, False)]


def test_no_usable_monitor_list(tmp_path: Path, releases: Path) -> None:
    """Lists stored before 23 December 2026 have no observations, so they say nothing of when."""
    with LakehouseStore(tmp_path / "job") as job:
        assert pull_monitor_list(job) == 0
        folder = releases / f"snapshots-{datetime.now(UTC):%Y-%m}"
        folder.mkdir()
        job.query_df("SELECT 'yorkshire_water:YWS00001' AS asset_uid").write_parquet(
            folder / "assets-latest.parquet"
        )
        assert pull_monitor_list(job) == 0


# ─── What the site shows ────────────────────────────────────────────────────

LATEST = datetime(2026, 12, 23, 10, 17, tzinfo=UTC)
BEFORE = LATEST - timedelta(minutes=15)


def add_assets(store: LakehouseStore, ids: Iterable[str], company: str = COMPANY) -> None:
    store.upsert_assets(
        [
            Asset(
                asset_uid=f"{company}:{i}",
                company=company,
                source_asset_id=i,
                lat=53.9,
                lon=-1.5,
                constituency="York Outer",
                bathing_water_name="Test Beach",
            )
            for i in ids
        ]
    )


def test_missing_monitor_never_looks_like_one_not_discharging(
    store: LakehouseStore, tmp_path: Path
) -> None:
    last_known = {
        "RUNNING": ("discharging", StatusCode.DISCHARGING, {}),
        "STOPPED": (
            "recent_48h",
            StatusCode.NOT_DISCHARGING,
            {"latest_event_end_utc": BEFORE - timedelta(hours=3)},
        ),
        "QUIET": (
            "not_discharging",
            StatusCode.NOT_DISCHARGING,
            {"status_start_utc": BEFORE - timedelta(days=9)},
        ),
        "OFF": ("offline", StatusCode.OFFLINE, {}),
    }
    add_assets(store, [*last_known, "PRESENT"])
    for monitor, (_, status, fields) in last_known.items():
        add_poll(store, BEFORE, [monitor], status=status, **fields)
    add_poll(store, BEFORE, ["PRESENT"])
    add_poll(store, LATEST, ["PRESENT"])

    export_web_bundles(store, out_dir=tmp_path / "web")

    def load(name: str) -> Any:
        return json.loads((tmp_path / "web" / name).read_text(encoding="utf-8"))

    shown = {f["properties"]["id"]: f["properties"] for f in load("uk_outfalls.geojson")["features"]}
    for monitor, (state, _, _) in last_known.items():
        props = shown[monitor]
        assert (props["s"], props["sc"]) == ("offline", -1), monitor
        assert (props["lo"], props["los"]) == (BEFORE.isoformat(), state), monitor
        assert "ss" not in props, "when its present status began is unknown"
    assert shown["PRESENT"]["s"] == "not_discharging"
    assert "lo" not in shown["PRESENT"]

    stats = load("summary_stats.json")
    [company] = stats["companies"]
    assert (company["total"], company["offline"], company["not_in_latest_poll"]) == (5, 4, 4)
    assert (company["not_discharging"], stats["total_not_in_latest_poll"]) == (1, 4)
    assert company["last_observed_utc"] == LATEST.isoformat()

    [place] = load("entity_index.json")["entities"]["constituency"]
    assert (place["assets"], place["offline"]) == (5, 4)
    assert (place["discharging"], place["recent_48h"]) == (0, 0)
    [beach] = load("protected_waters.geojson")["features"]
    assert (beach["properties"]["outfalls"], beach["properties"]["offline"]) == (5, 4)

    observation = load("data_checks.json")["observation"]
    assert observation["monitors_missing_by_company"] == {COMPANY: 4}


def test_company_whose_feed_fails_has_no_current_status(store: LakehouseStore) -> None:
    add_assets(store, ["A"])
    add_assets(store, ["B"], company="wessex_water")
    for company, monitor in ((COMPANY, "A"), ("wessex_water", "B")):
        add_poll(store, BEFORE, [monitor], company=company)
    store.record_snapshot(
        RawSnapshot(
            snapshot_id="failed",
            source=COMPANY,
            observed_at_utc=LATEST,
            payload_sha256="",
            record_count=0,
            status="error",
        )
    )
    latest = "SELECT asset_uid, in_latest_poll, status_code, last_status_code FROM latest_status ORDER BY 1"
    # Wessex Water was not polled again, so its earlier poll is still its latest.
    wessex = ("wessex_water:B", True, 0, 0)
    assert store.conn.execute(latest).fetchall() == [wessex, (f"{COMPANY}:A", False, -1, 0)]

    add_poll(store, LATEST + timedelta(minutes=15), ["A"])
    assert store.conn.execute(latest).fetchall() == [wessex, (f"{COMPANY}:A", True, 0, 0)]
