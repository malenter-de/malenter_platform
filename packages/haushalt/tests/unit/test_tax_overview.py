"""Unit tests for preliminary-report tax overview mapping, verification, reconciliation and API."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

from budget_pdf.plans import Reading
from budget_pdf.tax_overview import (
    TaxOverviewColumn as ParsedTaxOverviewColumn,
)
from budget_pdf.tax_overview import (
    TaxOverviewLine as ParsedTaxOverviewLine,
)
from budget_pdf.tax_overview import (
    TaxOverviewTable,
)
from haushalt.answers import (
    PublishedRelease,
    TaxOverviewCorrectionRow,
    TaxOverviewRow,
    get_tax_overview,
)
from haushalt.freeze import freeze_release, load_contract_validator
from haushalt.instance import (
    CorrectionsError,
    TaxOverviewColumn,
    parse_corrections,
)
from haushalt.release import ReleaseResult, format_release_summary
from haushalt.tax_overview import (
    AccountsSingleAccount,
    LoadedTaxOverviewAmount,
    LoadedTaxOverviewTable,
    map_tax_overviews,
    reconcile_tax_overviews,
)

pytestmark = pytest.mark.unit

ARS = "999990000000"
SHA_2020 = "1" * 64
SHA_2025 = "2" * 64
SHA_2026 = "3" * 64
SHA_SUPP = "4" * 64
SHA_JA24 = "5" * 64


def _make_loaded_table(
    *,
    source_kind: str = "budget_plan",
    source_plan_year: int,
    source_supplement: int | None = None,
    sha: str,
    page: int,
    check_status: str = "exact",
    check_notes: str | None = None,
    footnotes: dict[str, str] | None = None,
    columns: list[tuple[int, str | None, str | None, tuple[str, ...]]],
    rows: list[tuple[str, str, bool, str, dict[int, int]]],
) -> LoadedTaxOverviewTable:
    amounts: list[LoadedTaxOverviewAmount] = []
    for pos, (code, section, is_total, label, vals) in enumerate(rows, start=1):
        for col_pos, (fy, pkind, rkind, marks) in enumerate(columns, start=1):
            if fy not in vals:
                continue
            amounts.append(
                LoadedTaxOverviewAmount(
                    position=pos,
                    line_code=code,
                    section=section,
                    is_total=is_total,
                    label=label,
                    column_pos=col_pos,
                    fiscal_year=fy,
                    printed_kind=pkind,
                    raw_kind=rkind,
                    footnote_marks=marks,
                    amount_eur=vals[fy] * 1000,
                )
            )
    return LoadedTaxOverviewTable(
        source_kind=source_kind,
        source_plan_year=source_plan_year,
        source_supplement=source_supplement,
        document_sha256=sha,
        document_title=f"Doc {source_plan_year}",
        page=page,
        unit_eur=1000,
        check_status=check_status,
        check_notes=check_notes,
        footnotes=footnotes or {},
        amounts=tuple(amounts),
    )


def test_load_corrections_parses_and_validates_tax_overview_column(tmp_path: Path) -> None:
    """``[[tax_overview_column]]`` parses valid entries and rejects invalid or missing fields."""
    import tomllib

    corr_path = tmp_path / "corrections.toml"
    valid_toml = """
[[tax_overview_column]]
plan_year = 2025
page = 28
fiscal_year = 2022
printed_head = "Ergebinis"
corrected_kind = "result"
reason = "Typo in printed column header."
note = "Tippfehler in der Spaltenüberschrift."
note_en = "Typo in column header."

[[tax_overview_column]]
plan_year = 2026
supplement = 1
page = 12
fiscal_year = 2024
printed_head = "Ergebnis"
corrected_kind = "plan"
reason = "Column repeats plan 2024 figures."
note = "Spalte wiederholt den Plan 2024."
note_en = "Column repeats the 2024 plan."
"""
    loaded = parse_corrections(tomllib.loads(valid_toml), corr_path, portal_languages=("de", "en"))
    assert len(loaded) == 2
    first, second = loaded
    assert isinstance(first, TaxOverviewColumn)
    assert isinstance(second, TaxOverviewColumn)
    assert first.supplement is None
    assert first.printed_head == "Ergebinis"
    assert first.corrected_kind == "result"
    assert second.supplement == 1
    assert second.corrected_kind == "plan"

    # Missing note_en fails when English is declared.
    missing_en = """
