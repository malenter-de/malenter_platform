"""Unit tests checking that every registered reader and totals reader populates ``note.contest``."""

from __future__ import annotations

import json
import re
import zipfile
from pathlib import Path

import pytest
from openpyxl import Workbook

from election_files import (
    ReadingNote,
    all_formats,
    read_federal_kerg_zip,
    read_federal_zip,
    read_html_table,
    read_municipal_table,
    read_pcwahl_html,
    read_pcwahl_js,
    read_pdf_table,
    read_report_transcription,
    read_state_workbook,
    read_wahlen_sh_csv,
    total_federal_kerg_zip,
    total_federal_zip,
    total_report_transcription,
    total_state_workbook,
    total_wahlen_sh_csv,
)

from .._pdf_builder import PdfPageSpec, build_pdf_bytes

pytestmark = pytest.mark.unit


def _write_zip(path: Path, member: str, text: str) -> None:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(member, text.encode("utf-8"))


def _build_minimal_gridded_pdf() -> bytes:
    """Build a minimal synthetic gridded PDF table accepted by ``read_pdf_table``."""
    page = PdfPageSpec(width=842.0, height=595.0)
    for x in (20.0, 50.0, 170.0, 230.0, 290.0, 360.0, 420.0, 480.0, 540.0, 600.0):
        page.add_line(x, 300.0, x, 530.0)
    for x, txt in (
        (175.0, "Wahlb."),
        (235.0, "Wähler"),
        (295.0, "gemäß"),
        (365.0, "Ungült."),
        (425.0, "Gültige"),
        (485.0, "ALP"),
        (545.0, "BVP"),
    ):
        page.add_text(x, 510.0, txt, size=9.0)
    for x, txt in (
        (25.0, "Nr"),
        (55.0, "Bereich"),
        (175.0, "A"),
        (235.0, "B"),
        (295.0, "B1+B2b"),
        (365.0, "C"),
        (425.0, "D"),
        (485.0, "D1"),
        (545.0, "D2"),
    ):
        page.add_text(x, 495.0, txt, size=9.0)
    for x, txt in (
        (28.0, "1"),
        (55.0, "Rathaus"),
        (185.0, "200"),
        (245.0, "100"),
        (305.0, "100"),
        (375.0, "4"),
        (435.0, "96"),
        (495.0, "60"),
        (555.0, "36"),
    ):
        page.add_text(x, 475.0, txt, size=9.0)
    for x, txt in (
        (55.0, "Gesamt"),
        (185.0, "200"),
        (245.0, "100"),
        (305.0, "100"),
        (375.0, "4"),
        (435.0, "96"),
        (495.0, "60"),
        (555.0, "36"),
    ):
        page.add_text(x, 440.0, txt, size=9.0)
    return build_pdf_bytes([page])


