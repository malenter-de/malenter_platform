"""Reproducing test for review_1 finding M1: gender-inclusive hyphen in wrapped PDF headers."""

from __future__ import annotations

from pathlib import Path

import pytest

from election_files import read_pdf_table
from election_files.pdf_columns import _join_wrapped_header

from .._pdf_builder import PdfPageSpec, build_pdf_bytes

pytestmark = pytest.mark.unit


def test_m1_pdf_wrapped_header_preserves_gender_hyphen_and_joins_word_breaks(
    tmp_path: Path,
) -> None:
    """M1: 'Bürger-' / 'innen für' / 'Muster' keeps its hyphen while 'Wahlbe-' / 'rechtigte' joins."""
    assert _join_wrapped_header(["Bürger-", "innen für", "Muster"]) == "Bürger-innen für Muster"
    assert _join_wrapped_header(["Wahlbe-", "rechtigte"]) == "Wahlberechtigte"

    page = PdfPageSpec()
    xs = [20.0, 50.0, 170.0, 235.0, 295.0, 355.0, 415.0, 475.0, 560.0]
    for x in xs:
        page.add_line(x, 300.0, x, 540.0)
    # Multi-line wrapped header: "Wahlbe-" / "rechtigte" and "Bürger-" / "innen für" / "Muster"
    for x, y, text in [
        (175.0, 525.0, "Wahlbe-"),
        (175.0, 512.0, "rechtigte"),
        (240.0, 512.0, "Wähler"),
        (300.0, 512.0, "Ungült."),
        (360.0, 512.0, "Gültige"),
        (420.0, 512.0, "ALP"),
        (480.0, 525.0, "Bürger-"),
        (480.0, 512.0, "innen für"),
        (480.0, 500.0, "Muster"),
        (25.0, 486.0, "Nr"),
        (55.0, 486.0, "Bereich"),
        (175.0, 486.0, "A"),
        (240.0, 486.0, "B"),
        (300.0, 486.0, "C"),
        (360.0, 486.0, "D"),
        (420.0, 486.0, "D1"),
        (480.0, 486.0, "D2"),
        (28.0, 468.0, "1"),
        (55.0, 468.0, "Dorf Nord"),
        (185.0, 468.0, "200"),
        (250.0, 468.0, "100"),
        (310.0, 468.0, "2"),
        (370.0, 468.0, "98"),
        (430.0, 468.0, "60"),
        (490.0, 468.0, "38"),
        (55.0, 450.0, "Gesamt"),
        (185.0, 450.0, "200"),
        (250.0, 450.0, "100"),
        (310.0, 450.0, "2"),
        (370.0, 450.0, "98"),
        (430.0, 450.0, "60"),
        (490.0, 450.0, "38"),
    ]:
        page.add_text(x, y, text, size=9.0)

    pdf_path = tmp_path / "m1_wrapped_hyphen.pdf"
    pdf_path.write_bytes(build_pdf_bytes([page]))

    reading = read_pdf_table(pdf_path, key="990770042042")
    assert [opt.printed_name for opt in reading.contests[0].options] == [
        "ALP",
        "Bürger-innen für Muster",
    ]
    assert reading.units[0].contests[0].turnout.entitled == 200
