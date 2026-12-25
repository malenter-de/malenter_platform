"""Unit tests for ``haushalt.caveats``, ``getCaveats``, ``figure_kind``, and caveat checks.

Covers every requirement of the caveats architecture workpack:
1. Measure-level impact (printed, shown, diff, ``changes_short_form``) for result and
   all 9 financial measures across lens nodes, units, and series years, plus the canonical
   short-form rounding boundary rule.
2. Refile cancellation inside shared ancestors vs cross-boundary impact, and unused-row
   corrections (cash, closing, ``of_which_discretionary``) answered with document and
   unit only — never on totals.
3. Explicit ``[[correction_group]]`` grouping with DE/EN title and reason, plus
   deterministic auto-grouping and singleton grouping.
4. ``figure_kind`` derived strictly from source document kind and column role (never
   from the fiscal year).
5. Named withheld tables (``HeldBackTable``) on documents, units, lens nodes, comparisons,
   money flow, and series years, cleared at root when confirmed complete.
6. Requirement 7 report example: Plan 2022 over ``/`` (3 refiles within root + 10 amends
   on non-leaf ``Sachbereich 3``) has zero corrections changing the root total.
7. Release-time ``published.haushalt_caveat_check`` enforcement (missing check aborts
   ``getCaveats`` and ``freeze_release`` before writing anything).
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from haushalt.answers import (
    AmountRow,
    CorrectionRow,
    DocumentRow,
    HeldBackRow,
    PublishedRelease,
    ReleaseRow,
    UnitRow,
    get_accounts,
    get_budget,
    get_caveats,
    get_comparisons,
    get_flow,
    get_income,
    get_investments,
    get_plan,
    get_series,
)
from haushalt.caveats import (
    changes_short_form,
    compute_caveat_checks,
    figure_kind_for_column,
    is_unused_row_correction,
    short_form_bucket,
)
from haushalt.freeze import freeze_release, load_contract_validator
from haushalt.income import compute_income_checks
from haushalt.series import (
    compute_flow_checks,
    compute_investment_checks,
    compute_result_checks,
)
from haushalt.supplements_api import compute_supplement_checks
from haushaltsrecht import SCHLESWIG_HOLSTEIN
from haushaltsrecht.state_forms import (
    OVERALL_FINANCIAL_FORM,
    OVERALL_RESULT_FORM,
    PARTIAL_FINANCIAL_FORM,
    PARTIAL_RESULT_FORM,
)
from malenter.freeze import ProblemError

pytestmark = pytest.mark.unit

ARS = "999990000000"
NOW = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)


def _with_all_checks(rel: PublishedRelease) -> PublishedRelease:
    from haushalt.answers import compute_lens_unit_checks

    return replace(
        rel,
        income_checks=compute_income_checks(rel),
        flow_checks=compute_flow_checks(rel),
        investment_checks=compute_investment_checks(rel),
        result_checks=compute_result_checks(rel),
        supplement_checks=compute_supplement_checks(rel),
        caveat_checks=compute_caveat_checks(rel),
        lens_unit_checks=compute_lens_unit_checks(rel),
    )


def _amt(
    *,
    plan_year: int,
    statement: str,
    unit_slug: str,
    pos: int,
    row_no: int,
    label: str,
    col_no: int,
    kind: str,
    fy: int | None,
    amount_eur: int,
    sha: str,
    page: int = 10,
    is_total: bool = False,
    item_no: str | None = None,
) -> AmountRow:
    return AmountRow(
        ars=ARS,
        plan_year=plan_year,
        statement=statement,
        unit_slug=unit_slug,
        part=1,
        position=pos,
        row_no=row_no,
        item_no=item_no,
        breakdown=True if item_no is not None else None,
        is_total=is_total,
        account_groups=(),
        label=label,
        column_no=col_no,
        kind=kind,
        fiscal_year=fy,
        amount_eur=amount_eur,
        check_status="exact",
        document_sha256=sha,
        page=page,
    )


def _partial_result_rows(
    *,
    plan_year: int,
    unit_slug: str,
    sha: str,
    cols: list[tuple[int, str, int]],
    income: int,
    expenses: int,
    result: int | None = None,
    page: int = 20,
    discretionary: int | None = None,
) -> list[AmountRow]:
    res = (income - expenses) if result is None else result
    rows: list[AmountRow] = []
    spec: list[tuple[int, bool, str, int]] = [
        (1, False, "Steuern", income),
        (PARTIAL_RESULT_FORM.income, True, "Summe der ordentlichen Ertraege", income),
        (11, False, "Personalaufwendungen", expenses),
        (PARTIAL_RESULT_FORM.expenses, True, "Summe der ordentlichen Aufwendungen", expenses),
        (PARTIAL_RESULT_FORM.result, True, "Jahresergebnis", res),
    ]
    if discretionary is not None:
        spec.append(
            (
                PARTIAL_RESULT_FORM.of_which_discretionary,
                False,
                "davon freiwillige Leistungen",
                discretionary,
            )
        )
    for pos, (row_no, is_total, label, val) in enumerate(spec, start=1):
        for col_no, kind, fy in cols:
            rows.append(
                _amt(
                    plan_year=plan_year,
                    statement="result",
                    unit_slug=unit_slug,
                    pos=pos,
                    row_no=row_no,
                    label=label,
                    col_no=col_no,
                    kind=kind,
                    fy=fy,
                    amount_eur=val,
                    sha=sha,
                    page=page,
                    is_total=is_total,
                )
            )
    return rows


def _overall_result_rows(
    *,
    plan_year: int,
    sha: str,
    cols: list[tuple[int, str, int]],
    income: int,
    expenses: int,
    result: int | None = None,
    page: int = 5,
) -> list[AmountRow]:
    res = (income - expenses) if result is None else result
    rows: list[AmountRow] = []
    spec = [
        (1, False, "Steuern", income),
        (OVERALL_RESULT_FORM.income, True, "Summe der ordentlichen Ertraege", income),
        (11, False, "Personalaufwendungen", expenses),
        (OVERALL_RESULT_FORM.expenses, True, "Summe der ordentlichen Aufwendungen", expenses),
        (OVERALL_RESULT_FORM.result, True, "Jahresergebnis", res),
    ]
    for pos, (row_no, is_total, label, val) in enumerate(spec, start=1):
        for col_no, kind, fy in cols:
            rows.append(
                _amt(
                    plan_year=plan_year,
                    statement="result",
                    unit_slug="gesamthaushalt",
                    pos=pos,
                    row_no=row_no,
                    label=label,
                    col_no=col_no,
                    kind=kind,
                    fy=fy,
                    amount_eur=val,
                    sha=sha,
                    page=page,
                    is_total=is_total,
                )
            )
    return rows


def _partial_financial_rows(
    *,
    plan_year: int,
    unit_slug: str,
    sha: str,
    cols: list[tuple[int, str, int]],
    operating_in: int = 100_000,
    operating_out: int = 80_000,
    investing_in: int = 10_000,
    investing_out: int = 50_000,
    borrowing: int = 30_000,
    repayment: int = 10_000,
    cash_row_val: int | None = None,
    page: int = 21,
) -> list[AmountRow]:
    operating = operating_in - operating_out
    investing = investing_in - investing_out
    balance = operating + investing
    spec: list[tuple[int, bool, str, int]] = [
        (1, False, "Steuern und aehnliche Abgaben", operating_in),
        (PARTIAL_FINANCIAL_FORM.operating_in, True, "Einzahlungen lfd.", operating_in),
        (10, False, "Personalauszahlungen", operating_out),
        (PARTIAL_FINANCIAL_FORM.operating_out, True, "Auszahlungen lfd.", operating_out),
        (PARTIAL_FINANCIAL_FORM.operating, True, "Saldo lfd.", operating),
        (18, False, "Einzahlungen aus Investitionszuwendungen", investing_in),
        (PARTIAL_FINANCIAL_FORM.investing_in, True, "Einzahlungen Inv.", investing_in),
        (27, False, "Auszahlungen fuer Baumassnahmen", investing_out),
        (PARTIAL_FINANCIAL_FORM.investing_out, True, "Auszahlungen Inv.", investing_out),
        (PARTIAL_FINANCIAL_FORM.investing, True, "Saldo Inv.", investing),
        (PARTIAL_FINANCIAL_FORM.balance, True, "Finanzmittelueberschuss", balance),
        (PARTIAL_FINANCIAL_FORM.borrowing, False, "Aufnahme von Krediten", borrowing),
        (PARTIAL_FINANCIAL_FORM.repayment, False, "Tilgung von Krediten", repayment),
    ]
    if cash_row_val is not None:
        spec.append(
            (
                OVERALL_FINANCIAL_FORM.cash_carry_rows[0],
                False,
                "Aenderung liquide Mittel",
                cash_row_val,
            )
        )
    rows: list[AmountRow] = []
    for pos, (row_no, is_total, label, val) in enumerate(spec, start=1):
        for col_no, kind, fy in cols:
            rows.append(
                _amt(
                    plan_year=plan_year,
                    statement="financial",
                    unit_slug=unit_slug,
                    pos=pos,
                    row_no=row_no,
                    label=label,
                    col_no=col_no,
                    kind=kind,
                    fy=fy,
                    amount_eur=val,
                    sha=sha,
                    page=page,
                    is_total=is_total,
                )
            )
    return rows


# ---------------------------------------------------------------------------
# 1. Short-form rounding rule & figure_kind strict source mapping
# ---------------------------------------------------------------------------


def test_short_form_bucket_and_changes_short_form_boundaries() -> None:
    """Short-form buckets match the OpenAPI spec rounding rule across every threshold."""
    assert short_form_bucket(None) is None
    assert short_form_bucket(0) == ("exact", 0)
    assert short_form_bucket(9_999) == ("exact", 9_999)
    assert short_form_bucket(-9_999) == ("exact", -9_999)
    assert short_form_bucket(10_000) == ("thousand", 10)
    assert short_form_bucket(10_499) == ("thousand", 10)
    assert short_form_bucket(10_500) == ("thousand", 11)
    assert short_form_bucket(-10_500) == ("thousand", -11)
    # 999_499 rounds to 999 Tsd. €, 999_500 promotes to 1,0 Mio. €
    assert short_form_bucket(999_499) == ("thousand", 999)
    assert short_form_bucket(999_500) == ("million", 10)
    assert short_form_bucket(-999_500) == ("million", -10)
    # 999_949_999 rounds to 999,9 Mio. €, 999_950_000 promotes to 1,0 Mrd. €
    assert short_form_bucket(999_949_999) == ("million", 9_999)
    assert short_form_bucket(999_950_000) == ("billion", 10)
    assert short_form_bucket(-999_950_000) == ("billion", -10)

    # Plan 2024 real totals: 50,000 € misprint stays within "27,2 Mio. €" and "30,2 Mio. €".
    assert short_form_bucket(27_211_900) == ("million", 272)
    assert short_form_bucket(27_161_900) == ("million", 272)
    assert changes_short_form(27_211_900, 27_161_900) is False

    assert short_form_bucket(30_201_800) == ("million", 302)
    assert short_form_bucket(30_151_800) == ("million", 302)
    assert changes_short_form(30_201_800, 30_151_800) is False

    # Crossing a 0.1 Mio. € boundary DOES change short form.
    assert changes_short_form(27_211_900, 27_140_000) is True
    # Plan 2020 sign flip clearly changes short form.
    assert changes_short_form(19_785_000, -19_785_000) is True
    assert changes_short_form(None, 50_000) is True
    assert changes_short_form(None, None) is False


def test_figure_kind_depends_strictly_on_source_never_on_fiscal_year(
    haushalt_openapi_spec: Path,
) -> None:
    """Requirement 4: figure_kind follows strictly from document kind + column role, never year."""
    assert figure_kind_for_column("annual_accounts", "actual") == "annual_accounts"
    assert figure_kind_for_column("accounts", "actual") == "annual_accounts"
    assert figure_kind_for_column("budget_plan", "actual") == "preliminary_result"
    assert figure_kind_for_column("supplementary_budget", "actual") == "preliminary_result"
    assert figure_kind_for_column("budget_plan", "plan") == "planned"
    assert figure_kind_for_column("budget_plan", "previous_plan") == "planned"
    assert figure_kind_for_column("annual_accounts", "updated_plan") == "planned"
    assert figure_kind_for_column("annual_accounts", "carryover") == "planned"
    assert figure_kind_for_column("budget_plan", "commitment") == "planned"
    assert figure_kind_for_column("budget_plan", "planning") == "financial_planning"

    with pytest.raises(ValueError, match="Unsupported"):
        figure_kind_for_column("budget_plan", "forecast")

    # Even with an unusual year (e.g. annual_accounts for 2035, budget_plan actual for 2015,
    # budget_plan planning for 2016), figure_kind follows source kind + role strictly.
    sha_plan = "a" * 64
    sha_acc = "b" * 64
    release = ReleaseRow(
        release_id=1,
        dataset_id="haushalt",
        label="2026-12-24.1",
        released_at=NOW,
        licence="CC-BY-4.0",
        ars=ARS,
        area_name="Musterstadt",
        note=None,
    )
    docs = (
        DocumentRow(
            plan_year=2017,
            kind="budget_plan",
            title="Haushaltsplan 2017",
            official_url="https://example.invalid/plan-2017.pdf",
            sha256=sha_plan,
            pages=10,
            fetched_at=NOW,
            tables=2,
            held_back=0,
        ),
        DocumentRow(
            plan_year=2035,
            kind="annual_accounts",
            title="Jahresabschluss 2035",
            official_url="https://example.invalid/ja-2035.pdf",
            sha256=sha_acc,
            pages=10,
            fetched_at=NOW,
            tables=1,
            held_back=0,
        ),
    )
    units = (
        UnitRow(2017, "pb-11101", "Produktbudget", "11101", "1.1.1", "Verwaltung", None),
        UnitRow(
            2035,
            "jahresabschluss",
            "Jahresabschluss",
            None,
            None,
            "Jahresabschluss",
            None,
            is_whole_budget=True,
        ),
    )
    plan_cols = [
        (1, "result", 2015),
        (2, "plan", 2016),
        (3, "plan", 2017),
        (4, "plan", 2018),
    ]
    amounts = (
        *_partial_result_rows(
            plan_year=2017,
            unit_slug="pb-11101",
            sha=sha_plan,
            cols=plan_cols,
            income=100000,
            expenses=90000,
        ),
        _amt(
            plan_year=2035,
            statement="result",
            unit_slug="jahresabschluss",
            pos=1,
            row_no=1,
            label="Steuern",
            col_no=6,
            kind="result",
            fy=2035,
            amount_eur=200000,
            sha=sha_acc,
            is_total=False,
        ),
        _amt(
            plan_year=2035,
            statement="result",
            unit_slug="jahresabschluss",
            pos=2,
            row_no=OVERALL_RESULT_FORM.income,
            label="Ertraege",
            col_no=6,
            kind="result",
            fy=2035,
            amount_eur=200000,
            sha=sha_acc,
            is_total=True,
        ),
        _amt(
            plan_year=2035,
            statement="result",
            unit_slug="jahresabschluss",
            pos=3,
            row_no=11,
            label="Personal",
            col_no=6,
            kind="result",
            fy=2035,
            amount_eur=180000,
            sha=sha_acc,
            is_total=False,
        ),
        _amt(
            plan_year=2035,
            statement="result",
            unit_slug="jahresabschluss",
            pos=4,
            row_no=OVERALL_RESULT_FORM.expenses,
            label="Aufwendungen",
            col_no=6,
            kind="result",
            fy=2035,
            amount_eur=180000,
            sha=sha_acc,
            is_total=True,
        ),
        _amt(
            plan_year=2035,
            statement="result",
            unit_slug="jahresabschluss",
            pos=5,
            row_no=OVERALL_RESULT_FORM.result,
            label="Jahresergebnis",
            col_no=6,
            kind="result",
            fy=2035,
            amount_eur=20000,
            sha=sha_acc,
            is_total=True,
        ),
    )
    rel = _with_all_checks(
        PublishedRelease(
            release=release,
            documents=docs,
            units=units,
            amounts=amounts,
            profile=SCHLESWIG_HOLSTEIN,
        )
    )
    validator = load_contract_validator(haushalt_openapi_spec)

    budget = get_budget(rel, ARS)
    validator.validate("getBudget", f"/v1/budget/{ARS}", budget)
    by_y = {y["fiscal_year"]: y for y in budget["years"]}
    assert by_y[2015]["figure_kind"] == "preliminary_result"
    assert by_y[2016]["figure_kind"] == "planned"
    assert by_y[2017]["figure_kind"] == "planned"
    assert by_y[2018]["figure_kind"] == "financial_planning"

    plan = get_plan(rel, ARS, 2017)
    validator.validate("getPlan", f"/v1/budget/{ARS}/plans/2017", plan)
    assert [c["figure_kind"] for c in plan["columns"]] == [
        "preliminary_result",
        "planned",
        "planned",
        "financial_planning",
    ]
    assert [t["figure_kind"] for t in plan["totals"]] == [
        "preliminary_result",
        "planned",
        "planned",
        "financial_planning",
    ]

    acc = get_accounts(rel, ARS, 2035)
    validator.validate("getAccounts", f"/v1/budget/{ARS}/accounts/2035", acc)
    assert acc["columns"][0]["figure_kind"] == "annual_accounts"
    # Verify getAccounts figure_kind via getIncome (accounts-only year 2035) and getCaveats.
    caveats = get_caveats(rel, ARS, require_stored_checks=True)
    validator.validate("getCaveats", f"/v1/budget/{ARS}/caveats", caveats)
    acc_cav = next(a for a in caveats["accounts"] if a["fiscal_year"] == 2035)
    assert acc_cav["figure_kind"] == "annual_accounts"

    # Also verify figure_kind on getIncome, getFlow, getInvestments, getComparisons, getSeries.
    inc_2015 = get_income(rel, ARS, 2015, require_stored_checks=True)
    assert inc_2015["default"]["figure_kind"] == "preliminary_result"
    inc_2035 = get_income(rel, ARS, 2035, require_stored_checks=True)
    assert inc_2035["default"]["figure_kind"] == "annual_accounts"
    flow_2015 = get_flow(rel, ARS, 2015, require_stored_checks=True)
    assert flow_2015["default"]["figure_kind"] == "preliminary_result"
    inv_2015 = get_investments(rel, ARS, 2015, require_stored_checks=True)
    assert inv_2015["default"]["figure_kind"] == "preliminary_result"
    cmp_2015 = get_comparisons(rel, ARS, 2015, require_stored_checks=True)
    assert cmp_2015["default"]["root_figure_kind"] == "preliminary_result"
    series = get_series(rel, ARS)
    root_s = next(n for n in series["nodes"] if n["id"] == "root")
    s_by_y = {r["fiscal_year"]: r for r in root_s["years"]}
    assert s_by_y[2015]["actual"]["figure_kind"] == "preliminary_result"
    assert s_by_y[2017]["planned"]["figure_kind"] == "planned"
    assert s_by_y[2018]["planning"]["figure_kind"] == "financial_planning"


# ---------------------------------------------------------------------------
# 2. Requirement 7: Plan 2022 over / has zero corrections changing root total
# ---------------------------------------------------------------------------


def test_plan_2022_over_root_has_no_correction_changing_total(
    haushalt_openapi_spec: Path,
) -> None:
    """Requirement 7 report example: Plan 2022's 3 refiles + 10 Sachbereich-3 amends do not change /."""
    sha_2022 = "2" * 64
    release = ReleaseRow(
        release_id=1,
        dataset_id="haushalt",
        label="2026-12-24.1",
        released_at=NOW,
        licence="CC-BY-4.0",
        ars=ARS,
        area_name="Musterstadt",
        note=None,
    )
    # 3 refiles within root:
    # - 1.1.1 -> 1.2.2 (same area-1, different groups group-1-1 vs group-1-2)
    # - 5.3.7 -> 5.4.6 (same area-5, different groups group-5-3 vs group-5-4)
    # - 5.3.7 -> 5.7.3 (same area-5, different groups group-5-3 vs group-5-7)
    # Plus 10 amends on non-leaf Sachbereich 3 (rows 25 & 26 across 5 columns, -4,000 € on result).
    cols = [
        (1, "result", 2020),
        (2, "plan", 2021),
        (3, "plan", 2022),
        (4, "plan", 2023),
        (5, "plan", 2024),
    ]
    refiles = (
        CorrectionRow(
            kind="refile",
            unit_slug="pb-12201",
            unit_level="Produktbudget",
            unit_key="12201",
            unit_name="Ordnungsamt",
            statement="result",
            part=1,
            page=60,
            printed_level="Produktbudget",
            printed_key="11101",
            printed_name="Steuerung",
            row_no=None,
            item_no=None,
            label=None,
            column_no=None,
            fiscal_year=None,
            column_kind=None,
            printed_eur=None,
            corrected_eur=None,
            note="Tabelle unter 1.1.1 gedruckt, gehoert zu 1.2.2.",
            note_en="Table printed under 1.1.1, belongs to 1.2.2.",
            printed_unit_slug="pb-11101",
        ),
        CorrectionRow(
            kind="refile",
            unit_slug="pb-54601",
            unit_level="Produktbudget",
            unit_key="54601",
            unit_name="Parkplaetze",
            statement="result",
            part=1,
            page=140,
            printed_level="Produktbudget",
            printed_key="53701",
            printed_name="Abfallwirtschaft",
            row_no=None,
            item_no=None,
            label=None,
            column_no=None,
            fiscal_year=None,
            column_kind=None,
            printed_eur=None,
            corrected_eur=None,
            note="Tabelle unter 5.3.7 gedruckt, gehoert zu 5.4.6.",
            note_en="Table printed under 5.3.7, belongs to 5.4.6.",
            printed_unit_slug="pb-53701",
        ),
        CorrectionRow(
            kind="refile",
            unit_slug="pb-57301",
            unit_level="Produktbudget",
            unit_key="57301",
            unit_name="Wirtschaftsbetriebe",
            statement="result",
            part=1,
            page=141,
            printed_level="Produktbudget",
            printed_key="53701",
            printed_name="Abfallwirtschaft",
            row_no=None,
            item_no=None,
            label=None,
            column_no=None,
            fiscal_year=None,
            column_kind=None,
            printed_eur=None,
            corrected_eur=None,
            note="Tabelle unter 5.3.7 gedruckt, gehoert zu 5.7.3.",
            note_en="Table printed under 5.3.7, belongs to 5.7.3.",
            printed_unit_slug="pb-53701",
        ),
    )
    sb3_amends: list[CorrectionRow] = []
    for col_no, col_kind, fy in cols:
        sb3_amends.append(
            CorrectionRow(
                kind="amend",
                unit_slug="sachbereich-3",
                unit_level="Sachbereich",
                unit_key="3",
                unit_name="Bauen und Umwelt",
                statement="result",
                part=1,
                page=120,
                printed_level=None,
                printed_key=None,
                printed_name=None,
                row_no=25,
                item_no=None,
                label="Aufwendungen aus internen Leistungsbeziehungen",
                column_no=col_no,
                fiscal_year=fy,
                column_kind=col_kind,
                printed_eur=10_000,
                corrected_eur=14_000,
                note="Zeile 25 um 4.000 EUR korrigiert.",
                note_en="Row 25 corrected by 4,000 EUR.",
                group_id="plan-2022-sb3-4000",
                group_title="Rechenfehler um 4.000 EUR im Sachbereich 3",
                group_title_en="4,000 EUR arithmetic error in Sachbereich 3",
                group_reason="Im Sachbereich 3 fehlen 4.000 EUR interne Aufwendungen.",
                group_reason_en="Sachbereich 3 omits 4,000 EUR of internal charges.",
            )
        )
        sb3_amends.append(
            CorrectionRow(
                kind="amend",
                unit_slug="sachbereich-3",
                unit_level="Sachbereich",
                unit_key="3",
                unit_name="Bauen und Umwelt",
                statement="result",
                part=1,
                page=120,
                printed_level=None,
                printed_key=None,
                printed_name=None,
                row_no=PARTIAL_RESULT_FORM.result,
                item_no=None,
                label="Jahresergebnis",
                column_no=col_no,
                fiscal_year=fy,
                column_kind=col_kind,
                printed_eur=-1_200_000,
                corrected_eur=-1_204_000,
                note="Folgekorrektur Zeile 26.",
                note_en="Follow-up correction row 26.",
                group_id="plan-2022-sb3-4000",
                group_title="Rechenfehler um 4.000 EUR im Sachbereich 3",
                group_title_en="4,000 EUR arithmetic error in Sachbereich 3",
                group_reason="Im Sachbereich 3 fehlen 4.000 EUR interne Aufwendungen.",
                group_reason_en="Sachbereich 3 omits 4,000 EUR of internal charges.",
            )
        )

    doc = DocumentRow(
        plan_year=2022,
        kind="budget_plan",
        title="Haushaltsplan 2022",
        official_url="https://example.invalid/plan-2022.pdf",
        sha256=sha_2022,
        pages=200,
        fetched_at=NOW,
        tables=6,
        held_back=0,
        corrections=(*refiles, *sb3_amends),
    )
    units = (
        UnitRow(2022, "gesamthaushalt", "Gesamthaushalt", "0", None, "Gesamthaushalt", None),
        UnitRow(
            2022,
            "sachbereich-1",
            "Sachbereich",
            "1",
            None,
            "Zentrale Verwaltung",
            "gesamthaushalt",
        ),
        UnitRow(2022, "pb-11101", "Produktbudget", "11101", "1.1.1", "Steuerung", "sachbereich-1"),
        UnitRow(
            2022, "pb-12201", "Produktbudget", "12201", "1.2.2", "Ordnungsamt", "sachbereich-1"
        ),
        UnitRow(
            2022,
            "sachbereich-3",
            "Sachbereich",
            "3",
            None,
            "Bauen und Umwelt",
            "gesamthaushalt",
        ),
        UnitRow(
            2022,
            "pb-53701",
            "Produktbudget",
            "53701",
            "5.3.7",
            "Abfallwirtschaft",
            "sachbereich-3",
        ),
        UnitRow(
            2022, "pb-54601", "Produktbudget", "54601", "5.4.6", "Parkplaetze", "sachbereich-3"
        ),
        UnitRow(
            2022,
            "pb-57301",
            "Produktbudget",
            "57301",
            "5.7.3",
            "Wirtschaftsbetriebe",
            "sachbereich-3",
        ),
    )
    amounts = tuple(
        _overall_result_rows(
            plan_year=2022,
            sha=sha_2022,
            cols=cols,
            income=1_000_000,
            expenses=2_500_000,
            page=10,
        )
        + _partial_result_rows(
            plan_year=2022,
            unit_slug="pb-11101",
            sha=sha_2022,
            cols=cols,
            income=500_000,
            expenses=600_000,
            page=50,
        )
        + _partial_result_rows(
            plan_year=2022,
            unit_slug="pb-12201",
            sha=sha_2022,
            cols=cols,
            income=100_000,
            expenses=300_000,
            page=60,
        )
        + _partial_result_rows(
            plan_year=2022,
            unit_slug="sachbereich-3",
            sha=sha_2022,
            cols=cols,
            income=400_000,
            expenses=1_600_000,
            result=-1_204_000,
            page=120,
        )
        + _partial_result_rows(
            plan_year=2022,
            unit_slug="pb-53701",
            sha=sha_2022,
            cols=cols,
            income=200_000,
            expenses=500_000,
            page=130,
        )
        + _partial_result_rows(
            plan_year=2022,
            unit_slug="pb-54601",
            sha=sha_2022,
            cols=cols,
            income=100_000,
            expenses=600_000,
            page=140,
        )
        + _partial_result_rows(
            plan_year=2022,
            unit_slug="pb-57301",
            sha=sha_2022,
            cols=cols,
            income=100_000,
            expenses=500_000,
            page=141,
        )
    )
    rel = _with_all_checks(
        PublishedRelease(
            release=release,
            documents=(doc,),
            units=units,
            amounts=amounts,
            profile=SCHLESWIG_HOLSTEIN,
        )
    )

    validator = load_contract_validator(haushalt_openapi_spec)
    caveats = get_caveats(rel, ARS, require_stored_checks=True)
    validator.validate("getCaveats", f"/v1/budget/{ARS}/caveats", caveats)

    # Check row: 13 total corrections, 0 affecting root!
    chk = caveats["checks"][0]
    assert chk["total_corrections_count"] == 13
    assert chk["group_count"] == 4  # 3 singleton refiles + 1 explicit group for 10 SB3 amends
    assert chk["root_result_affected_count"] == 0
    assert chk["root_result_short_changed_count"] == 0

    plan_2022 = caveats["plans"][0]
    assert plan_2022["plan_year"] == 2022

    # Over `/`: task root and department root have ZERO caveats at all (no impacts,
    # no direct corrections, no descendant corrections) in every column.
    for lens_name in ("task", "department"):
        root_node = next((n for n in plan_2022["lenses"][lens_name] if n["id"] == "root"), None)
        assert root_node is None, f"{lens_name} root should have zero caveats: {root_node}"

    # Same-area refiles cancel at area-1 and area-5, AND at sachbereich-1!
    task_nodes = {n["id"]: n for n in plan_2022["lenses"]["task"]}
    for area_id in ("area-1", "area-5"):
        assert area_id not in task_nodes, f"{area_id} should have zero caveats"

    # Cross-group refiles DO affect group-1-1-1 (-300k expenses) and group-1-2-2 (+300k expenses).
    g11_2022 = next(
        c
        for c in task_nodes["group-1-1-1"]["columns"]
        if c["fiscal_year"] == 2022 and c["role"] == "plan"
    )
    g12_2022 = next(
        c
        for c in task_nodes["group-1-2-2"]["columns"]
        if c["fiscal_year"] == 2022 and c["role"] == "plan"
    )
    g11_exp = next(i for i in g11_2022["measures"] if i["measure"] == "expenses")
    g12_exp = next(i for i in g12_2022["measures"] if i["measure"] == "expenses")
    assert g11_exp["diff_eur"] == -300_000
    assert g12_exp["diff_eur"] == +300_000
    assert g11_exp["changes_short_form"] is True
    assert g12_exp["changes_short_form"] is True

    # Non-leaf Sachbereich 3 DOES see its own -4,000 € result correction grouped as 1 cause.
    dept_nodes = {n["id"]: n for n in plan_2022["lenses"]["department"]}
    sb3_2022 = next(
        c
        for c in dept_nodes["sachbereich-3"]["columns"]
        if c["fiscal_year"] == 2022 and c["role"] == "plan"
    )
    assert len(sb3_2022["measures"]) == 1
    sb3_res = sb3_2022["measures"][0]
    assert sb3_res["measure"] == "result"
    assert sb3_res["printed_eur"] == -1_200_000
    assert sb3_res["shown_eur"] == -1_204_000
    assert sb3_res["diff_eur"] == -4_000
    assert sb3_res["changes_short_form"] is False
    assert sb3_res["group_ids"] == ["plan-2022-sb3-4000"]

    # Series root over `/` also reports zero result impacts for every year of Plan 2022.
    series_root = next(n for n in caveats["series"] if n["id"] == "root")
    for yr in series_root["years"]:
        for slot in ("actual", "planned", "planning"):
            if yr[slot] is not None:
                assert yr[slot]["measures"] == []
                assert yr[slot]["total_changing_corrections"] == []
                assert yr[slot]["any_short_form_changed"] is False

    # And getSeries / getComparisons at root also report 0 corrections for Plan 2022!
    series = get_series(rel, ARS)
    s_root = next(n for n in series["nodes"] if n["id"] == "root")
    y2022 = next(r for r in s_root["years"] if r["fiscal_year"] == 2022)
    assert y2022["planned"]["corrected_count"] == 0
    assert y2022["planned"]["corrections"] == []

    cmps = get_comparisons(rel, ARS, 2022, require_stored_checks=True)
    root_cmp = next(n for n in cmps["default"]["lenses"]["task"]["nodes"] if n["id"] == "root")
    assert root_cmp["current_corrected_count"] == 0
    assert root_cmp["current_corrections"] == []


