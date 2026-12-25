"""Unit tests reproducing review_1 findings M1, M2, and L1-L5."""

from __future__ import annotations

import csv
import os
import zipfile
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path

import pytest

from election_files import (
    DocumentMeta,
    ElectionFileError,
    ElectionMeta,
    Reading,
    ReadingValidationError,
    UnknownColumnError,
    read_federal_zip,
    reading_from_dict,
    reading_to_dict,
)
from election_files.cli import main as cli_main

pytestmark = pytest.mark.unit

MakeZip = Callable[[str, dict[str, bytes]], Path]


def test_m1_todays_key_finds_municipality_whose_association_changed(make_zip: MakeZip) -> None:
    archive = make_zip(
        "changed_assoc.zip",
        {
            "BTW87_Zweitstimmen_Wahlbezirke.csv": (
                "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;Wahlbezirk;"
                "Bezirksart;Wahlberechtigte (A);Wähler (B);Ungültige;Gültige;ALP\n"
                "901;99;0;77;206;042;000001;0;300;200;2;198;198\n"
                "901;99;0;77;206;042;000901;5;0;50;0;50;50\n"
            ).encode()
        },
    )
    reading = read_federal_zip(archive, key="990775912042")
    assert len(reading.units) == 2
    assert all(u.area_key == "99077206042" for u in reading.units)
    assert not any(n.code == "key_not_found" for n in reading.notes)
    assoc_notes = [n for n in reading.notes if n.code == "key_association_changed"]
    assert len(assoc_notes) == 1
    assert "990775912042" in assoc_notes[0].message
    assert "99077206042" in assoc_notes[0].message


def test_m2_missing_postal_row_before_2005_names_same_association_999_postal(
    make_zip: MakeZip,
) -> None:
    archive = make_zip(
        "btw02_shared_999.zip",
        {
            "BTW02_Erststimmen_Wahlbezirke.csv": (
                "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;Wahlbezirk;"
                "Bezirksart;Wahlberechtigte (A);Wähler (B);Ungültige;Gültige;ALP\n"
                "901;99;0;77;5103;001;000001;0;300;200;2;198;198\n"
                "901;99;0;77;5103;999;000901;5;0;80;1;79;79\n"
            ).encode(),
            "BTW02_Zweitstimmen_Wahlbezirke.csv": (
                "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;Wahlbezirk;"
                "Bezirksart;Wahlberechtigte (A);Wähler (B);Ungültige;Gültige;ALP\n"
                "901;99;0;77;5103;001;000001;0;300;200;2;198;198\n"
                "901;99;0;77;5103;999;000901;5;0;80;1;79;79\n"
            ).encode(),
        },
    )
    reading = read_federal_zip(archive, key="990775103001")
    assert len(reading.units) == 1
    joint_notes = [n for n in reading.notes if n.code == "joint_postal_district"]
    assert len(joint_notes) == 1
    assert "990775103999" in joint_notes[0].message


def test_m2_missing_postal_row_before_2005_without_association_notes_absence(
    make_zip: MakeZip,
) -> None:
    archive = make_zip(
        "btw83_no_postal.zip",
        {
            "BTW83_Zweitstimmen_Wahlbezirke.csv": (
                "Wahlkreis;Land;Regierungsbezirk;Kreis;Gemeinde;Wahlbezirk;Bezirksart;"
                "Wahlberechtigte (A);Wähler (B);Ungültige;Gültige;ALP\n"
                "901;99;0;77;042;000001;0;300;200;2;198;198\n"
                "901;99;0;77;999;000901;5;0;80;1;79;79\n"
            ).encode(),
        },
    )
    reading = read_federal_zip(archive, key="99077042")
    assert len(reading.units) == 1
    joint_notes = [n for n in reading.notes if n.code == "joint_postal_district"]
    assert len(joint_notes) == 1
    assert "99077042" in joint_notes[0].message
    assert "99077999" not in joint_notes[0].message


