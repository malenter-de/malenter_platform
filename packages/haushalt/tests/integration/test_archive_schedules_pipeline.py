"""Archive-gated end-to-end integration test for statutory schedules beyond the PDF reader.

Runs all 17 archived Malente PDFs (plans 2020–2026, supplements 2025 & 2026,
annual accounts 2019–2025) through:
  1. production ``read_schedules_pages(..., tolerant=True)``;
  2. ``map_schedules`` with ``instances/malente/instance.toml`` row-key aliases;
  3. ``reconcile_schedules`` including real financial-statement borrowing & redemption
     flows extracted from the archived plans, supplements, and annual accounts;
  4. ``build_schedules_answer`` and OpenAPI schema validation against
     ``spec/api/haushalt.openapi.yaml``.

Skipped cleanly when ``BUDGET_PDF_ARCHIVE`` is unset.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from budget_pdf.plans import read_tables
from budget_pdf.schedules import read_schedules
from budget_pdf.text import read_pages, scan_pages_matching_tokens
from haushalt.answers import DocumentRow, PublishedRelease
from haushalt.freeze import load_contract_validator
from haushalt.instance import load_instance
from haushalt.schedules import (
    LoadedScheduleAmount,
    LoadedScheduleCheck,
    LoadedScheduleRow,
    LoadedScheduleTable,
    build_schedules_answer,
    map_schedules,
    reconcile_schedules,
)
from malenter.freeze import ReleaseRow

pytestmark = [pytest.mark.integration, pytest.mark.timeout(240)]

REPO_ROOT = Path(__file__).resolve().parents[4]
OPENAPI_SPEC = REPO_ROOT / "spec" / "api" / "haushalt.openapi.yaml"
INSTANCE_DIR = REPO_ROOT / "instances" / "malente"

ARCHIVE_DOCS: tuple[tuple[str, str, int, int | None], ...] = (
    ("haushaltsplan_2020.pdf", "budget_plan", 2020, None),
    ("Haushaltsplan_2021.pdf", "budget_plan", 2021, None),
    ("Haushaltsplan_2022.pdf", "budget_plan", 2022, None),
    ("Haushaltsplan_2023.pdf", "budget_plan", 2023, None),
    ("Haushaltsplan_2024.pdf", "budget_plan", 2024, None),
    ("Haushaltsplan_2025.pdf", "budget_plan", 2025, None),
    (
        "1._Nachtragshaushaltssatzung_und_1._Nachtragshaushaltsplan_2025.pdf",
        "supplementary_budget",
        2025,
        1,
    ),
    ("Haushaltsplan_2026.pdf", "budget_plan", 2026, None),
    (
        "1._Nachtragshaushaltssatzung_und_1._Nachtragshaushaltsplan_2026_Seite_1-236.pdf",
        "supplementary_budget",
        2026,
        1,
    ),
    (
        "1._Nachtragshaushaltssatzung_und_1._Nachtragshaushaltsplan_2026_Seite_237-423.pdf",
        "supplementary_budget",
        2026,
        1,
    ),
    ("Jahresabschluss_2019_ohne_Teilrechnungen.pdf", "annual_accounts", 2019, None),
    ("Jahresabschluss_2020_ohne_Teilrechnungen.pdf", "annual_accounts", 2020, None),
    ("Jahresabschluss_2021_ohne_Teilrechnungen.pdf", "annual_accounts", 2021, None),
    ("Jahresabschluss_2022_ohne_Teilrechnungen.pdf", "annual_accounts", 2022, None),
    ("Jahresabschluss_2023_ohne_Teilrechnungen.pdf", "annual_accounts", 2023, None),
    ("Jahresabschluss_2024_ohne_Teilrechnungen.pdf", "annual_accounts", 2024, None),
    ("Jahresabschluss_2025_ohne_Teilrechnungen.pdf", "annual_accounts", 2025, None),
)


def _archive_dir() -> Path:
    raw = os.environ.get("BUDGET_PDF_ARCHIVE")  # noqa: TID251 test gate for local archive
    if not raw:
        pytest.skip("BUDGET_PDF_ARCHIVE names no archive of the budget documents")
    path = Path(raw)
    if not path.is_dir():
        pytest.skip(f"BUDGET_PDF_ARCHIVE does not exist: {path}")
    return path


def test_real_archive_schedules_map_reconcile_answer_and_validate() -> None:
    """Review 3 M4: full 17-PDF schedule pipeline from reader through OpenAPI-validated answer."""
    archive = _archive_dir()
    by_name = {p.name: p for p in archive.rglob("*.pdf")}
    inst = load_instance(INSTANCE_DIR)
    profile = inst.profile
    aliases = inst.schedule_row_key_map()

    loaded_tables: list[LoadedScheduleTable] = []
    documents: list[DocumentRow] = []
    fs_borr: dict[tuple[int, str], tuple[Decimal, str, int | None]] = {}
    fs_red: dict[tuple[int, str], tuple[Decimal, str, int | None]] = {}
    fs_borr_by_plan: dict[tuple[int, int, int, str], tuple[Decimal, str, int | None]] = {}
    fs_red_by_plan: dict[tuple[int, int, int, str], tuple[Decimal, str, int | None]] = {}
    borr_row = profile.overall_financial.financing_in_rows[0]
    red_row = profile.overall_financial.financing_out_rows[0]

    for fname, dk, yr, supp in ARCHIVE_DOCS:
        pdf_path = by_name[fname]
        sha = hashlib.sha256(pdf_path.read_bytes()).hexdigest()
        reading = read_schedules(
            pdf_path,
            document_kind=dk,
            document_year=yr,
            state=inst.state,
            tolerant=True,
        )
        mapped = map_schedules(reading.tables, profile=profile, row_key_aliases=aliases)
        documents.append(
            DocumentRow(
                plan_year=yr,
                kind=dk,
                title=fname,
                official_url=f"https://example.invalid/{fname}",
                sha256=sha,
                pages=reading.pages,
                fetched_at=datetime.now(UTC),
                tables=0,
                held_back=0,
                supplement=supp,
                schedules_unreadable=tuple(
                    {
                        "page": u.page,
                        **({"page_end": u.page_end} if u.page_end is not None else {}),
                        "schedule": u.schedule,
                        "reason": u.reason,
                    }
                    for u in reading.unreadable
                ),
            )
        )
        for mt in mapped:
            loaded_tables.append(
                LoadedScheduleTable(
                    schedule=mt.schedule,
                    legal_reference=mt.legal_reference,
                    title=mt.title,
                    source_kind=dk,
                    source_plan_year=yr,
                    source_supplement=supp,
                    document_sha256=sha,
                    pages=mt.pages,
                    source_lines=mt.source_lines,
                    unit_eur=mt.unit_eur,
                    is_empty_notice=mt.is_empty_notice,
                    empty_notice_text=mt.empty_notice_text,
                    check_status=mt.check_status,
                    check_notes=mt.check_notes,
                    footnotes=json.loads(mt.footnotes_json) if mt.footnotes_json else {},
                    rows=tuple(
                        LoadedScheduleRow(
                            position=r.position,
                            row_key=r.row_key,
                            printed_label=r.printed_label,
                            section=r.section,
                            is_total=r.is_total,
                            page=r.page,
                            source_line=r.source_line,
                            amounts=tuple(
                                LoadedScheduleAmount(
                                    column_meaning=a.column_meaning,
                                    basis=a.basis,
                                    basis_inferred=a.basis_inferred,
                                    fiscal_year=a.fiscal_year,
                                    as_of_date=a.as_of_date,
                                    maturity_year=a.maturity_year,
                                    maturity_open_ended=a.maturity_open_ended,
                                    amount=a.amount,
                                    unit=a.unit,
                                    precision_eur=a.precision_eur,
                                    footnote_marks=a.footnote_marks,
                                    page=a.page,
                                    source_line=a.source_line,
                                )
                                for a in r.amounts
                            ),
                        )
                        for r in mt.rows
                    ),
                    sum_checks=tuple(
                        LoadedScheduleCheck(
                            check_kind=c.check_kind,
                            subject=c.subject,
                            fiscal_year=c.fiscal_year,
                            printed_value=c.printed_value,
                            computed_value=c.computed_value,
                            tolerance=c.tolerance,
                            status=c.status,
                            page=c.page,
                            source_line=c.source_line,
                            note=c.note,
                        )
                        for c in mt.sum_checks
                    ),
                )
            )

        # Also extract real overall financial statement borrowing & redemption flows for
        # Plan 2026, 1st Supplement 2026, and Annual Accounts 2024 & 2025 to exercise flow checks.
        if fname in {
            "Haushaltsplan_2026.pdf",
            "1._Nachtragshaushaltssatzung_und_1._Nachtragshaushaltsplan_2026_Seite_1-236.pdf",
            "Jahresabschluss_2024_ohne_Teilrechnungen.pdf",
            "Jahresabschluss_2025_ohne_Teilrechnungen.pdf",
        }:
            _tp, cand_fs, _unr = scan_pages_matching_tokens(
                pdf_path,
                (
                    "gesamtfinanzplan",
                    "gesamtfinanzrechnung",
                    "finanzrechnung",
                    "einzahlungen aus der aufnahme von krediten",
                    "aufnahme von krediten für investitionen",
                ),
                neighbor_radius=1,
            )
            fs_pages = [p for p in cand_fs if p <= 110]
            full_rd = read_tables(read_pages(pdf_path, fs_pages), profile=profile)
            for tbl in full_rd.tables:
                if tbl.statement != "financial" or not (tbl.overall or tbl.accounts):
                    continue
                divisor = Decimal(100) if tbl.cents else Decimal(1)
                for row_no, row in tbl.rows.items():
                    if row_no not in {borr_row, red_row}:
                        continue
                    target_y = fs_borr if row_no == borr_row else fs_red
                    target_p = fs_borr_by_plan if row_no == borr_row else fs_red_by_plan
                    for col in tbl.columns:
                        raw_amt = row.amounts.get(col.number)
                        if raw_amt is None or col.year is None:
                            continue
                        val = abs(Decimal(raw_amt) / divisor)
                        if dk == "annual_accounts" and col.kind == "result" and col.year == yr:
                            target_y[(yr, "actual")] = (val, sha, row.page)
                            target_p[(yr, 0, yr, "actual")] = (val, sha, row.page)
                        elif dk != "annual_accounts" and col.kind == "plan" and col.year >= yr:
                            if supp is not None and col.part not in {None, "new"}:
                                continue
                            target_p[(yr, supp or 0, col.year, "plan")] = (val, sha, row.page)

    rec = reconcile_schedules(
        loaded_tables,
        profile=profile,
        financial_statement_borrowing=fs_borr,
        financial_statement_redemption=fs_red,
        financial_statement_borrowing_by_plan=fs_borr_by_plan,
        financial_statement_redemption_by_plan=fs_red_by_plan,
        row_key_aliases=aliases,
    )
    rel = PublishedRelease(
        release=ReleaseRow(
            release_id=1,
            dataset_id="haushalt",
            label="2026-12-27.1",
            released_at=datetime.now(UTC),
            ars=inst.area.ars,
            area_name=inst.area.name,
            licence="CC-BY-4.0",
        ),
        documents=tuple(documents),
        units=(),
        amounts=(),
        profile=profile,
        schedule_tables=rec.tables,
        schedule_rows=rec.rows,
        schedule_amounts=rec.amounts,
        schedule_checks=rec.checks,
    )
    answer = build_schedules_answer(rel, inst.area.ars, require_stored_checks=True)

    # 1. OpenAPI contract validation passes with zero errors
    load_contract_validator(OPENAPI_SPEC).validate(
        "getSchedules", f"/v1/budget/{inst.area.ars}/schedules", answer
    )

    # 2. Exact table & unreadable counts (including M2 Plan 2026 cash_flow_memo pp. 101-102)
    assert len(rec.tables) == 73
    assert len(answer["unreadable"]) == 12
    assert any(
        u["schedule"] == "cash_flow_memo" and u["page"] == 101 and u.get("page_end") == 102
        for u in answer["unreadable"]
    )

    # 3. Review 3 M3: zero annual_accounts plan-basis points labelled status='actual'
    bad_m3 = [
        (s["key"], ser["row_key"], pt["fiscal_year"])
        for s in answer["schedules"]
        for ser in s["series"]
        for pt in ser["points"]
        if pt["source_kind"] == "annual_accounts"
        and pt["basis"] == "plan"
        and pt["status"] == "actual"
    ]
    assert bad_m3 == [], bad_m3[:5]

    # 4. Review 2 M2 & L1: zero supplement_previous labelled status='supplement'; zero ve_plan breaks
    bad_ve_status = [
        (s["key"], ser["row_key"], pt["fiscal_year"])
        for s in answer["schedules"]
        for ser in s["series"]
        for pt in ser["points"]
        if pt["basis"] == "supplement_previous" and pt["status"] == "supplement"
    ]
    assert bad_ve_status == []
    ve_out = next(s for s in answer["schedules"] if s["key"] == "ve_maturities")
    for ser in ve_out["series"]:
        if ser["row_key"].startswith("ve_plan_"):
            assert ser["breaks"] == [], (ser["row_key"], ser["breaks"])

    # 5. Pin headline real figures on the reconciled answer
    liab_out = next(s for s in answer["schedules"] if s["key"] == "liabilities_maturity")
    inv_ser = next(
        s
        for s in liab_out["series"]
        if s["row_key"] == "investment_loans" and s["column_meaning"] == "closing_stock"
    )
    inv_2025 = next(p for p in inv_ser["points"] if p["as_of_date"] == "2025-12-31")
    assert inv_2025["status"] == "actual"
    assert inv_2025["amount"] == "17906828.92"

    nr17_out = next(s for s in answer["schedules"] if s["key"] == "total_debt_nr17")
    tot1_ser = next(s for s in nr17_out["series"] if s["row_key"] == "total_debt_i")
    tot1_2025 = next(p for p in tot1_ser["points"] if p["as_of_date"] == "2025-12-31")
    assert tot1_2025["amount"] == "24690000"

    eq_out = next(s for s in answer["schedules"] if s["key"] == "equity_reserves_5yr")
    eq_ser = next(
        s
        for s in eq_out["series"]
        if s["row_key"] == "equity_total" and s["column_meaning"] == "stock_at_date"
    )
    eq_2025 = next(p for p in eq_ser["points"] if p["as_of_date"] == "2025-12-31")
    assert eq_2025["amount"] == "7299543.4"

    # 6. Reconciled checks: 6 third-party breaks, audited cash_loans diff, same-doc Plan 2024 diff,
    # and real financial-statement flow checks for actual & supplement/plan years!
    tp_breaks = [
        c for c in rec.checks if c.check_kind == "third_party_rollforward" and c.status == "break"
    ]
    assert sorted(c.fiscal_year for c in tp_breaks) == [2020, 2021, 2022, 2023, 2024, 2025]

    assert any(
        c.check_kind == "cross_document_stock"
        and c.as_of_date == date(2023, 12, 31)
        and c.status == "diff"
        and abs(c.diff_amount or Decimal(0)) == Decimal("1500000")
        for c in rec.checks
    )
    assert any(
        c.check_kind == "cross_document_stock"
        and c.as_of_date == date(2027, 12, 31)
        and c.source_plan_year == 2024
        and c.document_sha256 == c.other_document_sha256
        and c.status == "diff"
        for c in rec.checks
    )
    # Financial statement flow checks ran for both actual 2024 and 1st Supplement 2026
    fs_chks = [
        c
        for c in rec.checks
        if c.check_kind in {"financial_statement_borrowing", "financial_statement_redemption"}
    ]
    assert any(c.fiscal_year == 2024 and c.observed_basis == "actual" for c in fs_chks), fs_chks
    assert any(
        c.fiscal_year == 2026 and c.source_supplement == 1 and c.status in {"exact", "rounding"}
        for c in fs_chks
    ), fs_chks
