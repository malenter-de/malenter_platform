"""Reading partial plans from pages built word by word at the plans' positions."""

from __future__ import annotations

import pytest

from budget_pdf.plans import read_tables
from budget_pdf.text import UNKNOWN
from haushaltsrecht import SCHLESWIG_HOLSTEIN
from haushaltsrecht.state_forms import FINANCING_ROW_LABELS
from malenter.reading import Unit
from malenter.statement_checks import check

pytestmark = pytest.mark.unit


def test_a_result_plan_on_one_page_is_read_whole(sheet, table_rows) -> None:
    rows = table_rows("result")
    page = sheet("result", 2026).rows(rows).page()

    reading = read_tables([page], profile=SCHLESWIG_HOLSTEIN)

    assert reading.skipped == []
    [table] = reading.tables
    assert (table.statement, table.year, table.pages) == ("result", 2026, [1])
    assert table.unit == Unit("Produktbudget", "120101", "1.1.1.20", "Haupt- und Personalamt")
    assert [(c.number, c.kind, c.year) for c in table.columns] == [
        (4, "result", 2024),
        (5, "plan", 2025),
        (6, "plan", 2026),
        (7, "plan", 2027),
        (8, "plan", 2028),
        (9, "plan", 2029),
    ]
    assert {n: [r.amounts[c] for c in range(4, 10)] for n, r in table.rows.items()} == rows
    assert table.rows[5].groups == ["441", "442", "446"]
    assert table.rows[12].label == "Zeile 12"
    assert table.problems == []
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "exact"


def test_the_commitment_column_has_no_year(sheet, table_rows) -> None:
    page = sheet("financial", 2026).rows(table_rows("financial")).page()

    [table] = read_tables([page], profile=SCHLESWIG_HOLSTEIN).tables

    assert [(c.number, c.kind, c.year) for c in table.columns][2:4] == [
        (6, "plan", 2026),
        (7, "commitment", None),
    ]
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "exact"


def test_a_label_wraps_onto_the_next_page(sheet, table_rows) -> None:
    rows = table_rows("financial")
    plan = sheet("financial")
    plan.rows({n: v for n, v in rows.items() if n <= 15})
    first = plan.page(1)
    plan.wrap("und Gebühren")
    plan.rows({n: v for n, v in rows.items() if n > 15}, groups=False)
    second = plan.page(2)

    [table] = read_tables([first, second], profile=SCHLESWIG_HOLSTEIN).tables

    assert table.pages == [1, 2]
    assert table.rows[15].label == "Zeile 15 und Gebühren"
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "exact"


def test_pages_printed_out_of_order_find_their_table(sheet, table_rows) -> None:
    rows = table_rows("result")
    plan = sheet("result")
    first = plan.rows({n: v for n, v in rows.items() if n <= 12}).page(7)
    second = plan.rows({n: v for n, v in rows.items() if n > 12}, groups=False).page(6)

    [table] = read_tables([second, first], profile=SCHLESWIG_HOLSTEIN).tables

    assert table.pages == [6, 7]
    assert list(table.rows) == list(range(1, 27))
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "exact"


def test_a_page_starting_again_at_row_one_is_a_table_of_its_own(sheet, table_rows) -> None:
    rows = table_rows("result")
    plan = sheet("result")
    summary = plan.rows(rows).page(1)
    detail = plan.rows(rows).page(2)

    reading = read_tables([summary, detail], profile=SCHLESWIG_HOLSTEIN)

    assert [t.pages for t in reading.tables] == [[1], [2]]
    assert all(t.problems == [] for t in reading.tables)


def test_units_are_read_from_general_to_specific(sheet, table_rows) -> None:
    units = (
        ("Sachgebietsbudget", "12", "Hauptamt"),
        ("Produktgruppe", "111", "Verwaltungssteuerung"),
    )
    page = sheet("result", 2021, units).rows(table_rows("result")).page()

    [table] = read_tables([page], profile=SCHLESWIG_HOLSTEIN).tables

    assert table.parents == [Unit("Sachgebietsbudget", "12", None, "Hauptamt")]
    assert table.unit == Unit("Produktgruppe", "111", None, "Verwaltungssteuerung")


def test_a_wrapped_level_and_a_wrapped_name_are_joined(sheet, table_rows) -> None:
    units = (
        ("Sachbereichs- /", "3", "Soziales"),
        ("Sonderbudget",),
        ("Budgetgruppe", "3311", "3.1.1.", "Hilfen nach dem Zwölften Buch"),
        ("", "Sozialgesetzbuch (SGB XII)"),
        ("Produktgruppe",),
    )
    page = sheet("result", 2023, units).rows(table_rows("result")).page()

    [table] = read_tables([page], profile=SCHLESWIG_HOLSTEIN).tables

    assert table.parents == [Unit("Sachbereichs- / Sonderbudget", "3", None, "Soziales")]
    assert table.unit == Unit(
        "Budgetgruppe",
        "3311",
        "3.1.1",
        "Hilfen nach dem Zwölften Buch Sozialgesetzbuch (SGB XII)",
    )