# ---------------------------------------------------------------------------
# 3. Grouping (Plan 2024 4x50k), unused rows (cash/discretionary), financial measures
# ---------------------------------------------------------------------------


def test_explicit_group_unused_rows_and_all_financial_measures(
    haushalt_openapi_spec: Path,
) -> None:
    """Covers Plan 2024 50k group (changes_short_form=False), unused cash/memo rows, and financial impacts."""
    sha = "4" * 64
    release = ReleaseRow(
        release_id=1,
        dataset_id="haushalt",
        label="2026-12-24.1",
        released_at=NOW,
        licence="CC-BY-4.0",
        ars=ARS,
        area_name="Musterstadt",
        note=None,
    )
    cols = [(1, "plan", 2024)]
    # Four 50k amends on Gesamthaushalt in one explicit group:
    # income 27,211,900 -> 27,161,900 (changes_short_form=False)
    # expenses 30,201,800 -> 30,151,800 (changes_short_form=False)
    # Plus one financial amend on pb-11101 investing_out (50k -> 250k, changes_short_form=True)
    # Plus one unused financial cash-block amend (row 44) and one unused result memo amend (row 26a/of_which).
    corrs = (
        CorrectionRow(
            kind="amend",
            unit_slug="gesamthaushalt",
            unit_level="Gesamthaushalt",
            unit_key=None,
            unit_name="Gesamthaushalt",
            statement="result",
            part=1,
            page=5,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=5,
            item_no=None,
            label="Privatrechtliche Leistungsentgelte",
            column_no=1,
            fiscal_year=2024,
            column_kind="plan",
            printed_eur=250_000,
            corrected_eur=200_000,
            note="50.000 EUR weniger.",
            note_en="50,000 EUR less.",
            unit_is_whole_budget=True,
            group_id="plan-2024-overall-50000",
            group_title="50.000-EUR-Fehler im Gesamthaushalt",
            group_title_en="50,000 EUR error in overall budget",
            group_reason="Alle vier Zeilen im Gesamtergebnisplan lagen um 50.000 EUR zu hoch.",
            group_reason_en="All four rows in the overall result plan were 50,000 EUR too high.",
        ),
        CorrectionRow(
            kind="amend",
            unit_slug="gesamthaushalt",
            unit_level="Gesamthaushalt",
            unit_key=None,
            unit_name="Gesamthaushalt",
            statement="result",
            part=1,
            page=5,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=OVERALL_RESULT_FORM.income,
            item_no=None,
            label="Summe der ordentlichen Ertraege",
            column_no=1,
            fiscal_year=2024,
            column_kind="plan",
            printed_eur=27_211_900,
            corrected_eur=27_161_900,
            note="Summe Ertraege.",
            note_en="Income total.",
            unit_is_whole_budget=True,
            group_id="plan-2024-overall-50000",
            group_title="50.000-EUR-Fehler im Gesamthaushalt",
            group_title_en="50,000 EUR error in overall budget",
            group_reason="Alle vier Zeilen im Gesamtergebnisplan lagen um 50.000 EUR zu hoch.",
            group_reason_en="All four rows in the overall result plan were 50,000 EUR too high.",
        ),
        CorrectionRow(
            kind="amend",
            unit_slug="gesamthaushalt",
            unit_level="Gesamthaushalt",
            unit_key=None,
            unit_name="Gesamthaushalt",
            statement="result",
            part=1,
            page=5,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=13,
            item_no=None,
            label="Aufwendungen fuer Sach- und Dienstleistungen",
            column_no=1,
            fiscal_year=2024,
            column_kind="plan",
            printed_eur=550_000,
            corrected_eur=500_000,
            note="50.000 EUR weniger.",
            note_en="50,000 EUR less.",
            unit_is_whole_budget=True,
            group_id="plan-2024-overall-50000",
            group_title="50.000-EUR-Fehler im Gesamthaushalt",
            group_title_en="50,000 EUR error in overall budget",
            group_reason="Alle vier Zeilen im Gesamtergebnisplan lagen um 50.000 EUR zu hoch.",
            group_reason_en="All four rows in the overall result plan were 50,000 EUR too high.",
        ),
        CorrectionRow(
            kind="amend",
            unit_slug="gesamthaushalt",
            unit_level="Gesamthaushalt",
            unit_key=None,
            unit_name="Gesamthaushalt",
            statement="result",
            part=1,
            page=5,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=OVERALL_RESULT_FORM.expenses,
            item_no=None,
            label="Summe der ordentlichen Aufwendungen",
            column_no=1,
            fiscal_year=2024,
            column_kind="plan",
            printed_eur=30_201_800,
            corrected_eur=30_151_800,
            note="Summe Aufwendungen.",
            note_en="Expenses total.",
            unit_is_whole_budget=True,
            group_id="plan-2024-overall-50000",
            group_title="50.000-EUR-Fehler im Gesamthaushalt",
            group_title_en="50,000 EUR error in overall budget",
            group_reason="Alle vier Zeilen im Gesamtergebnisplan lagen um 50.000 EUR zu hoch.",
            group_reason_en="All four rows in the overall result plan were 50,000 EUR too high.",
        ),
        # Financial investing_out summary row amend on pb-11101 (50k -> 250k).
        CorrectionRow(
            kind="amend",
            unit_slug="pb-11101",
            unit_level="Produktbudget",
            unit_key="11101",
            unit_name="Verwaltung",
            statement="financial",
            part=1,
            page=21,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=PARTIAL_FINANCIAL_FORM.investing_out,
            item_no=None,
            label="Auszahlungen Inv.",
            column_no=1,
            fiscal_year=2024,
            column_kind="plan",
            printed_eur=50_000,
            corrected_eur=250_000,
            note="Investitionsauszahlung berichtigt.",
            note_en="Investing outflow corrected.",
        ),
        # Unused cash row (row 44) on pb-11101.
        CorrectionRow(
            kind="amend",
            unit_slug="pb-11101",
            unit_level="Produktbudget",
            unit_key="11101",
            unit_name="Verwaltung",
            statement="financial",
            part=1,
            page=21,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=OVERALL_FINANCIAL_FORM.cash_carry_rows[0],
            item_no=None,
            label="Aenderung liquide Mittel",
            column_no=1,
            fiscal_year=2024,
            column_kind="plan",
            printed_eur=1_000,
            corrected_eur=2_000,
            note="Liquide Mittel korrigiert.",
            note_en="Cash line corrected.",
        ),
        # Unused discretionary memo row on pb-11101.
        CorrectionRow(
            kind="amend",
            unit_slug="pb-11101",
            unit_level="Produktbudget",
            unit_key="11101",
            unit_name="Verwaltung",
            statement="result",
            part=1,
            page=20,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=PARTIAL_RESULT_FORM.of_which_discretionary,
            item_no=None,
            label="davon freiwillige Leistungen",
            column_no=1,
            fiscal_year=2024,
            column_kind="plan",
            printed_eur=10_000,
            corrected_eur=12_000,
            note="Nachrichtliche Zeile korrigiert.",
            note_en="Memo row corrected.",
        ),
    )
    doc = DocumentRow(
        plan_year=2024,
        kind="budget_plan",
        title="Haushaltsplan 2024",
        official_url="https://example.invalid/plan-2024.pdf",
        sha256=sha,
        pages=100,
        fetched_at=NOW,
        tables=3,
        held_back=0,
        corrections=corrs,
    )
    units = (
        UnitRow(
            2024,
            "gesamthaushalt",
            "Gesamthaushalt",
            None,
            None,
            "Gesamthaushalt",
            None,
            is_whole_budget=True,
        ),
        UnitRow(
            2024, "pb-11101", "Produktbudget", "11101", "1.1.1", "Verwaltung", "gesamthaushalt"
        ),
    )
    amounts = tuple(
        _overall_result_rows(
            plan_year=2024,
            sha=sha,
            cols=cols,
            income=27_161_900,
            expenses=30_151_800,
            result=-2_989_900,
        )
        + _partial_result_rows(
            plan_year=2024,
            unit_slug="pb-11101",
            sha=sha,
            cols=cols,
            income=27_161_900,
            expenses=30_151_800,
            result=-2_989_900,
            discretionary=12_000,
        )
        + _partial_financial_rows(
            plan_year=2024,
            unit_slug="pb-11101",
            sha=sha,
            cols=cols,
            investing_out=250_000,
            cash_row_val=2_000,
        )
    )
    rel = _with_all_checks(
        PublishedRelease(
            release=release,
            documents=(doc,),
            units=units,
            amounts=amounts,
            profile=SCHLESWIG_HOLSTEIN,
        )
    )

    validator = load_contract_validator(haushalt_openapi_spec)
    caveats = get_caveats(rel, ARS, require_stored_checks=True)
    validator.validate("getCaveats", f"/v1/budget/{ARS}/caveats", caveats)

    # Check document-level groups and unused rows.
    doc_caveat = caveats["documents"][0]
    g_50k = next(g for g in doc_caveat["groups"] if g["id"] == "plan-2024-overall-50000")
    assert g_50k["explicit"] is True
    assert len(g_50k["corrections"]) == 4
    assert g_50k["title_de"] == "50.000-EUR-Fehler im Gesamthaushalt"
    assert g_50k["title_en"] == "50,000 EUR error in overall budget"
    assert g_50k["changes_any_total"] is True
    assert g_50k["unused_rows_only"] is False
    assert len(doc_caveat["unused_row_corrections"]) == 2
    assert all(
        is_unused_row_correction(c, profile=SCHLESWIG_HOLSTEIN)
        for c in doc_caveat["unused_row_corrections"]
    )

    # Root result impacts: income and expenses differ by -50,000 (changes_short_form=False);
    # result itself is unchanged; unused rows NEVER appear on root!
    p2024 = caveats["plans"][0]
    root_col = next(n for n in p2024["lenses"]["task"] if n["id"] == "root")["columns"][0]
    res_measures = {"income", "expenses", "result"}
    res_by_m = {i["measure"]: i for i in root_col["measures"] if i["measure"] in res_measures}
    assert set(res_by_m) == {"income", "expenses"}
    assert res_by_m["income"]["printed_eur"] == 27_211_900
    assert res_by_m["income"]["shown_eur"] == 27_161_900
    assert res_by_m["income"]["diff_eur"] == -50_000
    assert res_by_m["income"]["changes_short_form"] is False
    assert res_by_m["expenses"]["printed_eur"] == 30_201_800
    assert res_by_m["expenses"]["shown_eur"] == 30_151_800
    assert res_by_m["expenses"]["diff_eur"] == -50_000
    assert res_by_m["expenses"]["changes_short_form"] is False

    # C1: overall financial plan is not released and has no own financial amend,
    # so root does NOT invent a financial printed_eur from partial plan pb-11101!
    fin_by_m = {i["measure"]: i for i in root_col["measures"] if i["measure"] not in res_measures}
    assert fin_by_m == {}

    # Area/group above pb-11101 carries sum_of_printed_parts_eur (with printed_eur=None);
    # unused cash row NEVER appears as a financial impact!
    area_col = next(n for n in p2024["lenses"]["task"] if n["id"] == "area-1")["columns"][0]
    area_fin = {i["measure"]: i for i in area_col["measures"] if i["measure"] not in res_measures}
    assert set(area_fin) == {"investing_out"}
    assert area_fin["investing_out"]["printed_eur"] is None
    assert area_fin["investing_out"]["sum_of_printed_parts_eur"] == 50_000
    assert area_fin["investing_out"]["shown_eur"] == 250_000
    assert area_fin["investing_out"]["diff_eur"] == 200_000
    assert area_fin["investing_out"]["changes_short_form"] is True

    # Unit pb-11101 answers its 2 unused-row corrections explicitly without polluting result_impacts,
    # and carries its own printed_eur=50_000 for investing_out.
    u_pb = next(u for u in p2024["units"] if u["slug"] == "pb-11101")
    u_unused = [c for t in u_pb["tables"] for c in t["unused_row_corrections"]]
    assert len(u_unused) == 2
    assert [i for i in u_pb["columns"][0]["measures"] if i["measure"] in res_measures] == []
    pb_fin = {
        i["measure"]: i for i in u_pb["columns"][0]["measures"] if i["measure"] not in res_measures
    }
    assert set(pb_fin) == {"investing_out"}
    assert pb_fin["investing_out"]["printed_eur"] == 50_000
    assert pb_fin["investing_out"]["sum_of_printed_parts_eur"] is None
    assert pb_fin["investing_out"]["shown_eur"] == 250_000
    assert pb_fin["investing_out"]["changes_short_form"] is True

    # Check row counts match what the answers hold after C1.
    chk = caveats["checks"][0]
    assert chk["unused_row_corrections_count"] == 2
    assert chk["root_result_affected_count"] == 2
    assert chk["root_result_short_changed_count"] == 0
    assert chk["root_financial_affected_count"] == 0
    assert chk["root_financial_short_changed_count"] == 0


