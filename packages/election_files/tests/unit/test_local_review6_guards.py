"""Unit tests for the seven mutation-tested guards from input/r6/test_guards.py (M5)."""

from __future__ import annotations

from pathlib import Path

import pytest

from election_files import (
    DEFAULT_LOCAL_LIMITS,
    ElectionFileError,
    read_election_file,
)
from election_files.html_grid import extract_html_grid
from election_files.local_common import check_share

from .._pdf_builder import PdfPageSpec, build_pdf_bytes

pytestmark = pytest.mark.unit

NEUBURG_ARS = "990770042042"


def _rd(tmp_path: Path, name: str, data: str | bytes, **kw: object) -> object:
    p = tmp_path / name
    p.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
    return read_election_file(p, key=NEUBURG_ARS, **kw)  # type: ignore[arg-type]


def _js(extra: str = "", *, erg: str = "60,40,100,200,50,30,80,150") -> str:
    return (
        'titel = "Gemeindewahl 2018";\n'
        'gemeinde = "Neuburg am See";\n'
        'zw = "Endergebnis";\n'
        "vorl = false;\n"
        "banz = 2;\n"
        "panz = 2;\n"
        'beznamen = new Array("Rathaus Neuburg", "Schule Altdorf");\n'
        'pnamen = new Array("ALP", "BVP", "Wähler", "Wahlberechtigte");\n'
        f"erg = new Array({erg});\n"
        f"{extra}\n"
    )


def _html_tbl(rows: list[tuple[str, str, str, str]]) -> str:
    body = "".join(
        f"<tr><td>{a}</td><td>{b}</td><td>{c}</td><td>{d}</td></tr>" for a, b, c, d in rows
    )
    return (
        "<html><body><table>"
        "<tr><td>Gemeindewahl 2008</td></tr>"
        "<tr><td>Neuburg am See</td></tr>"
        "<tr><td></td><td>Anzahl</td><td>in %</td><td>Sitze</td></tr>"
        f"{body}"
        "</table></body></html>"
    )


def _pdf_gridded(rows: list[list[str]]) -> bytes:
    page = PdfPageSpec(width=842.0, height=595.0)
    page.add_text(30.0, 560.0, "Gemeindewahl am 06.05.2018", size=12.0)
    page.add_text(30.0, 540.0, "Endergebnis", size=11.0)
    xs = (20.0, 50.0, 170.0, 230.0, 290.0, 350.0, 410.0, 470.0, 530.0)
    for x in xs:
        page.add_line(x, 400.0, x, 520.0)
    headers = ["Nr.", "Bereich", "A", "B", "C", "D", "D1", "D2"]
    for idx, text in enumerate(headers):
        page.add_text(xs[idx] + 6.0, 500.0, text, size=9.0)
    for r_i, row in enumerate(rows):
        y = 470.0 - r_i * 20.0
        for idx, text in enumerate(row):
            if text:
                page.add_text(xs[idx] + 6.0, y, text, size=9.0)
    return build_pdf_bytes([page])


def test_half_up_rounding() -> None:
    """1/800 = 0.125 -> 0.13 under commercial half-up rounding (half-even would give 0.12)."""
    assert (
        check_share(
            "0,13", numerator=1, denominator=800, decimal_places=2, label="x", source_ref="r"
        )
        is None
    )


def test_pdf_option_sum_differs_from_valid(tmp_path: Path) -> None:
    """PDF row where option votes (121 + 76 = 197) differ from valid (196) ends the reading."""
    bad = [
        ["1", "Rathaus", "400", "200", "4", "196", "121", "76"],
        ["2", "Schule", "300", "150", "6", "144", "80", "64"],
        ["", "Gesamt", "700", "350", "10", "340", "201", "140"],
    ]
    with pytest.raises(ElectionFileError, match="column_sum_mismatch"):
        _rd(tmp_path, "a.pdf", _pdf_gridded(bad))


def test_html_option_sum_differs_from_valid_without_total(tmp_path: Path) -> None:
    """HTML table without a printed total row still checks option sum against Gültig."""
    rows = [
        ("Wahlberechtigte", "1000", "", ""),
        ("Wähler/-innen", "600", "60,0%", ""),
        ("Ungültig", "10", "1,7%", ""),
        ("Gültig", "590", "98,3%", ""),
        ("ALP", "301", "", ""),
        ("BVP", "290", "", ""),
    ]
    with pytest.raises(ElectionFileError, match="column_sum_mismatch"):
        _rd(tmp_path, "a.htm", _html_tbl(rows))


def test_voters_above_entitled(tmp_path: Path) -> None:
    """PC-Wahl unit with voters (100) > entitled (90) emits collects_other_postal_votes note."""
    r = _rd(tmp_path, "a.js", _js(erg="60,40,100,90,50,30,80,150"), area_name="Neuburg am See")
    assert "collects_other_postal_votes" in [n.code for n in r.notes]  # type: ignore[attr-defined]


def test_erf_mask_gives_votes_to_the_reported_unit(tmp_path: Path) -> None:
    """PC-Wahl reporting mask erf='01' assigns the single reported slot to the second unit."""
    r = _rd(tmp_path, "a.js", _js('erf="01";', erg="50,30,80,150"), area_name="Neuburg am See")
    assert [
        (u.printed_name, u.contests[0].turnout.voters)
        for u in r.units  # type: ignore[attr-defined]
    ] == [("Schule Altdorf", 80)]


def test_conflicting_reassignment(tmp_path: Path) -> None:
    """A conflicting re-assignment to a needed PC-Wahl variable ends reading with duplicate_js_assignment."""
    with pytest.raises(ElectionFileError, match="duplicate_js_assignment"):
        _rd(tmp_path, "a.js", _js("panz=3;"))


def test_rowspan_shifts_cells() -> None:
    """HTML rowspan reserves the spanned column in subsequent rows so cells never slide left."""
    g = extract_html_grid(
        "<table><tr><td rowspan=2>a</td><td>1</td></tr><tr><td>2</td></tr></table>",
        filename="f",
        limits=DEFAULT_LOCAL_LIMITS,
    )
    assert [x.cells for x in g.rows] == [("a", "1"), ("", "2")]
