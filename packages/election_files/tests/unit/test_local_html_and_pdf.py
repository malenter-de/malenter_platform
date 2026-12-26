"""Unit tests for HTML table safety/hidden text and PDF geometry/straddling/limits."""

from __future__ import annotations

from pathlib import Path

import pytest

from election_files import (
    ElectionFileError,
    LocalReaderLimits,
    read_election_file,
    read_html_table,
    read_pdf_table,
)

from .._pdf_builder import PdfPageSpec, build_pdf_bytes

pytestmark = pytest.mark.unit

INVENTED_ARS = "990770042042"


def _build_gridded_pdf(
    *,
    straddle_col_boundary: bool = False,
    bad_total: bool = False,
    bad_share: bool = False,
    add_white_text: bool = False,
    add_covered_text: bool = False,
    add_remark: bool = True,
) -> bytes:
    """Build a synthetic gridded PDF table for unit tests."""
    page = PdfPageSpec(width=842.0, height=595.0)
    # 9 vertical lines -> 8 columns: Nr, Bereich, A, B, B1+B2b, C, D, D1(ALP), D2(BVP) -> 10 lines -> 9 cols
    xs = [20.0, 50.0, 170.0, 230.0, 290.0, 360.0, 420.0, 480.0, 540.0, 600.0]
    for x in xs:
        page.add_line(x, 300.0, x, 530.0)

    # Header rows
    headers_top = [
        (55.0, ""),
        (175.0, "Wahlb."),
        (235.0, "Wähler"),
        (295.0, "gemäß"),
        (365.0, "Ungült."),
        (425.0, "Gültige"),
        (485.0, "ALP"),
        (545.0, "BVP"),
    ]
    for x, txt in headers_top:
        if txt:
            page.add_text(x, 510.0, txt, size=9.0)
    codes = [
        (25.0, "Nr"),
        (55.0, "Bereich"),
        (175.0, "A"),
        (235.0, "B"),
        (295.0, "B1+B2b"),
        (365.0, "C"),
        (425.0, "D"),
        (485.0, "D1"),
        (545.0, "D2"),
    ]
    for x, txt in codes:
        page.add_text(x, 495.0, txt, size=9.0)

    # Row 1: 200 entitled, 100 voters, 100 B1+B2b, 4 invalid, 96 valid, 60 ALP, 36 BVP
    alp_x = 535.0 if straddle_col_boundary else 495.0
    row1 = [
        (28.0, "1"),
        (55.0, "Rathaus"),
        (185.0, "200"),
        (245.0, "100"),
        (305.0, "100"),
        (375.0, "4"),
        (435.0, "96"),
        (alp_x, "60"),
        (555.0, "36"),
    ]
    for x, txt in row1:
        page.add_text(x, 475.0, txt, size=9.0)

    # Row 1 share row
    alp_share = "70,0" if bad_share else "62,5"
    for x, txt in [
        (55.0, "in %"),
        (245.0, "50,0"),
        (305.0, "100"),
        (375.0, "4,0"),
        (435.0, "96,0"),
        (495.0, alp_share),
        (555.0, "37,5"),
    ]:
        page.add_text(x, 460.0, txt, size=9.0)

    # Total row
    tot_alp = "61" if bad_total else "60"
    tot_valid = "97" if bad_total else "96"
    for x, txt in [
        (55.0, "Gesamt"),
        (185.0, "200"),
        (245.0, "100"),
        (305.0, "100"),
        (375.0, "4"),
        (435.0, tot_valid),
        (495.0, tot_alp),
        (555.0, "36"),
    ]:
        page.add_text(x, 440.0, txt, size=9.0)

    if add_white_text:
        page.add_text(55.0, 410.0, "HIDDEN_INJECTION", size=9.0, rgb=(1.0, 1.0, 1.0))
    if add_covered_text:
        page.add_text(55.0, 395.0, "COVERED_INJECTION", size=9.0, rgb=(0.0, 0.0, 0.0))
        page.add_filled_rect(50.0, 390.0, 220.0, 410.0, rgb=(1.0, 1.0, 1.0))
    if add_remark:
        page.add_text(55.0, 360.0, "Hinweis: Briefwahl im Wahlbezirk ausgezählt.", size=9.0)

    return build_pdf_bytes([page])


