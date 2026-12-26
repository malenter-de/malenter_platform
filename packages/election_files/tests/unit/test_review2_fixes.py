"""Unit tests reproducing review_run2 findings M1-M2 and L1-L5."""

from __future__ import annotations

import random
import struct
import zipfile
from collections.abc import Callable
from pathlib import Path

import pytest

from election_files import (
    ElectionFileError,
    ReadingValidationError,
    UnknownColumnError,
    read_federal_zip,
    reading_from_json,
)
from election_files.federal_assemble import record_joint_postal_notes
from election_files.federal_columns import RowKey
from election_files.federal_rows import ParsedRow, ParsedTable
from election_files.reading import ReadingNote

pytestmark = pytest.mark.unit

MakeZip = Callable[[str, dict[str, bytes]], Path]

_BASE_HDR = (
    "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;Wahlbezirk;"
    "Bezirksart;Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP\n"
)


def _area_name(unit_areas: tuple[object, ...], level: str) -> str | None:
    for area in unit_areas:
        if getattr(area, "level", None) == level:
            return getattr(area, "name", None)
    return None


def test_m1_same_key_in_two_constituencies_gets_its_own_name(make_zip: MakeZip) -> None:
    archive = make_zip(
        "two_wk.zip",
        {
            "X_Zweitstimmen.csv": (
                _BASE_HDR
                + "901;99;0;77;5391;991;000901;5;0;80;0;80;80\n"
                + "902;99;0;77;5391;991;000901;5;0;40;0;40;40\n"
                + "903;99;0;77;5391;991;000901;5;0;20;0;20;20\n"
            ).encode(),
            "X_Leitband.csv": (
                b"Satzart;Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;Name\n"
                b"60;901;99;0;77;5391;991;Briefwahl WK 901\n"
                b"60;902;99;0;77;5391;991;Briefwahl WK 902\n"
            ),
        },
    )
    reading = read_federal_zip(archive)
    names = [_area_name(u.areas, "municipality") for u in reading.units]
    assert names == ["Briefwahl WK 901", "Briefwahl WK 902", None]
    assert len([n for n in reading.notes if n.code == "ambiguous_leitband_name"]) == 1


def test_m1_same_key_with_two_postal_groups_in_one_constituency_gets_its_own_name(
    make_zip: MakeZip,
) -> None:
    hdr = (
        "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;"
        "Kennziffer Briefwahlzugehörigkeit;Wahlbezirk;Bezirksart;"
        "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP\n"
    )
    archive = make_zip(
        "two_pg.zip",
        {
            "X_Zweitstimmen.csv": (
                hdr
                + "901;99;0;77;5391;991;01;000901;5;0;80;0;80;80\n"
                + "901;99;0;77;5391;991;02;000902;5;0;40;0;40;40\n"
                + "901;99;0;77;5391;991;03;000903;5;0;20;0;20;20\n"
            ).encode(),
            "X_Leitband.csv": (
                b"Satzart;Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;"
                b"Kennziffer Briefwahlzugeh\xc3\xb6rigkeit;Name\n"
                b"60;901;99;0;77;5391;991;01;Briefwahl Gruppe 01\n"
                b"60;901;99;0;77;5391;991;02;Briefwahl Gruppe 02\n"
            ),
        },
    )
    reading = read_federal_zip(archive)
    names = [_area_name(u.areas, "municipality") for u in reading.units]
    assert names == ["Briefwahl Gruppe 01", "Briefwahl Gruppe 02", None]
    assert len([n for n in reading.notes if n.code == "ambiguous_leitband_name"]) == 1


def test_m2_city_state_constituency_and_city_get_their_own_names(make_zip: MakeZip) -> None:
    archive = make_zip(
        "city_state.zip",
        {
            "X_Zweitstimmen.csv": (
                _BASE_HDR + "912;98;0;00;000;000;000001;0;100;80;0;80;80\n"
            ).encode(),
            "X_Leitband.csv": (
                "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;"
                "Name;Gemeindegröße\n"
                "000;98;0;00;000;000;STADTSTAAT;00\n"
                "000;98;0;00;000;000;STADTSTAAT (912-918);00\n"
                "912;98;0;00;000;000;STADT-MITTE;00\n"
                "912;98;0;00;000;000;STADT (TEIL);00\n"
                "912;98;0;00;000;000;STADT, FREIE;12\n"
            ).encode(),
        },
    )
    reading = read_federal_zip(archive)
    unit = reading.units[0]
    assert _area_name(unit.areas, "state") == "STADTSTAAT"
    assert _area_name(unit.areas, "federal_constituency") == "STADT-MITTE"
    assert _area_name(unit.areas, "municipality") == "STADT, FREIE"