def test_items_below_a_row_are_its_breakdown(sheet, table_rows) -> None:
    rows = table_rows("result")
    plan = sheet("result")
    for number, values in rows.items():
        plan.row(number, f"Zeile {number}", list(values))
        if number == 1:
            first = [values[c] - 100 for c in range(6)]
            plan.item("4011000", "Grundsteuer A", first)
            plan.wrap("und B")
            plan.item("4013000", "Gewerbesteuer", [100] * 6)
    [table] = read_tables([plan.page()], profile=SCHLESWIG_HOLSTEIN).tables

    [a, b] = table.rows[1].items
    assert (a.number, a.label, a.row) == ("4011000", "Grundsteuer A und B", 1)
    assert b.amounts == dict.fromkeys(range(4, 10), 100)
    assert table.detailed
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "exact"


def test_items_that_do_not_add_up_fail_the_check(sheet, table_rows) -> None:
    rows = table_rows("result")
    plan = sheet("result")
    for number, values in rows.items():
        plan.row(number, f"Zeile {number}", list(values))
        if number == 2:
            plan.item("4021000", "Hundesteuer", [values[0] - 5000, *values[1:]])
    [table] = read_tables([plan.page()], profile=SCHLESWIG_HOLSTEIN).tables

    verdict = check(table, profile=SCHLESWIG_HOLSTEIN)

    assert verdict.status == "failed"
    [finding] = verdict.findings
    assert (finding.row, finding.column, finding.source) == (2, 4, "items")


def test_a_blank_cell_of_an_item_counts_as_zero(sheet, table_rows) -> None:
    rows = table_rows("result")
    plan = sheet("result")
    for number, values in rows.items():
        plan.row(number, f"Zeile {number}", list(values))
        if number == 3:
            plan.item("4110000", "Zuweisungen", [values[0], values[1], None, *values[3:]])
            plan.item("4120000", "Zuschüsse", [0, 0, values[2], 0, 0, 0])
    [table] = read_tables([plan.page()], profile=SCHLESWIG_HOLSTEIN).tables

    assert 6 not in table.rows[3].items[0].amounts
    assert table.problems == []
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "exact"


def test_items_below_a_total_row_are_kept_apart(sheet, table_rows) -> None:
    rows = table_rows("financial")
    plan = sheet("financial").rows(rows)
    plan.item("6927000", "Kreditaufnahme für Investitionen", [3, 4, 5, 0, 6, 7, 8])
    [table] = read_tables([plan.page()], profile=SCHLESWIG_HOLSTEIN).tables

    assert table.rows[36].items == []
    [extra] = table.extra
    assert (extra.number, extra.row) == ("6927000", 36)
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "exact"


def test_a_missing_amount_makes_the_table_incomplete(sheet, table_rows) -> None:
    rows = table_rows("result")
    rows[4] = [rows[4][0], None, *rows[4][2:]]
    [table] = read_tables([sheet("result").rows(rows).page()], profile=SCHLESWIG_HOLSTEIN).tables

    assert table.problems == ["row 4: no amount in column [5]"]
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "incomplete"


def test_a_row_number_printed_twice_is_reported(sheet, table_rows) -> None:
    rows = table_rows("result")
    plan = sheet("result")
    for number, values in rows.items():
        plan.row(number, f"Zeile {number}", list(values))
        if number == 20:
            plan.row(20, "Zeile 20 noch einmal", list(values))
            plan.item("6937000", "Kassenkredite", list(values))
    [table] = read_tables([plan.page(3)], profile=SCHLESWIG_HOLSTEIN).tables

    assert table.problems == [
        "page 3: row number 20 again after 20",
        "page 3: item 6937000 below no row",
    ]
    assert table.rows[20].items == []
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "incomplete"


def financing_rows(rows: dict[int, list[int]]) -> dict[int, list[int]]:
    """Add the financing rows 37 to 43 below row 36, with a row 43 that holds."""
    financing = {n: [1_000 * n + 3 * c for c in range(7)] for n in range(37, 43)}
    financing[43] = [
        sum(financing[n][c] for n in (37, 38, 39)) - sum(financing[n][c] for n in (40, 41, 42))
        for c in range(7)
    ]
    return {**rows, **financing}


def test_a_row_numbered_like_the_one_above_it_fills_the_gap_below(sheet, table_rows) -> None:
    rows = financing_rows(table_rows("financial"))
    plan = sheet("financial")
    for number, values in rows.items():
        printed = 38 if number == 39 else number
        plan.row(printed, f"Zeile {number}", list(values))
        if number == 39:
            plan.item("6937000", "Kassenkredite", list(values))
    [table] = read_tables([plan.page(305)], profile=SCHLESWIG_HOLSTEIN).tables

    assert table.problems == []
    assert table.notes == ["page 305: row 39 printed as 38"]
    assert table.rows[39].label == "Zeile 39"
    assert [item.number for item in table.rows[39].items] == ["6937000"]
    assert table.rows[38].items == []
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "exact"