def _build_ungridded_mayor_pdf(*, straddle_between: bool = False) -> bytes:
    """Build a synthetic ungridded mayor PDF with a reversed-order side summary box."""
    page = PdfPageSpec(width=1100.0, height=700.0)
    page.add_text(250.0, 650.0, "BürgermeisterIn-Wahl 08.05.2022", size=14.0)
    page.add_text(350.0, 625.0, "Endergebnis", size=12.0)

    # Zebra band for main table [40, 760]
    page.add_filled_rect(40.0, 535.0, 760.0, 555.0, rgb=(0.82, 0.89, 0.96))

    # Header at y=585..570
    headers = [
        (50.0, "Wahlbezirk"),
        (270.0, "Wahlberechtigte"),
        (370.0, "Wähler"),
        (450.0, "Ungültige"),
        (530.0, "Gültige"),
        (610.0, "Weber"),
        (680.0, "Klein"),
        (740.0, "Wahlbeteiligung"),
    ]
    for x, txt in headers:
        page.add_text(x, 575.0, txt, size=10.0)

    # Side summary box far right [860, 1020] with reversed candidate order
    page.add_text(910.0, 555.0, "Stimmen", size=10.0)
    page.add_text(865.0, 535.0, "Frau Klein", size=10.0)
    page.add_text(945.0, 535.0, "Herr Weber", size=10.0)
    page.add_text(880.0, 515.0, "40", size=10.0)
    page.add_text(960.0, 515.0, "60", size=10.0)

    # Data row 1
    weber_x = 657.0 if straddle_between else 615.0
    for x, txt in [
        (60.0, "1"),
        (115.0, "Neuburg Nord"),
        (295.0, "200"),
        (380.0, "105"),
        (465.0, "5"),
        (540.0, "100"),
        (weber_x, "60"),
        (685.0, "40"),
        (750.0, "52,50%"),
    ]:
        page.add_text(x, 540.0, txt, size=10.0)

    # Total row
    for x, txt in [
        (50.0, "Gesamtstimmen"),
        (295.0, "200"),
        (380.0, "105"),
        (465.0, "5"),
        (540.0, "100"),
        (615.0, "60"),
        (685.0, "40"),
    ]:
        page.add_text(x, 510.0, txt, size=10.0)
    for x, txt in [(50.0, "in %"), (610.0, "60,00%"), (680.0, "40,00%")]:
        page.add_text(x, 492.0, txt, size=10.0)

    return build_pdf_bytes([page])


def test_html_skips_hidden_rows_css_classes_scripts_and_external_links(tmp_path: Path) -> None:
    """Requirement 13: scripts, iframes, external links and Excel spacer rows ignored; hidden styles refused."""
    safe_doc = (
        "<html><head><meta charset='utf-8'>"
        "<link rel='stylesheet' href='http://127.0.0.1:9/must-never-fetch.css'>"
        "<script>throw new Error('must never execute');</script>"
        "</head><body>"
        "<iframe src='http://127.0.0.1:9/frame'><tr><td>FAKE</td><td>999</td></tr></iframe>"
        "<table>"
        "<tr><td>Gemeindewahl am 25. Mai 2008</td></tr>"
        "<tr><td>Neuburg am See</td></tr>"
        "<tr><td></td><td>Anzahl</td><td>in %</td><td>Sitze</td></tr>"
        "<tr><td>Wahlberechtigte</td><td>200</td><td></td><td></td></tr>"
        "<tr><td>Wähler/-innen</td><td>100</td><td>50,0%</td><td></td></tr>"
        "<tr><td>Ungültig</td><td>4</td><td>4,0%</td><td></td></tr>"
        "<tr><td>Gültig</td><td>96</td><td>96,0%</td><td></td></tr>"
        "<tr><td>ALP</td><td>60</td><td>62,5%</td><td>6</td></tr>"
        "<tr><td>BVP</td><td>36</td><td>37,5%</td><td>4</td></tr>"
        "<tr><td>Gesamt</td><td>96</td><td>100,0%</td><td>10</td></tr>"
        "<tr height=0 style='display:none'><td></td><td></td><td></td><td></td></tr>"
        "</table></body></html>"
    )
    p = tmp_path / "safe.htm"
    p.write_text(safe_doc, encoding="utf-8")
    reading = read_html_table(p, key=INVENTED_ARS, area_name="Neuburg am See")
    names = [o.printed_name for o in reading.contests[0].options]
    assert names == ["ALP", "BVP"]
    assert reading.printed_totals[0].contests[0].seats is not None
    assert reading.printed_totals[0].contests[0].seats.awarded == 10

    for label, snippet in [
        ("css_display", "<style>.secret { display: none; }</style>"),
        ("inline_display", "<tr style='display:none'><td>HIDDEN</td><td>999</td></tr>"),
        ("hidden_attr", "<tr hidden><td>HIDDEN_ATTR</td><td>666</td></tr>"),
        ("aria_hidden", "<tr aria-hidden='true'><td>HIDDEN_ARIA</td><td>555</td></tr>"),
    ]:
        bad = safe_doc.replace("<tr><td>Gesamt</td>", f"{snippet}<tr><td>Gesamt</td>")
        p_bad = tmp_path / f"bad_{label}.htm"
        p_bad.write_text(bad, encoding="utf-8")
        with pytest.raises(ElectionFileError, match=r"\[unsupported_style\]"):
            read_html_table(p_bad, key=INVENTED_ARS, area_name="Neuburg am See")