# ---------------------------------------------------------------------------
# 4. Requirement 5: Named withheld tables + confirmed-complete clearing at root
# ---------------------------------------------------------------------------


def test_withheld_tables_named_and_cleared_at_root_when_confirmed_complete(
    haushalt_openapi_spec: Path,
) -> None:
    """Requirement 5: totals lacking a withheld table name it; confirmed-complete clears root only."""
    sha_2025 = "5" * 64
    sha_2024 = "4" * 64
    release = ReleaseRow(
        release_id=1,
        dataset_id="haushalt",
        label="2026-12-24.1",
        released_at=NOW,
        licence="CC-BY-4.0",
        ars=ARS,
        area_name="Musterstadt",
        note=None,
    )
    hb_res = HeldBackRow(
        unit_slug="pb-21101",
        level="Produktbudget",
        key="21101",
        unit_name="Grundschulen",
        statement="result",
        part=1,
        reason="Spaltensumme weicht ab.",
        note_en="Column total differs.",
    )
    hb_fin = HeldBackRow(
        unit_slug="pb-21101",
        level="Produktbudget",
        key="21101",
        unit_name="Grundschulen",
        statement="financial",
        part=1,
        reason="Finanzplan weicht ab.",
        note_en="Financial plan differs.",
    )
    doc_2025 = DocumentRow(
        plan_year=2025,
        kind="budget_plan",
        title="Haushaltsplan 2025",
        official_url="https://example.invalid/plan-2025.pdf",
        sha256=sha_2025,
        pages=100,
        fetched_at=NOW,
        tables=2,
        held_back=2,
        held_back_tables=(hb_res, hb_fin),
    )
    # Plan 2024 has NO held-back tables and prints identical 2024 plan totals -> confirms 2024 complete.
    doc_2024 = DocumentRow(
        plan_year=2024,
        kind="budget_plan",
        title="Haushaltsplan 2024",
        official_url="https://example.invalid/plan-2024.pdf",
        sha256=sha_2024,
        pages=100,
        fetched_at=NOW,
        tables=2,
        held_back=0,
    )
    units = (
        UnitRow(2025, "pb-11101", "Produktbudget", "11101", "1.1.1", "Verwaltung", None),
        UnitRow(2025, "pb-21101", "Produktbudget", "21101", "2.1.1", "Grundschulen", None),
        UnitRow(2024, "pb-11101", "Produktbudget", "11101", "1.1.1", "Verwaltung", None),
    )
    cols_2025 = [(1, "plan", 2024), (2, "plan", 2025)]
    cols_2024 = [(1, "plan", 2024)]
    amounts = tuple(
        _partial_result_rows(
            plan_year=2025,
            unit_slug="pb-11101",
            sha=sha_2025,
            cols=cols_2025,
            income=500_000,
            expenses=400_000,
        )
        + _partial_result_rows(
            plan_year=2024,
            unit_slug="pb-11101",
            sha=sha_2024,
            cols=cols_2024,
            income=500_000,
            expenses=400_000,
        )
    )
    rel = _with_all_checks(
        PublishedRelease(
            release=release,
            documents=(doc_2025, doc_2024),
            units=units,
            amounts=amounts,
            profile=SCHLESWIG_HOLSTEIN,
        )
    )

    validator = load_contract_validator(haushalt_openapi_spec)
    caveats = get_caveats(rel, ARS, require_stored_checks=True)
    validator.validate("getCaveats", f"/v1/budget/{ARS}/caveats", caveats)

    p2025 = next(p for p in caveats["plans"] if p["plan_year"] == 2025)
    root_node = next(n for n in p2025["lenses"]["task"] if n["id"] == "root")
    col_2024 = next(c for c in root_node["columns"] if c["fiscal_year"] == 2024)
    col_2025 = next(c for c in root_node["columns"] if c["fiscal_year"] == 2025)

    # 2024 column at root is confirmed complete by Plan 2024 -> held_back cleared!
    assert col_2024["held_back"]["result_confirmed_complete"] is True
    assert col_2024["held_back"]["result_tables"] == []

    # 2025 column at root is NOT confirmed complete -> names the withheld table!
    assert col_2025["held_back"]["result_confirmed_complete"] is False
    assert [t["unit"]["slug"] for t in col_2025["held_back"]["result_tables"]] == ["pb-21101"]
    assert [t["unit"]["slug"] for t in col_2025["held_back"]["financial_tables"]] == ["pb-21101"]

    # Flow, comparisons, and series for 2025 also carry named held_back_tables!
    flow_2025 = get_flow(rel, ARS, 2025, require_stored_checks=True)
    assert [t["unit"]["slug"] for t in flow_2025["default"]["held_back_tables"]] == ["pb-21101"]
    cmps_2025 = get_comparisons(rel, ARS, 2025, require_stored_checks=True)
    root_cmp = next(n for n in cmps_2025["default"]["lenses"]["task"]["nodes"] if n["id"] == "root")
    assert [t["unit"]["slug"] for t in root_cmp["current_held_back_tables"]] == ["pb-21101"]
    series = get_series(rel, ARS)
    s_root = next(n for n in series["nodes"] if n["id"] == "root")
    s_2025 = next(r for r in s_root["years"] if r["fiscal_year"] == 2025)
    assert [t["unit"]["slug"] for t in s_2025["planned"]["held_back_tables"]] == ["pb-21101"]

    # Stored check records both held-back tables and the confirmed-complete column.
    chk_2025 = next(c for c in caveats["checks"] if c["plan_year"] == 2025)
    assert chk_2025["held_back_result_count"] == 1
    assert chk_2025["held_back_financial_count"] == 1
    assert {"fiscal_year": 2024, "role": "previous_plan"} in chk_2025["confirmed_complete_columns"]


# ---------------------------------------------------------------------------
# 5. Missing stored caveat check aborts getCaveats and freeze_release
# ---------------------------------------------------------------------------


