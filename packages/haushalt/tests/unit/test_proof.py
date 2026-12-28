"""Unit tests for ``haushalt.proof`` on synthetic page text and release files."""

from __future__ import annotations

import ast
import csv
import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from pathlib import Path

import pytest

import haushalt.proof
from haushalt.instance import Amend
from haushalt.proof.checker import Checker, _area_rows
from haushalt.proof.explanations import (
    Explanations,
    Known,
    ProofConfigError,
    load_explanations,
)
from haushalt.proof.outcome import Outcome
from haushalt.proof.partial import read_unit_page
from haushalt.proof.printed import printed_table
from haushalt.proof.prose import OverviewRow, Statute, find_overviews, find_statutes
from haushalt.proof.release import load_release
from haushalt.proof.report import markdown, summary
from haushalt.proof.tables import find_tables
from haushalt.proof.text import decode_line, euros, to_cents
from haushaltsrecht import SCHLESWIG_HOLSTEIN

pytestmark = pytest.mark.unit

_ENDS = (64, 80, 96)


def line(label: str, *values: str, ends: Sequence[int] = _ENDS) -> str:
    """Set figures right-aligned under the columns, an empty string as a blank cell."""
    text = label
    for value, end in zip(values, ends, strict=False):
        text = text.ljust(end - len(value)) + value
    return text


def header() -> str:
    text = " 1     2    3"
    for number, end in zip(("4", "5", "6"), _ENDS, strict=True):
        text = text.ljust(end - 6) + number
    return text


def plan_page(title: str, *rows: str) -> str:
    years = line("", "2024", "2025", "2026")
    return "\n".join([title, years, "       Ertrags- und Aufwandsarten", header(), *rows])


def overall_page(taxes: str = "1.200") -> str:
    return plan_page(
        "     Ergebnisplan 2026",
        line("40     1      Steuern", "1.000", "1.100", taxes),
        line("50    11      Personalaufwendungen", "300", "", "400"),
        line("       17   = Aufwendungen", "300", "0", "400"),
    )


def test_figures_are_read_in_cents_and_rounded_half_away_from_zero() -> None:
    assert to_cents("1.234,50") == 123450
    assert to_cents("1.180.900,00-") == -118090000
    assert euros(to_cents("-2,50")) == -3
    assert euros(to_cents("2,49")) == 2


def test_a_line_of_a_font_without_character_map_is_decoded() -> None:
    encoded = "".join(chr(ord(char) - 29) for char in "1.234")
    assert decode_line(f"   {encoded}") == "   1.234"
    assert decode_line("   Ergebnisplan 2026") == "   Ergebnisplan 2026"


def test_a_table_keeps_blank_cells_blank_and_dates_its_columns() -> None:
    table = find_tables([overall_page()], profile=SCHLESWIG_HOLSTEIN)[0]

    assert table.statement == "result"
    assert table.columns == (4, 5, 6)
    assert table.years == {4: 2024, 5: 2025, 6: 2026}
    assert sorted(table.rows["11"]) == [4, 6]
    assert table.rows["1"][6].cents == 120000
    assert table.unplaced == []


def test_outflows_printed_negative_are_turned_positive() -> None:
    page = plan_page(
        "     Ergebnisplan 2026",
        line("50    11      Personalaufwendungen", "-300", "-350", "-400"),
        line("       17   = Aufwendungen", "-300", "-350", "-400"),
        line("       18   = Ergebnis", "-10", "-20", "-30"),
    )

    printed = printed_table(
        find_tables([page], profile=SCHLESWIG_HOLSTEIN)[0], profile=SCHLESWIG_HOLSTEIN
    )

    assert printed.cell("11", 2026) == 400
    assert printed.cell("17", 2024) == 300
    assert printed.cell("18", 2025) == -20


def test_a_partial_plan_is_no_whole_table() -> None:
    page = overall_page().replace("Ergebnisplan 2026", "Teilergebnisplan 2026")

    assert find_tables([page], profile=SCHLESWIG_HOLSTEIN) == []
    assert (
        len(
            find_tables(
                [page.replace("Teilergebnisplan 2026", "Teilergebnisplan Amt X")],
                profile=SCHLESWIG_HOLSTEIN,
            )
        )
        == 0
    )


def test_figures_on_the_account_codes_belong_to_the_row_below_them() -> None:
    page = "\n".join(
        [
            "     Teilfinanzplan",
            header(),
            line("       4    63    Entgelte"),
            "            641,",
            line("            642,", "0", "1.198.650", "1.112.700"),
            "       5     646 privatrechtliche Entgelte",
            line("       6    648   Erstattungen", "0", "2.300", "2.300"),
        ]
    )

    found = read_unit_page(page, profile=SCHLESWIG_HOLSTEIN)

    assert found is not None
    assert "4" not in found.rows
    assert found.rows["5"] == [{4: 0, 5: 119865000, 6: 111270000}]
    assert found.rows["6"] == [{4: 0, 5: 230000, 6: 230000}]


def test_a_statute_is_read_through_its_letter_spacing() -> None:
    page = "\n".join(
        [
            "Haushaltssatzung",
            "für das Haushaltsjahr 2026",
            "einem Gesamtbetrag der Erträge auf            1.300,00 EUR",
            "einem Jahresfehlbetrag von                      100,00 EUR",
            "einem Gesamtbetrag der Aus zahlungen aus laufender Verw altungstätigkeit auf 900 EUR",
            "der Gesamtbetrag der Verpflichtungsermächtigungen auf   50,00",
        ]
    )

    statute = find_statutes([page])[0]

    assert statute.year == 2026
    assert statute.figures == {
        "income": 1300,
        "result": -100,
        "operating_out": 900,
        "commitments": 50,
    }


def test_a_supplementary_statute_is_left_out() -> None:
    page = "1. Nachtragshaushaltssatzung Haushaltsjahr 2026\nGesamtbetrag der Erträge auf 1,00"

    assert find_statutes([page]) == []


def test_an_overview_joins_an_area_whose_name_wraps() -> None:
    values = ["10", "20", "5", "-10"] * 3
    row = "  ".join(values)
    page = "\n".join(
        [
            "Übersicht über Erträge und Aufwendungen",
            f"  11   Innere Verwaltung       {row}",
            "  54   Verkehrsflächen und",
            f"       anlagen                  {row}",
        ]
    )

    overview = find_overviews([page])[0]

    assert [row.code for row in overview.rows] == ["11", "54"]
    assert overview.rows[1].cells[0] == 1000


def test_a_departments_subtotal_in_an_overview_is_no_area() -> None:
    def row(code: str) -> OverviewRow:
        return OverviewRow(code, "Name", 1, {0: 100})

    rows = [row("1"), row("1.1"), row("4"), row("53"), row("6"), row("61")]

    assert [found.code for found in _area_rows(rows)] == ["1.1", "53", "6", "61"]


# --- a release against its print ------------------------------------------

_AMOUNT_FIELDS = [
    "plan_year",
    "statement",
    "unit_slug",
    "part",
    "row_no",
    "item_no",
    "breakdown",
    "label",
    "column_no",
    "fiscal_year",
    "amount_eur",
    "document_sha256",
    "page",
    "supplement",
    "replaced_amount_eur",
    "replaced_page",
    "position",
]