def _write_minimal_report_transcription(path: Path) -> Path:
    payload = {
        "schema_version": 1,
        "format": "report_transcription",
        "report": {
            "file": "B_VII_2_5_1989.pdf",
            "sha256": "a" * 64,
            "title": "Landtagswahl 1989 in Musterland",
            "publisher": "Statistisches Landesamt Musterland",
            "table": "6. Ergebnisse in den Gemeinden",
            "pdf_pages": [42],
            "printed_pages": ["40"],
            "pdf_page_count": 80,
        },
        "election": {
            "kind": "state",
            "election_date": "1989-05-14",
            "year": 1989,
            "round": 1,
            "result_status": "final",
        },
        "evidence": {
            "postal": {
                "basis": "included",
                "pdf_page": 4,
                "printed_page": "4",
                "quote": "Briefwähler sind im Gemeindeergebnis enthalten.",
                "reason": "Report note p. 4 confirms postal votes are included.",
            }
        },
        "contests": [
            {
                "kind": "single",
                "position": 1,
                "headings": [
                    {"column": "Wahlberechtigte", "role": "entitled"},
                    {"column": "Wähler", "role": "voters"},
                    {"column": "Ungültige", "role": "invalid"},
                    {"column": "Gültige", "role": "valid"},
                    {"column": "ALP", "role": "option", "option_kind": "list"},
                    {"column": "BLP", "role": "option", "option_kind": "list"},
                ],
                "rows": [
                    {
                        "row_kind": "municipality_total",
                        "area_key": "910110001001",
                        "printed_key": "11 001",
                        "printed_name": "Musterstadt",
                        "postal_mode": "included",
                        "pdf_pages": [42],
                        "printed_pages": ["40"],
                        "table": "6. Ergebnisse in den Gemeinden",
                        "counts": {
                            "Wahlberechtigte": 1000,
                            "Wähler": 800,
                            "Ungültige": 20,
                            "Gültige": 780,
                            "ALP": 400,
                            "BLP": 380,
                        },
                        "printed_percents": {
                            "Wähler": "80,0",
                            "Ungültige": "2,5",
                            "ALP": "51,3",
                            "BLP": "48,7",
                        },
                        "remarks": [],
                    }
                ],
            }
        ],
        "reference_tables": [
            {
                "area_key": "910000000000",
                "printed_name": "Musterland",
                "contest_kind": "single",
                "contest_position": 1,
                "postal_mode": "included",
                "table": "1. Landesergebnis",
                "pdf_pages": [5],
                "printed_pages": ["5"],
                "headings": [
                    {"column": "Wahlberechtigte", "role": "entitled"},
                    {"column": "Wähler", "role": "voters"},
                    {"column": "Ungültige", "role": "invalid"},
                    {"column": "Gültige", "role": "valid"},
                    {"column": "ALP", "role": "option", "option_kind": "list"},
                    {"column": "BLP", "role": "option", "option_kind": "list"},
                ],
                "counts": {
                    "Wahlberechtigte": 50000,
                    "Wähler": 40000,
                    "Ungültige": 400,
                    "Gültige": 39600,
                    "ALP": 20000,
                    "BLP": 19600,
                },
                "printed_percents": {
                    "Wähler": "80,0",
                    "Ungültige": "1,0",
                    "Gültige": "99,0",
                    "ALP": "50,5",
                    "BLP": "49,5",
                },
                "remarks": [],
            }
        ],
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def test_area_totals_per_contest_notes_populate_contest_field(tmp_path: Path) -> None:
    """Area-totals notes naming a contest carry it in ``note.contest``."""
    fed_zip = tmp_path / "fed_totals_missing.zip"
    _write_zip(
        fed_zip,
        "btw21_wbz_ergebnisse.csv",
        "\n".join(
            [
                "Bundestagswahl 2021",
                "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;"
                "Wahlbezirk;Bezirksart;Wahlberechtigte (A);Wähler (B);"
                "Ungültige - Erststimmen;Gültige - Erststimmen;"
                "CDU - Erststimmen;SPD - Erststimmen;"
                "Ungültige - Zweitstimmen;Gültige - Zweitstimmen;"
                "CDU - Zweitstimmen;SPD - Zweitstimmen;FDP - Zweitstimmen",
                # Row 1: blank first-vote SPD verified zero (CDU == valid); blank second-vote FDP.
                "52;03;1;59;0016;016;001;0;200;100;2;98;98;;2;98;60;38;",
                # Row 2: blank entitled (missing_turnout_figure), blank first-vote SPD where
                # CDU (60) != valid (90) (missing_option_votes), blank second-vote FDP (empty_option_column).
                "52;03;1;59;0016;016;002;0;;100;10;90;60;;2;98;50;48;",
            ]
        ),
    )
    totals = total_federal_zip(fed_zip)
    by_code: dict[str, list[ReadingNote]] = {}
    for note in totals.notes:
        by_code.setdefault(note.code, []).append(note)

    for code in (
        "empty_option_column",
        "empty_option_cell_verified_zero",
        "missing_option_votes",
        "missing_turnout_figure",
    ):
        assert code in by_code, f"Expected note {code!r} in {[n.code for n in totals.notes]}"
        for note in by_code[code]:
            assert note.contest in {"first_vote", "second_vote"}, (
                f"Expected contest on {code!r} note {note.message!r}, got {note.contest!r}"
            )


def test_every_registered_reader_and_totals_reader_populates_named_contest(
    tmp_path: Path,
) -> None:
    """Every registered format's reader and totals reader sets ``note.contest`` whenever its message names one."""
    contest_token_re = re.compile(r"\b(first_vote|second_vote|single|question)\b")

    def _assert_named_contests_populated(notes: tuple[ReadingNote, ...], label: str) -> None:
        for note in notes:
            if contest_token_re.search(note.message):
                assert note.contest is not None, (
                    f"{label}: note {note.code!r} names a contest in message {note.message!r} "
                    "but left note.contest=None"
                )

    reader_notes: dict[str, tuple[ReadingNote, ...]] = {}
    totals_notes: dict[str, tuple[ReadingNote, ...]] = {}

    # wahlen_sh_csv + total_wahlen_sh_csv
    comp = Workbook()
    cws = comp.active
    assert cws is not None
    cws.title = "Feldbezeichnungen"
    cws.append(["Landtagswahl 2022 in Testland"])
    cws.append(["Wahlkreis", "D1", "D2", "F1", "F2"])
    cws.append(["1", "ALP", "BET", "ALP", "BET"])
    comp_path = tmp_path / "comp_empty.xlsx"
    comp.save(comp_path)

    csv_path = tmp_path / "portal_empty_cols.csv"
    csv_path.write_text(
        "\n".join(
            [
                "Wahlkreis;Wahlbezirk;Wahlbezirksart;Wahlberechtigte gesamt (A);"
                "Waehlende gesamt (B);Direktstimmen ungueltige (C);Direktstimmen gueltige (D);"
                "D1;D2;D3;Listenstimmen ungueltige (E);Listenstimmen gueltige (F);F1;F2;F3",
                "1;77042001;STIMMBEZIRK;200;100;2;98;98;;;2;98;98;;",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    csv_reading = read_wahlen_sh_csv(
        csv_path, companion=comp_path, state_prefix="990", key="99077042"
    )
    empty_notes = [n for n in csv_reading.notes if n.code == "empty_option_column"]
    unmapped_notes = [n for n in csv_reading.notes if n.code == "unmapped_empty_code_column"]
    assert {n.contest for n in empty_notes} == {"first_vote", "second_vote"}
    assert {n.contest for n in unmapped_notes} == {"first_vote", "second_vote"}
    reader_notes["wahlen_sh_csv"] = csv_reading.notes

    gcomp = Workbook()
    gws = gcomp.active
    assert gws is not None
    gws.title = "Feldbezeichnungen"
    gws.append(["Europawahl 2024 in Testland"])
    gws.append(["ALP", "BET"])
    gws.append(["D1", "D2"])
    gcomp_path = tmp_path / "comp_global.xlsx"
    gcomp.save(gcomp_path)

    gcsv_path = tmp_path / "portal_global_empty.csv"
    gcsv_path.write_text(
        "\n".join(
            [
                "Wahlbezirk;Wahlbezirksart;Wahlberechtigte gesamt (A);"
                "Waehlende gesamt (B);Stimmen ungueltige (C);Stimmen gueltige (D);D1;D2;D3",
                "77042001;STIMMBEZIRK;200;100;2;98;98;;",
                "78043001;STIMMBEZIRK;150;80;0;80;80;;",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    totals_csv = total_wahlen_sh_csv(gcsv_path, companion=gcomp_path, state_prefix="990")
    totals_unmapped = [n for n in totals_csv.notes if n.code == "unmapped_empty_code_column"]
    assert [n.contest for n in totals_unmapped] == ["single"]
    totals_notes["wahlen_sh_csv"] = totals_csv.notes

    # federal_zip + total_federal_zip
    fed_zip = tmp_path / "fed_check.zip"
    _write_zip(
        fed_zip,
        "btw21_wbz_ergebnisse.csv",
        "\n".join(
            [
                "Bundestagswahl 2021",
                "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;"
                "Wahlbezirk;Bezirksart;Wahlberechtigte (A);Wähler (B);"
                "Ungültige - Erststimmen;Gültige - Erststimmen;CDU - Erststimmen;SPD - Erststimmen;"
                "Ungültige - Zweitstimmen;Gültige - Zweitstimmen;CDU - Zweitstimmen;SPD - Zweitstimmen",
                "52;03;1;59;0016;016;001;0;200;100;2;98;98;;2;98;60;38",
                "52;03;1;59;0016;016;002;0;;100;10;90;60;;2;98;50;48",
            ]
        ),
    )
    reader_notes["federal_zip"] = read_federal_zip(fed_zip, key="031590016016").notes
    totals_notes["federal_zip"] = total_federal_zip(fed_zip).notes

    # state_workbook + total_state_workbook
    sw_wb = Workbook()
    sw_ws = sw_wb.active
    assert sw_ws is not None
    sw_ws.title = "Daten"
    sw_ws.append(["Landtagswahl in Testland 2017"])
    sw_ws.append(
        [
            "Statistische Kennziffer",
            "Gemeindename",
            "Wahlberechtigte insgesamt",
            "Wähler insgesamt",
            "Ungültige Stimmen",
            "Gültige Stimmen",
            "ALP",
            "BET",
        ]
    )
    sw_ws.append(["", "", "A", "B", "C", "D", "D1", "D2"])
    sw_ws.append(["77042001", "Musterdorf", 200, 100, 2, 98, 98, None])
    sw_ws.append(["78043001", "Nachbardorf", 150, 80, 0, 80, 50, 30])
    sw_path = tmp_path / "sw_check.xlsx"
    sw_wb.save(sw_path)
    reader_notes["state_workbook"] = read_state_workbook(sw_path, state_prefix="990").notes
    totals_notes["state_workbook"] = total_state_workbook(sw_path, state_prefix="990").notes

    # municipal_table
    mt_wb = Workbook()
    mt_ws = mt_wb.active
    assert mt_ws is not None
    mt_ws.title = "Tabelle1"
    mt_ws.append(["Kommunalwahl 2018"])
    mt_ws.append(["Endgültige Ergebnisse der Gemeindewahlen"])
    mt_ws.append([])
    mt_ws.append(["", "", "", "", "", "", "", "", "", "", "", "", "", 1, "CDU", "Partei"])
    mt_ws.append(
        [
            "Lfd. Nr",
            "Ämterschlüssel",
            "Gemeinde / Amt",
            "Gemeindekennziffer",
            "Gemeindename",
            "Regulär zu vergebende Sitze nach § 8 GKWG",
            "Tatsächlich vergebene Sitze",
            "Gemeindegrößenklasse",
            "Wahlberechtigte",
            "Wähler insgesamt",
            "darunter Briefwähler",
            "ungültige Stimmen",
            "gültige Stimmen",
            "Stimmen",
            "Mandate Frauen",
            "Mandate Männer",
        ]
    )
    mt_ws.append(
        [
            1,
            7705,
            "Musterdorf",
            99077042,
            "Musterdorf",
            11,
            11,
            "bis 10.000",
            200,
            100,
            20,
            2,
            98,
            98,
            5,
            6,
        ]
    )
    mt_path = tmp_path / "mt_check.xlsx"
    mt_wb.save(mt_path)
    reader_notes["municipal_table"] = read_municipal_table(mt_path).notes

    # pcwahl_js
    pc_js = tmp_path / "pc_check.js"
    pc_js.write_text(
        "var titel = 'Landtagswahl 2012'; var gemeinde = 'Musterhausen'; var stand = 'Endergebnis';"
        "var banz = 1; var panz = 2; var beznamen = new Array('001 Nord');"
        "var pnamen = new Array('CDU', 'SPD'); var erg = new Array(80, -1, 79, 100);\n",
        encoding="utf-8",
    )
    reader_notes["pcwahl_js"] = read_pcwahl_js(
        pc_js, key="031590016016", area_name="Musterhausen"
    ).notes

    # pcwahl_html
    pc_html = tmp_path / "pc_check.html"
    pc_html.write_text(
        "<html><head><title>Landtagswahl 2012</title></head><body><script>"
        "var titel = 'Landtagswahl 2012'; var gemeinde = 'Musterhausen'; var stand = 'Endergebnis';"
        "var banz = 1; var panz = 1; var beznamen = new Array('001 Nord');"
        "var pnamen = new Array('CDU'); var erg = new Array(80, 80, 100);"
        "</script></body></html>",
        encoding="utf-8",
    )
    reader_notes["pcwahl_html"] = read_pcwahl_html(
        pc_html, key="031590016016", area_name="Musterhausen"
    ).notes

    # html_table
    html_tbl = tmp_path / "tbl_check.html"
    html_tbl.write_text(
        """<html><body>
        <h1>Gemeindewahl 2008 Musterhausen</h1>
        <p>Endergebnis</p>
        <table>
            <tr><th>Partei</th><th>Stimmen</th><th>Anteil</th></tr>
            <tr><td>Wahlberechtigte</td><td>100</td><td></td></tr>
            <tr><td>Wähler</td><td>50</td><td>50,0 %</td></tr>
            <tr><td>Ungültige Stimmen</td><td>2</td><td></td></tr>
            <tr><td>Gültige Stimmen</td><td>48</td><td></td></tr>
            <tr><td>CDU</td><td>49</td><td></td></tr>
            <tr><td>SPD</td><td>-1</td><td></td></tr>
        </table></body></html>""",
        encoding="utf-8",
    )
    reader_notes["html_table"] = read_html_table(
        html_tbl, key="031590016016", area_name="Musterhausen"
    ).notes

    # pdf_table
    pdf_path = tmp_path / "pdf_check.pdf"
    pdf_path.write_bytes(_build_minimal_gridded_pdf())
    reader_notes["pdf_table"] = read_pdf_table(
        pdf_path, key="990770042042", area_name="Musterhausen"
    ).notes

    # report_transcription + total_report_transcription
    rep_path = _write_minimal_report_transcription(tmp_path / "rep_check.json")
    reader_notes["report_transcription"] = read_report_transcription(
        rep_path, key="910110001001"
    ).notes
    totals_notes["report_transcription"] = total_report_transcription(rep_path).notes

    # federal_kerg_zip + total_federal_kerg_zip
    kerg_zip = tmp_path / "kerg_check.zip"
    _write_zip(
        kerg_zip,
        "ew1984_kerg.csv",
        (
            "# Der Bundeswahlleiter;\n"
            "# Endgültiges Ergebnis der Europawahl 1984 am 17. Juni 1984;\n"
            "Nr;Gebiet;gehört zu;Wahlberechtigte;Wähler;Ungültige;Gültige;CDU;SPD;\n"
            "999;Bundesgebiet ohne Berlin;;100;50;2;47;27;20;\n"
        ),
    )
    reader_notes["federal_kerg_zip"] = read_federal_kerg_zip(
        kerg_zip, member="ew1984_kerg.csv"
    ).notes
    totals_notes["federal_kerg_zip"] = total_federal_kerg_zip(
        kerg_zip, member="ew1984_kerg.csv"
    ).notes

    registered_readers = {spec.name for spec in all_formats()}
    registered_totals = {spec.name for spec in all_formats() if spec.totals_reader is not None}
    assert set(reader_notes) == registered_readers
    assert set(totals_notes) == registered_totals

    for fmt_name, notes in reader_notes.items():
        _assert_named_contests_populated(notes, f"reader:{fmt_name}")
    for fmt_name, notes in totals_notes.items():
        _assert_named_contests_populated(notes, f"totals:{fmt_name}")
