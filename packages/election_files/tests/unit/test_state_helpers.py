"""Unit tests for spreadsheet IO, state key normalization, headerless layouts and postal modes."""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import pytest

from election_files import ElectionFileError, load_headerless_layouts
from election_files._state_turnout import check_turnout_parts
from election_files.excel_io import (
    col_letters_to_index,
    parse_cell_ref,
    parse_excel_int,
    verify_spreadsheet_magic,
)
from election_files.federal_columns import parse_query_key
from election_files.reading import ReadingNote, Turnout
from election_files.state_keys import (
    ags_matches_query,
    clean_wrapped_heading,
    is_independent_city_ags,
    normalize_portal_area_key,
    normalize_stat_association_key,
    parse_statistical_key,
    resolve_ballot_box_postal_mode,
)
from election_files.wahlen_sh_companion import (
    CompanionMap,
    CompanionOption,
    companion_map_from_dict,
)

pytestmark = pytest.mark.unit


def test_excel_cell_helpers_and_strict_int_parsing() -> None:
    assert col_letters_to_index("A") == 0
    assert col_letters_to_index("Z") == 25
    assert col_letters_to_index("AA") == 26
    assert parse_cell_ref("AB12") == (12, 27)

    assert parse_excel_int(None, filename="a.xlsx", sheet="S", row_no=2, col_name="A") is None
    assert parse_excel_int("", filename="a.xlsx", sheet="S", row_no=2, col_name="A") is None
    assert parse_excel_int(42, filename="a.xlsx", sheet="S", row_no=2, col_name="A") == 42
    assert parse_excel_int(42.0, filename="a.xlsx", sheet="S", row_no=2, col_name="A") == 42
    assert parse_excel_int("1.234", filename="a.xlsx", sheet="S", row_no=2, col_name="A") == 1234

    with pytest.raises(ElectionFileError, match="Non-integer float"):
        parse_excel_int(12.5, filename="a.xlsx", sheet="S", row_no=2, col_name="A")
    with pytest.raises(ElectionFileError, match="Boolean value"):
        parse_excel_int(True, filename="a.xlsx", sheet="S", row_no=2, col_name="A")
    with pytest.raises(ElectionFileError, match="Formula"):
        parse_excel_int("=SUM(A1:A2)", filename="a.xlsx", sheet="S", row_no=2, col_name="A")


def test_verify_spreadsheet_magic_rejects_wrong_extension_and_mismatched_bytes(
    tmp_path: Path,
) -> None:
    txt = tmp_path / "data.txt"
    txt.write_text("a;b\n1;2\n", encoding="utf-8")
    with pytest.raises(ElectionFileError, match="Unsupported spreadsheet extension"):
        verify_spreadsheet_magic(txt)

    fake_xlsx = tmp_path / "fake.xlsx"
    fake_xlsx.write_text("a;b\n1;2\n", encoding="utf-8")
    with pytest.raises(ElectionFileError, match="not a valid XLSX"):
        verify_spreadsheet_magic(fake_xlsx)

    fake_xls = tmp_path / "fake.xls"
    fake_xls.write_bytes(b"PK\x03\x04not-an-xls")
    with pytest.raises(ElectionFileError, match="not a valid XLS"):
        verify_spreadsheet_magic(fake_xls)


def test_key_normalization_and_no_suffix_collision() -> None:
    # Target municipality 990770042042 vs twin-ending municipality in county 78: 990787877042.
    q = parse_query_key("990770042042")
    area_target, ags_target, assoc_target, ward_target = normalize_portal_area_key(
        "99077004204214", source_ref="test:line 2"
    )
    assert (area_target, ags_target, assoc_target, ward_target) == (
        "990770042042",
        "99077042",
        "0042",
        "14",
    )
    assert ags_matches_query(q, ags_target)

    area_twin, ags_twin, assoc_twin, _ = normalize_portal_area_key(
        "990787877042", source_ref="test:line 3"
    )
    assert area_twin == "990787877042"
    assert ags_twin == "99078042"
    assert assoc_twin == "7877"
    assert not ags_matches_query(q, ags_twin)

    # Independent city (5-digit & 7-digit) vs Amt key with municipality 000.
    assert normalize_portal_area_key("99001", source_ref="x") == (
        "99001000",
        "99001000",
        None,
        None,
    )
    assert normalize_portal_area_key("9900201", source_ref="x") == (
        "99002000",
        "99002000",
        None,
        "01",
    )
    assert is_independent_city_ags("99001000")
    assert not is_independent_city_ags("99077000", association="7742")
    assert not is_independent_city_ags("99077042")


