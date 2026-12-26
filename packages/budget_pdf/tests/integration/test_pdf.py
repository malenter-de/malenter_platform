"""Reading PDF files written here: the glyph repair, and a plan from file to CSV."""

from __future__ import annotations

import csv

import pytest

from budget_pdf.__main__ import main
from budget_pdf.plans import read_tables
from budget_pdf.text import read_pages
from haushaltsrecht import SCHLESWIG_HOLSTEIN
from malenter.statement_checks import check

pytestmark = pytest.mark.integration


def test_a_font_without_unicode_map_is_repaired(tmp_path, pdf) -> None:
    path = pdf(
        tmp_path / "glyphs.pdf",
        [
            [(74, 700, "Grundsteuer B für Ärzte", "glyphs"), (300, 700, "1.852.882", "glyphs")],
            [(74, 700, "Seite 2 von 2", "plain")],
        ],
    )

    first, second = read_pages(path)

    assert [line.text for line in first.lines] == ["Grundsteuer B für Ärzte 1.852.882"]
    # Every glyph is repaired, the spaces too: the font has no map for any of them.
    assert (first.repaired, first.unknown) == (len("Grundsteuer B für Ärzte1.852.882"), 0)
    assert [line.text for line in second.lines] == ["Seite 2 von 2"]
    assert (second.repaired, second.unknown) == (0, 0)


def test_only_the_pages_asked_for_are_read(tmp_path, pdf) -> None:
    runs = [[(74, 700, f"Seite {n}", "plain")] for n in range(1, 4)]
    path = pdf(tmp_path / "three.pdf", runs)

    assert [(p.number, p.lines[0].text) for p in read_pages(path, [3, 2])] == [
        (2, "Seite 2"),
        (3, "Seite 3"),
    ]


def test_a_plan_is_read_from_its_pdf(tmp_path, sheet, table_rows, plan_pdf) -> None:
    rows = table_rows("financial")
    plan = sheet("financial", 2026)
    first = plan.rows({n: v for n, v in rows.items() if n <= 20}).page(1)
    second = plan.rows({n: v for n, v in rows.items() if n > 20}, groups=False).page(2)
    path = plan_pdf(tmp_path / "plan.pdf", [first, second])

    reading = read_tables(read_pages(path), profile=SCHLESWIG_HOLSTEIN)

    assert reading.skipped == []
    [table] = reading.tables
    assert table.pages == [1, 2]
    assert table.unit.code == "1.1.1.20"
    assert {n: [r.amounts[c] for c in range(4, 11)] for n, r in table.rows.items()} == rows
    assert table.rows[5].groups == ["441", "442", "446"]
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "exact"


def test_the_command_writes_both_files_and_says_all_is_well(
    tmp_path, sheet, table_rows, plan_pdf, capsys
) -> None:
    pages = [sheet("result").rows(table_rows("result")).page(1)]
    path = plan_pdf(tmp_path / "Haushaltsplan_2026.pdf", pages)

    status = main([str(path), "--out", str(tmp_path / "out")])

    assert status == 0
    report = capsys.readouterr().out
    assert "1 tables (1 exact, 0 rounding, 0 failed, 0 incomplete)" in report
    with (tmp_path / "out" / "Haushaltsplan_2026.amounts.csv").open(encoding="utf-8") as handle:
        assert len(list(csv.DictReader(handle))) == 26 * 6


def test_the_command_names_a_table_whose_totals_do_not_hold(
    tmp_path, sheet, table_rows, plan_pdf, capsys
) -> None:
    rows = table_rows("result")
    rows[18][1] += 1000
    path = plan_pdf(tmp_path / "plan.pdf", [sheet("result").rows(rows).page()])

    status = main([str(path), "--out", str(tmp_path / "out")])

    assert status == 1
    report = capsys.readouterr().out
    assert "failed: result Produktbudget 120101 1.1.1.20, pages [1]" in report
    assert "row 18 column 5" in report


def test_outlined_pages_in_a_pdf_are_reported_and_exported(tmp_path, pdf, capsys) -> None:
    path = pdf(
        tmp_path / "outlined.pdf",
        [
            [(74, 700, "Inhaltsverzeichnis", "plain")],
            [(292, 6, "2", "plain")],
            [(292, 6, "3", "plain")],
        ],
        curves=[0, 150, 200],
    )

    status = main([str(path), "--out", str(tmp_path / "out")])

    assert status == 0
    report = capsys.readouterr().out
    assert "2 outlined (pages 2-3)" in report
    with (tmp_path / "out" / "outlined.outlined.csv").open(encoding="utf-8") as handle:
        assert [row["page"] for row in csv.DictReader(handle)] == ["2", "3"]