def test_l1_own_unshared_postal_district_is_not_called_joint(make_zip: MakeZip) -> None:
    archive = make_zip(
        "own_postal.zip",
        {
            "btw25_wbz_ergebnisse.csv": (
                "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;"
                "Kennziffer Briefwahlzugehörigkeit;Wahlbezirk;Bezirksart;"
                "Wahlberechtigte (A);Wähler (B);Ungültige - Erststimmen;Gültige - Erststimmen;"
                "ALP - Erststimmen;Ungültige - Zweitstimmen;Gültige - Zweitstimmen;"
                "ALP - Zweitstimmen\n"
                "901;99;0;77;0042;042;01;000001;0;300;200;2;198;198;1;199;199\n"
                "901;99;0;77;0042;042;01;000901;5;0;80;1;79;79;0;80;80\n"
            ).encode()
        },
    )
    reading = read_federal_zip(archive, key="990770042042")
    assert len(reading.units) == 2
    assert not any(n.code == "joint_postal_district" for n in reading.notes)


def test_l2_postal_district_does_not_get_polling_district_name(make_zip: MakeZip) -> None:
    archive = make_zip(
        "leitband_kind_sep.zip",
        {
            "EW09_Wbz_Leitband.csv": (
                b"Land;Regierungsbezirk;Kreis;Gemeinde;Wahlbezirk;Bezirksart;Name\n"
                b"99;0;77;042;;;Neuburg am See\n"
                b"99;0;77;042;000001;0;Schule am Markt\n"
            ),
            "EW09_Wbz_Ergebnisse.csv": (
                "Land;Regierungsbezirk;Kreis;Gemeinde;Wahlbezirk;Bezirksart;"
                "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP\n"
                "99;0;77;042;000001;0;200;150;2;148;148\n"
                "99;0;77;042;000001;5;0;50;1;49;49\n"
            ).encode(),
        },
    )
    reading = read_federal_zip(archive, key="99077042")
    bb = next(u for u in reading.units if u.kind == "ballot_box")
    po = next(u for u in reading.units if u.kind == "postal")
    assert bb.printed_name == "Schule am Markt"
    assert po.printed_name is None


def test_l3_printed_error_on_queried_municipality_does_not_turn_real_party_into_unknown_heading(
    make_zip: MakeZip,
) -> None:
    archive = make_zip(
        "printed_error_party.zip",
        {
            "EW09_Wbz_Ergebnisse.csv": (
                "Land;Regierungsbezirk;Kreis;Gemeinde;Wahlbezirk;Bezirksart;"
                "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP;BVP;CVP\n"
                "99;0;77;042;001;0;100;80;2;78;50;28;1\n"
                "99;0;77;099;001;0;100;80;2;78;50;20;8\n"
            ).encode()
        },
    )
    reading = read_federal_zip(archive, key="99077042")
    assert len(reading.units) == 1
    assert [o.source_column for o in reading.contests[0].options] == ["ALP", "BVP", "CVP"]
    assert any(n.code == "votes_sum_mismatch" for n in reading.notes)


def test_l4_damaged_bz2_member_raises_election_file_error(tmp_path: Path) -> None:
    zip_path = tmp_path / "damaged_bz2.zip"
    payload = (
        "Land;Regierungsbezirk;Kreis;Gemeinde;Wahlbezirk;Bezirksart;"
        "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP\n"
        + ("99;0;77;042;001;0;100;80;2;78;78\n" * 20)
    ).encode()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_BZIP2) as zf:
        zf.writestr("EW09_Wbz_Ergebnisse.csv", payload)
    raw = bytearray(zip_path.read_bytes())
    bzh_idx = raw.index(b"BZh")
    raw[bzh_idx + 10] ^= 0xFF
    raw[bzh_idx + 11] ^= 0xFF
    zip_path.write_bytes(bytes(raw))
    with pytest.raises(ElectionFileError):
        read_federal_zip(zip_path)