def test_m2_indistinguishable_constituency_rows_stay_none_with_note(make_zip: MakeZip) -> None:
    archive = make_zip(
        "ambig_wk.zip",
        {
            "X_Zweitstimmen.csv": (
                _BASE_HDR + "912;98;0;00;000;000;000001;0;100;80;0;80;80\n"
            ).encode(),
            "X_Leitband.csv": (
                "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;"
                "Name;Gemeindegröße\n"
                "912;98;0;00;000;000;STADT-NORD-A;00\n"
                "912;98;0;00;000;000;STADT-NORD-B;00\n"
            ).encode(),
        },
    )
    reading = read_federal_zip(archive)
    assert _area_name(reading.units[0].areas, "federal_constituency") is None
    assert any(n.code == "ambiguous_leitband_name" for n in reading.notes)


def test_l1_two_unknown_numeric_headings_stop_naming_suspects(make_zip: MakeZip) -> None:
    hdr = _BASE_HDR.replace("ALP", "ALP;BVP;Wahlbeteiligung;Zusammen")
    rows = "".join(
        f"901;99;0;77;0042;042;{i:06d};0;100;{70 + i};0;{70 + i};{50 + i};20;{70 + i};{170 + i}\n"
        for i in range(1, 20)
    )
    archive = make_zip("two_unknown_num.zip", {"X.csv": (hdr + rows).encode()})
    with pytest.raises(UnknownColumnError) as exc_info:
        read_federal_zip(archive)
    msg = str(exc_info.value)
    assert "Wahlbeteiligung" in msg
    assert "Zusammen" in msg


def test_l2_physical_line_numbers_and_quoted_line_break_preserved(make_zip: MakeZip) -> None:
    hdr = _BASE_HDR.replace("ALP", "ALP;Ungekürzte Wahlbezirksbezeichnung")
    body = (
        hdr
        + '901;99;0;77;0042;042;000001;0;100;80;0;80;80;"Schule\nam Markt"\n'
        + "901;99;0;77;0042;042;000002;0;100;80;0;80;80;Rathaus\n"
    )
    archive = make_zip("quoted_nl.zip", {"X.csv": body.encode()})
    reading = read_federal_zip(archive)
    assert reading.units[0].source_ref == "X.csv:line 2"
    assert reading.units[0].printed_name == "Schule\nam Markt"
    assert reading.units[1].source_ref == "X.csv:line 4"
    assert reading.units[1].printed_name == "Rathaus"


