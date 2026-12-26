"""Archive-gated integration proof for ``budget_pdf.tax_overview`` over all plans.

Reads the § 6 (1) no. 1 GemHVO tax overview table from every archived yearly
budget plan (2020–2026) and archived supplementary budget (2025, 2026) under
``BUDGET_PDF_ARCHIVE``, verifying:

- Plans 2020, 2021, 2023, 2024, 2026 and 1st supplement 2026 read ``exact``;
- Plan 2025 flags the misprinted column head ``Ergebinis`` as ``incomplete``
  while every arithmetic sum holds with zero findings;
- Plan 2022 carries the § 6 Abs. 1 Nr. 1 heading on a raster-scan page and is
  explicitly reported in ``unreadable_pages``;
- 1st supplement 2025 carries no § 6 Abs. 1 Nr. 1 table;
- Plan 2020 and 2021 preserve the cameral-budget footnote on 2016–2018;
- 1st supplement 2026's 2026 column gives single taxes + § 32 FAG = 13,624 TEUR
  (matching Row 1 = 13,624,100 EUR) and levies = 5,133 TEUR (matching Row 15 =
  5,132,800 EUR).

Skipped cleanly when ``BUDGET_PDF_ARCHIVE`` is unset.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from budget_pdf.tax_overview import read_tax_overviews
from budget_pdf.text import read_pages
from haushaltsrecht import SCHLESWIG_HOLSTEIN
from haushaltsrecht.state_forms import CATALOGUE_BY_CODE
from malenter.statement_checks import check_tax_overview

pytestmark = pytest.mark.integration

_PLAN_RE = re.compile(r"^haushaltsplan_(\d{4})\.pdf$", re.IGNORECASE)
_SUPP_2025_RE = re.compile(r"^1\._nachtrag.*2025\.pdf$", re.IGNORECASE)
_SUPP_2026_RE = re.compile(r"^1\._nachtrag.*2026.*seite_1-\d+\.pdf$", re.IGNORECASE)


def _locate_documents(archive: Path) -> tuple[dict[int, Path], Path | None, Path | None]:
    plans: dict[int, Path] = {}
    supp_2025: Path | None = None
    supp_2026: Path | None = None
    for pdf in sorted(archive.rglob("*.pdf")):
        if not pdf.is_file():
            continue
        m = _PLAN_RE.fullmatch(pdf.name)
        if m is not None:
            plans[int(m.group(1))] = pdf
        elif _SUPP_2025_RE.fullmatch(pdf.name):
            supp_2025 = pdf
        elif _SUPP_2026_RE.fullmatch(pdf.name):
            supp_2026 = pdf
    return plans, supp_2025, supp_2026


@pytest.mark.timeout(120)
def test_all_archived_plans_and_supplements_tax_overview(archive: Path) -> None:
    plans, supp_2025, supp_2026 = _locate_documents(archive)
    assert {2020, 2021, 2022, 2023, 2024, 2025, 2026}.issubset(plans)
    assert supp_2026 is not None

    # Yearly plans 2020, 2021, 2023, 2024, 2026 must read exact.
    for year in (2020, 2021, 2023, 2024, 2026):
        reading = read_tax_overviews(
            read_pages(plans[year], range(1, 40)), profile=SCHLESWIG_HOLSTEIN
        )
        assert reading.unreadable_pages == [], f"plan {year}: unexpected unreadable pages"
        assert len(reading.tables) == 1, f"plan {year}: expected 1 table"
        table = reading.tables[0]
        verdict = check_tax_overview(table, profile=SCHLESWIG_HOLSTEIN)
        assert verdict.status == "exact", (
            f"plan {year}: expected exact, got {verdict.status} "
            f"(problems={table.problems}, findings={verdict.findings}, missing={verdict.missing})"
        )
        assert table.unit_eur == 1000
        assert [c.fiscal_year for c in table.columns] == list(range(year - 4, year + 1))

        if year == 2020:
            assert [c.footnote_marks for c in table.columns[:3]] == [("1)",), ("1)",), ("1)",)]
            assert "kameral" in table.footnotes.get("1)", "").lower()
        if year == 2021:
            assert [c.footnote_marks for c in table.columns[:2]] == [("1)",), ("1)",)]
            assert "kameral" in table.footnotes.get("1)", "").lower()

    # Plan 2022 embeds the § 6 Abs. 1 Nr. 1 table as a raster scan on page 15.
    reading_2022 = read_tax_overviews(
        read_pages(plans[2022], range(1, 25)), profile=SCHLESWIG_HOLSTEIN
    )
    assert reading_2022.tables == []
    assert len(reading_2022.unreadable_pages) == 1
    assert reading_2022.unreadable_pages[0][0] == 15

    # Plan 2025 misprints the 2022 column head as `Ergebinis` -> incomplete (no guess!), sums exact.
    reading_2025 = read_tax_overviews(
        read_pages(plans[2025], range(1, 35)), profile=SCHLESWIG_HOLSTEIN
    )
    assert len(reading_2025.tables) == 1
    table_2025 = reading_2025.tables[0]
    verdict_2025 = check_tax_overview(table_2025, profile=SCHLESWIG_HOLSTEIN)
    assert verdict_2025.status == "incomplete"
    assert verdict_2025.findings == []
    assert verdict_2025.missing == []
    assert any("Ergebinis" in p for p in table_2025.problems)
    col_2022 = next(c for c in table_2025.columns if c.fiscal_year == 2022)
    assert col_2022.raw_kind == "Ergebinis"
    assert col_2022.printed_kind is None

    # 1st supplement 2025 carries no § 6 Abs. 1 Nr. 1 table.
    if supp_2025 is not None:
        reading_s25 = read_tax_overviews(
            read_pages(supp_2025, range(1, 25)), profile=SCHLESWIG_HOLSTEIN
        )
        assert reading_s25.tables == []
        assert reading_s25.unreadable_pages == []

    # 1st supplement 2026 carries the in-force 2026 figures on page 12 and checks exact.
    reading_s26 = read_tax_overviews(
        read_pages(supp_2026, range(1, 20)), profile=SCHLESWIG_HOLSTEIN
    )
    assert reading_s26.unreadable_pages == []
    assert len(reading_s26.tables) == 1
    table_s26 = reading_s26.tables[0]
    verdict_s26 = check_tax_overview(table_s26, profile=SCHLESWIG_HOLSTEIN)
    assert verdict_s26.status == "exact"
    assert table_s26.page == 12

    col_2026 = next(c for c in table_s26.columns if c.fiscal_year == 2026)
    assert col_2026.printed_kind == "plan"
    by_code = {line.code: line for line in table_s26.lines}
    assert by_code["grundsteuer_b"].amounts_teur[col_2026.position] == 2470
    assert by_code["gewerbesteuer"].amounts_teur[col_2026.position] == 2650
    assert by_code["einkommensteuer_anteil"].amounts_teur[col_2026.position] == 6000
    assert by_code["kreisumlage"].amounts_teur[col_2026.position] == 4888

    # Proof: the nine taxes plus § 32 FAG equal 13,624 TEUR (= Row 1: 13,624,100 EUR),
    # and the levies equal 5,133 TEUR (= Row 15: 5,132,800 EUR).
    row1_sum = sum(
        line.amounts_teur.get(col_2026.position, 0)
        for line in table_s26.lines
        if not line.is_total and CATALOGUE_BY_CODE[line.code].budget_row == 1
    )
    row15_sum = sum(
        line.amounts_teur.get(col_2026.position, 0)
        for line in table_s26.lines
        if not line.is_total and CATALOGUE_BY_CODE[line.code].budget_row == 15
    )
    assert row1_sum == 13624
    assert row15_sum == 5133
    assert by_code["summe_allgemeine_deckungsmittel"].amounts_teur[col_2026.position] == 20428
    assert by_code["summe_umlagen"].amounts_teur[col_2026.position] == 5133
    assert by_code["differenz"].amounts_teur[col_2026.position] == 15295
