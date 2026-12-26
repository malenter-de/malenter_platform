"""Unit tests for statutory budget schedules mapping, reconciliation, proof checks, and API."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import yaml

from haushalt.answers import ProblemError, PublishedRelease, list_documents
from haushalt.freeze import freeze_release, load_contract_validator
from haushalt.schedules import (
    FINANZSTATISTIK_DIFFERENCE_SENTENCE,
    SCHEDULE_CHECKS_CSV_COLUMNS,
    SCHEDULES_CSV_COLUMNS,
    LoadedScheduleAmount,
    LoadedScheduleCheck,
    LoadedScheduleRow,
    LoadedScheduleTable,
    build_schedules_answer,
    map_schedules,
    reconcile_schedules,
)
from haushaltsrecht import get_state_profile
from malenter.schedule_reading import ScheduleCheck, ScheduleRow, ScheduleTable

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[4]


def _sample_population(ars: str) -> dict[str, Any]:
    return {
        "release": {
            "label": "2026-12-20.1",
            "released_at": "2026-12-20T10:00:00Z",
            "licence": "DL-DE-BY-2.0",
        },
        "source": {
            "title": "Statistikamt Nord",
            "publisher": "Statistikamt Nord",
            "address": "https://example.invalid/pop",
            "licence": "DL-DE-BY-2.0",
        },
        "area": {"ars": ars, "name": "Musterstadt"},
        "figures": [
            {
                "reference_date": "2023-12-31",
                "residents": 10000,
                "male": 4900,
                "female": 5100,
                "basis": "Zensus 2022",
                "official_url": "https://example.invalid/pop-2023.xlsx",
                "sha256": "1" * 64,
            },
            {
                "reference_date": "2024-12-31",
                "residents": 10200,
                "male": 5000,
                "female": 5200,
                "basis": "Zensus 2022",
                "official_url": "https://example.invalid/pop-2024.xlsx",
                "sha256": "2" * 64,
            },
        ],
    }


def test_csv_columns_match_table_specs() -> None:
    """schedules.csv and schedule_checks.csv column tuples match their YAML table specs."""
    amt_spec = yaml.safe_load(
        (REPO_ROOT / "spec/tables/published.haushalt_schedule_amount.yaml").read_text(
            encoding="utf-8"
        )
    )
    chk_spec = yaml.safe_load(
        (REPO_ROOT / "spec/tables/published.haushalt_schedule_check.yaml").read_text(
            encoding="utf-8"
        )
    )
    assert tuple(c["name"] for c in amt_spec["columns"]) == SCHEDULES_CSV_COLUMNS
    assert tuple(c["name"] for c in chk_spec["columns"]) == SCHEDULE_CHECKS_CSV_COLUMNS


def test_map_schedules_validates_schedule_keys_and_groups_rows() -> None:
    """map_schedules maps reader ScheduleTable into normalized internal rows and rejects unknown keys."""
    profile = get_state_profile("SH")
    tbl = ScheduleTable(
        schedule="loans_nr2",
        legal_reference=profile.schedule_form("loans_nr2").legal_reference,
        title="Loans",
        pages=(14,),
        unit_eur=1000,
        rows=(
            ScheduleRow(
                schedule="loans_nr2",
                row_key="loans_closing",
                printed_label="Ist - 2024",
                row_order=4,
                column_meaning="closing_stock",
                amount=Decimal("18159000"),
                unit="EUR",
                basis="actual",
                fiscal_year=2024,
                as_of_date="2024-12-31",
                precision_eur=1000,
                page=14,
            ),
        ),
        checks=(
            ScheduleCheck(
                schedule="loans_nr2",
                check_kind="rollforward",
                subject="rollforward:2024",
                printed_value=Decimal("18159000"),
                computed_value=Decimal("18159000"),
                tolerance=Decimal("1000"),
                status="exact",
                fiscal_year=2024,
                page=14,
            ),
        ),
    )
    mapped = map_schedules([tbl], profile=profile)
    assert len(mapped) == 1
    assert mapped[0].schedule == "loans_nr2"
    assert len(mapped[0].rows) == 1
    assert mapped[0].rows[0].amounts[0].as_of_date == date(2024, 12, 31)

    bad = ScheduleTable(
        schedule="unknown_schedule",
        legal_reference="§ 99",
        title="Bad",
        pages=(1,),
    )
    with pytest.raises(ValueError, match="not declared on state profile"):
        map_schedules([bad], profile=profile)


def test_map_schedules_rejects_duplicate_cell_key_instead_of_dropping() -> None:
    """Finding 1: map_schedules must raise on duplicate (row_key, column, basis, year) cells."""
    profile = get_state_profile("SH")
    dup_tbl = ScheduleTable(
        schedule="cash_flow_memo",
        legal_reference=profile.schedule_form("cash_flow_memo").legal_reference,
        title="Finanzplan Nachrichtlich",
        pages=(95,),
        unit_eur=1,
        rows=(
            ScheduleRow(
                schedule="cash_flow_memo",
                row_key="redemption_regular",
                printed_label="792..5 Ordentliche Tilgung",
                row_order=1,
                column_meaning="outflow",
                amount=Decimal("1100000"),
                unit="EUR",
                basis="plan",
                fiscal_year=2022,
                precision_eur=1,
                page=95,
            ),
            ScheduleRow(
                schedule="cash_flow_memo",
                row_key="redemption_regular",
                printed_label="792..5 Ordentliche Tilgung",
                row_order=1,
                column_meaning="outflow",
                amount=Decimal("1528900"),
                unit="EUR",
                basis="plan",
                fiscal_year=2022,
                precision_eur=1,
                page=95,
            ),
        ),
    )
    with pytest.raises(ValueError, match="duplicate"):
        map_schedules([dup_tbl], profile=profile)


def test_reconcile_precedence_proofs_breaks_debt_per_resident_and_contract(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """Full end-to-end schedules reconciliation, proof checks, third-party breaks, and OpenAPI validation."""
    profile = get_state_profile("SH")
    ars = sample_release.release.ars
    sha_p26 = "a" * 64
    sha_n26 = "b" * 64
    sha_ja24 = "c" * 64
    sha_ja25 = "d" * 64

    loaded_tables = [
        # Plan 2026 loans_nr2 (preliminary 2024, planned 2026)
        LoadedScheduleTable(
            schedule="loans_nr2",
            legal_reference=profile.schedule_form("loans_nr2").legal_reference,
            title="Loans Plan 2026",
            source_kind="budget_plan",
            source_plan_year=2026,
            source_supplement=None,
            document_sha256=sha_p26,
            pages=(31,),
            source_lines=(),
            unit_eur=1000,
            is_empty_notice=False,
            empty_notice_text=None,
            check_status="exact",
            check_notes=None,
            footnotes={},
            rows=(
                LoadedScheduleRow(
                    position=1,
                    row_key="loans_borrowing",
                    printed_label="Soll - 2026",
                    section=None,
                    is_total=False,
                    page=31,
                    source_line=None,
                    amounts=(
                        LoadedScheduleAmount(
                            column_meaning="inflow",
                            basis="plan",
                            basis_inferred=False,
                            fiscal_year=2026,
                            as_of_date=None,
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal("5000000"),
                            unit="EUR",
                            precision_eur=1000,
                            footnote_marks=(),
                            page=31,
                            source_line=None,
                        ),
                    ),
                ),
                LoadedScheduleRow(
                    position=2,
                    row_key="loans_repayment",
                    printed_label="Soll - 2026",
                    section=None,
                    is_total=False,
                    page=31,
                    source_line=None,
                    amounts=(
                        LoadedScheduleAmount(
                            column_meaning="outflow",
                            basis="plan",
                            basis_inferred=False,
                            fiscal_year=2026,
                            as_of_date=None,
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal("1200000"),
                            unit="EUR",
                            precision_eur=1000,
                            footnote_marks=(),
                            page=31,
                            source_line=None,
                        ),
                    ),
                ),
                LoadedScheduleRow(
                    position=3,
                    row_key="loans_closing",
                    printed_label="Ist - 2024 / Soll - 2026",
                    section=None,
                    is_total=False,
                    page=31,
                    source_line=None,
                    amounts=(
                        LoadedScheduleAmount(
                            column_meaning="closing_stock",
                            basis="actual",
                            basis_inferred=False,
                            fiscal_year=2024,
                            as_of_date=date(2024, 12, 31),
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal("18159000"),
                            unit="EUR",
                            precision_eur=1000,
                            footnote_marks=(),
                            page=31,
                            source_line=None,
                        ),
                        LoadedScheduleAmount(
                            column_meaning="closing_stock",
                            basis="plan",
                            basis_inferred=False,
                            fiscal_year=2026,
                            as_of_date=date(2026, 12, 31),
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal("22000000"),
                            unit="EUR",
                            precision_eur=1000,
                            footnote_marks=(),
                            page=31,
                            source_line=None,
                        ),
                    ),
                ),
                LoadedScheduleRow(
                    position=4,
                    row_key="loans_per_resident_printed",
                    printed_label="EUR / Ew.",
                    section=None,
                    is_total=False,
                    page=31,
                    source_line=None,
                    amounts=(
                        LoadedScheduleAmount(
                            column_meaning="per_resident_printed",
                            basis="actual",
                            basis_inferred=False,
                            fiscal_year=2024,
                            as_of_date=date(2024, 12, 31),
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal("1800"),
                            unit="EUR_per_resident",
                            precision_eur=None,
                            footnote_marks=(),
                            page=31,
                            source_line=None,
                        ),
                    ),
                ),
            ),
            sum_checks=(),
        ),
        # 1. N 2026 updates 2026 closing stock -> supplement wins over Plan 2026 while keeping Plan 2026 in others
        LoadedScheduleTable(
            schedule="loans_nr2",
            legal_reference=profile.schedule_form("loans_nr2").legal_reference,
            title="Loans 1. N 2026",
            source_kind="supplementary_budget",
            source_plan_year=2026,
            source_supplement=1,
            document_sha256=sha_n26,
            pages=(14,),
            source_lines=(),
            unit_eur=1000,
            is_empty_notice=False,
            empty_notice_text=None,
            check_status="exact",
            check_notes=None,
            footnotes={},
            rows=(
                LoadedScheduleRow(
                    position=1,
                    row_key="loans_closing",
                    printed_label="Soll - 2026",
                    section=None,
                    is_total=False,
                    page=14,
                    source_line=None,
                    amounts=(
                        LoadedScheduleAmount(
                            column_meaning="closing_stock",
                            basis="plan",
                            basis_inferred=False,
                            fiscal_year=2026,
                            as_of_date=date(2026, 12, 31),
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal("23500000"),
                            unit="EUR",
                            precision_eur=1000,
                            footnote_marks=(),
                            page=14,
                            source_line=None,
                        ),
                    ),
                ),
            ),
            sum_checks=(),
        ),
        # Audited JA 2024 liabilities_maturity (wins for 2024-12-31 investment_loans) + failed printed sum (-30 EUR)
        LoadedScheduleTable(
            schedule="liabilities_maturity",
            legal_reference=profile.schedule_form("liabilities_maturity").legal_reference,
            title="Liabilities 2024",
            source_kind="annual_accounts",
            source_plan_year=2024,
            source_supplement=None,
            document_sha256=sha_ja24,
            pages=(36,),
            source_lines=(),
            unit_eur=1,
            is_empty_notice=False,
            empty_notice_text=None,
            check_status="failed",
            check_notes=None,
            footnotes={},
            rows=(
                LoadedScheduleRow(
                    position=1,
                    row_key="investment_loans",
                    printed_label="4.2 Kredite",
                    section=None,
                    is_total=True,
                    page=36,
                    source_line=None,
                    amounts=(
                        LoadedScheduleAmount(
                            column_meaning="closing_stock",
                            basis="actual",
                            basis_inferred=False,
                            fiscal_year=2024,
                            as_of_date=date(2024, 12, 31),
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal("18159196.29"),
                            unit="EUR",
                            precision_eur=1,
                            footnote_marks=(),
                            page=36,
                            source_line=None,
                        ),
                    ),
                ),
            ),
            sum_checks=(
                LoadedScheduleCheck(
                    check_kind="vertical_sum",
                    subject="total_liabilities:maturity_gt_5y",
                    fiscal_year=2024,
                    printed_value=Decimal("11958114.32"),
                    computed_value=Decimal("11958144.32"),
                    tolerance=Decimal("0.02"),
                    status="failed",
                    page=36,
                    source_line=None,
                    note=None,
                ),
            ),
        ),
        # Total debt Nr. 17 with cameralistic accounting footnote on 2018
        LoadedScheduleTable(
            schedule="total_debt_nr17",
            legal_reference=profile.schedule_form("total_debt_nr17").legal_reference,
            title="Total Debt",
            source_kind="budget_plan",
            source_plan_year=2026,
            source_supplement=None,
            document_sha256=sha_p26,
            pages=(74,),
            source_lines=(),
            unit_eur=1_000_000,
            is_empty_notice=False,
            empty_notice_text=None,
            check_status="exact",
            check_notes=None,
            footnotes={"1": "Zahlen gem. kameralistischem Haushalt"},
            rows=(
                LoadedScheduleRow(
                    position=1,
                    row_key="total_debt_i",
                    printed_label="Gesamt I",
                    section=None,
                    is_total=True,
                    page=74,
                    source_line=None,
                    amounts=(
                        LoadedScheduleAmount(
                            column_meaning="stock_at_date",
                            basis="actual",
                            basis_inferred=True,
                            fiscal_year=2018,
                            as_of_date=date(2018, 12, 31),
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal("14300000"),
                            unit="EUR",
                            precision_eur=10000,
                            footnote_marks=("1",),
                            page=74,
                            source_line=None,
                        ),
                        LoadedScheduleAmount(
                            column_meaning="stock_at_date",
                            basis="actual",
                            basis_inferred=True,
                            fiscal_year=2024,
                            as_of_date=date(2024, 12, 31),
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal("25000000"),
                            unit="EUR",
                            precision_eur=10000,
                            footnote_marks=(),
                            page=74,
                            source_line=None,
                        ),
                    ),
                ),
            ),
            sum_checks=(),
        ),
        # Third-party funds JA 2024 & JA 2025 with opening != prior closing -> break (never bridged!)
        LoadedScheduleTable(
            schedule="third_party_funds_memo",
            legal_reference=profile.schedule_form("third_party_funds_memo").legal_reference,
            title="Third-party 2024",
            source_kind="annual_accounts",
            source_plan_year=2024,
            source_supplement=None,
            document_sha256=sha_ja24,
            pages=(92,),
            source_lines=(),
            unit_eur=1,
            is_empty_notice=False,
            empty_notice_text=None,
            check_status="exact",
            check_notes=None,
            footnotes={},
            rows=(
                LoadedScheduleRow(
                    position=1,
                    row_key="third_party_closing",
                    printed_label="Bestand Haushaltsjahr",
                    section=None,
                    is_total=True,
                    page=92,
                    source_line=None,
                    amounts=(
                        LoadedScheduleAmount(
                            column_meaning="closing_stock",
                            basis="actual",
                            basis_inferred=False,
                            fiscal_year=2024,
                            as_of_date=date(2024, 12, 31),
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal("1459107.56"),
                            unit="EUR",
                            precision_eur=1,
                            footnote_marks=(),
                            page=92,
                            source_line=None,
                        ),
                    ),
                ),
            ),
            sum_checks=(),
        ),
        LoadedScheduleTable(
            schedule="third_party_funds_memo",
            legal_reference=profile.schedule_form("third_party_funds_memo").legal_reference,
            title="Third-party 2025",
            source_kind="annual_accounts",
            source_plan_year=2025,
            source_supplement=None,
            document_sha256=sha_ja25,
            pages=(89,),
            source_lines=(),
            unit_eur=1,
            is_empty_notice=False,
            empty_notice_text=None,
            check_status="exact",
            check_notes=None,
            footnotes={},
            rows=(
                LoadedScheduleRow(
                    position=1,
                    row_key="third_party_opening",
                    printed_label="Bestand Vorjahr",
                    section=None,
                    is_total=False,
                    page=89,
                    source_line=None,
                    amounts=(
                        LoadedScheduleAmount(
                            column_meaning="opening_stock",
                            basis="actual",
                            basis_inferred=False,
                            fiscal_year=2025,
                            as_of_date=date(2025, 1, 1),
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal("1500000.00"),  # != 1459107.56 -> break!
                            unit="EUR",
                            precision_eur=1,
                            footnote_marks=(),
                            page=89,
                            source_line=None,
                        ),
                    ),
                ),
            ),
            sum_checks=(),
        ),
    ]

    reconciled = reconcile_schedules(
        loaded_tables,
        profile=profile,
        financial_statement_borrowing={(2026, "plan"): (Decimal("5000000"), sha_p26, 100)},
        financial_statement_redemption={(2026, "plan"): (Decimal("1150000"), sha_p26, 100)},
    )

    # 1. Check printed_sum failed check is preserved
    assert any(c.check_kind == "printed_sum" and c.status == "failed" for c in reconciled.checks)
    # 2. Check cross_document_stock compares Plan 2026 vs 1. N 2026 and loans_nr2 vs liabilities_maturity
    assert any(
        c.check_kind == "cross_document_stock" and c.status == "diff" for c in reconciled.checks
    )
    assert any(
        c.check_kind == "cross_document_stock"
        and c.other_schedule == "liabilities_maturity"
        and c.status == "rounding"
        for c in reconciled.checks
    )
    # 3. Check financial statement borrowing (exact) and redemption (diff +50000)
    assert any(
        c.check_kind == "financial_statement_borrowing" and c.status == "exact"
        for c in reconciled.checks
    )
    assert any(
        c.check_kind == "financial_statement_redemption"
        and c.status == "diff"
        and c.diff_amount == Decimal("50000")
        for c in reconciled.checks
    )
    # 4. Check third-party rollforward break (never bridged)
    tp_chk = next(c for c in reconciled.checks if c.check_kind == "third_party_rollforward")
    assert tp_chk.status == "break"
    assert tp_chk.expected_amount == Decimal("1459107.56")
    assert tp_chk.observed_amount == Decimal("1500000.00")

    # Build enriched PublishedRelease with unreadable page on first document
    docs_with_unreadable = (
        replace(
            sample_release.documents[0],
            schedules_unreadable=(
                {
                    "page": 78,
                    "schedule": "ve_maturities",
                    "reason": "Heading found without readable table text",
                },
            ),
        ),
        *sample_release.documents[1:],
    )
    enriched = replace(
        sample_release,
        documents=docs_with_unreadable,
        schedule_tables=reconciled.tables,
        schedule_rows=reconciled.rows,
        schedule_amounts=reconciled.amounts,
        schedule_checks=reconciled.checks,
    )

    # list_documents surfaces schedules_unreadable
    doc_payload = list_documents(enriched, ars)
    assert any(d.get("schedules_unreadable") for d in doc_payload["documents"])

    # build_schedules_answer validates against OpenAPI contract!
    pop = _sample_population(ars)
    answer = build_schedules_answer(enriched, ars, require_stored_checks=True, population=pop)
    validator = load_contract_validator(haushalt_openapi_spec)
    validator.validate("getSchedules", f"/v1/budget/{ars}/schedules", answer)

    # Verify supplement wins over plan for 2026 loans_closing and keeps plan in others
    loans_sched = next(s for s in answer["schedules"] if s["key"] == "loans_nr2")
    closing_ser = next(s for s in loans_sched["series"] if s["row_key"] == "loans_closing")
    pt_2026 = next(p for p in closing_ser["points"] if p["fiscal_year"] == 2026)
    assert pt_2026["amount"] == "23500000"
    assert pt_2026["status"] == "supplement"
    assert len(pt_2026["others"]) == 1
    assert pt_2026["others"][0]["amount"] == "22000000"

    # Verify accounting_regime break on Nr. 17 2018 & opening_balance_break on third_party 2025
    nr17_sched = next(s for s in answer["schedules"] if s["key"] == "total_debt_nr17")
    assert any(b["kind"] == "accounting_regime" for b in nr17_sched["series"][0]["breaks"])
    tp_sched = next(s for s in answer["schedules"] if s["key"] == "third_party_funds_memo")
    tp_open_ser = next(s for s in tp_sched["series"] if s["row_key"] == "third_party_opening")
    assert any(b["kind"] == "opening_balance_break" for b in tp_open_ser["breaks"])

    # Verify debt_per_resident uses platform bevoelkerung answer (prior-year-end 2023-12-31 for 2024)
    dpr = answer["debt_per_resident"]
    assert dpr["population_dataset"] == "bevoelkerung"
    assert dpr["population_release"]["label"] == "2026-12-20.1"
    assert dpr["finanzstatistik_difference"] == FINANZSTATISTIK_DIFFERENCE_SENTENCE
    loans_dpr = next(s for s in dpr["series"] if s["key"] == "investment_loans")
    pt_2024_dpr = next(p for p in loans_dpr["points"] if p["fiscal_year"] == 2024)
    assert pt_2024_dpr["schedule"] == "liabilities_maturity"  # audited accounts won!
    assert pt_2024_dpr["residents"] == 10000
    assert pt_2024_dpr["population_reference_date"] == "2023-12-31"
    assert pt_2024_dpr["debt_per_resident_eur"] == 1816
    assert pt_2024_dpr["printed_per_resident_eur"] == "1800"

    # Refreeze guard: missing schedule_checks when schedule_tables exist aborts freeze_release
    stale = replace(enriched, schedule_checks=())
    with pytest.raises(ProblemError) as exc:
        freeze_release(stale, tmp_path / "stale_api", spec_path=haushalt_openapi_spec)
    assert exc.value.code == "missing_schedule_check"
    assert "budget-release" in exc.value.detail
    assert not (tmp_path / "stale_api").exists()


def test_freeze_refuses_pre_migration_release_without_release_summary_check(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """Finding 3 (C3): a release predating migration 0037 (empty tables AND empty checks) must fail freeze."""
    pre_0037 = replace(
        sample_release,
        schedule_tables=(),
        schedule_rows=(),
        schedule_amounts=(),
        schedule_checks=(),
    )
    with pytest.raises(ProblemError) as exc:
        freeze_release(pre_0037, tmp_path / "pre_0037_api", spec_path=haushalt_openapi_spec)
    assert exc.value.code == "missing_schedule_check"
    assert "budget-release" in exc.value.detail
    assert not (tmp_path / "pre_0037_api").exists()


def test_cross_document_stock_compares_closing_against_next_accounts_opening() -> None:
    """Finding 4: same-date closing_stock in JA N must be compared against opening_stock in JA N+1."""
    profile = get_state_profile("SH")
    sha23 = "1" * 64
    sha24 = "2" * 64
    loaded = [
        LoadedScheduleTable(
            schedule="liabilities_maturity",
            legal_reference=profile.schedule_form("liabilities_maturity").legal_reference,
            title="Verbindlichkeitenspiegel 2023",
            pages=(34,),
            source_lines=(),
            unit_eur=1,
            is_empty_notice=False,
            empty_notice_text=None,
            check_status="exact",
            check_notes=None,
            footnotes={},
            source_kind="annual_accounts",
            source_plan_year=2023,
            source_supplement=None,
            document_sha256=sha23,
            rows=(
                LoadedScheduleRow(
                    position=1,
                    row_key="cash_loans",
                    printed_label="4.3 Verbindlichkeiten aus Kassenkrediten",
                    section=None,
                    is_total=False,
                    page=34,
                    source_line=None,
                    amounts=(
                        LoadedScheduleAmount(
                            column_meaning="closing_stock",
                            basis="actual",
                            basis_inferred=False,
                            fiscal_year=2023,
                            as_of_date=date(2023, 12, 31),
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal("0"),
                            unit="EUR",
                            precision_eur=1,
                            footnote_marks=(),
                            page=34,
                            source_line=None,
                        ),
                    ),
                ),
            ),
            sum_checks=(),
        ),
        LoadedScheduleTable(
            schedule="liabilities_maturity",
            legal_reference=profile.schedule_form("liabilities_maturity").legal_reference,
            title="Verbindlichkeitenspiegel 2024",
            pages=(36,),
            source_lines=(),
            unit_eur=1,
            is_empty_notice=False,
            empty_notice_text=None,
            check_status="exact",
            check_notes=None,
            footnotes={},
            source_kind="annual_accounts",
            source_plan_year=2024,
            source_supplement=None,
            document_sha256=sha24,
            rows=(
                LoadedScheduleRow(
                    position=1,
                    row_key="cash_loans",
                    printed_label="4.3 Verbindlichkeiten aus Kassenkrediten",
                    section=None,
                    is_total=False,
                    page=36,
                    source_line=None,
                    amounts=(
                        LoadedScheduleAmount(
                            column_meaning="opening_stock",
                            basis="actual",
                            basis_inferred=False,
                            fiscal_year=2023,
                            as_of_date=date(2023, 12, 31),
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal("1500000"),
                            unit="EUR",
                            precision_eur=1,
                            footnote_marks=(),
                            page=36,
                            source_line=None,
                        ),
                    ),
                ),
            ),
            sum_checks=(),
        ),
    ]
    rec = reconcile_schedules(loaded, profile=profile)
    cross = [
        c
        for c in rec.checks
        if c.schedule == "liabilities_maturity" and c.check_kind == "cross_document_stock"
    ]
    assert len(cross) == 1
    assert cross[0].status == "diff"
    assert cross[0].diff_amount == Decimal("1500000")
    assert cross[0].observed_basis == "actual"
    assert cross[0].expected_basis == "actual"


def test_cross_document_stock_distinguishes_plan_vs_actual_from_contradiction() -> None:
    """Finding 10: a planned stock differing from an actual stock must carry status plan_vs_actual."""
    profile = get_state_profile("SH")
    sha24 = "3" * 64
    sha26 = "4" * 64
    loaded = [
        LoadedScheduleTable(
            schedule="loans_nr2",
            legal_reference=profile.schedule_form("loans_nr2").legal_reference,
            title="Kredite 2024",
            pages=(14,),
            source_lines=(),
            unit_eur=1000,
            is_empty_notice=False,
            empty_notice_text=None,
            check_status="exact",
            check_notes=None,
            footnotes={},
            source_kind="budget_plan",
            source_plan_year=2024,
            source_supplement=None,
            document_sha256=sha24,
            rows=(
                LoadedScheduleRow(
                    position=1,
                    row_key="loans_closing",
                    printed_label="Plan - 2024",
                    section=None,
                    is_total=False,
                    page=14,
                    source_line=None,
                    amounts=(
                        LoadedScheduleAmount(
                            column_meaning="closing_stock",
                            basis="plan",
                            basis_inferred=False,
                            fiscal_year=2024,
                            as_of_date=date(2024, 12, 31),
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal("20000000"),
                            unit="EUR",
                            precision_eur=1000,
                            footnote_marks=(),
                            page=14,
                            source_line=None,
                        ),
                    ),
                ),
            ),
            sum_checks=(),
        ),
        LoadedScheduleTable(
            schedule="loans_nr2",
            legal_reference=profile.schedule_form("loans_nr2").legal_reference,
            title="Kredite 2026",
            pages=(14,),
            source_lines=(),
            unit_eur=1000,
            is_empty_notice=False,
            empty_notice_text=None,
            check_status="exact",
            check_notes=None,
            footnotes={},
            source_kind="budget_plan",
            source_plan_year=2026,
            source_supplement=None,
            document_sha256=sha26,
            rows=(
                LoadedScheduleRow(
                    position=1,
                    row_key="loans_closing",
                    printed_label="Ist - 2024",
                    section=None,
                    is_total=False,
                    page=14,
                    source_line=None,
                    amounts=(
                        LoadedScheduleAmount(
                            column_meaning="closing_stock",
                            basis="actual",
                            basis_inferred=False,
                            fiscal_year=2024,
                            as_of_date=date(2024, 12, 31),
                            maturity_year=None,
                            maturity_open_ended=False,
                            amount=Decimal("18159000"),
                            unit="EUR",
                            precision_eur=1000,
                            footnote_marks=(),
                            page=14,
                            source_line=None,
                        ),
                    ),
                ),
            ),
            sum_checks=(),
        ),
    ]
    rec = reconcile_schedules(loaded, profile=profile)
    cross = [c for c in rec.checks if c.check_kind == "cross_document_stock"]
    assert len(cross) == 1
    assert cross[0].status == "plan_vs_actual"
    assert cross[0].observed_basis == "plan"
    assert cross[0].expected_basis == "actual"


def test_pipeline_order_and_freeze_release_populate_debt_per_resident(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """Finding 2: pipeline must freeze bevoelkerung before haushalt and wire population into freeze."""
    from malenter.datasets import discover_datasets

    reg = discover_datasets()
    bev = reg.require("bevoelkerung")
    hh = reg.require("haushalt")
    assert bev.order < hh.order, (
        "bevoelkerung must run before haushalt so population is frozen first"
    )
    assert hh.freeze is not None
    assert "--population-api-dir" in hh.freeze.args
    assert "{out}" in hh.freeze.args

    # Freezing into <out>/haushalt/<label>/api when <out>/bevoelkerung/<label>/api holds population
    # must populate debt_per_resident both with --population-api-dir <out> and via sibling discovery.
    profile = get_state_profile("SH")
    ars = sample_release.release.ars
    rec = reconcile_schedules(
        [
            LoadedScheduleTable(
                schedule="liabilities_maturity",
                legal_reference=profile.schedule_form("liabilities_maturity").legal_reference,
                title="Verbindlichkeitenspiegel 2024",
                pages=(36,),
                source_lines=(),
                unit_eur=1,
                is_empty_notice=False,
                empty_notice_text=None,
                check_status="exact",
                check_notes=None,
                footnotes={},
                source_kind="annual_accounts",
                source_plan_year=2024,
                source_supplement=None,
                document_sha256="c" * 64,
                rows=(
                    LoadedScheduleRow(
                        position=1,
                        row_key="investment_loans",
                        printed_label="4.2 Verbindlichkeiten aus Krediten für Investitionen",
                        section=None,
                        is_total=True,
                        page=36,
                        source_line=None,
                        amounts=(
                            LoadedScheduleAmount(
                                column_meaning="closing_stock",
                                basis="actual",
                                basis_inferred=False,
                                fiscal_year=2024,
                                as_of_date=date(2024, 12, 31),
                                maturity_year=None,
                                maturity_open_ended=False,
                                amount=Decimal("18159196.29"),
                                unit="EUR",
                                precision_eur=1,
                                footnote_marks=(),
                                page=36,
                                source_line=None,
                            ),
                        ),
                    ),
                ),
                sum_checks=(),
            ),
        ],
        profile=profile,
    )
    enriched = replace(
        sample_release,
        schedule_tables=rec.tables,
        schedule_rows=rec.rows,
        schedule_amounts=rec.amounts,
        schedule_checks=rec.checks,
    )

    out_root = tmp_path / "releases"
    pop_json_path = (
        out_root / "bevoelkerung" / "2026-12-20.1" / "api" / "v1" / "population" / f"{ars}.json"
    )
    pop_json_path.parent.mkdir(parents=True)
    pop_json_path.write_text(json.dumps(_sample_population(ars)), encoding="utf-8")

    hh_api = out_root / "haushalt" / "2026-12-20.1" / "api"
    freeze_release(
        enriched,
        hh_api,
        spec_path=haushalt_openapi_spec,
        population_api_dir=out_root,
    )
    sched_payload = json.loads(
        (hh_api / "v1" / "budget" / ars / "schedules.json").read_text(encoding="utf-8")
    )
    assert sched_payload["debt_per_resident"]["population_release"]["label"] == "2026-12-20.1"
    assert len(sched_payload["debt_per_resident"]["series"]) >= 1

    # Sibling discovery without explicit population_api_dir also resolves <out>/bevoelkerung/<latest>/api
    hh_api2 = out_root / "haushalt" / "2026-12-20.2" / "api"
    freeze_release(enriched, hh_api2, spec_path=haushalt_openapi_spec)
    sched_payload2 = json.loads(
        (hh_api2 / "v1" / "budget" / ars / "schedules.json").read_text(encoding="utf-8")
    )
    assert sched_payload2["debt_per_resident"]["population_release"]["label"] == "2026-12-20.1"
    assert len(sched_payload2["debt_per_resident"]["series"]) >= 1


def test_load_published_population_from_db_connection_fallback() -> None:
    """Finding 2: standalone DB freeze reads latest published.bevoelkerung_population when no file exists."""
    from datetime import UTC, datetime

    from haushalt import freeze as freeze_mod

    loader = getattr(freeze_mod, "_load_published_population", None)
    assert loader is not None, "freeze._load_published_population helper must exist"

    class _FakeCur:
        def __init__(self) -> None:
            self._rows: list[tuple[Any, ...]] = []

        def execute(self, sql: str, params: tuple[Any, ...] = ()) -> _FakeCur:
            if "FROM published.release" in sql:
                self._rows = [
                    (
                        7,
                        "bevoelkerung",
                        "2026-12-20.1",
                        datetime(2026, 12, 20, 9, 0, tzinfo=UTC),
                        "DL-DE-BY-2.0",
                        "999990000000",
                        "Musterstadt",
                        None,
                    )
                ]
            elif "FROM published.bevoelkerung_population" in sql:
                self._rows = [
                    (
                        date(2023, 12, 31),
                        10000,
                        "Zensus 2022",
                        "https://example.invalid/pop-2023.xlsx",
                        "1" * 64,
                    )
                ]
            else:
                self._rows = []
            return self

        def fetchone(self) -> tuple[Any, ...] | None:
            return self._rows[0] if self._rows else None

        def fetchall(self) -> list[tuple[Any, ...]]:
            return list(self._rows)

        def __enter__(self) -> _FakeCur:
            return self

        def __exit__(self, *_a: object) -> None:
            pass

    class _FakeConn:
        def cursor(self) -> _FakeCur:
            return _FakeCur()

    pop = loader(_FakeConn(), "999990000000")
    assert pop is not None
    assert pop["release"]["label"] == "2026-12-20.1"
    assert pop["figures"][0]["reference_date"] == "2023-12-31"
    assert pop["figures"][0]["residents"] == 10000
