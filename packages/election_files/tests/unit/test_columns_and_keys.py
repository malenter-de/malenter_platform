"""Unit tests for heading lookup, key schemes, unknown columns and ZIP limits."""

from __future__ import annotations

import io
import struct
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import cast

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
from election_files.zip_io import read_zip_member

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

    assert key_matches(q_ars, row_other_vg)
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
    """L3: forged central-directory size is rejected cleanly, and the stream cap catches oversized streams."""
    payload = (
        "Land;Regierungsbezirk;Kreis;Gemeinde;Wahlbezirk;Bezirksart;"
        "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP\n"
        + ("99;0;77;042;001;0;100;80;2;78;78\n" * 500)
    ).encode()
    zip_path = tmp_path / "forged.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("EW09_Wbz_Ergebnisse.csv", payload)
    raw = bytearray(zip_path.read_bytes())
    cd_offset = raw.index(b"PK\x01\x02")
    struct.pack_into("<I", raw, 22, 100)
    struct.pack_into("<I", raw, cd_offset + 24, 100)
    zip_path.write_bytes(bytes(raw))

    with zipfile.ZipFile(zip_path, "r") as zf:
        assert zf.getinfo("EW09_Wbz_Ergebnisse.csv").file_size == 100
    # CPython's zipfile stops at the declared size and raises BadZipFile (CRC mismatch),
    # which read_zip_member converts to ElectionFileError.
    with pytest.raises(ElectionFileError):
        read_federal_zip(zip_path, max_member_bytes=1000)

    # Also verify read_zip_member's own streaming cap directly so removing it turns this test red.
    class _LyingZipArchive:
        def getinfo(self, name: str) -> zipfile.ZipInfo:
            info = zipfile.ZipInfo(name)
            info.file_size = 100
            return info

        def open(self, _info: zipfile.ZipInfo, _mode: str = "r") -> io.BytesIO:
            return io.BytesIO(b"x" * 2048)

    with pytest.raises(ZipLimitError, match="decompressed past limit"):
        read_zip_member(
            cast(zipfile.ZipFile, _LyingZipArchive()),
            "EW09_Wbz_Ergebnisse.csv",
            max_bytes=1000,
        )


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


def test_m3_unknown_numeric_heading_after_valid_stops_with_name(make_zip: MakeZip) -> None:
    archive = make_zip(
        "unknown_num_after_valid.zip",
        {
            "EW09_Wbz_Ergebnisse.csv": (
                "Land;Regierungsbezirk;Kreis;Gemeinde;Wahlbezirk;Bezirksart;"
                "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP;BVP;Wahlbeteiligung\n"
                "99;0;77;042;001;0;100;80;2;78;50;28;80\n"
            ).encode()
        },
    )
    with pytest.raises(UnknownColumnError, match="Wahlbeteiligung") as exc_info:
        read_federal_zip(archive, key="99077042")
    assert exc_info.value.heading == "Wahlbeteiligung"


def test_m3_empty_heading_in_every_row_is_noted_and_omitted_from_options(
    make_zip: MakeZip,
) -> None:
    archive = make_zip(
        "empty_after_valid.zip",
        {
            "EW09_Wbz_Ergebnisse.csv": (
                "Land;Regierungsbezirk;Kreis;Gemeinde;Wahlbezirk;Bezirksart;"
                "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP;BVP;Bemerkung\n"
                "99;0;77;042;001;0;100;80;2;78;50;28;\n"
                "99;0;77;042;002;0;120;90;0;90;60;30;\n"
            ).encode()
        },
    )
    reading = read_federal_zip(archive, key="99077042")
    assert [o.printed_name for o in reading.contests[0].options] == ["ALP", "BVP"]
    assert any(n.code == "empty_option_column" and "Bemerkung" in n.message for n in reading.notes)


def test_m3_unexplained_vote_sum_mismatch_produces_note(make_zip: MakeZip) -> None:
    archive = make_zip(
        "mismatch_rows.zip",
        {
            "EW09_Wbz_Ergebnisse.csv": (
                "Land;Regierungsbezirk;Kreis;Gemeinde;Wahlbezirk;Bezirksart;"
                "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP;BVP\n"
                "99;0;77;042;001;0;100;80;2;78;50;29\n"
                "99;0;77;042;002;0;100;80;2;78;50;27\n"
                "99;0;77;042;003;0;100;80;2;78;50;28\n"
            ).encode()
        },
    )
    reading = read_federal_zip(archive, key="99077042")
    mismatch_notes = [n for n in reading.notes if n.code == "votes_sum_mismatch"]
    assert len(mismatch_notes) == 2


