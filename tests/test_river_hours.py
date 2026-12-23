"""The small file behind the time-and-distance chart on river pages."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from csodata.export.river_hours import DIGITS, FIRST_LOAD, LOAD_RATIO, build_river_hours
from csodata.schema import SpillEvent
from csodata.storage import LakehouseStore

START = datetime(2026, 12, 16, 13, tzinfo=UTC)
HOURS = 6


def reach(fid: int, lid: str, nxt: str | None, name: str, dk: float, form: str = "inlandRiver") -> dict[str, Any]:
    return {"id": fid, "properties": {"lid": lid, "nxt": nxt, "n": name, "dk": dk, "f": form}}


# The Test runs 20 km to the sea, tidal for its last 4 km. The Dun joins it at 10 km, and an
# unnamed stream at 16 km. Another River Test, in a different place, carries far more.
NETWORK = {
    "features": [
        reach(1, "t1", None, "River Test", 4.0, "tidalRiver"),
        reach(2, "t2", "t1", "River Test", 10.0),
        reach(3, "t3", "t2", "River Test", 16.0),
        reach(4, "t4", "t3", "River Test", 20.0),
        reach(5, "d1", "t2", "River Dun", 14.0),
        reach(6, "s1", "t3", "Unnamed watercourse", 17.0),
        reach(7, "x1", None, "River Test", 30.0),
        reach(8, "b1", None, "Short Brook", 3.0),
    ]
}


def frames(loads: dict[int, dict[int, float]]) -> list[list[list[float]]]:
    """``loads[hour][reach id]`` in the timeline's shape: [id, E. coli, persistent, count]."""
    return [[[fid, 9.0, v, 1] for fid, v in loads.get(h, {}).items()] for h in range(HOURS)]


TIMELINE = {
    "timestamps": [(START + timedelta(hours=h)).isoformat() for h in range(HOURS)],
    # A pulse enters at the top of the Test and moves one reach an hour. The Dun adds to it.
    "reach_frames": frames({1: {4: 1.0, 7: 9.0}, 2: {3: 1.0, 5: 0.5, 6: 0.4}, 3: {2: 1.4}, 4: {1: 0.02}}),
}

RIVERS = [
    {"slug": "river-test", "name": "River Test"},
    {"slug": "short-brook", "name": "Short Brook"},
    {"slug": "river-dun", "name": "River Dun", "separate_rivers": 2},
    {"slug": "river-none", "name": "River None"},
]
MONITORS = [
    {"u": "wessex_water:A", "rn": "River Test", "lk": "t4"},
    {"u": "wessex_water:B", "rn": "River Test", "lk": "t2"},
    {"u": "wessex_water:C", "rn": "River Test", "lk": "t3"},
    {"u": "wessex_water:D", "rn": "Short Brook", "lk": "b1"},
]


def spill(uid: str, start_h: float, end_h: float | None, source: str = "live") -> SpillEvent:
    start = START + timedelta(hours=start_h)
    end = None if end_h is None else START + timedelta(hours=end_h)
    return SpillEvent(
        event_uid=f"{source}:{uid}:{start_h}",
        asset_uid=uid,
        start_utc=start,
        end_utc=end,
        duration_mins=None if end is None else (end - start).total_seconds() / 60,
        is_ongoing=end is None,
    )


@pytest.fixture
def built(tmp_path: Path) -> dict[str, Any]:
    with LakehouseStore(tmp_path) as store:
        store.upsert_spill_events(
            [
                spill("wessex_water:A", -3.0, 0.5),  # began before the window
                spill("wessex_water:A", 1.0, 1.25),
                spill("wessex_water:A", 1.0, 1.25, "company_history"),  # the same one again
                spill("wessex_water:B", 4.0, None),  # still running
                spill("wessex_water:C", -9.0, -2.0),  # over before the window
            ]
        )
        return build_river_hours(store, RIVERS, MONITORS, NETWORK, TIMELINE)


def value(built: dict[str, Any], char: str) -> float:
    return 0.0 if char == " " else built["first"] * built["ratio"] ** built["digits"].index(char)


def test_only_rivers_worth_drawing_are_included(built: dict[str, Any]) -> None:
    # Short Brook is 3 km long, the Dun's page merges two rivers, and River None has no reaches.
    assert list(built["rivers"]) == ["river-test"]
    assert built["start_utc"] == START.isoformat()
    assert built["hours"] == HOURS


def test_load_moves_down_the_river_an_hour_at_a_time(built: dict[str, Any]) -> None:
    river = built["rivers"]["river-test"]
    assert river["km"] == [0.0, 20.0]
    assert river["tidal"] == 4.0
    rows = river["load"]
    assert len(rows) == 40  # one for each half kilometre
    grid = [[value(built, c) for c in row.ljust(HOURS)] for row in rows]

    def at(km: float) -> list[float]:
        return grid[int(km / 20.0 * len(rows))]

    # Each stretch peaks an hour after the one above it.
    assert [at(km).index(max(at(km))) for km in (18.0, 13.0, 7.0)] == [1, 2, 3]
    assert max(at(7.0)) == pytest.approx(1.4, rel=0.07)
    # The tidal reach got 0.02, which the live map leaves unshaded.
    assert max(at(2.0)) == 0.0
    # The other River Test carried 9.0. None of it belongs here.
    assert max(max(r) for r in grid) < 1.6


def test_spills_keep_their_real_times(built: dict[str, Any]) -> None:
    assert built["rivers"]["river-test"]["spills"] == [
        ["wessex_water:A", [[-3.0, 0.5], [1.0, 1.25]]],
        ["wessex_water:B", [[4.0, None]]],
    ]


def test_joining_rivers_are_named_where_they_meet_it(built: dict[str, Any]) -> None:
    assert built["rivers"]["river-test"]["joins"] == [[10.0, "River Dun"]]


def test_load_scale_covers_the_range_in_small_steps() -> None:
    assert FIRST_LOAD * LOAD_RATIO ** (len(DIGITS) - 1) > 50
    assert LOAD_RATIO < 1.15


def test_river_with_nothing_in_the_window_says_so(tmp_path: Path) -> None:
    quiet = {**TIMELINE, "reach_frames": [[] for _ in range(HOURS)]}
    with LakehouseStore(tmp_path) as store:
        river = build_river_hours(store, RIVERS, MONITORS, NETWORK, quiet)["rivers"]["river-test"]
    assert (river["load"], river["spills"], river["joins"]) == ([], [], [])
