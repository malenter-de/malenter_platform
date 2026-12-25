"""Archive-gated statement-page coverage test for ``budget_pdf.plans``.

Verifies that every page of a budget plan, supplementary budget or annual
accounts PDF whose title names a statutory statement of the state's form either:

- belongs to a table read into ``Reading.tables``,
- is collected as ``Reading.outlined``,
- is listed in ``Reading.skipped`` with an explicit reason, or
- is classified as a non-statement page (divider, TOC, memo annex, or footnote
  sheet) by ``classify_non_statement_page`` (or a trailing ``Nachrichtlich``
  body page).

Also proves the coverage check goes red when a read table is dropped.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import pytest

from budget_pdf.plans import (
    Reading,
    classify_non_statement_page,
    grid,
    read_tables,
    title,
)
from budget_pdf.text import Page, read_pages
from haushaltsrecht import SCHLESWIG_HOLSTEIN, StateProfile

pytestmark = pytest.mark.integration


def find_uncovered_statement_pages(
    pages: Sequence[Page],
    reading: Reading,
    *,
    profile: StateProfile,
) -> list[tuple[int, str]]:
    """Return ``(page_number, title_text)`` for any statement-titled page unaccounted for."""
    read_pages_set = {p for table in reading.tables for p in table.pages}
    outlined_set = set(reading.outlined)
    skipped_set = {p for p, _reason in reading.skipped}
    uncovered: list[tuple[int, str]] = []

    for page in pages:
        if page.number in outlined_set or page.outlined:
            continue
        named = title(page.lines)
        if named is None:
            continue
        start, statement, year, supplement, overall, accounts, bare = named
        if page.number in read_pages_set or page.number in skipped_set:
            continue
        layout = grid(
            page.lines,
            supplement=supplement,
            accounts=accounts,
            start=start,
            year=year,
            bare=bare,
            overall=overall,
            statement=statement,
            profile=profile,
        )
        if layout is None:
            if (
                classify_non_statement_page(
                    page,
                    start=start,
                    overall=overall,
                    accounts=accounts,
                    bare=bare,
                )
                is not None
            ):
                continue
        else:
            index, _cols = layout
            header_slice = page.lines[start + 1 : index]
            body = page.lines[index + 1 :]
            if accounts and any("nachrichtlich" in ln.text.lower() for ln in header_slice):
                continue
            if (
                overall
                and not accounts
                and body
                and body[0].text.lower().startswith("nachrichtlich")
            ):
                continue
        uncovered.append((page.number, page.lines[start].text))
    return uncovered


def test_statement_coverage_goes_red_when_a_table_is_dropped(sheet, table_rows) -> None:
    """Dropping one table from a Reading must fail the statement-page coverage check."""
    ov_fin = sheet("financial", 2025, units=()).rows(table_rows("financial")).page(10)
    ov_fin.lines[0].words[0].text = "Finanzplan"
    partial = (
        sheet("result", 2025, units=(("Budgetgruppe", "1201", "1.1.1", "Verwaltung"),))
        .rows(table_rows("result"))
        .page(20)
    )
    pages = [ov_fin, partial]
    reading = read_tables(pages, profile=SCHLESWIG_HOLSTEIN)

    assert find_uncovered_statement_pages(pages, reading, profile=SCHLESWIG_HOLSTEIN) == []

    # Simulate dropping the overall financial plan table -> coverage check must fail.
    dropped = Reading(
        tables=[t for t in reading.tables if not (t.overall and t.statement == "financial")],
        skipped=list(reading.skipped),
        outlined=list(reading.outlined),
        pages=reading.pages,
    )
    uncovered = find_uncovered_statement_pages(pages, dropped, profile=SCHLESWIG_HOLSTEIN)
    assert uncovered == [(10, "Finanzplan 2025")]


def _archive_statement_pdfs(archive: Path) -> list[Path]:
    pdfs: list[Path] = []
    for pdf in sorted(archive.rglob("*.pdf")):
        if not pdf.is_file():
            continue
        low = pdf.name.lower()
        if (
            low.startswith("haushaltsplan_")
            or (low.startswith("jahresabschluss_") and "kurverwaltung" not in low)
            or "nachtragshaushaltsplan" in low
        ):
            pdfs.append(pdf)
    return pdfs


@pytest.mark.parametrize("shard", range(8))
@pytest.mark.timeout(600)
def test_every_archived_statement_page_is_read_classified_or_skipped(
    archive: Path, shard: int
) -> None:
    """Every statement-titled page across all archived plans, supplements and accounts is accounted for."""
    all_pdfs = _archive_statement_pdfs(archive)
    assert len(all_pdfs) >= 16, f"expected >= 16 archived budget PDFs, found {len(all_pdfs)}"

    for pdf in all_pdfs[shard::8]:
        pages = list(read_pages(pdf))
        reading = read_tables(pages, profile=SCHLESWIG_HOLSTEIN)
        assert reading.skipped == [], f"{pdf.name}: unexpected skipped pages {reading.skipped}"
        uncovered = find_uncovered_statement_pages(pages, reading, profile=SCHLESWIG_HOLSTEIN)
        assert uncovered == [], f"{pdf.name}: uncovered statement-titled pages {uncovered}"

        # For every yearly budget plan, verify both overall result and overall financial plans exist.
        if pdf.name.lower().startswith("haushaltsplan_"):
            overall_stmts = {t.statement for t in reading.tables if t.overall}
            assert overall_stmts == {"result", "financial"}, (
                f"{pdf.name}: expected overall result & financial plans, got {overall_stmts}"
            )
