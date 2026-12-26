"""Integration tests covering every review finding M1-M5 and L1-L8."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from election_files import (
    ElectionFileError,
    Turnout,
    read_federal_zip,
    reading_from_json,
    reading_to_json,
)

pytestmark = pytest.mark.integration

INVENTED_ARS = "990770042042"
MISSING_ARS = "990770999888"
MakeZip = Callable[[str, dict[str, bytes]], Path]


def test_m1_first_vote_total_never_guesses_postal_mode(make_zip: MakeZip) -> None:
    # Municipality 042 has total=1093 > ballot_boxes=1013 with postal votes in a joint 999 row:
    # file does not prove included vs excluded under its key -> postal_mode=None + note.
    # Municipality 043 has total=300 == ballot_boxes=300 while second file ALSO has postal=50:
    # total equals ballot boxes alone with postal elsewhere -> postal_mode='excluded' (not 'included').
    erst = (
        "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;Bezirksart;"
        "Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP;BVP\n"
        "901;99;0;77;0303;042;0;1344;1093;3;1090;600;490\n"
        "901;99;0;77;0303;043;0;450;300;0;300;160;140\n"
    ).encode("utf-8-sig")
    zweit = (
        "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;Wahlbezirk;"
        "Bezirksart;Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP;BVP\n"
        "901;99;0;77;0303;042;000001;0;752;578;2;576;300;276\n"
        "901;99;0;77;0303;042;000002;0;592;435;1;434;230;204\n"
        "901;99;0;77;0303;999;000901;5;0;651;1;650;350;300\n"
        "901;99;0;77;0303;043;000001;0;450;300;0;300;160;140\n"
        "901;99;0;77;0303;043;000901;5;0;50;0;50;30;20\n"
    ).encode("utf-8-sig")
    archive = make_zip(
        "m1_modes.zip",
        {
            "BTW98_Erststimmen_Gemeinden.csv": erst,
            "BTW98_Zweitstimmen_Wahlbezirke.csv": zweit,
        },
    )

    r_042 = read_federal_zip(archive, key="990770303042")
    assert len(r_042.printed_totals) == 1
    assert r_042.printed_totals[0].kind == "total"
    assert r_042.printed_totals[0].postal_mode is None
    assert any(n.code == "postal_mode_unstated" for n in r_042.notes)

    r_043 = read_federal_zip(archive, key="990770303043")
    assert len(r_043.printed_totals) == 1
    assert r_043.printed_totals[0].kind == "total"
    assert r_043.printed_totals[0].postal_mode == "excluded"


def test_m2_and_m5_and_l6_2021_ez_merged_box_joint_postal_and_repeat_status(
    form_2021_ez_zip: Path,
) -> None:
    reading = read_federal_zip(form_2021_ez_zip, key=INVENTED_ARS)

    # M5: E_/Z_ combined form read cleanly to the end.
    assert reading.election.kind == "federal"
    assert reading.election.year == 2021
    assert [(c.kind, c.position) for c in reading.contests] == [
        ("first_vote", 1),
        ("second_vote", 2),
    ]
    assert [o.printed_name for o in reading.contests[0].options] == ["ALP", "BVP", "Übrige"]
    assert [o.printed_name for o in reading.contests[1].options] == ["ALP", "BVP"]
    assert len(reading.units) == 2

    # M3: assert full Turnout on both a ballot-box row and the joint postal row.
    u_0013 = next(u for u in reading.units if u.number == "0013")
    assert u_0013.contests[0].turnout == Turnout(
        entitled=420,
        entitled_without_card=336,
        entitled_with_card=80,
        entitled_added=4,
        voters=290,
        voters_with_card=17,
        invalid=2,
        valid=288,
    )
    assert u_0013.contests[1].turnout == Turnout(
        entitled=420,
        entitled_without_card=336,
        entitled_with_card=80,
        entitled_added=4,
        voters=290,
        voters_with_card=17,
        invalid=1,
        valid=289,
    )
    all_2021 = read_federal_zip(form_2021_ez_zip, key=None)
    u_903 = next(u for u in all_2021.units if u.number == "903")
    assert u_903.contests[0].turnout == Turnout(
        entitled=0,
        entitled_without_card=0,
        entitled_with_card=0,
        entitled_added=0,
        voters=120,
        voters_with_card=120,
        invalid=1,
        valid=119,
    )
    assert u_903.contests[1].turnout == Turnout(
        entitled=0,
        entitled_without_card=0,
        entitled_with_card=0,
        entitled_added=0,
        voters=120,
        voters_with_card=120,
        invalid=3,
        valid=117,
    )

    # M2: zeroed ballot box 0006 gets merged_ballot_box note naming receiving unit 0013.
    merged_notes = [n for n in reading.notes if n.code == "merged_ballot_box"]
    assert len(merged_notes) == 1
    assert "0006" in merged_notes[0].message
    assert "0013" in merged_notes[0].message
    assert "901a" in merged_notes[0].message

    # M2: municipality 990770042042 gets joint_postal_district note naming 990771124924.
    joint_notes = [n for n in reading.notes if n.code == "joint_postal_district"]
    assert len(joint_notes) == 1
    assert "990771124924" in joint_notes[0].message
    assert "24" in joint_notes[0].message

    # L6: repeat mentioned in description leaves status 'unstated' with a note.
    assert reading.result_status == "unstated"
    assert any(n.code == "partial_repeat_election" for n in reading.notes)

    assert reading_from_json(reading_to_json(reading)) == reading


def test_m5_and_l8_two_file_pairing_preserves_order_unpaired_and_deduplicates_notes(
    form_two_file_paired_zip: Path,
) -> None:
    reading = read_federal_zip(form_two_file_paired_zip, key=INVENTED_ARS)

    assert [(c.kind, c.position) for c in reading.contests] == [
        ("first_vote", 1),
        ("second_vote", 2),
    ]

    # Repeated 000010 rows stay in 1st-with-1st / 2nd-with-2nd order (not reversed).
    tens = [u for u in reading.units if u.number == "000010"]
    assert len(tens) == 2
    assert tens[0].contests[0].turnout.entitled == 300
    assert tens[0].contests[1].turnout.entitled == 300
    assert tens[0].contests[1].turnout.valid == 207
    assert tens[1].contests[0].turnout.entitled == 250
    assert tens[1].contests[1].turnout.entitled == 250
    assert tens[1].contests[1].turnout.valid == 168

    # Unpaired rows from both files are preserved with unpaired_contest_row notes.
    by_num = {u.number: u for u in reading.units if u.number in {"000099", "000088"}}
    assert [c.contest_kind for c in by_num["000099"].contests] == ["first_vote"]
    assert [c.contest_kind for c in by_num["000088"].contests] == ["second_vote"]
    unpaired_notes = [n for n in reading.notes if n.code == "unpaired_contest_row"]
    assert len(unpaired_notes) == 2

    # L8: Bezirksart '6' note on paired unit 000060 appears ONCE, not twice.
    special_notes = [n for n in reading.notes if n.code == "special_district"]
    assert len(special_notes) == 1
    assert "000060" in special_notes[0].message

    assert reading_from_json(reading_to_json(reading)) == reading


def test_l1_key_not_in_file_adds_note(form_2025_zip: Path) -> None:
    reading = read_federal_zip(form_2025_zip, key=MISSING_ARS)
    assert reading.units == ()
    assert reading.printed_totals == ()
    assert any(n.code == "key_not_found" and MISSING_ARS in n.message for n in reading.notes)


def test_l2_damaged_zip_raises_election_file_error(tmp_path: Path) -> None:
    broken = tmp_path / "damaged.zip"
    broken.write_bytes(b"PK\x03\x04truncated")
    with pytest.raises(ElectionFileError, match=r"damaged\.zip"):
        read_federal_zip(broken)


def test_l3_federal_zip_header_only_csv_is_refused(make_zip: MakeZip) -> None:
    """L3: a federal ZIP whose result CSV ends after headings must raise ElectionFileError."""
    header_only = (
        "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;"
        "Wahlbezirk;Bezirksart;Wahlberechtigte (A);Wähler (B);Ungültig;Gültig;ALP;BVP\n"
    ).encode("utf-8-sig")
    archive = make_zip("header_only_btw.zip", {"btw25_wbz_ergebnisse.csv": header_only})

    with pytest.raises(ElectionFileError, match=r"btw25_wbz_ergebnisse\.csv.*no data rows"):
        read_federal_zip(archive, key=None)

    with pytest.raises(ElectionFileError, match=r"btw25_wbz_ergebnisse\.csv.*no data rows"):
        read_federal_zip(archive, key=INVENTED_ARS)