def test_the_command_reports_supplement_in_its_summary(
    tmp_path, four_column_sheet, four_column_rows, plan_pdf, capsys
) -> None:
    page = (
        four_column_sheet("result", 2026, overall=True)
        .rows(four_column_rows("result", overall=True, variant=25))
        .page(26)
    )
    path = plan_pdf(tmp_path / "Nachtrag_2026.pdf", [page], "plain")

    status = main([str(path), "--out", str(tmp_path / "out")])

    assert status == 0
    report = capsys.readouterr().out
    assert "1 tables (1 exact, 0 rounding, 0 failed, 0 incomplete; supplement 1)" in report


def test_a_three_line_supplementary_plan_is_read_from_its_pdf(
    tmp_path, three_line_sheet, three_line_rows, plan_pdf, capsys
) -> None:
    rows = three_line_rows(omit_unchanged=True)
    plan = three_line_sheet(2025)
    pages = [
        plan.rows({n: v for n, v in rows.items() if n <= 17}).page(1),
        plan.rows({n: v for n, v in rows.items() if n > 17}).page(2),
    ]
    path = plan_pdf(tmp_path / "Nachtrag_2025.pdf", pages, "plain")

    status = main([str(path), "--out", str(tmp_path / "out")])

    assert status == 0
    report = capsys.readouterr().out
    assert "1 tables (1 exact, 0 rounding, 0 failed, 0 incomplete; supplement 1)" in report
    with (tmp_path / "out" / "Nachtrag_2025.amounts.csv").open(encoding="utf-8") as handle:
        amounts = list(csv.DictReader(handle))
    row29_col5 = [a for a in amounts if a["row"] == "29" and a["column"] == "5"]
    assert len(row29_col5) == 1
    assert (row29_col5[0]["amount"], row29_col5[0]["part"], row29_col5[0]["kind"]) == (
        "-600",
        "change",
        "plan",
    )


def test_invisible_clipped_and_covered_text_is_skipped(tmp_path) -> None:
    """White/near-white text, clipped text, and text painted behind an opaque box are ignored."""
    stream = (
        b"0 g BT /F1 8 Tf 1 0 0 1 110 750 Tm (Visible) Tj ET\n"
        b"1 g BT /F1 8 Tf 1 0 0 1 110 735 Tm (WhiteHidden) Tj ET\n"
        b"0.95 g BT /F1 8 Tf 1 0 0 1 110 720 Tm (GrayHidden) Tj ET\n"
        b"q 100 680 200 40 re W* n "
        b"0 g BT /F1 8 Tf 1 0 0 1 50 700 Tm (ClippedLeft) Tj ET "
        b"0 g BT /F1 8 Tf 1 0 0 1 110 700 Tm (InsideClip) Tj ET Q\n"
        b"0 g BT /F1 8 Tf 1 0 0 1 110 660 Tm (UnderBox) Tj ET\n"
        b"0.95 g 105 655 80 15 re f\n"
        b"0 g BT /F1 8 Tf 1 0 0 1 110 660 Tm (OverBox) Tj ET\n"
    )
    objects = [
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"endstream",
        b"<< /Type /Page /Parent 4 0 R /MediaBox [0 0 595 842] /Contents 2 0 R"
        b" /Resources << /Font << /F1 1 0 R >> >> >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Catalog /Pages 4 0 R >>",
    ]
    out = b"%PDF-1.7\n"
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 5 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        xref,
    )
    path = tmp_path / "hidden.pdf"
    path.write_bytes(out)

    [page] = list(read_pages(path))

    assert [line.text for line in page.lines] == ["Visible", "InsideClip", "OverBox"]


def test_translucent_fill_rectangle_does_not_hide_text(tmp_path) -> None:
    """A translucent (/ca < 1) or non-normal blend highlight over text keeps the text visible."""
    stream = (
        b"0 g BT /F1 8 Tf 1 0 0 1 110 750 Tm (Highlighted) Tj ET\n"
        b"q /GS1 gs 1 1 0 rg 105 745 80 15 re f Q\n"
        b"0 g BT /F1 8 Tf 1 0 0 1 110 720 Tm (Multiplied) Tj ET\n"
        b"q /GS2 gs 1 1 0 rg 105 715 80 15 re f Q\n"
        b"0 g BT /F1 8 Tf 1 0 0 1 110 690 Tm (OpaqueCovered) Tj ET\n"
        b"1 g 105 685 80 15 re f\n"
    )
    objects = [
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"endstream",
        b"<< /Type /Page /Parent 4 0 R /MediaBox [0 0 595 842] /Contents 2 0 R"
        b" /Resources << /Font << /F1 1 0 R >>"
        b" /ExtGState << /GS1 << /Type /ExtGState /ca 0.3 >>"
        b" /GS2 << /Type /ExtGState /BM /Multiply >> >> >> >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Catalog /Pages 4 0 R >>",
    ]
    out = b"%PDF-1.7\n"
    offsets = []
    for number, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 5 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        xref,
    )
    path = tmp_path / "translucent.pdf"
    path.write_bytes(out)

    [page] = list(read_pages(path))

    assert [line.text for line in page.lines] == ["Highlighted", "Multiplied"]
