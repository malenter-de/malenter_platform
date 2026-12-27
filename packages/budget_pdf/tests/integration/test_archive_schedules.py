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

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[4]


@pytest.mark.timeout(180)
def test_archived_schedules_read_all_ten_schedules_and_catch_real_misprints(
    archive: Path,
) -> None:
    """Spot-check representative archived plan, supplement, and annual accounts PDFs."""
    malente_dir = REPO_ROOT / "instances" / "malente"
    inst_raw = tomllib.loads((malente_dir / "instance.toml").read_text(encoding="utf-8"))
    state = str(inst_raw["state"])
    by_name = {p.name: p for p in archive.rglob("*.pdf")}

    # 1. Budget plan 2026: all 6 plan schedules read cleanly
    r_p26 = read_schedules(
        by_name["Haushaltsplan_2026.pdf"],
        document_kind="budget_plan",
        document_year=2026,
        state=state,
    )
    p26_by_key = {t.schedule: t for t in r_p26.tables}
    assert {
        "ve_maturities",
        "loans_nr2",
        "reserves_provisions_nr4",
        "credit_like_nr9",
        "total_debt_nr17",
        "cash_flow_memo",
    } <= set(p26_by_key)
    for k, tbl in p26_by_key.items():
        if tbl.checks:
            assert tbl.check_status in {"exact", "rounding"}, f"Plan 2026 {k}: {tbl.check_status}"
        else:
            assert tbl.check_status == "unchecked", f"Plan 2026 {k}: {tbl.check_status}"

    # 2. 1st Supplement 2026: catches real -4 TEUR roll-forward error in Nr. 4 (row 3.7)
    r_n26 = read_schedules(
        by_name["1._Nachtragshaushaltssatzung_und_1._Nachtragshaushaltsplan_2026_Seite_1-236.pdf"],
        document_kind="supplementary_budget",
        document_year=2026,
        state=state,
    )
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
    r_ja25 = read_schedules(
        by_name["Jahresabschluss_2025_ohne_Teilrechnungen.pdf"],
        document_kind="annual_accounts",
        document_year=2025,
        state=state,
    )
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
    r_p22 = read_schedules(
        by_name["Haushaltsplan_2022.pdf"],
        document_kind="budget_plan",
        document_year=2022,
        state=state,
    )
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

    for fname, plan_yr, first_yr in (
        ("haushaltsplan_2020.pdf", 2020, 2019),
        ("Haushaltsplan_2021.pdf", 2021, 2020),
    ):
        r_p = read_schedules(
            by_name[fname],
            document_kind="budget_plan",
            document_year=plan_yr,
            state=state,
        )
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
    from budget_pdf.text import read_pages
    from haushaltsrecht import get_state_profile

    profile = get_state_profile(state)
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
    r_ja21 = read_schedules(
        by_name["Jahresabschluss_2021_ohne_Teilrechnungen.pdf"],
        document_kind="annual_accounts",
        document_year=2021,
        state=state,
    )
    assert [(u.schedule, u.page) for u in r_ja21.unreadable] == [
        (u.schedule, u.page) for u in full_ja21.schedules_unreadable
    ]

    # 6. Annual accounts 2022: unlabelled T€ debt overview rescales via explicit annex and reads Abweichung
    r_ja22 = read_schedules(
        by_name["Jahresabschluss_2022_ohne_Teilrechnungen.pdf"],
        document_kind="annual_accounts",
        document_year=2022,
        state=state,
    )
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

    # Finding 2: across every archived document checked here, no readable non-empty table
    # silently misses a declared sum-rule total or required row while claiming exact/rounding.
    for doc_label, reading in (
        ("Plan 2026", r_p26),
        ("1. Nachtrag 2026", r_n26),
        ("Plan 2022", r_p22),
        ("JA 2022", r_ja22),
        ("JA 2025", r_ja25),
    ):
        for tbl in reading.tables:
            if tbl.is_empty_notice:
                continue
            form = profile.schedule_form(tbl.schedule)
            present_keys = {r.row_key for r in tbl.rows}
            expected_totals = {rule.total_key for rule in form.sum_rules if rule.total_key != "*"}
            missing_totals = sorted(expected_totals - present_keys)
            assert not missing_totals, (
                f"{doc_label} {tbl.schedule} p.{tbl.pages}: missing sum-rule totals "
                f"{missing_totals} (status={tbl.check_status})"
            )

    # Finding 3: printed labels on real Plan 2026 Nr. 2, Plan 2026 Nr. 17, and JA 2025 Annex 4.2
    nr2_labels = {r.row_key: r.printed_label for r in p26_by_key["loans_nr2"].rows}
    assert nr2_labels["loans_closing"] is not None
    assert "Stand am" in nr2_labels["loans_closing"] and "31.12." in nr2_labels["loans_closing"]
    for lbl in nr2_labels.values():
        assert lbl is None or (
            "TEUR" not in lbl and "Entwicklung" not in lbl and "Verbindlichkeiten" not in lbl
        ), nr2_labels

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