def test_statistical_key_parsing_and_heading_cleanup() -> None:
    normal = parse_statistical_key("77042001", source_ref="S:row 2")
    assert (normal.county, normal.municipality, normal.district_number) == ("77", "042", "001")
    assert not normal.is_postal_code and not normal.is_special_district

    postal = parse_statistical_key("77942001", source_ref="S:row 3")
    assert postal.is_postal_code and not postal.is_special_district

    special = parse_statistical_key("77042801", source_ref="S:row 4")
    assert special.is_special_district and not special.is_postal_code

    slash = parse_statistical_key("77042007/2", source_ref="S:row 5")
    assert slash.district_number == "007/2"

    assert clean_wrapped_heading("Unab-\nhängige \nWähler-\ngemein-\nschaft") == (
        "Unabhängige Wählergemeinschaft"
    )
    assert clean_wrapped_heading("Kreis-\nWähler-\ngemein-\nschaft-\nTest") == (
        "Kreis-Wählergemeinschaft-Test"
    )


def test_column_driven_postal_mode_rules() -> None:
    notes: list[ReadingNote] = []
    # Postal column > 0 without separate postal unit -> included.
    m1 = resolve_ballot_box_postal_mode(
        Turnout(entitled=300, entitled_with_card=40, voters=200, voters_postal=35),
        has_postal_column=True,
        has_separate_postal_unit=False,
        area_key="99077042",
        source_ref="S:row 2",
        notes=notes,
    )
    assert m1 == "included" and not notes

    # Separate postal unit exists -> separate.
    m2 = resolve_ballot_box_postal_mode(
        Turnout(entitled=300, entitled_with_card=40, voters=160, voters_postal=0),
        has_postal_column=True,
        has_separate_postal_unit=True,
        area_key="99077042",
        source_ref="S:row 3",
        notes=notes,
    )
    assert m2 == "separate" and not notes

    # Postal column == 0, A2 > 0, no separate postal unit -> unstated (None + note).
    m3 = resolve_ballot_box_postal_mode(
        Turnout(entitled=300, entitled_with_card=40, voters=160, voters_postal=0),
        has_postal_column=True,
        has_separate_postal_unit=False,
        area_key="99077042",
        source_ref="S:row 4",
        notes=notes,
    )
    assert m3 is None
    assert len(notes) == 1 and notes[0].code == "postal_mode_unstated"


def test_declared_headerless_layouts_load_with_sha_and_pages() -> None:
    layouts = load_headerless_layouts()
    assert len(layouts) == 5
    for digest, layout in layouts.items():
        assert len(digest) == 64
        assert layout.sha256 == digest
        assert layout.description_document.endswith((".pdf", ".doc", ".docx"))
        assert layout.description_page >= 1
        assert len(layout.columns) >= 30