def test_a_repeated_row_number_with_no_row_below_it_on_the_page_is_reported(
    sheet, table_rows
) -> None:
    rows = financing_rows(table_rows("financial"))
    plan = sheet("financial")
    for number, values in rows.items():
        if number == 40:
            first = plan.page(304)
        plan.row(38 if number == 39 else number, f"Zeile {number}", list(values))
    second = plan.page(305)
    [table] = read_tables([first, second], profile=SCHLESWIG_HOLSTEIN).tables

    assert table.problems == ["page 304: row number 38 again after 38"]
    assert table.notes == []
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "incomplete"


def test_financing_rows_37_to_43_and_their_items_are_read_and_checked(sheet, table_rows) -> None:
    rows = financing_rows(table_rows("financial"))
    plan = sheet("financial")
    for number, values in rows.items():
        plan.row(number, f"Zeile {number}", list(values))
        if number == 37:
            plan.item("6927000", "Kreditaufnahme Kreditinstitute", list(values))
        if number == 40:
            part_a = [700] * 7
            part_b = [118_800 if v >= 119_500 else 0 for v in values]
            part_c = [v - a - b for v, a, b in zip(values, part_a, part_b, strict=True)]
            plan.item("7922000", "Tilgung Kreis/Gem.", part_a)
            plan.item("7926000", "Tilgung sonst. öff. Bereich", part_b)
            plan.item("7927000", "Tilgung Kreditinstitute", part_c)
    [table] = read_tables([plan.page(373)], profile=SCHLESWIG_HOLSTEIN).tables

    assert table.problems == []
    assert table.extra == []
    assert [item.number for item in table.rows[37].items] == ["6927000"]
    assert [item.number for item in table.rows[40].items] == ["7922000", "7926000", "7927000"]
    assert all(item.row == 40 for item in table.rows[40].items)
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "exact"

    # A wrong row 43 total fails the form check.
    table.rows[43].amounts[6] += 100
    verdict = check(table, profile=SCHLESWIG_HOLSTEIN)
    assert verdict.status == "failed"
    assert [(f.row, f.column, f.source) for f in verdict.findings] == [(43, 6, "rows")]


def test_financing_row_for_account_maps_statutory_account_groups() -> None:
    assert SCHLESWIG_HOLSTEIN.financing_row_for_account("6927000") == 37
    assert SCHLESWIG_HOLSTEIN.financing_row_for_account("6950000") == 38
    assert SCHLESWIG_HOLSTEIN.financing_row_for_account("6937000") == 39
    assert SCHLESWIG_HOLSTEIN.financing_row_for_account("7922000") == 40
    assert SCHLESWIG_HOLSTEIN.financing_row_for_account("7926000") == 40
    assert SCHLESWIG_HOLSTEIN.financing_row_for_account("7927000") == 40
    assert SCHLESWIG_HOLSTEIN.financing_row_for_account("7950000") == 41
    assert SCHLESWIG_HOLSTEIN.financing_row_for_account("7937000") == 42
    # Five-digit product numbers and non-financing accounts are not mapped.
    assert SCHLESWIG_HOLSTEIN.financing_row_for_account("61200") is None
    assert SCHLESWIG_HOLSTEIN.financing_row_for_account("69200") is None
    assert SCHLESWIG_HOLSTEIN.financing_row_for_account("4011000") is None
    assert SCHLESWIG_HOLSTEIN.financing_row_for_account("7851000") is None
    assert SCHLESWIG_HOLSTEIN.financing_row_for_account(None) is None
    assert set(FINANCING_ROW_LABELS) == {37, 38, 39, 40, 41, 42}


def test_a_page_footer_is_no_row(sheet, table_rows) -> None:
    plan = sheet("result").rows(table_rows("result"))
    page_counter = plan.amounts([None, None, 93], 0) + plan.amounts([None, None, 621], 0)
    plan.line(page_counter)
    [table] = read_tables([plan.page()], profile=SCHLESWIG_HOLSTEIN).tables

    assert table.problems == []
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "exact"


def test_a_page_without_column_numbers_is_skipped_with_its_reason(sheet, table_rows) -> None:
    page = sheet("result").rows(table_rows("result")).page(9)
    page.lines = [line for line in page.lines if line.text != "1 2 3 4 5 6 7 8 9"]

    reading = read_tables([page], profile=SCHLESWIG_HOLSTEIN)

    assert reading.tables == []
    assert reading.skipped == [(9, "no column-number line")]


def test_a_page_without_a_unit_is_skipped_with_its_reason(sheet, table_rows) -> None:
    page = sheet("result", units=()).rows(table_rows("result")).page(4)

    reading = read_tables([page], profile=SCHLESWIG_HOLSTEIN)

    assert reading.skipped == [(4, "no budget unit")]


def test_pages_that_are_no_partial_plan_are_passed_over(sheet) -> None:
    page = sheet("result").page(1)
    page.lines = page.lines[1:]

    reading = read_tables([page], profile=SCHLESWIG_HOLSTEIN)

    assert (reading.pages, reading.tables, reading.skipped) == (1, [], [])


