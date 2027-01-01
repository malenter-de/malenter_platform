"""Unit tests for turnout-part checks in ``total_state_workbook`` and ``total_wahlen_sh_csv``."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import openpyxl
import pytest

from election_files import (
    AreaTotals,
    ElectionFileError,
    total_state_workbook,
    total_wahlen_sh_csv,
)

pytestmark = pytest.mark.unit


def _write_xlsx(path: Path, rows: list[list[Any]], *, sheet_name: str = "Tabelle1") -> Path:
    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = sheet_name
    for row in rows:
        ws.append(row)
    wb.save(path)
    return path


def _make_companion(path: Path) -> Path:
    return _write_xlsx(
        path,
        [
            ["Landtagswahl 2020", "", "", "", ""],
            ["ALP", "BLP", "Einzelbewerber:in", "ALP", "BLP"],
            ["D1", "D2", "D3", "F1", "F2"],
        ],
        sheet_name="Feldbezeichnungen",
    )


def _basis_map(totals: AreaTotals, contest_kind: str) -> dict[str, Any]:
    ct = next(c for c in totals.totals if c.contest_kind == contest_kind)
    return {b.basis: b for b in ct.bases}


def test_state_totals_check_entitled_and_voters_against_printed_parts(tmp_path: Path) -> None:
    """Printed entitled and voters totals are checked against parts; postal zero-parts pass."""
    wb_parts_headers: list[list[Any]] = [
        ["Landtagswahl am 14.05.2020 - Endgültiges Ergebnis"],
        [
            "Landesschlüssel",
            "Statistische Kennziffer",
            "Gemeindename",
            "Ohne Wahlschein",
            "Mit Wahlschein",
            "Nach § 25",
            "Wahlberechtigte insgesamt",
            "Ohne Wahlschein Wähler",
            "Mit Wahlschein Urne",
            "Briefwähler",
            "Wähler insgesamt",
            "Ungültige Erststimmen",
            "Gültige Erststimmen",
            "ALP Erststimmen",
            "BLP Erststimmen",
        ],
        ["", "", "", "A1", "A2", "A3", "A", "B1", "B2a", "B2b", "B", "C", "D", "D1", "D2"],
    ]

    wb_bad_a = _write_xlsx(
        tmp_path / "wb_bad_a.xlsx",
        [
            *wb_parts_headers,
            ["910", "11001001", "Nordstadt", 160, 40, 0, 2000, 100, 2, 18, 120, 0, 120, 70, 50],
            ["910", "12002001", "Osthausen", 160, 40, 0, 200, 100, 2, 18, 120, 0, 120, 70, 50],
        ],
    )
    with pytest.raises(
        ElectionFileError, match="Entitled parts sum to 200, printed entitled is 2000"
    ):
        total_state_workbook(wb_bad_a)

    wb_bad_b = _write_xlsx(
        tmp_path / "wb_bad_b.xlsx",
        [
            *wb_parts_headers,
            ["910", "11001001", "Nordstadt", 160, 40, 0, 200, 100, 2, 18, 150, 0, 150, 80, 70],
            ["910", "12002001", "Osthausen", 160, 40, 0, 200, 100, 2, 18, 120, 0, 120, 70, 50],
        ],
    )
    with pytest.raises(ElectionFileError, match="Voter parts sum to 120, printed voters is 150"):
        total_state_workbook(wb_bad_b)

    wb_postal_zero = _write_xlsx(
        tmp_path / "wb_postal_zero.xlsx",
        [
            *wb_parts_headers,
            ["910", "11001001", "Nordstadt", 160, 40, 0, 200, 98, 2, 0, 100, 0, 100, 60, 40],
            ["910", "11901001", "Nordstadt BW", 0, 0, 0, 0, 0, 0, 0, 35, 0, 35, 20, 15],
            ["910", "12002001", "Osthausen", 160, 40, 0, 200, 98, 2, 0, 100, 0, 100, 55, 45],
            ["910", "12901001", "Osthausen BW", 0, 0, 0, 0, 0, 0, 0, 30, 0, 30, 15, 15],
        ],
    )
    tot_wb = total_state_workbook(wb_postal_zero)
    assert _basis_map(tot_wb, "single")["all"].voters == 265

    comp = _make_companion(tmp_path / "comp_parts.xlsx")
    hdr_parts = (
        "Gemeinde/Amt Nr.;Wahlbezirk Nr.;Wahlbezirksart;Gemeinde;"
        "Wahlberechtigte gesamt (A);Wahlberechtigte ohne Wahlschein (A1);"
        "Wahlberechtigte mit Wahlschein (A2);Wahlberechtigte nicht im WVZ (A3);"
        "Waehlende gesamt (B);"
        "Urnenwaehlende laut Stimmabgabevermerk im Waehlerverzeichnis (B1);"
        "Urnenwaehlende mit Wahlschein (B2a);Briefwaehlende (B2b);"
        "Direktstimmen ungueltige (C);Direktstimmen gueltige (D);D1;D2;"
        "Listenstimmen ungueltige (E);Listenstimmen gueltige (F);F1;F2"
    )
    p_csv_bad_a = tmp_path / "csv_bad_a.csv"
    p_csv_bad_a.write_text(
        "\n".join(
            [
                hdr_parts,
                "910110001001;11001001;STIMMBEZIRK;Nordstadt;2000;160;40;0;100;98;2;0;0;100;60;40;0;100;58;42",
                "910120002002;12002001;STIMMBEZIRK;Osthausen;200;160;40;0;100;98;2;0;0;100;60;40;0;100;58;42",
            ]
        ),
        encoding="utf-8",
    )
    with pytest.raises(
        ElectionFileError, match="Entitled parts sum to 200, printed entitled is 2000"
    ):
        total_wahlen_sh_csv(p_csv_bad_a, companion=comp)

    p_csv_bad_b = tmp_path / "csv_bad_b.csv"
    p_csv_bad_b.write_text(
        "\n".join(
            [
                hdr_parts,
                "910110001001;11001001;STIMMBEZIRK;Nordstadt;200;160;40;0;130;98;2;0;0;130;70;60;0;130;68;62",
                "910120002002;12002001;STIMMBEZIRK;Osthausen;200;160;40;0;100;98;2;0;0;100;60;40;0;100;58;42",
            ]
        ),
        encoding="utf-8",
    )
    with pytest.raises(ElectionFileError, match="Voter parts sum to 100, printed voters is 130"):
        total_wahlen_sh_csv(p_csv_bad_b, companion=comp)

    p_csv_postal_zero = tmp_path / "csv_postal_zero.csv"
    p_csv_postal_zero.write_text(
        "\n".join(
            [
                hdr_parts,
                "910110001001;11001001;STIMMBEZIRK;Nordstadt;200;160;40;0;100;98;2;0;0;100;60;40;0;100;58;42",
                "910110001001;11001901;BRIEFWAHLBEZIRK;Nordstadt;0;0;0;0;35;0;0;0;0;35;20;15;0;35;19;16",
                "910120002002;12002001;STIMMBEZIRK;Osthausen;200;160;40;0;100;98;2;0;0;100;55;45;0;100;54;46",
                "910120002002;12002901;BRIEFWAHLBEZIRK;Osthausen;0;0;0;0;30;0;0;0;0;30;15;15;0;30;14;16",
            ]
        ),
        encoding="utf-8",
    )
    tot_csv = total_wahlen_sh_csv(p_csv_postal_zero, companion=comp)
    assert _basis_map(tot_csv, "second_vote")["all"].voters == 265