def test_html_share_mismatch_noted_and_share_in_votes_refused(tmp_path: Path) -> None:
    """Requirement 5: share mismatch emits note with both values; share in votes col refused."""
    doc_mismatch = (
        "<html><body><table>"
        "<tr><td>Gemeindewahl 2008</td></tr>"
        "<tr><td>Neuburg am See</td></tr>"
        "<tr><td></td><td>Anzahl</td><td>in %</td></tr>"
        "<tr><td>Wahlberechtigte</td><td>200</td><td></td></tr>"
        "<tr><td>Wähler/-innen</td><td>100</td><td>50,0%</td></tr>"
        "<tr><td>Ungültig</td><td>0</td><td>0,0%</td></tr>"
        "<tr><td>Gültig</td><td>100</td><td>100,0%</td></tr>"
        "<tr><td>ALP</td><td>60</td><td>61,0%</td></tr>"
        "<tr><td>BVP</td><td>40</td><td>40,0%</td></tr>"
        "<tr><td>Gesamt</td><td>100</td><td>100,0%</td></tr>"
        "</table></body></html>"
    )
    p1 = tmp_path / "mismatch.htm"
    p1.write_text(doc_mismatch, encoding="utf-8")
    reading = read_html_table(p1, key=INVENTED_ARS)
    notes = [
        n for n in reading.notes if n.code == "source_remark" and "Share mismatch" in n.message
    ]
    assert len(notes) == 1
    assert "61,0%" in notes[0].message and "60.0" in notes[0].message

    p2 = tmp_path / "pct_in_votes.htm"
    p2.write_text(doc_mismatch.replace("<td>60</td>", "<td>60,0%</td>"), encoding="utf-8")
    with pytest.raises(ElectionFileError, match="share_in_votes_column"):
        read_html_table(p2, key=INVENTED_ARS)


def test_html_column_sum_mismatch_refuses_reading(tmp_path: Path) -> None:
    """Requirement 5: option votes or seats disagreeing with Gesamt ends the reading."""
    bad_votes = (
        "<html><body><table>"
        "<tr><td>Gemeindewahl 2008</td></tr>"
        "<tr><td></td><td>Anzahl</td><td>in %</td><td>Sitze</td></tr>"
        "<tr><td>Wahlberechtigte</td><td>200</td><td></td><td></td></tr>"
        "<tr><td>Wähler/-innen</td><td>100</td><td>50,0%</td><td></td></tr>"
        "<tr><td>Ungültig</td><td>0</td><td>0,0%</td><td></td></tr>"
        "<tr><td>Gültig</td><td>100</td><td>100,0%</td><td></td></tr>"
        "<tr><td>ALP</td><td>60</td><td>60,0%</td><td>6</td></tr>"
        "<tr><td>BVP</td><td>39</td><td>39,0%</td><td>4</td></tr>"
        "<tr><td>Gesamt</td><td>100</td><td>100,0%</td><td>10</td></tr>"
        "</table></body></html>"
    )
    p = tmp_path / "bad_sum.htm"
    p.write_text(bad_votes, encoding="utf-8")
    with pytest.raises(ElectionFileError, match="column_sum_mismatch"):
        read_html_table(p, key=INVENTED_ARS)

    p_seats = tmp_path / "bad_seats.htm"
    p_seats.write_text(
        bad_votes.replace("<td>39</td>", "<td>40</td>").replace("<td>10</td>", "<td>11</td>"),
        encoding="utf-8",
    )
    with pytest.raises(ElectionFileError, match="column_sum_mismatch"):
        read_html_table(p_seats, key=INVENTED_ARS)