def test_outlined_pages_are_counted_and_listed_by_number(sheet, table_rows) -> None:
    normal = sheet("result").rows(table_rows("result")).page(1)
    outlined_a = sheet("result").page(2)
    outlined_a.lines = []
    outlined_a.curves = 250
    outlined_b = sheet("result").page(5)
    outlined_b.lines = []
    outlined_b.curves = 120

    reading = read_tables([normal, outlined_a, outlined_b], profile=SCHLESWIG_HOLSTEIN)

    assert len(reading.tables) == 1
    assert reading.outlined == [2, 5]


@pytest.mark.parametrize(
    ("title_text", "expected_supplement"),
    [
        ("Teilergebnisplan 2025 - 1.Nachtrag", 1),
        ("Teilergebnisplan 2025 -1.Nachtrag", 1),
        ("Teilergebnisplan 2025 - 1. Nachtrag", 1),
        ("Teilergebnisplan 2025 -2. Nachtrag", 2),
    ],
)
def test_a_supplementary_four_column_partial_plan_is_read(
    four_column_sheet, four_column_rows, title_text: str, expected_supplement: int
) -> None:
    rows = four_column_rows("result", overall=False)
    page = four_column_sheet("result", 2025, title_text=title_text).rows(rows).page(24)

    reading = read_tables([page], profile=SCHLESWIG_HOLSTEIN)

    assert reading.skipped == []
    [table] = reading.tables
    assert (table.statement, table.year, table.supplement, table.overall) == (
        "result",
        2025,
        expected_supplement,
        False,
    )
    assert table.unit == Unit("Budgetgruppe", "1201", "1.1.1", "Verwaltungssteuerung und -Service")
    assert [(c.number, c.kind, c.year, c.part) for c in table.columns] == [
        (4, "plan", 2025, "previous"),
        (5, "plan", 2025, "more"),
        (6, "plan", 2025, "less"),
        (7, "plan", 2025, "new"),
    ]
    # Unchanged rows (row 3) carry no amount in columns 5 and 6.
    assert set(table.rows[3].amounts) == {4, 7}
    assert table.problems == []
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "exact"


@pytest.mark.parametrize("variant", [24, 25])
def test_an_overall_supplementary_result_plan_is_read(
    four_column_sheet, four_column_rows, variant: int
) -> None:
    rows = four_column_rows("result", overall=True, variant=variant)
    page = four_column_sheet("result", 2026, overall=True).rows(rows).page(26)

    reading = read_tables([page], profile=SCHLESWIG_HOLSTEIN)

    assert reading.skipped == []
    [table] = reading.tables
    assert (table.statement, table.year, table.supplement, table.overall) == (
        "result",
        2026,
        1,
        True,
    )
    assert table.unit == Unit("", None, None, "")
    assert table.parents == []
    assert table.problems == []
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "exact"


def test_an_overall_supplementary_financial_plan_spans_pages(
    four_column_sheet, four_column_rows
) -> None:
    rows = four_column_rows("financial", overall=True)
    plan = four_column_sheet("financial", 2026, overall=True)
    first = plan.rows({n: v for n, v in rows.items() if n <= 35}).page(29)
    second = plan.rows({n: v for n, v in rows.items() if n > 35}).page(30)

    reading = read_tables([first, second], profile=SCHLESWIG_HOLSTEIN)

    assert reading.skipped == []
    [table] = reading.tables
    assert (table.statement, table.year, table.supplement, table.overall, table.pages) == (
        "financial",
        2026,
        1,
        True,
        [29, 30],
    )
    assert table.unit == Unit("", None, None, "")
    assert table.problems == []
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "exact"


def test_dated_overall_plans_are_read_directly(sheet, table_rows) -> None:
    res_page = sheet("result", 2026, units=()).rows(_overall_result_rows()).page(10)
    res_page.lines[0].words[0].text = "Ergebnisplan"
    fin_page = sheet("financial", 2026, units=()).rows(table_rows("financial")).page(12)
    fin_page.lines[0].words[0].text = "Finanzplan"

    reading = read_tables([res_page, fin_page], profile=SCHLESWIG_HOLSTEIN)

    assert reading.skipped == []
    assert [(t.statement, t.year, t.overall, t.pages) for t in reading.tables] == [
        ("result", 2026, True, [10]),
        ("financial", 2026, True, [12]),
    ]


def test_a_four_column_row_missing_previous_or_new_is_incomplete(
    four_column_sheet, four_column_rows
) -> None:
    rows = four_column_rows("result", overall=False)
    rows[1] = [rows[1][0], rows[1][1], rows[1][2], None]
    [table] = read_tables(
        [four_column_sheet("result", 2025).rows(rows).page()], profile=SCHLESWIG_HOLSTEIN
    ).tables

    assert table.problems == ["row 1: no amount in column [7]"]
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "incomplete"


