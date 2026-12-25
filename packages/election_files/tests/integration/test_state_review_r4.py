"""Regression tests for independent review run 2 findings (H1, M1, L2, L3, L4, L6)."""

from __future__ import annotations

from pathlib import Path

import pytest

from election_files import ElectionFileError, read_election_file

from ._xlsx_helper import write_minimal_xlsx

pytestmark = pytest.mark.integration

_COMP_HEADER = [
    "Gemeinde",
    "Regionalschlüssel",
    "Feld",
    "Wahlvorschlag Kurzbezeichnung",
    "Wahlvorschlag Langbezeichnung",
    "Name Einzelbewerberin bzw. -bewerber",
]
_GW_CSV_HEADER = (
    "Gemeinde;Wahlkreisnummer;Erfassungsgebietsnummer;Erfassungsgebietsart;"
    "Wahlberechtigte gesamt (A);Wahlberechtigte ohne Wahlschein (A1);"
    "Wahlberechtigte mit Wahlschein (A2);Waehlende gesamt (B);"
    "Briefwaehlende mit Wahlschein in Urnenwahllokal;"
    "Stimmen ungueltige (C);Stimmen gueltige (D);D1;D18\n"
)


def test_code_shared_by_two_independents_is_not_given_to_the_last(tmp_path: Path) -> None:
    """Reproduce H1: repeated candidate code becomes one group naming all candidates + note."""
    comp = write_minimal_xlsx(
        tmp_path / "gemeindewahl_comp.xlsx",
        [
            (
                "Seelandkreis",
                [
                    _COMP_HEADER,
                    ["Neuburg", "990770042042", "D1", "ALP", "Allgemeine Liste", ""],
                    ["", "", "D18", "", "Einzelbewerber", "Brandt, Lena"],
                    ["", "", "D18", "", "Einzelbewerber", "Voss, Kim"],
                ],
                None,
                None,
            )
        ],
    )
    csv_path = tmp_path / "gw.csv"
    csv_path.write_text(
        _GW_CSV_HEADER
        + "990770042042;99077004204201;77042001;STIMMBEZIRK;400;350;50;200;45;5;195;100;95\n",
        encoding="utf-8",
    )

    reading = read_election_file(csv_path, key="990770042042", companion=comp)
    opt = next(o for o in reading.contests[0].options if o.source_column == "D18")
    assert opt.kind == "group"
    assert opt.printed_name == "Brandt, Lena; Voss, Kim"
    shared_notes = [n for n in reading.notes if n.code == "shared_option_code"]
    assert len(shared_notes) == 1
    assert "D18" in shared_notes[0].message
    assert "Brandt, Lena" in shared_notes[0].message and "Voss, Kim" in shared_notes[0].message


def test_repeated_code_with_mixed_kinds_or_duplicate_party_is_refused(tmp_path: Path) -> None:
    """Reproduce H1: repeated code with mixed kinds or duplicate party must fail cleanly."""
    csv_path = tmp_path / "gw.csv"
    csv_path.write_text(
        _GW_CSV_HEADER
        + "990770042042;99077004204201;77042001;STIMMBEZIRK;400;350;50;200;45;5;195;100;95\n",
        encoding="utf-8",
    )

    mixed_comp = write_minimal_xlsx(
        tmp_path / "mixed_comp.xlsx",
        [
            (
                "Seelandkreis",
                [
                    _COMP_HEADER,
                    ["Neuburg", "990770042042", "D1", "ALP", "Allgemeine Liste", ""],
                    ["", "", "D18", "BVP", "Bürgerliste", ""],
                    ["", "", "D18", "", "Einzelbewerber", "Voss, Kim"],
                ],
                None,
                None,
            )
        ],
    )
    with pytest.raises(ElectionFileError, match=r"D18.*mixed_comp\.xlsx|mixed_comp\.xlsx.*D18"):
        read_election_file(csv_path, key="990770042042", companion=mixed_comp)

    dup_party_comp = write_minimal_xlsx(
        tmp_path / "dup_party_comp.xlsx",
        [
            (
                "Seelandkreis",
                [
                    _COMP_HEADER,
                    ["Neuburg", "990770042042", "D1", "ALP", "Allgemeine Liste", ""],
                    ["", "", "D1", "BVP", "Bürgerliste", ""],
                    ["", "", "D18", "", "Einzelbewerber", "Voss, Kim"],
                ],
                None,
                None,
            )
        ],
    )
    with pytest.raises(
        ElectionFileError, match=r"D1.*dup_party_comp\.xlsx|dup_party_comp\.xlsx.*D1"
    ):
        read_election_file(csv_path, key="990770042042", companion=dup_party_comp)