def test_pdf_gridded_reads_remark_skips_hidden_text_and_checks_shares(tmp_path: Path) -> None:
    """Requirements 5, 7, 9, 13: gridded PDF preserves remarks, flags share mismatch, refuses hidden ink/covers."""
    p = tmp_path / "grid.pdf"
    p.write_bytes(_build_gridded_pdf(add_remark=True))
    reading = read_pdf_table(p, key=INVENTED_ARS, area_name="Neuburg am See")
    assert len(reading.units) == 1
    assert reading.units[0].postal_mode == "included"
    assert reading.units[0].contests[0].turnout.voters_postal is None
    assert any(
        n.code == "source_remark" and "Combined voter column" in n.message for n in reading.notes
    )
    remarks = [n.message for n in reading.notes if n.code == "source_remark"]
    assert any("Briefwahl im Wahlbezirk" in m for m in remarks)

    p_white = tmp_path / "grid_white.pdf"
    p_white.write_bytes(_build_gridded_pdf(add_white_text=True))
    with pytest.raises(ElectionFileError, match=r"\[unsupported_text_color\]"):
        read_pdf_table(p_white, key=INVENTED_ARS)

    p_covered = tmp_path / "grid_covered.pdf"
    p_covered.write_bytes(_build_gridded_pdf(add_covered_text=True))
    with pytest.raises(ElectionFileError, match=r"\[covered_text\]"):
        read_pdf_table(p_covered, key=INVENTED_ARS)

    p_bad_share = tmp_path / "bad_share.pdf"
    p_bad_share.write_bytes(_build_gridded_pdf(bad_share=True))
    r_sh = read_pdf_table(p_bad_share, key=INVENTED_ARS)
    mismatches = [
        n for n in r_sh.notes if n.code == "source_remark" and "Share mismatch" in n.message
    ]
    assert len(mismatches) == 1
    assert "70,0" in mismatches[0].message and "62.5" in mismatches[0].message


def test_pdf_refuses_straddling_cell_and_column_sum_mismatch(tmp_path: Path) -> None:
    """Requirements 5, 9: cell between two columns or mismatched column sum ends reading."""
    p_straddle = tmp_path / "straddle.pdf"
    p_straddle.write_bytes(_build_gridded_pdf(straddle_col_boundary=True))
    with pytest.raises(ElectionFileError, match="ambiguous_column_position"):
        read_pdf_table(p_straddle, key=INVENTED_ARS)

    p_ungrid_straddle = tmp_path / "ungrid_straddle.pdf"
    p_ungrid_straddle.write_bytes(_build_ungridded_mayor_pdf(straddle_between=True))
    with pytest.raises(ElectionFileError, match="ambiguous_column_position"):
        read_pdf_table(p_ungrid_straddle, key=INVENTED_ARS)

    p_bad_sum = tmp_path / "bad_sum.pdf"
    p_bad_sum.write_bytes(_build_gridded_pdf(bad_total=True))
    with pytest.raises(ElectionFileError, match="column_sum_mismatch"):
        read_pdf_table(p_bad_sum, key=INVENTED_ARS)


def test_pdf_mayor_ignores_side_box_as_rows_and_dispatches_by_content(tmp_path: Path) -> None:
    """Requirements 3, 8: side summary box with reversed candidates is noted, never read as rows."""
    p = tmp_path / "opaque_pdf.bin"
    p.write_bytes(_build_ungridded_mayor_pdf())
    reading = read_election_file(p, key=INVENTED_ARS, area_name="Neuburg am See")
    assert reading.election.kind == "mayor"
    assert str(reading.election.election_date) == "2022-05-08"
    assert reading.result_status == "final"
    assert [(o.printed_name, o.kind) for o in reading.contests[0].options] == [
        ("Weber", "candidate"),
        ("Klein", "candidate"),
    ]
    assert len(reading.units) == 1
    assert [(v.option_position, v.votes) for v in reading.units[0].contests[0].votes] == [
        (1, 60),
        (2, 40),
    ]
    side_notes = [
        n
        for n in reading.notes
        if n.code == "source_remark" and "Side summary ignored" in n.message
    ]
    assert len(side_notes) == 1
    assert "Frau Klein" in side_notes[0].message


