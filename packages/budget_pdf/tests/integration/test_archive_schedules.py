"""Archive-gated integration tests for statutory schedule reading across archived PDFs.

Exercises all ten statutory schedules across the real archived budget plans,
supplementary budgets, and annual accounts, proving:
- every readable schedule extracts its rows and runs its printed-sum checks;
- real PDF arithmetic errors (JA 2025 p.33 -30 EUR, 1. N 2026 p.15 -4 TEUR)
  are caught and recorded as ``failed`` rather than hidden;
- unreadable pages (Plan 2020 p.71 raster scan, Plan 2022 p.78 image, JA 2019-2021
  coded fonts) are reported in ``schedules_unreadable`` without hand-typed figures.
"""

from __future__ import annotations

import tomllib
from decimal import Decimal
from pathlib import Path

import pytest

from budget_pdf.schedules import read_schedules
from budget_pdf.text import read_pages
from haushaltsrecht import get_state_profile

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[4]


@pytest.mark.timeout(240)
def test_archived_schedules_read_all_ten_schedules_and_catch_real_misprints(
    archive: Path,
) -> None:
    """Read every archived plan, supplement, and annual accounts PDF once and prove all ten schedules."""
    malente_dir = REPO_ROOT / "instances" / "malente"
    inst_raw = tomllib.loads((malente_dir / "instance.toml").read_text(encoding="utf-8"))
    state = str(inst_raw["state"])
    by_name = {p.name: p for p in archive.rglob("*.pdf")}

    # Read all 17 archived budget plans, supplementary budgets, and annual accounts once each.
    archive_docs: tuple[tuple[str, str, int], ...] = (
        ("haushaltsplan_2020.pdf", "budget_plan", 2020),
        ("Haushaltsplan_2021.pdf", "budget_plan", 2021),
        ("Haushaltsplan_2022.pdf", "budget_plan", 2022),
        ("Haushaltsplan_2023.pdf", "budget_plan", 2023),
        ("Haushaltsplan_2024.pdf", "budget_plan", 2024),
        ("Haushaltsplan_2025.pdf", "budget_plan", 2025),
        (
            "1._Nachtragshaushaltssatzung_und_1._Nachtragshaushaltsplan_2025.pdf",
            "supplementary_budget",
            2025,
        ),
        ("Haushaltsplan_2026.pdf", "budget_plan", 2026),
        (
            "1._Nachtragshaushaltssatzung_und_1._Nachtragshaushaltsplan_2026_Seite_1-236.pdf",
            "supplementary_budget",
            2026,
        ),
        (
            "1._Nachtragshaushaltssatzung_und_1._Nachtragshaushaltsplan_2026_Seite_237-423.pdf",
            "supplementary_budget",
            2026,
        ),
        ("Jahresabschluss_2019_ohne_Teilrechnungen.pdf", "annual_accounts", 2019),
        ("Jahresabschluss_2020_ohne_Teilrechnungen.pdf", "annual_accounts", 2020),
        ("Jahresabschluss_2021_ohne_Teilrechnungen.pdf", "annual_accounts", 2021),
        ("Jahresabschluss_2022_ohne_Teilrechnungen.pdf", "annual_accounts", 2022),
        ("Jahresabschluss_2023_ohne_Teilrechnungen.pdf", "annual_accounts", 2023),
        ("Jahresabschluss_2024_ohne_Teilrechnungen.pdf", "annual_accounts", 2024),
        ("Jahresabschluss_2025_ohne_Teilrechnungen.pdf", "annual_accounts", 2025),
    )
    profile = get_state_profile(state)
    # Use the production tolerant=True path across all 17 archived documents.
    readings = {
        fname: read_schedules(
            by_name[fname],
            document_kind=kind,
            document_year=yr,
            state=state,
            tolerant=True,
        )
        for fname, kind, yr in archive_docs
    }

    # 1. Budget plan 2026: 5 schedules read cleanly; cash_flow_memo on glyph-repaired pp. 101-102
    # carries no recomputed sums and is listed unreadable (Brief Req. 7 / Review 3 M2).
    r_p26 = readings["Haushaltsplan_2026.pdf"]
    p26_by_key = {t.schedule: t for t in r_p26.tables}
    assert {
        "ve_maturities",
        "loans_nr2",
        "reserves_provisions_nr4",
        "credit_like_nr9",
        "total_debt_nr17",
    } <= set(p26_by_key)
    assert "cash_flow_memo" not in p26_by_key
    assert any(
        u.schedule == "cash_flow_memo" and u.page == 101 and u.page_end == 102
        for u in r_p26.unreadable
    ), r_p26.unreadable
    for k, tbl in p26_by_key.items():
        if k == "credit_like_nr9":
            assert tbl.check_status == "unchecked", f"Plan 2026 {k}: {tbl.check_status}"
        else:
            assert tbl.checks, f"Plan 2026 {k} must have recomputed sum checks"
            assert tbl.check_status in {"exact", "rounding"}, f"Plan 2026 {k}: {tbl.check_status}"

    # 2. 1st Supplement 2026: catches real -4 TEUR roll-forward error in Nr. 4 (row 3.7)
    r_n26 = readings[
        "1._Nachtragshaushaltssatzung_und_1._Nachtragshaushaltsplan_2026_Seite_1-236.pdf"
    ]
    n26_by_key = {t.schedule: t for t in r_n26.tables}
    assert {
        "ve_maturities",
        "loans_nr2",
        "reserves_provisions_nr4",
        "total_debt_nr17",
        "cash_flow_memo",
    } <= set(n26_by_key)
    nr4_n26 = n26_by_key["reserves_provisions_nr4"]
    assert nr4_n26.check_status == "failed"
    lit_chk = next(c for c in nr4_n26.checks if c.subject == "provisions_litigation:rollforward")
    assert lit_chk.status == "failed"
    assert lit_chk.printed_value == Decimal("84000")
    assert lit_chk.computed_value == Decimal("88000")

    # 3. Annual accounts 2025: catches real -30 EUR misprint on Anlage 4.2 Summe >5y
    r_ja25 = readings["Jahresabschluss_2025_ohne_Teilrechnungen.pdf"]
    ja25_by_key = {t.schedule: t for t in r_ja25.tables}
    assert {
        "liabilities_maturity",
        "equity_reserves_5yr",
        "debt_overview_report",
        "third_party_funds_memo",
    } <= set(ja25_by_key)
    liab25 = ja25_by_key["liabilities_maturity"]
    assert liab25.check_status == "failed"
    gt5_chk = next(c for c in liab25.checks if c.subject == "total_liabilities:maturity_gt_5y")
    assert gt5_chk.status == "failed"
    assert gt5_chk.printed_value == Decimal("11958114.32")
    assert gt5_chk.computed_value == Decimal("11958144.32")
    assert ja25_by_key["equity_reserves_5yr"].check_status == "exact"
    assert ja25_by_key["debt_overview_report"].check_status == "exact"
    assert ja25_by_key["third_party_funds_memo"].check_status == "exact"
    assert "cash_flow_memo" in ja25_by_key
    assert ja25_by_key["cash_flow_memo"].is_empty_notice is False
    assert ja25_by_key["cash_flow_memo"].check_status == "unchecked"
    assert ja25_by_key["cash_flow_memo"].empty_notice_text is None
    assert ja25_by_key["cash_flow_memo"].pages == (90,)

    # 4. Plan 2022: unreadable VE page 78 + aligned Nr. 9 leases across Plans 2020-2022
    r_p22 = readings["Haushaltsplan_2022.pdf"]
    assert any(u.schedule == "ve_maturities" and u.page == 78 for u in r_p22.unreadable)
    nr9_22 = next(t for t in r_p22.tables if t.schedule == "credit_like_nr9")
    assert list(dict.fromkeys(r.printed_label for r in nr9_22.rows)) == [
        "Leasing KFZ Skoda Octavia OH-GM49",
        "Leasing KFZ Skoda Octavia OH-GM210",
        "Leasing KFZ Polo Trendline OH-GM41",
    ]
    assert {r.printed_label: r.amount for r in nr9_22.rows if r.fiscal_year == 2021} == {
        "Leasing KFZ Skoda Octavia OH-GM49": Decimal("849.66"),
        "Leasing KFZ Skoda Octavia OH-GM210": Decimal("1021.02"),
        "Leasing KFZ Polo Trendline OH-GM41": Decimal("1556.52"),
    }

    for fname, first_yr in (
        ("haushaltsplan_2020.pdf", 2019),
        ("Haushaltsplan_2021.pdf", 2020),
    ):
        r_p = readings[fname]
        nr9 = next(t for t in r_p.tables if t.schedule == "credit_like_nr9")
        assert list(dict.fromkeys(r.printed_label for r in nr9.rows)) == [
            "Leasing KFZ Skoda Octavia",
            "Leasing KFZ Polo Trendline",
        ]
        assert {r.printed_label: r.amount for r in nr9.rows if r.fiscal_year == first_yr} == {
            "Leasing KFZ Skoda Octavia": Decimal("1699.32"),
            "Leasing KFZ Polo Trendline": Decimal("1556.52"),
        }

    # 5. Annual accounts 2021 via production read_tables path (kind & year inferred, matching CLI):
    # coded-font schedules point into their coded section blocks (annex >= p. 9, report >= p. 55).
    from budget_pdf.plans import read_tables

    full_ja21 = read_tables(
        read_pages(by_name["Jahresabschluss_2021_ohne_Teilrechnungen.pdf"]),
        profile=profile,
    )
    assert any(t.schedule == "third_party_funds_memo" for t in full_ja21.schedules)
    ja21_unreadable = {u.schedule: u for u in full_ja21.schedules_unreadable}
    assert {"liabilities_maturity", "equity_reserves_5yr", "debt_overview_report"} <= set(
        ja21_unreadable
    )
    assert ja21_unreadable["liabilities_maturity"].page >= 9
    assert ja21_unreadable["equity_reserves_5yr"].page >= 55
    assert ja21_unreadable["debt_overview_report"].page >= 55
    r_ja21 = readings["Jahresabschluss_2021_ohne_Teilrechnungen.pdf"]
    assert [(u.schedule, u.page) for u in r_ja21.unreadable] == [
        (u.schedule, u.page) for u in full_ja21.schedules_unreadable
    ]

    # 6. Annual accounts 2022: unlabelled T€ debt overview rescales via explicit annex and reads Abweichung
    r_ja22 = readings["Jahresabschluss_2022_ohne_Teilrechnungen.pdf"]
    debt22 = next(t for t in r_ja22.tables if t.schedule == "debt_overview_report")
    assert debt22.unit_eur == 1000
    assert debt22.check_status in {"exact", "rounding"}
    tot22 = next(
        r
        for r in debt22.rows
        if r.row_key == "total_liabilities"
        and r.column_meaning == "stock_at_date"
        and r.as_of_date == "2022-12-31"
    )
    assert tot22.amount == Decimal("20974000")
    chg22 = next(
        r for r in debt22.rows if r.row_key == "total_liabilities" and r.column_meaning == "change"
    )
    assert chg22.amount == Decimal("2416000")

    # Finding 2: JA 2022 equity table reads all 5 rows (including wrapped labels and total)
    eq22 = next(t for t in r_ja22.tables if t.schedule == "equity_reserves_5yr")
    assert {r.row_key for r in eq22.rows} == {
        "general_reserve",
        "result_reserve",
        "carried_forward_deficit",
        "annual_result",
        "equity_total",
    }
    assert eq22.check_status == "exact"
    assert any(c.check_kind == "vertical_sum" for c in eq22.checks)

    # 7. Coverage across ALL 17 archived documents: expected schedule counts, no missing totals,
    # no `exact` status without a check, and all 6 third-party opening != prior-closing breaks.
    from collections import Counter

    read_counts: Counter[str] = Counter()
    unreadable_counts: Counter[str] = Counter()
    failed_sums: set[tuple[str, int, str, str]] = set()
    printed_labels: dict[tuple[str, str], set[str | None]] = {}
    tp_opening_by_yr: dict[int, Decimal] = {}
    tp_closing_by_yr: dict[int, Decimal] = {}

    # Every non-empty table of a sum-checked schedule must produce >= 1 check (never `unchecked`).
    sum_checked_schedules = {
        "loans_nr2",
        "total_debt_nr17",
        "liabilities_maturity",
        "ve_maturities",
        "reserves_provisions_nr4",
        "equity_reserves_5yr",
        "debt_overview_report",
        "third_party_funds_memo",
    }

    for fname, kind, yr in archive_docs:
        reading = readings[fname]
        for u in reading.unreadable:
            unreadable_counts[u.schedule] += 1
        for tbl in reading.tables:
            read_counts[tbl.schedule] += 1
            failed_sums |= {
                (kind, yr, tbl.schedule, c.subject) for c in tbl.checks if c.status == "failed"
            }
            for row in tbl.rows:
                printed_labels.setdefault((tbl.schedule, row.row_key), set()).add(row.printed_label)
            if tbl.schedule in sum_checked_schedules and not tbl.is_empty_notice:
                assert tbl.checks, f"{fname} {tbl.schedule}: expected sum checks, got 0"
                assert tbl.check_status in {"exact", "rounding", "failed"}, (
                    f"{fname} {tbl.schedule}: unexpected status={tbl.check_status}"
                )
            elif not tbl.checks and not tbl.is_empty_notice and tbl.check_status != "incomplete":
                assert tbl.check_status == "unchecked", (
                    f"{fname} {tbl.schedule}: 0 checks but status={tbl.check_status}"
                )
            if tbl.schedule == "third_party_funds_memo" and kind == "annual_accounts":
                for row in tbl.rows:
                    if row.row_key == "third_party_opening":
                        tp_opening_by_yr[yr] = row.amount
                    elif row.row_key == "third_party_closing":
                        tp_closing_by_yr[yr] = row.amount
            if tbl.is_empty_notice or not tbl.rows:
                continue
            form = profile.schedule_form(tbl.schedule)
            present_keys = {r.row_key for r in tbl.rows}
            expected_totals = {rule.total_key for rule in form.sum_rules if rule.total_key != "*"}
            missing_totals = sorted(expected_totals - present_keys)
            assert not missing_totals, (
                f"{fname} {tbl.schedule} p.{tbl.pages}: missing sum-rule totals "
                f"{missing_totals} (status={tbl.check_status})"
            )

    # Every sum that fails is a misprint of the document, checked against the page. A new one is
    # a fault of the reader until somebody has looked.
    assert failed_sums == {
        (
            "supplementary_budget",
            2026,
            "reserves_provisions_nr4",
            "provisions_litigation:rollforward",
        ),
        ("supplementary_budget", 2026, "reserves_provisions_nr4", "provisions_total:rollforward"),
        ("annual_accounts", 2023, "liabilities_maturity", "total_liabilities:horizontal"),
        ("annual_accounts", 2023, "liabilities_maturity", "total_liabilities:maturity_lt_1y"),
        ("annual_accounts", 2023, "liabilities_maturity", "total_liabilities:maturity_1_5y"),
        ("annual_accounts", 2023, "liabilities_maturity", "total_liabilities:maturity_gt_5y"),
        ("annual_accounts", 2024, "liabilities_maturity", "investment_loans_private:horizontal"),
        ("annual_accounts", 2024, "liabilities_maturity", "investment_loans:maturity_gt_5y"),
        ("annual_accounts", 2024, "liabilities_maturity", "total_liabilities:opening_stock"),
        ("annual_accounts", 2025, "liabilities_maturity", "total_liabilities:horizontal"),
        ("annual_accounts", 2025, "liabilities_maturity", "total_liabilities:maturity_gt_5y"),
    }
    for (schedule, row_key), labels in printed_labels.items():
        assert not any(
            text and (text.endswith((" von", "*")) or text == "bis") for text in labels
        ), (
            schedule,
            row_key,
            labels,
        )
    assert printed_labels["reserves_provisions_nr4", "provisions_pensions"] == {
        "3.1 Pensionsrückstellungen"
    }

    assert read_counts["loans_nr2"] == 9
    assert read_counts["total_debt_nr17"] == 8
    assert read_counts["credit_like_nr9"] == 7
    assert read_counts["ve_maturities"] == 7 and unreadable_counts["ve_maturities"] == 2
    assert read_counts["reserves_provisions_nr4"] == 8
    assert (
        read_counts["liabilities_maturity"] == 4 and unreadable_counts["liabilities_maturity"] == 3
    )
    assert read_counts["equity_reserves_5yr"] == 4 and unreadable_counts["equity_reserves_5yr"] == 3
    assert (
        read_counts["debt_overview_report"] == 4 and unreadable_counts["debt_overview_report"] == 3
    )
    assert read_counts["third_party_funds_memo"] == 7
    assert sum(read_counts.values()) == 73
    assert sum(unreadable_counts.values()) == 12
    assert unreadable_counts["cash_flow_memo"] == 1

    tp_breaks = [
        yr
        for yr in range(2020, 2026)
        if abs(tp_opening_by_yr[yr] - tp_closing_by_yr[yr - 1]) > Decimal("0.02")
    ]
    assert len(tp_breaks) == 6, (tp_opening_by_yr, tp_closing_by_yr)

    # Finding 3 & Review 3 L7: printed labels on real Plan 2026 Nr. 2, Nr. 4, Nr. 17, 1. Nachtrag 2026 VE, and JA 2025 Annex 4.2
    nr2_labels = {r.row_key: r.printed_label for r in p26_by_key["loans_nr2"].rows}
    assert nr2_labels["loans_closing"] is not None
    assert "Stand am" in nr2_labels["loans_closing"] and "31.12." in nr2_labels["loans_closing"]
    assert nr2_labels["loans_per_resident_printed"] is not None
    assert "EUR / Ew." in nr2_labels["loans_per_resident_printed"]
    for lbl in nr2_labels.values():
        assert lbl is None or (
            "TEUR" not in lbl and "Entwicklung" not in lbl and "Verbindlichkeiten" not in lbl
        ), nr2_labels

    nr4_p26_labels = {
        r.row_key: r.printed_label for r in p26_by_key["reserves_provisions_nr4"].rows
    }
    assert nr4_p26_labels["provisions_outstanding_invoices"] is not None
    assert "Rückstellungen für" in nr4_p26_labels["provisions_outstanding_invoices"]
    assert "bekannt ist" in nr4_p26_labels["provisions_outstanding_invoices"]

    ve_n26_labels = {r.row_key: r.printed_label for r in n26_by_key["ve_maturities"].rows}
    assert ve_n26_labels["memo_planned_borrowing"] is not None
    assert "Kreditaufnahmen (ohne Umschuldungskredite)" in ve_n26_labels["memo_planned_borrowing"]

    nr17_labels = {r.row_key: r.printed_label for r in p26_by_key["total_debt_nr17"].rows}
    assert nr17_labels["total_debt_i"] == "Gesamt I (Summe Zeilen 1 bis 7)"
    assert nr17_labels["total_debt_ii"] == "Gesamt II (Summe Zeilen 1 bis 7 und 10 bis 12)"
    assert nr17_labels["total_debt_i_per_resident_printed"] is None
    assert nr17_labels["total_debt_ii_per_resident_printed"] is None

    ax25_labels = {r.row_key: r.printed_label for r in ja25_by_key["liabilities_maturity"].rows}
    assert (
        ax25_labels["investment_loans"] is not None
        and "Krediten für Investitionen" in ax25_labels["investment_loans"]
    )
    assert ax25_labels["cash_loans"] is not None and "Kassenkrediten" in ax25_labels["cash_loans"]
    assert (
        ax25_labels["trade_payables"] is not None
        and "Lieferungen und Leistungen" in ax25_labels["trade_payables"]
    )
