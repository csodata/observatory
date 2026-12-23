"""Tests for matching recorded bathing water names to the official lists."""

from __future__ import annotations

import pytest

from csodata.ingest.bathing_waters import OTHER_NAMES, OfficialWaters

LISTED = {
    "ukl1301-40500": "Kinmel Bay (Sandy Cove)",
    "ukl1302-40550": "Marine Lake, Rhyl",
    "ukl1302-40600": "Rhyl Central",
    "ukl1302-40650": "Rhyl East",
    "ukl1403-37900": "Amroth Central",
    "ukl1403-37940": "Wiseman's Bridge",
    "ukl1403-38150": "Castle Beach, Tenby",
    "ukl1403-38200": "Tenby South",
    "ukd1203-45650": "Windermere, Millerground Landing",
    "ukd1203-45675": "Windermere, Rayrigg Meadow",
    "ukk4305-24680": "Warfleet Creek, Dart Estuary",
    "ukk4305-24700": "Dartmouth Castle Cove",
    "ukj4208-13350": "Sandgate Granville Parade",
    "ukj4208-13400": "Seabrook",
    "ukj4208-13500": "Hythe",
    "ukd4303-41800": "St Annes",
    "ukd4303-41900": "St Annes North",
    "ukd4305-43260": "Morecambe South",
    "ukd4305-43550": "Morecambe North",
}
WATERS = OfficialWaters([{"id": i, "name": n} for i, n in LISTED.items()], complete=True)


@pytest.mark.parametrize(
    ("recorded", "names"),
    [
        ("Castle Beach Tenby, Tenby South", ["Castle Beach, Tenby", "Tenby South"]),
        ("Kinmel Bay (Sandy Cove), Marine Lake, Rhyl", ["Kinmel Bay (Sandy Cove)", "Marine Lake, Rhyl"]),
        ("Marine Lake, Rhyl East, Rhyl", ["Marine Lake, Rhyl", "Rhyl East", "Rhyl Central"]),
        ("Amroth Central, Amroth, Wiseman's Bridge", ["Amroth Central", "Wiseman's Bridge"]),
        # The 2025 return cut lake names in two, by writing ";" for each ",".
        (
            "Windermere; Rayrigg Meadow; Windermere; Millerground Landing",
            ["Windermere, Rayrigg Meadow", "Windermere, Millerground Landing"],
        ),
        (
            "Dartmouth Castle and Sugary Cove; Warfleet Creek, Dart Estuary",
            ["Dartmouth Castle Cove", "Warfleet Creek, Dart Estuary"],
        ),
        ("Morecambe South,,Morecambe North", ["Morecambe South", "Morecambe North"]),
        ("ST ANNES, ST. ANNES NORTH and MORECAMBE NORTH", ["St Annes", "St Annes North", "Morecambe North"]),
        # Renamed in 2026, when another water nearby was given a name like the old one.
        ("Hythe; Sandgate", ["Hythe", "Seabrook"]),
        ("Sandgate Granville Parade", ["Sandgate Granville Parade"]),
        # Unlisted names are split at ";" only, since a comma can be part of a name.
        ("Lower Dee", ["Lower Dee"]),
        ("Some Lake, North and South; Hythe; Other", ["Some Lake, North and South", "Hythe", "Other"]),
        (None, []),
        (" ; ", []),
    ],
)
def test_split(recorded: str | None, names: list[str]) -> None:
    assert WATERS.split(recorded) == names
    assert WATERS.split("; ".join(names)) == names


def test_a_name_is_unlisted_only_when_every_list_is_held() -> None:
    assert WATERS.is_unlisted("Silloth") and not WATERS.is_unlisted("Rhyl")
    assert not OfficialWaters(WATERS.rows, complete=False).is_unlisted("Silloth")
    assert OfficialWaters([]).split("A, B; C") == ["A, B", "C"]


def test_a_listed_name_wins_over_another_water_s_old_name() -> None:
    rows = [{"id": "ukj4208-13400", "name": "Seabrook"}, {"id": "new", "name": "Sandgate"}]
    assert OfficialWaters(rows).split("Sandgate") == ["Sandgate"]


def test_no_other_name_is_used_twice() -> None:
    names = [n for ns in OTHER_NAMES.values() for n in ns]
    assert len(names) == len(set(names))