def test_a_three_line_supplementary_financial_plan_is_read_across_pages(
    three_line_sheet, three_line_rows
) -> None:
    rows = three_line_rows()
    plan = three_line_sheet(2025)
    p1 = plan.rows({n: v for n, v in rows.items() if n <= 17}).page(29)
    p2 = plan.rows({n: v for n, v in rows.items() if 18 <= n <= 34}).page(30)
    p3 = plan.rows({n: v for n, v in rows.items() if n >= 35}).page(31)

    reading = read_tables([p1, p2, p3], profile=SCHLESWIG_HOLSTEIN)

    assert reading.skipped == []
    [table] = reading.tables
    assert (table.statement, table.year, table.supplement, table.overall, table.pages) == (
        "financial",
        2025,
        1,
        False,
        [29, 30, 31],
    )
    assert [(c.number, c.kind, c.year, c.part) for c in table.columns[:6]] == [
        (4, "plan", 2025, "previous"),
        (5, "plan", 2025, "change"),
        (6, "plan", 2025, "new"),
        (7, "commitment", 2025, "previous"),
        (8, "commitment", 2025, "change"),
        (9, "commitment", 2025, "new"),
    ]
    assert len(table.columns) == 15
    assert table.columns[-1].number == 18
    assert table.columns[-1].year == 2028
    # Row 29 has a negative change (-600) in column 5 and a positive change (+1500) in column 8.
    assert table.rows[29].amounts[5] == -600
    assert table.rows[29].amounts[8] == 1500
    # Wrapped groups on row 5 (across a), b), and standalone line before c)) and wrapped label on 27.
    assert table.rows[5].groups == ["641", "642", "646"]
    assert table.rows[27].label == "Zeile 27 für Investitionen und Förderung"
    assert table.problems == []
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "exact"


def test_a_three_line_row_without_a_b_line_gives_no_change_amounts(
    three_line_sheet, three_line_rows
) -> None:
    rows = three_line_rows(omit_unchanged=True)
    page = three_line_sheet(2025).rows(rows, wrap=False).page(29)

    [table] = read_tables([page], profile=SCHLESWIG_HOLSTEIN).tables

    # Row 12 is unchanged and had its b) line omitted: no amounts in change columns 5, 8, 11, 14, 17.
    assert all(col not in table.rows[12].amounts for col in (5, 8, 11, 14, 17))
    assert table.problems == []
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "exact"


def test_a_three_line_row_missing_c_line_is_incomplete(three_line_sheet, three_line_rows) -> None:
    rows = three_line_rows()
    plan = three_line_sheet(2025)
    for number, triples in rows.items():
        plan.row(number, f"Zeile {number}", triples, skip_c=(number == 10))
    [table] = read_tables([plan.page(29)], profile=SCHLESWIG_HOLSTEIN).tables

    assert table.problems == ["row 10: no amount in column [6, 9, 12, 15, 18]"]
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "incomplete"


@pytest.mark.parametrize(
    "heading",
    [
        "Teilfinanzplan 2025, B. Investitionsmaßnahmen",
        "Teilfinanzplan 2025 - B. Investitionsmaßnahmen",
    ],
)
def test_investment_measures_page_of_a_yearly_plan_is_passed_over(sheet, heading: str) -> None:
    plan = sheet("financial", 2025)
    page = plan.page(119)
    page.lines = [
        page.lines[0].__class__(plan.words(38, heading, 776)),
        page.lines[1],
    ]

    reading = read_tables([page], profile=SCHLESWIG_HOLSTEIN)

    assert reading.tables == []
    assert reading.skipped == [
        (119, "Teilfinanzplan B (project investment list; not yet read)"),
    ]


def test_a_stray_word_in_the_three_line_amount_area_is_reported(
    three_line_sheet, three_line_rows
) -> None:
    rows = three_line_rows()
    plan = three_line_sheet(2025).rows(rows, wrap=False)
    page = plan.page(29)
    # Insert a detached minus sign between the first b) mark and its amount on row 1.
    col_line = next(i for i, line in enumerate(page.lines) if line.words[0].text == "1")
    row1_b = next(line for line in page.lines[col_line + 1 :] if line.words[0].text == "b)")
    centre = plan.slot_centre(0)
    row1_b.words.insert(1, plan.word(centre - 15.0, "-", row1_b.y0))

    [table] = read_tables([page], profile=SCHLESWIG_HOLSTEIN).tables

    assert any("unexpected text" in problem and "row 1" in problem for problem in table.problems)
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "incomplete"


def test_a_six_column_supplementary_financial_plan_is_read_across_pages(
    six_column_sheet, six_column_rows
) -> None:
    rows = six_column_rows()
    plan = six_column_sheet(2026)
    p1 = plan.rows({n: v for n, v in rows.items() if n <= 34}).page(66)
    p2 = plan.rows({n: v for n, v in rows.items() if n >= 35}).page(67)

    reading = read_tables([p1, p2], profile=SCHLESWIG_HOLSTEIN)

    assert reading.skipped == []
    [table] = reading.tables
    assert (table.statement, table.year, table.supplement, table.overall, table.pages) == (
        "financial",
        2026,
        1,
        False,
        [66, 67],
    )
    assert [(c.number, c.kind, c.year, c.part) for c in table.columns] == [
        (4, "plan", 2026, "previous"),
        (5, "plan", 2026, "change"),
        (6, "plan", 2026, "new"),
        (7, "commitment", 2026, "previous"),
        (8, "commitment", 2026, "change"),
        (9, "commitment", 2026, "new"),
    ]
    assert table.problems == []
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "exact"


