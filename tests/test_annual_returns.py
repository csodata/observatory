from csodata.export.annual_returns import AnnualReturnIndex


def _row(uid: str, permit: str | None, year: int, hours: float = 1.0) -> dict:
    return {
        "unique_id": uid,
        "permit_ref": permit,
        "annual_return_year": year,
        "counted_spills_12_24hr": 1,
        "total_duration_hrs": hours,
        "edm_operation_pct": 99.0,
    }


INDEX = AnnualReturnIndex(
    [
        _row("AWS001", "P1", 2024),
        _row("AWS001", "P1", 2025),
        _row("DCWW_777", "UNIQUE1", 2023),
        _row("DCWW_777", "UNIQUE1", 2025),
        _row("DCWW_A", "SHARED1", 2025),
        _row("DCWW_B", "SHARED1", 2025),
        # 2021 and 2022 records have a key each, so one overflow has a different key every year
        _row("ea_2021_a", "AN0123", 2021),
        _row("ea_2022_b", "AN0123", 2022),
        _row("NEW01", "AN0123", 2024),
        _row("ea_2021_c", "TWO1", 2021),
        _row("ea_2021_d", "TWO1", 2021),
        _row("NEW02", "TWO1", 2025),
        _row("CSO1", "Unlicensed", 2025),
    ]
)


def test_matches_on_feed_id_first() -> None:
    assert INDEX.unique_id_for("AWS001", None) == "AWS001"
    assert [r["annual_return_year"] for r in INDEX.rows_for("AWS001", None)] == [2024, 2025]


def test_look_alike_ids_are_not_matched() -> None:
    assert INDEX.unique_id_for("DCWW777", None) is None


def test_unique_permit_is_used() -> None:
    assert INDEX.unique_id_for("DCWW777", "UNIQUE1") == "DCWW_777"
    assert len(INDEX.rows_for("DCWW777", "UNIQUE1")) == 2


def test_shared_permit_is_not_used() -> None:
    assert INDEX.unique_id_for("DCWW999", "SHARED1") is None
    assert INDEX.rows_for("DCWW999", "SHARED1") == []
    assert INDEX.is_shared("SHARED1")


def test_permit_follows_an_overflow_whose_key_changes_each_year() -> None:
    assert [r["annual_return_year"] for r in INDEX.rows_for("X", "AN0123")] == [2021, 2022, 2024]
    assert INDEX.unique_id_for("X", "AN0123") == "NEW01"


def test_permit_shared_in_any_year_is_not_used() -> None:
    assert INDEX.rows_for("X", "TWO1") == []


def test_placeholder_permit_is_not_used() -> None:
    assert INDEX.rows_for("CSO2", "Unlicensed") == []
    assert not INDEX.is_shared("Unlicensed")