def test_m4_ambiguous_leitband_fallback_leaves_name_none_with_note(make_zip: MakeZip) -> None:
    archive = make_zip(
        "ambig_lb.zip",
        {
            "BTW02_Zweitstimmen_Wahlbezirke.csv": (
                "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;Wahlbezirk;"
                "Bezirksart;Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP\n"
                "901;99;0;77;9105;999;000001;5;0;80;0;80;80\n"
                "901;99;0;78;9201;999;000001;5;0;40;0;40;40\n"
            ).encode(),
            "BTW02_Leitband.csv": (
                "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;Name;Größenklasse\n"
                "901;99;0;77;0101;999;BW Amt Eins;00\n"
                "901;99;0;77;0102;999;BW Amt Zwei;00\n"
                "901;99;0;78;0201;999;BW Einziges Amt;00\n"
            ).encode(),
        },
    )
    reading = read_federal_zip(archive, key=None)
    ambig_unit, unique_unit = reading.units
    ambig_muni = next(a for a in ambig_unit.areas if a.level == "municipality")
    unique_muni = next(a for a in unique_unit.areas if a.level == "municipality")
    assert ambig_muni.name is None
    assert unique_muni.name == "BW Einziges Amt"
    assert any(
        n.code == "ambiguous_leitband_name" and "990779105999" in n.message for n in reading.notes
    )


def test_l2_damaged_zip_raises_election_file_error(tmp_path: Path) -> None:
    bad = tmp_path / "broken.zip"
    bad.write_bytes(b"not a valid zip archive at all")
    with pytest.raises(ElectionFileError, match=r"broken\.zip"):
        read_federal_zip(bad)


def test_l4_row_shorter_or_longer_than_header_raises_with_line(make_zip: MakeZip) -> None:
    short_zip = make_zip(
        "short_row.zip",
        {
            "EW09_Wbz_Ergebnisse.csv": (
                "Land;Regierungsbezirk;Kreis;Gemeinde;Wahlbezirk;Bezirksart;"
                "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP;BVP\n"
                "99;0;77;042;001;0;100;80;2;78;50\n"
            ).encode()
        },
    )
    with pytest.raises(ElectionFileError, match=r"EW09_Wbz_Ergebnisse\.csv:line 2"):
        read_federal_zip(short_zip)

    long_zip = make_zip(
        "long_row.zip",
        {
            "EW09_Wbz_Ergebnisse.csv": (
                "Land;Regierungsbezirk;Kreis;Gemeinde;Wahlbezirk;Bezirksart;"
                "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP;BVP\n"
                "99;0;77;042;001;0;100;80;2;78;50;28;999\n"
            ).encode()
        },
    )
    with pytest.raises(ElectionFileError, match=r"EW09_Wbz_Ergebnisse\.csv:line 2"):
        read_federal_zip(long_zip)


def test_l5_two_unclassified_result_csvs_fail_naming_member(make_zip: MakeZip) -> None:
    csv_body = (
        "Land;Regierungsbezirk;Kreis;Gemeinde;Wahlbezirk;Bezirksart;"
        "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP\n"
        "99;0;77;042;001;0;100;80;2;78;78\n"
    ).encode()
    archive = make_zip("two_csvs.zip", {"part_a.csv": csv_body, "part_b.csv": csv_body})
    with pytest.raises(ElectionFileError, match=r"part_b\.csv"):
        read_federal_zip(archive)


def test_l7_second_vote_only_file_uses_contest_position_2(make_zip: MakeZip) -> None:
    archive = make_zip(
        "btw87_style.zip",
        {
            "BTW87_Zweitstimmen_Wahlbezirke.csv": (
                "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;Wahlbezirk;"
                "Bezirksart;Wahlberechtigte (A);Wähler (B);Ungültige;Gültige;ALP\n"
                "901;99;0;77;000;042;100000;0;300;200;2;198;198\n"
            ).encode()
        },
    )
    reading = read_federal_zip(archive, key="99077042")
    assert len(reading.contests) == 1
    assert reading.contests[0].kind == "second_vote"
    assert reading.contests[0].position == 2
    assert reading.units[0].contests[0].contest_position == 2