def test_headerless_layout_without_state_prefix_is_refused(tmp_path: Path) -> None:
    """Reproduce L4: a headerless layout without ``state_prefix`` must not default silently."""
    import json

    bad_path = tmp_path / "missing_prefix.json"
    bad_path.write_text(
        json.dumps(
            {
                "a" * 64: {
                    "description_document": "desc.pdf",
                    "description_page": 3,
                    "election_kind": "state",
                    "result_status": "final",
                    "columns": [
                        {"role": "statistical_key", "code": "EF1", "heading": "Kennziffer"}
                    ],
                }
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(ElectionFileError, match="state_prefix"):
        load_headerless_layouts(bad_path)


def test_normalize_stat_association_key_cross_county_and_cities() -> None:
    """Reproduce L2: cross-county KKAA expands to SS0KKAA; cities (0100/100) get no association."""
    assert normalize_stat_association_key("7877", ags="99077042") == "9907877"
    assert normalize_stat_association_key("7742", ags="99077042") == "9907742"
    assert normalize_stat_association_key("42", ags="99077042") == "9907742"
    assert normalize_stat_association_key("100", ags="99001000") is None
    assert normalize_stat_association_key("0100", ags="99001000") is None
    assert normalize_stat_association_key("00", ags="99077042") is None


def test_unknown_column_error_preserves_sentence_when_reinstantiated() -> None:
    from election_files import UnknownColumnError

    for err in (
        UnknownColumnError("XYZ", member="table.xlsx:Daten"),
        UnknownColumnError("A'B", member="data.csv"),
        UnknownColumnError("Mystery"),
        UnknownColumnError(""),
    ):
        rebuilt = UnknownColumnError(str(err))
        assert type(rebuilt) is UnknownColumnError
        assert str(rebuilt) == str(err)
        assert rebuilt.heading == err.heading
        assert rebuilt.member == err.member


def test_companion_map_from_dict_round_trips_all_scopes() -> None:
    from election_files.wahlen_sh_companion import (
        CompanionMap,
        CompanionOption,
        companion_map_from_dict,
    )

    raw = {
        "filename": "comp.xlsx",
        "scope": "global",
        "election_kind": "state",
        "mixed_kreisfreie": False,
        "year": 2022,
        "state_prefix": "990",
        "global_codes": {
            "D1": {
                "printed_name": "ALP",
                "printed_short": "ALP",
                "kind": "list",
                "shared_names": [],
            }
        },
        "scoped_codes": {
            "99077042": {
                "D2": {
                    "printed_name": "A; B",
                    "printed_short": None,
                    "kind": "group",
                    "shared_names": ["A", "B"],
                }
            }
        },
        "wk_overrides": {
            "3": {
                "D1": {
                    "printed_name": "Override Cand",
                    "printed_short": "Override Cand",
                    "kind": "candidate",
                    "shared_names": [],
                }
            }
        },
        "area_names": {"99077042": "Neuburg"},
        "notes": [{"code": "companion_remark", "message": "Note", "source_ref": "comp.xlsx"}],
    }
    cmap = companion_map_from_dict(raw)
    assert isinstance(cmap, CompanionMap)
    assert cmap.resolve("D1", constituency="03") == CompanionOption(
        printed_name="Override Cand",
        printed_short="Override Cand",
        kind="candidate",
    )
    assert cmap.resolve("D1", constituency="04") == CompanionOption(
        printed_name="ALP",
        printed_short="ALP",
        kind="list",
    )
    assert cmap.area_names == {"99077042": "Neuburg"}
    assert len(cmap.notes) == 1 and cmap.notes[0].code == "companion_remark"


def test_companion_map_survives_json_with_every_field_set() -> None:
    """No field is lost on the way through the sandbox's JSON answer."""
    option = CompanionOption("Alpen-Liste", "ALP", "list", ("Alpen", "Alpenliste"))
    companion = CompanionMap(
        filename="invented.xlsx",
        scope="global",
        election_kind="state",
        mixed_kreisfreie=True,
        year=2017,
        state_prefix="99",
        global_codes={"D1": option},
        scoped_codes={"9901": {"D1": option}},
        wk_overrides={"12": {"D1": option}},
        area_names={"9901": "Testkreis"},
        notes=[ReadingNote("invented_note", "Said by the file.", "Sheet 1")],
    )
    assert all(getattr(companion, f.name) for f in dataclasses.fields(companion))
    data = json.loads(json.dumps(dataclasses.asdict(companion)))
    assert companion_map_from_dict(data) == companion


def test_finding5_check_turnout_parts_postal_exception_with_voters_with_card() -> None:
    """Finding 5: postal zero-parts exception holds when voters_with_card is printed."""
    # 1. voters_without_card + voters_with_card == 0 on postal row passes, fails on non-postal
    t_parts_zero = Turnout(voters=100, voters_without_card=0, voters_with_card=0)
    check_turnout_parts(
        t_parts_zero, is_postal_row=True, filename="postal.csv", source_ref="postal.csv:line 2"
    )
    with pytest.raises(ElectionFileError, match="Voter parts sum"):
        check_turnout_parts(
            t_parts_zero, is_postal_row=False, filename="bb.csv", source_ref="bb.csv:line 2"
        )
    with pytest.raises(ElectionFileError, match="Voter parts sum"):
        check_turnout_parts(
            Turnout(voters=100, voters_without_card=1, voters_with_card=0),
            is_postal_row=True,
            filename="postal.csv",
            source_ref="postal.csv:line 3",
        )

    # 2. voters_ballot_box_with_card + voters_postal == 0 with voters_with_card printed
    t_card_zero = Turnout(
        voters=100,
        voters_with_card=100,
        voters_ballot_box_with_card=0,
        voters_postal=0,
    )
    check_turnout_parts(
        t_card_zero, is_postal_row=True, filename="postal.csv", source_ref="postal.csv:line 4"
    )
    with pytest.raises(ElectionFileError, match="Voter-with-card parts sum"):
        check_turnout_parts(
            t_card_zero, is_postal_row=False, filename="bb.csv", source_ref="bb.csv:line 4"
        )
    with pytest.raises(ElectionFileError, match="Voter-with-card parts sum"):
        check_turnout_parts(
            Turnout(
                voters=100,
                voters_with_card=100,
                voters_ballot_box_with_card=1,
                voters_postal=0,
            ),
            is_postal_row=True,
            filename="postal.csv",
            source_ref="postal.csv:line 5",
        )
