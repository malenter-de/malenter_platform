"""Unit tests verifying readers populate structured note fields wherever known."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest
from openpyxl import Workbook

from election_files import (
    read_federal_zip,
    read_html_table,
    read_pcwahl_js,
    read_state_workbook,
    read_wahlen_sh_csv,
)

pytestmark = pytest.mark.unit


def _write_zip(path: Path, member: str, text: str) -> None:
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(member, text.encode("utf-8"))


def test_federal_zip_populates_amount_contest_and_partner_on_notes(tmp_path: Path) -> None:
    """Federal reader sets amount/contest on negative_vote_count and votes_sum_mismatch, and partner_area on joint_postal_district."""
    zp = tmp_path / "btw21_notes.zip"
    csv_text = "\n".join(
        [
            "Bundestagswahl 2021",
            (
                "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;"
                "Wahlbezirk;Bezirksart;Kennziffer Briefwahlzugehörigkeit;"
                "Wahlberechtigte (A);Wähler (B);"
                "Ungültige - Erststimmen;Gültige - Erststimmen;CDU - Erststimmen;SPD - Erststimmen;"
                "Ungültige - Zweitstimmen;Gültige - Zweitstimmen;CDU - Zweitstimmen;SPD - Zweitstimmen"
            ),
            # Valid row so votes_sum_mismatch is recorded as a note (not UnknownColumnError).
            "52;03;1;59;0016;016;001;0;01;200;100;2;98;60;38;2;98;58;40",
            # Negative vote count (-3) and sum mismatch (50 + (-3) = 47 vs valid 50 => -3) on first_vote.
            "52;03;1;59;0016;016;002;0;01;200;52;2;50;50;-3;2;50;30;20",
            # Joint postal district in neighbouring municipality 017 with same postal group 01.
            "52;03;1;59;0016;017;901;5;01;0;40;1;39;20;19;1;39;21;18",
        ]
    )
    _write_zip(zp, "btw21_wbz_ergebnisse.csv", csv_text)
    reading = read_federal_zip(zp, key="031590016016")

    neg = [n for n in reading.notes if n.code == "negative_vote_count"]
    assert len(neg) == 1
    assert neg[0].amount == -3
    assert neg[0].contest == "first_vote"

    vsm = [n for n in reading.notes if n.code == "votes_sum_mismatch"]
    assert len(vsm) == 1
    assert vsm[0].amount == -3
    assert vsm[0].contest == "first_vote"

    jp = [n for n in reading.notes if n.code == "joint_postal_district"]
    assert len(jp) == 1
    assert jp[0].partner_area == "031590016017"


def test_state_workbook_populates_amount_contest_and_partner_on_notes(tmp_path: Path) -> None:
    """State workbook reader sets amount/contest on negative/sum-mismatch notes and partner_area on joint postal."""
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Daten"
    ws.append(["Landtagswahl in Testland 2017"])
    ws.append(
        [
            "Statistische Kennziffer",
            "Ämterschlüssel",
            "Gemeindename",
            "Wahlberechtigte insgesamt",
            "Wähler insgesamt",
            "Ungültige Stimmen",
            "Gültige Stimmen",
            "ALP",
            "BET",
        ]
    )
    ws.append(["", "", "", "A", "B", "C", "D", "D1", "D2"])
    # Valid row in municipality 042 (Amt 05)
    ws.append(["77042001", "05", "Musterdorf", 200, 100, 2, 98, 60, 38])
    # Negative vote count (-2) and sum mismatch (50 + (-2) = 48 vs valid 50 => -2)
    ws.append(["77042002", "05", "Musterdorf", 200, 52, 2, 50, 50, -2])
    # Second municipality in Amt 05 so the association postal district 77905001 is shared.
    ws.append(["77043001", "05", "Nachbardorf", 150, 80, 0, 80, 50, 30])
    # Association postal district for Amt 05 (municipality code 905 -> postal_key 99077905)
    ws.append(["77905001", "05", "Amt Nord Briefwahl", 0, 40, 1, 39, 20, 19])
    path = tmp_path / "state_notes.xlsx"
    wb.save(path)

    reading = read_state_workbook(path, state_prefix="990", key="99077042")
    neg = [n for n in reading.notes if n.code == "negative_vote_count"]
    assert len(neg) == 1
    assert neg[0].amount == -2
    assert neg[0].contest == "single"

    vsm = [n for n in reading.notes if n.code == "votes_sum_mismatch"]
    assert len(vsm) == 1
    assert vsm[0].amount == -2
    assert vsm[0].contest == "single"

    jp = [n for n in reading.notes if n.code == "joint_postal_district"]
    assert len(jp) == 1
    assert jp[0].partner_area == "99077905"


def test_wahlen_sh_csv_populates_amount_contest_and_partner_on_notes(tmp_path: Path) -> None:
    """wahlen-sh.de CSV reader sets amount/contest on negative/sum-mismatch notes and partner_area on joint postal."""
    comp = Workbook()
    cws = comp.active
    assert cws is not None
    cws.title = "Feldbezeichnungen"
    cws.append(["Gemeindewahl 2023 in Testland"])
    cws.append(["Wahlkreis", "D1", "D2"])
    cws.append(["1", "ALP", "BET"])
    comp_path = tmp_path / "comp.xlsx"
    comp.save(comp_path)

    csv_path = tmp_path / "portal_notes.csv"
    csv_path.write_text(
        "\n".join(
            [
                "Wahlkreis;Wahlbezirk;Wahlbezirksart;Amt;Wahlberechtigte gesamt (A);"
                "Waehlende gesamt (B);Stimmen ungueltige (C);Stimmen gueltige (D);D1;D2",
                "1;77042001;STIMMBEZIRK;Amt Nord;200;100;2;98;60;38",
                "1;77042002;STIMMBEZIRK;Amt Nord;200;52;2;50;50;-4",
                "1;77043901;BRIEFWAHLBEZIRK;Amt Nord;0;40;1;39;20;19",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    reading = read_wahlen_sh_csv(csv_path, companion=comp_path, state_prefix="990", key="99077042")

    neg = [n for n in reading.notes if n.code == "negative_vote_count"]
    assert len(neg) == 1
    assert neg[0].amount == -4
    assert neg[0].contest == "single"

    vsm = [n for n in reading.notes if n.code == "votes_sum_mismatch"]
    assert len(vsm) == 1
    assert vsm[0].amount == -4
    assert vsm[0].contest == "single"

    jp = [n for n in reading.notes if n.code == "joint_postal_district"]
    assert len(jp) == 1
    assert jp[0].partner_area == "99077043"


def test_html_table_and_pcwahl_populate_amount_and_contest_on_negative_vote_notes(
    tmp_path: Path,
) -> None:
    """HTML table and PC-Wahl readers set amount and contest on negative_vote_count notes."""
    html_path = tmp_path / "gw_neg.html"
    html_path.write_text(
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
    html_reading = read_html_table(html_path, key="031590016016", area_name="Musterhausen")
    html_neg = [n for n in html_reading.notes if n.code == "negative_vote_count"]
    assert len(html_neg) == 1
    assert html_neg[0].amount == -1
    assert html_neg[0].contest == "single"

    js_path = tmp_path / "ltw_neg.js"
    js_path.write_text(
        "\n".join(
            [
                "var titel = 'Landtagswahl 2012';",
                "var gemeinde = 'Musterhausen';",
                "var stand = 'Endergebnis';",
                "var banz = 1;",
                "var panz = 2;",
                "var beznamen = new Array('001 Nord');",
                "var pnamen = new Array('CDU', 'SPD');",
                "var erg = new Array(50, -2, 48, 100);",
                "var zwpanz = 2;",
                "var zwpnamen = new Array('CDU', 'SPD');",
                "var zwerg = new Array(51, -3, 48, 100);",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    js_reading = read_pcwahl_js(js_path, key="031590016016", area_name="Musterhausen")
    js_neg = [n for n in js_reading.notes if n.code == "negative_vote_count"]
    assert len(js_neg) == 2
    assert [(n.contest, n.amount) for n in js_neg] == [("first_vote", -2), ("second_vote", -3)]


def test_federal_merged_ballot_box_with_empty_receiver_number_reads_cleanly(
    tmp_path: Path,
) -> None:
    """When a federal § 68 receiving row has an empty district number, partner_number is None and the file reads."""
    zp = tmp_path / "btw21_empty_receiver_num.zip"
    csv_text = "\n".join(
        [
            "Bundestagswahl 2021",
            (
                "Wahlkreis;Land;Regierungsbezirk;Kreis;Verbandsgemeinde;Gemeinde;"
                "Wahlbezirk;Bezirksart;Kennziffer Urnenwahlbezirke nach § 68 BWO;"
                "Wahlberechtigte (A);Wähler (B);"
                "Ungültige - Erststimmen;Gültige - Erststimmen;CDU - Erststimmen;"
                "Ungültige - Zweitstimmen;Gültige - Zweitstimmen;CDU - Zweitstimmen"
            ),
            # Giving ballot box 001 zeroed under code 01
            "52;03;1;59;0016;016;001;0;01;0;0;0;0;0;0;0;0",
            # Receiving ballot box row with empty Wahlbezirk cell ("")
            "52;03;1;59;0016;016;;0;01;200;100;2;98;98;2;98;98",
        ]
    )
    _write_zip(zp, "btw21_wbz_ergebnisse.csv", csv_text)
    reading = read_federal_zip(zp, key="031590016016")
    merged = [n for n in reading.notes if n.code == "merged_ballot_box"]
    assert len(merged) == 1
    assert merged[0].partner_area == "031590016016"
    assert merged[0].partner_number is None