def test_l4_oversized_csv_field_raises_election_file_error(make_zip: MakeZip) -> None:
    huge_name = "A" * (csv.field_size_limit() + 1024)
    archive = make_zip(
        "huge_field.zip",
        {
            "EW09_Wbz_Ergebnisse.csv": (
                "Land;Regierungsbezirk;Kreis;Gemeinde;Wahlbezirk;Bezirksart;"
                "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP;"
                "Ungekürzte Wahlbezirksbezeichnung\n"
                f"99;0;77;042;001;0;100;80;2;78;78;{huge_name}\n"
            ).encode()
        },
    )
    with pytest.raises(ElectionFileError):
        read_federal_zip(archive)


def test_l4_huge_integer_digit_string_raises_election_file_error(make_zip: MakeZip) -> None:
    huge_int = "9" * 5000
    archive = make_zip(
        "huge_int.zip",
        {
            "EW09_Wbz_Ergebnisse.csv": (
                "Land;Regierungsbezirk;Kreis;Gemeinde;Wahlbezirk;Bezirksart;"
                "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP\n"
                f"99;0;77;042;001;0;{huge_int};80;2;78;78\n"
            ).encode()
        },
    )
    with pytest.raises(ElectionFileError):
        read_federal_zip(archive)


def test_l4_unreadable_file_raises_election_file_error_and_cli_exits_1(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    if os.geteuid() == 0:
        pytest.skip("root bypasses chmod 000")
    locked = tmp_path / "unreadable.zip"
    locked.write_bytes(b"placeholder")
    locked.chmod(0o000)
    try:
        with pytest.raises(ElectionFileError):
            read_federal_zip(locked)
        rc = cli_main(["read", str(locked)])
        assert rc == 1
        assert capsys.readouterr().err
    finally:
        locked.chmod(0o600)


def test_l5_datetime_rejected_for_election_date() -> None:
    with pytest.raises(ReadingValidationError, match="election_date"):
        ElectionMeta(kind="federal", election_date=datetime(2025, 2, 23, 18, 0), year=2025)


def test_l5_only_iso_extended_date_accepted_by_decoder() -> None:
    base = Reading(
        document=DocumentMeta(sha256="0" * 64, filename="sample.zip"),
        election=ElectionMeta(kind="federal", election_date=date(2025, 2, 23), year=2025),
        result_status="final",
        contests=(),
        units=(),
    )
    payload = reading_to_dict(base)
    assert reading_from_dict(payload) == base

    for bad_date in ("2025-W08-7", "20250223", "2025-02-23T18:00:00"):
        broken = reading_to_dict(base)
        broken["election"]["election_date"] = bad_date
        with pytest.raises(ReadingValidationError, match="YYYY-MM-DD"):
            reading_from_dict(broken)


def test_l8_valid_row_protects_real_party_on_unfiltered_read(make_zip: MakeZip) -> None:
    archive = make_zip(
        "valid_protects.zip",
        {
            "EW09_Wbz_Ergebnisse.csv": (
                "Land;Regierungsbezirk;Kreis;Gemeinde;Wahlbezirk;Bezirksart;"
                "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP;BVP;CVP\n"
                "99;0;77;042;001;0;100;80;2;78;50;28;1\n"
                "99;0;77;099;001;0;100;80;2;78;50;20;8\n"
            ).encode()
        },
    )
    reading = read_federal_zip(archive, key=None)
    assert [o.source_column for o in reading.contests[0].options] == ["ALP", "BVP", "CVP"]
    assert len([n for n in reading.notes if n.code == "votes_sum_mismatch"]) == 1


def test_l8_two_ambiguous_candidate_headings_with_zero_valid_rows_stop(
    make_zip: MakeZip,
) -> None:
    archive = make_zip(
        "two_candidates.zip",
        {
            "EW09_Wbz_Ergebnisse.csv": (
                "Land;Regierungsbezirk;Kreis;Gemeinde;Wahlbezirk;Bezirksart;"
                "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP;X1;X2\n"
                "99;0;77;042;001;0;100;80;2;78;73;5;5\n"
            ).encode()
        },
    )
    with pytest.raises(UnknownColumnError) as exc_info:
        read_federal_zip(archive)
    assert "X1" in str(exc_info.value)
    assert "X2" in str(exc_info.value)


def test_l8_total_not_equal_to_ballot_boxes_stays_unstated_even_with_postal(
    make_zip: MakeZip,
) -> None:
    archive = make_zip(
        "total_mismatch_postal.zip",
        {
            "BTW98_Erststimmen_Gemeinden.csv": (
                "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;Bezirksart;"
                "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP\n"
                "901;99;0;77;0042;042;0;450;310;0;310;310\n"
                "901;99;0;77;0042;042;5;0;50;0;50;50\n"
            ).encode(),
            "BTW98_Zweitstimmen_Wahlbezirke.csv": (
                "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;Wahlbezirk;"
                "Bezirksart;Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP\n"
                "901;99;0;77;0042;042;000001;0;450;300;0;300;300\n"
                "901;99;0;77;0042;042;000901;5;0;50;0;50;50\n"
            ).encode(),
        },
    )
    reading = read_federal_zip(archive, key="990770042042")
    total = next(u for u in reading.printed_totals if u.kind == "total")
    assert total.postal_mode is None
    assert any(n.code == "postal_mode_unstated" for n in reading.notes)


def test_l8_municipality_only_file_with_own_postal_row_marks_total_excluded(
    make_zip: MakeZip,
) -> None:
    csv_body = (
        "Wahlkreis;Land;Regierungsbezirk;Kreis;Gemeinde;Bezirksart;"
        "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP\n"
        "901;99;0;77;042;0;400;300;2;298;298\n"
        "901;99;0;77;042;5;0;60;1;59;59\n"
    ).encode()
    archive = make_zip(
        "btw80_style.zip",
        {
            "BTW80_Erststimmen_Gemeinden.csv": csv_body,
            "BTW80_Zweitstimmen_Gemeinden.csv": csv_body,
        },
    )
    reading = read_federal_zip(archive, key="99077042")
    assert reading.units == ()
    assert [(u.kind, u.postal_mode) for u in reading.printed_totals] == [
        ("total", "excluded"),
        ("postal", None),
    ]


def test_l8_contradictory_election_years_raises_election_file_error(make_zip: MakeZip) -> None:
    archive = make_zip(
        "year_conflict.zip",
        {
            "BTW21_Wbz_Ergebnisse.csv": (
                "Ergebnisse der Wahlbezirksstatistik zur Bundestagswahl 2021\n"
                "Land;Regierungsbezirk;Kreis;Gemeinde;Wahlbezirk;Bezirksart;"
                "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP\n"
                "99;0;77;042;001;0;100;80;2;78;78\n"
            ).encode(),
            "BTW21_Hinweise.txt": b"Hinweise zur Bundestagswahl 2025\n",
        },
    )
    with pytest.raises(ElectionFileError, match="Contradictory election years"):
        read_federal_zip(archive)


def test_l8_trailing_name_overflow_rejoined_with_note(make_zip: MakeZip) -> None:
    archive = make_zip(
        "name_overflow.zip",
        {
            "Wbz_EW24_Ergebnisse.csv": (
                "Land;Regierungsbezirk;Kreis;Gemeinde;Wahlbezirk;Bezirksart;"
                "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP;"
                "Ungekürzte Wahlbezirksbezeichnung;\n"
                "99;0;77;042;001;0;100;80;2;78;78;Rathaus;Nebengebäude\n"
            ).encode()
        },
    )
    reading = read_federal_zip(archive, key="99077042")
    assert reading.units[0].printed_name == "Rathaus;Nebengebäude"
    assert any(n.code == "trailing_name_overflow" for n in reading.notes)


def test_l8_bezirksart_8_emits_unassigned_voters_district_note(make_zip: MakeZip) -> None:
    archive = make_zip(
        "bez8.zip",
        {
            "EW09_Wbz_Ergebnisse.csv": (
                "Land;Regierungsbezirk;Kreis;Gemeinde;Wahlbezirk;Bezirksart;"
                "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP\n"
                "99;0;77;042;000800;8;12;0;0;0;0\n"
            ).encode()
        },
    )
    reading = read_federal_zip(archive, key="99077042")
    assert reading.units[0].kind == "ballot_box"
    assert any(
        n.code == "unassigned_voters_district" and "000800" in n.message for n in reading.notes
    )