[[tax_overview_column]]
plan_year = 2025
page = 28
fiscal_year = 2022
printed_head = "Ergebinis"
corrected_kind = "result"
reason = "Typo."
note = "Tippfehler."
"""
    with pytest.raises(CorrectionsError, match="note_en"):
        parse_corrections(tomllib.loads(missing_en), corr_path, portal_languages=("de", "en"))

    # Invalid corrected_kind fails.
    bad_kind = """
[[tax_overview_column]]
plan_year = 2025
page = 28
fiscal_year = 2022
printed_head = "Ergebinis"
corrected_kind = "guess"
reason = "Typo."
note = "Tippfehler."
"""
    with pytest.raises(CorrectionsError, match="corrected_kind"):
        parse_corrections(tomllib.loads(bad_kind), corr_path)

    # Duplicate target fails.
    dup = """
[[tax_overview_column]]
plan_year = 2025
page = 28
fiscal_year = 2022
printed_head = "Ergebinis"
corrected_kind = "result"
reason = "First."
note = "Erste."

[[tax_overview_column]]
plan_year = 2025
page = 28
fiscal_year = 2022
printed_head = "Ergebinis"
corrected_kind = "result"
reason = "Duplicate."
note = "Doppelt."
"""
    with pytest.raises(CorrectionsError, match="duplicate"):
        parse_corrections(tomllib.loads(dup), corr_path)


def test_map_tax_overviews_scales_teur_to_eur_and_checks_totals() -> None:
    """``map_tax_overviews`` scales TEUR amounts to EUR and records check status and footnotes."""
    table = TaxOverviewTable(
        page=12,
        unit_eur=1000,
        columns=[
            ParsedTaxOverviewColumn(
                position=1,
                fiscal_year=2018,
                printed_kind=None,
                raw_kind=None,
                footnote_marks=("1)",),
                centre=300.0,
            ),
            ParsedTaxOverviewColumn(
                position=2,
                fiscal_year=2020,
                printed_kind="plan",
                raw_kind="Plan",
                footnote_marks=(),
                centre=380.0,
            ),
        ],
        lines=[
            ParsedTaxOverviewLine(
                code="grundsteuer_b",
                section="revenue",
                is_total=False,
                label="Grundsteuer B",
                amounts_teur={1: 1500, 2: 1600},
            ),
            ParsedTaxOverviewLine(
                code="summe_allgemeine_deckungsmittel",
                section="revenue",
                is_total=True,
                label="Summe der allgemeinen Deckungsmittel",
                amounts_teur={1: 1500, 2: 1600},
            ),
            ParsedTaxOverviewLine(
                code="kreisumlage",
                section="levy",
                is_total=False,
                label="Kreisumlage",
                amounts_teur={1: 900, 2: 1000},
            ),
            ParsedTaxOverviewLine(
                code="summe_umlagen",
                section="levy",
                is_total=True,
                label="Summe der Umlagen",
                amounts_teur={1: 900, 2: 1000},
            ),
            ParsedTaxOverviewLine(
                code="differenz",
                section="balance",
                is_total=True,
                label="Differenz (Verbleib bei der Gemeinde)",
                amounts_teur={1: 600, 2: 600},
            ),
        ],
        footnotes={"1)": "Zahlen gem. kameralistischem Haushalt"},
    )
    reading = Reading(
        pages=20,
        tables=[],
        tax_overviews=[table],
    )
    mapped = map_tax_overviews(reading)
    assert len(mapped) == 1
    tbl = mapped[0]
    assert tbl.page == 12
    assert tbl.unit_eur == 1000
    assert tbl.check_status == "exact"
    assert tbl.footnotes_json is not None
    assert json.loads(tbl.footnotes_json) == {"1)": "Zahlen gem. kameralistischem Haushalt"}
    gb_2020 = next(
        a for a in tbl.amounts if a.line_code == "grundsteuer_b" and a.fiscal_year == 2020
    )
    assert gb_2020.amount_eur == 1_600_000


def test_reconcile_selection_precedence_and_annual_accounts_override() -> None:
    """Newest verified result wins, accounts override differing printed results, all others kept."""
    plan_2026 = _make_loaded_table(
        source_plan_year=2026,
        sha=SHA_2026,
        page=29,
        columns=[
            (2024, "result", "Ergebnis", ()),
            (2025, "plan", "Plan", ()),
            (2026, "plan", "Plan", ()),
        ],
        rows=[
            (
                "gewerbesteuer",
                "revenue",
                False,
                "Gewerbesteuer",
                {2024: 2143, 2025: 2000, 2026: 2200},
            ),
            (
                "grundsteuer_b",
                "revenue",
                False,
                "Grundsteuer B",
                {2024: 1894, 2025: 2400, 2026: 2450},
            ),
        ],
    )
    supp_2026 = _make_loaded_table(
        source_kind="supplementary_budget",
        source_plan_year=2026,
        source_supplement=1,
        sha=SHA_SUPP,
        page=12,
        columns=[
            (2024, "result", "Ergebnis", ()),  # misprints plan 2024 (1,950 instead of 2,143)!
            (2025, "plan", "Plan", ()),
            (2026, "plan", "Plan", ()),
        ],
        rows=[
            (
                "gewerbesteuer",
                "revenue",
                False,
                "Gewerbesteuer",
                {2024: 1950, 2025: 2000, 2026: 2650},
            ),
            (
                "grundsteuer_b",
                "revenue",
                False,
                "Grundsteuer B",
                {2024: 1894, 2025: 2400, 2026: 2470},
            ),
        ],
    )
    accounts_2024 = {
        2024: {
            "4013000": AccountsSingleAccount(2024, "4013000", 214_349_931, SHA_JA24, 5),
            "4012000": AccountsSingleAccount(2024, "4012000", 189_394_473, SHA_JA24, 5),
        }
    }

    # Case A: WITHOUT corrections.toml — annual accounts catch supp_2026's bad "Ergebnis 2024"
    # and win with precision_eur=1, while supp_2026's 2026 plan beats plan_2026's 2026 plan.
    rec_no_corr = reconcile_tax_overviews(
        [plan_2026, supp_2026],
        accounts_by_year=accounts_2024,
        column_corrections=(),
        ars=ARS,
    )
    assert len(rec_no_corr.accounts_diffs) == 1
    diff = rec_no_corr.accounts_diffs[0]
    assert diff.line_code == "gewerbesteuer"
    assert diff.printed_eur == 1_950_000
    assert diff.accounts_eur == 2_143_499
    assert diff.overridden is True

    gew_2024_rows = [
        r for r in rec_no_corr.rows if r.line_code == "gewerbesteuer" and r.fiscal_year == 2024
    ]
    selected_gew_2024 = [r for r in gew_2024_rows if r.selected]
    assert len(selected_gew_2024) == 1
    assert selected_gew_2024[0].source_kind == "annual_accounts"
    assert selected_gew_2024[0].amount_eur == 2_143_499
    assert selected_gew_2024[0].precision_eur == 1
    # All other observations are kept with selected=False.
    assert len([r for r in gew_2024_rows if not r.selected]) == 2
    assert any(
        c.kind == "accounts_override" and c.line_code == "gewerbesteuer"
        for c in rec_no_corr.corrections
    )

    # 2026 plan: supplement wins over original plan, original plan kept.
    gew_2026_rows = [
        r for r in rec_no_corr.rows if r.line_code == "gewerbesteuer" and r.fiscal_year == 2026
    ]
    sel_2026 = [r for r in gew_2026_rows if r.selected]
    assert len(sel_2026) == 1
    assert sel_2026[0].source_kind == "supplementary_budget"
    assert sel_2026[0].amount_eur == 2_650_000
    assert len([r for r in gew_2026_rows if not r.selected]) == 1

    # Case B: WITH [[tax_overview_column]] reclassifying supp_2026 p.12 col 2024 -> plan:
    # zero accounts diffs, Plan 2026 p.29 result wins for 2024 (within rounding of JA 2024).
    corr = TaxOverviewColumn(
        plan_year=2026,
        supplement=1,
        page=12,
        fiscal_year=2024,
        printed_head="Ergebnis",
        corrected_kind="plan",
        reason="Repeats 2024 plan.",
        note="Spalte 2024 zeigt den Plan 2024.",
        note_en="Column 2024 shows the 2024 plan.",
    )
    rec_with_corr = reconcile_tax_overviews(
        [plan_2026, supp_2026],
        accounts_by_year=accounts_2024,
        column_corrections=(corr,),
        ars=ARS,
    )
    # Every printed "Ergebnis" difference is still reported in accounts_diffs (overridden=False
    # because corrections.toml already reclassified the column as plan).
    assert len(rec_with_corr.accounts_diffs) == 1
    assert rec_with_corr.accounts_diffs[0].overridden is False
    assert len(rec_with_corr.corrections) == 1
    assert rec_with_corr.corrections[0].kind == "column_head"
    assert rec_with_corr.corrections[0].resolved_kind == "plan"

    gew_2024_b = [
        r for r in rec_with_corr.rows if r.line_code == "gewerbesteuer" and r.fiscal_year == 2024
    ]
    sel_b = [r for r in gew_2024_b if r.selected]
    assert len(sel_b) == 1
    assert sel_b[0].source_kind == "budget_plan"
    assert sel_b[0].amount_eur == 2_143_000
    assert sel_b[0].precision_eur == 1000
    other_b = [r for r in gew_2024_b if not r.selected]
    assert len(other_b) == 1
    assert other_b[0].kind == "plan"
    assert other_b[0].source_kind == "supplementary_budget"


def test_reconcile_resolves_incomplete_typo_head_and_rejects_mismatched_correction() -> None:
    """A typo header marked ``incomplete`` is resolved by ``[[tax_overview_column]]``; stale entries fail."""
    plan_2025 = _make_loaded_table(
        source_plan_year=2025,
        sha=SHA_2025,
        page=28,
        check_status="incomplete",
        check_notes="unknown column head 'Ergebinis' for year 2022",
        columns=[
            (2022, None, "Ergebinis", ()),
            (2025, "plan", "Plan", ()),
        ],
        rows=[("grundsteuer_b", "revenue", False, "Grundsteuer B", {2022: 1800, 2025: 2400})],
    )
    # Without correction: skipped.
    rec_skip = reconcile_tax_overviews(
        [plan_2025], accounts_by_year={}, column_corrections=(), ars=ARS
    )
    assert rec_skip.rows == ()
    assert len(rec_skip.skipped_tables) == 1

    # With matching correction: released cleanly.
    good_corr = TaxOverviewColumn(
        plan_year=2025,
        supplement=None,
        page=28,
        fiscal_year=2022,
        printed_head="Ergebinis",
        corrected_kind="result",
        reason="Typo.",
        note="Tippfehler.",
        note_en="Typo.",
    )
    rec_ok = reconcile_tax_overviews(
        [plan_2025], accounts_by_year={}, column_corrections=(good_corr,), ars=ARS
    )
    assert len(rec_ok.rows) == 2
    assert rec_ok.skipped_tables == ()
    r2022 = next(r for r in rec_ok.rows if r.fiscal_year == 2022)
    assert r2022.kind == "result"
    assert r2022.selected is True

    # Mismatched printed_head raises CorrectionsError.
    wrong_head = replace(good_corr, printed_head="Ergebnis")
    with pytest.raises(CorrectionsError, match="printed_head"):
        reconcile_tax_overviews(
            [plan_2025], accounts_by_year={}, column_corrections=(wrong_head,), ars=ARS
        )

    # Unmatched page raises CorrectionsError.
    unmatched = replace(good_corr, page=99)
    with pytest.raises(CorrectionsError, match="matched no loaded"):
        reconcile_tax_overviews(
            [plan_2025], accounts_by_year={}, column_corrections=(unmatched,), ars=ARS
        )


def test_get_tax_overview_contract_cameral_break_and_freeze(
    sample_release: PublishedRelease,
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """``get_tax_overview`` derives cameral break from footnotes, orders lines & others, and validates."""
    ars = sample_release.release.ars
    plan_2020 = _make_loaded_table(
        source_plan_year=2020,
        sha=SHA_2020,
        page=12,
        footnotes={"1)": "Zahlen gem. kameralistischem Haushalt"},
        columns=[
            (2016, None, None, ("1)",)),
            (2018, None, None, ("1)",)),
            (2019, None, None, ()),
        ],
        rows=[
            (
                "grundsteuer_b",
                "revenue",
                False,
                "Grundsteuer B",
                {2016: 1300, 2018: 1400, 2019: 1500},
            ),
            ("kreisumlage", "levy", False, "Kreisumlage", {2016: 3000, 2018: 3100, 2019: 3200}),
        ],
    )
    plan_2026 = _make_loaded_table(
        source_plan_year=2026,
        sha=SHA_2026,
        page=29,
        columns=[(2024, "result", "Ergebnis", ()), (2026, "plan", "Plan", ())],
        rows=[
            ("grundsteuer_b", "revenue", False, "Grundsteuer B", {2024: 1894, 2026: 2450}),
            ("kreisumlage", "levy", False, "Kreisumlage", {2024: 4381, 2026: 4800}),
        ],
    )
    supp_2026 = _make_loaded_table(
        source_kind="supplementary_budget",
        source_plan_year=2026,
        source_supplement=1,
        sha=SHA_SUPP,
        page=12,
        columns=[(2026, "plan", "Plan", ())],
        rows=[
            ("grundsteuer_b", "revenue", False, "Grundsteuer B", {2026: 2470}),
            ("kreisumlage", "levy", False, "Kreisumlage", {2026: 4888}),
        ],
    )
    rec = reconcile_tax_overviews(
        [plan_2020, plan_2026, supp_2026],
        accounts_by_year={},
        column_corrections=(),
        ars=ars,
    )
    to_rows = tuple(
        TaxOverviewRow(
            ars=r.ars,
            line_code=r.line_code,
            section=r.section,
            is_total=r.is_total,
            label=r.label,
            fiscal_year=r.fiscal_year,
            kind=r.kind,
            amount_eur=r.amount_eur,
            precision_eur=r.precision_eur,
            source_kind=r.source_kind,
            source_plan_year=r.source_plan_year,
            source_supplement=r.source_supplement,
            document_sha256=r.document_sha256,
            page=r.page,
            selected=r.selected,
            footnote=r.footnote,
        )
        for r in rec.rows
    )
    corr_rows = (
        TaxOverviewCorrectionRow(
            ars=ars,
            position=1,
            kind="column_head",
            fiscal_year=2024,
            source_plan_year=2026,
            source_supplement=1,
            document_sha256=SHA_SUPP,
            page=12,
            printed_head="Ergebnis",
            resolved_kind="plan",
            line_code=None,
            printed_eur=None,
            accounts_eur=None,
            note="Spalte zeigt Plan 2024.",
            note_en="Column shows 2024 plan.",
        ),
    )
    rel = replace(
        sample_release,
        tax_overview=to_rows,
        tax_overview_corrections=corr_rows,
    )

    payload = get_tax_overview(rel, ars)
    assert payload["years"] == [2016, 2018, 2019, 2024, 2026]
    assert [line["code"] for line in payload["lines"]] == ["grundsteuer_b", "kreisumlage"]

    # Cameral break derived strictly from the 2020 plan footnote before 2019.
    assert len(payload["breaks"]) == 1
    brk = payload["breaks"][0]
    assert brk["before_year"] == 2019
    assert brk["kind"] == "accounting_basis"
    assert brk["document_sha256"] == SHA_2020
    assert brk["page"] == 12
    assert "kameral" in brk["footnote"].lower()

    # 2026 selects supplement, keeps original plan in `others`.
    gb = payload["lines"][0]
    assert gb["account"] == "4012000"
    assert gb["budget_row"] == 1
    v2026 = next(v for v in gb["values"] if v["fiscal_year"] == 2026)
    assert v2026["amount_eur"] == 2_470_000
    assert v2026["source_kind"] == "supplementary_budget"
    assert v2026["supplement"] == 1
    assert len(v2026["others"]) == 1
    assert v2026["others"][0]["amount_eur"] == 2_450_000
    assert v2026["others"][0]["source_kind"] == "budget_plan"

    # Full contract validation via freeze_release.
    validator = load_contract_validator(haushalt_openapi_spec)
    validator.validate("getTaxOverview", f"/v1/budget/{ars}/tax-overview", payload)

    written = freeze_release(rel, tmp_path / "api", spec_path=haushalt_openapi_spec)
    assert any(p.name == "tax-overview.json" for p in written)


def test_format_release_summary_includes_tax_overview_diffs_and_corrections() -> None:
    """Operator release summary prints tax overview counts, corrections and accounts discrepancies."""
    plan_2026 = _make_loaded_table(
        source_plan_year=2026,
        sha=SHA_2026,
        page=29,
        columns=[(2024, "result", "Ergebnis", ())],
        rows=[("gewerbesteuer", "revenue", False, "Gewerbesteuer", {2024: 1950})],
    )
    accounts = {2024: {"4013000": AccountsSingleAccount(2024, "4013000", 214_349_931, SHA_JA24, 5)}}
    rec = reconcile_tax_overviews(
        [plan_2026], accounts_by_year=accounts, column_corrections=(), ars=ARS
    )
    summary = format_release_summary(
        ReleaseResult(
            released=True,
            release_id=1,
            label="2026-12-22.1",
            released_at=datetime(2026, 12, 22, 12, 0, tzinfo=UTC),
            released_by="tester",
            licence="CC-BY-4.0",
            note=None,
            out_dir=None,
            plans=(),
            tax_overview_rows=len(rec.rows),
            tax_overview_corrections=rec.corrections,
            tax_overview_accounts_diffs=rec.accounts_diffs,
        )
    )
    assert "tax overview (§ 6 Abs. 1 Nr. 1 GemHVO):" in summary
    assert "accounts diff (accounts won)" in summary
    assert "gewerbesteuer" in summary
    assert "1950000" in summary
    assert "2143499" in summary
