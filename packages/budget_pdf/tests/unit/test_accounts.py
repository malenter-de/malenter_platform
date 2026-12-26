"""Reading, checking and exporting annual accounts (Ergebnisrechnung and Finanzrechnung)."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from budget_pdf.__main__ import main
from budget_pdf.export import amount_lines, write
from budget_pdf.plans import read_tables
from budget_pdf.text import Line, Page, Word
from haushaltsrecht import SCHLESWIG_HOLSTEIN
from malenter.reading import OVERALL_UNIT
from malenter.statement_checks import check

pytestmark = pytest.mark.unit


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def test_accounts_result_summary_reads_cents_and_checks_exact(
    accounts_sheet, accounts_rows
) -> None:
    rows, _ = accounts_rows("result", has_prev=True, variant=24)
    page = accounts_sheet("result", 2024, has_prev=True).rows(rows).page(75)

    reading = read_tables([page], profile=SCHLESWIG_HOLSTEIN)

    assert reading.skipped == []
    assert reading.document_kind == "annual_accounts"
    assert reading.year == 2024
    [table] = reading.tables
    assert (table.statement, table.year, table.overall, table.accounts, table.cents) == (
        "result",
        2024,
        True,
        True,
        True,
    )
    assert table.unit == OVERALL_UNIT
    assert table.document_kind == "annual_accounts"
    # Comparison column (7) is checked but NOT emitted in table.columns or row.amounts.
    assert [(c.number, c.kind, c.year) for c in table.columns] == [
        (4, "result", 2023),
        (5, "plan", 2024),
        (6, "result", 2024),
        (8, "carryover", 2025),
    ]
    assert table.comparison_column == 7
    assert 7 not in table.rows[1].amounts
    # Carryover `-` dash on income row 1 omits column 8; expense row 13 keeps its cent amount.
    assert 8 not in table.rows[1].amounts
    assert table.rows[13].amounts[8] == 1_250
    # Row 20 is negative (trailing minus in PDF).
    assert table.rows[20].amounts[6] < 0
    assert table.problems == []
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "exact"


def test_accounts_four_column_2019_summary_reads_without_previous_year(
    accounts_sheet, accounts_rows
) -> None:
    rows, _ = accounts_rows("result", has_prev=False, variant=22)
    page = accounts_sheet("result", 2019, has_prev=False).rows(rows).page(93)

    reading = read_tables([page], profile=SCHLESWIG_HOLSTEIN)

    assert reading.skipped == []
    [table] = reading.tables
    assert [(c.number, c.kind, c.year) for c in table.columns] == [
        (4, "plan", 2019),
        (5, "result", 2019),
        (7, "carryover", 2020),
    ]
    assert table.comparison_column == 6
    assert 6 not in table.rows[22].amounts
    assert table.problems == []
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "exact"


def test_accounts_detailed_items_continuation_header_and_negated_row_20(
    accounts_sheet, accounts_rows
) -> None:
    rows, _ = accounts_rows("result", has_prev=True, variant=24)
    sheet = accounts_sheet("result", 2024, has_prev=True)
    # Build page 1 with rows 1..19 and start of row 20 (with one item).
    for number in range(1, 20):
        sheet.row(
            number,
            f"Zeile {number}",
            rows[number],
            operator="=" if number in (10, 17, 18) else "+",
        )
        if number == 1:
            r1 = rows[1]
            assert isinstance(r1[0], int) and isinstance(r1[1], int) and isinstance(r1[2], int)
            sheet.item(
                "4011000",
                "Grundsteuer A",
                [r1[0] - 500, r1[1] - 500, r1[2] - 500, r1[1] - r1[2], 0],
            )
            sheet.item("4012000", "Grundsteuer B", [500, 500, 500, 0, 0])
    # Row 20 is negative, while its items are printed positive (sum(items) == -row_20).
    r20 = rows[20]
    assert isinstance(r20[0], int) and isinstance(r20[1], int) and isinstance(r20[2], int)
    sheet.row(20, "Zinsen und sonstige Finanzaufwendungen", r20, operator="-")
    item_a = [1_000, 1_000, 1_000, 0, 0]
    item_b = [-r20[0] - 1_000, -r20[1] - 1_000, -r20[2] - 1_000, (-r20[1]) - (-r20[2]), 0]
    sheet.item("5511000", "Zinsen Bund", item_a, group="55")
    p1 = sheet.page(84)

    # Page 2 repeats row 20 header with NO amounts, then continues its items, then rows 21..24.
    sheet.row(20, "Zinsen und sonstige Finanzaufwendungen", None, operator="-")
    sheet.item("5517000", "Zinsen Kreditmarkt", item_b, group="55")
    for number in range(21, 25):
        sheet.row(
            number,
            f"Zeile {number}",
            rows[number],
            operator="=" if number in (21, 22, 24) else "+",
        )
    p2 = sheet.page(85)

    reading = read_tables([p1, p2], profile=SCHLESWIG_HOLSTEIN)

    assert reading.skipped == []
    [table] = reading.tables
    assert table.pages == [84, 85]
    assert table.detailed
    assert [i.number for i in table.rows[20].items] == ["5511000", "5517000"]
    assert table.problems == []
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "exact"


def test_accounts_financial_checks_subrows_and_omitted_zero_rows(
    accounts_sheet, accounts_rows
) -> None:
    rows, subrows = accounts_rows("financial", has_prev=True, omit_zero_rows=True)
    sheet = accounts_sheet("financial", 2025, has_prev=True)
    p1 = sheet.rows({n: v for n, v in rows.items() if n <= 35}, subrows).page(87)
    p2 = sheet.rows({n: v for n, v in rows.items() if n > 35}).page(88)

    reading = read_tables([p1, p2], profile=SCHLESWIG_HOLSTEIN)

    assert reading.skipped == []
    [table] = reading.tables
    assert (table.statement, table.year, table.pages) == ("financial", 2025, [87, 88])
    assert set(table.subrows) == {"35a", "35b", "35c"}
    assert 21 not in table.rows
    # Rows 45..48 have blank comparison and blank carryover; still exact.
    assert table.rows[48].comparison is None
    assert 8 not in table.rows[48].amounts
    assert table.problems == []
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "exact"

    # Sub-rows 35a..35c are emitted in amount_lines right after row 35.
    emitted_rows = [line["row"] for line in amount_lines(1, table)]
    unique_order = list(dict.fromkeys(emitted_rows))
    idx_35 = unique_order.index(35)
    assert unique_order[idx_35 + 1 : idx_35 + 4] == ["35a", "35b", "35c"]


def test_accounts_one_cent_off_in_total_or_comparison_fails(accounts_sheet, accounts_rows) -> None:
    # 1 cent off in a total row: tolerance is 0 in cents -> status is failed, not rounding.
    rows, _ = accounts_rows("result", has_prev=True, variant=24)
    assert isinstance(rows[1][2], int)
    rows[1][2] += 1
    assert isinstance(rows[1][1], int)
    rows[1][3] = rows[1][1] - rows[1][2]  # keep comparison exact so only row 10 fails
    [table] = read_tables(
        [accounts_sheet("result", 2024).rows(rows).page(75)], profile=SCHLESWIG_HOLSTEIN
    ).tables

    verdict = check(table, profile=SCHLESWIG_HOLSTEIN)
    assert verdict.status == "failed"
    assert any(
        f.row == 10 and f.column == 6 and f.source == "rows" and not f.rounding
        for f in verdict.findings
    )

    # 1 cent off in the comparison column -> fails with source == "comparison".
    rows2, _ = accounts_rows("result", has_prev=True, variant=24)
    assert isinstance(rows2[2][3], int)
    rows2[2][3] += 1
    [table2] = read_tables(
        [accounts_sheet("result", 2024).rows(rows2).page(75)], profile=SCHLESWIG_HOLSTEIN
    ).tables

    verdict2 = check(table2, profile=SCHLESWIG_HOLSTEIN)
    assert verdict2.status == "failed"
    assert [(f.row, f.column, f.source, f.rounding) for f in verdict2.findings] == [
        (2, 7, "comparison", False)
    ]

    # Financial comparison is actual - plan: 1 cent off fails too.
    frows, fsub = accounts_rows("financial", has_prev=True)
    assert isinstance(frows[1][3], int)
    frows[1][3] -= 1
    [ftable] = read_tables(
        [accounts_sheet("financial", 2024).rows(frows, fsub).page(88)], profile=SCHLESWIG_HOLSTEIN
    ).tables

    fverdict = check(ftable, profile=SCHLESWIG_HOLSTEIN)
    assert fverdict.status == "failed"
    assert [(f.row, f.column, f.source, f.rounding) for f in fverdict.findings] == [
        (1, 7, "comparison", False)
    ]


def test_accounts_ignores_other_chapters_nachrichtlich_and_footnotes(
    accounts_sheet, accounts_rows
) -> None:
    rows, _ = accounts_rows("result", has_prev=True, variant=24)
    statement_page = accounts_sheet("result", 2024).rows(rows).page(75)

    balance_sheet = Page(
        number=10,
        lines=[
            Line([Word("Bilanz", 38, 80, 778, 786), Word("2024", 85, 110, 778, 786)]),
            Line([Word("Aktiva", 38, 80, 750, 758)]),
        ],
    )
    # Nachrichtlich page WITH a column-number line (like 2019 p.94).
    nach_page = accounts_sheet("result", 2024).page(76)
    nach_page.lines.insert(2, Line([Word("Nachrichtlich:", 38, 100, 750, 758)]))

    # Footnote page with statement title but no column-number line and no `in EUR`.
    footnote_page = Page(
        number=87,
        lines=[
            Line([Word("Ergebnisrechnung", 38, 120, 778, 786), Word("2024", 125, 150, 778, 786)]),
            Line([Word("Monate:", 38, 70, 764, 772)]),
            Line([Word("1", 38, 43, 740, 748), Word("Die", 50, 65, 740, 748)]),
        ],
    )

    reading = read_tables(
        [balance_sheet, statement_page, nach_page, footnote_page], profile=SCHLESWIG_HOLSTEIN
    )

    assert reading.skipped == [(76, "memo page (nachrichtlich)")]
    assert [t.pages for t in reading.tables] == [[75]]


def test_accounts_export_and_cli_name_kind_year_and_format_cents(
    tmp_path, accounts_sheet, accounts_rows, plan_pdf, capsys
) -> None:
    rows, _ = accounts_rows("result", has_prev=True, variant=24)
    page = accounts_sheet("result", 2024).rows(rows).page(1)
    reading = read_tables([page], profile=SCHLESWIG_HOLSTEIN)
    verdicts = [check(t, profile=SCHLESWIG_HOLSTEIN) for t in reading.tables]

    tables_path, amounts_path, _ = write(tmp_path, "accounts", "ef" * 32, reading.tables, verdicts)
    [trow] = _read_csv(tables_path)
    assert (trow["kind"], trow["statement"], trow["year"], trow["status"]) == (
        "annual_accounts",
        "result",
        "2024",
        "exact",
    )
    amounts = _read_csv(amounts_path)
    # Comparison column 7 is never written to amounts.csv.
    assert all(a["column"] != "7" for a in amounts)
    row20_actual = next(a for a in amounts if a["row"] == "20" and a["column"] == "6")
    # Cent amounts are written as decimal EUR strings (e.g. "-200.49").
    expected_cents = rows[20][2]
    assert isinstance(expected_cents, int)
    euros, rem = divmod(abs(expected_cents), 100)
    expected_str = f"-{euros}.{rem:02d}" if expected_cents < 0 else f"{euros}.{rem:02d}"
    assert row20_actual["amount"] == expected_str

    # CLI output names document kind and closing year.
    pdf_path = plan_pdf(tmp_path / "Jahresabschluss_2024.pdf", [page], "plain")
    rc = main([str(pdf_path), "--out", str(tmp_path / "cli")])
    out = capsys.readouterr().out
    assert rc == 0
    assert "annual_accounts" in out
    assert "2024" in out


def test_accounts_strips_footnote_digit_between_operator_and_label(
    accounts_sheet, accounts_rows
) -> None:
    """Footnote marks printed after row 22's `=` operator must not pollute the row label."""
    rows, _ = accounts_rows("result", has_prev=True, variant=24)
    sheet = accounts_sheet("result", 2020, has_prev=True)
    for number, values in rows.items():
        if number == 22:
            # Mirror real 2019–2023 PDFs: superscript `5` on the row-22 line before wrapped label.
            sheet.row(22, "5", values, operator="=")
            sheet.wrap("Jahresergebnis (= Zeilen 18 und 21)")
        else:
            op = "-" if number == 20 else ("=" if number in {10, 17, 18, 21, 24} else "+")
            sheet.row(number, f"Zeile {number}", values, operator=op)

    [table] = read_tables([sheet.page(97)], profile=SCHLESWIG_HOLSTEIN).tables
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "exact"
    assert table.rows[22].label == "Jahresergebnis (= Zeilen 18 und 21)"

    # Also strip a footnote digit printed inline between `=` and the label words.
    sheet_inline = accounts_sheet("result", 2021, has_prev=True)
    for number, values in rows.items():
        if number == 22:
            sheet_inline.row(22, "5 Jahresergebnis (= Zeilen 18 und 21)", values, operator="=")
        else:
            op = "-" if number == 20 else ("=" if number in {10, 17, 18, 21, 24} else "+")
            sheet_inline.row(number, f"Zeile {number}", values, operator=op)

    [table_inline] = read_tables([sheet_inline.page(101)], profile=SCHLESWIG_HOLSTEIN).tables
    assert check(table_inline, profile=SCHLESWIG_HOLSTEIN).status == "exact"
    assert table_inline.rows[22].label == "Jahresergebnis (= Zeilen 18 und 21)"