def test_an_unknown_shape_in_an_optional_amount_column_makes_the_table_incomplete(
    four_column_sheet, four_column_rows
) -> None:
    rows = four_column_rows("result", overall=False, variant=27)
    # Row 3 is unchanged (more=None, less=None); inject an unknown-shape token into col 5 (`more`).
    plan = four_column_sheet("result", 2026).rows(rows)
    page = plan.page(33)
    row3 = next(line for line in page.lines if line.words and line.words[0].text == "3")
    col5_x = plan.centre(5) + 10.0
    row3.words.insert(-1, plan.word(col5_x, f"1{UNKNOWN}0", row3.y0))

    [table] = read_tables([page], profile=SCHLESWIG_HOLSTEIN).tables

    assert any("row 3" in problem and "unknown shape" in problem for problem in table.problems)
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "incomplete"


def test_an_unknown_shape_in_an_outlined_unit_name_is_noted_and_status_follows_arithmetic(
    four_column_sheet, four_column_rows
) -> None:
    rows = four_column_rows("result", overall=False, variant=27)
    page = (
        four_column_sheet(
            "result", 2026, units=(("Produkt", "12210", f"{UNKNOWN}ffentliche Ordnung"),)
        )
        .rows(rows)
        .page(44)
    )
    page.decoded = True

    [table] = read_tables([page], profile=SCHLESWIG_HOLSTEIN).tables

    assert table.unit.name == f"{UNKNOWN}ffentliche Ordnung"
    assert table.problems == []
    assert table.notes == [f"page 44: unknown shape in unit ({UNKNOWN}ffentliche Ordnung)"]
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "exact"

    # When arithmetic also fails, the verdict is failed (not hidden by the note).
    table.rows[10].amounts[7] += 500
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "failed"


def test_an_unknown_shape_in_an_outlined_unit_level_keeps_the_table_incomplete(
    four_column_sheet, four_column_rows
) -> None:
    rows = four_column_rows("result", overall=False, variant=27)
    page = (
        four_column_sheet("result", 2026, units=((f"Pr{UNKNOWN}dukt", "12210", "Ordnung"),))
        .rows(rows)
        .page(44)
    )
    page.decoded = True

    [table] = read_tables([page], profile=SCHLESWIG_HOLSTEIN).tables

    assert any(
        "page 44" in problem and "unknown shape in unit" in problem for problem in table.problems
    )
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "incomplete"


def test_an_unknown_shape_in_an_outlined_row_label_is_noted_and_stays_exact(
    four_column_sheet, four_column_rows
) -> None:
    rows = four_column_rows("result", overall=False, variant=27)
    plan = four_column_sheet("result", 2026)
    for number, values in rows.items():
        label = f"As{UNKNOWN}l" if number == 2 else f"Zeile {number}"
        plan.row(number, label, list(values))
        if number == 3:
            plan.line(plan.words(74, f"Kontokorrent{UNKNOWN}", 0), gap=8.0)
    page = plan.page(137)
    page.decoded = True

    [table] = read_tables([page], profile=SCHLESWIG_HOLSTEIN).tables

    assert table.problems == []
    assert table.rows[2].label == f"As{UNKNOWN}l"
    assert table.rows[3].label == f"Zeile 3 Kontokorrent{UNKNOWN}"
    assert table.notes == [
        f"page 137: row 2: unknown shape in label (As{UNKNOWN}l)",
        f"page 137: row 3: unknown shape in label (Kontokorrent{UNKNOWN})",
    ]
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "exact"


def test_a_written_table_page_with_many_vector_curves_is_still_read(
    four_column_sheet, four_column_rows
) -> None:
    rows = four_column_rows("result", overall=False, variant=27)
    page = four_column_sheet("result", 2026).rows(rows).page(12)
    page.curves = 10_000

    assert not page.outlined
    reading = read_tables([page], profile=SCHLESWIG_HOLSTEIN)
    assert reading.outlined == []
    assert len(reading.tables) == 1
    assert check(reading.tables[0], profile=SCHLESWIG_HOLSTEIN).status == "exact"


def _overall_result_rows(base: int = 100) -> dict[int, list[int]]:
    """Build consistent Muster 1 overall result rows 1..22 across six columns."""
    r1 = [base * (i + 1) for i in range(6)]
    r5 = [50 * (i + 1) for i in range(6)]
    r10 = [a + b for a, b in zip(r1, r5, strict=True)]
    r11 = [40 * (i + 1) for i in range(6)]
    r13 = [30 * (i + 1) for i in range(6)]
    r17 = [a + b for a, b in zip(r11, r13, strict=True)]
    r18 = [a - b for a, b in zip(r10, r17, strict=True)]
    r19 = [5] * 6
    r20 = [15] * 6
    r21 = [-10] * 6
    r22 = [a + b for a, b in zip(r18, r21, strict=True)]
    rows: dict[int, list[int]] = {n: [0] * 6 for n in range(1, 23)}
    rows.update(
        {
            1: r1,
            5: r5,
            10: r10,
            11: r11,
            13: r13,
            17: r17,
            18: r18,
            19: r19,
            20: r20,
            21: r21,
            22: r22,
        }
    )
    return rows


