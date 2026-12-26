"""Reproducing tests for review_1 HTML findings M3 (HTML shares), M4 (CSS hiding), and L7."""

from __future__ import annotations

from pathlib import Path

import pytest

from election_files import ElectionFileError, read_html_table

pytestmark = pytest.mark.unit

INVENTED_ARS = "990770042042"


def _html_shell(*, style: str = "", extra_turnout: str = "", extra_option: str = "") -> str:
    return (
        f"<html><head><meta charset='utf-8'><style>{style}</style></head><body><table>"
        "<tr><td>Gemeindewahl am 25. Mai 2008</td></tr>"
        "<tr><td>Neuburg am See</td></tr>"
        "<tr><td></td><td>Anzahl</td><td>in %</td></tr>"
        "<tr><td>Wahlberechtigte</td><td>200</td><td></td></tr>"
        "<tr><td>Wähler/-innen</td><td>100</td><td>50,0%</td></tr>"
        f"{extra_turnout}"
        "<tr><td>Ungültig</td><td>0</td><td>0,0%</td></tr>"
        "<tr><td>Gültig</td><td>100</td><td>100,0%</td></tr>"
        "<tr><td>ALP</td><td>60</td><td>60,0%</td></tr>"
        "<tr><td>BVP</td><td>40</td><td>40,0%</td></tr>"
        f"{extra_option}"
        "<tr><td>Gesamt</td><td>100</td><td>100,0%</td></tr>"
        "</table></body></html>"
    )


def test_m3_html_checks_or_notes_every_printed_share(tmp_path: Path) -> None:
    """M3 (HTML): Wahlbeteiligung share, Wahlberechtigte share, and empty-count share are noted."""
    # 1. Wahlbeteiligung row carrying only a share (99,9% vs 50,0%)
    p1 = tmp_path / "m3_wb.htm"
    p1.write_text(
        _html_shell(extra_turnout="<tr><td>Wahlbeteiligung</td><td></td><td>99,9%</td></tr>"),
        encoding="utf-8",
    )
    r1 = read_html_table(p1, key=INVENTED_ARS)
    assert any("99,9%" in n.message and "50.0" in n.message for n in r1.notes), r1.notes

    # 2. Wahlberechtigte row carrying a printed share (77,7%)
    p2 = tmp_path / "m3_ent.htm"
    p2.write_text(
        _html_shell().replace(
            "<tr><td>Wahlberechtigte</td><td>200</td><td></td></tr>",
            "<tr><td>Wahlberechtigte</td><td>200</td><td>77,7%</td></tr>",
        ),
        encoding="utf-8",
    )
    r2 = read_html_table(p2, key=INVENTED_ARS)
    assert any("77,7%" in n.message for n in r2.notes), r2.notes

    # 3. Row with share only (empty count cell)
    p3 = tmp_path / "m3_empty.htm"
    p3.write_text(
        _html_shell(extra_option="<tr><td>Hinweisanteil</td><td></td><td>12,3%</td></tr>"),
        encoding="utf-8",
    )
    r3 = read_html_table(p3, key=INVENTED_ARS)
    assert any("12,3%" in n.message for n in r3.notes), r3.notes


@pytest.mark.parametrize(
    ("style", "row_html"),
    [
        (".a, .b { display: none; }", "<tr class='a'><td>HID</td><td>50</td><td>50,0%</td></tr>"),
        ("#x { display: none; }", "<tr id='x'><td>HID</td><td>50</td><td>50,0%</td></tr>"),
        (".a td { display: none; }", "<tr class='a'><td>HID</td><td>50</td><td>50,0%</td></tr>"),
        ("", "<tr style='visibility:collapse'><td>HID</td><td>50</td><td>50,0%</td></tr>"),
        ("", "<tr style='color:white'><td>HID</td><td>50</td><td>50,0%</td></tr>"),
        (".w { color: #ffffff; }", "<tr class='w'><td>HID</td><td>50</td><td>50,0%</td></tr>"),
    ],
)
def test_m4_html_skips_all_css_hidden_and_white_ink_rows(
    tmp_path: Path, style: str, row_html: str
) -> None:
    """M4 (HTML): hiding CSS, IDs, descendant rules, visibility:collapse, and white ink are refused."""
    p = tmp_path / "hidden_css.htm"
    p.write_text(_html_shell(style=style, extra_option=row_html), encoding="utf-8")
    with pytest.raises(ElectionFileError, match=r"\[unsupported_style\]"):
        read_html_table(p, key=INVENTED_ARS)


def test_l7_html_unlabeled_row_with_votes_is_refused(tmp_path: Path) -> None:
    """L7: a table row with votes in Anzahl but no label must be refused, not silently dropped."""
    doc = (
        "<html><body><table>"
        "<tr><td>Gemeindewahl 2008</td></tr>"
        "<tr><td></td><td>Anzahl</td></tr>"
        "<tr><td>Wahlberechtigte</td><td>200</td></tr>"
        "<tr><td>Wähler/-innen</td><td>100</td></tr>"
        "<tr><td>Gültig</td><td>100</td></tr>"
        "<tr><td>ALP</td><td>60</td></tr>"
        "<tr><td></td><td>40</td></tr>"
        "</table></body></html>"
    )
    p = tmp_path / "unlabeled.htm"
    p.write_text(doc, encoding="utf-8")
    with pytest.raises(ElectionFileError, match="unlabeled_vote_row"):
        read_html_table(p, key=INVENTED_ARS)