def _write(path: Path, fields: Sequence[str], rows: Iterable[Mapping[str, object]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fields, restval="")
        writer.writeheader()
        writer.writerows(rows)


def make_release(folder: Path, leaf_taxes: int = 1200) -> Path:
    """Write a release of one plan year: an overall plan and one unit below it."""
    _write(
        folder / "documents.csv",
        ["plan_year", "kind", "sha256", "title"],
        [{"plan_year": 2026, "kind": "budget_plan", "sha256": "a", "title": "Plan"}],
    )
    _write(
        folder / "units.csv",
        ["plan_year", "slug", "level", "key", "code", "parent_slug"],
        [
            {"plan_year": 2026, "slug": "whole", "level": "Gesamthaushalt"},
            {
                "plan_year": 2026,
                "slug": "one",
                "level": "Produkt",
                "key": "11100",
                "code": "1.1.1.00",
                "parent_slug": "whole",
            },
        ],
    )
    figures = {"1": (1000, 1100, 1200), "11": (300, None, 400), "17": (300, 0, 400)}
    rows = []
    for unit, page in (("whole", 1), ("one", 2)):
        for row, values in figures.items():
            for column, year, value in zip((4, 5, 6), (2024, 2025, 2026), values, strict=True):
                if value is None:
                    continue
                if unit == "one" and row == "1" and year == 2026:
                    value = leaf_taxes
                rows.append(
                    {
                        "plan_year": 2026,
                        "statement": "result",
                        "unit_slug": unit,
                        "part": 1,
                        "row_no": row,
                        "label": "Zeile",
                        "column_no": column,
                        "fiscal_year": year,
                        "amount_eur": value,
                        "document_sha256": "a",
                        "page": page,
                    }
                )
    _write(folder / "amounts.csv", _AMOUNT_FIELDS, rows)
    return folder


def test_portal_data_is_no_printed_document_and_left_out(tmp_path: Path) -> None:
    folder = make_release(tmp_path)
    printed = load_release(folder, profile=SCHLESWIG_HOLSTEIN)
    with (folder / "documents.csv").open("a", encoding="utf-8") as documents:
        documents.write("2026,budget_data,b,Portal\n")
    with (folder / "amounts.csv").open(encoding="utf-8", newline="") as source:
        rows = list(csv.DictReader(source))
    account = rows[0] | {"item_no": "4011000", "document_sha256": "b", "page": ""}
    _write(folder / "amounts.csv", _AMOUNT_FIELDS, [*rows, account])
    assert load_release(folder, profile=SCHLESWIG_HOLSTEIN) == printed


UNIT_TITLE = "Teilergebnisplan 2026\n     Produkt   11100 1.1.1.00 Name"


def check(
    folder: Path,
    explanations: Explanations | None = None,
    amends: Sequence[Amend] = (),
    unit_taxes: str = "1.200",
    whole_taxes: str = "1.200",
) -> Checker:
    pages = [
        overall_page(whole_taxes),
        overall_page(unit_taxes).replace("Ergebnisplan 2026", UNIT_TITLE),
    ]
    explanations = explanations or Explanations((), {})
    checker = Checker(
        load_release(folder, profile=SCHLESWIG_HOLSTEIN),
        amends,
        explanations,
        ("Gesamtbudget",),
        profile=SCHLESWIG_HOLSTEIN,
    )
    tables = find_tables(pages, profile=SCHLESWIG_HOLSTEIN)
    checker.units(2026, pages, [])
    for table in tables:
        checker.overall_plan(2026, table)
    checker.explain()
    return checker


def test_a_release_that_matches_its_print_passes(tmp_path: Path) -> None:
    outcome = check(make_release(tmp_path)).outcome

    assert outcome.differences == []
    assert {item.check for item in outcome.comparisons} == {
        "unit tables",
        "result plan",
        "leaf sums result",
    }
    assert outcome.passed
    assert summary(outcome).endswith("proof passed")


def test_a_wrong_unit_figure_is_unexplained_and_so_is_the_sum(tmp_path: Path) -> None:
    outcome = check(make_release(tmp_path, leaf_taxes=1250)).outcome

    assert [(item.check, item.printed, item.released) for item in outcome.unexplained] == [
        ("unit tables", 1200, 1250),
        ("leaf sums result", 1200, 1250),
    ]
    assert not outcome.passed
    assert "| leaf sums result | 1 | 6: 2026 | 1 | 1,200 | 1,250 |" in markdown(outcome)


def test_a_sum_off_although_every_unit_is_as_printed_needs_a_finding(tmp_path: Path) -> None:
    release = make_release(tmp_path, leaf_taxes=1250)

    outcome = check(release, unit_taxes="1.250").outcome
    assert [(item.check, item.cause) for item in outcome.differences] == [
        ("leaf sums result", "unexplained")
    ]
    assert "printed so" in outcome.differences[0].detail

    finding = Known(2026, "leaf sums result", "1", "6: 2026", 1200, 1250, "document", "im Plan")
    outcome = check(release, Explanations((finding,), {}), unit_taxes="1.250").outcome
    assert outcome.passed


def test_a_whole_figure_against_its_print_needs_an_amend(tmp_path: Path) -> None:
    release = make_release(tmp_path)
    amend = Amend(
        plan_year=2026,
        statement="result",
        level="Gesamthaushalt",
        page=1,
        row=1,
        column=6,
        printed=1260,
        corrected=1200,
        note="Druckfehler",
    )

    assert not check(release, whole_taxes="1.260").outcome.passed
    outcome = check(release, amends=[amend], whole_taxes="1.260").outcome
    assert outcome.passed
    assert {item.cause for item in outcome.differences} == {"known correction"}


def test_a_finding_explains_exactly_its_figures_and_goes_stale(tmp_path: Path) -> None:
    release = make_release(tmp_path)
    finding = Known(2026, "result plan", "1", "6: 2026", 1260, 1200, "document", "gedruckt falsch")
    summed = Known(2026, "leaf sums result", "1", "6: 2026", 1260, 1200, "document", "dito")
    known = Explanations((finding, summed), {})

    assert check(release, known, whole_taxes="1.260").outcome.passed
    stale = check(release, known).outcome
    assert stale.stale == [finding, summed]
    assert not stale.passed


def test_one_finding_cell_explains_one_difference(tmp_path: Path) -> None:
    finding = Known(2026, "result plan", "1", "6: 2026", 1250, 1200, "document", "gedruckt falsch")
    release = load_release(make_release(tmp_path), profile=SCHLESWIG_HOLSTEIN)

    twice = Checker(
        release,
        (),
        Explanations((finding, finding), {}),
        ("Gesamtbudget",),
        profile=SCHLESWIG_HOLSTEIN,
    )
    twice.outcome.add(2026, "result plan", "1", "6: 2026", 1, 1250, 1200)
    twice.explain()
    assert twice.outcome.stale == [finding]

    once = Checker(
        release, (), Explanations((finding,), {}), ("Gesamtbudget",), profile=SCHLESWIG_HOLSTEIN
    )
    once.outcome.add(2026, "result plan", "1", "6: 2026", 1, 1250, 1200)
    once.outcome.add(2026, "result plan", "1", "6: 2026", 2, 1250, 1200)
    once.explain()
    assert [item.page for item in once.outcome.unexplained] == [2]


def test_a_check_that_compared_nothing_fails_unless_the_instance_says_why(
    tmp_path: Path,
) -> None:
    checker = check(make_release(tmp_path), Explanations((), {(2026, "statute"): "gescannt"}))

    checker.require([(2026, "statute"), (2026, "overview result"), (2026, "result plan")])

    assert checker.outcome.missing == [(2026, "overview result")]


def test_findings_are_read_and_refused_when_a_field_is_unknown(tmp_path: Path) -> None:
    path = tmp_path / "proof.toml"
    path.write_text(
        '[[finding]]\nplan_year = 2026\ncheck = "statute"\nreason = "fehlt"\n'
        'cells = [{ row = "loans", column = "2026", printed = 0, released = 5 }]\n',
        encoding="utf-8",
    )
    assert load_explanations(path).known == (
        Known(2026, "statute", "loans", "2026", 0, 5, "document", "fehlt"),
    )
    path.write_text("[[findings]]\n", encoding="utf-8")
    with pytest.raises(ProofConfigError, match="findings"):
        load_explanations(path)


def test_the_proof_reads_the_documents_without_budget_pdf() -> None:
    folder = Path(haushalt.proof.__file__).parent
    imported = {
        name
        for source in folder.glob("*.py")
        for node in ast.walk(ast.parse(source.read_text(encoding="utf-8")))
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for name in [getattr(node, "module", None) or "", *(alias.name for alias in node.names)]
    }

    assert imported
    # Statutory rules live in `haushaltsrecht`; `haushalt.proof` may import
    # nothing from `budget_pdf` and nothing from `haushalt.load`.
    forbidden = {name for name in imported if name.startswith(("budget_pdf", "haushalt.load"))}
    assert not forbidden


# --- the statute's figures ------------------------------------------------


@pytest.mark.parametrize(
    "wording",
    [
        "für Investitionen und Investitionsförderungsmaßnahmen auf",
        "für Investitionen und Investitionsfördermaßnahmen auf",
        "f¾r Investitionen und Investitionsf¸rderma¡nahmen auf",
    ],
)
def test_the_loans_are_read_in_every_wording(wording: str) -> None:
    page = "\n".join(
        [
            "Haushaltssatzung für das Haushaltsjahr 2026",
            "einem Gesamtbetrag der Erträge auf   1,00 EUR",
            f"1. der Gesamtbetrag der Kredite {wording}   500,00 EUR",
        ]
    )

    assert find_statutes([page])[0].figures["loans"] == 500


def test_a_statute_figure_that_cannot_be_read_fails_the_proof(tmp_path: Path) -> None:
    page = "\n".join(
        [
            "Haushaltssatzung für das Haushaltsjahr 2026",
            "einem Gesamtbetrag der Erträge auf   1.200,00 EUR",
            "der Gesamtbetrag der Kredite in anderen Worten   500,00 EUR",
        ]
    )
    checker = check(make_release(tmp_path))

    checker.statute(find_statutes([page])[0], "Satzung")
    checker.require([])

    assert (2026, "statute loans") in checker.outcome.missing
    assert not checker.outcome.passed


# --- the signs of partial plans -------------------------------------------


def check_outflows(
    folder: Path, printed: int, released: int, *, commitment: bool = False
) -> Checker:
    """Run the proof on one unit whose outflows carry these signs in print and release."""
    make_release(folder)
    rows = list(csv.DictReader((folder / "amounts.csv").open(encoding="utf-8")))
    for row in rows:
        if row["unit_slug"] == "one" and row["row_no"] in ("11", "17"):
            row["amount_eur"] = str(released * int(row["amount_eur"]))
            if commitment and row["column_no"] == "6":
                row["fiscal_year"] = ""
    _write(folder / "amounts.csv", _AMOUNT_FIELDS, rows)
    sign = "" if printed > 0 else "-"
    unit = plan_page(
        "     " + UNIT_TITLE,
        line("40     1      Steuern", "1.000", "1.100", "1.200"),
        line("50    11      Personalaufwendungen", f"{sign}300", "", f"{sign}400"),
        line("       17   = Aufwendungen", f"{sign}300", "0", f"{sign}400"),
    )
    if commitment:  # a commitment column names no year
        unit = unit.replace(line("", "2024", "2025", "2026"), line("", "2024", "2025"))
    pages = [overall_page(), unit]
    checker = Checker(
        load_release(folder, profile=SCHLESWIG_HOLSTEIN),
        (),
        Explanations((), {}),
        ("Gesamtbudget",),
        profile=SCHLESWIG_HOLSTEIN,
    )
    checker.units(2026, pages, [])
    return checker


@pytest.mark.parametrize(("printed", "released"), [(1, 1), (-1, 1)])
def test_outflows_are_released_positive_however_a_unit_prints_them(
    tmp_path: Path, printed: int, released: int
) -> None:
    assert check_outflows(tmp_path, printed, released).outcome.differences == []


def test_outflows_released_with_the_wrong_sign_are_unexplained(tmp_path: Path) -> None:
    outcome = check_outflows(tmp_path, 1, -1).outcome

    assert [(item.row, item.printed, item.released) for item in outcome.unexplained] == [
        ("one result row 11", 300, -300),
        ("one result row 11", 400, -400),
        ("one result row 17", 300, -300),
        ("one result row 17", 400, -400),
    ]


def test_a_commitment_released_negative_is_unexplained(tmp_path: Path) -> None:
    rows = check_outflows(tmp_path, -1, 1, commitment=True).outcome
    assert rows.differences == []
    wrong = tmp_path / "wrong"
    wrong.mkdir()
    outcome = check_outflows(wrong, -1, -1, commitment=True).outcome

    assert outcome.unexplained


# --- what a unit's page says about the unit -------------------------------


def rewrite(path: Path, change: Callable[[list[dict[str, str]]], list[dict[str, str]]]) -> None:
    with path.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    _write(path, list(rows[0]), change(rows))


def unit_findings(outcome: Outcome) -> list[str]:
    return [item.row for item in outcome.unexplained if item.check == "unit tables"]


def test_a_unit_column_dated_to_another_year_is_ours(tmp_path: Path) -> None:
    def swap(rows: list[dict[str, str]]) -> list[dict[str, str]]:
        for row in rows:
            if row["unit_slug"] == "one":
                year = row["fiscal_year"]
                row["fiscal_year"] = {"2025": "2026", "2026": "2025"}.get(year, year)
        return rows

    rewrite(make_release(tmp_path) / "amounts.csv", swap)

    outcome = check(tmp_path).outcome

    assert "one result columns" in unit_findings(outcome)
    assert not outcome.passed


def test_two_units_read_from_one_page_are_ours(tmp_path: Path) -> None:
    def twice_unit(rows: list[dict[str, str]]) -> list[dict[str, str]]:
        return rows + [row | {"slug": "two"} for row in rows if row["slug"] == "one"]

    def twice_amounts(rows: list[dict[str, str]]) -> list[dict[str, str]]:
        return rows + [row | {"unit_slug": "two"} for row in rows if row["unit_slug"] == "one"]

    make_release(tmp_path)
    rewrite(tmp_path / "units.csv", twice_unit)
    rewrite(tmp_path / "amounts.csv", twice_amounts)

    outcome = check(tmp_path).outcome

    assert {"one result page", "two result page"} <= set(unit_findings(outcome))
    assert not outcome.passed


@pytest.mark.parametrize("code", ["5.1.1.00", ""])
def test_a_unit_code_its_page_does_not_print_is_ours(tmp_path: Path, code: str) -> None:
    def recode(rows: list[dict[str, str]]) -> list[dict[str, str]]:
        return [row | {"code": code} if row["slug"] == "one" else row for row in rows]

    rewrite(make_release(tmp_path) / "units.csv", recode)

    outcome = check(tmp_path).outcome

    assert "one code" in unit_findings(outcome)
    assert not outcome.passed


# --- a supplement's overall plan ------------------------------------------

_SUPPLEMENT_ENDS = (64, 80, 96, 112)


def supplement_page(*rows: str) -> str:
    """A supplement's overall plan: the plan so far, more, less and the plan as amended."""
    columns = " 1     2    3"
    for number, end in zip(("4", "5", "6", "7"), _SUPPLEMENT_ENDS, strict=True):
        columns = columns.ljust(end - 6) + number
    return "\n".join(["     Ergebnisplan 2026 - 1. Nachtrag", columns, *rows])


def supplement_row(label: str, previous: str, new: str) -> str:
    return line(label, previous, "", "", new, ends=_SUPPLEMENT_ENDS)


def test_a_row_a_supplement_leaves_blank_is_nothing_in_the_units_either(tmp_path: Path) -> None:
    def without_whole_row(rows: list[dict[str, str]]) -> list[dict[str, str]]:
        return [row for row in rows if (row["unit_slug"], row["row_no"]) != ("whole", "11")]

    rewrite(make_release(tmp_path) / "amounts.csv", without_whole_row)
    checker = check(tmp_path)
    before = len(checker.outcome.comparisons)
    page = supplement_page(
        supplement_row("40     1      Steuern", "1.200", "1.200"),
        supplement_row("       17   = Aufwendungen", "400", "400"),
    )

    checker.supplement(2026, find_tables([page], profile=SCHLESWIG_HOLSTEIN)[0])

    assert [
        (item.row, item.column, item.printed, item.released)
        for item in checker.outcome.comparisons[before:]
        if not item.equal
    ] == [("11", "previous", None, 400), ("11", "new", None, 400)]


@pytest.mark.parametrize(
    ("previous", "new", "blank"), [("100", "", "new"), ("", "100", "previous")]
)
def test_a_side_a_supplement_leaves_blank_is_compared_with_the_whole(
    tmp_path: Path, previous: str, new: str, blank: str
) -> None:
    rewrite(
        make_release(tmp_path) / "amounts.csv",
        lambda rows: [
            *rows,
            rows[0]
            | {"row_no": "23", "label": "Inanspruchnahme der Ausgleichsrücklage"}
            | {"column_no": "6", "fiscal_year": "2026", "amount_eur": "100"},
        ],
    )
    checker = Checker(
        load_release(tmp_path, profile=SCHLESWIG_HOLSTEIN),
        (),
        Explanations((), {}),
        ("Gesamtbudget",),
        profile=SCHLESWIG_HOLSTEIN,
    )
    page = supplement_page(
        supplement_row("       23   Inanspruchnahme der Ausgleichsrücklage", previous, new)
    )

    checker.supplement(2026, find_tables([page], profile=SCHLESWIG_HOLSTEIN)[0])

    assert [
        (item.column, item.printed, item.released)
        for item in checker.outcome.unexplained
        if (item.check, item.row) == ("supplement result", "reserve_use")
    ] == [(blank, None, 100)]


def test_a_unit_figure_that_differs_is_shown_in_the_releases_sign(tmp_path: Path) -> None:
    check_outflows(tmp_path, -1, 1)  # writes the release
    rewrite(
        tmp_path / "amounts.csv",
        lambda rows: [
            row | {"amount_eur": "500"}
            if (row["unit_slug"], row["row_no"], row["column_no"]) == ("one", "11", "6")
            else row
            for row in rows
        ],
    )
    pages = [
        overall_page(),
        plan_page(
            "     " + UNIT_TITLE,
            line("40     1      Steuern", "1.000", "1.100", "1.200"),
            line("50    11      Personalaufwendungen", "-300", "", "-400"),
            line("       17   = Aufwendungen", "-300", "0", "-400"),
        ),
    ]
    checker = Checker(
        load_release(tmp_path, profile=SCHLESWIG_HOLSTEIN),
        (),
        Explanations((), {}),
        ("Gesamtbudget",),
        profile=SCHLESWIG_HOLSTEIN,
    )

    checker.units(2026, pages, [])

    assert [(item.printed, item.released) for item in checker.outcome.differences] == [(400, 500)]


# --- every figure of a unit's row, under its column ------------------------


def unit_row_differences(folder: Path) -> list[tuple[str, str, int | None, int | None]]:
    return [
        (item.row, item.column, item.printed, item.released)
        for item in check(folder).outcome.unexplained
        if item.check == "unit tables"
    ]


def test_a_figure_dropped_from_a_units_row_is_ours(tmp_path: Path) -> None:
    rewrite(
        make_release(tmp_path) / "amounts.csv",
        lambda rows: [
            row
            for row in rows
            if (row["unit_slug"], row["row_no"], row["column_no"]) != ("one", "1", "5")
        ],
    )

    assert unit_row_differences(tmp_path) == [("one result row 1", "5: 2025", 1100, None)]


def test_a_units_figure_under_the_column_beside_it_is_ours(tmp_path: Path) -> None:
    def shift(rows: list[dict[str, str]]) -> list[dict[str, str]]:
        for row in rows:
            if (row["unit_slug"], row["row_no"], row["column_no"]) == ("one", "11", "4"):
                row["column_no"], row["fiscal_year"] = "5", "2025"
        return rows

    rewrite(make_release(tmp_path) / "amounts.csv", shift)

    assert unit_row_differences(tmp_path) == [
        ("one result row 11", "4: 2024", 300, None),
        ("one result row 11", "5: 2025", None, 300),
    ]


@pytest.mark.parametrize(("supplement", "differences"), [("1", 0), ("", 1)])
def test_only_a_supplement_takes_the_budget_year_from_an_account_line(
    tmp_path: Path, supplement: str, differences: int
) -> None:
    def with_account(rows: list[dict[str, str]]) -> list[dict[str, str]]:
        first = next(row for row in rows if row["unit_slug"] == "one")
        account = [
            first
            | {"row_no": "1", "item_no": "4012000", "breakdown": "true", "column_no": str(column)}
            | {"fiscal_year": str(year), "amount_eur": str(value)}
            for column, year, value in ((4, 2024, 10), (5, 2025, 11))
        ]
        for row in rows:
            if (row["unit_slug"], row["row_no"], row["column_no"]) == ("one", "1", "6"):
                row |= {"supplement": supplement, "replaced_amount_eur": "1200"}
                row["replaced_page"] = "2"
        return rows + account

    rewrite(make_release(tmp_path) / "amounts.csv", with_account)
    if supplement:
        unit_api = tmp_path / "api" / "v1" / "budget" / "010550028028" / "plans" / "2026" / "units"
        unit_api.mkdir(parents=True)
        (unit_api / "one.json").write_text(
            json.dumps(
                {
                    "plan_year": 2026,
                    "unit": {"slug": "one"},
                    "tables": [
                        {
                            "statement": "result",
                            "part": 1,
                            "columns": [
                                {"column": 4, "fiscal_year": 2024, "role": "actual"},
                                {"column": 5, "fiscal_year": 2025, "role": "previous_plan"},
                                {"column": 6, "fiscal_year": 2026, "role": "plan"},
                            ],
                            "lines": [
                                {
                                    "row": 1,
                                    "item": "4012000",
                                    "breakdown": True,
                                    "amounts": [10, 11, None],
                                    "replaced": [
                                        None,
                                        None,
                                        {
                                            "amount_eur": 12,
                                            "document_sha256": "a",
                                            "page": 2,
                                            "supplement": 1,
                                            "supplement_document_sha256": "s",
                                            "supplement_page": 3,
                                        },
                                    ],
                                }
                            ],
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
    pages = [
        overall_page(),
        overall_page().replace("Ergebnisplan 2026", UNIT_TITLE)
        + "\n"
        + line("    4012000 Grundsteuer", "10", "11", "12"),
    ]
    checker = Checker(
        load_release(tmp_path, profile=SCHLESWIG_HOLSTEIN),
        (),
        Explanations((), {}),
        ("Gesamtbudget",),
        profile=SCHLESWIG_HOLSTEIN,
    )

    checker.units(2026, pages, [])

    assert len(checker.outcome.differences) == differences
    # The figure the supplement replaced is listed as not compared.
    assert sum(checker.outcome.skipped.values()) == 1 - differences


@pytest.mark.parametrize(("supplement", "missing"), [("1", []), ("", [300, 400])])
def test_only_a_supplements_financing_row_may_leave_out_years_of_the_account_lines(
    tmp_path: Path, supplement: str, missing: list[int]
) -> None:
    make_release(tmp_path)
    rewrite(
        tmp_path / "amounts.csv",
        lambda rows: [
            rows[0]
            | {"statement": "financial", "unit_slug": "one", "row_no": row, "page": "1"}
            | {"item_no": item, "breakdown": "true" if item else ""}
            | {"column_no": str(column), "fiscal_year": str(year), "amount_eur": str(value)}
            for row, item, column, year, value in (
                ("36", "6927000", 4, 2024, 300),
                ("36", "6927000", 5, 2025, 400),
                ("36", "6927000", 6, 2026, 500),
                ("37", "", 6, 2026, 500),
            )
        ],
    )
    rewrite(
        tmp_path / "amounts.csv",
        lambda rows: [
            row | {"supplement": supplement, "replaced_amount_eur": "500", "replaced_page": "1"}
            if row["row_no"] == "37"
            else row
            for row in rows
        ],
    )
    page = plan_page(
        "Teilfinanzplan 2026\n     Produkt   11100 1.1.1.00 Name",
        line("    6927000 Kredite", "300", "400", "500"),
    )
    checker = Checker(
        load_release(tmp_path, profile=SCHLESWIG_HOLSTEIN),
        (),
        Explanations((), {}),
        ("Gesamtbudget",),
        profile=SCHLESWIG_HOLSTEIN,
    )

    checker.units(2026, [page], [])

    assert [item.printed for item in checker.outcome.differences] == missing


# --- the other paths ------------------------------------------------------


def check_accounts(folder: Path, released: Mapping[int, tuple[int, int]]) -> Checker:
    """Run the accounts check on one row released as ``column -> (year, value)``."""
    make_release(folder)
    rewrite(
        folder / "documents.csv",
        lambda rows: [*rows, rows[0] | {"kind": "annual_accounts", "sha256": "b"}],
    )
    rewrite(
        folder / "amounts.csv",
        lambda rows: (
            rows
            + [
                rows[0]
                | {
                    "unit_slug": "accounts",
                    "row_no": "1",
                    "column_no": str(column),
                    "fiscal_year": str(year),
                    "amount_eur": str(value),
                    "document_sha256": "b",
                }
                for column, (year, value) in released.items()
            ]
        ),
    )
    ends = (64, 80, 96, 112, 128)
    columns = " 1     2    3"
    for number, end in zip(("4", "5", "6", "7", "8"), ends, strict=True):
        columns = columns.ljust(end - 6) + number
    row = line("40     1      Steuern", "950,00", "1.000,00", "1.100,00", "100,00", "7", ends=ends)
    # The title's year stands over the columns and is none of theirs.
    page = "\n".join(["     Ergebnisrechnung 2026", columns, row])
    checker = Checker(
        load_release(folder, profile=SCHLESWIG_HOLSTEIN),
        (),
        Explanations((), {}),
        ("Gesamtbudget",),
        profile=SCHLESWIG_HOLSTEIN,
    )

    checker.accounts(2026, find_tables([page], profile=SCHLESWIG_HOLSTEIN))
    return checker


_ACCOUNTS = {4: (2025, 950), 5: (2026, 1000), 6: (2026, 1100), 8: (2027, 7)}


def differences(checker: Checker) -> list[tuple[str, int | None, int | None]]:
    return [(i.column, i.printed, i.released) for i in checker.outcome.unexplained]


def test_accounts_are_compared_row_by_row_without_their_comparison_column(
    tmp_path: Path,
) -> None:
    checker = check_accounts(tmp_path, _ACCOUNTS | {4: (2025, 900)})

    assert len(checker.outcome.comparisons) == 4
    assert differences(checker) == [("4: 2025", 950, 900)]


def test_an_accounts_column_dated_to_another_year_is_ours(tmp_path: Path) -> None:
    checker = check_accounts(tmp_path, _ACCOUNTS | {4: (2026, 950), 5: (2025, 1000)})

    assert differences(checker) == [("4: 2026", 950, None), ("5: 2025", 1000, None)]


def test_a_released_comparison_column_is_ours(tmp_path: Path) -> None:
    checker = check_accounts(tmp_path, _ACCOUNTS | {7: (2026, 100)})

    assert differences(checker) == [("7: 2026", None, 100)]


def test_a_budget_units_column_dated_to_another_year_is_ours(tmp_path: Path) -> None:
    make_release(tmp_path)
    rewrite(
        tmp_path / "units.csv",
        lambda rows: [*rows, rows[0] | {"slug": "budget", "level": "Gesamtbudget"}],
    )
    rewrite(
        tmp_path / "amounts.csv",
        lambda rows: (
            rows
            + [
                rows[0]
                | {"unit_slug": "budget", "row_no": "1", "column_no": str(column)}
                | {"fiscal_year": str(year), "amount_eur": str(value)}
                for column, year, value in ((4, 2024, 1000), (5, 2026, 1100), (6, 2025, 1200))
            ]
        ),
    )
    page = overall_page().replace("Ergebnisplan 2026", "Teilergebnisplan Gesamtbudget")
    checker = Checker(
        load_release(tmp_path, profile=SCHLESWIG_HOLSTEIN),
        (),
        Explanations((), {}),
        ("Gesamtbudget",),
        profile=SCHLESWIG_HOLSTEIN,
    )

    checker.budget_unit(2026, find_tables([page], ("Gesamtbudget",), profile=SCHLESWIG_HOLSTEIN)[0])

    assert [
        (i.column, i.printed, i.released) for i in checker.outcome.unexplained if i.row == "1"
    ] == [("5: 2026", 1100, None), ("6: 2025", 1200, None)]


def test_an_overview_is_compared_with_the_units_of_each_area(tmp_path: Path) -> None:
    checker = check(make_release(tmp_path))
    before = len(checker.outcome.comparisons)
    year = "1200 400 400 800"
    page = "\n".join(
        [
            "Übersicht über Erträge und Aufwendungen",
            f"  11   Innere Verwaltung   0 300 300 -300   0 0 0 0   {year}",
        ]
    )

    checker.overview(2026, find_overviews([page])[0])

    made = checker.outcome.comparisons[before:]
    assert len(made) == 12
    # The unit releases no income row 10, so the area's income is what differs.
    assert [(i.row, i.column, i.printed, i.released) for i in made if not i.equal] == [
        ("11 income", "2026", 1200, 0),
        ("11 result", "2026", 800, -400),
    ]


def test_a_statute_is_compared_with_the_whole_budget(tmp_path: Path) -> None:
    checker = check(make_release(tmp_path))

    checker.statute(Statute(2026, 1, {"expenses": 401}), "Satzung")

    item = checker.outcome.comparisons[-1]
    assert (item.check, item.row, item.printed, item.released) == ("statute", "expenses", 401, 400)
    assert item.cause == "unexplained"


# --- review_3 low findings & dropped items ----------------------------------


def test_overview_flags_non_zero_released_amount_for_blank_printed_cell(tmp_path: Path) -> None:
    """Review 3 F1: a blank overview cell must still be compared against 0."""
    from haushalt.proof.prose import Overview

    checker = check(make_release(tmp_path))
    before = len(checker.outcome.comparisons)
    # Row 11 prints income/expenses/result for 2024..2026 but leaves 2026 personnel (pos 10) blank
    # while the release holds 400 in personnel (row 11).
    cells = {
        0: 0,
        1: 30000,
        2: 30000,
        3: -30000,
        4: 0,
        5: 0,
        6: 0,
        7: 0,
        8: 0,
        9: 40000,
        11: -40000,
    }
    overview = Overview("result", [OverviewRow("11", "Innere Verwaltung", 1, cells)])

    checker.overview(2026, overview)

    unexplained = [
        (i.row, i.column, i.printed, i.released)
        for i in checker.outcome.comparisons[before:]
        if not i.equal
    ]
    assert ("11 personnel", "2026", 0, 400) in unexplained


def test_accounts_flags_unmatched_released_account_part(tmp_path: Path) -> None:
    """Review 3 F2: a released accounts part with no matching printed table fails."""
    make_release(tmp_path)
    rewrite(
        tmp_path / "documents.csv",
        lambda rows: [*rows, rows[0] | {"kind": "annual_accounts", "sha256": "b"}],
    )
    rewrite(
        tmp_path / "amounts.csv",
        lambda rows: (
            rows
            + [
                rows[0]
                | {
                    "unit_slug": "accounts",
                    "part": part,
                    "row_no": "1",
                    "column_no": str(column),
                    "fiscal_year": str(year),
                    "amount_eur": str(value),
                    "document_sha256": "b",
                }
                for part in ("1", "2")
                for column, (year, value) in _ACCOUNTS.items()
            ]
        ),
    )
    ends = (64, 80, 96, 112, 128)
    columns = " 1     2    3"
    for number, end in zip(("4", "5", "6", "7", "8"), ends, strict=True):
        columns = columns.ljust(end - 6) + number
    row = line("40     1      Steuern", "950,00", "1.000,00", "1.100,00", "100,00", "7", ends=ends)
    page = "\n".join(["     Ergebnisrechnung 2026", columns, row])
    checker = Checker(
        load_release(tmp_path, profile=SCHLESWIG_HOLSTEIN),
        (),
        Explanations((), {}),
        ("Gesamtbudget",),
        profile=SCHLESWIG_HOLSTEIN,
    )

    # Pass only part 1 while the release holds both part 1 and part 2.
    checker.accounts(2026, find_tables([page], profile=SCHLESWIG_HOLSTEIN))

    assert any(
        i.check == "accounts result" and i.printed is None and i.released == 1100
        for i in checker.outcome.unexplained
    )


def test_non_supplement_unit_cell_with_empty_page_fails(tmp_path: Path) -> None:
    """Review 3 F3: a non-supplement unit row whose cells cite no page must not be silently skipped."""
    rewrite(
        make_release(tmp_path) / "amounts.csv",
        lambda rows: [
            *rows,
            rows[0]
            | {
                "unit_slug": "one",
                "row_no": "9",
                "column_no": "6",
                "fiscal_year": "2026",
                "amount_eur": "777",
                "page": "",
            },
        ],
    )

    outcome = check(tmp_path).outcome

    assert not outcome.passed
    assert any(
        i.check == "unit tables" and i.row == "one result row 9" and i.released == 777
        for i in outcome.unexplained
    )


def test_non_supplement_overall_cell_with_empty_page_fails(tmp_path: Path) -> None:
    """Review 3 F3: an extra non-supplement overall cell with empty page must fail."""
    rewrite(
        make_release(tmp_path) / "amounts.csv",
        lambda rows: [
            *rows,
            rows[0]
            | {
                "unit_slug": "whole",
                "row_no": "9",
                "column_no": "6",
                "fiscal_year": "2026",
                "amount_eur": "999",
                "page": "",
            },
        ],
    )

    outcome = check(tmp_path).outcome

    assert not outcome.passed
    assert any(
        i.check == "result plan" and i.row == "9" and i.released == 999 for i in outcome.unexplained
    )


def test_non_supplement_printed_overall_cell_with_empty_page_fails(tmp_path: Path) -> None:
    """Review 2 F5: a printed whole-budget cell with empty page (non-supplement) must fail."""
    rewrite(
        make_release(tmp_path) / "amounts.csv",
        lambda rows: [
            row | {"page": ""}
            if (row["unit_slug"], row["row_no"], row["column_no"]) == ("whole", "1", "6")
            else row
            for row in rows
        ],
    )

    outcome = check(tmp_path).outcome

    assert not outcome.passed
    assert any(
        i.check == "result plan" and i.row == "1" and "no page" in i.detail
        for i in outcome.unexplained
    )


def test_empty_commitment_skip_reason_distinguished_from_budget_year(tmp_path: Path) -> None:
    """Review 3 F4a: skipped budget-year vs empty-commitment cells carry distinct reasons."""
    make_release(tmp_path)
    rewrite(
        tmp_path / "amounts.csv",
        lambda rows: [
            rows[0]
            | {
                "statement": "financial",
                "unit_slug": "one",
                "row_no": "36",
                "item_no": "6927000",
                "breakdown": "false",
                "column_no": "4",
                "fiscal_year": "2024",
                "amount_eur": "100",
                "page": "1",
            },
            rows[0]
            | {
                "statement": "financial",
                "unit_slug": "one",
                "row_no": "37",
                "item_no": "",
                "breakdown": "",
                "column_no": "6",
                "fiscal_year": "2026",
                "amount_eur": "200",
                "page": "1",
                "supplement": "1",
                "replaced_amount_eur": "300",
                "replaced_page": "1",
            },
        ],
    )
    # Table has columns 4 (2024), 6 (2026), 7 (commitment)
    ends = (64, 80, 96)
    cols = " 1     2    3"
    for num, end in zip(("4", "6", "7"), ends, strict=True):
        cols = cols.ljust(end - 6) + num
    page = "\n".join(
        [
            "Teilfinanzplan 2026",
            "     Produkt   11100 1.1.1.00 Name",
            line("", "2024", "2026", "Verpfl.", ends=ends),
            cols,
            line("    6927000 Kredite", "100", "300", "0", ends=ends),
        ]
    )
    # Add a commitment column cell so period 7 is known as commitment
    rewrite(
        tmp_path / "amounts.csv",
        lambda rows: [
            *rows,
            rows[0]
            | {
                "statement": "financial",
                "unit_slug": "one",
                "row_no": "37",
                "item_no": "",
                "breakdown": "",
                "column_no": "7",
                "fiscal_year": "",
                "amount_eur": "0",
                "page": "1",
                "supplement": "1",
                "replaced_amount_eur": "0",
                "replaced_page": "1",
            },
        ],
    )
    unit_api = tmp_path / "api" / "v1" / "budget" / "010550028028" / "plans" / "2026" / "units"
    unit_api.mkdir(parents=True)
    (unit_api / "one.json").write_text(
        json.dumps(
            {
                "plan_year": 2026,
                "unit": {"slug": "one"},
                "tables": [
                    {
                        "statement": "financial",
                        "part": 1,
                        "columns": [
                            {"column": 4, "fiscal_year": 2024, "role": "actual"},
                            {"column": 6, "fiscal_year": 2026, "role": "plan"},
                            {"column": 7, "fiscal_year": None, "role": "commitment"},
                        ],
                        "lines": [
                            {
                                "row": 36,
                                "item": "6927000",
                                "breakdown": False,
                                "amounts": [100, None, None],
                                "replaced": [
                                    None,
                                    {
                                        "amount_eur": 300,
                                        "document_sha256": "a",
                                        "page": 1,
                                        "supplement": 1,
                                        "supplement_document_sha256": "s",
                                        "supplement_page": 3,
                                    },
                                    {
                                        "amount_eur": 0,
                                        "document_sha256": "a",
                                        "page": 1,
                                        "supplement": 1,
                                        "supplement_document_sha256": "s",
                                        "supplement_page": 3,
                                    },
                                ],
                            }
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    checker = Checker(
        load_release(tmp_path, profile=SCHLESWIG_HOLSTEIN),
        (),
        Explanations((), {}),
        ("Gesamtbudget",),
        profile=SCHLESWIG_HOLSTEIN,
    )

    checker.units(2026, [page], [])

    assert checker.outcome.differences == []
    reasons = {reason for (_, _, reason) in checker.outcome.skipped}
    assert any("commitment" in r for r in reasons), f"Expected commitment skip reason in {reasons}"
    assert any("dropped by a supplementary budget" in r for r in reasons), (
        f"Expected dropped-item skip reason in {reasons}"
    )


def test_dropped_item_known_from_release_api_list_across_parts(tmp_path: Path) -> None:
    """Dropped financing item on part 2 is confirmed from api/ dropped-item list (overall_attribution)."""

    make_release(tmp_path)
    # Part 1 carries attributed row 37 (supplement=1); part 2 carries item 6927000 with col 6 dropped.
    rewrite(
        tmp_path / "amounts.csv",
        lambda rows: [
            rows[0]
            | {
                "statement": "financial",
                "unit_slug": "one",
                "part": "1",
                "row_no": "37",
                "item_no": "",
                "breakdown": "",
                "column_no": "4",
                "fiscal_year": "2024",
                "amount_eur": "300",
                "page": "1",
            },
            rows[0]
            | {
                "statement": "financial",
                "unit_slug": "one",
                "part": "1",
                "row_no": "37",
                "item_no": "",
                "breakdown": "",
                "column_no": "5",
                "fiscal_year": "2025",
                "amount_eur": "400",
                "page": "1",
            },
            rows[0]
            | {
                "statement": "financial",
                "unit_slug": "one",
                "part": "1",
                "row_no": "37",
                "item_no": "",
                "breakdown": "",
                "column_no": "6",
                "fiscal_year": "2026",
                "amount_eur": "900",
                "page": "",
                "supplement": "1",
                "replaced_amount_eur": "500",
                "replaced_page": "1",
            },
            rows[0]
            | {
                "statement": "financial",
                "unit_slug": "one",
                "part": "2",
                "row_no": "36",
                "item_no": "6927000",
                "breakdown": "false",
                "column_no": "4",
                "fiscal_year": "2024",
                "amount_eur": "300",
                "page": "1",
            },
            rows[0]
            | {
                "statement": "financial",
                "unit_slug": "one",
                "part": "2",
                "row_no": "36",
                "item_no": "6927000",
                "breakdown": "false",
                "column_no": "5",
                "fiscal_year": "2025",
                "amount_eur": "400",
                "page": "1",
            },
            rows[0]
            | {
                "statement": "financial",
                "unit_slug": "one",
                "part": "2",
                "row_no": "36",
                "item_no": "7927000",
                "breakdown": "false",
                "column_no": "4",
                "fiscal_year": "2024",
                "amount_eur": "10",
                "page": "1",
            },
            rows[0]
            | {
                "statement": "financial",
                "unit_slug": "one",
                "part": "2",
                "row_no": "36",
                "item_no": "7927000",
                "breakdown": "false",
                "column_no": "5",
                "fiscal_year": "2025",
                "amount_eur": "20",
                "page": "1",
            },
            rows[0]
            | {
                "statement": "financial",
                "unit_slug": "one",
                "part": "2",
                "row_no": "36",
                "item_no": "7927000",
                "breakdown": "false",
                "column_no": "6",
                "fiscal_year": "2026",
                "amount_eur": "30",
                "page": "1",
            },
        ],
    )
    unit_json = tmp_path / "api/v1/budget/999990000000/plans/2026/units/one.json"
    unit_json.parent.mkdir(parents=True)
    unit_json.write_text(
        json.dumps(
            {
                "plan_year": 2026,
                "unit": {"slug": "one"},
                "tables": [
                    {
                        "statement": "financial",
                        "part": 2,
                        "columns": [
                            {"column": 4, "fiscal_year": 2024, "role": "actual"},
                            {"column": 5, "fiscal_year": 2025, "role": "previous_plan"},
                            {"column": 6, "fiscal_year": 2026, "role": "plan"},
                        ],
                        "lines": [
                            {
                                "row": 36,
                                "item": "6927000",
                                "breakdown": False,
                                "amounts": [300, 400, None],
                                "replaced": [
                                    None,
                                    None,
                                    {
                                        "amount_eur": 500,
                                        "document_sha256": "a",
                                        "page": 1,
                                        "supplement": 1,
                                        "supplement_document_sha256": "s",
                                        "supplement_page": 3,
                                    },
                                ],
                            }
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    page = plan_page(
        "Teilfinanzplan 2026\n     Produkt   11100 1.1.1.00 Name",
        line("    6927000 Kredite", "300", "400", "500"),
        line("    7927000 Tilgung", "10", "20", "30"),
    )
    checker = Checker(
        load_release(tmp_path, profile=SCHLESWIG_HOLSTEIN),
        (),
        Explanations((), {}),
        ("Gesamtbudget",),
        profile=SCHLESWIG_HOLSTEIN,
    )
    checker.units(2026, [page], [])
    assert checker.outcome.differences == []
    assert sum(checker.outcome.skipped.values()) == 1

    # Tampering with the printed amount (501 vs dropped 500) must still fail!
    bad_page = plan_page(
        "Teilfinanzplan 2026\n     Produkt   11100 1.1.1.00 Name",
        line("    6927000 Kredite", "300", "400", "501"),
        line("    7927000 Tilgung", "10", "20", "30"),
    )
    bad_checker = Checker(
        load_release(tmp_path, profile=SCHLESWIG_HOLSTEIN),
        (),
        Explanations((), {}),
        ("Gesamtbudget",),
        profile=SCHLESWIG_HOLSTEIN,
    )
    bad_checker.units(2026, [bad_page], [])
    assert any(
        "6927000" in i.row and i.printed == 501 and i.released is None
        for i in bad_checker.outcome.unexplained
    )


def test_hold_back_by_key_and_statement_only_skips_that_statement(tmp_path: Path) -> None:
    """A [[hold_back]] entry naming key + statement suppresses only that statement's missing page."""
    from haushalt.instance import HoldBack

    make_release(tmp_path)
    pages = [
        overall_page(),
        overall_page().replace("Ergebnisplan 2026", UNIT_TITLE),
        plan_page(
            "     Teilfinanzplan 2026\n     Produkt   11100 1.1.1.00 Name",
            line("60     1      Steuern", "100", "200", "300"),
        ),
    ]
    hb = HoldBack(
        plan_year=2026, level="Produkt", key="11100", statement="financial", reason="duplicate"
    )
    checker = Checker(
        load_release(tmp_path, profile=SCHLESWIG_HOLSTEIN),
        (),
        Explanations((), {}),
        ("Gesamtbudget",),
        profile=SCHLESWIG_HOLSTEIN,
    )
    checker.units(2026, pages, [hb])
    assert checker.outcome.differences == []

    # Holding back only result must NOT suppress a missing financial page.
    hb_res = HoldBack(
        plan_year=2026, level="Produkt", key="11100", statement="result", reason="other"
    )
    checker_miss = Checker(
        load_release(tmp_path, profile=SCHLESWIG_HOLSTEIN),
        (),
        Explanations((), {}),
        ("Gesamtbudget",),
        profile=SCHLESWIG_HOLSTEIN,
    )
    checker_miss.units(2026, pages, [hb_res])
    assert any("financial page not released" in i.row for i in checker_miss.outcome.unexplained)


def test_proof_cli_exit_codes_0_1_2(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Review 3 F4b: haushalt.proof.__main__.main returns 0 on pass, 1 on fail, 2 on error."""
    from haushalt.proof import __main__ as proof_main
    from haushalt.proof.run import ProofError

    inst = tmp_path / "inst"
    inst.mkdir()
    (inst / "instance.toml").write_text(
        'state = "SH"\nroot_levels = ["Gesamtbudget"]\n\n'
        '[area]\nars = "010550028028"\nname = "Musterstadt"\nlevel = "municipality"\n'
        '[project]\nname = "muster.de"\n',
        encoding="utf-8",
    )
    rel_dir = tmp_path / "rel"
    rel_dir.mkdir()
    rel = make_release(rel_dir)
    arch = tmp_path / "arch"
    arch.mkdir()
    report = tmp_path / "report.md"

    # Exit 2: archive is missing the released PDF -> ProofError.
    assert (
        proof_main.main(["--release", str(rel), "--archive", str(arch), "--instance", str(inst)])
        == 2
    )

    # Exit 0: passing outcome writes --report and returns 0.
    ok_outcome = Outcome()
    ok_outcome.add(2026, "result plan", "1", "6: 2026", 1, 100, 100)
    monkeypatch.setattr(proof_main, "run_proof", lambda *_a, **_kw: ok_outcome)
    assert (
        proof_main.main(
            [
                "--release",
                str(rel),
                "--archive",
                str(arch),
                "--instance",
                str(inst),
                "--report",
                str(report),
            ]
        )
        == 0
    )
    assert report.is_file()

    # Exit 1: failing outcome returns 1.
    bad_outcome = Outcome()
    bad_outcome.add(2026, "result plan", "1", "6: 2026", 1, 100, 200)
    monkeypatch.setattr(proof_main, "run_proof", lambda *_a, **_kw: bad_outcome)
    assert (
        proof_main.main(["--release", str(rel), "--archive", str(arch), "--instance", str(inst)])
        == 1
    )

    # Exit 2 on ProofError from run_proof.
    def _boom(*_a: object, **_kw: object) -> Outcome:
        raise ProofError("boom")

    monkeypatch.setattr(proof_main, "run_proof", _boom)
    assert (
        proof_main.main(["--release", str(rel), "--archive", str(arch), "--instance", str(inst)])
        == 2
    )


def test_supplemented_two_part_unit_without_api_flags_missing_account_cell(tmp_path: Path) -> None:
    """M1: without frozen api/ unit answers, a missing budget-year account cell must not pass."""
    make_release(tmp_path)
    rewrite(
        tmp_path / "amounts.csv",
        lambda rows: [
            rows[0]
            | {
                "statement": "financial",
                "unit_slug": "one",
                "part": str(part),
                "row_no": row,
                "item_no": item,
                "breakdown": "true" if item else "",
                "column_no": str(column),
                "fiscal_year": str(year),
                "amount_eur": str(value),
                "page": "1",
                "supplement": supp,
                "replaced_amount_eur": "500" if supp else "",
                "replaced_page": "1" if supp else "",
            }
            for part, row, item, column, year, value, supp in (
                (1, "37", "", 6, 2026, 600, "1"),
                (2, "13", "7517000", 4, 2024, 100, ""),
                (2, "13", "7517000", 5, 2025, 200, ""),
                # Budget-year cell (col 6: 422,900) missing with no api/ list!
                (2, "36", "7927000", 4, 2024, 10, ""),
                (2, "36", "7927000", 5, 2025, 20, ""),
                (2, "36", "7927000", 6, 2026, 30, ""),
            )
        ],
    )
    page = plan_page(
        "Teilfinanzplan 2026\n     Produkt   11100 1.1.1.00 Name",
        line("    7517000 Zinsen", "100", "200", "422.900"),
        line("    7927000 Tilgung", "10", "20", "30"),
    )
    checker = Checker(
        load_release(tmp_path, profile=SCHLESWIG_HOLSTEIN),
        (),
        Explanations((), {}),
        ("Gesamtbudget",),
        profile=SCHLESWIG_HOLSTEIN,
    )
    checker.units(2026, [page], [])
    assert any(
        "7517000" in item.row and item.printed == 422_900 and item.released is None
        for item in checker.outcome.unexplained
    )


def test_supplemented_release_without_api_raises_proof_error_and_exits_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """M1: running proof on a supplemented release with no api/ must fail with ProofError (exit 2)."""
    from haushalt.instance import load_instance
    from haushalt.proof import __main__ as proof_main
    from haushalt.proof.run import ProofError, run_proof

    inst_dir = tmp_path / "inst"
    inst_dir.mkdir()
    (inst_dir / "instance.toml").write_text(
        'state = "SH"\nroot_levels = ["Gesamtbudget"]\n\n'
        '[area]\nars = "010550028028"\nname = "Musterstadt"\nlevel = "municipality"\n'
        '[project]\nname = "muster.de"\n',
        encoding="utf-8",
    )
    rel_dir = tmp_path / "rel"
    rel_dir.mkdir()
    make_release(rel_dir)
    rewrite(
        rel_dir / "documents.csv",
        lambda rows: [
            *rows,
            {
                "plan_year": "2026",
                "kind": "supplementary_budget",
                "title": "1. Nachtrag 2026",
                "sha256": "s",
            },
        ],
    )
    arch = tmp_path / "arch"
    arch.mkdir()

    instance = load_instance(inst_dir)
    with pytest.raises(ProofError, match="api/"):
        run_proof(rel_dir, arch, instance, inst_dir)

    rc = proof_main.main(
        ["--release", str(rel_dir), "--archive", str(arch), "--instance", str(inst_dir)]
    )
    assert rc == 2
    assert "api/" in capsys.readouterr().err


def test_codeless_unit_distrusts_heading_with_area_7_to_9_code(tmp_path: Path) -> None:
    """L3: a codeless unit whose heading prints a 7.x-9.x framework code must not pass _code_stands."""
    from haushalt.proof.outcome import Outcome
    from haushalt.proof.release import Unit
    from haushalt.proof.units import UnitCheck

    make_release(tmp_path)
    check_obj = UnitCheck(
        load_release(tmp_path, profile=SCHLESWIG_HOLSTEIN),
        (),
        Outcome(),
        2026,
        [],
        profile=SCHLESWIG_HOLSTEIN,
    )
    codeless_unit = Unit(
        plan_year=2026,
        slug="u-8101",
        level="Produkt",
        key="8101",
        code="",
        parent="root",
    )
    assert (
        check_obj._code_stands(codeless_unit, ("     Produkt 8101 7.1.1 Sonderbereich",)) is False
    )