def test_dated_overall_result_plan_is_read_when_no_gesamtbudget_partial_exists(
    sheet, table_rows
) -> None:
    ov_res_page = sheet("result", 2024, units=()).rows(_overall_result_rows()).page(10)
    ov_res_page.lines[0].words[0].text = "Ergebnisplan"
    ov_fin_page = sheet("financial", 2024, units=()).rows(table_rows("financial")).page(12)
    ov_fin_page.lines[0].words[0].text = "Finanzplan"
    part_page = (
        sheet("result", 2024, units=(("Budgetgruppe", "1201", "1.1.1", "Verwaltung"),))
        .rows(table_rows("result"))
        .page(20)
    )

    reading = read_tables([ov_res_page, ov_fin_page, part_page], profile=SCHLESWIG_HOLSTEIN)

    assert reading.skipped == []
    assert len(reading.tables) == 3
    ov_res_table, ov_fin_table, part_table = reading.tables
    assert (
        ov_res_table.statement,
        ov_res_table.year,
        ov_res_table.overall,
        ov_res_table.unit,
        ov_res_table.pages,
    ) == (
        "result",
        2024,
        True,
        Unit("", None, None, ""),
        [10],
    )
    assert check(ov_res_table, profile=SCHLESWIG_HOLSTEIN).status == "exact"
    assert (
        ov_fin_table.statement,
        ov_fin_table.year,
        ov_fin_table.overall,
        ov_fin_table.unit,
        ov_fin_table.pages,
    ) == (
        "financial",
        2024,
        True,
        Unit("", None, None, ""),
        [12],
    )
    assert (part_table.statement, part_table.overall, part_table.unit.key) == (
        "result",
        False,
        "1201",
    )


@pytest.mark.parametrize("root_level", ["Gesamtbudget", "Kernhaushalt"])
def test_dated_overall_result_plan_is_read_even_when_whole_budget_partial_exists(
    sheet, table_rows, root_level: str
) -> None:
    """Dated overall result plans stay read alongside whole-budget partial plans of any level word."""
    ov_res_page = sheet("result", 2024, units=()).rows(_overall_result_rows()).page(10)
    ov_res_page.lines[0].words[0].text = "Ergebnisplan"
    root_page = (
        sheet("result", 2024, units=((root_level, "0", root_level),))
        .rows(table_rows("result"))
        .page(15)
    )
    part_page = (
        sheet("result", 2024, units=(("Budgetgruppe", "1201", "1.1.1", "Verwaltung"),))
        .rows(table_rows("result"))
        .page(20)
    )

    reading = read_tables([ov_res_page, root_page, part_page], profile=SCHLESWIG_HOLSTEIN)

    assert reading.skipped == []
    assert len(reading.tables) == 3
    ov_table, root_table, part_table = reading.tables
    assert (ov_table.statement, ov_table.year, ov_table.overall, ov_table.unit, ov_table.pages) == (
        "result",
        2024,
        True,
        Unit("", None, None, ""),
        [10],
    )
    assert check(ov_table, profile=SCHLESWIG_HOLSTEIN).status == "exact"
    assert (root_table.overall, root_table.unit.level) == (False, root_level)
    assert (part_table.overall, part_table.unit.level) == (False, "Budgetgruppe")


def test_plans_reader_uses_handed_profile_framework_patterns_and_max_row(
    sheet, table_rows, pivot_plan_sheet
) -> None:
    """L5/L6: read_tables obeys the handed StateProfile's framework regexes and max_form_row."""
    import re
    from dataclasses import replace

    custom_fw = replace(
        SCHLESWIG_HOLSTEIN.product_framework,
        printed_code_pattern=re.compile(r"^(X-\d+\.\d+)$"),
    )
    custom_code_profile = replace(SCHLESWIG_HOLSTEIN, product_framework=custom_fw)
    page_with_custom_code = (
        sheet("result", 2024, units=(("Budgetgruppe", "1201", "X-1.1", "Musteramt"),))
        .rows(table_rows("result"))
        .page(10)
    )
    sh_reading = read_tables([page_with_custom_code], profile=SCHLESWIG_HOLSTEIN)
    custom_reading = read_tables([page_with_custom_code], profile=custom_code_profile)
    assert sh_reading.tables[0].unit.code is None
    assert custom_reading.tables[0].unit.code == "X-1.1"

    # A profile's max_form_row bounds swapped column-1/2 detection in read_tables:
    # rows 11..15 paired with account groups 50..54 detect swapped columns under SH
    # (max_form_row=48) and read row 11, whereas a profile capped at max_form_row=10 does not.
    pivot = pivot_plan_sheet("result", 2022, units=("1 Sachbereich Hauptamt",))
    for n, grp in ((11, "50"), (12, "51"), (13, "52"), (14, "53"), (15, "54")):
        pivot.row(n, f"Aufwand {n}", [100] * 6, group=grp)
    pivot_page = pivot.page(20)
    sh_pivot = read_tables([pivot_page], profile=SCHLESWIG_HOLSTEIN).tables[0]
    low_max_pivot = read_tables(
        [pivot_page], profile=replace(SCHLESWIG_HOLSTEIN, max_form_row=10)
    ).tables[0]
    assert 11 in sh_pivot.rows
    assert 11 not in low_max_pivot.rows


