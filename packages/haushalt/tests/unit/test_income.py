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
