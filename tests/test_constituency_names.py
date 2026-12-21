from csodata.export.constituency_names import (
    ConstituencyResolver,
    display_constituency_name,
    senedd_2026_for,
)
from csodata.export.entity_index import split_water_names


def _resolver() -> ConstituencyResolver:
    return ConstituencyResolver(
        [
            ("Forest of Dean Co Const", "severn_trent"),
            ("Kingston upon Hull East Boro Const", "yorkshire_water"),
            ("Forest of Dean", "welsh_water"),
            ("Caerfyrddin", "welsh_water"),
            ("Ogmore", "welsh_water"),
            ("Glasgow South West", "scottish_water"),
            ("Berwickshire, Roxburgh and Selkirk", "scottish_water"),
            ("Berwickshire, Roxburgh and Selkirk Co Const", "united_utilities"),
        ]
    )


def test_display_name_strips_ons_suffixes() -> None:
    assert display_constituency_name("Forest of Dean Co Const") == "Forest of Dean"
    assert display_constituency_name("Kingston upon Hull East Boro Const") == (
        "Kingston upon Hull East"
    )
    assert display_constituency_name("Caerfyrddin") == "Caerfyrddin"
    assert display_constituency_name(None) == ""


def test_welsh_water_record_in_england_resolves_to_england() -> None:
    assert _resolver().resolve("Forest of Dean") == ("Forest of Dean", "England", True)
    assert _resolver().resolve("Forest of Dean Co Const") == ("Forest of Dean", "England", True)


def test_current_welsh_and_scottish_names() -> None:
    assert _resolver().resolve("Caerfyrddin") == ("Caerfyrddin", "Wales", True)
    assert _resolver().resolve("Glasgow South West") == ("Glasgow South West", "Scotland", True)


def test_pre_2024_welsh_name_is_flagged() -> None:
    assert _resolver().resolve("Ogmore") == ("Ogmore", "Wales", False)


def test_scottish_seat_with_ons_suffix_stays_scottish() -> None:
    assert _resolver().resolve("Berwickshire, Roxburgh and Selkirk Co Const") == (
        "Berwickshire, Roxburgh and Selkirk",
        "Scotland",
        True,
    )


def test_split_water_names() -> None:
    assert split_water_names("Langstone Harbour; Portsmouth Harbour") == [
        "Langstone Harbour",
        "Portsmouth Harbour",
    ]
    assert split_water_names("A; A ;") == ["A"]
    assert split_water_names(None) == []


def test_senedd_2026_pairs_westminster_seats() -> None:
    assert senedd_2026_for("Caerfyrddin") == "Sir Gaerfyrddin"
    assert senedd_2026_for("Llanelli") == "Sir Gaerfyrddin"
    assert senedd_2026_for("Montgomeryshire and Glyndwr") == "Gwynedd Maldwyn"
    assert senedd_2026_for("Ogmore") is None
    assert senedd_2026_for("Forest of Dean Co Const") is None
