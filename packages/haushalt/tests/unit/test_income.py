"""Unit tests for ``haushalt.income``, ``get_income``, and release income checks."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from haushalt.answers import (
    AmountRow,
    DocumentRow,
    DroppedItemRow,
    IncomeCheckRow,
    ProblemError,
    PublishedRelease,
    ReleaseRow,
    TaxOverviewRow,
    UnitRow,
    get_income,
)
from haushalt.freeze import load_contract_validator
from haushalt.income import available_income_years, compute_income_checks
from haushaltsrecht import SCHLESWIG_HOLSTEIN

pytestmark = pytest.mark.unit

ARS = "999990000010"
DOC_SHA = "1" * 64
ACC_SHA = "2" * 64
SUPP_SHA = "3" * 64


def _rel() -> ReleaseRow:
    return ReleaseRow(
        release_id=1,
        dataset_id="haushalt",
        label="2026-12-23.1",
        released_at=datetime(2026, 12, 23, 12, 0, tzinfo=UTC),
        licence="CC-BY-4.0",
        ars=ARS,
        area_name="Musterdorf",
        note=None,
    )


def _doc(
    plan_year: int = 2026,
    kind: str = "budget_plan",
    sha: str = DOC_SHA,
    title: str | None = None,
) -> DocumentRow:
    return DocumentRow(
        plan_year=plan_year,
        kind=kind,
        title=title or f"Haushalt {plan_year}",
        official_url=f"https://example.invalid/{plan_year}.pdf",
        sha256=sha,
        pages=40,
        fetched_at=datetime(2026, 12, 20, 10, 0, tzinfo=UTC),
        tables=4,
        held_back=0,
    )


def _amt(
    *,
    unit_slug: str,
    position: int,
    row_no: int,
    label: str,
    amount_eur: int,
    plan_year: int = 2026,
    statement: str = "result",
    item_no: str | None = None,
    breakdown: bool | None = None,
    is_total: bool = False,
    column_no: int = 6,
    kind: str = "plan",
    fiscal_year: int = 2026,
    document_sha256: str = DOC_SHA,
    page: int | None = 10,
) -> AmountRow:
    return AmountRow(
        ars=ARS,
        plan_year=plan_year,
        statement=statement,
        unit_slug=unit_slug,
        part=1,
        position=position,
        row_no=row_no,
        item_no=item_no,
        breakdown=breakdown,
        is_total=is_total,
        account_groups=(),
        label=label,
        column_no=column_no,
        kind=kind,
        fiscal_year=fiscal_year,
        amount_eur=amount_eur,
        check_status="exact",
        document_sha256=document_sha256,
        page=page,
    )


def _build_general_finance_release(
    *,
    levy_account_code: str = "5372000",
    levy_account_label: str = "Allgemeine Umlage",
    extra_levy_account: tuple[str, str, int] | None = None,
    tax_printed_row_total: int = 100_000,
    income_checks: tuple[IncomeCheckRow, ...] = (),
) -> PublishedRelease:
    units = (
        UnitRow(2026, "gesamtbudget", "Gesamtbudget", None, None, "Gesamtbudget", None, True),
        UnitRow(
            2026,
            "steuern-61100",
            "Produktbudget",
            "61100",
            "6.1.1",
            "Steuern und allgemeine Zuweisungen",
            "gesamtbudget",
            False,
        ),
        UnitRow(
            2026,
            "finanz-61200",
            "Produktbudget",
            "61200",
            "6.1.2",
            "Allgemeine Finanzwirtschaft",
            "gesamtbudget",
            False,
        ),
        UnitRow(
            2026,
            "kita-36500",
            "Produktbudget",
            "36500",
            "3.6.5",
            "Kindertagesstaetten",
            "gesamtbudget",
            False,
        ),
    )
    transfer_total = 30_000 + (extra_levy_account[2] if extra_levy_account else 0)
    sopo_label = "Erträge a. d. Aufl. v. Sonderposten EÖB Korrektur"
    truncated_label = "Zuwendungen von sonst"

    amounts: list[AmountRow] = [
        # Root (Gesamtbudget)
        _amt(
            unit_slug="gesamtbudget",
            position=1,
            row_no=1,
            label="Steuern und aehnliche Abgaben",
            amount_eur=105_000,
        ),
        _amt(
            unit_slug="gesamtbudget",
            position=2,
            row_no=2,
            label="Zuwendungen und allgemeine Umlagen",
            amount_eur=25_000,
        ),
        _amt(
            unit_slug="gesamtbudget",
            position=3,
            row_no=10,
            label="Summe der Ertraege",
            amount_eur=130_000,
            is_total=True,
        ),
        _amt(
            unit_slug="gesamtbudget",
            position=4,
            row_no=15,
            label="Transferaufwendungen",
            amount_eur=transfer_total,
        ),
        _amt(
            unit_slug="gesamtbudget",
            position=5,
            row_no=18,
            label="Summe der Aufwendungen",
            amount_eur=transfer_total,
            is_total=True,
        ),
        _amt(
            unit_slug="gesamtbudget",
            position=6,
            row_no=21,
            label="Zinsen und sonstige Finanzaufwendungen",
            amount_eur=8_000,
        ),
        _amt(
            unit_slug="gesamtbudget",
            position=7,
            row_no=26,
            label="Jahresergebnis",
            amount_eur=130_000 - transfer_total - 8_000,
            is_total=True,
        ),
        # 6.1.1 Taxes & general transfers
        _amt(
            unit_slug="steuern-61100",
            position=1,
            row_no=1,
            label="Steuern und aehnliche Abgaben",
            amount_eur=tax_printed_row_total,
            page=12,
        ),
        _amt(
            unit_slug="steuern-61100",
            position=2,
            row_no=1,
            item_no="4012000",
            breakdown=True,
            label="Grundsteuer B",
            amount_eur=60_000,
            page=12,
        ),
        _amt(
            unit_slug="steuern-61100",
            position=3,
            row_no=1,
            item_no="4013000",
            breakdown=True,
            label="Gewerbesteuer",
            amount_eur=40_000,
            page=12,
        ),
        _amt(
            unit_slug="steuern-61100",
            position=4,
            row_no=2,
            label="Zuwendungen und allgemeine Umlagen",
            amount_eur=15_000,
            page=12,
        ),
        _amt(
            unit_slug="steuern-61100",
            position=5,
            row_no=2,
            item_no="4161000",
            breakdown=True,
            label=sopo_label,
            amount_eur=10_000,
            page=12,
        ),
        _amt(
            unit_slug="steuern-61100",
            position=51,
            row_no=2,
            item_no="4146000",
            breakdown=True,
            label=truncated_label,
            amount_eur=5_000,
            page=12,
        ),
        _amt(
            unit_slug="steuern-61100",
            position=6,
            row_no=10,
            label="Summe der Ertraege",
            amount_eur=115_000,
            is_total=True,
            page=12,
        ),
        _amt(
            unit_slug="steuern-61100",
            position=7,
            row_no=15,
            label="Transferaufwendungen",
            amount_eur=transfer_total,
            page=13,
        ),
        _amt(
            unit_slug="steuern-61100",
            position=8,
            row_no=15,
            item_no=levy_account_code,
            breakdown=True,
            label=levy_account_label,
            amount_eur=30_000,
            page=13,
        ),
        _amt(
            unit_slug="steuern-61100",
            position=9,
            row_no=18,
            label="Summe der Aufwendungen",
            amount_eur=transfer_total,
            is_total=True,
            page=13,
        ),
        _amt(
            unit_slug="steuern-61100",
            position=10,
            row_no=26,
            label="Jahresergebnis",
            amount_eur=115_000 - transfer_total,
            is_total=True,
            page=13,
        ),
    ]
    if extra_levy_account is not None:
        amounts.append(
            _amt(
                unit_slug="steuern-61100",
                position=8,
                row_no=15,
                item_no=extra_levy_account[0],
                breakdown=True,
                label=extra_levy_account[1],
                amount_eur=extra_levy_account[2],
                page=13,
            )
        )
    amounts.extend(
        [
            # 6.1.2 General finance
            _amt(
                unit_slug="finanz-61200",
                position=1,
                row_no=10,
                label="Summe der Ertraege",
                amount_eur=0,
                is_total=True,
                page=15,
            ),
            _amt(
                unit_slug="finanz-61200",
                position=2,
                row_no=18,
                label="Summe der Aufwendungen",
                amount_eur=0,
                is_total=True,
                page=15,
            ),
            _amt(
                unit_slug="finanz-61200",
                position=3,
                row_no=21,
                label="Zinsen und sonstige Finanzaufwendungen",
                amount_eur=5_000,
                page=15,
            ),
            _amt(
                unit_slug="finanz-61200",
                position=4,
                row_no=21,
                item_no="5517000",
                breakdown=True,
                label="Zinsaufwendungen an Kreditinstitute",
                amount_eur=5_000,
                page=15,
            ),
            _amt(
                unit_slug="finanz-61200",
                position=5,
                row_no=26,
                label="Jahresergebnis",
                amount_eur=-5_000,
                is_total=True,
                page=15,
            ),
            # Other leaf unit (3.6.5 Kita) contributing to row 1, row 2, and interest
            _amt(
                unit_slug="kita-36500",
                position=1,
                row_no=1,
                label="Steuern und aehnliche Abgaben",
                amount_eur=5_000,
                page=20,
            ),
            _amt(
                unit_slug="kita-36500",
                position=2,
                row_no=2,
                label="Zuwendungen und allgemeine Umlagen",
                amount_eur=10_000,
                page=20,
            ),
            _amt(
                unit_slug="kita-36500",
                position=3,
                row_no=10,
                label="Summe der Ertraege",
                amount_eur=15_000,
                is_total=True,
                page=20,
            ),
            _amt(
                unit_slug="kita-36500",
                position=4,
                row_no=18,
                label="Summe der Aufwendungen",
                amount_eur=0,
                is_total=True,
                page=20,
            ),
            _amt(
                unit_slug="kita-36500",
                position=5,
                row_no=21,
                label="Zinsen und sonstige Finanzaufwendungen",
                amount_eur=3_000,
                page=20,
            ),
            _amt(
                unit_slug="kita-36500",
                position=6,
                row_no=26,
                label="Jahresergebnis",
                amount_eur=12_000,
                is_total=True,
                page=20,
            ),
        ]
    )
    return PublishedRelease(
        release=_rel(),
        documents=(_doc(2026),),
        units=units,
        amounts=tuple(amounts),
        income_checks=income_checks,
        profile=SCHLESWIG_HOLSTEIN,
    )


def test_get_income_kinds_chart_annotations_other_units_and_contract(
    haushalt_openapi_spec: Path,
) -> None:
    """Req 1: income by kind and account includes written-out labels, truncation and non-cash marks."""
    rel = _build_general_finance_release()
    assert available_income_years(rel, ARS) == (2026,)

    payload = get_income(rel, ARS, 2026)
    validator = load_contract_validator(haushalt_openapi_spec)
    validator.validate("getIncome", f"/v1/budget/{ARS}/income/2026", payload)

    assert payload["fiscal_year"] == 2026
    assert payload["planned"] is None
    view = payload["default"]
    assert view["source_basis"] == "plan"
    assert view["printed_total_eur"] == 130_000
    assert [k["slug_en"] for k in view["kinds"]] == ["taxes", "transfers"]

    taxes = view["kinds"][0]
    assert taxes["amount_eur"] == 105_000
    assert [a["item"] for a in taxes["accounts"]] == ["4012000", "4013000"]
    assert taxes["accounts"][0]["display_label"] == "Grundsteuer B"
    assert taxes["accounts"][0]["cash_effect"] is None
    assert taxes["check"]["accounts_sum_eur"] == 100_000
    assert taxes["check"]["status"] == "exact"
    assert taxes["check"]["gap_eur"] == 0
    assert taxes["other_units"] == [
        {
            "unit_slug": "kita-36500",
            "unit_code": "3.6.5",
            "unit_name": "Kindertagesstaetten",
            "amount_eur": 5_000,
        }
    ]
    assert taxes["unallocated_amount_eur"] is None

    grants = view["kinds"][1]
    assert grants["amount_eur"] == 25_000
    sopo = grants["accounts"][0]
    assert sopo["item"] == "4161000"
    assert sopo["cash_effect"] == "non_cash"
    assert sopo["cash_effect_code"] == "release_special_grants"
    assert sopo["chart_source"] is not None
    assert "Kontenrahmen SH" in sopo["chart_source"]
    assert "Eröffnungsbilanz-Korrektur" in (sopo["display_label"] or "")
    trunc = grants["accounts"][1]
    assert trunc["item"] == "4146000"
    assert trunc["label_truncated"] is True
    assert (trunc["display_label"] or "").endswith("\u2026")


def test_district_levy_identified_strictly_by_account_5372_not_label(
    haushalt_openapi_spec: Path,
) -> None:
    """Req 2: district levy matches account 5372* even without 'Kreisumlage' in the label, and rejects label-only matches."""
    # Case 1: account 5372000 with generic label "Allgemeine Umlage" -> IS district levy.
    rel_by_code = _build_general_finance_release(
        levy_account_code="5372000",
        levy_account_label="Allgemeine Umlage",
    )
    payload_code = get_income(rel_by_code, ARS, 2026)
    validator = load_contract_validator(haushalt_openapi_spec)
    validator.validate("getIncome", f"/v1/budget/{ARS}/income/2026", payload_code)

    levies = payload_code["default"]["levies"]
    assert levies is not None
    assert levies["year_taxes_eur"] == 105_000
    assert levies["district_levy"] is not None
    assert levies["district_levy"]["item"] == "5372000"
    assert levies["district_levy"]["is_district_levy"] is True
    assert levies["district_levy"]["amount_eur"] == 30_000
    assert levies["transfers"]["accounts"][0]["is_district_levy"] is True
    # Whole-budget interest includes the synthetic residual for Kita (3,000) -> total 8,000.
    interest = levies["interest"]
    assert interest["whole_budget_included"] is True
    assert interest["check"]["accounts_sum_eur"] == 5_000
    assert interest["total_eur"] == 8_000
    other_row = next(a for a in interest["accounts"] if a["is_other_units_summary"])
    assert other_row["amount_eur"] == 3_000
    assert other_row["other_unit_count"] == 1
    assert other_row["other_unit_single_name"] == "Kindertagesstaetten"

    # Case 2: account 5371000 labeled "Kreisumlage" -> NOT district levy!
    rel_by_label_only = _build_general_finance_release(
        levy_account_code="5371000",
        levy_account_label="Kreisumlage",
    )
    payload_label = get_income(rel_by_label_only, ARS, 2026)
    levies_label = payload_label["default"]["levies"]
    assert levies_label is not None
    assert levies_label["district_levy"] is None
    assert all(not a["is_district_levy"] for a in levies_label["transfers"]["accounts"])


def test_l1_mixed_26_and_27_row_units_sum_interest_and_transfers_independently(
    haushalt_openapi_spec: Path,
) -> None:
    """L1: mixed 26-row and 27-row general-finance units resolve rows per unit in both orders."""

    def _make_release(unit_order: tuple[str, str]) -> PublishedRelease:
        unit_map = {
            "a": UnitRow(
                2026,
                "finanz-a",
                "Produktbudget",
                "61201",
                "6.1.2.1",
                "Allgemeine Finanzwirtschaft A",
                "gesamtbudget",
                False,
            ),
            "b": UnitRow(
                2026,
                "finanz-b",
                "Produktbudget",
                "61202",
                "6.1.2.2",
                "Allgemeine Finanzwirtschaft B",
                "gesamtbudget",
                False,
            ),
        }
        units = (
            UnitRow(2026, "gesamtbudget", "Gesamtbudget", None, None, "Gesamtbudget", None, True),
            unit_map[unit_order[0]],
            unit_map[unit_order[1]],
        )
        # Unit A: standard 26-row partial result (row 15 = transfers, row 21 = interest paid = 1,000).
        # Unit B: extended 27-row partial result (row 18 = global expense cut -> row 21 = interest received = 77,000,
        # row 22 = interest paid = 3,000, row 27 = Jahresergebnis).
        amounts = (
            _amt(
                unit_slug="gesamtbudget",
                position=1,
                row_no=1,
                label="Steuern und aehnliche Abgaben",
                amount_eur=100_000,
            ),
            _amt(
                unit_slug="gesamtbudget",
                position=2,
                row_no=10,
                label="Summe der Ertraege",
                amount_eur=100_000,
                is_total=True,
            ),
            _amt(
                unit_slug="gesamtbudget",
                position=3,
                row_no=15,
                label="Transferaufwendungen",
                amount_eur=12_000,
            ),
            _amt(
                unit_slug="gesamtbudget",
                position=4,
                row_no=18,
                label="Summe der Aufwendungen",
                amount_eur=12_000,
                is_total=True,
            ),
            _amt(
                unit_slug="gesamtbudget",
                position=5,
                row_no=21,
                label="Zinsen und sonstige Finanzaufwendungen",
                amount_eur=4_000,
            ),
            _amt(
                unit_slug="gesamtbudget",
                position=6,
                row_no=26,
                label="Jahresergebnis",
                amount_eur=84_000,
                is_total=True,
            ),
            # Unit A (26-row form)
            _amt(
                unit_slug="finanz-a",
                position=1,
                row_no=15,
                label="Transferaufwendungen",
                amount_eur=5_000,
                page=10,
            ),
            _amt(
                unit_slug="finanz-a",
                position=2,
                row_no=15,
                item_no="5372000",
                breakdown=True,
                label="Kreisumlage Teil A",
                amount_eur=5_000,
                page=10,
            ),
            _amt(
                unit_slug="finanz-a",
                position=3,
                row_no=21,
                label="Zinsen und sonstige Finanzaufwendungen",
                amount_eur=1_000,
                page=10,
            ),
            _amt(
                unit_slug="finanz-a",
                position=4,
                row_no=21,
                item_no="5517000",
                breakdown=True,
                label="Zinsaufwendungen A",
                amount_eur=1_000,
                page=10,
            ),
            _amt(
                unit_slug="finanz-a",
                position=5,
                row_no=26,
                label="Jahresergebnis",
                amount_eur=-6_000,
                is_total=True,
                page=10,
            ),
            # Unit B (27-row form: row 18 = global cut, row 21 = interest received, row 22 = interest paid)
            _amt(
                unit_slug="finanz-b",
                position=1,
                row_no=15,
                label="Transferaufwendungen",
                amount_eur=7_000,
                page=20,
            ),
            _amt(
                unit_slug="finanz-b",
                position=2,
                row_no=15,
                item_no="5372000",
                breakdown=True,
                label="Kreisumlage Teil B",
                amount_eur=7_000,
                page=20,
            ),
            _amt(
                unit_slug="finanz-b",
                position=3,
                row_no=18,
                label="Globale Minderaufwendungen",
                amount_eur=500,
                page=20,
            ),
            _amt(
                unit_slug="finanz-b",
                position=4,
                row_no=21,
                label="Finanzertraege",
                amount_eur=77_000,
                page=20,
            ),
            _amt(
                unit_slug="finanz-b",
                position=5,
                row_no=21,
                item_no="4617000",
                breakdown=True,
                label="Zinsertraege von Kreditinstituten",
                amount_eur=77_000,
                page=20,
            ),
            _amt(
                unit_slug="finanz-b",
                position=6,
                row_no=22,
                label="Zinsen und sonstige Finanzaufwendungen",
                amount_eur=3_000,
                page=20,
            ),
            _amt(
                unit_slug="finanz-b",
                position=7,
                row_no=22,
                item_no="5517000",
                breakdown=True,
                label="Zinsaufwendungen B",
                amount_eur=3_000,
                page=20,
            ),
            _amt(
                unit_slug="finanz-b",
                position=8,
                row_no=27,
                label="Jahresergebnis",
                amount_eur=67_500,
                is_total=True,
                page=20,
            ),
        )
        return PublishedRelease(
            release=_rel(),
            documents=(_doc(2026),),
            units=units,
            amounts=amounts,
            profile=SCHLESWIG_HOLSTEIN,
        )

    validator = load_contract_validator(haushalt_openapi_spec)
    for order in (("a", "b"), ("b", "a")):
        rel = _make_release(order)
        payload = get_income(rel, ARS, 2026)
        validator.validate("getIncome", f"/v1/budget/{ARS}/income/2026", payload)
        levies = payload["default"]["levies"]
        assert levies is not None
        assert levies["interest"]["check"]["accounts_sum_eur"] == 4_000
        assert levies["interest"]["check"]["printed_row_eur"] == 4_000
        assert levies["interest"]["total_eur"] == 4_000
        assert levies["interest"]["check"]["status"] == "exact"
        assert sorted(a["amount_eur"] for a in levies["interest"]["accounts"]) == [1_000, 3_000]
        assert levies["transfers"]["check"]["accounts_sum_eur"] == 12_000
        assert levies["transfers"]["total_eur"] == 12_000
        assert levies["transfers"]["check"]["status"] == "exact"


def test_release_income_checks_exact_mismatch_and_stored_lookup(
    haushalt_openapi_spec: Path,
) -> None:
    """Req 3: compute_income_checks records exact/mismatch and get_income returns stored release checks."""
    # Mismatch: printed row total on 6.1.1 is 102,500 while accounts sum to 100,000 -> gap = 2,500.
    rel_mismatch = _build_general_finance_release(tax_printed_row_total=102_500)
    checks = compute_income_checks(rel_mismatch)
    by_key = {(c.fiscal_year, c.view_basis, c.section, c.slug_en): c for c in checks}

    tax_check = by_key[(2026, "default", "income_kind", "taxes")]
    assert tax_check.status == "mismatch"
    assert tax_check.accounts_sum_eur == 100_000
    assert tax_check.printed_row_eur == 102_500
    assert tax_check.gap_eur == 2_500

    grants_check = by_key[(2026, "default", "income_kind", "transfers")]
    assert grants_check.status == "exact"
    assert grants_check.gap_eur == 0

    levy_check = by_key[(2026, "default", "transfers", "grants-and-levies")]
    assert levy_check.status == "exact"

    # Stored check overrides on-the-fly calculation when present on PublishedRelease.
    stored_override = IncomeCheckRow(
        ars=ARS,
        fiscal_year=2026,
        view_basis="default",
        section="income_kind",
        slug_en="taxes",
        status="rounding",
        accounts_sum_eur=100_000,
        printed_row_eur=100_001,
        gap_eur=1,
        unreported_count=0,
    )
    rel_with_stored = replace(rel_mismatch, income_checks=(stored_override,))
    payload = get_income(rel_with_stored, ARS, 2026)
    validator = load_contract_validator(haushalt_openapi_spec)
    validator.validate("getIncome", f"/v1/budget/{ARS}/income/2026", payload)
    taxes = next(k for k in payload["default"]["kinds"] if k["slug_en"] == "taxes")
    assert taxes["check"] == {
        "status": "rounding",
        "accounts_sum_eur": 100_000,
        "printed_row_eur": 100_001,
        "gap_eur": 1,
        "unreported_count": 0,
    }


def test_income_tax_overview_fallback_and_dropped_items(
    haushalt_openapi_spec: Path,
) -> None:
    """Supplement-dropped accounts fall back to preliminary-report tax overview with rounding check."""
    units = (
        UnitRow(2026, "gesamtbudget", "Gesamtbudget", None, None, "Gesamtbudget", None, True),
        UnitRow(
            2026,
            "steuern-61100",
            "Produktbudget",
            "61100",
            "6.1.1",
            "Steuern und allgemeine Zuweisungen",
            "gesamtbudget",
            False,
        ),
    )
    amounts = (
        _amt(
            unit_slug="gesamtbudget",
            position=1,
            row_no=1,
            label="Steuern und aehnliche Abgaben",
            amount_eur=100_400,
        ),
        _amt(
            unit_slug="gesamtbudget",
            position=2,
            row_no=10,
            label="Summe der Ertraege",
            amount_eur=100_400,
            is_total=True,
        ),
        _amt(
            unit_slug="gesamtbudget",
            position=3,
            row_no=18,
            label="Summe der Aufwendungen",
            amount_eur=0,
            is_total=True,
        ),
        _amt(
            unit_slug="gesamtbudget",
            position=4,
            row_no=26,
            label="Jahresergebnis",
            amount_eur=100_400,
            is_total=True,
        ),
        # 6.1.1 row 1 has amount in force 100,400; its single items were dropped by supplement 1.
        _amt(
            unit_slug="steuern-61100",
            position=1,
            row_no=1,
            label="Steuern und aehnliche Abgaben",
            amount_eur=100_400,
            page=12,
        ),
    )
    dropped = (
        DroppedItemRow(
            ars=ARS,
            plan_year=2026,
            statement="result",
            unit_slug="steuern-61100",
            part=1,
            position=2,
            row_no=1,
            item_no="4012000",
            breakdown=True,
            is_total=False,
            account_groups=(),
            label="Grundsteuer B",
            column_no=6,
            kind="plan",
            fiscal_year=2026,
            amount_eur=55_000,
            check_status="exact",
            document_sha256=DOC_SHA,
            page=12,
            supplement=1,
            supplement_document_sha256=SUPP_SHA,
            supplement_page=8,
        ),
        DroppedItemRow(
            ars=ARS,
            plan_year=2026,
            statement="result",
            unit_slug="steuern-61100",
            part=1,
            position=3,
            row_no=1,
            item_no="4013000",
            breakdown=True,
            is_total=False,
            account_groups=(),
            label="Gewerbesteuer",
            column_no=6,
            kind="plan",
            fiscal_year=2026,
            amount_eur=45_000,
            check_status="exact",
            document_sha256=DOC_SHA,
            page=12,
            supplement=1,
            supplement_document_sha256=SUPP_SHA,
            supplement_page=8,
        ),
    )
    tax_overview_rows = (
        TaxOverviewRow(
            ars=ARS,
            line_code="grundsteuer_b",
            section="revenue",
            is_total=False,
            label="Grundsteuer B",
            fiscal_year=2026,
            kind="plan",
            amount_eur=60_000,
            precision_eur=1000,
            source_kind="supplementary_budget",
            source_plan_year=2026,
            source_supplement=1,
            document_sha256=SUPP_SHA,
            page=8,
            selected=True,
        ),
        TaxOverviewRow(
            ars=ARS,
            line_code="gewerbesteuer",
            section="revenue",
            is_total=False,
            label="Gewerbesteuer",
            fiscal_year=2026,
            kind="plan",
            amount_eur=40_000,
            precision_eur=1000,
            source_kind="supplementary_budget",
            source_plan_year=2026,
            source_supplement=1,
            document_sha256=SUPP_SHA,
            page=8,
            selected=True,
        ),
    )
    rel = PublishedRelease(
        release=_rel(),
        documents=(
            _doc(2026),
            replace(_doc(2026, kind="supplementary_budget", sha=SUPP_SHA), supplement=1),
        ),
        units=units,
        amounts=amounts,
        dropped_items=dropped,
        tax_overview=tax_overview_rows,
        profile=SCHLESWIG_HOLSTEIN,
    )
    checks = compute_income_checks(rel)
    rel_checked = replace(rel, income_checks=checks)
    payload = get_income(rel_checked, ARS, 2026)
    validator = load_contract_validator(haushalt_openapi_spec)
    validator.validate("getIncome", f"/v1/budget/{ARS}/income/2026", payload)

    taxes = payload["default"]["kinds"][0]
    assert taxes["tax_overview_source"] == {
        "supplement": 1,
        "source_plan_year": 2026,
        "page": 8,
        "precision_eur": 1000,
        "document_sha256": SUPP_SHA,
        "known_accounts": [
            {"item": "4012000", "amount_eur": 60_000},
            {"item": "4013000", "amount_eur": 40_000},
        ],
        "unit_slugs": ["steuern-61100"],
    }
    assert taxes["check"]["accounts_sum_eur"] == 100_000
    assert taxes["check"]["printed_row_eur"] == 100_400
    assert taxes["check"]["status"] == "rounding"
    assert taxes["check"]["gap_eur"] == 400


def test_income_annual_accounts_with_planned_view_and_unknown_year(
    haushalt_openapi_spec: Path,
) -> None:
    """Annual accounts become the default view while the budget plan remains available as ``planned``."""
    base = _build_general_finance_release()
    acc_doc = _doc(2026, kind="annual_accounts", sha=ACC_SHA, title="Jahresabschluss 2026")
    acc_unit = UnitRow(
        2026, "jahresabschluss", "Jahresabschluss", None, None, "Jahresabschluss", None, True
    )
    acc_amounts = (
        _amt(
            unit_slug="jahresabschluss",
            position=1,
            row_no=1,
            label="Steuern und aehnliche Abgaben",
            amount_eur=112_000,
            kind="result",
            document_sha256=ACC_SHA,
            page=5,
        ),
        _amt(
            unit_slug="jahresabschluss",
            position=2,
            row_no=1,
            item_no="4012000",
            breakdown=True,
            label="Grundsteuer B",
            amount_eur=70_000,
            kind="result",
            document_sha256=ACC_SHA,
            page=5,
        ),
        _amt(
            unit_slug="jahresabschluss",
            position=3,
            row_no=1,
            item_no="4013000",
            breakdown=True,
            label="Gewerbesteuer",
            amount_eur=42_000,
            kind="result",
            document_sha256=ACC_SHA,
            page=5,
        ),
        _amt(
            unit_slug="jahresabschluss",
            position=4,
            row_no=10,
            label="Summe der Ertraege",
            amount_eur=112_000,
            is_total=True,
            kind="result",
            document_sha256=ACC_SHA,
            page=5,
        ),
        _amt(
            unit_slug="jahresabschluss",
            position=5,
            row_no=18,
            label="Summe der Aufwendungen",
            amount_eur=90_000,
            is_total=True,
            kind="result",
            document_sha256=ACC_SHA,
            page=5,
        ),
        _amt(
            unit_slug="jahresabschluss",
            position=6,
            row_no=25,
            label="Jahresergebnis",
            amount_eur=22_000,
            is_total=True,
            kind="result",
            document_sha256=ACC_SHA,
            page=5,
        ),
    )
    rel = replace(
        base,
        documents=(*base.documents, acc_doc),
        units=(*base.units, acc_unit),
        amounts=(*base.amounts, *acc_amounts),
    )
    checks = compute_income_checks(rel)
    rel = replace(rel, income_checks=checks)

    payload = get_income(rel, ARS, 2026)
    validator = load_contract_validator(haushalt_openapi_spec)
    validator.validate("getIncome", f"/v1/budget/{ARS}/income/2026", payload)

    assert payload["default"]["source_basis"] == "accounts"
    assert payload["default"]["printed_total_eur"] == 112_000
    assert payload["default"]["kinds"][0]["check"]["accounts_sum_eur"] == 112_000
    assert payload["default"]["kinds"][0]["check"]["status"] == "exact"

    assert payload["planned"] is not None
    assert payload["planned"]["source_basis"] == "plan"
    assert payload["planned"]["printed_total_eur"] == 130_000

    with pytest.raises(ProblemError):
        get_income(rel, ARS, 2099)


def test_income_kind_netted_accounts_dominance_and_course_aggregation(
    haushalt_openapi_spec: Path,
) -> None:
    """M1: API computes correction-pair netting, cash-effect dominance, and per-year course sums."""
    acc_doc = _doc(2022, kind="annual_accounts", sha=ACC_SHA, title="Jahresabschluss 2022")
    acc_unit = UnitRow(
        2022, "jahresabschluss", "Jahresabschluss", None, None, "Jahresabschluss", None, True
    )
    acc_amounts = (
        # Row 7 (other-income): 1,000,000 total; EÖB pairs net to 0; net 600,000 non-cash (60 % > 50 %).
        _amt(
            plan_year=2022,
            fiscal_year=2022,
            unit_slug="jahresabschluss",
            position=1,
            row_no=7,
            label="Sonstige Ertraege",
            amount_eur=1_000_000,
            kind="result",
            document_sha256=ACC_SHA,
            page=13,
        ),
        _amt(
            plan_year=2022,
            fiscal_year=2022,
            unit_slug="jahresabschluss",
            position=2,
            row_no=7,
            item_no="4511000",
            breakdown=True,
            label="Konzessionsabgaben",
            amount_eur=250_000,
            kind="result",
            document_sha256=ACC_SHA,
            page=13,
        ),
        _amt(
            plan_year=2022,
            fiscal_year=2022,
            unit_slug="jahresabschluss",
            position=3,
            row_no=7,
            item_no="4561000",
            breakdown=True,
            label="Bussgelder",
            amount_eur=100_000,
            kind="result",
            document_sha256=ACC_SHA,
            page=13,
        ),
        _amt(
            plan_year=2022,
            fiscal_year=2022,
            unit_slug="jahresabschluss",
            position=4,
            row_no=7,
            item_no="4592000",
            breakdown=True,
            label="Sonstige privatrechtliche Ertraege",
            amount_eur=50_000,
            kind="result",
            document_sha256=ACC_SHA,
            page=13,
        ),
        _amt(
            plan_year=2022,
            fiscal_year=2022,
            unit_slug="jahresabschluss",
            position=5,
            row_no=7,
            item_no="4581000",
            breakdown=True,
            label="Ertraege aus Zuschreibungen",
            amount_eur=1_500_000,
            kind="result",
            document_sha256=ACC_SHA,
            page=13,
        ),
        _amt(
            plan_year=2022,
            fiscal_year=2022,
            unit_slug="jahresabschluss",
            position=6,
            row_no=7,
            item_no="4581001",
            breakdown=True,
            label="Ertraege aus Zuschreibungen EÖB Korrektur",
            amount_eur=-1_500_000,
            kind="result",
            document_sha256=ACC_SHA,
            page=13,
        ),
        _amt(
            plan_year=2022,
            fiscal_year=2022,
            unit_slug="jahresabschluss",
            position=7,
            row_no=7,
            item_no="4582110",
            breakdown=True,
            label="Ertraege aus der Aufloesung Pensionsrueckstellung",
            amount_eur=400_000,
            kind="result",
            document_sha256=ACC_SHA,
            page=13,
        ),
        _amt(
            plan_year=2022,
            fiscal_year=2022,
            unit_slug="jahresabschluss",
            position=8,
            row_no=7,
            item_no="4582120",
            breakdown=True,
            label="Ertraege aus der Aufloesung Beihilferueckstellung",
            amount_eur=200_000,
            kind="result",
            document_sha256=ACC_SHA,
            page=13,
        ),
        # Row 2 (transfers): 1,000,000 total with only 400,000 non-cash (40 % <= 50 % -> dominance None).
        _amt(
            plan_year=2022,
            fiscal_year=2022,
            unit_slug="jahresabschluss",
            position=9,
            row_no=2,
            label="Zuwendungen und allgemeine Umlagen",
            amount_eur=1_000_000,
            kind="result",
            document_sha256=ACC_SHA,
            page=11,
        ),
        _amt(
            plan_year=2022,
            fiscal_year=2022,
            unit_slug="jahresabschluss",
            position=10,
            row_no=2,
            item_no="4111000",
            breakdown=True,
            label="Schluesselzuweisung vom Land",
            amount_eur=600_000,
            kind="result",
            document_sha256=ACC_SHA,
            page=11,
        ),
        _amt(
            plan_year=2022,
            fiscal_year=2022,
            unit_slug="jahresabschluss",
            position=11,
            row_no=2,
            item_no="4162000",
            breakdown=True,
            label="Ertraege aus der Aufloesung von Zuweisungen",
            amount_eur=400_000,
            kind="result",
            document_sha256=ACC_SHA,
            page=11,
        ),
        _amt(
            plan_year=2022,
            fiscal_year=2022,
            unit_slug="jahresabschluss",
            position=12,
            row_no=10,
            label="Summe der Ertraege",
            amount_eur=2_000_000,
            is_total=True,
            kind="result",
            document_sha256=ACC_SHA,
            page=13,
        ),
        _amt(
            plan_year=2022,
            fiscal_year=2022,
            unit_slug="jahresabschluss",
            position=13,
            row_no=18,
            label="Summe der Aufwendungen",
            amount_eur=1_800_000,
            is_total=True,
            kind="result",
            document_sha256=ACC_SHA,
            page=13,
        ),
        _amt(
            plan_year=2022,
            fiscal_year=2022,
            unit_slug="jahresabschluss",
            position=14,
            row_no=25,
            label="Jahresergebnis",
            amount_eur=200_000,
            is_total=True,
            kind="result",
            document_sha256=ACC_SHA,
            page=13,
        ),
    )
    rel = PublishedRelease(
        release=_rel(),
        documents=(acc_doc,),
        units=(acc_unit,),
        amounts=acc_amounts,
        profile=SCHLESWIG_HOLSTEIN,
    )
    rel = replace(rel, income_checks=compute_income_checks(rel))
    payload = get_income(rel, ARS, 2022)
    load_contract_validator(haushalt_openapi_spec).validate(
        "getIncome", f"/v1/budget/{ARS}/income/2022", payload
    )

    other = next(k for k in payload["default"]["kinds"] if k["slug_en"] == "other-income")
    netted_by_item = {a["item"]: a for a in other["netted_accounts"]}
    assert "4581001" not in netted_by_item
    assert netted_by_item["4581000"]["amount_eur"] == 0
    assert netted_by_item["4581000"]["merged_items"] == ["4581000", "4581001"]
    assert other["cash_effect_dominance"] == {
        "kind": "non_cash",
        "internal_amount_eur": 0,
        "non_cash_amount_eur": 600_000,
        "total_affected_amount_eur": 600_000,
        "is_all_non_cash": False,
        "reason_codes": ["release_provisions"],
    }
    assert {a["key"] for a in other["course_accounts"]} >= {"item:4511000", "item:4581001"}

    transfers = next(k for k in payload["default"]["kinds"] if k["slug_en"] == "transfers")
    assert transfers["cash_effect_dominance"] is None


def test_income_supplement_dropped_row_fallback_and_non_district_levy(
    haushalt_openapi_spec: Path,
) -> None:
    """L4 + M1: dropped originals count/total, row fallbacks, and non-5372 row 15 are asserted on get_income."""
    units = (
        UnitRow(2026, "gesamtbudget", "Gesamtbudget", None, None, "Gesamtbudget", None, True),
        UnitRow(
            2026,
            "steuern-61100",
            "Produktbudget",
            "61100",
            "6.1.1",
            "Steuern und allgemeine Zuweisungen",
            "gesamtbudget",
            False,
        ),
    )
    amounts = (
        _amt(
            unit_slug="gesamtbudget", position=1, row_no=1, label="Steuern", amount_eur=12_500_000
        ),
        _amt(
            unit_slug="gesamtbudget",
            position=2,
            row_no=2,
            label="Zuwendungen und allgemeine Umlagen",
            amount_eur=5_000_000,
        ),
        _amt(
            unit_slug="gesamtbudget",
            position=3,
            row_no=10,
            label="Summe der Ertraege",
            amount_eur=17_500_000,
            is_total=True,
        ),
        _amt(
            unit_slug="gesamtbudget",
            position=4,
            row_no=15,
            label="Transferaufwendungen",
            amount_eur=2_850_000,
        ),
        _amt(
            unit_slug="gesamtbudget",
            position=5,
            row_no=18,
            label="Summe der Aufwendungen",
            amount_eur=2_850_000,
            is_total=True,
        ),
        _amt(
            unit_slug="gesamtbudget",
            position=6,
            row_no=26,
            label="Jahresergebnis",
            amount_eur=14_650_000,
            is_total=True,
        ),
        # 6.1.1 keeps row totals in force; all single accounts were dropped by supplement 1.
        replace(
            _amt(
                unit_slug="steuern-61100",
                position=1,
                row_no=1,
                label="Steuern und aehnliche Abgaben",
                amount_eur=12_500_000,
                page=12,
            ),
            supplement=1,
            replaced_amount_eur=12_290_000,
            replaced_document_sha256=DOC_SHA,
            replaced_page=12,
        ),
        replace(
            _amt(
                unit_slug="steuern-61100",
                position=2,
                row_no=2,
                label="Zuwendungen und allgemeine Umlagen",
                amount_eur=5_000_000,
                page=12,
            ),
            supplement=1,
            replaced_amount_eur=4_800_000,
            replaced_document_sha256=DOC_SHA,
            replaced_page=12,
        ),
        _amt(
            unit_slug="steuern-61100",
            position=3,
            row_no=15,
            label="Transferaufwendungen",
            amount_eur=2_850_000,
            page=12,
        ),
    )
    tax_orig_items = [
        ("4011000", "Grundsteuer A", 340_000),
        ("4012000", "Grundsteuer B", 2_400_000),
        ("4013000", "Gewerbesteuer", 2_100_000),
        ("4021000", "Gemeindeanteil Einkommensteuer", 5_600_000),
        ("4022000", "Gemeindeanteil Umsatzsteuer", 900_000),
        ("4031000", "Vergnuegungssteuer", 130_000),
        ("4032000", "Hundesteuer", 180_000),
        ("4033000", "Zweitwohnungssteuer", 550_000),
        ("4034000", "Sonstige Gemeindesteuern", 90_000),
    ]
    grant_orig_items = [
        ("4111000", "Schluesselzuweisungen", 3_800_000),
        ("4131000", "Zuweisungen Land", 700_000),
        ("4141000", "Sonstige Zuwendungen", 300_000),
    ]
    dropped_rows: list[DroppedItemRow] = []
    pos = 10
    for code, lbl, amt in tax_orig_items:
        dropped_rows.append(
            DroppedItemRow(
                ars=ARS,
                plan_year=2026,
                statement="result",
                unit_slug="steuern-61100",
                part=1,
                position=pos,
                row_no=1,
                item_no=code,
                breakdown=True,
                is_total=False,
                account_groups=(),
                label=lbl,
                column_no=6,
                kind="plan",
                fiscal_year=2026,
                amount_eur=amt,
                check_status="exact",
                document_sha256=DOC_SHA,
                page=12,
                supplement=1,
                supplement_document_sha256=SUPP_SHA,
                supplement_page=8,
            )
        )
        pos += 1
    for code, lbl, amt in grant_orig_items:
        dropped_rows.append(
            DroppedItemRow(
                ars=ARS,
                plan_year=2026,
                statement="result",
                unit_slug="steuern-61100",
                part=1,
                position=pos,
                row_no=2,
                item_no=code,
                breakdown=True,
                is_total=False,
                account_groups=(),
                label=lbl,
                column_no=6,
                kind="plan",
                fiscal_year=2026,
                amount_eur=amt,
                check_status="exact",
                document_sha256=DOC_SHA,
                page=12,
                supplement=1,
                supplement_document_sha256=SUPP_SHA,
                supplement_page=8,
            )
        )
        pos += 1

    rel = PublishedRelease(
        release=_rel(),
        documents=(
            _doc(2026),
            replace(_doc(2026, kind="supplementary_budget", sha=SUPP_SHA), supplement=1),
        ),
        units=units,
        amounts=amounts,
        dropped_items=tuple(dropped_rows),
        profile=SCHLESWIG_HOLSTEIN,
    )
    rel = replace(rel, income_checks=compute_income_checks(rel))
    payload = get_income(rel, ARS, 2026)
    load_contract_validator(haushalt_openapi_spec).validate(
        "getIncome", f"/v1/budget/{ARS}/income/2026", payload
    )

    taxes = next(k for k in payload["default"]["kinds"] if k["slug_en"] == "taxes")
    assert taxes["check"]["accounts_sum_eur"] == 12_500_000
    assert taxes["check"]["unreported_count"] == 0
    assert sum(1 for a in taxes["accounts"] if a["is_row_fallback"]) == 1
    assert len(taxes["dropped_original_accounts"]) == 9
    assert taxes["dropped_original_total_eur"] == sum(amt for _, _, amt in tax_orig_items)
    assert len(taxes["dropped_course_accounts"]) == 9

    transfers = next(k for k in payload["default"]["kinds"] if k["slug_en"] == "transfers")
    assert transfers["check"]["accounts_sum_eur"] == 5_000_000
    assert sum(1 for a in transfers["accounts"] if a["is_row_fallback"]) == 1
    assert len(transfers["dropped_original_accounts"]) == 3
    assert transfers["dropped_original_total_eur"] == sum(amt for _, _, amt in grant_orig_items)

    levies = payload["default"]["levies"]
    assert levies is not None
    assert levies["transfers"]["total_eur"] == 2_850_000
    assert levies["transfers"]["from_row_line_only"] is True
    assert len(levies["transfers"]["accounts"]) == 1
    assert levies["transfers"]["accounts"][0]["label"] == "Transferaufwendungen"
    assert levies["district_levy"] is None


def test_freeze_fails_when_release_has_no_stored_income_checks() -> None:
    """L1: freezing a release with fiscal years but no stored income_checks fails loudly."""
    from haushalt.answers import compute_lens_unit_checks
    from haushalt.freeze import build_frozen_answers

    rel_unchecked = _build_general_finance_release()
    rel_unchecked = replace(
        rel_unchecked,
        lens_unit_checks=compute_lens_unit_checks(rel_unchecked),
    )
    assert rel_unchecked.income_checks == ()
    with pytest.raises(ValueError, match="haushalt release"):
        build_frozen_answers(rel_unchecked)


def test_release_snapshot_for_income_checks_matches_full_release_and_insert_constraints() -> None:
    """M2: ``_build_snapshot_for_income_checks`` matches full release checks and valid DB sections."""
    from haushalt.release import _build_snapshot_for_income_checks, _insert_income_checks

    full_rel = _build_general_finance_release()
    expected_checks = compute_income_checks(full_rel)
    assert len(expected_checks) > 0

    # Exact 24-column amounts, 11-column units, 11-column documents order from _fetch_published_export_rows.
    amounts_rows = [
        (
            a.ars,
            a.plan_year,
            a.statement,
            a.unit_slug,
            a.part,
            a.position,
            a.row_no,
            a.item_no,
            a.breakdown,
            a.is_total,
            list(a.account_groups),
            a.label,
            a.column_no,
            a.kind,
            a.fiscal_year,
            a.amount_eur,
            a.check_status,
            a.document_sha256,
            a.page,
            a.supplement,
            a.replaced_amount_eur,
            a.replaced_document_sha256,
            a.replaced_page,
            a.supplement_derived,
        )
        for a in full_rel.amounts
    ]
    units_rows = [
        (
            u.plan_year,
            u.slug,
            u.level,
            u.key,
            u.code,
            u.name,
            u.parent_slug,
            u.is_whole_budget,
            u.moved_to_year,
            u.moved_to_key,
            u.building_for_slug,
        )
        for u in full_rel.units
    ]
    documents_rows = [
        (
            d.plan_year,
            d.kind,
            d.title,
            d.official_url,
            d.sha256,
            d.pages,
            d.fetched_at,
            d.tables,
            d.held_back,
            d.supplement,
            d.source_date,
        )
        for d in full_rel.documents
    ]

    class _FakeCursor:
        def __init__(self) -> None:
            self.inserted: list[tuple[object, ...]] = []

        def execute(self, _sql: str, _params: object = None) -> _FakeCursor:
            return self

        def fetchall(self) -> list[tuple[object, ...]]:
            return []

        def executemany(self, _sql: str, rows: list[tuple[object, ...]]) -> None:
            self.inserted.extend(rows)

    cur = _FakeCursor()
    snapshot = _build_snapshot_for_income_checks(
        cur,  # type: ignore[arg-type]
        release_id=full_rel.release.release_id,
        label=full_rel.release.label,
        released_at=full_rel.release.released_at,
        licence=full_rel.release.licence,
        ars=full_rel.release.ars,
        area_name=full_rel.release.area_name,
        note=full_rel.release.note,
        amounts_rows=amounts_rows,
        units_rows=units_rows,
        documents_rows=documents_rows,
        tax_rows=(),
        tax_corrections=(),
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert snapshot is not None
    snapshot_checks = compute_income_checks(snapshot)
    assert snapshot_checks == expected_checks

    _insert_income_checks(cur, release_id=1, checks=snapshot_checks)  # type: ignore[arg-type]
    assert len(cur.inserted) == len(expected_checks)
    for row in cur.inserted:
        assert row[3] in {"default", "planned", "plan_actual", "original_plan"}
        assert row[4] in {"income_kind", "transfers", "interest"}
        assert row[6] in {"exact", "rounding", "mismatch", "unverified"}
    assert any(r[4] == "transfers" and r[5] == "grants-and-levies" for r in cur.inserted)


def test_income_plan_actual_keeps_general_finance_scope_separate_from_accounts(
    haushalt_openapi_spec: Path,
) -> None:
    """Review 2 M1: ``plan_actual`` keeps general-finance actuals separate from whole-municipality accounts."""
    base = _build_general_finance_release()
    # Add a 2024 actual column to plan 2026 (general-finance grant only: 4111000 = 3,550,000)
    # and released 2024 annual accounts carrying a whole-municipality KiTa grant (4142000 = 4,324,106)
    # outside general finance.
    plan_2024_actual = (
        _amt(
            plan_year=2026,
            fiscal_year=2024,
            kind="result",
            column_no=4,
            unit_slug="gesamtbudget",
            position=1,
            row_no=2,
            label="Zuwendungen und allgemeine Umlagen",
            amount_eur=7_874_106,
        ),
        _amt(
            plan_year=2026,
            fiscal_year=2024,
            kind="result",
            column_no=4,
            unit_slug="gesamtbudget",
            position=2,
            row_no=10,
            label="Summe der Ertraege",
            amount_eur=7_874_106,
            is_total=True,
        ),
        _amt(
            plan_year=2026,
            fiscal_year=2024,
            kind="result",
            column_no=4,
            unit_slug="gesamtbudget",
            position=3,
            row_no=18,
            label="Summe der Aufwendungen",
            amount_eur=7_000_000,
            is_total=True,
        ),
        _amt(
            plan_year=2026,
            fiscal_year=2024,
            kind="result",
            column_no=4,
            unit_slug="gesamtbudget",
            position=4,
            row_no=26,
            label="Jahresergebnis",
            amount_eur=874_106,
            is_total=True,
        ),
        _amt(
            plan_year=2026,
            fiscal_year=2024,
            kind="result",
            column_no=4,
            unit_slug="steuern-61100",
            position=70,
            row_no=2,
            label="Zuwendungen und allgemeine Umlagen",
            amount_eur=3_550_000,
            page=12,
        ),
        _amt(
            plan_year=2026,
            fiscal_year=2024,
            kind="result",
            column_no=4,
            unit_slug="steuern-61100",
            position=71,
            row_no=2,
            item_no="4111000",
            breakdown=True,
            label="Schluesselzuweisung vom Land",
            amount_eur=3_550_000,
            page=12,
        ),
    )
    acc_doc = _doc(2024, kind="annual_accounts", sha=ACC_SHA, title="Jahresabschluss 2024")
    acc_unit = UnitRow(
        2024, "jahresabschluss", "Jahresabschluss", None, None, "Jahresabschluss", None, True
    )
    acc_amounts = (
        _amt(
            plan_year=2024,
            fiscal_year=2024,
            kind="result",
            unit_slug="jahresabschluss",
            position=1,
            row_no=2,
            label="Zuwendungen und allgemeine Umlagen",
            amount_eur=7_874_106,
            document_sha256=ACC_SHA,
            page=11,
        ),
        _amt(
            plan_year=2024,
            fiscal_year=2024,
            kind="result",
            unit_slug="jahresabschluss",
            position=2,
            row_no=2,
            item_no="4111000",
            breakdown=True,
            label="Schluesselzuweisung vom Land",
            amount_eur=3_550_000,
            document_sha256=ACC_SHA,
            page=11,
        ),
        _amt(
            plan_year=2024,
            fiscal_year=2024,
            kind="result",
            unit_slug="jahresabschluss",
            position=3,
            row_no=2,
            item_no="4142000",
            breakdown=True,
            label="Zuweisung Kreis KiTa",
            amount_eur=4_324_106,
            document_sha256=ACC_SHA,
            page=11,
        ),
        _amt(
            plan_year=2024,
            fiscal_year=2024,
            kind="result",
            unit_slug="jahresabschluss",
            position=4,
            row_no=10,
            label="Summe der Ertraege",
            amount_eur=7_874_106,
            is_total=True,
            document_sha256=ACC_SHA,
            page=11,
        ),
        _amt(
            plan_year=2024,
            fiscal_year=2024,
            kind="result",
            unit_slug="jahresabschluss",
            position=5,
            row_no=18,
            label="Summe der Aufwendungen",
            amount_eur=7_000_000,
            is_total=True,
            document_sha256=ACC_SHA,
            page=11,
        ),
        _amt(
            plan_year=2024,
            fiscal_year=2024,
            kind="result",
            unit_slug="jahresabschluss",
            position=6,
            row_no=25,
            label="Jahresergebnis",
            amount_eur=874_106,
            is_total=True,
            document_sha256=ACC_SHA,
            page=11,
        ),
    )
    rel = replace(
        base,
        documents=(*base.documents, acc_doc),
        units=(*base.units, acc_unit),
        amounts=(*base.amounts, *plan_2024_actual, *acc_amounts),
    )
    rel = replace(rel, income_checks=compute_income_checks(rel))
    payload = get_income(rel, ARS, 2024)
    load_contract_validator(haushalt_openapi_spec).validate(
        "getIncome", f"/v1/budget/{ARS}/income/2024", payload
    )

    assert payload["default"]["source_basis"] == "accounts"
    def_transfers = next(k for k in payload["default"]["kinds"] if k["slug_en"] == "transfers")
    assert {a["item"] for a in def_transfers["accounts"]} == {"4111000", "4142000"}

    assert payload["plan_actual"] is not None
    assert payload["plan_actual"]["source_basis"] == "plan"
    assert payload["plan_actual"]["column_role"] == "actual"
    pa_transfers = next(k for k in payload["plan_actual"]["kinds"] if k["slug_en"] == "transfers")
    assert {a["item"] for a in pa_transfers["accounts"]} == {"4111000"}


def test_accounts_kind_carries_backend_netted_items_dominance_and_sums(
    haushalt_openapi_spec: Path,
) -> None:
    """Review 2 M2: ``get_accounts`` computes netted items, dominance, and item sums on both income and expenses."""
    from haushalt.answers import get_accounts

    acc_doc = _doc(2022, kind="annual_accounts", sha=ACC_SHA, title="Jahresabschluss 2022")
    acc_unit = UnitRow(
        2022, "jahresabschluss", "Jahresabschluss", None, None, "Jahresabschluss", None, True
    )
    acc_amounts = (
        # Income row 7 (other-income): 1,000,000 total; EÖB pair nets to 0; net 600,000 non-cash (60 %).
        _amt(
            plan_year=2022,
            fiscal_year=2022,
            kind="result",
            unit_slug="jahresabschluss",
            position=1,
            row_no=7,
            label="Sonstige Ertraege",
            amount_eur=1_000_000,
            document_sha256=ACC_SHA,
            page=13,
        ),
        _amt(
            plan_year=2022,
            fiscal_year=2022,
            kind="result",
            unit_slug="jahresabschluss",
            position=2,
            row_no=7,
            item_no="4511000",
            breakdown=True,
            label="Konzessionsabgaben",
            amount_eur=400_000,
            document_sha256=ACC_SHA,
            page=13,
        ),
        _amt(
            plan_year=2022,
            fiscal_year=2022,
            kind="result",
            unit_slug="jahresabschluss",
            position=3,
            row_no=7,
            item_no="4581000",
            breakdown=True,
            label="Ertraege aus Zuschreibungen",
            amount_eur=1_500_000,
            document_sha256=ACC_SHA,
            page=13,
        ),
        _amt(
            plan_year=2022,
            fiscal_year=2022,
            kind="result",
            unit_slug="jahresabschluss",
            position=4,
            row_no=7,
            item_no="4581001",
            breakdown=True,
            label="Ertraege aus Zuschreibungen EÖB Korrektur",
            amount_eur=-1_500_000,
            document_sha256=ACC_SHA,
            page=13,
        ),
        _amt(
            plan_year=2022,
            fiscal_year=2022,
            kind="result",
            unit_slug="jahresabschluss",
            position=5,
            row_no=7,
            item_no="4582110",
            breakdown=True,
            label="Ertraege aus der Aufloesung Pensionsrueckstellung",
            amount_eur=600_000,
            document_sha256=ACC_SHA,
            page=13,
        ),
        # Expense row 14 (depreciation): 800,000 all non-cash (5711000).
        _amt(
            plan_year=2022,
            fiscal_year=2022,
            kind="result",
            unit_slug="jahresabschluss",
            position=6,
            row_no=14,
            label="Bilanzielle Abschreibungen",
            amount_eur=800_000,
            document_sha256=ACC_SHA,
            page=14,
        ),
        _amt(
            plan_year=2022,
            fiscal_year=2022,
            kind="result",
            unit_slug="jahresabschluss",
            position=7,
            row_no=14,
            item_no="5711000",
            breakdown=True,
            label="Abschreibungen auf Sachanlagen",
            amount_eur=800_000,
            document_sha256=ACC_SHA,
            page=14,
        ),
        _amt(
            plan_year=2022,
            fiscal_year=2022,
            kind="result",
            unit_slug="jahresabschluss",
            position=8,
            row_no=10,
            label="Summe der Ertraege",
            amount_eur=1_000_000,
            is_total=True,
            document_sha256=ACC_SHA,
            page=14,
        ),
        _amt(
            plan_year=2022,
            fiscal_year=2022,
            kind="result",
            unit_slug="jahresabschluss",
            position=9,
            row_no=17,
            label="Summe der Aufwendungen",
            amount_eur=800_000,
            is_total=True,
            document_sha256=ACC_SHA,
            page=14,
        ),
        _amt(
            plan_year=2022,
            fiscal_year=2022,
            kind="result",
            unit_slug="jahresabschluss",
            position=10,
            row_no=24,
            label="Jahresergebnis",
            amount_eur=200_000,
            is_total=True,
            document_sha256=ACC_SHA,
            page=14,
        ),
    )
    rel = PublishedRelease(
        release=_rel(),
        documents=(acc_doc,),
        units=(acc_unit,),
        amounts=acc_amounts,
        profile=SCHLESWIG_HOLSTEIN,
    )
    payload = get_accounts(rel, ARS, 2022)
    load_contract_validator(haushalt_openapi_spec).validate(
        "getAccounts", f"/v1/budget/{ARS}/accounts/2022", payload
    )

    row7 = next(k for k in payload["result"] if k["row"] == 7)
    assert row7["items_actual_sum_eur"] == 1_000_000
    assert row7["items_updated_plan_sum_eur"] is None
    netted_by_item = {a["item"]: a for a in row7["netted_items"]}
    assert "4581001" not in netted_by_item
    assert netted_by_item["4581000"]["amount_eur"] == 0
    assert row7["cash_effect_dominance"] == {
        "kind": "non_cash",
        "internal_amount_eur": 0,
        "non_cash_amount_eur": 600_000,
        "total_affected_amount_eur": 600_000,
        "is_all_non_cash": False,
        "reason_codes": ["release_provisions"],
    }

    row14 = next(k for k in payload["result"] if k["row"] == 14)
    assert row14["items_actual_sum_eur"] == 800_000
    assert row14["cash_effect_dominance"] == {
        "kind": "non_cash",
        "internal_amount_eur": 0,
        "non_cash_amount_eur": 800_000,
        "total_affected_amount_eur": 800_000,
        "is_all_non_cash": True,
        "reason_codes": ["depreciation"],
    }


def test_format_release_summary_reports_income_check_mismatches() -> None:
    """Review 2 L3: ``format_release_summary`` reports ``income_checks`` mismatches with year, section, slug, gap."""
    from haushalt.release import ReleaseResult, format_release_summary

    res = ReleaseResult(
        released=True,
        release_id=1,
        label="2026-12-23.1",
        released_at=datetime(2026, 12, 23, 12, 0, tzinfo=UTC),
        released_by="test",
        licence="CC-BY-4.0",
        note=None,
        out_dir=None,
        plans=(),
        income_checks=(
            IncomeCheckRow(
                ars=ARS,
                fiscal_year=2024,
                view_basis="default",
                section="interest",
                slug_en="interest-paid",
                status="mismatch",
                accounts_sum_eur=265_901,
                printed_row_eur=265_900,
                gap_eur=-1,
                unreported_count=0,
            ),
            IncomeCheckRow(
                ars=ARS,
                fiscal_year=2024,
                view_basis="default",
                section="income_kind",
                slug_en="taxes",
                status="exact",
                accounts_sum_eur=100_000,
                printed_row_eur=100_000,
                gap_eur=0,
                unreported_count=0,
            ),
        ),
    )
    summary = format_release_summary(res)
    assert "income row-sum checks" in summary.lower()
    assert "2024" in summary
    assert "interest" in summary
    assert "interest-paid" in summary
    assert "-1" in summary


def test_income_original_plan_carries_pre_supplement_accounts_and_levies_under_tax_overview(
    haushalt_openapi_spec: Path,
) -> None:
    """Review 3 D1: supplemented year with tax-overview accounts exposes exact original_plan view."""
    supp_sha = "d" * 64
    supp_doc = replace(
        _doc(
            2026,
            kind="supplementary_budget",
            sha=supp_sha,
            title="1. Nachtrag 2026",
        ),
        supplement=1,
    )
    units = (
        UnitRow(2026, "gesamtbudget", "Gesamtbudget", None, None, "Gesamtbudget", None, True),
        UnitRow(
            2026,
            "steuern-61100",
            "Produktbudget",
            "61100",
            "6.1.1",
            "Steuern und allgemeine Zuweisungen",
            "gesamtbudget",
            False,
        ),
    )

    def _samt(
        *,
        unit_slug: str,
        position: int,
        row_no: int,
        label: str,
        amount_eur: int,
        page: int,
        replaced_amount_eur: int,
        replaced_page: int,
        is_total: bool = False,
    ) -> AmountRow:
        return replace(
            _amt(
                unit_slug=unit_slug,
                position=position,
                row_no=row_no,
                label=label,
                amount_eur=amount_eur,
                is_total=is_total,
                document_sha256=supp_sha,
                page=page,
            ),
            supplement=1,
            replaced_amount_eur=replaced_amount_eur,
            replaced_document_sha256=DOC_SHA,
            replaced_page=replaced_page,
        )

    # In-force plan 2026 after Supplement 1 dropped single accounts on rows 1, 2, 15.
    amounts = (
        _samt(
            unit_slug="gesamtbudget",
            position=1,
            row_no=1,
            label="Steuern und aehnliche Abgaben",
            amount_eur=1_000_000,
            page=5,
            replaced_amount_eur=950_000,
            replaced_page=5,
        ),
        _samt(
            unit_slug="gesamtbudget",
            position=2,
            row_no=2,
            label="Zuwendungen und allgemeine Umlagen",
            amount_eur=500_000,
            page=5,
            replaced_amount_eur=480_000,
            replaced_page=5,
        ),
        _samt(
            unit_slug="gesamtbudget",
            position=3,
            row_no=10,
            label="Summe der Ertraege",
            amount_eur=1_500_000,
            page=5,
            replaced_amount_eur=1_430_000,
            replaced_page=5,
            is_total=True,
        ),
        _samt(
            unit_slug="gesamtbudget",
            position=4,
            row_no=15,
            label="Transferaufwendungen",
            amount_eur=300_000,
            page=5,
            replaced_amount_eur=280_000,
            replaced_page=5,
        ),
        _samt(
            unit_slug="gesamtbudget",
            position=5,
            row_no=18,
            label="Summe der Aufwendungen",
            amount_eur=300_000,
            page=5,
            replaced_amount_eur=280_000,
            replaced_page=5,
            is_total=True,
        ),
        _samt(
            unit_slug="gesamtbudget",
            position=6,
            row_no=26,
            label="Jahresergebnis",
            amount_eur=1_200_000,
            page=5,
            replaced_amount_eur=1_150_000,
            replaced_page=5,
            is_total=True,
        ),
        _samt(
            unit_slug="steuern-61100",
            position=1,
            row_no=1,
            label="Steuern und aehnliche Abgaben",
            amount_eur=1_000_000,
            page=20,
            replaced_amount_eur=950_000,
            replaced_page=10,
        ),
        _samt(
            unit_slug="steuern-61100",
            position=2,
            row_no=2,
            label="Zuwendungen und allgemeine Umlagen",
            amount_eur=500_000,
            page=20,
            replaced_amount_eur=480_000,
            replaced_page=10,
        ),
        _samt(
            unit_slug="steuern-61100",
            position=3,
            row_no=10,
            label="Summe der Ertraege",
            amount_eur=1_500_000,
            page=20,
            replaced_amount_eur=1_430_000,
            replaced_page=10,
            is_total=True,
        ),
        _samt(
            unit_slug="steuern-61100",
            position=4,
            row_no=15,
            label="Transferaufwendungen",
            amount_eur=300_000,
            page=20,
            replaced_amount_eur=280_000,
            replaced_page=10,
        ),
        _samt(
            unit_slug="steuern-61100",
            position=5,
            row_no=18,
            label="Summe der Aufwendungen",
            amount_eur=300_000,
            page=20,
            replaced_amount_eur=280_000,
            replaced_page=10,
            is_total=True,
        ),
        _samt(
            unit_slug="steuern-61100",
            position=6,
            row_no=26,
            label="Jahresergebnis",
            amount_eur=1_200_000,
            page=20,
            replaced_amount_eur=1_150_000,
            replaced_page=10,
            is_total=True,
        ),
    )
    dropped = (
        DroppedItemRow(
            ARS,
            2026,
            "result",
            "steuern-61100",
            1,
            10,
            1,
            "4012000",
            True,
            False,
            (),
            "Grundsteuer B",
            1,
            "plan",
            2026,
            950_000,
            "exact",
            DOC_SHA,
            10,
            1,
            supp_sha,
            20,
        ),
        DroppedItemRow(
            ARS,
            2026,
            "result",
            "steuern-61100",
            1,
            20,
            2,
            "4111000",
            True,
            False,
            (),
            "Schluesselzuweisung vom Land",
            1,
            "plan",
            2026,
            480_000,
            "exact",
            DOC_SHA,
            10,
            1,
            supp_sha,
            20,
        ),
        DroppedItemRow(
            ARS,
            2026,
            "result",
            "steuern-61100",
            1,
            21,
            2,
            "4142000",
            True,
            False,
            (),
            "Zuweisung Gemeinde Kreis",
            1,
            "plan",
            2026,
            0,
            "exact",
            DOC_SHA,
            10,
            1,
            supp_sha,
            20,
        ),
        DroppedItemRow(
            ARS,
            2026,
            "result",
            "steuern-61100",
            1,
            30,
            15,
            "5372000",
            True,
            False,
            (),
            "Kreisumlage",
            1,
            "plan",
            2026,
            280_000,
            "exact",
            DOC_SHA,
            10,
            1,
            supp_sha,
            20,
        ),
    )
    tax_overview_rows = (
        TaxOverviewRow(
            ars=ARS,
            line_code="grundsteuer_b",
            section="taxes",
            is_total=False,
            label="Grundsteuer B",
            fiscal_year=2026,
            kind="plan",
            amount_eur=1_000_000,
            precision_eur=1_000,
            source_kind="supplementary_budget",
            source_plan_year=2026,
            source_supplement=1,
            document_sha256=supp_sha,
            page=12,
            selected=True,
        ),
        TaxOverviewRow(
            ars=ARS,
            line_code="schluesselzuweisungen",
            section="grants",
            is_total=False,
            label="Schluesselzuweisung vom Land",
            fiscal_year=2026,
            kind="plan",
            amount_eur=490_000,
            precision_eur=1_000,
            source_kind="supplementary_budget",
            source_plan_year=2026,
            source_supplement=1,
            document_sha256=supp_sha,
            page=12,
            selected=True,
        ),
        TaxOverviewRow(
            ars=ARS,
            line_code="sonstige_finanzzuweisungen",
            section="grants",
            is_total=False,
            label="Sonstige Zuweisungen",
            fiscal_year=2026,
            kind="plan",
            amount_eur=10_000,
            precision_eur=1_000,
            source_kind="supplementary_budget",
            source_plan_year=2026,
            source_supplement=1,
            document_sha256=supp_sha,
            page=12,
            selected=True,
        ),
        TaxOverviewRow(
            ars=ARS,
            line_code="kreisumlage",
            section="levies",
            is_total=False,
            label="Kreisumlage",
            fiscal_year=2026,
            kind="plan",
            amount_eur=300_000,
            precision_eur=1_000,
            source_kind="supplementary_budget",
            source_plan_year=2026,
            source_supplement=1,
            document_sha256=supp_sha,
            page=12,
            selected=True,
        ),
    )
    rel = PublishedRelease(
        release=_rel(),
        documents=(_doc(2026), supp_doc),
        units=units,
        amounts=amounts,
        dropped_items=dropped,
        tax_overview=tax_overview_rows,
        profile=SCHLESWIG_HOLSTEIN,
    )
    checks = compute_income_checks(rel)
    rel = replace(rel, income_checks=checks)
    payload = get_income(rel, ARS, 2026, require_stored_checks=True)
    load_contract_validator(haushalt_openapi_spec).validate(
        "getIncome", f"/v1/budget/{ARS}/income/2026", payload
    )

    assert payload["default"]["kinds"][0]["breakdown_source"] == "tax_overview"
    orig = payload.get("original_plan")
    assert orig is not None, "supplemented year must expose original_plan view"
    orig_taxes = next(k for k in orig["kinds"] if k["slug_en"] == "taxes")
    assert {(a["item"], a["amount_eur"]) for a in orig_taxes["accounts"]} == {("4012000", 950_000)}
    orig_transfers = next(k for k in orig["kinds"] if k["slug_en"] == "transfers")
    assert {(a["item"], a["amount_eur"]) for a in orig_transfers["accounts"]} == {
        ("4111000", 480_000),
        ("4142000", 0),
    }
    assert orig["levies"] is not None
    assert {(a["item"], a["amount_eur"]) for a in orig["levies"]["transfers"]["accounts"]} == {
        ("5372000", 280_000)
    }
    assert any(c.view_basis == "original_plan" for c in checks)


def test_synthetic_income_system_reading_builds_and_checks_cleanly() -> None:
    """Review 3 D2: synthetic Reading builder in test_income_release.py constructs valid Item rows."""
    import importlib.util

    from malenter.statement_checks import check as check_table

    mod_path = Path(__file__).resolve().parents[1] / "system" / "test_income_release.py"
    spec = importlib.util.spec_from_file_location("_sys_income_release_mod", mod_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    reading = mod._synthetic_income_reading(2026)
    assert len(reading.tables) == 2
    for tbl in reading.tables:
        assert check_table(tbl, profile=SCHLESWIG_HOLSTEIN).status in {"exact", "rounding"}


def test_row_only_levies_check_is_unverified_with_null_accounts_sum(
    haushalt_openapi_spec: Path,
) -> None:
    """Review 3 D3/L3: row-only transfer levies report check.status='unverified' and accounts_sum_eur=None."""
    units = (
        UnitRow(2026, "gesamtbudget", "Gesamtbudget", None, None, "Gesamtbudget", None, True),
        UnitRow(
            2026,
            "steuern-61100",
            "Produktbudget",
            "61100",
            "6.1.1",
            "Steuern und allgemeine Zuweisungen",
            "gesamtbudget",
            False,
        ),
    )
    amounts = (
        _amt(unit_slug="gesamtbudget", position=1, row_no=1, label="Steuern", amount_eur=100_000),
        _amt(
            unit_slug="gesamtbudget",
            position=2,
            row_no=10,
            label="Ertraege",
            amount_eur=100_000,
            is_total=True,
        ),
        _amt(
            unit_slug="gesamtbudget",
            position=3,
            row_no=15,
            label="Transferaufwendungen",
            amount_eur=30_000,
        ),
        _amt(
            unit_slug="gesamtbudget",
            position=4,
            row_no=18,
            label="Aufwendungen",
            amount_eur=30_000,
            is_total=True,
        ),
        _amt(
            unit_slug="gesamtbudget",
            position=5,
            row_no=26,
            label="Ergebnis",
            amount_eur=70_000,
            is_total=True,
        ),
        # Unit 6.1.1 prints row 15 as a row total ONLY, with no sub-accounts.
        _amt(unit_slug="steuern-61100", position=1, row_no=1, label="Steuern", amount_eur=100_000),
        _amt(
            unit_slug="steuern-61100",
            position=2,
            row_no=10,
            label="Ertraege",
            amount_eur=100_000,
            is_total=True,
        ),
        _amt(
            unit_slug="steuern-61100",
            position=3,
            row_no=15,
            label="Transferaufwendungen",
            amount_eur=30_000,
        ),
        _amt(
            unit_slug="steuern-61100",
            position=4,
            row_no=18,
            label="Aufwendungen",
            amount_eur=30_000,
            is_total=True,
        ),
        _amt(
            unit_slug="steuern-61100",
            position=5,
            row_no=26,
            label="Ergebnis",
            amount_eur=70_000,
            is_total=True,
        ),
    )
    rel = PublishedRelease(
        release=_rel(),
        documents=(_doc(2026),),
        units=units,
        amounts=amounts,
        profile=SCHLESWIG_HOLSTEIN,
    )
    rel = replace(rel, income_checks=compute_income_checks(rel))
    payload = get_income(rel, ARS, 2026, require_stored_checks=True)
    load_contract_validator(haushalt_openapi_spec).validate(
        "getIncome", f"/v1/budget/{ARS}/income/2026", payload
    )
    transfers = payload["default"]["levies"]["transfers"]
    assert transfers["from_row_line_only"] is True
    assert transfers["total_eur"] == 30_000
    assert transfers["check"] == {
        "status": "unverified",
        "accounts_sum_eur": None,
        "printed_row_eur": 30_000,
        "gap_eur": None,
        "unreported_count": 0,
    }


def test_income_delivers_positive_kinds_sum_and_positive_netted_sum(
    haushalt_openapi_spec: Path,
) -> None:
    """Review 3 M1: API delivers positive_kinds_sum_eur on IncomeView and positive_netted_sum_eur on IncomeKind."""
    acc_doc = _doc(2023, kind="annual_accounts", sha=ACC_SHA, title="Jahresabschluss 2023")
    acc_unit = UnitRow(
        2023, "jahresabschluss", "Jahresabschluss", None, None, "Jahresabschluss", None, True
    )
    acc_amounts = (
        _amt(
            plan_year=2023,
            fiscal_year=2023,
            kind="result",
            unit_slug="jahresabschluss",
            position=1,
            row_no=1,
            label="Steuern",
            amount_eur=900,
            document_sha256=ACC_SHA,
            page=10,
        ),
        _amt(
            plan_year=2023,
            fiscal_year=2023,
            kind="result",
            unit_slug="jahresabschluss",
            position=2,
            row_no=7,
            label="Sonstige Ertraege",
            amount_eur=400,
            document_sha256=ACC_SHA,
            page=13,
        ),
        _amt(
            plan_year=2023,
            fiscal_year=2023,
            kind="result",
            unit_slug="jahresabschluss",
            position=3,
            row_no=7,
            item_no="4511000",
            breakdown=True,
            label="Konzessionsabgaben",
            amount_eur=800,
            document_sha256=ACC_SHA,
            page=13,
        ),
        _amt(
            plan_year=2023,
            fiscal_year=2023,
            kind="result",
            unit_slug="jahresabschluss",
            position=4,
            row_no=7,
            item_no="4561000",
            breakdown=True,
            label="Bussgelder",
            amount_eur=500,
            document_sha256=ACC_SHA,
            page=13,
        ),
        _amt(
            plan_year=2023,
            fiscal_year=2023,
            kind="result",
            unit_slug="jahresabschluss",
            position=5,
            row_no=7,
            item_no="4591000",
            breakdown=True,
            label="Korrektur Vorjahr",
            amount_eur=-900,
            document_sha256=ACC_SHA,
            page=13,
        ),
        _amt(
            plan_year=2023,
            fiscal_year=2023,
            kind="result",
            unit_slug="jahresabschluss",
            position=6,
            row_no=8,
            label="Aktivierte Eigenleistungen",
            amount_eur=-200,
            document_sha256=ACC_SHA,
            page=13,
        ),
        _amt(
            plan_year=2023,
            fiscal_year=2023,
            kind="result",
            unit_slug="jahresabschluss",
            position=7,
            row_no=10,
            label="Summe der Ertraege",
            amount_eur=1_100,
            is_total=True,
            document_sha256=ACC_SHA,
            page=13,
        ),
        _amt(
            plan_year=2023,
            fiscal_year=2023,
            kind="result",
            unit_slug="jahresabschluss",
            position=8,
            row_no=17,
            label="Summe der Aufwendungen",
            amount_eur=1_000,
            is_total=True,
            document_sha256=ACC_SHA,
            page=13,
        ),
        _amt(
            plan_year=2023,
            fiscal_year=2023,
            kind="result",
            unit_slug="jahresabschluss",
            position=9,
            row_no=24,
            label="Jahresergebnis",
            amount_eur=100,
            is_total=True,
            document_sha256=ACC_SHA,
            page=13,
        ),
    )
    rel = PublishedRelease(
        release=_rel(),
        documents=(acc_doc,),
        units=(acc_unit,),
        amounts=acc_amounts,
        profile=SCHLESWIG_HOLSTEIN,
    )
    rel = replace(rel, income_checks=compute_income_checks(rel))
    payload = get_income(rel, ARS, 2023, require_stored_checks=True)
    load_contract_validator(haushalt_openapi_spec).validate(
        "getIncome", f"/v1/budget/{ARS}/income/2023", payload
    )

    assert payload["default"]["positive_kinds_sum_eur"] == 1_300
    other = next(k for k in payload["default"]["kinds"] if k["slug_en"] == "other-income")
    assert other["positive_netted_sum_eur"] == 1_300


def test_plan_actual_checks_stored_in_release_and_validated_at_freeze(
    haushalt_openapi_spec: Path,
) -> None:
    """Review 3 L1: compute_income_checks stores plan_actual rows and freeze validates blocks on plan_actual."""
    import json

    from haushalt.freeze import _verify_answer_blocks

    base = _build_general_finance_release()
    plan_2024_actual = (
        _amt(
            plan_year=2026,
            fiscal_year=2024,
            kind="result",
            column_no=4,
            unit_slug="gesamtbudget",
            position=1,
            row_no=2,
            label="Zuwendungen",
            amount_eur=3_550_000,
        ),
        _amt(
            plan_year=2026,
            fiscal_year=2024,
            kind="result",
            column_no=4,
            unit_slug="gesamtbudget",
            position=2,
            row_no=10,
            label="Ertraege",
            amount_eur=3_550_000,
            is_total=True,
        ),
        _amt(
            plan_year=2026,
            fiscal_year=2024,
            kind="result",
            column_no=4,
            unit_slug="gesamtbudget",
            position=3,
            row_no=18,
            label="Aufwendungen",
            amount_eur=3_000_000,
            is_total=True,
        ),
        _amt(
            plan_year=2026,
            fiscal_year=2024,
            kind="result",
            column_no=4,
            unit_slug="gesamtbudget",
            position=4,
            row_no=26,
            label="Ergebnis",
            amount_eur=550_000,
            is_total=True,
        ),
        _amt(
            plan_year=2026,
            fiscal_year=2024,
            kind="result",
            column_no=4,
            unit_slug="steuern-61100",
            position=70,
            row_no=2,
            label="Zuwendungen",
            amount_eur=3_550_000,
            page=12,
        ),
        _amt(
            plan_year=2026,
            fiscal_year=2024,
            kind="result",
            column_no=4,
            unit_slug="steuern-61100",
            position=71,
            row_no=2,
            item_no="4111000",
            breakdown=True,
            label="Schluesselzuweisung",
            amount_eur=3_550_000,
            page=12,
        ),
    )
    acc_doc = _doc(2024, kind="annual_accounts", sha=ACC_SHA, title="Jahresabschluss 2024")
    acc_unit = UnitRow(
        2024, "jahresabschluss", "Jahresabschluss", None, None, "Jahresabschluss", None, True
    )
    acc_amounts = (
        _amt(
            plan_year=2024,
            fiscal_year=2024,
            kind="result",
            unit_slug="jahresabschluss",
            position=1,
            row_no=2,
            label="Zuwendungen",
            amount_eur=3_550_000,
            document_sha256=ACC_SHA,
            page=11,
        ),
        _amt(
            plan_year=2024,
            fiscal_year=2024,
            kind="result",
            unit_slug="jahresabschluss",
            position=2,
            row_no=10,
            label="Ertraege",
            amount_eur=3_550_000,
            is_total=True,
            document_sha256=ACC_SHA,
            page=11,
        ),
        _amt(
            plan_year=2024,
            fiscal_year=2024,
            kind="result",
            unit_slug="jahresabschluss",
            position=3,
            row_no=18,
            label="Aufwendungen",
            amount_eur=3_000_000,
            is_total=True,
            document_sha256=ACC_SHA,
            page=11,
        ),
        _amt(
            plan_year=2024,
            fiscal_year=2024,
            kind="result",
            unit_slug="jahresabschluss",
            position=4,
            row_no=25,
            label="Ergebnis",
            amount_eur=550_000,
            is_total=True,
            document_sha256=ACC_SHA,
            page=11,
        ),
    )
    rel = replace(
        base,
        documents=(*base.documents, acc_doc),
        units=(*base.units, acc_unit),
        amounts=(*base.amounts, *plan_2024_actual, *acc_amounts),
    )
    checks = compute_income_checks(rel)
    assert any(c.fiscal_year == 2024 and c.view_basis == "plan_actual" for c in checks)

    rel_without_pa = replace(
        rel, income_checks=tuple(c for c in checks if c.view_basis != "plan_actual")
    )
    with pytest.raises(ValueError, match="plan_actual"):
        get_income(rel_without_pa, ARS, 2024, require_stored_checks=True)

    rel_full = replace(rel, income_checks=checks)
    payload = get_income(rel_full, ARS, 2024, require_stored_checks=True)
    bad = json.loads(json.dumps(payload))
    bad["plan_actual"]["kinds"][0]["block"] = "bogus"
    with pytest.raises(ValueError, match="block"):
        _verify_answer_blocks(
            [("getIncome", f"/v1/budget/{ARS}/income/2024", bad)], profile=SCHLESWIG_HOLSTEIN
        )


def test_actual_column_cent_rounding_is_rounding_while_plan_column_is_mismatch(
    haushalt_openapi_spec: Path,
) -> None:
    """Review 3 L2: gap of 1 EUR across 2 accounts is 'rounding' on role='actual' and 'mismatch' on role='plan'."""
    units = (
        UnitRow(2026, "gesamtbudget", "Gesamtbudget", None, None, "Gesamtbudget", None, True),
        UnitRow(
            2026,
            "finanz-61200",
            "Produktbudget",
            "61200",
            "6.1.2",
            "Allgemeine Finanzwirtschaft",
            "gesamtbudget",
            False,
        ),
    )
    amounts = (
        # 2026 plan column (col 1): 2 interest accounts sum to 265,901 vs printed 265,900 -> mismatch
        _amt(unit_slug="gesamtbudget", position=1, row_no=1, label="Steuern", amount_eur=1_000_000),
        _amt(
            unit_slug="gesamtbudget",
            position=2,
            row_no=10,
            label="Ertraege",
            amount_eur=1_000_000,
            is_total=True,
        ),
        _amt(
            unit_slug="gesamtbudget",
            position=3,
            row_no=18,
            label="Aufwendungen",
            amount_eur=500_000,
            is_total=True,
        ),
        _amt(unit_slug="gesamtbudget", position=4, row_no=21, label="Zinsen", amount_eur=265_900),
        _amt(
            unit_slug="gesamtbudget",
            position=5,
            row_no=26,
            label="Ergebnis",
            amount_eur=234_100,
            is_total=True,
        ),
        _amt(unit_slug="finanz-61200", position=1, row_no=21, label="Zinsen", amount_eur=265_900),
        _amt(
            unit_slug="finanz-61200",
            position=2,
            row_no=21,
            item_no="5517000",
            breakdown=True,
            label="Zinsen A",
            amount_eur=200_000,
        ),
        _amt(
            unit_slug="finanz-61200",
            position=3,
            row_no=21,
            item_no="5517100",
            breakdown=True,
            label="Zinsen B",
            amount_eur=65_901,
        ),
        _amt(
            unit_slug="finanz-61200",
            position=4,
            row_no=26,
            label="Ergebnis",
            amount_eur=-265_900,
            is_total=True,
        ),
        # 2024 actual column (col 2): same 2 accounts sum to 265,901 vs printed 265,900 -> rounding
        _amt(
            fiscal_year=2024,
            kind="result",
            column_no=2,
            unit_slug="gesamtbudget",
            position=1,
            row_no=1,
            label="Steuern",
            amount_eur=1_000_000,
        ),
        _amt(
            fiscal_year=2024,
            kind="result",
            column_no=2,
            unit_slug="gesamtbudget",
            position=2,
            row_no=10,
            label="Ertraege",
            amount_eur=1_000_000,
            is_total=True,
        ),
        _amt(
            fiscal_year=2024,
            kind="result",
            column_no=2,
            unit_slug="gesamtbudget",
            position=3,
            row_no=18,
            label="Aufwendungen",
            amount_eur=500_000,
            is_total=True,
        ),
        _amt(
            fiscal_year=2024,
            kind="result",
            column_no=2,
            unit_slug="gesamtbudget",
            position=4,
            row_no=21,
            label="Zinsen",
            amount_eur=265_900,
        ),
        _amt(
            fiscal_year=2024,
            kind="result",
            column_no=2,
            unit_slug="gesamtbudget",
            position=5,
            row_no=26,
            label="Ergebnis",
            amount_eur=234_100,
            is_total=True,
        ),
        _amt(
            fiscal_year=2024,
            kind="result",
            column_no=2,
            unit_slug="finanz-61200",
            position=1,
            row_no=21,
            label="Zinsen",
            amount_eur=265_900,
        ),
        _amt(
            fiscal_year=2024,
            kind="result",
            column_no=2,
            unit_slug="finanz-61200",
            position=2,
            row_no=21,
            item_no="5517000",
            breakdown=True,
            label="Zinsen A",
            amount_eur=200_000,
        ),
        _amt(
            fiscal_year=2024,
            kind="result",
            column_no=2,
            unit_slug="finanz-61200",
            position=3,
            row_no=21,
            item_no="5517100",
            breakdown=True,
            label="Zinsen B",
            amount_eur=65_901,
        ),
        _amt(
            fiscal_year=2024,
            kind="result",
            column_no=2,
            unit_slug="finanz-61200",
            position=4,
            row_no=26,
            label="Ergebnis",
            amount_eur=-265_900,
            is_total=True,
        ),
    )
    rel = PublishedRelease(
        release=_rel(),
        documents=(_doc(2026),),
        units=units,
        amounts=amounts,
        profile=SCHLESWIG_HOLSTEIN,
    )
    rel = replace(rel, income_checks=compute_income_checks(rel))
    p2024 = get_income(rel, ARS, 2024, require_stored_checks=True)
    p2026 = get_income(rel, ARS, 2026, require_stored_checks=True)
    assert p2024["default"]["levies"]["interest"]["check"]["status"] == "rounding"
    assert p2024["default"]["levies"]["interest"]["check"]["gap_eur"] == -1
    assert p2026["default"]["levies"]["interest"]["check"]["status"] == "mismatch"
    assert p2026["default"]["levies"]["interest"]["check"]["gap_eur"] == -1


def test_plan_income_kind_positive_parts_sum_eur_includes_other_units_and_unallocated() -> None:
    """M1: positive_parts_sum_eur sums central accounts, other_units and unallocated rest."""
    units = (
        UnitRow(2026, "gesamtbudget", "Gesamtbudget", None, None, "Gesamtbudget", None, True),
        UnitRow(
            2026,
            "steuern-61100",
            "Produktbudget",
            "61100",
            "6.1.1.00",
            "Steuern und allgemeine Zuweisungen",
            "gesamtbudget",
        ),
        UnitRow(
            2026,
            "kita-36500",
            "Produktbudget",
            "36500",
            "3.6.5.00",
            "Kindertageseinrichtungen",
            "gesamtbudget",
        ),
    )
    amounts = (
        _amt(
            fiscal_year=2026,
            kind="plan",
            column_no=1,
            unit_slug="gesamtbudget",
            position=1,
            row_no=2,
            label="Zuwendungen und allgemeine Umlagen",
            amount_eur=1_000_000,
        ),
        _amt(
            fiscal_year=2026,
            kind="plan",
            column_no=1,
            unit_slug="gesamtbudget",
            position=2,
            row_no=10,
            label="Summe der Ertraege",
            amount_eur=1_000_000,
            is_total=True,
        ),
        _amt(
            fiscal_year=2026,
            kind="plan",
            column_no=1,
            unit_slug="gesamtbudget",
            position=3,
            row_no=18,
            label="Summe der Aufwendungen",
            amount_eur=900_000,
            is_total=True,
        ),
        _amt(
            fiscal_year=2026,
            kind="plan",
            column_no=1,
            unit_slug="gesamtbudget",
            position=4,
            row_no=26,
            label="Ergebnis",
            amount_eur=100_000,
            is_total=True,
        ),
        _amt(
            fiscal_year=2026,
            kind="plan",
            column_no=1,
            unit_slug="steuern-61100",
            position=1,
            row_no=2,
            label="Zuwendungen und allgemeine Umlagen",
            amount_eur=150_000,
        ),
        _amt(
            fiscal_year=2026,
            kind="plan",
            column_no=1,
            unit_slug="steuern-61100",
            position=2,
            row_no=2,
            item_no="4111000",
            breakdown=True,
            label="Schluesselzuweisung vom Land",
            amount_eur=100_000,
        ),
        _amt(
            fiscal_year=2026,
            kind="plan",
            column_no=1,
            unit_slug="steuern-61100",
            position=3,
            row_no=10,
            label="Summe der Ertraege",
            amount_eur=150_000,
            is_total=True,
        ),
        _amt(
            fiscal_year=2026,
            kind="plan",
            column_no=1,
            unit_slug="steuern-61100",
            position=4,
            row_no=26,
            label="Ergebnis",
            amount_eur=150_000,
            is_total=True,
        ),
        _amt(
            fiscal_year=2026,
            kind="plan",
            column_no=1,
            unit_slug="kita-36500",
            position=1,
            row_no=2,
            label="Zuwendungen und allgemeine Umlagen",
            amount_eur=850_000,
        ),
        _amt(
            fiscal_year=2026,
            kind="plan",
            column_no=1,
            unit_slug="kita-36500",
            position=2,
            row_no=10,
            label="Summe der Ertraege",
            amount_eur=850_000,
            is_total=True,
        ),
        _amt(
            fiscal_year=2026,
            kind="plan",
            column_no=1,
            unit_slug="kita-36500",
            position=3,
            row_no=26,
            label="Ergebnis",
            amount_eur=850_000,
            is_total=True,
        ),
    )
    rel = PublishedRelease(
        release=_rel(),
        documents=(_doc(2026),),
        units=units,
        amounts=amounts,
        profile=SCHLESWIG_HOLSTEIN,
    )
    rel = replace(rel, income_checks=compute_income_checks(rel))
    payload = get_income(rel, ARS, 2026, require_stored_checks=True)
    transfers = next(k for k in payload["default"]["kinds"] if k["slug_en"] == "transfers")
    assert transfers["positive_netted_sum_eur"] == 100_000
    assert transfers["unallocated_amount_eur"] == 50_000
    assert transfers["positive_parts_sum_eur"] == 1_000_000
