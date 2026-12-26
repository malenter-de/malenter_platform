"""Regression tests for Review 3 findings M1 (PDF total labels) and M5 (PDF header remarks).

Written failing-first against the class of each defect:
- M1: PDF total rows with alternate German summary labels (``Gemeinde gesamt``,
  ``Endsumme``, ``Zusammen``, ``Gesamtergebnis``, ``Ergebnis``) or an
  unnumbered last row summing the rows above are recognised as the printed
  total row (never as a counted unit) and trigger the column-sum check.
- M5: a short remark line directly above an ungridded PDF column heading
  (within 16 pt) stays a preamble ``source_remark`` note and never merges into
  a candidate's printed name.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from election_files import ElectionFileError, read_pdf_table

from .._pdf_builder import PdfPageSpec, build_pdf_bytes

pytestmark = pytest.mark.unit

NEUBURG_ARS = "990770042042"


def _build_two_district_gridded_pdf(
    total_label: str,
    *,
    total_entitled: int,
    total_voters: int = 250,
    total_valid: int = 250,
    total_alp: int = 150,
    total_bvp: int = 100,
) -> bytes:
    """Build a 1-page gridded PDF with two numbered districts (200 + 300 entitled) and a last row."""
    xs = [20.0, 60.0, 210.0, 270.0, 330.0, 390.0, 450.0, 510.0]
    page = PdfPageSpec(width=842.0, height=595.0)
    page.add_text(25.0, 560.0, "Gemeindewahl 2018", size=10.0)
    for x in xs:
        page.add_line(x, 340.0, x, 520.0)
    for x, t in [
        (25.0, "Nr"),
        (65.0, "Bereich"),
        (215.0, "Wahlb."),
        (275.0, "Wähler"),
        (335.0, "Gültige"),
        (395.0, "ALP"),
        (455.0, "BVP"),
    ]:
        page.add_text(x, 505.0, t, size=9.0)
    for x, t in [(215.0, "A"), (275.0, "B"), (335.0, "D"), (395.0, "D1"), (455.0, "D2")]:
        page.add_text(x, 490.0, t, size=9.0)

    # District 1: 200 entitled, 100 voters, 100 valid (60 ALP, 40 BVP)
    for x, t in [
        (28.0, "1"),
        (65.0, "Rathaus"),
        (225.0, "200"),
        (285.0, "100"),
        (345.0, "100"),
        (405.0, "60"),
        (465.0, "40"),
    ]:
        page.add_text(x, 470.0, t, size=9.0)

    # District 2: 300 entitled, 150 voters, 150 valid (90 ALP, 60 BVP)
    for x, t in [
        (28.0, "2"),
        (65.0, "Schule"),
        (225.0, "300"),
        (285.0, "150"),
        (345.0, "150"),
        (405.0, "90"),
        (465.0, "60"),
    ]:
        page.add_text(x, 452.0, t, size=9.0)

    # Last row: printed total (unnumbered)
    for x, t in [
        (65.0, total_label),
        (225.0, str(total_entitled)),
        (285.0, str(total_voters)),
        (345.0, str(total_valid)),
        (405.0, str(total_alp)),
        (465.0, str(total_bvp)),
    ]:
        page.add_text(x, 434.0, t, size=9.0)
    return build_pdf_bytes([page])


# ---------------------------------------------------------------------------
# M1: PDF total row with alternate labels and structural sum-row detection
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "label",
    ["Gemeinde gesamt", "Endsumme", "Zusammen", "Gesamtergebnis", "Ergebnis"],
)
def test_m1_wrong_total_with_alternate_label_ends_reading(tmp_path: Path, label: str) -> None:
    """Any summary label with a wrong sum (999 != 500) must end the reading with column_sum_mismatch."""
    p = tmp_path / f"wrong_{label.replace(' ', '_')}.pdf"
    p.write_bytes(_build_two_district_gridded_pdf(label, total_entitled=999))
    with pytest.raises(ElectionFileError, match="column_sum_mismatch"):
        read_pdf_table(p, key=NEUBURG_ARS, area_name="Neuburg am See")


@pytest.mark.parametrize(
    "label",
    ["Gemeinde gesamt", "Endsumme", "Zusammen", "Gesamtergebnis", "Ergebnis", "Alle Bezirke"],
)
def test_m1_correct_total_with_alternate_or_unnumbered_sum_row_is_printed_total(
    tmp_path: Path, label: str
) -> None:
    """Correctly summed alternate-label or unnumbered summary last row goes to printed_totals, never units."""
    p = tmp_path / f"ok_{label.replace(' ', '_')}.pdf"
    p.write_bytes(_build_two_district_gridded_pdf(label, total_entitled=500))
    reading = read_pdf_table(p, key=NEUBURG_ARS, area_name="Neuburg am See")
    assert len(reading.units) == 2
    assert len(reading.printed_totals) == 1
    assert reading.printed_totals[0].kind == "total"
    assert reading.printed_totals[0].contests[0].turnout.entitled == 500


# ---------------------------------------------------------------------------
# M5: Remark directly above an ungridded PDF heading never joins candidate name
# ---------------------------------------------------------------------------


def test_m5_remark_above_pdf_heading_stays_note_not_part_of_candidate_name(
    tmp_path: Path,
) -> None:
    """A remark 14 pt above an ungridded PDF option heading stays a note and leaves candidate intact."""
    page = PdfPageSpec(width=1190.0, height=842.0)
    page.add_text(400.0, 780.0, "Bürgermeisterwahl 08.05.2022", size=14.0)
    page.add_text(520.0, 755.0, "Endergebnis", size=12.0)
    # Remark line 14 pt above the column header row, positioned right over "Weber"
    page.add_text(605.0, 729.0, "ohne Bezirk 7", size=9.0)
    # Actual table header row
    for x, t in [
        (60.0, "Wahlbezirk"),
        (220.0, "Wahlberechtigte"),
        (340.0, "Wähler"),
        (430.0, "Ungültige"),
        (520.0, "Gültige"),
        (610.0, "Weber"),
        (720.0, "Klein"),
        (800.0, "Wahlbeteiligung"),
    ]:
        page.add_text(x, 715.0, t, size=9.0)
    # One data row
    for x, t in [
        (65.0, "1"),
        (115.0, "Rathaus"),
        (230.0, "200"),
        (345.0, "100"),
        (435.0, "0"),
        (525.0, "100"),
        (615.0, "60"),
        (725.0, "40"),
        (805.0, "50,0%"),
    ]:
        page.add_text(x, 690.0, t, size=9.0)
    # Total row
    for x, t in [
        (65.0, "Gesamt"),
        (230.0, "200"),
        (345.0, "100"),
        (435.0, "0"),
        (525.0, "100"),
        (615.0, "60"),
        (725.0, "40"),
        (805.0, "50,0%"),
    ]:
        page.add_text(x, 668.0, t, size=9.0)

    p = tmp_path / "remark_above_heading.pdf"
    p.write_bytes(build_pdf_bytes([page]))
    reading = read_pdf_table(p, key=NEUBURG_ARS, area_name="Neuburg am See")
    assert [o.printed_name for o in reading.contests[0].options] == ["Weber", "Klein"]
    remarks = [n.message for n in reading.notes if n.code == "source_remark"]
    assert any("ohne Bezirk 7" in m for m in remarks), (
        f"Expected preamble remark 'ohne Bezirk 7' in notes, got: {remarks}"
    )