def test_wrapped_account_group_digits_do_not_flip_columns_on_overflow_page(
    sheet, table_rows
) -> None:
    """Wrapped account-group trailing digits (e.g. `792..` followed by `4`, `5`, `6`) stay memo lines."""
    from budget_pdf.text import Line, Page, Word

    plan = sheet("financial", 2025, units=())
    p1 = plan.rows(table_rows("financial")).page(96)
    p1.lines[0].words[0].text = "Finanzplan"

    # Build a memo overflow page with wrapped trailing digits in column 1 (x0=30.0)
    # right beneath `792..` memo lines and no form rows.
    header_lines = list(p1.lines[:5])
    y = header_lines[-1].y0 - 15.0
    memo_lines: list[Line] = []
    for label, trailing in (
        ("Umschuldung", "4"),
        ("Ordentliche Tilgung", "5"),
        ("Außerordentliche Tilgung", "6"),
    ):
        words = [
            Word("792..", 30.0, 45.6, y, y + 8.0),
            Word(label, 74.0, 140.0, y, y + 8.0),
            *[
                Word("0", col_x, col_x + 4.0, y, y + 8.0)
                for col_x in (294.0, 347.0, 400.0, 453.0, 506.0, 558.0)
            ],
        ]
        memo_lines.append(Line(words))
        y -= 10.0
        memo_lines.append(Line([Word(trailing, 30.0, 34.0, y, y + 8.0)]))
        y -= 12.0
    p2 = Page(98, header_lines + memo_lines)

    reading = read_tables([p1, p2], profile=SCHLESWIG_HOLSTEIN)

    assert reading.skipped == []
    assert len(reading.tables) == 1
    [table] = reading.tables
    assert table.pages == [96, 98]
    assert table.problems == []
    assert check(table, profile=SCHLESWIG_HOLSTEIN).status == "exact"


def test_overall_and_accounts_pages_without_column_numbers_are_classified_or_skipped() -> None:
    """Dividers, TOC, memos and footnotes are ignored by rule; broken statement pages are skipped."""
    from budget_pdf.text import Line, Page, Word

    def _page(number: int, texts: list[str]) -> Page:
        y = 780.0
        built: list[Line] = []
        for text in texts:
            x = 40.0
            words: list[Word] = []
            for token in text.split():
                w = max(len(token) * 5.0, 6.0)
                words.append(Word(token, x, x + w, y, y + 8.0))
                x += w + 4.0
            built.append(Line(words))
            y -= 14.0
        return Page(number, built)

    divider = _page(1, ["Ergebnisplan", "80 / 621"])
    toc = _page(
        2,
        [
            "Haushaltsplan 2020",
            "Vorbericht",
            "Übersichten § 6 Abs. 2 und 3 GemHVO-Doppik",
            "Ergebnisplan",
            "Finanzplan",
            "Teilpläne",
        ],
    )
    acc_memo = _page(
        3,
        [
            "Ergebnisrechnung 2024",
            "Monate: 1 bis 13",
            "Nachrichtlich: Interne Leistungsbeziehungen",
            "in EUR",
        ],
    )
    acc_footnotes = _page(
        4,
        [
            "Ergebnisrechnung 2024",
            "Monate: 1 bis 13",
            "1 Die fortgeschriebenen Planansätze umfassen:",
            "- den Ansatz des Haushaltsjahres,",
        ],
    )
    broken_overall = _page(
        5,
        [
            "Finanzplan 2025",
            "Ein- und Auszahlungsarten",
            "Ergebnis 2023 Ansatz 2024 Ansatz 2025",
            "1 Steuern 100 200 300",
            "2 Zuwendungen 50 60 70",
        ],
    )
    broken_accounts = _page(
        6,
        [
            "Finanzrechnung 2024",
            "Monate: 1 bis 13",
            "in EUR",
            "1 Steuern 1.000,00 2.000,00",
        ],
    )

    reading = read_tables(
        [divider, toc, acc_memo, acc_footnotes, broken_overall, broken_accounts],
        profile=SCHLESWIG_HOLSTEIN,
    )

    assert reading.tables == []
    assert reading.skipped == [
        (3, "memo page (nachrichtlich)"),
        (5, "no column-number line"),
        (6, "no column-number line"),
    ]
