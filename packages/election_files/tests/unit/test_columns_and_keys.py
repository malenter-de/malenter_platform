"""Unit tests for heading lookup, key schemes, unknown columns and ZIP limits."""

from __future__ import annotations

import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest

from election_files import (
    ElectionFileError,
    UnknownColumnError,
    ZipLimitError,
    read_federal_zip,
)
from election_files.federal_columns import (
    RowKey,
    key_matches,
    parse_optional_int,
    parse_query_key,
    parse_result_header,
)

pytestmark = pytest.mark.unit

MakeZip = Callable[[str, dict[str, bytes]], Path]


def test_columns_found_by_heading_even_when_reordered(make_zip: MakeZip) -> None:
    canonical = make_zip(
        "canonical.zip",
        {
            "EW09_Wbz_Ergebnisse.csv": (
                "Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;Wahlbezirk;Bezirksart;"
                "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP;BVP\n"
                "99;0;77;0042;042;001;0;100;80;2;78;50;28\n"
            ).encode("utf-8-sig")
        },
    )
    reordered = make_zip(
        "reordered.zip",
        {
            "EW09_Wbz_Ergebnisse.csv": (
                "Bezirksart;Gemeinde;Wähler (B);Land;Wahlbezirk;Verbandsgemeinde;Kreis;"
                "Wahlberechtigte (A);Regierungsbezirk;Ungültig;Gültig;ALP;BVP\n"
                "0;042;80;99;001;0042;77;100;0;2;78;50;28\n"
            ).encode("utf-8-sig")
        },
    )
    r1 = read_federal_zip(canonical, key="990770042042")
    r2 = read_federal_zip(reordered, key="990770042042")
    assert r1.contests == r2.contests
    assert r1.units == r2.units


def test_unknown_structural_heading_ends_reading_with_name(make_zip: MakeZip) -> None:
    archive = make_zip(
        "unknown_pre.zip",
        {
            "EW09_Wbz_Ergebnisse.csv": (
                "Land;Regierungsbezirk;Kreis;MysteryColumn;Gemeinde;Wahlbezirk;Bezirksart;"
                "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP\n"
                "99;0;77;X;042;001;0;100;80;2;78;78\n"
            ).encode()
        },
    )
    with pytest.raises(UnknownColumnError, match="MysteryColumn") as exc_info:
        read_federal_zip(archive)
    assert exc_info.value.heading == "MysteryColumn"


def test_unknown_leitband_heading_ends_reading_with_name(make_zip: MakeZip) -> None:
    archive = make_zip(
        "unknown_lb.zip",
        {
            "EW09_Wbz_Ergebnisse.csv": (
                "Land;Regierungsbezirk;Kreis;Gemeinde;Wahlbezirk;Bezirksart;"
                "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP\n"
                "99;0;77;042;001;0;100;80;2;78;78\n"
            ).encode(),
            "EW09_Leitband.csv": (
                b"Land;Regierungsbezirk;Kreis;Gemeinde;UnknownLeitbandCol;Name\n"
                b"99;0;77;042;X;Neuburg\n"
            ),
        },
    )
    with pytest.raises(UnknownColumnError, match="UnknownLeitbandCol") as exc_info:
        read_federal_zip(archive)
    assert exc_info.value.heading == "UnknownLeitbandCol"


def test_unknown_heading_in_combined_or_trailing_block_fails() -> None:
    with pytest.raises(UnknownColumnError, match="StrayField"):
        parse_result_header(
            [
                "Land",
                "Regierungsbezirk",
                "Kreis",
                "Gemeinde",
                "Wahlbezirk",
                "Bezirksart",
                "Wahlberechtigte (A)",
                "Wählende (B)",
                "E_Ungültige",
                "E_Gültige",
                "E_ALP",
                "StrayField",
                "Z_Ungültige",
                "Z_Gültige",
                "Z_ALP",
            ],
            member_name="combined.csv",
            default_contest_kind="single",
        )

    with pytest.raises(UnknownColumnError, match="ExtraTrailing"):
        parse_result_header(
            [
                "Land",
                "Regierungsbezirk",
                "Kreis",
                "Gemeinde",
                "Wahlbezirk",
                "Bezirksart",
                "Wahlberechtigte (A)",
                "Wähler (B)",
                "Ungültig",
                "Gültig",
                "ALP",
                "Ungekürzte Wahlbezirksbezeichnung",
                "ExtraTrailing",
            ],
            member_name="trailing.csv",
            default_contest_kind="single",
        )