def test_pdf_enforces_all_safety_limits(tmp_path: Path) -> None:
    """Requirement 13: PDF reader enforces exact limit (passes) vs exact-1 (refused) for all 6."""
    from election_files.pdf_columns import detect_table_layout
    from election_files.pdf_extract import extract_pdf_geometry

    raw = _build_gridded_pdf()
    p = tmp_path / "limits.pdf"
    p.write_bytes(raw)

    extracted = extract_pdf_geometry(p)
    layout = detect_table_layout(extracted.pages[0], filename=p.name, limits=LocalReaderLimits())
    exact_line_chars = max(len(ln.text) for pg in extracted.pages for ln in pg.lines)
    exact_rows = sum(len(pg.lines) for pg in extracted.pages)
    exact_cols = len(layout.columns)
    exact_nesting = 2  # root clip state + single q..Q graphics state in _build_gridded_pdf

    # Find exact PDF token count by binary search, then verify exact passes and exact-1 refuses.
    lo, hi = 1, 2000
    while lo < hi:
        mid = (lo + hi) // 2
        try:
            read_pdf_table(p, key=INVENTED_ARS, limits=LocalReaderLimits(max_tokens=mid))
            hi = mid
        except ElectionFileError:
            lo = mid + 1
    exact_tokens = lo
    assert exact_tokens > 50

    # 1. max_file_bytes
    assert (
        len(
            read_pdf_table(
                p, key=INVENTED_ARS, limits=LocalReaderLimits(max_file_bytes=len(raw))
            ).units
        )
        == 1
    )
    with pytest.raises(ElectionFileError, match="file_size_limit"):
        read_pdf_table(p, key=INVENTED_ARS, limits=LocalReaderLimits(max_file_bytes=len(raw) - 1))

    # 2. max_line_chars
    assert (
        len(
            read_pdf_table(
                p, key=INVENTED_ARS, limits=LocalReaderLimits(max_line_chars=exact_line_chars)
            ).units
        )
        == 1
    )
    with pytest.raises(ElectionFileError, match="line_length_limit"):
        read_pdf_table(
            p, key=INVENTED_ARS, limits=LocalReaderLimits(max_line_chars=exact_line_chars - 1)
        )

    # 3. max_tokens
    assert (
        len(
            read_pdf_table(
                p, key=INVENTED_ARS, limits=LocalReaderLimits(max_tokens=exact_tokens)
            ).units
        )
        == 1
    )
    with pytest.raises(ElectionFileError, match="token_limit"):
        read_pdf_table(p, key=INVENTED_ARS, limits=LocalReaderLimits(max_tokens=exact_tokens - 1))

    # 4. max_rows
    assert (
        len(
            read_pdf_table(p, key=INVENTED_ARS, limits=LocalReaderLimits(max_rows=exact_rows)).units
        )
        == 1
    )
    with pytest.raises(ElectionFileError, match="row_limit"):
        read_pdf_table(p, key=INVENTED_ARS, limits=LocalReaderLimits(max_rows=exact_rows - 1))

    # 5. max_columns
    assert (
        len(
            read_pdf_table(
                p, key=INVENTED_ARS, limits=LocalReaderLimits(max_columns=exact_cols)
            ).units
        )
        == 1
    )
    with pytest.raises(ElectionFileError, match="column_limit"):
        read_pdf_table(p, key=INVENTED_ARS, limits=LocalReaderLimits(max_columns=exact_cols - 1))

    # 6. max_nesting
    assert (
        len(
            read_pdf_table(
                p, key=INVENTED_ARS, limits=LocalReaderLimits(max_nesting=exact_nesting)
            ).units
        )
        == 1
    )
    with pytest.raises(ElectionFileError, match="nesting_limit"):
        read_pdf_table(p, key=INVENTED_ARS, limits=LocalReaderLimits(max_nesting=exact_nesting - 1))