def test_missing_caveat_checks_aborts_get_caveats_and_freeze(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """Missing published.haushalt_caveat_check aborts freeze before writing any file."""
    ars = sample_release.release.ars
    rel_missing = replace(sample_release, caveat_checks=())

    with pytest.raises(ProblemError) as exc_info:
        get_caveats(rel_missing, ars, require_stored_checks=True)
    assert exc_info.value.code == "missing_caveat_checks"
    assert "published.haushalt_caveat_check" in exc_info.value.detail

    out_dir = tmp_path / "should_not_exist"
    with pytest.raises(ProblemError) as freeze_exc:
        freeze_release(rel_missing, out_dir, spec_path=haushalt_openapi_spec)
    assert freeze_exc.value.code == "missing_caveat_checks"
    assert not out_dir.exists()


# ---------------------------------------------------------------------------
# 6. Review 2 red tests: C1, H1, M1, L1, L2
# ---------------------------------------------------------------------------


def test_review2_c1_printed_eur_repeats_only_own_document_cell(
    haushalt_openapi_spec: Path,
) -> None:
    """Review 2 C1: printed_eur repeats only a cell printed for that exact node/unit; never inferred."""
    sha = "a" * 64
    release = ReleaseRow(
        release_id=1,
        dataset_id="haushalt",
        label="2026-12-24.2",
        released_at=NOW,
        licence="CC-BY-4.0",
        ars=ARS,
        area_name="Musterstadt",
        note=None,
    )
    cols = [(1, "plan", 2023)]
    # Partial-plan financial amend on pb-12601 (retired fire brigade), while overall financial plan
    # is NOT released (gesamthaushalt only has a result table whose own printed cell equals shown).
    # Plus a leaf result amend on pb-11101 whose own result total printed 10,000 too high, while
    # gesamthaushalt's own printed result table ALREADY printed the right total (shown == printed).
    corrs = (
        CorrectionRow(
            kind="amend",
            unit_slug="pb-12601",
            unit_level="Produktgruppe",
            unit_key="126",
            unit_name="Brandschutz",
            statement="financial",
            part=1,
            page=190,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=16,
            item_no=None,
            label="Auszahlungen aus laufender Verwaltungstätigkeit",
            column_no=1,
            fiscal_year=2023,
            column_kind="plan",
            printed_eur=588_800,
            corrected_eur=0,
            note="Doppelt gedruckter Finanzplan.",
            note_en="Duplicate financial plan.",
            group_id="plan-2023-pg126-retired",
            group_title="Doppelt gedruckter Finanzplan",
            group_title_en="Duplicate financial plan",
            group_reason="Aufgelöste Einheit.",
            group_reason_en="Retired unit.",
        ),
        CorrectionRow(
            kind="amend",
            unit_slug="pb-11101",
            unit_level="Produktgruppe",
            unit_key="111",
            unit_name="Steuerung",
            statement="result",
            part=1,
            page=102,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=18,
            item_no=None,
            label="Ordentliche Aufwendungen",
            column_no=1,
            fiscal_year=2023,
            column_kind="plan",
            printed_eur=410_000,
            corrected_eur=400_000,
            note="Zeile 18 um 10.000 EUR zu hoch gedruckt.",
            note_en="Row 18 printed €10,000 too high.",
        ),
    )
    doc = DocumentRow(
        plan_year=2023,
        kind="budget_plan",
        title="Haushaltsplan 2023",
        official_url="https://example.invalid/plan-2023.pdf",
        sha256=sha,
        pages=200,
        fetched_at=NOW,
        tables=4,
        held_back=0,
        corrections=corrs,
    )
    units = (
        UnitRow(2023, "gesamthaushalt", "Gesamthaushalt", None, None, "Gesamthaushalt", None),
        UnitRow(2023, "pb-11101", "Produktgruppe", "111", "1.1.1", "Steuerung", "gesamthaushalt"),
        UnitRow(2023, "pb-12601", "Produktgruppe", "126", "1.2.6", "Brandschutz", "gesamthaushalt"),
    )
    # Gesamthaushalt result table prints exact shown totals (income=1,000,000, expenses=900,000, result=100,000)
    # matching pb-11101 (income=600k, expenses=400k) + pb-12601 (income=400k, expenses=500k).
    # Overall financial table is NOT released (only pb-12601 has a financial table).
    amounts = tuple(
        _overall_result_rows(
            plan_year=2023,
            sha=sha,
            cols=cols,
            income=1_000_000,
            expenses=900_000,
            page=90,
        )
        + _partial_result_rows(
            plan_year=2023,
            unit_slug="pb-11101",
            sha=sha,
            cols=cols,
            income=600_000,
            expenses=400_000,
            page=102,
        )
        + _partial_result_rows(
            plan_year=2023,
            unit_slug="pb-12601",
            sha=sha,
            cols=cols,
            income=400_000,
            expenses=500_000,
            page=188,
        )
        + _partial_financial_rows(
            plan_year=2023,
            unit_slug="pb-12601",
            sha=sha,
            cols=cols,
            operating_in=400_000,
            operating_out=0,
            page=190,
        )
    )
    rel = _with_all_checks(
        PublishedRelease(
            release=release,
            documents=(doc,),
            units=units,
            amounts=amounts,
            profile=SCHLESWIG_HOLSTEIN,
        )
    )
    validator = load_contract_validator(haushalt_openapi_spec)
    caveats = get_caveats(rel, ARS, require_stored_checks=True)
    validator.validate("getCaveats", f"/v1/budget/{ARS}/caveats", caveats)

    chk = caveats["checks"][0]
    # Overall financial plan is not released & has no own correction -> root has 0 financial measures!
    assert chk["root_financial_affected_count"] == 0
    assert chk["root_financial_short_changed_count"] == 0
    # Overall result table already printed exact shown totals -> root has 0 result measures!
    assert chk["root_result_affected_count"] == 0
    assert chk["root_result_short_changed_count"] == 0

    plan = caveats["plans"][0]
    root_task = next(n for n in plan["lenses"]["task"] if n["id"] == "root")
    root_2023 = next(c for c in root_task["columns"] if c["fiscal_year"] == 2023)
    assert root_2023["measures"] == []
    # Partial-plan correction stays listed as descendant correction on root!
    assert "pb-11101" in root_2023["descendant_unit_slugs"]

    # Group/area without own table: printed_eur MUST be None, sum_of_printed_parts_eur carries sum of printed parts!
    g111 = next(n for n in plan["lenses"]["task"] if n["id"] == "group-1-1-1")
    g111_2023 = next(c for c in g111["columns"] if c["fiscal_year"] == 2023)
    g111_exp = next(m for m in g111_2023["measures"] if m["measure"] == "expenses")
    assert g111_exp["printed_eur"] is None
    assert g111_exp["sum_of_printed_parts_eur"] == 410_000
    assert g111_exp["shown_eur"] == 400_000
    assert g111_exp["diff_eur"] == -10_000

    # Unit pb-11101 HAS its own table: printed_eur is its exact printed cell, sum_of_printed_parts_eur is None!
    u111 = next(u for u in plan["units"] if u["slug"] == "pb-11101")
    u111_exp = next(m for m in u111["columns"][0]["measures"] if m["measure"] == "expenses")
    assert u111_exp["printed_eur"] == 410_000
    assert u111_exp.get("sum_of_printed_parts_eur") is None
    assert u111_exp["shown_eur"] == 400_000


def test_review2_c1_overall_financial_amend_uses_own_printed_cell(
    haushalt_openapi_spec: Path,
) -> None:
    """Review 2 C1: when overall financial plan has an own amend (e.g. row 9), root uses its printed_eur."""
    sha = "b" * 64
    release = ReleaseRow(
        release_id=1,
        dataset_id="haushalt",
        label="2026-12-24.2",
        released_at=NOW,
        licence="CC-BY-4.0",
        ars=ARS,
        area_name="Musterstadt",
        note=None,
    )
    cols = [(1, "plan", 2024)]
    # Overall financial plan has an own amend on row 9 (operating_in): printed 26,553,700 -> shown 26,503,700.
    # Meanwhile a partial plan has an amend on row 16 (operating_out): 10,000 EUR too high.
    corrs = (
        CorrectionRow(
            kind="amend",
            unit_slug="gesamthaushalt",
            unit_level="Gesamthaushalt",
            unit_key=None,
            unit_name="Gesamthaushalt",
            statement="financial",
            part=1,
            page=87,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=9,
            item_no=None,
            label="Einzahlungen aus laufender Verwaltungstätigkeit",
            column_no=1,
            fiscal_year=2024,
            column_kind="plan",
            printed_eur=26_553_700,
            corrected_eur=26_503_700,
            note="Gesamtfinanzplan Zeile 9 um 50.000 EUR zu hoch.",
            note_en="Overall financial plan row 9 printed €50,000 too high.",
        ),
        CorrectionRow(
            kind="amend",
            unit_slug="pb-3303",
            unit_level="Budgetgruppe",
            unit_key="3303",
            unit_name="Gebäudewirtschaft",
            statement="financial",
            part=1,
            page=186,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=16,
            item_no=None,
            label="Auszahlungen aus laufender Verwaltungstätigkeit",
            column_no=1,
            fiscal_year=2024,
            column_kind="plan",
            printed_eur=1_010_000,
            corrected_eur=1_000_000,
            note="Budgetgruppe 3303 um 10.000 EUR zu hoch.",
            note_en="Budget group 3303 printed €10,000 too high.",
        ),
    )
    doc = DocumentRow(
        plan_year=2024,
        kind="budget_plan",
        title="Haushaltsplan 2024",
        official_url="https://example.invalid/plan-2024.pdf",
        sha256=sha,
        pages=200,
        fetched_at=NOW,
        tables=3,
        held_back=0,
        corrections=corrs,
    )
    units = (
        UnitRow(2024, "gesamthaushalt", "Gesamthaushalt", None, None, "Gesamthaushalt", None),
        UnitRow(
            2024, "pb-3303", "Budgetgruppe", "3303", "1.1.1", "Gebäudewirtschaft", "gesamthaushalt"
        ),
    )
    amounts = tuple(
        _overall_result_rows(
            plan_year=2024,
            sha=sha,
            cols=cols,
            income=26_503_700,
            expenses=28_541_600,
            page=85,
        )
        + _partial_result_rows(
            plan_year=2024,
            unit_slug="pb-3303",
            sha=sha,
            cols=cols,
            income=26_503_700,
            expenses=28_541_600,
            page=185,
        )
        + _partial_financial_rows(
            plan_year=2024,
            unit_slug="pb-3303",
            sha=sha,
            cols=cols,
            operating_in=26_503_700,
            operating_out=28_541_600,
            page=186,
        )
    )
    rel = _with_all_checks(
        PublishedRelease(
            release=release,
            documents=(doc,),
            units=units,
            amounts=amounts,
            profile=SCHLESWIG_HOLSTEIN,
        )
    )
    validator = load_contract_validator(haushalt_openapi_spec)
    caveats = get_caveats(rel, ARS, require_stored_checks=True)
    validator.validate("getCaveats", f"/v1/budget/{ARS}/caveats", caveats)

    root_task = next(n for n in caveats["plans"][0]["lenses"]["task"] if n["id"] == "root")
    col_2024 = next(c for c in root_task["columns"] if c["fiscal_year"] == 2024)
    measures_by_name = {m["measure"]: m for m in col_2024["measures"]}
    # Row 9 own amend MUST appear with its exact printed cell (26,553,700 -> 26,503,700).
    assert "operating_in" in measures_by_name
    assert measures_by_name["operating_in"]["printed_eur"] == 26_553_700
    assert measures_by_name["operating_in"]["shown_eur"] == 26_503_700
    assert measures_by_name["operating_in"].get("sum_of_printed_parts_eur") is None
    # Partial-plan row 16 amend must NOT invent an overall operating_out measure on root!
    assert "operating_out" not in measures_by_name


def test_review2_h1_parent_unit_without_own_table_aggregates_children_like_group(
    haushalt_openapi_spec: Path,
) -> None:
    """Review 2 H1: department-lens parent unit without own table reports measures and descendant corrections."""
    sha = "c" * 64
    release = ReleaseRow(
        release_id=1,
        dataset_id="haushalt",
        label="2026-12-24.2",
        released_at=NOW,
        licence="CC-BY-4.0",
        ars=ARS,
        area_name="Musterstadt",
        note=None,
    )
    cols = [(1, "result", 2020), (2, "plan", 2022)]
    # Parent unit `3-produktbereich-53` has NO table of its own; its children are `pb-537` and `pb-538`.
    # 1) Refile leaves `3-produktbereich-53`: `pb-537` -> `pb-546` (under `3-produktbereich-54`).
    # 2) Refile stays within `3-produktbereich-53`: `pb-537` -> `pb-538` (cancels inside `3-produktbereich-53`!).
    # 3) Amend on `pb-538` changes 2022 expenses by -5,000 EUR.
    corrs = (
        CorrectionRow(
            kind="refile",
            unit_slug="pb-546",
            unit_level="Produktgruppe",
            unit_key="546",
            unit_name="Parkeinrichtungen",
            statement="result",
            part=1,
            page=230,
            printed_level="Produktgruppe",
            printed_key="537",
            printed_name="Abfallwirtschaft",
            row_no=None,
            item_no=None,
            label=None,
            column_no=None,
            fiscal_year=None,
            column_kind=None,
            printed_eur=None,
            corrected_eur=None,
            note="Tabelle gehoert zu 5.4.6.",
            note_en="Table belongs to 5.4.6.",
            printed_unit_slug="pb-537",
        ),
        CorrectionRow(
            kind="refile",
            unit_slug="pb-538",
            unit_level="Produktgruppe",
            unit_key="538",
            unit_name="Abwasser",
            statement="result",
            part=1,
            page=231,
            printed_level="Produktgruppe",
            printed_key="537",
            printed_name="Abfallwirtschaft",
            row_no=None,
            item_no=None,
            label=None,
            column_no=None,
            fiscal_year=None,
            column_kind=None,
            printed_eur=None,
            corrected_eur=None,
            note="Tabelle gehoert zu 5.3.8.",
            note_en="Table belongs to 5.3.8.",
            printed_unit_slug="pb-537",
        ),
        CorrectionRow(
            kind="amend",
            unit_slug="pb-538",
            unit_level="Produktgruppe",
            unit_key="538",
            unit_name="Abwasser",
            statement="result",
            part=1,
            page=231,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=18,
            item_no=None,
            label="Ordentliche Aufwendungen",
            column_no=2,
            fiscal_year=2022,
            column_kind="plan",
            printed_eur=25_000,
            corrected_eur=20_000,
            note="Zeile 18 um 5.000 EUR zu hoch.",
            note_en="Row 18 printed €5,000 too high.",
        ),
    )
    doc = DocumentRow(
        plan_year=2022,
        kind="budget_plan",
        title="Haushaltsplan 2022",
        official_url="https://example.invalid/plan-2022.pdf",
        sha256=sha,
        pages=260,
        fetched_at=NOW,
        tables=3,
        held_back=0,
        corrections=corrs,
    )
    units = (
        UnitRow(2022, "sb-3", "Sachbereich", "3", None, "Bauen und Umwelt", None),
        UnitRow(2022, "3-pb-53", "Produktbereich", "53", "5.3", "Ver- und Entsorgung", "sb-3"),
        UnitRow(2022, "pb-537", "Produktgruppe", "537", "5.3.7", "Abfallwirtschaft", "3-pb-53"),
        UnitRow(2022, "pb-538", "Produktgruppe", "538", "5.3.8", "Abwasser", "3-pb-53"),
        UnitRow(2022, "3-pb-54", "Produktbereich", "54", "5.4", "Verkehrsflaechen", "sb-3"),
        UnitRow(2022, "pb-546", "Produktgruppe", "546", "5.4.6", "Parkeinrichtungen", "3-pb-54"),
    )
    # Only the 3 leaves have tables (3-pb-53 and 3-pb-54 have NO tables of their own!).
    amounts = tuple(
        _partial_result_rows(
            plan_year=2022,
            unit_slug="pb-537",
            sha=sha,
            cols=cols,
            income=6_000,
            expenses=10_000,
            page=227,
        )
        + _partial_result_rows(
            plan_year=2022,
            unit_slug="pb-538",
            sha=sha,
            cols=cols,
            income=12_000,
            expenses=20_000,
            page=231,
        )
        + _partial_result_rows(
            plan_year=2022,
            unit_slug="pb-546",
            sha=sha,
            cols=cols,
            income=40_000,
            expenses=30_000,
            page=230,
        )
    )
    rel = _with_all_checks(
        PublishedRelease(
            release=release,
            documents=(doc,),
            units=units,
            amounts=amounts,
            profile=SCHLESWIG_HOLSTEIN,
        )
    )
    validator = load_contract_validator(haushalt_openapi_spec)
    caveats = get_caveats(rel, ARS, require_stored_checks=True)
    validator.validate("getCaveats", f"/v1/budget/{ARS}/caveats", caveats)

    dept_nodes = {n["id"]: n for n in caveats["plans"][0]["lenses"]["department"]}
    # Parent unit 3-pb-53 MUST be present (was previously missing completely!).
    assert "3-pb-53" in dept_nodes
    pb53_2020 = next(c for c in dept_nodes["3-pb-53"]["columns"] if c["fiscal_year"] == 2020)
    pb53_2020_inc = next(m for m in pb53_2020["measures"] if m["measure"] == "income")
    # Refile leaving 3-pb-53 (pb-537 -> pb-546: 40,000 income) counts; intra-parent refile (pb-537 -> pb-538) cancels!
    assert pb53_2020_inc["printed_eur"] is None
    assert pb53_2020_inc["sum_of_printed_parts_eur"] == 58_000  # 18,000 shown + 40,000 moved out
    assert pb53_2020_inc["shown_eur"] == 18_000
    assert pb53_2020_inc["diff_eur"] == -40_000
    assert "pb-537" in pb53_2020["descendant_unit_slugs"]
    assert "pb-538" not in pb53_2020["descendant_unit_slugs"]

    pb53_2022 = next(c for c in dept_nodes["3-pb-53"]["columns"] if c["fiscal_year"] == 2022)
    pb53_2022_exp = next(m for m in pb53_2022["measures"] if m["measure"] == "expenses")
    # 2022 expenses: shown 30,000; printed parts had +30,000 moved out + 5,000 amend = 65,000!
    assert pb53_2022_exp["printed_eur"] is None
    assert pb53_2022_exp["sum_of_printed_parts_eur"] == 65_000
    assert pb53_2022_exp["diff_eur"] == -35_000
    assert set(pb53_2022["descendant_unit_slugs"]) == {"pb-537", "pb-538"}

    # Parent unit 3-pb-54 also reports the incoming +40,000 refile!
    assert "3-pb-54" in dept_nodes
    pb54_2020 = next(c for c in dept_nodes["3-pb-54"]["columns"] if c["fiscal_year"] == 2020)
    pb54_2020_inc = next(m for m in pb54_2020["measures"] if m["measure"] == "income")
    assert pb54_2020_inc["printed_eur"] is None
    assert pb54_2020_inc["sum_of_printed_parts_eur"] == 0
    assert pb54_2020_inc["shown_eur"] == 40_000
    assert pb54_2020_inc["diff_eur"] == 40_000


def test_review2_h1_parent_unit_includes_commitment_column_financial_measures(
    haushalt_openapi_spec: Path,
) -> None:
    """Review 2 H1 (commitment column): parent unit without own financial table reports child commitment measures."""
    sha = "a1" * 32
    release = ReleaseRow(
        release_id=1,
        dataset_id="haushalt",
        label="2026-12-24.2",
        released_at=NOW,
        licence="CC-BY-4.0",
        ars=ARS,
        area_name="Musterstadt",
        note=None,
    )
    cols = [(1, "plan", 2023)]
    fin_cols = [(1, "plan", 2023), (2, "commitment", None)]
    corrs = (
        CorrectionRow(
            kind="amend",
            unit_slug="pg-126",
            unit_level="Produktgruppe",
            unit_key="126",
            unit_name="Brandschutz",
            statement="financial",
            part=1,
            page=120,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=PARTIAL_FINANCIAL_FORM.investing_out,
            item_no=None,
            label="Auszahlungen aus Investitionstaetigkeit",
            column_no=2,
            fiscal_year=None,
            column_kind="commitment",
            printed_eur=400_000,
            corrected_eur=0,
            note="Verpflichtungsermaechtigung auf 0 korrigiert.",
            note_en="Commitment authorisation corrected to 0.",
        ),
    )
    doc = DocumentRow(
        plan_year=2023,
        kind="budget_plan",
        title="Haushaltsplan 2023",
        official_url="https://example.invalid/plan-2023.pdf",
        sha256=sha,
        pages=200,
        fetched_at=NOW,
        tables=3,
        held_back=0,
        corrections=corrs,
    )
    units = (
        UnitRow(
            2023,
            "gesamthaushalt",
            "Gesamthaushalt",
            None,
            None,
            "Gesamthaushalt",
            None,
            is_whole_budget=True,
        ),
        UnitRow(2023, "bg-3103", "Budgetgruppe", "3103", None, "Sicherheit", "gesamthaushalt"),
        UnitRow(2023, "pg-126", "Produktgruppe", "126", "1.2.6", "Brandschutz", "bg-3103"),
    )
    amounts = tuple(
        _overall_result_rows(
            plan_year=2023, sha=sha, cols=cols, income=100_000, expenses=100_000, result=0
        )
        + _partial_result_rows(
            plan_year=2023,
            unit_slug="pg-126",
            sha=sha,
            cols=cols,
            income=100_000,
            expenses=100_000,
            result=0,
        )
        + _partial_financial_rows(
            plan_year=2023,
            unit_slug="pg-126",
            sha=sha,
            cols=fin_cols,
            investing_out=0,
        )
    )
    rel = _with_all_checks(
        PublishedRelease(
            release=release,
            documents=(doc,),
            units=units,
            amounts=amounts,
            profile=SCHLESWIG_HOLSTEIN,
        )
    )
    validator = load_contract_validator(haushalt_openapi_spec)
    caveats = get_caveats(rel, ARS, require_stored_checks=True)
    validator.validate("getCaveats", f"/v1/budget/{ARS}/caveats", caveats)

    dept_nodes = {n["id"]: n for n in caveats["plans"][0]["lenses"]["department"]}
    assert "bg-3103" in dept_nodes
    comm_col = next(
        (c for c in dept_nodes["bg-3103"]["columns"] if c["role"] == "commitment"),
        None,
    )
    assert comm_col is not None, "parent unit bg-3103 must include commitment column measures"
    assert comm_col["fiscal_year"] is None
    inv_out = next(m for m in comm_col["measures"] if m["measure"] == "investing_out")
    assert inv_out["printed_eur"] is None
    assert inv_out["sum_of_printed_parts_eur"] == 400_000
    assert inv_out["shown_eur"] == 0
    assert inv_out["diff_eur"] == -400_000


def test_review2_m1_and_l1_document_order_and_english_auto_group_titles(
    haushalt_openapi_spec: Path,
) -> None:
    """Review 2 M1 & L1: CaveatDocument.corrections keeps document order; auto/singleton groups have English titles."""
    sha = "d" * 64
    release = ReleaseRow(
        release_id=1,
        dataset_id="haushalt",
        label="2026-12-24.2",
        released_at=NOW,
        licence="CC-BY-4.0",
        ars=ARS,
        area_name="Musterstadt",
        note=None,
    )
    cols = [(1, "plan", 2020)]
    # Interleaved groups: A1 (explicit grp-a), B1 (ungrouped amend), A2 (explicit grp-a), R1 (refile)
    corrs = (
        CorrectionRow(
            kind="amend",
            unit_slug="pb-111",
            unit_level="Produktgruppe",
            unit_key="111",
            unit_name="Steuerung",
            statement="result",
            part=1,
            page=50,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=1,
            item_no=None,
            label="Steuern",
            column_no=1,
            fiscal_year=2020,
            column_kind="plan",
            printed_eur=2_500,
            corrected_eur=0,
            note="Steuern zu hoch.",
            note_en="Taxes too high.",
            group_id="grp-a",
            group_title="Gruppe A",
            group_title_en="Group A",
            group_reason="Ursache A",
            group_reason_en="Cause A",
        ),
        CorrectionRow(
            kind="amend",
            unit_slug="gesamthaushalt",
            unit_level="Gesamthaushalt",
            unit_key=None,
            unit_name="Gesamthaushalt",
            statement="financial",
            part=1,
            page=95,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=45,
            item_no=None,
            label="Finanzmittelbestand am Anfang des Haushaltsjahres",
            column_no=1,
            fiscal_year=2020,
            column_kind="plan",
            printed_eur=None,
            corrected_eur=-1_759_218,
            note="Anfangsbestand fehlt im Druck.",
            note_en="Opening cash balance missing in print.",
        ),
        CorrectionRow(
            kind="amend",
            unit_slug="pb-111",
            unit_level="Produktgruppe",
            unit_key="111",
            unit_name="Steuerung",
            statement="result",
            part=1,
            page=50,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=7,
            item_no=None,
            label="Sonstige ordentliche Erträge",
            column_no=1,
            fiscal_year=2020,
            column_kind="plan",
            printed_eur=0,
            corrected_eur=2_500,
            note="Sonstige Erträge zu niedrig.",
            note_en="Other income too low.",
            group_id="grp-a",
            group_title="Gruppe A",
            group_title_en="Group A",
            group_reason="Ursache A",
            group_reason_en="Cause A",
        ),
    )
    doc = DocumentRow(
        plan_year=2020,
        kind="budget_plan",
        title="Haushaltsplan 2020",
        official_url="https://example.invalid/plan-2020.pdf",
        sha256=sha,
        pages=100,
        fetched_at=NOW,
        tables=2,
        held_back=0,
        corrections=corrs,
    )
    units = (
        UnitRow(2020, "gesamthaushalt", "Gesamthaushalt", None, None, "Gesamthaushalt", None),
        UnitRow(2020, "pb-111", "Produktgruppe", "111", "1.1.1", "Steuerung", "gesamthaushalt"),
    )
    amounts = tuple(
        _overall_result_rows(plan_year=2020, sha=sha, cols=cols, income=100_000, expenses=90_000)
        + _partial_result_rows(
            plan_year=2020, unit_slug="pb-111", sha=sha, cols=cols, income=100_000, expenses=90_000
        )
    )
    rel = _with_all_checks(
        PublishedRelease(
            release=release,
            documents=(doc,),
            units=units,
            amounts=amounts,
            profile=SCHLESWIG_HOLSTEIN,
        )
    )
    validator = load_contract_validator(haushalt_openapi_spec)
    caveats = get_caveats(rel, ARS, require_stored_checks=True)
    validator.validate("getCaveats", f"/v1/budget/{ARS}/caveats", caveats)

    cdoc = caveats["documents"][0]
    # M1: document-order corrections list preserves exact input order [row 1, row 45, row 7].
    assert [c["row"] for c in cdoc["corrections"]] == [1, 45, 7]

    # L1: ungrouped/auto-grouped financial row 45 must have an English title (not German label!).
    auto_grp = next(g for g in cdoc["groups"] if not g["explicit"])
    assert auto_grp["title_en"] is not None
    assert "Finanzmittelbestand" not in auto_grp["title_en"]
    assert "Opening cash" in auto_grp["title_en"] or "cash" in auto_grp["title_en"].lower()


def test_review2_l2_load_unit_propagates_unexpected_error(
    sample_release: PublishedRelease,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Review 2 L2: unexpected errors in get_unit must propagate, not be silently swallowed."""
    import haushalt.answers as answers_mod

    ars = sample_release.release.ars
    doc = replace(
        sample_release.documents[0],
        corrections=(
            CorrectionRow(
                kind="amend",
                unit_slug=sample_release.units[0].slug,
                unit_level=sample_release.units[0].level,
                unit_key=sample_release.units[0].key,
                unit_name=sample_release.units[0].name,
                statement="result",
                part=1,
                page=10,
                printed_level=None,
                printed_key=None,
                printed_name=None,
                row_no=18,
                item_no=None,
                label="Aufwendungen",
                column_no=1,
                fiscal_year=sample_release.documents[0].plan_year,
                column_kind="plan",
                printed_eur=100,
                corrected_eur=200,
                note="Test",
                note_en="Test",
            ),
        ),
    )
    rel = replace(sample_release, documents=(doc, *sample_release.documents[1:]))

    def _boom(*_args: object, **_kwargs: object) -> object:
        raise RuntimeError("unexpected unit loader crash")

    monkeypatch.setattr(answers_mod, "get_unit", _boom)
    with pytest.raises(RuntimeError, match="unexpected unit loader crash"):
        compute_caveat_checks(rel)
    with pytest.raises(RuntimeError, match="unexpected unit loader crash"):
        get_caveats(rel, ars, require_stored_checks=False)


# ---------------------------------------------------------------------------
# Review 1 defects (H2, M1, M2, M3, L1) — red tests first
# ---------------------------------------------------------------------------


def test_review1_h2_supplement_replaced_figure_not_blamed_on_base_misprint(
    haushalt_openapi_spec: Path,
) -> None:
    """Review 1 H2: a figure replaced by a supplement must not be blamed on the base plan's misprint."""
    sha_base = "a2" * 32
    sha_supp = "b2" * 32
    release = ReleaseRow(
        release_id=1,
        dataset_id="haushalt",
        label="2026-12-24.3",
        released_at=NOW,
        licence="CC-BY-4.0",
        ars=ARS,
        area_name="Musterstadt",
        note=None,
    )
    # Base plan printed expenses=90,000 (amended to 100,000) and income=190,000 (amended to 200,000).
    # Supplement 1 then raised expenses to 180,000 (leaving income unchanged at 200,000).
    corrs = (
        CorrectionRow(
            kind="amend",
            unit_slug="gesamthaushalt",
            unit_level="Gesamthaushalt",
            unit_key=None,
            unit_name="Gesamthaushalt",
            statement="result",
            part=1,
            page=5,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=OVERALL_RESULT_FORM.expenses,
            item_no=None,
            label="Summe der ordentlichen Aufwendungen",
            column_no=1,
            fiscal_year=2026,
            column_kind="plan",
            printed_eur=90_000,
            corrected_eur=100_000,
            note="Gesamtplan Aufwendungen berichtigt.",
            note_en="Overall expenses corrected.",
            unit_is_whole_budget=True,
        ),
        CorrectionRow(
            kind="amend",
            unit_slug="gesamthaushalt",
            unit_level="Gesamthaushalt",
            unit_key=None,
            unit_name="Gesamthaushalt",
            statement="result",
            part=1,
            page=5,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=OVERALL_RESULT_FORM.income,
            item_no=None,
            label="Summe der ordentlichen Ertraege",
            column_no=1,
            fiscal_year=2026,
            column_kind="plan",
            printed_eur=190_000,
            corrected_eur=200_000,
            note="Gesamtplan Ertraege berichtigt.",
            note_en="Overall income corrected.",
            unit_is_whole_budget=True,
        ),
        CorrectionRow(
            kind="amend",
            unit_slug="pb-11101",
            unit_level="Produktbudget",
            unit_key="11101",
            unit_name="Verwaltung",
            statement="result",
            part=1,
            page=20,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=OVERALL_RESULT_FORM.expenses,
            item_no=None,
            label="Summe der ordentlichen Aufwendungen",
            column_no=1,
            fiscal_year=2026,
            column_kind="plan",
            printed_eur=90_000,
            corrected_eur=100_000,
            note="Teilplan Aufwendungen berichtigt.",
            note_en="Partial expenses corrected.",
        ),
        CorrectionRow(
            kind="amend",
            unit_slug="pb-11101",
            unit_level="Produktbudget",
            unit_key="11101",
            unit_name="Verwaltung",
            statement="result",
            part=1,
            page=20,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=PARTIAL_RESULT_FORM.income,
            item_no=None,
            label="Summe der ordentlichen Ertraege",
            column_no=1,
            fiscal_year=2026,
            column_kind="plan",
            printed_eur=190_000,
            corrected_eur=200_000,
            note="Teilplan Ertraege berichtigt.",
            note_en="Partial income corrected.",
        ),
    )
    doc_base = DocumentRow(
        plan_year=2026,
        kind="budget_plan",
        title="Haushaltsplan 2026",
        official_url="https://example.invalid/plan-2026.pdf",
        sha256=sha_base,
        pages=100,
        fetched_at=NOW,
        tables=2,
        held_back=0,
        corrections=corrs,
    )
    doc_supp = DocumentRow(
        plan_year=2026,
        kind="supplementary_budget",
        title="1. Nachtrag 2026",
        official_url="https://example.invalid/nachtrag-1-2026.pdf",
        sha256=sha_supp,
        pages=30,
        fetched_at=NOW,
        tables=2,
        held_back=0,
        supplement=1,
    )
    units = (
        UnitRow(
            2026,
            "gesamthaushalt",
            "Gesamthaushalt",
            None,
            None,
            "Gesamthaushalt",
            None,
            is_whole_budget=True,
        ),
        UnitRow(
            2026,
            "pb-11101",
            "Produktbudget",
            "11101",
            "1.1.1",
            "Verwaltung",
            "gesamthaushalt",
        ),
    )

    def _supp_row(
        unit_slug: str,
        pos: int,
        row_no: int,
        label: str,
        *,
        is_total: bool,
        in_force: int,
        replaced: int | None,
        page: int,
    ) -> AmountRow:
        return AmountRow(
            ars=ARS,
            plan_year=2026,
            statement="result",
            unit_slug=unit_slug,
            part=1,
            position=pos,
            row_no=row_no,
            item_no=None,
            breakdown=None,
            is_total=is_total,
            account_groups=(),
            label=label,
            column_no=1,
            kind="plan",
            fiscal_year=2026,
            amount_eur=in_force,
            check_status="exact",
            document_sha256=sha_supp if replaced is not None else sha_base,
            page=12 if replaced is not None else page,
            supplement=1 if replaced is not None else None,
            replaced_amount_eur=replaced,
            replaced_document_sha256=sha_base if replaced is not None else None,
            replaced_page=page if replaced is not None else None,
        )

    amounts = (
        # Gesamthaushalt: income unchanged (200k), expenses replaced by supplement (100k -> 180k), result (100k -> 20k)
        _supp_row(
            "gesamthaushalt",
            1,
            1,
            "Steuern",
            is_total=False,
            in_force=200_000,
            replaced=None,
            page=5,
        ),
        _supp_row(
            "gesamthaushalt",
            2,
            OVERALL_RESULT_FORM.income,
            "Ertraege",
            is_total=True,
            in_force=200_000,
            replaced=None,
            page=5,
        ),
        _supp_row(
            "gesamthaushalt",
            3,
            11,
            "Personal",
            is_total=False,
            in_force=180_000,
            replaced=100_000,
            page=5,
        ),
        _supp_row(
            "gesamthaushalt",
            4,
            OVERALL_RESULT_FORM.expenses,
            "Aufwendungen",
            is_total=True,
            in_force=180_000,
            replaced=100_000,
            page=5,
        ),
        _supp_row(
            "gesamthaushalt",
            5,
            OVERALL_RESULT_FORM.result,
            "Jahresergebnis",
            is_total=True,
            in_force=20_000,
            replaced=100_000,
            page=5,
        ),
        # pb-11101: income unchanged (200k), expenses replaced by supplement (100k -> 180k), result (100k -> 20k)
        _supp_row(
            "pb-11101", 1, 1, "Steuern", is_total=False, in_force=200_000, replaced=None, page=20
        ),
        _supp_row(
            "pb-11101",
            2,
            PARTIAL_RESULT_FORM.income,
            "Ertraege",
            is_total=True,
            in_force=200_000,
            replaced=None,
            page=20,
        ),
        _supp_row(
            "pb-11101",
            3,
            11,
            "Personal",
            is_total=False,
            in_force=180_000,
            replaced=100_000,
            page=20,
        ),
        _supp_row(
            "pb-11101",
            4,
            PARTIAL_RESULT_FORM.expenses,
            "Aufwendungen",
            is_total=True,
            in_force=180_000,
            replaced=100_000,
            page=20,
        ),
        _supp_row(
            "pb-11101",
            5,
            PARTIAL_RESULT_FORM.result,
            "Jahresergebnis",
            is_total=True,
            in_force=20_000,
            replaced=100_000,
            page=20,
        ),
    )
    rel = _with_all_checks(
        PublishedRelease(
            release=release,
            documents=(doc_base, doc_supp),
            units=units,
            amounts=amounts,
            profile=SCHLESWIG_HOLSTEIN,
        )
    )
    validator = load_contract_validator(haushalt_openapi_spec)
    caveats = get_caveats(rel, ARS, require_stored_checks=True)
    validator.validate("getCaveats", f"/v1/budget/{ARS}/caveats", caveats)

    p2026 = caveats["plans"][0]
    # Unit pb-11101: expenses was replaced by Supplement 1 (180k) — must NOT blame +90k on the base misprint!
    u_pb = next(u for u in p2026["units"] if u["slug"] == "pb-11101")
    u_by_m = {m["measure"]: m for m in u_pb["columns"][0]["measures"]}
    assert "expenses" not in u_by_m, (
        f"Supplemented expenses must not be blamed on misprint: {u_by_m}"
    )
    assert u_by_m["income"]["printed_eur"] == 190_000
    assert u_by_m["income"]["shown_eur"] == 200_000
    assert u_by_m["income"]["diff_eur"] == 10_000

    # Whole-budget twin (root): expenses was replaced by Supplement 1 — must NOT blame +90k on the base misprint!
    root = next(n for n in p2026["lenses"]["task"] if n["id"] == "root")
    root_by_m = {m["measure"]: m for m in root["columns"][0]["measures"]}
    assert "expenses" not in root_by_m, (
        f"Root supplemented expenses must not be blamed on misprint: {root_by_m}"
    )
    assert root_by_m["income"]["printed_eur"] == 190_000
    assert root_by_m["income"]["shown_eur"] == 200_000
    assert root_by_m["income"]["diff_eur"] == 10_000

    # Area ancestor above pb-11101 must also not propagate a bogus delta for supplemented expenses.
    area1 = next(n for n in p2026["lenses"]["task"] if n["id"] == "area-1")
    area_by_m = {m["measure"]: m for m in area1["columns"][0]["measures"]}
    assert "expenses" not in area_by_m
    assert area_by_m["income"]["sum_of_printed_parts_eur"] == 190_000
    assert area_by_m["income"]["diff_eur"] == 10_000


def test_review1_m1_financing_item_amend_does_not_double_count_or_fake_total(
    haushalt_openapi_spec: Path,
) -> None:
    """Review 1 M1: financing item amends under explicit borrowing row never double-count or fake a total."""
    sha = "a3" * 32
    release = ReleaseRow(
        release_id=1,
        dataset_id="haushalt",
        label="2026-12-24.3",
        released_at=NOW,
        licence="CC-BY-4.0",
        ars=ARS,
        area_name="Musterstadt",
        note=None,
    )
    cols = [(1, "plan", 2024)]
    corrs = (
        # Unit A (pb-11101): BOTH the explicit borrowing row (37) AND its account line 6911000 amended 30k -> 40k.
        CorrectionRow(
            kind="amend",
            unit_slug="pb-11101",
            unit_level="Produktbudget",
            unit_key="11101",
            unit_name="Verwaltung",
            statement="financial",
            part=1,
            page=21,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=PARTIAL_FINANCIAL_FORM.borrowing,
            item_no=None,
            label="Aufnahme von Krediten",
            column_no=1,
            fiscal_year=2024,
            column_kind="plan",
            printed_eur=30_000,
            corrected_eur=40_000,
            note="Kreditaufnahme Zeile korrigiert.",
            note_en="Borrowing row corrected.",
        ),
        CorrectionRow(
            kind="amend",
            unit_slug="pb-11101",
            unit_level="Produktbudget",
            unit_key="11101",
            unit_name="Verwaltung",
            statement="financial",
            part=1,
            page=21,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=PARTIAL_FINANCIAL_FORM.borrowing,
            item_no="6921000",
            label="Kreditaufnahme Konto",
            column_no=1,
            fiscal_year=2024,
            column_kind="plan",
            printed_eur=30_000,
            corrected_eur=40_000,
            note="Kreditaufnahme Konto korrigiert.",
            note_en="Borrowing account corrected.",
        ),
        # Unit B (pb-11201): ONLY account line 6911000 amended 30k -> 40k; explicit borrowing row printed right at 40k!
        CorrectionRow(
            kind="amend",
            unit_slug="pb-11201",
            unit_level="Produktbudget",
            unit_key="11201",
            unit_name="Buergerbuero",
            statement="financial",
            part=1,
            page=31,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=PARTIAL_FINANCIAL_FORM.borrowing,
            item_no="6921000",
            label="Kreditaufnahme Konto",
            column_no=1,
            fiscal_year=2024,
            column_kind="plan",
            printed_eur=30_000,
            corrected_eur=40_000,
            note="Konto korrigiert; Summe stimmte.",
            note_en="Account corrected; total was right.",
        ),
    )
    doc = DocumentRow(
        plan_year=2024,
        kind="budget_plan",
        title="Haushaltsplan 2024",
        official_url="https://example.invalid/plan-2024.pdf",
        sha256=sha,
        pages=100,
        fetched_at=NOW,
        tables=5,
        held_back=0,
        corrections=corrs,
    )
    units = (
        UnitRow(
            2024,
            "gesamthaushalt",
            "Gesamthaushalt",
            None,
            None,
            "Gesamthaushalt",
            None,
            is_whole_budget=True,
        ),
        UnitRow(
            2024, "pb-11101", "Produktbudget", "11101", "1.1.1", "Verwaltung", "gesamthaushalt"
        ),
        UnitRow(
            2024, "pb-11201", "Produktbudget", "11201", "1.1.2", "Buergerbuero", "gesamthaushalt"
        ),
    )
    amounts = tuple(
        _overall_result_rows(plan_year=2024, sha=sha, cols=cols, income=200_000, expenses=200_000)
        + _partial_result_rows(
            plan_year=2024,
            unit_slug="pb-11101",
            sha=sha,
            cols=cols,
            income=100_000,
            expenses=100_000,
        )
        + _partial_result_rows(
            plan_year=2024,
            unit_slug="pb-11201",
            sha=sha,
            cols=cols,
            income=100_000,
            expenses=100_000,
        )
        + _partial_financial_rows(
            plan_year=2024, unit_slug="pb-11101", sha=sha, cols=cols, borrowing=40_000
        )
        + [
            _amt(
                plan_year=2024,
                statement="financial",
                unit_slug="pb-11101",
                pos=20,
                row_no=PARTIAL_FINANCIAL_FORM.borrowing,
                item_no="6921000",
                label="Kreditaufnahme Konto",
                col_no=1,
                kind="plan",
                fy=2024,
                amount_eur=40_000,
                sha=sha,
                page=21,
            )
        ]
        + _partial_financial_rows(
            plan_year=2024, unit_slug="pb-11201", sha=sha, cols=cols, borrowing=40_000
        )
        + [
            _amt(
                plan_year=2024,
                statement="financial",
                unit_slug="pb-11201",
                pos=20,
                row_no=PARTIAL_FINANCIAL_FORM.borrowing,
                item_no="6921000",
                label="Kreditaufnahme Konto",
                col_no=1,
                kind="plan",
                fy=2024,
                amount_eur=40_000,
                sha=sha,
                page=31,
            )
        ]
    )
    rel = _with_all_checks(
        PublishedRelease(
            release=release,
            documents=(doc,),
            units=units,
            amounts=amounts,
            profile=SCHLESWIG_HOLSTEIN,
        )
    )
    validator = load_contract_validator(haushalt_openapi_spec)
    caveats = get_caveats(rel, ARS, require_stored_checks=True)
    validator.validate("getCaveats", f"/v1/budget/{ARS}/caveats", caveats)

    p2024 = caveats["plans"][0]
    # Case A: pb-11101 must report printed_eur=30,000, shown_eur=40,000, diff_eur=10,000 (NOT 20,000!).
    u_a = next(u for u in p2024["units"] if u["slug"] == "pb-11101")
    borr_a = next(m for m in u_a["columns"][0]["measures"] if m["measure"] == "borrowing")
    assert borr_a["printed_eur"] == 30_000
    assert borr_a["sum_of_printed_parts_eur"] is None
    assert borr_a["shown_eur"] == 40_000
    assert borr_a["diff_eur"] == 10_000

    # Case B: pb-11201's borrowing total was printed right at 40,000 — must emit NO borrowing measure!
    u_b = next(u for u in p2024["units"] if u["slug"] == "pb-11201")
    borr_b = [m for col in u_b["columns"] for m in col["measures"] if m["measure"] == "borrowing"]
    assert borr_b == [], f"Account-line amend must not invent a borrowing total misprint: {borr_b}"

    # Area 1 sum: 80,000 shown, 70,000 sum of printed parts (30k + 40k), diff +10,000.
    area1 = next(n for n in p2024["lenses"]["task"] if n["id"] == "area-1")
    area_borr = next(m for m in area1["columns"][0]["measures"] if m["measure"] == "borrowing")
    assert area_borr["printed_eur"] is None
    assert area_borr["sum_of_printed_parts_eur"] == 70_000
    assert area_borr["shown_eur"] == 80_000
    assert area_borr["diff_eur"] == 10_000


def test_review1_m2_series_comparisons_and_caveats_agree_on_scoped_units(
    haushalt_openapi_spec: Path,
) -> None:
    """Review 1 M2: getCaveats, getSeries, and getComparisons use one scoping rule and agree per node/lens."""
    sha = "a4" * 32
    release = ReleaseRow(
        release_id=1,
        dataset_id="haushalt",
        label="2026-12-24.3",
        released_at=NOW,
        licence="CC-BY-4.0",
        ars=ARS,
        area_name="Musterstadt",
        note=None,
    )
    cols = [(1, "plan", 2024)]
    corrs = (
        # Leaf unit pb-11101 under parent sb-1 (no own table on sb-1).
        CorrectionRow(
            kind="amend",
            unit_slug="pb-11101",
            unit_level="Produktbudget",
            unit_key="11101",
            unit_name="Verwaltung",
            statement="result",
            part=1,
            page=20,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=1,
            item_no=None,
            label="Steuern",
            column_no=1,
            fiscal_year=2024,
            column_kind="plan",
            printed_eur=40_000,
            corrected_eur=50_000,
            note="Steuern korrigiert.",
            note_en="Taxes corrected.",
        ),
        # Non-leaf unit sb-2 (has child pb-11202 under it!) carrying a result amend.
        CorrectionRow(
            kind="amend",
            unit_slug="sb-2",
            unit_level="Sachbereich",
            unit_key="2",
            unit_name="Ordnung",
            statement="result",
            part=1,
            page=25,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=1,
            item_no=None,
            label="Steuern",
            column_no=1,
            fiscal_year=2024,
            column_kind="plan",
            printed_eur=45_000,
            corrected_eur=50_000,
            note="Zwischensumme korrigiert.",
            note_en="Subtotal corrected.",
        ),
    )
    doc = DocumentRow(
        plan_year=2024,
        kind="budget_plan",
        title="Haushaltsplan 2024",
        official_url="https://example.invalid/plan-2024.pdf",
        sha256=sha,
        pages=100,
        fetched_at=NOW,
        tables=4,
        held_back=0,
        corrections=corrs,
    )
    units = (
        UnitRow(
            2024,
            "gesamthaushalt",
            "Gesamthaushalt",
            None,
            None,
            "Gesamthaushalt",
            None,
            is_whole_budget=True,
        ),
        # Parent unit without own table
        UnitRow(2024, "sb-1", "Sachbereich", "1", None, "Hauptamt", "gesamthaushalt"),
        UnitRow(2024, "pb-11101", "Produktbudget", "11101", "1.1.1", "Verwaltung", "sb-1"),
        # Parent unit WITH own table + child leaf under it
        UnitRow(2024, "sb-2", "Sachbereich", "2", "1.1.2", "Ordnung", "gesamthaushalt"),
        UnitRow(2024, "pb-11202", "Produktbudget", "11202", "1.1.2", "Meldewesen", "sb-2"),
    )
    amounts = tuple(
        _overall_result_rows(plan_year=2024, sha=sha, cols=cols, income=100_000, expenses=100_000)
        + _partial_result_rows(
            plan_year=2024, unit_slug="pb-11101", sha=sha, cols=cols, income=50_000, expenses=50_000
        )
        + _partial_result_rows(
            plan_year=2024, unit_slug="sb-2", sha=sha, cols=cols, income=50_000, expenses=50_000
        )
        + _partial_result_rows(
            plan_year=2024, unit_slug="pb-11202", sha=sha, cols=cols, income=50_000, expenses=50_000
        )
    )
    rel = _with_all_checks(
        PublishedRelease(
            release=release,
            documents=(doc,),
            units=units,
            amounts=amounts,
            profile=SCHLESWIG_HOLSTEIN,
        )
    )
    validator = load_contract_validator(haushalt_openapi_spec)
    caveats = get_caveats(rel, ARS, require_stored_checks=True)
    series = get_series(rel, ARS)
    comparisons = get_comparisons(rel, ARS, 2024)
    validator.validate("getCaveats", f"/v1/budget/{ARS}/caveats", caveats)

    p2024 = caveats["plans"][0]
    # Department parent unit without own table (sb-1) aggregates children -> ["pb-11101"] in BOTH;
    # parent unit WITH own table (sb-2) displays its own printed figures -> [] in BOTH.
    cav_dept = {n["id"]: n for n in p2024["lenses"]["department"]}
    comp_dept = {n["id"]: n for n in comparisons["default"]["lenses"]["department"]["nodes"]}
    assert cav_dept["sb-1"]["columns"][0]["descendant_unit_slugs"] == ["pb-11101"]
    assert comp_dept["sb-1"]["current_plan_descendant_corrected_unit_slugs"] == ["pb-11101"]
    sb2_cav_slugs = (
        cav_dept["sb-2"]["columns"][0]["descendant_unit_slugs"]
        if "sb-2" in cav_dept and cav_dept["sb-2"]["columns"]
        else []
    )
    assert sb2_cav_slugs == []
    assert comp_dept["sb-2"]["current_plan_descendant_corrected_unit_slugs"] == []
    assert cav_dept["root"]["columns"][0]["descendant_unit_slugs"] == ["pb-11101"]
    assert comp_dept["root"]["current_plan_descendant_corrected_unit_slugs"] == ["pb-11101"]

    # Task lens root & area-1: getCaveats, getComparisons, and getSeries must agree 100%!
    cav_task = {n["id"]: n for n in p2024["lenses"]["task"]}
    comp_task = {n["id"]: n for n in comparisons["default"]["lenses"]["task"]["nodes"]}
    ser_task = {n["id"]: n for n in series["nodes"]}
    for nid in ("root", "area-1"):
        cav_slugs = cav_task[nid]["columns"][0]["descendant_unit_slugs"]
        comp_slugs = comp_task[nid]["current_plan_descendant_corrected_unit_slugs"]
        ser_slugs = ser_task[nid]["years"][0]["planned"]["descendant_corrected_unit_slugs"]
        assert comp_slugs == cav_slugs, (
            f"task {nid}: comparisons {comp_slugs} != caveats {cav_slugs}"
        )
        assert ser_slugs == cav_slugs, f"task {nid}: series {ser_slugs} != caveats {cav_slugs}"


def test_review1_m3_withheld_only_unit_absent_from_lens_named_on_ancestors(
    haushalt_openapi_spec: Path,
) -> None:
    """Review 1 M3: a unit whose sole result table is withheld is still named on ancestor totals."""
    sha = "a5" * 32
    release = ReleaseRow(
        release_id=1,
        dataset_id="haushalt",
        label="2026-12-24.3",
        released_at=NOW,
        licence="CC-BY-4.0",
        ars=ARS,
        area_name="Musterstadt",
        note=None,
    )
    cols = [(1, "plan", 2025)]
    hb = (
        HeldBackRow(
            unit_slug="pb-122",
            level="Produktgruppe",
            key="122",
            unit_name="Ordnungsangelegenheiten",
            statement="result",
            part=1,
            reason="Teilergebnisplan zurueckgehalten.",
            note_en="Partial result plan held back.",
        ),
    )
    doc = DocumentRow(
        plan_year=2025,
        kind="budget_plan",
        title="Haushaltsplan 2025",
        official_url="https://example.invalid/plan-2025.pdf",
        sha256=sha,
        pages=100,
        fetched_at=NOW,
        tables=2,
        held_back=1,
        held_back_tables=hb,
    )
    units = (
        UnitRow(
            2025,
            "gesamthaushalt",
            "Gesamthaushalt",
            None,
            None,
            "Gesamthaushalt",
            None,
            is_whole_budget=True,
        ),
        UnitRow(2025, "sb-1", "Sachbereich", "1", None, "Hauptamt", "gesamthaushalt"),
        UnitRow(2025, "pb-111", "Produktgruppe", "111", "1.1.1", "Verwaltung", "sb-1"),
        # pb-122 has NO released amounts at all (its sole result table is held back!).
        UnitRow(2025, "pb-122", "Produktgruppe", "122", "1.2.2", "Ordnungsangelegenheiten", "sb-1"),
    )
    amounts = tuple(
        _overall_result_rows(plan_year=2025, sha=sha, cols=cols, income=100_000, expenses=100_000)
        + _partial_result_rows(
            plan_year=2025, unit_slug="pb-111", sha=sha, cols=cols, income=100_000, expenses=100_000
        )
    )
    rel = _with_all_checks(
        PublishedRelease(
            release=release,
            documents=(doc,),
            units=units,
            amounts=amounts,
            profile=SCHLESWIG_HOLSTEIN,
        )
    )
    validator = load_contract_validator(haushalt_openapi_spec)
    caveats = get_caveats(rel, ARS, require_stored_checks=True)
    series = get_series(rel, ARS)
    validator.validate("getCaveats", f"/v1/budget/{ARS}/caveats", caveats)

    p2025 = caveats["plans"][0]
    task_nodes = {n["id"]: n for n in p2025["lenses"]["task"]}
    assert "area-1" in task_nodes, (
        "area-1 must carry a caveat for withheld child unit pb-122 (code 1.2.2)"
    )
    area1_hb = task_nodes["area-1"]["columns"][0]["held_back"]["result_tables"]
    assert [t["unit"]["slug"] for t in area1_hb] == ["pb-122"]

    dept_nodes = {n["id"]: n for n in p2025["lenses"]["department"]}
    assert "sb-1" in dept_nodes, "department parent sb-1 must name withheld child pb-122"
    sb1_hb = dept_nodes["sb-1"]["columns"][0]["held_back"]["result_tables"]
    assert [t["unit"]["slug"] for t in sb1_hb] == ["pb-122"]

    # Series answer must also agree on area-1!
    ser_area1 = next(n for n in series["nodes"] if n["id"] == "area-1")
    assert ser_area1["years"][0]["planned"]["held_back_count"] == 1


def test_review1_l1_stored_caveat_check_mismatch_aborts_loudly(
    sample_release: PublishedRelease,
    tmp_path: Path,
) -> None:
    """Review 1 L1: stored published.haushalt_caveat_check is verified, not silently ignored."""
    ars = sample_release.release.ars
    assert sample_release.caveat_checks, "sample_release must include stored caveat_checks"
    tampered_first = replace(
        sample_release.caveat_checks[0],
        total_corrections_count=sample_release.caveat_checks[0].total_corrections_count + 7,
    )
    tampered_rel = replace(
        sample_release,
        caveat_checks=(tampered_first, *sample_release.caveat_checks[1:]),
    )
    with pytest.raises(ProblemError) as exc_info:
        get_caveats(tampered_rel, ars, require_stored_checks=True)
    assert exc_info.value.code == "stale_caveat_checks"

    out_dir = tmp_path / "frozen"
    with pytest.raises(ProblemError) as freeze_exc:
        freeze_release(tampered_rel, out_dir)
    assert freeze_exc.value.code == "stale_caveat_checks"
    assert not out_dir.exists()


def test_review1_l3_correction_carries_figure_kind(
    haushalt_openapi_spec: Path,
) -> None:
    """Review 1 L3: Correction objects emit canonical figure_kind from doc kind and column role."""
    from haushalt.answers import list_documents

    sha_plan = "a" * 64
    sha_acc = "b" * 64
    release = ReleaseRow(
        release_id=1,
        dataset_id="haushalt",
        label="2026-12-24.1",
        released_at=NOW,
        licence="CC-BY-4.0",
        ars=ARS,
        area_name="Musterstadt",
        note=None,
    )
    plan_corrs = (
        CorrectionRow(
            kind="amend",
            unit_slug="pb-11101",
            unit_level="Produktbudget",
            unit_key="11101",
            unit_name="Steuerung",
            statement="result",
            part=1,
            page=10,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=PARTIAL_RESULT_FORM.income,
            item_no=None,
            label="Ordentliche Erträge",
            column_no=1,
            fiscal_year=2023,
            column_kind="result",
            printed_eur=90_000,
            corrected_eur=100_000,
            note="Vorläufiges Ergebnis 2023 korrigiert.",
        ),
        CorrectionRow(
            kind="amend",
            unit_slug="pb-11101",
            unit_level="Produktbudget",
            unit_key="11101",
            unit_name="Steuerung",
            statement="result",
            part=1,
            page=10,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=PARTIAL_RESULT_FORM.income,
            item_no=None,
            label="Ordentliche Erträge",
            column_no=2,
            fiscal_year=2025,
            column_kind="plan",
            printed_eur=95_000,
            corrected_eur=100_000,
            note="Plan 2025 korrigiert.",
        ),
        CorrectionRow(
            kind="amend",
            unit_slug="pb-11101",
            unit_level="Produktbudget",
            unit_key="11101",
            unit_name="Steuerung",
            statement="result",
            part=1,
            page=10,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=PARTIAL_RESULT_FORM.income,
            item_no=None,
            label="Ordentliche Erträge",
            column_no=3,
            fiscal_year=2026,
            column_kind="plan",
            printed_eur=96_000,
            corrected_eur=100_000,
            note="Finanzplanung 2026 korrigiert.",
        ),
        CorrectionRow(
            kind="amend",
            unit_slug="pb-11101",
            unit_level="Produktbudget",
            unit_key="11101",
            unit_name="Steuerung",
            statement="financial",
            part=1,
            page=11,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=45,
            item_no=None,
            label="Verpflichtungsermächtigungen",
            column_no=7,
            fiscal_year=None,
            column_kind="commitment",
            printed_eur=-1_000,
            corrected_eur=1_000,
            note="VE korrigiert.",
        ),
        CorrectionRow(
            kind="refile",
            unit_slug="pb-11101",
            unit_level="Produktbudget",
            unit_key="11101",
            unit_name="Steuerung",
            statement="result",
            part=1,
            page=12,
            printed_level="Produktbudget",
            printed_key="11100",
            printed_name="Alt",
            row_no=None,
            item_no=None,
            label=None,
            column_no=None,
            fiscal_year=None,
            column_kind=None,
            printed_eur=None,
            corrected_eur=None,
            note="Umgehängt.",
        ),
    )
    acc_corr = CorrectionRow(
        kind="amend",
        unit_slug="jahresabschluss",
        unit_level="Jahresabschluss",
        unit_key="0",
        unit_name="Jahresabschluss",
        statement="result",
        part=1,
        page=5,
        printed_level=None,
        printed_key=None,
        printed_name=None,
        row_no=OVERALL_RESULT_FORM.income,
        item_no=None,
        label="Ordentliche Erträge",
        column_no=2,
        fiscal_year=2023,
        column_kind="result",
        printed_eur=990_000,
        corrected_eur=1_000_000,
        note="Jahresabschluss 2023 korrigiert.",
        unit_is_whole_budget=True,
    )
    doc_plan = DocumentRow(
        plan_year=2025,
        kind="budget_plan",
        title="Haushaltsplan 2025",
        official_url="https://example.invalid/plan-2025.pdf",
        sha256=sha_plan,
        pages=50,
        fetched_at=NOW,
        tables=1,
        held_back=0,
        corrections=plan_corrs,
    )
    doc_acc = DocumentRow(
        plan_year=2023,
        kind="annual_accounts",
        title="Jahresabschluss 2023",
        official_url="https://example.invalid/acc-2023.pdf",
        sha256=sha_acc,
        pages=20,
        fetched_at=NOW,
        tables=1,
        held_back=0,
        corrections=(acc_corr,),
    )
    units = (
        UnitRow(2025, "pb-11101", "Produktbudget", "11101", "1.1.1", "Steuerung", None),
        UnitRow(2023, "jahresabschluss", "Jahresabschluss", "0", None, "Jahresabschluss", None),
    )
    amounts = tuple(
        _partial_result_rows(
            plan_year=2025,
            unit_slug="pb-11101",
            sha=sha_plan,
            cols=[(1, "result", 2023), (2, "plan", 2025), (3, "plan", 2026)],
            income=100_000,
            expenses=80_000,
            page=10,
        )
        + [
            _amt(
                plan_year=2023,
                statement="result",
                unit_slug="jahresabschluss",
                pos=pos,
                row_no=r_no,
                item_no=None,
                is_total=is_tot,
                label=lbl,
                col_no=2,
                fy=2023,
                kind="result",
                amount_eur=val,
                sha=sha_acc,
                page=5,
            )
            for pos, (r_no, is_tot, lbl, val) in enumerate(
                [
                    (1, False, "Steuern", 1_000_000),
                    (
                        OVERALL_RESULT_FORM.income,
                        True,
                        "Summe der ordentlichen Ertraege",
                        1_000_000,
                    ),
                    (11, False, "Personalaufwendungen", 900_000),
                    (
                        OVERALL_RESULT_FORM.expenses,
                        True,
                        "Summe der ordentlichen Aufwendungen",
                        900_000,
                    ),
                    (OVERALL_RESULT_FORM.result, True, "Jahresergebnis", 100_000),
                ],
                start=1,
            )
        ]
    )
    rel = _with_all_checks(
        PublishedRelease(
            release=release,
            documents=(doc_plan, doc_acc),
            units=units,
            amounts=amounts,
            profile=SCHLESWIG_HOLSTEIN,
        )
    )
    validator = load_contract_validator(haushalt_openapi_spec)
    docs_ans = list_documents(rel, ARS)
    caveats = get_caveats(rel, ARS, require_stored_checks=True)
    validator.validate("listDocuments", f"/v1/budget/{ARS}/documents", docs_ans)
    validator.validate("getCaveats", f"/v1/budget/{ARS}/caveats", caveats)

    plan_doc_corrs = next(d for d in docs_ans["documents"] if d["kind"] == "budget_plan")[
        "corrections"
    ]
    assert [c.get("figure_kind") for c in plan_doc_corrs] == [
        "preliminary_result",
        "planned",
        "financial_planning",
        "planned",
        None,
    ]
    acc_doc_corrs = next(d for d in docs_ans["documents"] if d["kind"] == "annual_accounts")[
        "corrections"
    ]
    assert [c.get("figure_kind") for c in acc_doc_corrs] == ["annual_accounts"]

    # Same figure_kind values inside getCaveats documents.
    cav_plan_corrs = next(d for d in caveats["documents"] if d["kind"] == "budget_plan")[
        "corrections"
    ]
    assert [c.get("figure_kind") for c in cav_plan_corrs] == [
        "preliminary_result",
        "planned",
        "financial_planning",
        "planned",
        None,
    ]


@pytest.mark.parametrize(("printed", "shown"), [(0, None), (None, 0), (None, None), (5, 5)])
def test_measure_without_a_difference_is_no_measure(printed: int | None, shown: int | None) -> None:
    """The contract calls ``diff_eur`` always non-zero: nothing to subtract is no measure."""
    from haushalt.caveats import _compute_measure_impact

    assert (
        _compute_measure_impact("income", printed_eur=printed, shown_eur=shown, group_ids=("g",))
        is None
    )


def test_m1_financial_measures_walk_off_tree_units_and_reverse_case(
    haushalt_openapi_spec: Path,
) -> None:
    """Req 8 (M1): financial measures walk the exact same leaves as `_attach_financial`."""
    from haushalt.answers import get_lens

    sha = "a" * 64
    cols = [(1, "plan", 2026)]
    units = (
        # Area 1: normal leaf + off-tree financial-only unit under the same group 1.1.1.
        UnitRow(2026, "produktbudget-11110", "Produktbudget", "11110", "1.1.1.10", "Amt 1", None),
        UnitRow(2026, "finanz-11199", "Produktbudget", "11199", "1.1.1.99", "Finanz 1", None),
        # Area 2 (reverse case 1): result leaf WITHOUT own financial plan whose child carries it.
        UnitRow(2026, "gruppe-2101", "Budgetgruppe", "2101", "2.1.1", "Schulen Gruppe", None),
        UnitRow(
            2026,
            "produkt-210101",
            "Produktbudget",
            "210101",
            "2.1.1.00",
            "Schulen Finanz",
            "gruppe-2101",
        ),
        # Area 3 (reverse case 2): result leaf WITH own financial plan, shadowed by financial child.
        UnitRow(
            2026, "produktbudget-31110", "Produktbudget", "31110", "3.1.1.10", "Soziales", None
        ),
        UnitRow(
            2026,
            "finanz-31110-sub",
            "Produktbudget",
            "31110s",
            "3.1.1.10",
            "Soziales Invest",
            "produktbudget-31110",
        ),
    )

    corrs = (
        # Off-tree financial-only unit finanz-11199: printed 170_000 -> shown 70_000 (-100_000).
        CorrectionRow(
            kind="amend",
            unit_slug="finanz-11199",
            unit_level="Produktbudget",
            unit_key="11199",
            unit_name="Finanz 1",
            statement="financial",
            part=1,
            page=12,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=PARTIAL_FINANCIAL_FORM.operating_out,
            item_no=None,
            label="Summe ordentliche Auszahlungen",
            column_no=1,
            fiscal_year=2026,
            column_kind="plan",
            printed_eur=170_000,
            corrected_eur=70_000,
            note="Druckfehler in Finanz 1.",
            note_en="Misprint in Finanz 1.",
            unit_is_whole_budget=False,
        ),
        # Financial-only child produkt-210101 under branch unit gruppe-2101: printed 90_000 -> 50_000.
        CorrectionRow(
            kind="amend",
            unit_slug="produkt-210101",
            unit_level="Produktbudget",
            unit_key="210101",
            unit_name="Schulen Finanz",
            statement="financial",
            part=1,
            page=22,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=PARTIAL_FINANCIAL_FORM.operating_out,
            item_no=None,
            label="Summe ordentliche Auszahlungen",
            column_no=1,
            fiscal_year=2026,
            column_kind="plan",
            printed_eur=90_000,
            corrected_eur=50_000,
            note="Druckfehler in Schulen Finanz.",
            note_en="Misprint in Schulen Finanz.",
            unit_is_whole_budget=False,
        ),
        # Shadowed parent produktbudget-31110 prints its own table (printed 45_000 -> 30_000)
        # while its child finanz-31110-sub is the actual financial leaf for group/area/root (60_000 -> 40_000).
        CorrectionRow(
            kind="amend",
            unit_slug="produktbudget-31110",
            unit_level="Produktbudget",
            unit_key="31110",
            unit_name="Soziales",
            statement="financial",
            part=1,
            page=31,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=PARTIAL_FINANCIAL_FORM.operating_out,
            item_no=None,
            label="Summe ordentliche Auszahlungen",
            column_no=1,
            fiscal_year=2026,
            column_kind="plan",
            printed_eur=45_000,
            corrected_eur=30_000,
            note="Druckfehler im Elternblatt.",
            note_en="Misprint in parent table.",
            unit_is_whole_budget=False,
        ),
        CorrectionRow(
            kind="amend",
            unit_slug="finanz-31110-sub",
            unit_level="Produktbudget",
            unit_key="31110s",
            unit_name="Soziales Invest",
            statement="financial",
            part=1,
            page=32,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=PARTIAL_FINANCIAL_FORM.operating_out,
            item_no=None,
            label="Summe ordentliche Auszahlungen",
            column_no=1,
            fiscal_year=2026,
            column_kind="plan",
            printed_eur=60_000,
            corrected_eur=40_000,
            note="Druckfehler im Kindblatt.",
            note_en="Misprint in child table.",
            unit_is_whole_budget=False,
        ),
    )

    doc = DocumentRow(
        plan_year=2026,
        kind="budget_plan",
        title="Haushaltsplan 2026",
        official_url="https://example.invalid/plan_2026.pdf",
        sha256=sha,
        pages=40,
        fetched_at=NOW,
        tables=9,
        held_back=0,
        corrections=corrs,
    )
    amounts = (
        *_partial_result_rows(
            plan_year=2026,
            unit_slug="produktbudget-11110",
            sha=sha,
            cols=cols,
            income=100_000,
            expenses=80_000,
        ),
        *_partial_financial_rows(
            plan_year=2026,
            unit_slug="produktbudget-11110",
            sha=sha,
            cols=cols,
            operating_out=80_000,
        ),
        *_partial_financial_rows(
            plan_year=2026, unit_slug="finanz-11199", sha=sha, cols=cols, operating_out=70_000
        ),
        *_partial_result_rows(
            plan_year=2026,
            unit_slug="gruppe-2101",
            sha=sha,
            cols=cols,
            income=60_000,
            expenses=50_000,
        ),
        *_partial_financial_rows(
            plan_year=2026, unit_slug="produkt-210101", sha=sha, cols=cols, operating_out=50_000
        ),
        *_partial_result_rows(
            plan_year=2026,
            unit_slug="produktbudget-31110",
            sha=sha,
            cols=cols,
            income=40_000,
            expenses=30_000,
        ),
        *_partial_financial_rows(
            plan_year=2026,
            unit_slug="produktbudget-31110",
            sha=sha,
            cols=cols,
            operating_out=30_000,
        ),
        *_partial_financial_rows(
            plan_year=2026,
            unit_slug="finanz-31110-sub",
            sha=sha,
            cols=cols,
            operating_out=40_000,
        ),
    )
    rel = _with_all_checks(
        PublishedRelease(
            release=ReleaseRow(1, "haushalt", "2026-12-25.1", NOW, "CC-BY-4.0", ARS, "Musterstadt"),
            documents=(doc,),
            units=units,
            amounts=amounts,
            profile=SCHLESWIG_HOLSTEIN,
        )
    )
    validator = load_contract_validator(haushalt_openapi_spec)
    caveats = get_caveats(rel, ARS, require_stored_checks=True)
    validator.validate("getCaveats", f"/v1/budget/{ARS}/caveats", caveats)

    task_lens = {n["id"]: n for n in get_lens(rel, ARS, 2026, "task")["nodes"]}
    task_cav = {n["id"]: n for n in caveats["plans"][0]["lenses"]["task"]}
    dept_cav = {n["id"]: n for n in caveats["plans"][0]["lenses"]["department"]}

    # Off-tree financial unit finanz-11199: group-1-1-1 and area-1 show 150k vs 250k printed parts.
    for nid in ("group-1-1-1", "area-1"):
        assert task_lens[nid]["financial"][0]["operating_out"] == 150_000
        col = task_cav[nid]["columns"][0]
        m = next(x for x in col["measures"] if x["measure"] == "operating_out")
        assert m["sum_of_printed_parts_eur"] == 250_000
        assert m["shown_eur"] == 150_000
        assert m["diff_eur"] == -100_000
        assert col["financial_descendant_unit_slugs"] == ["finanz-11199"]

    # Reverse case 1: branch unit gruppe-2101 (no own financial plan) matches across both lenses.
    for lens_cav in (task_cav, dept_cav):
        col = lens_cav["gruppe-2101"]["columns"][0]
        m = next(x for x in col["measures"] if x["measure"] == "operating_out")
        assert m["sum_of_printed_parts_eur"] == 90_000
        assert m["shown_eur"] == 50_000
        assert m["diff_eur"] == -40_000
        assert col["financial_descendant_unit_slugs"] == ["produkt-210101"]

    # Reverse case 2: produktbudget-31110 shows its OWN amend (-15k), while area-3/group-3-1-1
    # sum financial leaf finanz-31110-sub (-20k) and NEVER double-count produktbudget-31110!
    u3_m = next(
        x
        for x in task_cav["produktbudget-31110"]["columns"][0]["measures"]
        if x["measure"] == "operating_out"
    )
    assert (u3_m["printed_eur"], u3_m["shown_eur"], u3_m["diff_eur"]) == (45_000, 30_000, -15_000)

    for nid in ("group-3-1-1", "area-3"):
        assert task_lens[nid]["financial"][0]["operating_out"] == 40_000
        col = task_cav[nid]["columns"][0]
        m = next(x for x in col["measures"] if x["measure"] == "operating_out")
        assert m["sum_of_printed_parts_eur"] == 60_000
        assert m["shown_eur"] == 40_000
        assert m["diff_eur"] == -20_000
        assert col["financial_descendant_unit_slugs"] == ["finanz-31110-sub"]


def test_m2_root_financial_total_names_part_corrections_with_empty_measures(
    haushalt_openapi_spec: Path,
) -> None:
    """Req 9 (M2): with no overall financial table, root still names parts' financial amends with measures=[]."""
    sha = "b" * 64
    cols = [(1, "plan", 2026)]
    units = (
        UnitRow(2026, "gesamthaushalt", "Gesamthaushalt", None, None, "Gesamthaushalt", None, True),
        UnitRow(2026, "produktbudget-11110", "Produktbudget", "11110", "1.1.1.10", "Amt 1", None),
    )
    fin_corr = CorrectionRow(
        kind="amend",
        unit_slug="produktbudget-11110",
        unit_level="Produktbudget",
        unit_key="11110",
        unit_name="Amt 1",
        statement="financial",
        part=1,
        page=15,
        printed_level=None,
        printed_key=None,
        printed_name=None,
        row_no=PARTIAL_FINANCIAL_FORM.operating_out,
        item_no=None,
        label="Summe ordentliche Auszahlungen",
        column_no=1,
        fiscal_year=2026,
        column_kind="plan",
        printed_eur=90_000,
        corrected_eur=80_000,
        note="Druckfehler im Teilfinanzplan.",
        note_en="Misprint in partial financial plan.",
        unit_is_whole_budget=False,
    )
    doc = DocumentRow(
        plan_year=2026,
        kind="budget_plan",
        title="Haushaltsplan 2026",
        official_url="https://example.invalid/plan_2026.pdf",
        sha256=sha,
        pages=20,
        fetched_at=NOW,
        tables=3,
        held_back=0,
        corrections=(fin_corr,),
    )
    amounts = (
        *_overall_result_rows(plan_year=2026, sha=sha, cols=cols, income=100_000, expenses=80_000),
        *_partial_result_rows(
            plan_year=2026,
            unit_slug="produktbudget-11110",
            sha=sha,
            cols=cols,
            income=100_000,
            expenses=80_000,
        ),
        *_partial_financial_rows(
            plan_year=2026,
            unit_slug="produktbudget-11110",
            sha=sha,
            cols=cols,
            operating_out=80_000,
        ),
    )
    rel = _with_all_checks(
        PublishedRelease(
            release=ReleaseRow(1, "haushalt", "2026-12-25.1", NOW, "CC-BY-4.0", ARS, "Musterstadt"),
            documents=(doc,),
            units=units,
            amounts=amounts,
            profile=SCHLESWIG_HOLSTEIN,
        )
    )
    validator = load_contract_validator(haushalt_openapi_spec)
    caveats = get_caveats(rel, ARS, require_stored_checks=True)
    validator.validate("getCaveats", f"/v1/budget/{ARS}/caveats", caveats)

    for lens_name in ("task", "department"):
        by_id = {n["id"]: n for n in caveats["plans"][0]["lenses"][lens_name]}
        assert "root" in by_id
        root_col = by_id["root"]["columns"][0]
        assert root_col["measures"] == []
        assert root_col["direct_corrections"] == []
        assert root_col["descendant_corrections"] == []
        assert len(root_col["financial_descendant_corrections"]) == 1
        assert (
            root_col["financial_descendant_corrections"][0]["unit"]["slug"] == "produktbudget-11110"
        )
        assert root_col["financial_descendant_unit_slugs"] == ["produktbudget-11110"]
        assert len(root_col["group_ids"]) == 1


def test_l1_accounts_unit_amend_scoped_only_to_holding_nodes_and_clean_root_measure(
    haushalt_openapi_spec: Path,
) -> None:
    """Req 10 (L1): annual-accounts partial-unit amend stays off unrelated nodes and root measures."""
    plan_sha = "c" * 64
    acc_sha = "d" * 64
    plan_cols = [(1, "plan", 2025)]
    units = (
        UnitRow(2025, "sachbereich-1", "Sachbereich", "1", None, "Verwaltung", None),
        UnitRow(
            2025,
            "produktbudget-11110",
            "Produktbudget",
            "11110",
            "1.1.1.10",
            "Steuerung",
            "sachbereich-1",
        ),
        UnitRow(2025, "sachbereich-2", "Sachbereich", "2", None, "Schulen", None),
        UnitRow(
            2025,
            "produktbudget-21101",
            "Produktbudget",
            "21101",
            "2.1.1.01",
            "Grundschule",
            "sachbereich-2",
        ),
        UnitRow(
            2025, "jahresabschluss", "Jahresabschluss", None, None, "Jahresabschluss", None, True
        ),
    )
    partial_acc_corr = CorrectionRow(
        kind="amend",
        unit_slug="produktbudget-11110",
        unit_level="Produktbudget",
        unit_key="11110",
        unit_name="Steuerung",
        statement="result",
        part=1,
        page=42,
        printed_level=None,
        printed_key=None,
        printed_name=None,
        row_no=PARTIAL_RESULT_FORM.expenses,
        item_no=None,
        label="Ordentliche Aufwendungen",
        column_no=1,
        fiscal_year=2025,
        column_kind="result",
        printed_eur=95_000,
        corrected_eur=80_000,
        note="Korrektur im Teilabschluss Steuerung.",
        note_en="Correction in partial accounts Steuerung.",
        unit_is_whole_budget=False,
    )
    doc_plan = DocumentRow(
        plan_year=2025,
        kind="budget_plan",
        title="Haushaltsplan 2025",
        official_url="https://example.invalid/plan_2025.pdf",
        sha256=plan_sha,
        pages=20,
        fetched_at=NOW,
        tables=2,
        held_back=0,
    )
    doc_acc = DocumentRow(
        plan_year=2025,
        kind="annual_accounts",
        title="Jahresabschluss 2025",
        official_url="https://example.invalid/acc_2025.pdf",
        sha256=acc_sha,
        pages=50,
        fetched_at=NOW,
        tables=1,
        held_back=0,
        corrections=(partial_acc_corr,),
    )
    amounts = (
        *_partial_result_rows(
            plan_year=2025,
            unit_slug="produktbudget-11110",
            sha=plan_sha,
            cols=plan_cols,
            income=100_000,
            expenses=80_000,
        ),
        *_partial_result_rows(
            plan_year=2025,
            unit_slug="produktbudget-21101",
            sha=plan_sha,
            cols=plan_cols,
            income=50_000,
            expenses=40_000,
        ),
        *(
            _amt(
                plan_year=2025,
                statement="result",
                unit_slug="jahresabschluss",
                pos=pos,
                row_no=row_no,
                label=label,
                col_no=1,
                kind="result",
                fy=2025,
                amount_eur=val,
                sha=acc_sha,
                page=5,
                is_total=is_total,
            )
            for pos, (row_no, is_total, label, val) in enumerate(
                [
                    (1, False, "Steuern", 150_000),
                    (OVERALL_RESULT_FORM.income, True, "Ertraege", 150_000),
                    (11, False, "Personalaufwendungen", 120_000),
                    (OVERALL_RESULT_FORM.expenses, True, "Aufwendungen", 120_000),
                    (OVERALL_RESULT_FORM.result, True, "Jahresergebnis", 30_000),
                ],
                start=1,
            )
        ),
    )
    rel = _with_all_checks(
        PublishedRelease(
            release=ReleaseRow(1, "haushalt", "2026-12-25.1", NOW, "CC-BY-4.0", ARS, "Musterstadt"),
            documents=(doc_plan, doc_acc),
            units=units,
            amounts=amounts,
            profile=SCHLESWIG_HOLSTEIN,
        )
    )
    validator = load_contract_validator(haushalt_openapi_spec)
    caveats = get_caveats(rel, ARS, require_stored_checks=True)
    validator.validate("getCaveats", f"/v1/budget/{ARS}/caveats", caveats)

    acc_cav = caveats["accounts"][0]
    # Root whole-budget measures and direct_corrections stay clean.
    assert acc_cav["measures"] == []
    assert acc_cav["direct_corrections"] == []
    assert [u["unit_slug"] for u in acc_cav["unit_corrections"]] == ["produktbudget-11110"]

    task_scoped_ids = {n["id"] for n in acc_cav["lenses"]["task"]}
    assert task_scoped_ids == {"root", "area-1", "group-1-1-1", "produktbudget-11110"}
    assert "area-2" not in task_scoped_ids
    assert "produktbudget-21101" not in task_scoped_ids

    dept_scoped_ids = {n["id"] for n in acc_cav["lenses"]["department"]}
    assert dept_scoped_ids == {"root", "sachbereich-1", "produktbudget-11110"}
    assert "sachbereich-2" not in dept_scoped_ids


def test_l3_series_total_changing_corrections_scoped_to_node_in_cross_area_group(
    haushalt_openapi_spec: Path,
) -> None:
    """Req 10 (L3): a cross-area correction group lists only each area's own member in series caveats."""
    sha = "e" * 64
    cols = [(1, "plan", 2026)]
    units = (
        UnitRow(2026, "produktbudget-11110", "Produktbudget", "11110", "1.1.1.10", "Amt 1", None),
        UnitRow(
            2026, "produktbudget-21101", "Produktbudget", "21101", "2.1.1.01", "Schule 2", None
        ),
    )
    corrs = (
        CorrectionRow(
            kind="amend",
            unit_slug="produktbudget-11110",
            unit_level="Produktbudget",
            unit_key="11110",
            unit_name="Amt 1",
            statement="result",
            part=1,
            page=10,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=PARTIAL_RESULT_FORM.expenses,
            item_no=None,
            label="Ordentliche Aufwendungen",
            column_no=1,
            fiscal_year=2026,
            column_kind="plan",
            printed_eur=90_000,
            corrected_eur=80_000,
            note="Korrektur Amt 1.",
            note_en="Correction Amt 1.",
            unit_is_whole_budget=False,
            group_id="shared-cross-area",
            group_title="Gemeinsame Rundungskorrektur",
            group_title_en="Shared rounding correction",
            group_reason="Zwei Bereiche korrigiert.",
            group_reason_en="Two areas corrected.",
        ),
        CorrectionRow(
            kind="amend",
            unit_slug="produktbudget-21101",
            unit_level="Produktbudget",
            unit_key="21101",
            unit_name="Schule 2",
            statement="result",
            part=1,
            page=20,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=PARTIAL_RESULT_FORM.expenses,
            item_no=None,
            label="Ordentliche Aufwendungen",
            column_no=1,
            fiscal_year=2026,
            column_kind="plan",
            printed_eur=70_000,
            corrected_eur=50_000,
            note="Korrektur Schule 2.",
            note_en="Correction Schule 2.",
            unit_is_whole_budget=False,
            group_id="shared-cross-area",
            group_title="Gemeinsame Rundungskorrektur",
            group_title_en="Shared rounding correction",
            group_reason="Zwei Bereiche korrigiert.",
            group_reason_en="Two areas corrected.",
        ),
    )
    doc = DocumentRow(
        plan_year=2026,
        kind="budget_plan",
        title="Haushaltsplan 2026",
        official_url="https://example.invalid/plan_2026.pdf",
        sha256=sha,
        pages=30,
        fetched_at=NOW,
        tables=2,
        held_back=0,
        corrections=corrs,
    )
    amounts = (
        *_partial_result_rows(
            plan_year=2026,
            unit_slug="produktbudget-11110",
            sha=sha,
            cols=cols,
            income=100_000,
            expenses=80_000,
        ),
        *_partial_result_rows(
            plan_year=2026,
            unit_slug="produktbudget-21101",
            sha=sha,
            cols=cols,
            income=60_000,
            expenses=50_000,
        ),
    )
    rel = _with_all_checks(
        PublishedRelease(
            release=ReleaseRow(1, "haushalt", "2026-12-25.1", NOW, "CC-BY-4.0", ARS, "Musterstadt"),
            documents=(doc,),
            units=units,
            amounts=amounts,
            profile=SCHLESWIG_HOLSTEIN,
        )
    )
    validator = load_contract_validator(haushalt_openapi_spec)
    caveats = get_caveats(rel, ARS, require_stored_checks=True)
    validator.validate("getCaveats", f"/v1/budget/{ARS}/caveats", caveats)

    series_by_id = {n["id"]: n for n in caveats["series"]}
    area1_pt = series_by_id["area-1"]["years"][0]["planned"]
    area2_pt = series_by_id["area-2"]["years"][0]["planned"]
    root_pt = series_by_id["root"]["years"][0]["planned"]

    assert [c["unit"]["slug"] for c in area1_pt["total_changing_corrections"]] == [
        "produktbudget-11110"
    ]
    assert [c["unit"]["slug"] for c in area2_pt["total_changing_corrections"]] == [
        "produktbudget-21101"
    ]
    assert sorted(c["unit"]["slug"] for c in root_pt["total_changing_corrections"]) == [
        "produktbudget-11110",
        "produktbudget-21101",
    ]


def test_review1_m1_accounts_container_and_off_tree_unit_corrections_reach_holding_nodes(
    haushalt_openapi_spec: Path,
) -> None:
    """Review 1 M-1: container and off-tree annual-accounts unit corrections must not vanish."""
    plan_sha = "f" * 64
    acc_sha = "1" * 64
    plan_cols = [(1, "plan", 2025)]
    units = (
        UnitRow(2025, "sachbereich-1", "Sachbereich", "1", None, "Sachbereich 1", None),
        UnitRow(
            2025,
            "produktbudget-11110",
            "Produktbudget",
            "11110",
            "1.1.1.10",
            "Amt 1",
            "sachbereich-1",
        ),
        # Branch unit listed as leaf in task whose child carries no own result table.
        UnitRow(
            2025,
            "budgetgruppe-2101",
            "Budgetgruppe",
            "2101",
            "2.1.1",
            "Schulen Gruppe",
            None,
        ),
        UnitRow(
            2025,
            "produkt-210101",
            "Produktbudget",
            "210101",
            "2.1.1.01",
            "Schule Unterbudget",
            "budgetgruppe-2101",
        ),
        UnitRow(2025, "jahresabschluss", "Jahresabschluss", "0", None, "Jahresabschluss", None),
    )

    def _mk_acc_corr(
        *,
        slug: str,
        level: str,
        key: str,
        name: str,
        page: int,
    ) -> CorrectionRow:
        return CorrectionRow(
            kind="amend",
            unit_slug=slug,
            unit_level=level,
            unit_key=key,
            unit_name=name,
            statement="result",
            part=1,
            page=page,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=PARTIAL_RESULT_FORM.expenses,
            item_no=None,
            label="Ordentliche Aufwendungen",
            column_no=1,
            fiscal_year=2025,
            column_kind="result",
            printed_eur=85_000,
            corrected_eur=80_000,
            note=f"Jahresabschluss-Teilrechnung {slug} korrigiert.",
            note_en=f"Annual accounts partial statement {slug} corrected.",
            unit_is_whole_budget=False,
        )

    corrs = (
        # 1. Container unit (present in department lens, absent from task lens).
        _mk_acc_corr(
            slug="sachbereich-1",
            level="Sachbereich",
            key="1",
            name="Sachbereich 1",
            page=31,
        ),
        # 2. Off-tree accounts unit (absent from the plan tree of both lenses).
        _mk_acc_corr(
            slug="produktbudget-99999",
            level="Produktbudget",
            key="99999",
            name="Altprodukt",
            page=32,
        ),
        # 3. Child unit of a branch unit listed as leaf in task.
        _mk_acc_corr(
            slug="produkt-210101",
            level="Produktbudget",
            key="210101",
            name="Schule Unterbudget",
            page=33,
        ),
    )
    doc_plan = DocumentRow(
        plan_year=2025,
        kind="budget_plan",
        title="Haushaltsplan 2025",
        official_url="https://example.invalid/plan_2025.pdf",
        sha256=plan_sha,
        pages=20,
        fetched_at=NOW,
        tables=2,
        held_back=0,
    )
    doc_acc = DocumentRow(
        plan_year=2025,
        kind="annual_accounts",
        title="Jahresabschluss 2025",
        official_url="https://example.invalid/acc_2025.pdf",
        sha256=acc_sha,
        pages=50,
        fetched_at=NOW,
        tables=1,
        held_back=0,
        corrections=corrs,
    )
    amounts = (
        *_partial_result_rows(
            plan_year=2025,
            unit_slug="produktbudget-11110",
            sha=plan_sha,
            cols=plan_cols,
            income=100_000,
            expenses=80_000,
        ),
        *_partial_result_rows(
            plan_year=2025,
            unit_slug="budgetgruppe-2101",
            sha=plan_sha,
            cols=plan_cols,
            income=60_000,
            expenses=50_000,
        ),
        *(
            _amt(
                plan_year=2025,
                statement="result",
                unit_slug="jahresabschluss",
                pos=pos,
                row_no=row_no,
                label=label,
                col_no=1,
                kind="result",
                fy=2025,
                amount_eur=val,
                sha=acc_sha,
                page=5,
                is_total=is_total,
            )
            for pos, (row_no, is_total, label, val) in enumerate(
                [
                    (1, False, "Steuern", 160_000),
                    (OVERALL_RESULT_FORM.income, True, "Ertraege", 160_000),
                    (11, False, "Personalaufwendungen", 130_000),
                    (OVERALL_RESULT_FORM.expenses, True, "Aufwendungen", 130_000),
                    (OVERALL_RESULT_FORM.result, True, "Jahresergebnis", 30_000),
                ],
                start=1,
            )
        ),
    )
    rel = _with_all_checks(
        PublishedRelease(
            release=ReleaseRow(1, "haushalt", "2026-12-25.1", NOW, "CC-BY-4.0", ARS, "Musterstadt"),
            documents=(doc_plan, doc_acc),
            units=units,
            amounts=amounts,
            profile=SCHLESWIG_HOLSTEIN,
        )
    )
    validator = load_contract_validator(haushalt_openapi_spec)
    caveats = get_caveats(rel, ARS, require_stored_checks=True)
    validator.validate("getCaveats", f"/v1/budget/{ARS}/caveats", caveats)

    acc_cav = caveats["accounts"][0]
    assert acc_cav["measures"] == []
    assert acc_cav["direct_corrections"] == []

    def _nodes_holding(lens_name: str, slug: str) -> set[str]:
        return {n["id"] for n in acc_cav["lenses"][lens_name] if slug in n["unit_slugs"]}

    # 1. Container unit sachbereich-1: held by root in task (not vanished!), and root + sachbereich-1 in dept.
    assert _nodes_holding("task", "sachbereich-1") == {"root"}
    assert _nodes_holding("department", "sachbereich-1") == {"root", "sachbereich-1"}

    # 2. Off-tree unit produktbudget-99999: held by root in both lenses (not vanished!).
    assert _nodes_holding("task", "produktbudget-99999") == {"root"}
    assert _nodes_holding("department", "produktbudget-99999") == {"root"}

    # 3. Child unit produkt-210101 whose parent budgetgruppe-2101 is a task leaf:
    # held by budgetgruppe-2101, its group/area, and root in task; and budgetgruppe-2101 + root in dept.
    assert _nodes_holding("task", "produkt-210101") == {
        "root",
        "area-2",
        "group-2-1-1",
        "budgetgruppe-2101",
    }
    assert _nodes_holding("department", "produkt-210101") == {
        "root",
        "budgetgruppe-2101",
        "produkt-210101",
    }


def test_review1_l4_part2_financial_table_leaves_match_answers_and_surface_in_caveats(
    haushalt_openapi_spec: Path,
) -> None:
    """Review 1 L-4: caveats share financial-leaf resolution with answers (first part present, not part 1 only)."""
    from haushalt.answers import _get_plan_context

    sha = "2" * 64
    cols = [(1, "plan", 2026)]
    units = (
        # Unit whose only financial table is part=2 (no part=1 financial table).
        UnitRow(2026, "produktbudget-11110", "Produktbudget", "11110", "1.1.1.10", "Amt 1", None),
        # Branch unit with result table whose financial child carries part=2 only.
        UnitRow(2026, "gruppe-2101", "Budgetgruppe", "2101", "2.1.1", "Schulen", None),
        UnitRow(
            2026,
            "finanz-210101",
            "Produktbudget",
            "210101",
            "2.1.1.01",
            "Schulen Invest",
            "gruppe-2101",
        ),
    )

    corrs = (
        CorrectionRow(
            kind="amend",
            unit_slug="produktbudget-11110",
            unit_level="Produktbudget",
            unit_key="11110",
            unit_name="Amt 1",
            statement="financial",
            part=2,
            page=14,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=PARTIAL_FINANCIAL_FORM.operating_out,
            item_no=None,
            label="Summe ordentliche Auszahlungen",
            column_no=1,
            fiscal_year=2026,
            column_kind="plan",
            printed_eur=190_000,
            corrected_eur=90_000,
            note="Teilfinanzplan Teil 2 korrigiert.",
            note_en="Partial financial plan part 2 corrected.",
            unit_is_whole_budget=False,
        ),
        CorrectionRow(
            kind="amend",
            unit_slug="finanz-210101",
            unit_level="Produktbudget",
            unit_key="210101",
            unit_name="Schulen Invest",
            statement="financial",
            part=2,
            page=24,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=PARTIAL_FINANCIAL_FORM.operating_out,
            item_no=None,
            label="Summe ordentliche Auszahlungen",
            column_no=1,
            fiscal_year=2026,
            column_kind="plan",
            printed_eur=140_000,
            corrected_eur=40_000,
            note="Unterbudget Finanzplan Teil 2 korrigiert.",
            note_en="Child financial plan part 2 corrected.",
            unit_is_whole_budget=False,
        ),
    )

    doc = DocumentRow(
        plan_year=2026,
        kind="budget_plan",
        title="Haushaltsplan 2026",
        official_url="https://example.invalid/plan_2026.pdf",
        sha256=sha,
        pages=40,
        fetched_at=NOW,
        tables=4,
        held_back=0,
        corrections=corrs,
    )
    amounts = (
        *_partial_result_rows(
            plan_year=2026,
            unit_slug="produktbudget-11110",
            sha=sha,
            cols=cols,
            income=100_000,
            expenses=80_000,
        ),
        *(
            replace(r, part=2)
            for r in _partial_financial_rows(
                plan_year=2026,
                unit_slug="produktbudget-11110",
                sha=sha,
                cols=cols,
                operating_in=100_000,
                operating_out=90_000,
                page=14,
            )
        ),
        *_partial_result_rows(
            plan_year=2026,
            unit_slug="gruppe-2101",
            sha=sha,
            cols=cols,
            income=60_000,
            expenses=50_000,
        ),
        *(
            replace(r, part=2)
            for r in _partial_financial_rows(
                plan_year=2026,
                unit_slug="finanz-210101",
                sha=sha,
                cols=cols,
                operating_in=50_000,
                operating_out=40_000,
                page=24,
            )
        ),
    )
    rel = _with_all_checks(
        PublishedRelease(
            release=ReleaseRow(1, "haushalt", "2026-12-25.1", NOW, "CC-BY-4.0", ARS, "Musterstadt"),
            documents=(doc,),
            units=units,
            amounts=amounts,
            profile=SCHLESWIG_HOLSTEIN,
        )
    )
    ctx = _get_plan_context(rel, 2026)
    assert ctx.financial_leaves == frozenset({"produktbudget-11110", "finanz-210101"})

    validator = load_contract_validator(haushalt_openapi_spec)
    caveats = get_caveats(rel, ARS, require_stored_checks=True)
    validator.validate("getCaveats", f"/v1/budget/{ARS}/caveats", caveats)

    plan_cav = caveats["plans"][0]
    task_nodes = {n["id"]: n for n in plan_cav["lenses"]["task"]}
    dept_nodes = {n["id"]: n for n in plan_cav["lenses"]["department"]}

    def _op_out_diff(node: dict[str, object]) -> int | None:
        cols_list = node.get("columns")
        if not isinstance(cols_list, list):
            return None
        col = next((c for c in cols_list if c["fiscal_year"] == 2026), None)
        if col is None:
            return None
        imp = next((m for m in col["measures"] if m["measure"] == "operating_out"), None)
        return None if imp is None else int(imp["diff_eur"])

    def _fin_desc_slugs(node: dict[str, object]) -> list[str]:
        cols_list = node.get("columns")
        assert isinstance(cols_list, list)
        col = next((c for c in cols_list if c["fiscal_year"] == 2026), None)
        assert col is not None
        return list(col["financial_descendant_unit_slugs"])

    # Every node whose financial total sums these part-2 financial leaves must report their exact delta.
    assert _op_out_diff(task_nodes["produktbudget-11110"]) == -100_000
    assert _op_out_diff(task_nodes["area-1"]) == -100_000
    assert _op_out_diff(task_nodes["gruppe-2101"]) == -100_000
    assert _op_out_diff(task_nodes["area-2"]) == -100_000
    assert set(_fin_desc_slugs(task_nodes["root"])) == {"finanz-210101", "produktbudget-11110"}
    assert _op_out_diff(dept_nodes["produktbudget-11110"]) == -100_000
    assert _op_out_diff(dept_nodes["gruppe-2101"]) == -100_000
    assert _op_out_diff(dept_nodes["finanz-210101"]) == -100_000
    assert set(_fin_desc_slugs(dept_nodes["root"])) == {"finanz-210101", "produktbudget-11110"}


def test_answers_and_caveats_derive_summary_fields_from_profile_not_copies() -> None:
    """L5: answers.py and caveats.py do not duplicate summary field name lists from state_forms."""
    from haushalt import answers, caveats

    assert not hasattr(answers, "_RESULT_FIELD_NAMES")
    assert not hasattr(answers, "_FINANCIAL_FIELD_NAMES")
    assert not hasattr(caveats, "RESULT_MEASURES")
    assert not hasattr(caveats, "FINANCIAL_MEASURES")
    assert not hasattr(caveats, "ALL_MEASURES")
