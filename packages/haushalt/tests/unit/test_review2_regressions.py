"""Regression tests for review_2 findings H1, M2, M4, L1, and L3."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime

import pytest

from haushalt.answers import (
    AmountRow,
    CorrectionRow,
    DocumentRow,
    PublishedRelease,
    SupplementOverallRow,
    UnitRow,
    get_lens,
    get_original_plan,
    get_plan,
)
from haushalt.caveats import build_caveats_answer
from haushalt.instance import Amend, CorrectionsError
from haushalt.statement_checks import compute_cash_checks
from haushalt.structure import TableRef, match_amends
from haushaltsrecht import SCHLESWIG_HOLSTEIN
from malenter.freeze import ReleaseRow

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 26, 0, 0, tzinfo=UTC)
ARS = "999990000000"


def _amt(
    plan_year: int,
    statement: str,
    unit_slug: str,
    pos: int,
    row_no: int,
    col_no: int,
    kind: str,
    fy: int | None,
    eur: int,
    sha: str,
    page: int = 10,
    *,
    is_total: bool = False,
    supplement: int | None = None,
    replaced_eur: int | None = None,
    replaced_sha: str | None = None,
    replaced_page: int | None = None,
    supplement_derived: str | None = None,
) -> AmountRow:
    return AmountRow(
        ars=ARS,
        plan_year=plan_year,
        statement=statement,
        unit_slug=unit_slug,
        part=1,
        position=pos,
        row_no=row_no,
        item_no=None,
        breakdown=None,
        is_total=is_total,
        account_groups=(),
        label=f"Zeile {row_no}",
        column_no=col_no,
        kind=kind,
        fiscal_year=fy,
        amount_eur=eur,
        check_status="exact",
        document_sha256=sha,
        page=page,
        supplement=supplement,
        replaced_amount_eur=replaced_eur,
        replaced_document_sha256=replaced_sha,
        replaced_page=replaced_page,
        supplement_derived=supplement_derived,
    )


def test_h1_plan_2025_marks_2026_to_2028_original_plan_when_cash_rows_unchanged() -> None:
    """H1: supplemented years come from supplement overall / supplemented cells, not cash cells alone."""
    base_sha = "a" * 64
    supp_sha = "b" * 64
    docs = (
        DocumentRow(
            2025,
            "budget_plan",
            "Haushaltsplan 2025",
            "https://example.invalid/25.pdf",
            base_sha,
            400,
            NOW,
            10,
            0,
        ),
        DocumentRow(
            2025,
            "supplementary_budget",
            "1. Nachtrag 2025",
            "https://example.invalid/n25.pdf",
            supp_sha,
            50,
            NOW,
            4,
            0,
            supplement=1,
        ),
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
    )
    # Plan 2025 cash rows 44/45/48 stayed identical under 1. N 2025 (supplement=None on rows 44/45/48),
    # while investment row 34 changed in 2025 (from supplement overall) and 2026/2027 (upper_sum).
    cols = [
        (4, "result", 2023),
        (5, "plan", 2024),
        (6, "plan", 2025),
        (7, "plan", 2026),
        (8, "plan", 2027),
        (9, "plan", 2028),
    ]
    cash_vals = {
        2023: (100, 1000, 1100),
        2024: (-1_995_417, 1100, -895_417),
        2025: (-2_162_060, -895_417, -3_057_477),
        2026: (-2_474_210, -3_057_477, -5_531_687),
        2027: (-2_062_410, -5_531_687, -7_594_097),
        2028: (-500_000, -7_594_097, -8_094_097),
    }
    amts: list[AmountRow] = []
    for cno, kind, fy in cols:
        chg, opn, cls = cash_vals[fy]
        # Row 34 supplemented in 2025 (verified against overall), 2026/2027 (upper_sum)
        amts.append(
            _amt(
                2025,
                "financial",
                "gesamthaushalt",
                1,
                34,
                cno,
                kind,
                fy,
                4_692_200 if fy == 2025 else 9_000_000,
                supp_sha if fy in (2025, 2026, 2027) else base_sha,
                page=20 if fy == 2025 else 97,
                is_total=True,
                supplement=1 if fy in (2025, 2026, 2027) else None,
                replaced_eur=4_759_800
                if fy == 2025
                else (8_848_500 if fy in (2026, 2027) else None),
                replaced_sha=base_sha if fy in (2025, 2026, 2027) else None,
                replaced_page=97 if fy in (2025, 2026, 2027) else None,
                supplement_derived="upper_sum" if fy in (2026, 2027) else None,
            )
        )
        amts.append(
            _amt(
                2025,
                "financial",
                "gesamthaushalt",
                2,
                44,
                cno,
                kind,
                fy,
                chg,
                base_sha,
                97,
                is_total=True,
            )
        )
        amts.append(
            _amt(2025, "financial", "gesamthaushalt", 3, 45, cno, kind, fy, opn, base_sha, 97)
        )
        amts.append(
            _amt(
                2025,
                "financial",
                "gesamthaushalt",
                4,
                48,
                cno,
                kind,
                fy,
                cls,
                base_sha,
                97,
                is_total=True,
            )
        )

    supp_overall = (
        SupplementOverallRow(
            ARS, 2025, "financial", 1, 34, 4, "plan", 2025, 4_692_200, supp_sha, 20
        ),
        SupplementOverallRow(
            ARS, 2025, "financial", 1, 44, 4, "plan", 2025, -2_162_060, supp_sha, 21
        ),
    )
    rel = PublishedRelease(
        release=ReleaseRow(1, "haushalt", "2026-12-26.1", NOW, "CC-BY-4.0", ARS, "Musterdorf"),
        documents=docs,
        units=units,
        amounts=tuple(amts),
        supplement_overall=supp_overall,
        profile=SCHLESWIG_HOLSTEIN,
    )
    checks = compute_cash_checks(rel)
    assert len(checks) == 1
    cc = checks[0]
    assert cc.status == "partial_original_basis"
    assert cc.rolls_forward is True
    basis_by_yr = {c["fiscal_year"]: c["basis"] for c in cc.columns}
    assert basis_by_yr[2023] == "in_force"
    assert basis_by_yr[2024] == "in_force"
    assert basis_by_yr[2025] == "in_force"
    assert basis_by_yr[2026] == "original_plan"
    assert basis_by_yr[2027] == "original_plan"
    assert basis_by_yr[2028] == "original_plan"
    assert all(c["comparable"] is True for c in cc.columns)

    # The plan as first decided has a cash check of its own: one basis, no year marked.
    with_checks = replace(rel, cash_checks=checks)
    original = get_original_plan(with_checks, ARS, 2025)
    assert original["cash_check"]["status"] == "ok"
    assert {c["basis"] for c in original["cash_check"]["columns"]} == {"in_force"}
    assert get_plan(with_checks, ARS, 2025)["cash_check"]["status"] == "partial_original_basis"
    # A release from before the stored checks stays without one.
    assert "cash_check" not in get_original_plan(rel, ARS, 2025)


def test_m2_plan_headline_flag_ignores_financial_only_short_form_change() -> None:
    """M2: any_short_form_changed on plan pages checks only result headline measures, not financial."""
    base_sha = "c" * 64
    # Plan 2024: result amend moves income 27,211,900 -> 27,161,900 (both 27,2 Mio. € -> NO short-form change),
    # while financial amend moves operating_in 26,553,700 -> 26,503,700 (26,6 -> 26,5 Mio. € -> financial short-form change).
    corrs = (
        CorrectionRow(
            kind="amend",
            unit_slug="gesamthaushalt",
            unit_level="Gesamthaushalt",
            unit_key=None,
            unit_name="Gesamthaushalt",
            statement="result",
            part=1,
            page=85,
            printed_level=None,
            printed_key=None,
            printed_name=None,
            row_no=10,
            item_no=None,
            label="Ordentliche Erträge",
            column_no=6,
            fiscal_year=2024,
            column_kind="plan",
            printed_eur=27_211_900,
            corrected_eur=27_161_900,
            note="Test",
            note_en="Test",
            unit_is_whole_budget=True,
            group_id="g24",
            group_title="Test",
            group_title_en="Test",
            group_reason="Test",
            group_reason_en="Test",
        ),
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
            label="Laufende Einzahlungen",
            column_no=6,
            fiscal_year=2024,
            column_kind="plan",
            printed_eur=26_553_700,
            corrected_eur=26_503_700,
            note="Test",
            note_en="Test",
            unit_is_whole_budget=True,
            group_id="g24",
            group_title="Test",
            group_title_en="Test",
            group_reason="Test",
            group_reason_en="Test",
        ),
    )
    docs = (
        DocumentRow(
            2024,
            "budget_plan",
            "Haushaltsplan 2024",
            "https://example.invalid/24.pdf",
            base_sha,
            300,
            NOW,
            4,
            0,
            corrections=corrs,
        ),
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
        UnitRow(2024, "bg-1101", "Budgetgruppe", "1101", "1.1.1", "Verwaltung", "gesamthaushalt"),
    )
    amts = (
        # Overall result
        _amt(
            2024,
            "result",
            "gesamthaushalt",
            1,
            10,
            6,
            "plan",
            2024,
            27_161_900,
            base_sha,
            85,
            is_total=True,
        ),
        _amt(
            2024,
            "result",
            "gesamthaushalt",
            2,
            17,
            6,
            "plan",
            2024,
            30_151_800,
            base_sha,
            85,
            is_total=True,
        ),
        _amt(
            2024,
            "result",
            "gesamthaushalt",
            3,
            22,
            6,
            "plan",
            2024,
            -3_382_900,
            base_sha,
            85,
            is_total=True,
        ),
        # Leaf result
        _amt(
            2024,
            "result",
            "bg-1101",
            1,
            10,
            6,
            "plan",
            2024,
            27_161_900,
            base_sha,
            101,
            is_total=True,
        ),
        _amt(
            2024,
            "result",
            "bg-1101",
            2,
            18,
            6,
            "plan",
            2024,
            30_151_800,
            base_sha,
            101,
            is_total=True,
        ),
        _amt(
            2024,
            "result",
            "bg-1101",
            3,
            26,
            6,
            "plan",
            2024,
            -3_382_900,
            base_sha,
            101,
            is_total=True,
        ),
        # Overall financial
        _amt(
            2024,
            "financial",
            "gesamthaushalt",
            1,
            9,
            6,
            "plan",
            2024,
            26_503_700,
            base_sha,
            87,
            is_total=True,
        ),
        _amt(
            2024,
            "financial",
            "gesamthaushalt",
            2,
            16,
            6,
            "plan",
            2024,
            28_541_600,
            base_sha,
            87,
            is_total=True,
        ),
        _amt(
            2024,
            "financial",
            "gesamthaushalt",
            3,
            17,
            6,
            "plan",
            2024,
            -2_037_900,
            base_sha,
            87,
            is_total=True,
        ),
        _amt(
            2024,
            "financial",
            "gesamthaushalt",
            4,
            36,
            6,
            "plan",
            2024,
            -2_037_900,
            base_sha,
            87,
            is_total=True,
        ),
        # Leaf financial
        _amt(
            2024,
            "financial",
            "bg-1101",
            1,
            9,
            6,
            "plan",
            2024,
            26_503_700,
            base_sha,
            102,
            is_total=True,
        ),
        _amt(
            2024,
            "financial",
            "bg-1101",
            2,
            16,
            6,
            "plan",
            2024,
            28_541_600,
            base_sha,
            102,
            is_total=True,
        ),
        _amt(
            2024,
            "financial",
            "bg-1101",
            3,
            17,
            6,
            "plan",
            2024,
            -2_037_900,
            base_sha,
            102,
            is_total=True,
        ),
        _amt(
            2024,
            "financial",
            "bg-1101",
            4,
            36,
            6,
            "plan",
            2024,
            -2_037_900,
            base_sha,
            102,
            is_total=True,
        ),
    )
    rel = PublishedRelease(
        release=ReleaseRow(1, "haushalt", "2026-12-26.1", NOW, "CC-BY-4.0", ARS, "Musterdorf"),
        documents=docs,
        units=units,
        amounts=amts,
        profile=SCHLESWIG_HOLSTEIN,
    )
    caveats = build_caveats_answer(rel, ARS)
    plan_24 = next(p for p in caveats["plans"] if p["plan_year"] == 2024)
    root_node = next(n for n in plan_24["lenses"]["task"] if n["id"] == "root")
    col_24 = next(
        c for c in root_node["columns"] if c["fiscal_year"] == 2024 and c["role"] == "plan"
    )
    assert col_24["any_short_form_changed"] is False, (
        "Financial-only short-form change must NOT set any_short_form_changed for result headline pages"
    )
    gh_unit = next(u for u in plan_24["units"] if u["slug"] == "gesamthaushalt")
    gh_col_24 = next(
        c for c in gh_unit["columns"] if c["fiscal_year"] == 2024 and c["role"] == "plan"
    )
    assert gh_col_24["any_short_form_changed"] is False


def test_m4_whole_budget_node_with_printed_financial_plan_keeps_leaf_commitment_column() -> None:
    """M4: gesamthaushalt node with printed overall financial plan keeps summed commitment column."""
    base_sha = "d" * 64
    supp_sha = "e" * 64
    docs = (
        DocumentRow(
            2025,
            "budget_plan",
            "Haushaltsplan 2025",
            "https://example.invalid/25.pdf",
            base_sha,
            400,
            NOW,
            4,
            0,
        ),
        DocumentRow(
            2025,
            "supplementary_budget",
            "1. Nachtrag 2025",
            "https://example.invalid/n25.pdf",
            supp_sha,
            50,
            NOW,
            2,
            0,
            supplement=1,
        ),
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
        UnitRow(2025, "bg-1201", "Budgetgruppe", "1201", "1.1.1", "Bauamt", "gesamthaushalt"),
        UnitRow(2025, "bg-8101", "Budgetgruppe", "8101", "1.2.6", "Feuerwehr", "gesamthaushalt"),
    )
    amts = (
        # Result
        _amt(
            2025,
            "result",
            "gesamthaushalt",
            1,
            10,
            6,
            "plan",
            2025,
            1000,
            base_sha,
            94,
            is_total=True,
        ),
        _amt(
            2025,
            "result",
            "gesamthaushalt",
            2,
            17,
            6,
            "plan",
            2025,
            1000,
            base_sha,
            94,
            is_total=True,
        ),
        _amt(
            2025, "result", "gesamthaushalt", 3, 22, 6, "plan", 2025, 0, base_sha, 94, is_total=True
        ),
        _amt(2025, "result", "bg-1201", 1, 10, 6, "plan", 2025, 600, base_sha, 101, is_total=True),
        _amt(2025, "result", "bg-1201", 2, 18, 6, "plan", 2025, 600, base_sha, 101, is_total=True),
        _amt(2025, "result", "bg-1201", 3, 26, 6, "plan", 2025, 0, base_sha, 101, is_total=True),
        _amt(2025, "result", "bg-8101", 1, 10, 6, "plan", 2025, 400, base_sha, 375, is_total=True),
        _amt(2025, "result", "bg-8101", 2, 18, 6, "plan", 2025, 400, base_sha, 375, is_total=True),
        _amt(2025, "result", "bg-8101", 3, 26, 6, "plan", 2025, 0, base_sha, 375, is_total=True),
        # Printed overall financial plan (NO commitment column!)
        _amt(2025, "financial", "gesamthaushalt", 1, 31, 6, "plan", 2025, 500, base_sha, 96),
        _amt(
            2025,
            "financial",
            "gesamthaushalt",
            2,
            34,
            6,
            "plan",
            2025,
            500,
            base_sha,
            96,
            is_total=True,
        ),
        _amt(
            2025,
            "financial",
            "gesamthaushalt",
            3,
            35,
            6,
            "plan",
            2025,
            -500,
            base_sha,
            96,
            is_total=True,
        ),
        _amt(
            2025,
            "financial",
            "gesamthaushalt",
            4,
            36,
            6,
            "plan",
            2025,
            -500,
            base_sha,
            96,
            is_total=True,
        ),
        # Leaves WITH commitment column (col 7) updated by supplement
        _amt(2025, "financial", "bg-1201", 1, 31, 6, "plan", 2025, 300, base_sha, 109),
        _amt(
            2025, "financial", "bg-1201", 2, 34, 6, "plan", 2025, 300, base_sha, 109, is_total=True
        ),
        _amt(
            2025, "financial", "bg-1201", 3, 35, 6, "plan", 2025, -300, base_sha, 109, is_total=True
        ),
        _amt(
            2025, "financial", "bg-1201", 4, 36, 6, "plan", 2025, -300, base_sha, 109, is_total=True
        ),
        _amt(
            2025,
            "financial",
            "bg-1201",
            1,
            31,
            7,
            "commitment",
            None,
            12_151_700,
            supp_sha,
            11,
            supplement=1,
            replaced_eur=12_001_700,
            replaced_sha=base_sha,
            replaced_page=109,
        ),
        _amt(
            2025,
            "financial",
            "bg-1201",
            2,
            34,
            7,
            "commitment",
            None,
            12_151_700,
            supp_sha,
            11,
            is_total=True,
            supplement=1,
            replaced_eur=12_001_700,
            replaced_sha=base_sha,
            replaced_page=109,
        ),
        _amt(
            2025,
            "financial",
            "bg-1201",
            3,
            35,
            7,
            "commitment",
            None,
            -12_151_700,
            supp_sha,
            11,
            is_total=True,
            supplement=1,
            replaced_eur=-12_001_700,
            replaced_sha=base_sha,
            replaced_page=109,
        ),
        _amt(
            2025,
            "financial",
            "bg-1201",
            4,
            36,
            7,
            "commitment",
            None,
            -12_151_700,
            supp_sha,
            11,
            is_total=True,
            supplement=1,
            replaced_eur=-12_001_700,
            replaced_sha=base_sha,
            replaced_page=109,
        ),
        _amt(2025, "financial", "bg-8101", 1, 31, 6, "plan", 2025, 200, base_sha, 378),
        _amt(
            2025, "financial", "bg-8101", 2, 34, 6, "plan", 2025, 200, base_sha, 378, is_total=True
        ),
        _amt(
            2025, "financial", "bg-8101", 3, 35, 6, "plan", 2025, -200, base_sha, 378, is_total=True
        ),
        _amt(
            2025, "financial", "bg-8101", 4, 36, 6, "plan", 2025, -200, base_sha, 378, is_total=True
        ),
        _amt(
            2025,
            "financial",
            "bg-8101",
            1,
            31,
            7,
            "commitment",
            None,
            947_700,
            supp_sha,
            15,
            supplement=1,
            replaced_eur=0,
            replaced_sha=base_sha,
            replaced_page=378,
        ),
        _amt(
            2025,
            "financial",
            "bg-8101",
            2,
            34,
            7,
            "commitment",
            None,
            947_700,
            supp_sha,
            15,
            is_total=True,
            supplement=1,
            replaced_eur=0,
            replaced_sha=base_sha,
            replaced_page=378,
        ),
        _amt(
            2025,
            "financial",
            "bg-8101",
            3,
            35,
            7,
            "commitment",
            None,
            -947_700,
            supp_sha,
            15,
            is_total=True,
            supplement=1,
            replaced_eur=0,
            replaced_sha=base_sha,
            replaced_page=378,
        ),
        _amt(
            2025,
            "financial",
            "bg-8101",
            4,
            36,
            7,
            "commitment",
            None,
            -947_700,
            supp_sha,
            15,
            is_total=True,
            supplement=1,
            replaced_eur=0,
            replaced_sha=base_sha,
            replaced_page=378,
        ),
    )
    rel = PublishedRelease(
        release=ReleaseRow(1, "haushalt", "2026-12-26.1", NOW, "CC-BY-4.0", ARS, "Musterdorf"),
        documents=docs,
        units=units,
        amounts=amts,
        profile=SCHLESWIG_HOLSTEIN,
    )
    dept = get_lens(rel, ARS, 2025, "department")
    gh = next(n for n in dept["nodes"] if n["id"] == "gesamthaushalt")
    comm = next((f for f in gh["financial"] if f["role"] == "commitment"), None)
    assert comm is not None, "gesamthaushalt node lost its commitment column"
    assert comm["investing_out"] == 13_099_400
    assert comm["replaced"]["investing_out"] == 12_001_700
    assert comm["replaced"]["derived"] is True
    assert comm["replaced"]["supplement_page"] is None
    # financial_kinds must align column count with financial (2 columns: plan 2025 + commitment)
    comm_idx = next(i for i, f in enumerate(gh["financial"]) if f["role"] == "commitment")
    row31 = next(k for k in gh["financial_kinds"] if k["row"] == 31)
    assert len(row31["amounts"]) == len(gh["financial"])
    assert row31["amounts"][comm_idx] == 13_099_400
    assert row31["replaced"][comm_idx]["amount_eur"] == 12_001_700
    assert row31["replaced"][comm_idx]["derived"] is True


def test_l1_get_plan_matches_column_basis_by_fiscal_year_and_role() -> None:
    """L1: plan columns[].basis must match cash_check by (fiscal_year, role), not column_no."""
    base_sha = "f" * 64
    docs = (
        DocumentRow(
            2020,
            "budget_plan",
            "Haushaltsplan 2020",
            "https://example.invalid/20.pdf",
            base_sha,
            200,
            NOW,
            2,
            0,
        ),
    )
    units = (
        UnitRow(
            2020,
            "gesamthaushalt",
            "Gesamthaushalt",
            None,
            None,
            "Gesamthaushalt",
            None,
            is_whole_budget=True,
        ),
    )
    # Result plan numbers columns 5..9 for 2019..2023; financial plan numbers 5=2019, 6=2020, 7=VE, 8=2021, 9=2022, 10=2023!
    res_cols = [
        (5, "plan", 2019),
        (6, "plan", 2020),
        (7, "plan", 2021),
        (8, "plan", 2022),
        (9, "plan", 2023),
    ]
    fin_cols = [
        (5, "plan", 2019),
        (6, "plan", 2020),
        (8, "plan", 2021),
        (9, "plan", 2022),
        (10, "plan", 2023),
    ]
    amts: list[AmountRow] = []
    for cno, kind, fy in res_cols:
        amts.append(
            _amt(
                2020,
                "result",
                "gesamthaushalt",
                1,
                10,
                cno,
                kind,
                fy,
                1000,
                base_sha,
                92,
                is_total=True,
            )
        )
        amts.append(
            _amt(
                2020,
                "result",
                "gesamthaushalt",
                2,
                17,
                cno,
                kind,
                fy,
                1000,
                base_sha,
                92,
                is_total=True,
            )
        )
        amts.append(
            _amt(
                2020,
                "result",
                "gesamthaushalt",
                3,
                22,
                cno,
                kind,
                fy,
                0,
                base_sha,
                92,
                is_total=True,
            )
        )
    opn = 1000
    for cno, kind, fy in fin_cols:
        amts.append(
            _amt(
                2020,
                "financial",
                "gesamthaushalt",
                1,
                44,
                cno,
                kind,
                fy,
                100,
                base_sha,
                94,
                is_total=True,
            )
        )
        amts.append(
            _amt(2020, "financial", "gesamthaushalt", 2, 45, cno, kind, fy, opn, base_sha, 94)
        )
        amts.append(
            _amt(
                2020,
                "financial",
                "gesamthaushalt",
                3,
                48,
                cno,
                kind,
                fy,
                opn + 100,
                base_sha,
                94,
                is_total=True,
            )
        )
        opn += 100

    rel = PublishedRelease(
        release=ReleaseRow(1, "haushalt", "2026-12-26.1", NOW, "CC-BY-4.0", ARS, "Musterdorf"),
        documents=docs,
        units=units,
        amounts=tuple(amts),
        profile=SCHLESWIG_HOLSTEIN,
    )
    rel = PublishedRelease(
        release=rel.release,
        documents=rel.documents,
        units=rel.units,
        amounts=rel.amounts,
        cash_checks=compute_cash_checks(rel),
        profile=SCHLESWIG_HOLSTEIN,
    )
    plan_ans = get_plan(rel, ARS, 2020)
    want = {c["fiscal_year"]: c["basis"] for c in plan_ans["cash_check"]["columns"]}
    got = {
        c["fiscal_year"]: c.get("basis") for c in plan_ans["columns"] if c["fiscal_year"] in want
    }
    assert got == want


def test_l3_stale_load_missing_overall_financial_tells_operator_to_reload() -> None:
    """L3: unmatched amend targeting Gesamthaushalt financial on a pre-0029 load tells operator to reload."""
    # Loaded plan 2024 has overall RESULT table (Gesamthaushalt) but NO overall FINANCIAL table.
    loaded_tables = (
        TableRef(
            plan_year=2024,
            kind="budget_plan",
            statement="result",
            level="Gesamthaushalt",
            key=None,
            slug="gesamthaushalt",
            pages=(85,),
        ),
    )
    entry = Amend(
        plan_year=2024,
        statement="financial",
        level="Gesamthaushalt",
        key=None,
        slug=None,
        page=87,
        row=5,
        item=None,
        column=6,
        printed=100,
        corrected=50,
        note="Test",
        note_en="Test",
    )
    with pytest.raises(CorrectionsError, match=r"reload"):
        match_amends(loaded_tables, (entry,), overall_level="Gesamthaushalt")
