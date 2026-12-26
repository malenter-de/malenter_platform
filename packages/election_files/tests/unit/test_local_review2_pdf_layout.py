"""Reproducing tests for review_2 findings H1 (ungridded column gaps) and M1 (PDF remarks)."""

from __future__ import annotations

from pathlib import Path

import pytest

from election_files import ElectionFileError, read_pdf_table

from .._pdf_builder import PdfPageSpec, build_pdf_bytes

pytestmark = pytest.mark.unit

INVENTED_ARS = "990770042042"


def _ungridded_gap_pdf(cell_x: float, *, cell_text: str = "100") -> bytes:
    """Build an ungridded PDF with Weber (~610..639) and Klein (~720..742) and one cell at cell_x."""
    page = PdfPageSpec(width=1000.0, height=600.0)
    page.add_filled_rect(40.0, 495.0, 840.0, 515.0, rgb=(0.82, 0.89, 0.96))
    for x, t in [
        (50.0, "Wahlbezirk"),
        (260.0, "Wahlberechtigte"),
        (370.0, "Wähler"),
        (450.0, "Ungültige"),
        (530.0, "Gültige"),
        (610.0, "Weber"),
        (720.0, "Klein"),
    ]:
        page.add_text(x, 540.0, t, size=10.0)
    for x, t in [
        (60.0, "1"),
        (120.0, "Neuburg Nord"),
        (290.0, "200"),
        (380.0, "100"),
        (465.0, "0"),
        (540.0, "100"),
        (cell_x, cell_text),
    ]:
        page.add_text(x, 500.0, t, size=10.0)
    return build_pdf_bytes([page])


@pytest.mark.parametrize("gap_x", [646.0, 652.0, 655.0, 665.0, 675.0, 685.0, 695.0, 700.0])
def test_h1_ungridded_cell_anywhere_in_gap_is_refused(tmp_path: Path, gap_x: float) -> None:
    """H1: a cell at any of >=7 positions inside the gap between two headings must be refused."""
    p = tmp_path / f"gap_{int(gap_x)}.pdf"
    p.write_bytes(_ungridded_gap_pdf(gap_x))
    with pytest.raises(ElectionFileError) as exc_info:
        read_pdf_table(p, key=INVENTED_ARS)
    msg = str(exc_info.value)
    assert "ambiguous_column_position" in msg
    assert "page 1" in msg


@pytest.mark.parametrize(
    ("overlap_x", "expected_opt"),
    [(612.0, 1), (636.0, 1), (721.0, 2), (735.0, 2)],
)
def test_h1_ungridded_cell_overlapping_heading_is_read(
    tmp_path: Path, overlap_x: float, expected_opt: int
) -> None:
    """H1: a cell overlapping a column heading (within tolerance) is assigned to that column."""
    p = tmp_path / f"ok_{int(overlap_x)}.pdf"
    p.write_bytes(_ungridded_gap_pdf(overlap_x))
    reading = read_pdf_table(p, key=INVENTED_ARS)
    votes = {v.option_position: v.votes for v in reading.units[0].contests[0].votes}
    assert votes == {expected_opt: 100}


def test_h1_ungridded_cell_overlapping_two_columns_is_refused(tmp_path: Path) -> None:
    """H1: a wide cell overlapping two adjacent column spans ends the reading."""
    page = PdfPageSpec(width=1000.0, height=600.0)
    for x, t in [
        (50.0, "Wahlbezirk"),
        (260.0, "Wahlberechtigte"),
        (370.0, "Wähler"),
        (450.0, "Ungültige"),
        (530.0, "Gültige"),
        (610.0, "Weber"),
        (655.0, "Klein"),
    ]:
        page.add_text(x, 540.0, t, size=10.0)
    for x, t in [
        (60.0, "1"),
        (120.0, "Neuburg Nord"),
        (290.0, "200"),
        (380.0, "100"),
        (465.0, "0"),
        (540.0, "100"),
        (625.0, "1000000"),
    ]:
        page.add_text(x, 500.0, t, size=10.0)
    p = tmp_path / "overlap_two.pdf"
    p.write_bytes(build_pdf_bytes([page]))
    with pytest.raises(ElectionFileError, match="ambiguous_column_position"):
        read_pdf_table(p, key=INVENTED_ARS)


def test_m1_title_line_with_remark_and_side_text_at_header_height_are_noted(
    tmp_path: Path,
) -> None:
    """M1: non-bare title line remarks and side text at header height must both become notes."""
    page = PdfPageSpec(width=900.0, height=600.0)
    # 1. Line above table that names an election AND carries a remark (no 'Hinweis:' or colon)
    page.add_text(
        55.0,
        555.0,
        "Gemeindewahl 2018, ohne die Briefwahlstimmen aus Bezirk 7",
        size=10.0,
    )
    xs = [20.0, 50.0, 170.0, 230.0, 290.0, 350.0, 410.0, 470.0, 530.0]
    for x in xs:
        page.add_line(x, 380.0, x, 530.0)
    for x, t in [
        (175.0, "Wahlb."),
        (235.0, "Wähler"),
        (295.0, "Ungült."),
        (355.0, "Gültige"),
        (415.0, "ALP"),
        (475.0, "BVP"),
    ]:
        page.add_text(x, 510.0, t, size=9.0)
    # 2. Side text placed at header height to the right of the gridded table
    page.add_text(600.0, 510.0, "SIDEHEAD wichtig", size=9.0)
    for x, t in [
        (25.0, "Nr"),
        (55.0, "Bereich"),
        (175.0, "A"),
        (235.0, "B"),
        (295.0, "C"),
        (355.0, "D"),
        (415.0, "D1"),
        (475.0, "D2"),
    ]:
        page.add_text(x, 495.0, t, size=9.0)
    for x, t in [
        (28.0, "1"),
        (55.0, "Rathaus"),
        (185.0, "200"),
        (245.0, "100"),
        (305.0, "0"),
        (365.0, "100"),
        (425.0, "60"),
        (485.0, "40"),
    ]:
        page.add_text(x, 475.0, t, size=9.0)

    p = tmp_path / "m1_remarks.pdf"
    p.write_bytes(build_pdf_bytes([page]))
    reading = read_pdf_table(p, key=INVENTED_ARS)
    all_notes = " ".join(n.message for n in reading.notes)
    assert "ohne die Briefwahlstimmen aus Bezirk 7" in all_notes, reading.notes
    assert "SIDEHEAD wichtig" in all_notes, reading.notes
