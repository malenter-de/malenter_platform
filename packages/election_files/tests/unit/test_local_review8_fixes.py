"""Text beside the headings of an HTML table, and PDF columns that count only some of the entitled."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from election_files import read_election_file, reading_to_json
from election_files.pdf_columns import _classify_column

ROWS = [
    ["Gemeindewahl am 25. Mai 2008", "", "", "", ""],
    ["Neuburg am See", "", "", "", ""],
    ["", "Anzahl", "in %", "", ""],
    ["Wahlberechtigte", "1.000", "", "", ""],
    ["Wähler", "600", "60,0%", "", ""],
    ["Wahlbeteiligung", "", "60,0%", "", ""],
    ["Ungültig", "10", "1,7%", "", ""],
    ["Gültig", "590", "98,3%", "", ""],
    ["", "", "", "Sitze", ""],
    ["ALP", "300", "50,8%", "5", ""],
    ["BVP", "290", "49,2%", "4", ""],
    ["Gesamt", "590", "100,0%", "9", ""],
]
EMPTY_CELLS = [(r, c) for r in range(2, len(ROWS)) for c in range(5) if not ROWS[r][c] and c > 0]


def _page(tmp_path: Path, cell: tuple[int, int], text: str) -> Path:
    rows = [list(row) for row in ROWS]
    rows[cell[0]][cell[1]] = text
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows)
    path = tmp_path / "page.htm"
    path.write_text(f"<html><body><table>{body}</table></body></html>", encoding="utf-8")
    return path


@pytest.mark.parametrize("cell", EMPTY_CELLS)
@pytest.mark.parametrize("text", ["ohne Briefwahl", "Vorläufiges Endergebnis"])
def test_no_cell_of_the_table_loses_its_text(
    tmp_path: Path, cell: tuple[int, int], text: str
) -> None:
    """Text in any empty cell ends as a note or a state, or stops the reading by name."""
    path = _page(tmp_path, cell, text)
    try:
        reading = read_election_file(path, key="990770042042", area_name="Neuburg am See")
    except ValueError as error:
        assert re.search(r"\[[a-z_]+\]", str(error))
        return
    assert text in reading_to_json(reading) or reading.result_status == "preliminary"


@pytest.mark.parametrize(
    ("heading", "field"),
    [
        ("Wahlberechtigte ohne Wahlschein", "entitled_without_card"),
        ("Wahlberechtigte mit Wahlschein", "entitled_with_card"),
        ("Wahlberechtigte ohne Sperrvermerk", "entitled_without_card"),
        ("Wahlb. mit Sperrvermerk", "entitled_with_card"),
        ("Wahlberechtigte insgesamt", "entitled"),
        ("Wahlberechtigte", "entitled"),
    ],
)
def test_card_columns_are_not_all_entitled(heading: str, field: str) -> None:
    """A heading that names the polling card counts only some of the entitled."""
    assert _classify_column(heading, None, seen_valid=False) == (field, None)