def test_non_integer_text_in_party_column_fails_with_column_name(make_zip: MakeZip) -> None:
    archive = make_zip(
        "text_in_party.zip",
        {
            "EW09_Wbz_Ergebnisse.csv": (
                "Land;Regierungsbezirk;Kreis;Gemeinde;Wahlbezirk;Bezirksart;"
                "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP;NotAParty\n"
                "99;0;77;042;001;0;100;80;2;78;78;some text\n"
            ).encode()
        },
    )
    with pytest.raises(UnknownColumnError, match="NotAParty"):
        read_federal_zip(archive)


def test_three_key_schemes_and_matching() -> None:
    q_ars = parse_query_key("990770042042")
    q_ags = parse_query_key("99077042")
    q_k11 = parse_query_key("99077000042")

    row_8 = RowKey("99", "0", "77", None, "042", "901", None, "99077042", "99077042")
    row_11 = RowKey("99", "0", "77", "000", "042", "901", None, "99077042", "99077000042")
    row_12_zero = RowKey("99", "0", "77", "0000", "042", "901", "00", "99077042", "990770000042")
    row_12_full = RowKey("99", "0", "77", "0042", "042", "901", "00", "99077042", "990770042042")
    row_other_vg = RowKey("99", "0", "77", "5555", "042", "901", "00", "99077042", "990775555042")
    row_other_kr = RowKey("99", "0", "88", "0042", "042", "901", "00", "99088042", "990880042042")

    for row in (row_8, row_11, row_12_zero, row_12_full):
        assert key_matches(q_ars, row)
        assert key_matches(q_ags, row)
        assert key_matches(q_k11, row)

    assert not key_matches(q_ars, row_other_vg)
    assert not key_matches(q_ars, row_other_kr)
    assert not key_matches(q_ags, row_other_kr)

    with pytest.raises(ElectionFileError, match="8 \\(AGS\\), 11 or 12 \\(ARS\\)"):
        parse_query_key("99077")


def test_integer_parsing_handles_thousands_dots_empty_and_negative() -> None:
    assert parse_optional_int("1.413", column="Wahlberechtigte", source_ref="a:1") == 1413
    assert parse_optional_int("", column="ALP", source_ref="a:1") is None
    assert parse_optional_int("  ", column="ALP", source_ref="a:1") is None
    assert parse_optional_int("-125", column="ALP", source_ref="a:1") == -125


def test_zip_member_size_limit_enforced_in_memory(tmp_path: Path, make_zip: MakeZip) -> None:
    big_row = "99;0;77;0042;042;001;0;100;80;2;78;78\n"
    payload = (
        "Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;Wahlbezirk;Bezirksart;"
        "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP\n" + big_row * 200
    ).encode("utf-8")
    archive = make_zip("limited.zip", {"EW09_Wbz_Ergebnisse.csv": payload})

    with pytest.raises(ZipLimitError, match="exceeding limit"):
        read_federal_zip(archive, max_member_bytes=512)

    # Confirm nothing was extracted beside the ZIP.
    assert sorted(p.name for p in tmp_path.iterdir()) == ["limited.zip"]


def test_zip_bomb_deceptive_header_still_caught(tmp_path: Path) -> None:
    payload = (
        "Land;Regierungsbezirk;Kreis;Gemeinde;Wahlbezirk;Bezirksart;"
        "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP\n"
        + ("99;0;77;042;001;0;100;80;2;78;78\n" * 500)
    ).encode("utf-8")
    zip_path = tmp_path / "compressed.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("EW09_Wbz_Ergebnisse.csv", payload)
    assert zip_path.stat().st_size < 1000
    with pytest.raises(ZipLimitError):
        read_federal_zip(zip_path, max_member_bytes=1000)


def test_negative_vote_count_preserved_with_note(make_zip: MakeZip) -> None:
    archive = make_zip(
        "neg.zip",
        {
            "BTW90_Erststimmen_Gemeinden.csv": (
                "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde und Gemeinde;"
                "Wahlbezirk;Bezirksart;Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP;BVP\n"
                "901;99;0;77;000042;000000;0;500;400;0;400;425;-25\n"
            ).encode()
        },
    )
    reading = read_federal_zip(archive, key="99077042")
    assert len(reading.printed_totals) == 1
    votes = reading.printed_totals[0].contests[0].votes
    assert [(v.option_position, v.votes) for v in votes] == [(1, 425), (2, -25)]
    assert any(n.code == "negative_vote_count" for n in reading.notes)
