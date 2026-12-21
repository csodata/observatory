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
        _row("DCWW_777", "UNIQUE", 2023),
        _row("DCWW_777", "UNIQUE", 2025),
        _row("DCWW_A", "SHARED", 2025),
        _row("DCWW_B", "SHARED", 2025),
    ]
)


def test_matches_on_feed_id_first() -> None:
    assert INDEX.unique_id_for("AWS001", None) == "AWS001"
    assert [r["annual_return_year"] for r in INDEX.rows_for("AWS001", None)] == [2024, 2025]


def test_look_alike_ids_are_not_matched() -> None:
    assert INDEX.unique_id_for("DCWW777", None) is None


def test_unique_permit_is_used() -> None:
    assert INDEX.unique_id_for("DCWW777", "UNIQUE") == "DCWW_777"
    assert len(INDEX.rows_for("DCWW777", "UNIQUE")) == 2


def test_shared_permit_is_not_used() -> None:
    assert INDEX.unique_id_for("DCWW999", "SHARED") is None
    assert INDEX.rows_for("DCWW999", "SHARED") == []