def test_l3_damaged_zip_methods_and_fuzz_raise_only_election_file_error(
    tmp_path: Path,
) -> None:
    # 1. Explicit damaged zstd member (method 93) and unsupported compression method (99).
    zp = tmp_path / "method_zstd.zip"
    payload = (_BASE_HDR + "901;99;0;77;0042;042;000001;0;100;80;0;80;80\n").encode()
    with zipfile.ZipFile(zp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("X.csv", payload)
    raw = zp.read_bytes()
    cd_offset = raw.index(b"PK\x01\x02")
    for method in (93, 99):
        mutated = bytearray(raw)
        struct.pack_into("<H", mutated, 8, method)
        struct.pack_into("<H", mutated, cd_offset + 10, method)
        zp.write_bytes(bytes(mutated))
        with pytest.raises(ElectionFileError):
            read_federal_zip(zp)

    # 2. Fixed-seed fuzz loop (400 mutations) staying comfortably inside unit timeout.
    fuzz_zip = tmp_path / "fuzz.zip"
    with zipfile.ZipFile(fuzz_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("X.csv", payload)
        zf.writestr("X_Hinweise.txt", "Bundestagswahl 2025 ä".encode())
    base = fuzz_zip.read_bytes()
    rng = random.Random(1)
    unexpected: dict[str, tuple[str, int]] = {}
    for i in range(400):
        buf = bytearray(base)
        for _ in range(rng.randint(1, 3)):
            buf[rng.randrange(len(buf))] = rng.randrange(256)
        fuzz_zip.write_bytes(bytes(buf))
        try:
            read_federal_zip(fuzz_zip)
        except ElectionFileError:
            pass
        except Exception as exc:  # pragma: no cover - test fails if reached
            unexpected.setdefault(type(exc).__name__, (str(exc)[:80], i))
    assert not unexpected, unexpected


def test_l4_huge_int_json_raises_reading_validation_error() -> None:
    with pytest.raises(ReadingValidationError):
        reading_from_json('{"schema_version": ' + "9" * 5000 + "}")


def test_l5_paired_rows_disagreeing_in_entitled_or_voters_are_noted_verbatim(
    make_zip: MakeZip,
) -> None:
    archive = make_zip(
        "paired_disagree.zip",
        {
            "X_Erststimmen.csv": (_BASE_HDR + "901;99;0;77;0042;042;000001;0;2;1;0;1;1\n").encode(),
            "X_Zweitstimmen.csv": (
                _BASE_HDR + "901;99;0;77;0042;042;000001;0;1;2;0;2;2\n"
            ).encode(),
        },
    )
    reading = read_federal_zip(archive)
    assert len(reading.units) == 1
    first_t = reading.units[0].contests[0].turnout
    second_t = reading.units[0].contests[1].turnout
    assert (first_t.entitled, first_t.voters) == (2, 1)
    assert (second_t.entitled, second_t.voters) == (1, 2)
    mismatch = [n for n in reading.notes if n.code == "paired_turnout_mismatch"]
    assert len(mismatch) == 2
    assert all("X_Erststimmen.csv:line 2" in n.message for n in mismatch)
    assert all("X_Zweitstimmen.csv:line 2" in n.message for n in mismatch)
    ent_note = next(n for n in mismatch if "entitled" in n.message)
    vot_note = next(n for n in mismatch if "voters" in n.message)
    assert "2" in ent_note.message and "1" in ent_note.message
    assert "1" in vot_note.message and "2" in vot_note.message


def test_l6_result_status_preliminary_and_unstated(make_zip: MakeZip) -> None:
    prelim = make_zip(
        "prelim.zip",
        {
            "X.csv": (_BASE_HDR + "901;99;0;77;0042;042;000001;0;100;80;0;80;80\n").encode(),
            "X_Hinweise.txt": "Vorläufiges Ergebnis der Bundestagswahl 2025\n".encode(),
        },
    )
    assert read_federal_zip(prelim).result_status == "preliminary"

    unstated = make_zip(
        "unstated.zip",
        {
            "X.csv": (_BASE_HDR + "901;99;0;77;0042;042;000001;0;100;80;0;80;80\n").encode(),
            "X_Hinweise.txt": b"Hinweise zur Bundestagswahl 2025 ohne Statusangabe\n",
        },
    )
    assert read_federal_zip(unstated).result_status == "unstated"


def test_l6_contradictory_election_kinds_raises_election_file_error(make_zip: MakeZip) -> None:
    archive = make_zip(
        "kind_conflict.zip",
        {
            "X.csv": (
                "Ergebnisse zur Bundestagswahl 2021\n"
                + _BASE_HDR
                + "901;99;0;77;0042;042;000001;0;100;80;0;80;80\n"
            ).encode(),
            "X_Hinweise.txt": b"Hinweise zur Europawahl 2021\n",
        },
    )
    with pytest.raises(ElectionFileError, match="Contradictory election kinds"):
        read_federal_zip(archive)


def test_l6_leitband_region_name_attached(make_zip: MakeZip) -> None:
    archive = make_zip(
        "region_name.zip",
        {
            "X_Zweitstimmen.csv": (
                _BASE_HDR + "901;99;2;77;0042;042;000001;0;100;80;0;80;80\n"
            ).encode(),
            "X_Leitband.csv": (
                "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;"
                "Name;Gemeindegröße\n"
                "000;99;0;00;000;000;TESTLAND;00\n"
                "000;99;2;00;000;000;BEZIRK MITTE;00\n"
                "000;99;2;77;000;000;SEELANDKREIS;00\n"
                "901;99;2;77;0042;042;NEUBURG;09\n"
            ).encode(),
        },
    )
    reading = read_federal_zip(archive)
    assert _area_name(reading.units[0].areas, "region") == "BEZIRK MITTE"


def test_l6_leitband_row_width_mismatch_raises_election_file_error(make_zip: MakeZip) -> None:
    archive = make_zip(
        "bad_lb_width.zip",
        {
            "X_Zweitstimmen.csv": (
                _BASE_HDR + "901;99;0;77;0042;042;000001;0;100;80;0;80;80\n"
            ).encode(),
            "X_Leitband.csv": (
                b"Satzart;Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;Name\n"
                b"60;901;99;0;77;0042;042\n"
            ),
        },
    )
    with pytest.raises(ElectionFileError, match=r"X_Leitband\.csv:line 2"):
        read_federal_zip(archive)


def test_l6_duplicate_structural_column_raises_election_file_error(make_zip: MakeZip) -> None:
    archive = make_zip(
        "dup_col.zip",
        {
            "X.csv": (
                "Land;Land;Regierungsbezirk;Kreis;Gemeinde;Wahlbezirk;Bezirksart;"
                "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP\n"
                "99;99;0;77;042;001;0;100;80;0;80;80\n"
            ).encode()
        },
    )
    with pytest.raises(ElectionFileError, match="Duplicate structural"):
        read_federal_zip(archive)


def test_l6_several_shared_postal_districts_in_one_association_stay_unnamed() -> None:
    rk = RowKey("99", "0", "77", "5103", "001", "901", None, "99077001", "990775103001")
    row = ParsedRow(
        source_ref="X.csv:line 2",
        row_key=rk,
        number="000001",
        unit_kind_code="0",
        municipality_name=None,
        district_name=None,
        merged_code=None,
        contest_results=(),
        notes=(),
    )
    table = ParsedTable(
        member_name="X.csv",
        preamble=(),
        is_municipality_level=False,
        contests=(),
        rows=(row,),
        table_notes=(),
        ballot_box_voters_by_scope={},
        postal_voters_by_scope={},
        has_postal_by_scope=frozenset(),
        joint_postal_keys={},
        joint_postal_members={},
        postal_ags=frozenset(),
        assoc_999_postal_keys={("99", "0", "77", "5103"): ("990775103999", "990775103998")},
    )
    notes: list[ReadingNote] = []
    record_joint_postal_notes([table], notes)
    assert len(notes) == 1
    assert notes[0].code == "joint_postal_district"
    assert "990775103999" not in notes[0].message
    assert "990775103998" not in notes[0].message


def test_l6_host_municipality_sharing_own_postal_district_gets_joint_note(
    make_zip: MakeZip,
) -> None:
    hdr = (
        "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;"
        "Kennziffer Briefwahlzugehörigkeit;Wahlbezirk;Bezirksart;"
        "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP\n"
    )
    archive = make_zip(
        "host_shared.zip",
        {
            "X.csv": (
                hdr
                + "901;99;0;77;0042;042;24;000001;0;300;200;0;200;200\n"
                + "901;99;0;77;0042;042;24;000901;5;0;90;0;90;90\n"
                + "901;99;0;77;0042;099;24;000001;0;150;100;0;100;100\n"
            ).encode()
        },
    )
    reading = read_federal_zip(archive, key="990770042042")
    joint = [n for n in reading.notes if n.code == "joint_postal_district"]
    assert len(joint) == 1
    assert "990770042042" in joint[0].message


def test_l6_total_equal_to_ballot_boxes_with_no_postal_anywhere_stays_unstated(
    make_zip: MakeZip,
) -> None:
    archive = make_zip(
        "no_postal_anywhere.zip",
        {
            "BTW98_Erststimmen_Gemeinden.csv": (
                "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;Bezirksart;"
                "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP\n"
                "901;99;0;77;0042;042;0;450;300;0;300;300\n"
            ).encode(),
            "BTW98_Zweitstimmen_Wahlbezirke.csv": (
                "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;Wahlbezirk;"
                "Bezirksart;Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP\n"
                "901;99;0;77;0042;042;000001;0;450;300;0;300;300\n"
            ).encode(),
        },
    )
    reading = read_federal_zip(archive, key="990770042042")
    assert len(reading.printed_totals) == 1
    assert reading.printed_totals[0].postal_mode is None
    assert any(n.code == "postal_mode_unstated" for n in reading.notes)
