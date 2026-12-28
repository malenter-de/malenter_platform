"""Matching a portal's accounts to released rows: equal sums only, never a new total."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from haushalt.account_figures import (
    AccountDocument,
    AccountFigure,
    ReleasedRow,
    match_account_figures,
)

pytestmark = pytest.mark.unit

PLAN = "a" * 64
SUPPLEMENT = "b" * 64
Y2025, Y2026, Y2027 = ("plan", 2025), ("plan", 2026), ("plan", 2027)

type Cents = dict[tuple[str, int], int]


def _document(figures: dict[str, Cents], *, supplement: int | None = None) -> AccountDocument:
    return AccountDocument(
        document_id=1 if supplement is None else 2,
        plan_year=2026,
        statement="result",
        supplement=supplement,
        sha256=PLAN if supplement is None else SUPPLEMENT,
        title="Invented",
        official_url="https://example.invalid/",
        fetched_at=datetime(2026, 12, 1, tzinfo=UTC),
        source_date=None,
        source_lines=99,
        check_status="exact",
        figures={
            ("21110", account): AccountFigure(f"Konto {account}", line, cents)
            for line, (account, cents) in enumerate(figures.items(), start=5)
        },
    )


def _row(cells: dict[tuple[str, int], int], slug: str = "schule") -> ReleasedRow:
    return ReleasedRow(
        unit_slug=slug,
        product="21110",
        statement="result",
        part=1,
        position=13,
        row_no=13,
        account_groups=("52",),
        check_status="exact",
        cells={key: (number, euros) for number, (key, euros) in enumerate(cells.items(), start=4)},
    )


def test_accounts_that_add_up_become_the_rows_breakdown() -> None:
    plan = _document({"5211000": {Y2026: 30_050}, "5241000": {Y2026: 7_000}, "5411000": {Y2026: 1}})
    lines, matched, _without, differences = match_account_figures([_row({Y2026: 371})], plan)
    assert [(line.account, line.cells[0].amount_eur) for line in lines] == [
        ("5211000", 301),
        ("5241000", 70),
    ]
    assert (matched, differences) == (1, [])
    assert (lines[0].cells[0].document_sha256, lines[0].cells[0].source_line) == (PLAN, 5)


def test_a_row_that_differs_keeps_its_printed_figure_and_is_reported() -> None:
    plan = _document({"5211000": {Y2025: 10_000, Y2026: 30_000}})
    lines, matched, _without, (difference,) = match_account_figures(
        [_row({Y2025: 100, Y2026: 302})], plan
    )
    assert [cell.fiscal_year for cell in lines[0].cells] == [2025]
    assert matched == 1
    assert (difference.fiscal_year, difference.released_eur, difference.accounts_cents) == (
        2026,
        302,
        30_000,
    )


def test_a_supplement_is_added_and_the_replaced_figure_kept() -> None:
    plan = _document({"5211000": {Y2026: 30_000}, "5241000": {Y2026: 7_000}})
    change = _document({"5211000": {Y2026: -5_000}, "5291000": {Y2026: 900}}, supplement=1)
    lines, *_ = match_account_figures([_row({Y2026: 329})], plan, [change])
    changed, unchanged, added = (line.cells[0] for line in lines)
    assert (changed.amount_eur, changed.supplement, changed.document_sha256) == (250, 1, SUPPLEMENT)
    assert (changed.replaced_amount_eur, changed.replaced_document_sha256) == (300, PLAN)
    assert (unchanged.amount_eur, unchanged.supplement) == (70, None)
    assert (added.amount_eur, added.replaced_document_sha256) == (9, None)


def test_a_year_the_printed_supplement_leaves_alone_takes_the_plans_accounts() -> None:
    plan = _document({"5211000": {Y2027: 30_000}})
    change = _document({"5211000": {Y2027: 100_000}}, supplement=1)
    lines, _matched, without, differences = match_account_figures(
        [_row({Y2027: 300})], plan, [change]
    )
    assert (lines[0].cells[0].amount_eur, lines[0].cells[0].supplement) == (300, None)
    assert (without, differences) == (1, [])


def test_a_renumbered_product_takes_each_year_where_the_plan_prints_it() -> None:
    plan = _document({"5211000": {Y2025: 10_000, Y2026: 30_000}})
    old, new = _row({Y2025: 100, Y2026: 0}, "alt"), _row({Y2025: 0, Y2026: 300}, "neu")
    lines, *_ = match_account_figures([old, new], plan)
    assert {line.row.unit_slug: [cell.fiscal_year for cell in line.cells] for line in lines} == {
        "alt": [2025],
        "neu": [2026],
    }


def test_a_product_the_portal_does_not_know_is_a_difference() -> None:
    lines, matched, _without, differences = match_account_figures(
        [_row({Y2026: 300})], _document({})
    )
    assert (lines, matched, len(differences)) == ([], 0, 1)
