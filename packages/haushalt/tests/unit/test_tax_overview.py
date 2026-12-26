"""Unit tests for preliminary-report tax overview mapping, verification, reconciliation and API."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path

import pytest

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
from haushalt.schedules import reconcile_schedules
from haushalt.tax_overview import (
    AccountsSingleAccount,
    LoadedTaxOverviewAmount,
    LoadedTaxOverviewTable,
    map_tax_overviews,
    reconcile_tax_overviews,
)
from haushaltsrecht import SCHLESWIG_HOLSTEIN
from malenter.reading import (
    Reading,
    TaxOverviewTable,
)
from malenter.reading import (
    TaxOverviewColumn as ParsedTaxOverviewColumn,
)
from malenter.reading import (
    TaxOverviewLine as ParsedTaxOverviewLine,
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
    loaded = parse_corrections(
        tomllib.loads(valid_toml),
        corr_path,
        portal_languages=("de", "en"),
        profile=SCHLESWIG_HOLSTEIN,
    )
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
        parse_corrections(
            tomllib.loads(missing_en),
            corr_path,
            portal_languages=("de", "en"),
            profile=SCHLESWIG_HOLSTEIN,
        )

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
        parse_corrections(tomllib.loads(bad_kind), corr_path, profile=SCHLESWIG_HOLSTEIN)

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
        parse_corrections(tomllib.loads(dup), corr_path, profile=SCHLESWIG_HOLSTEIN)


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
    mapped = map_tax_overviews(reading, profile=SCHLESWIG_HOLSTEIN)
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
        profile=SCHLESWIG_HOLSTEIN,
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
        profile=SCHLESWIG_HOLSTEIN,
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
        [plan_2025], accounts_by_year={}, column_corrections=(), ars=ARS, profile=SCHLESWIG_HOLSTEIN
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
        [plan_2025],
        accounts_by_year={},
        column_corrections=(good_corr,),
        ars=ARS,
        profile=SCHLESWIG_HOLSTEIN,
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
            [plan_2025],
            accounts_by_year={},
            column_corrections=(wrong_head,),
            ars=ARS,
            profile=SCHLESWIG_HOLSTEIN,
        )

    # Unmatched page raises CorrectionsError.
    unmatched = replace(good_corr, page=99)
    with pytest.raises(CorrectionsError, match="matched no loaded"):
        reconcile_tax_overviews(
            [plan_2025],
            accounts_by_year={},
            column_corrections=(unmatched,),
            ars=ARS,
            profile=SCHLESWIG_HOLSTEIN,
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
        profile=SCHLESWIG_HOLSTEIN,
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
    assert brk["fiscal_year"] == 2019
    assert brk["kind"] == "accounting_basis"
    assert "kameral" in brk["text_de"].lower()
    assert "cameral" in brk["text_en"].lower()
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
        [plan_2026],
        accounts_by_year=accounts,
        column_corrections=(),
        ars=ARS,
        profile=SCHLESWIG_HOLSTEIN,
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


def test_f3_system_test_builder_validates_and_non_empty_sql_roundtrips(
    haushalt_openapi_spec: Path,
    tmp_path: Path,
) -> None:
    """F3: system test synthetic reading builds cleanly and non-empty SQL paths round-trip."""
    import importlib.util

    from haushalt.answers import PublishedRelease, TaxOverviewCorrectionRow, TaxOverviewRow
    from haushalt.load import _insert_tax_overviews, map_reading
    from haushalt.release import (
        _fetch_accounts_single_accounts,
        _fetch_load_tax_overviews,
        _insert_published_tax_overview,
    )
    from malenter.freeze import ReleaseRow

    sys_test_path = Path(__file__).resolve().parents[1] / "system" / "test_tax_overview.py"
    spec = importlib.util.spec_from_file_location("haushalt_sys_tax_overview", sys_test_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    # 1. Synthetic reading builder in the system test must construct a valid Reading.
    reading = mod._synthetic_plan_reading(2026, gb_teur=2400, ku_teur=4800, cameral_year=2018)
    assert len(reading.tables) == 1
    assert len(reading.tax_overviews) == 1

    # 2. The system test's instance/source fixture helper must pass load_instance and load_source.
    helper = getattr(mod, "_write_synthetic_instance", None)
    assert helper is not None, "system test must expose a testable instance/source fixture helper"
    inst_dir, pdf_path, sha, file_bytes = helper(tmp_path)
    from haushalt.instance import load_instance, load_source

    inst = load_instance(inst_dir)
    src = load_source(inst_dir, "haushalt")
    assert src.find_document(pdf_path.name, file_bytes=file_bytes) is not None
    assert inst.area.ars == mod.SYNTHETIC_ARS
    assert len(sha) == 64

    # 3. Round-trip non-empty tax overview rows through the real SQL helpers in load & release.
    mapped = map_reading(reading, profile=SCHLESWIG_HOLSTEIN)
    assert len(mapped.tax_overviews) == 1

    class _FakeCursor:
        def __init__(self) -> None:
            self.to_tables: list[tuple[object, ...]] = []
            self.to_amounts: list[tuple[object, ...]] = []
            self.pub_rows: list[tuple[object, ...]] = []
            self.pub_corrs: list[tuple[object, ...]] = []
            self._rows: list[tuple[object, ...]] = []

        def execute(self, sql: str, params: tuple[object, ...] | None = None) -> _FakeCursor:
            q = " ".join(sql.split())
            if q.startswith("INSERT INTO haushalt.tax_overview_table"):
                assert params is not None
                tid = len(self.to_tables) + 1
                self.to_tables.append((tid, *params))
                self._rows = [(tid,)]
            elif "FROM haushalt.tax_overview_table" in q:
                self._rows = list(self.to_tables)
            elif "FROM haushalt.tax_overview_amount" in q:
                self._rows = list(self.to_amounts)
            elif "FROM haushalt.plan_table pt" in q and "l.item_no IS NOT NULL" in q:
                # Simulate released annual accounts single-account row (load_id=99, item 4012000).
                self._rows = [(99, "4012000", 230_010_000, 2_300_100, 5)]
            else:
                msg = f"Unexpected SQL in fake cursor: {q}"
                raise AssertionError(msg)
            return self

        def executemany(self, sql: str, seq: list[tuple[object, ...]]) -> None:
            q = " ".join(sql.split())
            if q.startswith("INSERT INTO haushalt.tax_overview_amount"):
                self.to_amounts.extend(seq)
            elif q.startswith("INSERT INTO published.haushalt_tax_overview ("):
                self.pub_rows.extend(seq)
            elif q.startswith("INSERT INTO published.haushalt_tax_overview_correction"):
                self.pub_corrs.extend(seq)
            else:
                msg = f"Unexpected executemany SQL: {q}"
                raise AssertionError(msg)

        def fetchone(self) -> tuple[object, ...] | None:
            return self._rows[0] if self._rows else None

        def fetchall(self) -> list[tuple[object, ...]]:
            return list(self._rows)

    cur = _FakeCursor()
    _insert_tax_overviews(cur, 10, mapped.tax_overviews)  # type: ignore[arg-type]
    assert len(cur.to_tables) == 1
    assert len(cur.to_amounts) == 10  # 5 lines * 2 columns

    loaded_tables = _fetch_load_tax_overviews(
        cur,  # type: ignore[arg-type]
        [(10, "budget_plan", 2026, None, sha, "Haushaltsplan 2026")],
    )
    assert len(loaded_tables) == 1
    assert len(loaded_tables[0].amounts) == 10

    accounts_items = _fetch_accounts_single_accounts(
        cur,  # type: ignore[arg-type]
        [(99, 2018, SHA_JA24)],
    )
    assert accounts_items[2018]["4012000"].amount_cents == 230_010_000

    rec = reconcile_tax_overviews(
        loaded_tables,
        accounts_by_year=accounts_items,
        column_corrections=(),
        ars=inst.area.ars,
        profile=SCHLESWIG_HOLSTEIN,
    )
    _insert_published_tax_overview(
        cur,  # type: ignore[arg-type]
        release_id=1,
        ars=inst.area.ars,
        rows=rec.rows,
        corrections=rec.corrections,
    )
    assert len(cur.pub_rows) == len(rec.rows)

    # Verify frozen JSON built from the inserted published rows validates against OpenAPI.
    pub_rel = PublishedRelease(
        release=ReleaseRow(
            release_id=1,
            dataset_id="haushalt",
            label="2026-12-22.1",
            released_at=datetime(2026, 12, 22, 12, 0, tzinfo=UTC),
            licence="CC-BY-4.0",
            ars=inst.area.ars,
            area_name=inst.area.name,
            note=None,
        ),
        documents=(),
        units=(),
        amounts=(),
        tax_overview=tuple(
            TaxOverviewRow(
                ars=str(r[1]),
                line_code=str(r[3]),
                section=str(r[4]),
                is_total=bool(r[5]),
                label=str(r[6]),
                fiscal_year=int(r[7]),  # type: ignore[arg-type]
                kind=str(r[8]),
                amount_eur=int(r[9]),  # type: ignore[arg-type]
                precision_eur=int(r[10]),  # type: ignore[arg-type]
                source_kind=str(r[11]),
                source_plan_year=int(r[12]),  # type: ignore[arg-type]
                source_supplement=None if r[13] is None else int(r[13]),  # type: ignore[arg-type]
                document_sha256=None if r[14] is None else str(r[14]),
                page=None if r[15] is None else int(r[15]),  # type: ignore[arg-type]
                selected=bool(r[16]),
                footnote=None if r[17] is None else str(r[17]),
            )
            for r in cur.pub_rows
        ),
        tax_overview_corrections=tuple(
            TaxOverviewCorrectionRow(
                ars=str(c[1]),
                position=int(c[2]),  # type: ignore[arg-type]
                kind=str(c[3]),
                fiscal_year=int(c[4]),  # type: ignore[arg-type]
                source_plan_year=int(c[5]),  # type: ignore[arg-type]
                source_supplement=None if c[6] is None else int(c[6]),  # type: ignore[arg-type]
                document_sha256=str(c[7]),
                page=int(c[8]),  # type: ignore[arg-type]
                printed_head=None if c[9] is None else str(c[9]),
                resolved_kind=str(c[10]),
                line_code=None if c[11] is None else str(c[11]),
                printed_eur=None if c[12] is None else int(c[12]),  # type: ignore[arg-type]
                accounts_eur=None if c[13] is None else int(c[13]),  # type: ignore[arg-type]
                note=str(c[14]),
                note_en=None if c[15] is None else str(c[15]),
            )
            for c in cur.pub_corrs
        ),
        profile=SCHLESWIG_HOLSTEIN,
        schedule_checks=reconcile_schedules((), profile=SCHLESWIG_HOLSTEIN).checks,
    )
    written = freeze_release(pub_rel, tmp_path / "api", spec_path=haushalt_openapi_spec)
    to_json = tmp_path / "api" / f"v1/budget/{inst.area.ars}/tax-overview.json"
    assert to_json in written
    payload = json.loads(to_json.read_text(encoding="utf-8"))
    assert payload["years"] == [2018, 2026]
    assert payload["breaks"][0]["fiscal_year"] == 2019


def test_f4_unloaded_or_held_back_document_does_not_abort_release() -> None:
    """F4: ``[[tax_overview_column]]`` for a missing/held-back document must not abort release."""
    plan_2026 = _make_loaded_table(
        source_plan_year=2026,
        sha=SHA_2026,
        page=29,
        columns=[(2024, "result", "Ergebnis", ()), (2026, "plan", "Plan", ())],
        rows=[("gewerbesteuer", "revenue", False, "Gewerbesteuer", {2024: 2143, 2026: 2200})],
    )
    corr_supp_held_back = TaxOverviewColumn(
        plan_year=2026,
        supplement=1,
        page=12,
        fiscal_year=2024,
        printed_head="Ergebnis",
        corrected_kind="plan",
        reason="Repeats 2024 plan.",
        note="Spalte 2024 zeigt Plan 2024.",
        note_en="Column 2024 shows 2024 plan.",
    )
    corr_plan_2025_unloaded = TaxOverviewColumn(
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

    rec = reconcile_tax_overviews(
        [plan_2026],
        accounts_by_year={},
        column_corrections=(corr_supp_held_back, corr_plan_2025_unloaded),
        ars=ARS,
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert len(rec.rows) == 2
    unapplied = getattr(rec, "unapplied_corrections", ())
    assert len(unapplied) == 2


def test_f5_older_plan_error_does_not_displace_newer_verified_result_and_cell_entry_parses(
    tmp_path: Path,
) -> None:
    """F5: newer verified result beats older plan error (accounts do not override newer clean plan)."""
    import tomllib

    sha_2021 = "6" * 64
    sha_2023 = "7" * 64
    sha_ja19 = "8" * 64
    plan_2021 = _make_loaded_table(
        source_plan_year=2021,
        sha=sha_2021,
        page=15,
        columns=[(2019, None, None, ())],
        rows=[
            ("grundsteuer_b", "revenue", False, "Grundsteuer B", {2019: 1828}),
            ("gewerbesteuerumlage", "levy", False, "Gewerbesteuerumlage", {2019: 275}),
        ],
    )
    plan_2023 = _make_loaded_table(
        source_plan_year=2023,
        sha=sha_2023,
        page=24,
        columns=[(2019, "result", "Ergebnis", ())],
        rows=[
            ("grundsteuer_b", "revenue", False, "Grundsteuer B", {2019: 1828}),
            ("gewerbesteuerumlage", "levy", False, "Gewerbesteuerumlage", {2019: 264}),
        ],
    )
    accounts_2019 = {
        2019: {
            "4012000": AccountsSingleAccount(2019, "4012000", 182_781_708, sha_ja19, 5),
            "5341000": AccountsSingleAccount(2019, "5341000", 26_359_700, sha_ja19, 8),
        }
    }

    rec = reconcile_tax_overviews(
        [plan_2021, plan_2023],
        accounts_by_year=accounts_2019,
        column_corrections=(),
        ars=ARS,
        profile=SCHLESWIG_HOLSTEIN,
    )
    # Plan 2023 (newest verified result, 264 TEUR within 403 EUR of JA 2019) must win!
    gew_2019_sel = [
        r
        for r in rec.rows
        if r.line_code == "gewerbesteuerumlage" and r.fiscal_year == 2019 and r.selected
    ]
    assert len(gew_2019_sel) == 1
    assert gew_2019_sel[0].source_kind == "budget_plan"
    assert gew_2019_sel[0].source_plan_year == 2023
    assert gew_2019_sel[0].amount_eur == 264_000
    assert gew_2019_sel[0].precision_eur == 1000
    # Old Plan 2021 discrepancy is still reported in accounts_diffs.
    assert any(
        d.source_plan_year == 2021
        and d.line_code == "gewerbesteuerumlage"
        and d.printed_eur == 275_000
        for d in rec.accounts_diffs
    )

    # Visible single-cell entry [[tax_overview_cell]] parses in corrections.toml.
    cell_toml = """
[[tax_overview_cell]]
plan_year = 2021
page = 15
fiscal_year = 2019
line_code = "gewerbesteuerumlage"
printed_eur = 275000
accounts_eur = 263597
reason = "Plan 2021 prints 275 TEUR (plan 2020 figure); JA 2019 reports 263,597 EUR and Plan 2023 prints 264 TEUR."
note = "Der Haushaltsplan 2021 druckt für die Gewerbesteuerumlage 2019 275.000 EUR; der Jahresabschluss 2019 weist 263.597 EUR aus."
note_en = "Budget plan 2021 prints €275,000 for the 2019 trade tax levy; the 2019 annual accounts report €263,597."
"""
    parsed = parse_corrections(
        tomllib.loads(cell_toml),
        tmp_path / "corrections.toml",
        portal_languages=("de", "en"),
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert len(parsed) == 1


def test_f7_uncompared_result_lines_are_reported() -> None:
    """F7: result lines without a mapped or present annual-accounts item are reported."""
    plan_2023 = _make_loaded_table(
        source_plan_year=2023,
        sha=SHA_2026,
        page=24,
        columns=[(2019, "result", "Ergebnis", ())],
        rows=[
            ("grundsteuer_b", "revenue", False, "Grundsteuer B", {2019: 1828}),
            (
                "schluesselzuweisungen_15_fag",
                "revenue",
                False,
                "Schlüsselzuweisungen § 15 FAG",
                {2019: 202},
            ),
            (
                "sonstige_finanzzuweisungen",
                "revenue",
                False,
                "Sonstige allgemeine Finanzzuweisungen",
                {2019: 91},
            ),
        ],
    )
    accounts_2019 = {
        2019: {"4012000": AccountsSingleAccount(2019, "4012000", 182_781_708, SHA_JA24, 5)}
    }
    rec = reconcile_tax_overviews(
        [plan_2023],
        accounts_by_year=accounts_2019,
        column_corrections=(),
        ars=ARS,
        profile=SCHLESWIG_HOLSTEIN,
    )
    uncompared = getattr(rec, "uncompared_lines", ())
    codes = {u.line_code for u in uncompared}
    assert "schluesselzuweisungen_15_fag" in codes
    assert "sonstige_finanzzuweisungen" in codes


def test_f8_unreadable_tax_overview_pages_reported_on_load() -> None:
    """F8: unreadable (scanned) tax-overview pages are carried on MappedReading and LoadResult summary."""
    from haushalt.__main__ import format_summary
    from haushalt.load import LoadResult, map_reading

    reading = Reading(
        pages=20,
        tables=[],
        tax_overviews=[],
        tax_overview_unreadable=[(15, "page 15: scanned image")],
    )
    mapped = map_reading(reading, profile=SCHLESWIG_HOLSTEIN)
    assert getattr(mapped, "tax_overview_unreadable", ()) == ((15, "page 15: scanned image"),)

    res = LoadResult(
        load_id=1,
        area_id=1,
        source_id="haushalt",
        document_id=1,
        units=0,
        tables=0,
        lines=0,
        amounts=0,
        statuses={"exact": 0, "rounding": 0, "failed": 0, "incomplete": 0},
        tax_overview_tables=0,
    )
    # LoadResult should accept and format unreadable tax-overview pages.
    assert hasattr(res, "tax_overview_unreadable")
    summary = format_summary(
        replace(res, tax_overview_unreadable=((15, "page 15: scanned image"),))
    )  # type: ignore[call-arg]
    assert "page 15" in summary


def test_f11_classified_unlabeled_columns_reported_in_summary() -> None:
    """F11: unlabeled columns classified as result/plan are recorded and listed in summary."""
    plan_2020 = _make_loaded_table(
        source_plan_year=2020,
        sha=SHA_2020,
        page=12,
        columns=[(2018, None, None, ()), (2020, None, None, ())],
        rows=[("grundsteuer_b", "revenue", False, "Grundsteuer B", {2018: 1400, 2020: 1600})],
    )
    rec = reconcile_tax_overviews(
        [plan_2020], accounts_by_year={}, column_corrections=(), ars=ARS, profile=SCHLESWIG_HOLSTEIN
    )
    classified = getattr(rec, "classified_unlabeled", ())
    assert (2020, None, 12, 2018, "result") in classified
    assert (2020, None, 12, 2020, "plan") in classified


def test_r2_m4_accounts_override_updates_section_totals_and_balance() -> None:
    """M4: when annual accounts override a single line, selected totals & balance stay consistent."""
    supp_2026 = _make_loaded_table(
        source_kind="supplementary_budget",
        source_plan_year=2026,
        source_supplement=1,
        sha=SHA_SUPP,
        page=12,
        columns=[(2024, "result", "Ergebnis", ())],
        rows=[
            ("grundsteuer_b", "revenue", False, "Grundsteuer B", {2024: 1894}),
            ("gewerbesteuer", "revenue", False, "Gewerbesteuer", {2024: 1950}),
            (
                "summe_allgemeine_deckungsmittel",
                "revenue",
                True,
                "Summe der allgemeinen Deckungsmittel",
                {2024: 3844},
            ),
            ("kreisumlage", "levy", False, "Kreisumlage", {2024: 4381}),
            ("summe_umlagen", "levy", True, "Summe der Umlagen", {2024: 4381}),
            (
                "differenz",
                "balance",
                True,
                "Differenz (Verbleib bei der Gemeinde)",
                {2024: -537},
            ),
        ],
    )
    accounts_2024 = {
        2024: {
            "4012000": AccountsSingleAccount(2024, "4012000", 189_380_000, SHA_JA24, 5),
            "4013000": AccountsSingleAccount(2024, "4013000", 214_349_931, SHA_JA24, 5),
            "5372000": AccountsSingleAccount(2024, "5372000", 438_100_000, SHA_JA24, 8),
        }
    }
    rec = reconcile_tax_overviews(
        [supp_2026],
        accounts_by_year=accounts_2024,
        column_corrections=(),
        ars=ARS,
        profile=SCHLESWIG_HOLSTEIN,
    )
    selected_2024 = {r.line_code: r for r in rec.rows if r.fiscal_year == 2024 and r.selected}
    rev_sum = selected_2024["grundsteuer_b"].amount_eur + selected_2024["gewerbesteuer"].amount_eur
    assert selected_2024["summe_allgemeine_deckungsmittel"].amount_eur == rev_sum
    assert (
        selected_2024["differenz"].amount_eur
        == selected_2024["summe_allgemeine_deckungsmittel"].amount_eur
        - selected_2024["summe_umlagen"].amount_eur
    )
    # Misprinted total from supplement stays kept with selected=False.
    kept_totals = [
        r
        for r in rec.rows
        if r.line_code == "summe_allgemeine_deckungsmittel"
        and r.fiscal_year == 2024
        and not r.selected
    ]
    assert any(r.amount_eur == 3_844_000 for r in kept_totals)


def test_r2_l1_stale_cell_correction_and_unlabeled_diff_threshold() -> None:
    """L1: stale [[tax_overview_cell]] fails strictly; missing accounts marks unapplied; >2 diff threshold works."""
    from haushalt.instance import TaxOverviewCell

    plan_2026 = _make_loaded_table(
        source_plan_year=2026,
        sha=SHA_2026,
        page=29,
        columns=[(2024, "result", "Ergebnis", ())],
        rows=[("gewerbesteuer", "revenue", False, "Gewerbesteuer", {2024: 2143})],
    )
    accounts_2024 = {
        2024: {"4013000": AccountsSingleAccount(2024, "4013000", 214_304_700, SHA_JA24, 5)}
    }

    # 1. Stale [[tax_overview_cell]] on a cell that ALREADY agrees with annual accounts MUST fail.
    stale_cell = TaxOverviewCell(
        plan_year=2026,
        page=29,
        fiscal_year=2024,
        line_code="gewerbesteuer",
        printed_eur=2_143_000,
        accounts_eur=9_999_999,
        reason="Stale test.",
        note="Veralteter Eintrag.",
        note_en="Stale entry.",
    )
    with pytest.raises(CorrectionsError):
        reconcile_tax_overviews(
            [plan_2026],
            accounts_by_year=accounts_2024,
            column_corrections=(),
            cell_corrections=(stale_cell,),
            ars=ARS,
            profile=SCHLESWIG_HOLSTEIN,
        )

    # 2. [[tax_overview_cell]] when annual accounts for that year are NOT loaded -> unapplied_corrections.
    rec_no_acct = reconcile_tax_overviews(
        [plan_2026],
        accounts_by_year={},
        column_corrections=(),
        cell_corrections=(stale_cell,),
        ars=ARS,
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert any("tax_overview_cell" in entry for entry in rec_no_acct.unapplied_corrections)

    # 3. Wrong printed_eur fails strictly.
    wrong_printed = replace(stale_cell, printed_eur=1_999_000)
    with pytest.raises(CorrectionsError, match="printed_eur"):
        reconcile_tax_overviews(
            [plan_2026],
            accounts_by_year=accounts_2024,
            column_corrections=(),
            cell_corrections=(wrong_printed,),
            ars=ARS,
            profile=SCHLESWIG_HOLSTEIN,
        )

    # 4. Unlabeled column classification threshold: 2 diffs -> result, 3 diffs -> plan.
    plan_2021_2diffs = _make_loaded_table(
        source_plan_year=2021,
        sha=SHA_2020,
        page=15,
        columns=[(2019, None, None, ())],
        rows=[
            ("grundsteuer_a", "revenue", False, "Grundsteuer A", {2019: 100}),
            ("grundsteuer_b", "revenue", False, "Grundsteuer B", {2019: 999}),  # diff 1
            ("gewerbesteuer", "revenue", False, "Gewerbesteuer", {2019: 999}),  # diff 2
            ("kreisumlage", "levy", False, "Kreisumlage", {2019: 400}),
        ],
    )
    plan_2021_3diffs = _make_loaded_table(
        source_plan_year=2021,
        sha=SHA_2020,
        page=15,
        columns=[(2019, None, None, ())],
        rows=[
            ("grundsteuer_a", "revenue", False, "Grundsteuer A", {2019: 999}),  # diff 1
            ("grundsteuer_b", "revenue", False, "Grundsteuer B", {2019: 999}),  # diff 2
            ("gewerbesteuer", "revenue", False, "Gewerbesteuer", {2019: 999}),  # diff 3
            ("kreisumlage", "levy", False, "Kreisumlage", {2019: 400}),
        ],
    )
    accts_2019 = {
        2019: {
            "4011000": AccountsSingleAccount(2019, "4011000", 10_000_000, SHA_JA24, 5),
            "4012000": AccountsSingleAccount(2019, "4012000", 20_000_000, SHA_JA24, 5),
            "4013000": AccountsSingleAccount(2019, "4013000", 30_000_000, SHA_JA24, 5),
            "5372000": AccountsSingleAccount(2019, "5372000", 40_000_000, SHA_JA24, 8),
        }
    }
    rec_2 = reconcile_tax_overviews(
        [plan_2021_2diffs],
        accounts_by_year=accts_2019,
        column_corrections=(),
        ars=ARS,
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert (2021, None, 15, 2019, "result") in rec_2.classified_unlabeled
    rec_3 = reconcile_tax_overviews(
        [plan_2021_3diffs],
        accounts_by_year=accts_2019,
        column_corrections=(),
        ars=ARS,
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert (2021, None, 15, 2019, "plan") in rec_3.classified_unlabeled


def test_r2_l2_printed_head_required_and_reason_in_manifest_and_summary(tmp_path: Path) -> None:
    """L2: [[tax_overview_column]] requires printed_head; reason appears in manifest and release summary."""
    import tomllib

    # 1. Missing printed_head MUST fail parse_corrections.
    missing_head_toml = """
[[tax_overview_column]]
plan_year = 2025
page = 28
fiscal_year = 2022
corrected_kind = "result"
reason = "Typo on page 28."
note = "Tippfehler."
note_en = "Typo."
"""
    with pytest.raises(CorrectionsError, match="printed_head"):
        parse_corrections(
            tomllib.loads(missing_head_toml),
            tmp_path / "corrections.toml",
            portal_languages=("de", "en"),
            profile=SCHLESWIG_HOLSTEIN,
        )

    # 2. Applied correction carries `reason` in to_manifest_dict() and format_release_summary().
    plan_2025 = _make_loaded_table(
        source_plan_year=2025,
        sha=SHA_2025,
        page=28,
        check_status="incomplete",
        check_notes="unknown column head 'Ergebinis' for year 2022",
        columns=[(2022, None, "Ergebinis", ()), (2025, "plan", "Plan", ())],
        rows=[("grundsteuer_b", "revenue", False, "Grundsteuer B", {2022: 1800, 2025: 2400})],
    )
    corr = TaxOverviewColumn(
        plan_year=2025,
        supplement=None,
        page=28,
        fiscal_year=2022,
        printed_head="Ergebinis",
        corrected_kind="result",
        reason="Verified against JA 2022 single accounts.",
        note="Tippfehler.",
        note_en="Typo.",
    )
    rec = reconcile_tax_overviews(
        [plan_2025],
        accounts_by_year={},
        column_corrections=(corr,),
        ars=ARS,
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert len(rec.corrections) == 1
    manifest_entry = rec.corrections[0].to_manifest_dict()
    assert manifest_entry.get("reason") == "Verified against JA 2022 single accounts."
    summary = format_release_summary(
        ReleaseResult(
            released=True,
            release_id=1,
            label="2026-12-23.1",
            released_at=datetime(2026, 12, 23, 0, 0, tzinfo=UTC),
            released_by="tester",
            licence="CC-BY-4.0",
            note=None,
            out_dir=None,
            plans=(),
            tax_overview_rows=len(rec.rows),
            tax_overview_corrections=rec.corrections,
        )
    )
    assert "Verified against JA 2022 single accounts." in summary


def test_r3_m1_unlabeled_prior_year_column_with_single_exception_is_result() -> None:
    """R3 M1: an unlabeled plan_year - 1 column matching 11 of 12 accounts is a result with 1 diff."""
    line_specs: list[tuple[str, str, str, str, int, int]] = [
        ("grundsteuer_a", "revenue", "Grundsteuer A", "4011000", 100, 10_000_000),
        ("grundsteuer_b", "revenue", "Grundsteuer B", "4012000", 1800, 180_000_000),
        ("gewerbesteuer", "revenue", "Gewerbesteuer", "4013000", 1710, 170_981_900),
        ("einkommensteuer_anteil", "revenue", "Einkommensteuer", "4021000", 4200, 420_000_000),
        ("umsatzsteuer_anteil", "revenue", "Umsatzsteuer", "4022000", 590, 59_000_000),
        ("vergnuegungssteuer", "revenue", "Vergnügungssteuer", "4031000", 150, 15_000_000),
        ("hundesteuer", "revenue", "Hundesteuer", "4032000", 109, 10_900_000),
        ("zweitwohnungssteuer", "revenue", "Zweitwohnungssteuer", "4034000", 315, 31_453_500),
        ("schluesselzuweisungen", "revenue", "Schlüsselzuweisungen", "4111000", 4300, 430_000_000),
        ("familienleistungsausgleich", "revenue", "§ 32 FAG", "4051000", 390, 39_000_000),
        ("kreisumlage", "levy", "Kreisumlage", "5372000", 4070, 407_000_000),
        # The single differing line: printed 275 TEUR vs annual accounts 263,597 EUR.
        ("gewerbesteuerumlage", "levy", "Gewerbesteuerumlage", "5341000", 275, 26_359_700),
    ]
    plan_2020 = _make_loaded_table(
        source_plan_year=2020,
        sha=SHA_2020,
        page=12,
        columns=[(2019, None, None, ())],
        rows=[(code, sec, False, lbl, {2019: teur}) for code, sec, lbl, _, teur, _ in line_specs],
    )
    accts_2019 = {
        2019: {
            acct: AccountsSingleAccount(2019, acct, cents, SHA_JA24, 5)
            for _, _, _, acct, _, cents in line_specs
        }
    }
    rec = reconcile_tax_overviews(
        [plan_2020],
        accounts_by_year=accts_2019,
        column_corrections=(),
        ars=ARS,
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert (2020, None, 12, 2019, "result") in rec.classified_unlabeled
    assert len(rec.accounts_diffs) == 1
    assert rec.accounts_diffs[0].line_code == "gewerbesteuerumlage"
    assert rec.accounts_diffs[0].printed_eur == 275_000
    assert rec.accounts_diffs[0].accounts_eur == 263_597


def test_r3_m1_unlabeled_column_can_be_targeted_in_corrections(tmp_path: Path) -> None:
    """R3 M1: [[tax_overview_column]] with printed_head = '' targets an unlabeled column."""
    import tomllib

    unlabeled_toml = """
[[tax_overview_column]]
plan_year = 2020
page = 12
fiscal_year = 2019
printed_head = ""
corrected_kind = "result"
reason = "Matches 2019 annual accounts on 11 of 12 lines."
note = "Spalte 2019 im Vorbericht 2020 enthält Ergebnisse."
note_en = "Column 2019 in the 2020 preliminary report holds actual results."
"""
    parsed = parse_corrections(
        tomllib.loads(unlabeled_toml),
        tmp_path / "corrections.toml",
        portal_languages=("de", "en"),
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert len(parsed) == 1
    corr = parsed[0]
    assert isinstance(corr, TaxOverviewColumn)
    assert corr.printed_head is None

    plan_2020 = _make_loaded_table(
        source_plan_year=2020,
        sha=SHA_2020,
        page=12,
        columns=[(2019, None, None, ())],
        rows=[("grundsteuer_b", "revenue", False, "Grundsteuer B", {2019: 1800})],
    )
    rec = reconcile_tax_overviews(
        [plan_2020],
        accounts_by_year={},
        column_corrections=(corr,),
        ars=ARS,
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert len(rec.corrections) == 1
    assert rec.corrections[0].printed_head is None
    assert rec.corrections[0].resolved_kind == "result"
    assert rec.rows[0].kind == "result"


def test_r3_m2_malente_2019_trade_tax_levy_notes_state_only_proven_facts() -> None:
    """R3 M2: 2019 trade tax levy entries in corrections.toml never claim 275 was a plan figure."""
    from haushalt.instance import TaxOverviewCell, load_corrections, load_instance

    instance_dir = Path(__file__).resolve().parents[4] / "instances" / "malente"
    instance = load_instance(instance_dir)
    all_corrs = load_corrections(instance_dir, instance=instance)
    levy_cells = [
        c
        for c in all_corrs
        if isinstance(c, TaxOverviewCell)
        and c.fiscal_year == 2019
        and c.line_code == "gewerbesteuerumlage"
    ]
    # Both Plan 2020 p. 12 (M1) and Plan 2021 p. 15 print 275 TEUR for 2019.
    assert {(c.plan_year, c.page) for c in levy_cells} == {(2020, 12), (2021, 15)}
    for entry in levy_cells:
        assert entry.printed_eur == 275_000
        assert entry.accounts_eur == 263_597
        combined = f"{entry.reason}\n{entry.note}\n{entry.note_en or ''}".lower()
        assert "planwert" not in combined
        assert "planned €275" not in combined
        assert "2020 plan figure" not in combined
        assert "275" in combined
        assert "263.597" in entry.note or "263 597" in entry.note
        assert "264" in combined


def test_r3_l1_reviewed_head_typo_with_harmless_rounding_still_releases() -> None:
    """R3 L1: a table with a reviewed head typo AND a 1 TEUR rounding difference is still released."""
    plan_2025 = _make_loaded_table(
        source_plan_year=2025,
        sha=SHA_2025,
        page=28,
        check_status="incomplete",
        check_notes=(
            "unknown column head 'Ergebinis' for year 2022; "
            "line summe_allgemeine_deckungsmittel (2022): printed 2801 TEUR, computed 2800 TEUR"
        ),
        columns=[(2022, None, "Ergebinis", ()), (2025, "plan", "Plan", ())],
        rows=[
            ("grundsteuer_b", "revenue", False, "Grundsteuer B", {2022: 1800, 2025: 2400}),
            ("gewerbesteuer", "revenue", False, "Gewerbesteuer", {2022: 1000, 2025: 2000}),
            (
                "summe_allgemeine_deckungsmittel",
                "revenue",
                True,
                "Summe der allgemeinen Deckungsmittel",
                {2022: 2801, 2025: 4400},
            ),
            ("kreisumlage", "levy", False, "Kreisumlage", {2022: 1000, 2025: 1500}),
            ("summe_umlagen", "levy", True, "Summe der Umlagen", {2022: 1000, 2025: 1500}),
            ("differenz", "balance", True, "Differenz", {2022: 1801, 2025: 2900}),
        ],
    )
    corr = TaxOverviewColumn(
        plan_year=2025,
        supplement=None,
        page=28,
        fiscal_year=2022,
        printed_head="Ergebinis",
        corrected_kind="result",
        reason="Verified against JA 2022.",
        note="Tippfehler.",
        note_en="Typo.",
    )
    rec = reconcile_tax_overviews(
        [plan_2025],
        accounts_by_year={},
        column_corrections=(corr,),
        ars=ARS,
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert rec.skipped_tables == ()
    assert any(
        r.line_code == "grundsteuer_b" and r.fiscal_year == 2022 and r.kind == "result"
        for r in rec.rows
    )


def test_r3_l3_validate_corrections_names_tax_overview_cell_section(tmp_path: Path) -> None:
    """R3 L3: validate_corrections reports tax_overview_cell[0].note_en, not tax_overview_column."""
    from haushalt.instance import (
        AreaConfig,
        InstanceConfig,
        PortalConfig,
        TaxOverviewCell,
        validate_corrections,
    )

    inst = InstanceConfig(
        root=tmp_path,
        area=AreaConfig(level="municipality", ars=ARS, name="Musterdorf"),
        root_levels=("Gesamthaushalt",),
        portal=PortalConfig(languages=("de", "en")),
        state="SH",
        profile=SCHLESWIG_HOLSTEIN,
    )
    cell = TaxOverviewCell(
        plan_year=2021,
        page=15,
        fiscal_year=2019,
        line_code="gewerbesteuerumlage",
        printed_eur=275_000,
        accounts_eur=263_597,
        reason="Printed 275 TEUR vs 263,597 EUR.",
        note="Hinweis.",
        note_en=None,
    )
    with pytest.raises(CorrectionsError, match=r"tax_overview_cell\[0\]\.note_en"):
        validate_corrections((cell,), inst)


def test_r1_f6_unlabeled_column_majority_diffs_is_plan() -> None:
    """R1 F6: an unlabeled column where 2 of 3 compared lines differ from accounts is a plan."""
    sha_ja20 = "f" * 64
    plan_2021 = _make_loaded_table(
        source_plan_year=2021,
        sha=SHA_2025,
        page=15,
        columns=[(2020, None, None, ())],
        rows=[
            ("grundsteuer_b", "revenue", False, "Grundsteuer B", {2020: 1800}),
            ("gewerbesteuer", "revenue", False, "Gewerbesteuer", {2020: 2500}),
            ("hundesteuer", "revenue", False, "Hundesteuer", {2020: 150}),
        ],
    )
    accounts_2020 = {
        2020: {
            "4012000": AccountsSingleAccount(2020, "4012000", 180_010_000, sha_ja20, 4),
            "4013000": AccountsSingleAccount(2020, "4013000", 200_000_000, sha_ja20, 5),
            "4032000": AccountsSingleAccount(2020, "4032000", 110_000_000, sha_ja20, 6),
        }
    }
    rec = reconcile_tax_overviews(
        [plan_2021],
        accounts_by_year=accounts_2020,
        column_corrections=(),
        ars=ARS,
        profile=SCHLESWIG_HOLSTEIN,
    )
    rows_2020 = [r for r in rec.rows if r.fiscal_year == 2020]
    assert rows_2020
    assert all(r.kind == "plan" for r in rows_2020)


def test_r2_m3_series_break_matches_finanzstatistik_required_fields() -> None:
    """R2 M3: haushalt SeriesBreak carries all required properties of finanzstatistik SeriesBreak."""
    import yaml

    repo_root = Path(__file__).resolve().parents[4]
    fs_spec = yaml.safe_load(
        (repo_root / "spec/api/finanzstatistik.openapi.yaml").read_text(encoding="utf-8")
    )
    hh_spec = yaml.safe_load(
        (repo_root / "spec/api/haushalt.openapi.yaml").read_text(encoding="utf-8")
    )
    fs_break = fs_spec["components"]["schemas"]["SeriesBreak"]
    hh_break = hh_spec["components"]["schemas"]["SeriesBreak"]
    required_fs = set(fs_break["required"])
    assert required_fs <= set(hh_break["properties"].keys())
    assert required_fs <= set(hh_break["required"])

    # Runtime break emitted by _derive_tax_overview_breaks must use the same names.
    from haushalt.answers import TaxOverviewRow, _derive_tax_overview_breaks

    row = TaxOverviewRow(
        ars=ARS,
        line_code="grundsteuer_b",
        section="revenue",
        is_total=False,
        label="Grundsteuer B",
        fiscal_year=2018,
        kind="result",
        amount_eur=1_800_000,
        precision_eur=1000,
        source_kind="budget_plan",
        source_plan_year=2020,
        source_supplement=None,
        document_sha256=SHA_2020,
        page=12,
        selected=True,
        footnote="* Werte aus dem kameralen Haushalt",
    )
    breaks = _derive_tax_overview_breaks([row])
    assert len(breaks) == 1
    assert required_fs <= set(breaks[0].keys())
    assert breaks[0]["fiscal_year"] == 2019
    assert "kameral" in breaks[0]["text_de"].lower()
    assert "cameral" in breaks[0]["text_en"].lower()


def test_r2_l3_superseded_cell_correction_is_not_accounts_override() -> None:
    """R2 L3: [[tax_overview_cell]] on a superseded plan must not be published as accounts_override."""
    from haushalt.instance import TaxOverviewCell

    sha_2021 = "6" * 64
    sha_2023 = "7" * 64
    sha_ja19 = "8" * 64
    plan_2021 = _make_loaded_table(
        source_plan_year=2021,
        sha=sha_2021,
        page=15,
        columns=[(2019, None, None, ())],
        rows=[
            ("grundsteuer_b", "revenue", False, "Grundsteuer B", {2019: 1828}),
            ("gewerbesteuerumlage", "levy", False, "Gewerbesteuerumlage", {2019: 275}),
        ],
    )
    plan_2023 = _make_loaded_table(
        source_plan_year=2023,
        sha=sha_2023,
        page=24,
        columns=[(2019, "result", "Ergebnis", ())],
        rows=[
            ("grundsteuer_b", "revenue", False, "Grundsteuer B", {2019: 1828}),
            ("gewerbesteuerumlage", "levy", False, "Gewerbesteuerumlage", {2019: 264}),
        ],
    )
    accounts_2019 = {
        2019: {
            "4012000": AccountsSingleAccount(2019, "4012000", 182_781_708, sha_ja19, 5),
            "5341000": AccountsSingleAccount(2019, "5341000", 26_359_700, sha_ja19, 8),
        }
    }
    cell_corr = TaxOverviewCell(
        plan_year=2021,
        page=15,
        fiscal_year=2019,
        line_code="gewerbesteuerumlage",
        printed_eur=275_000,
        accounts_eur=263_597,
        reason="Plan 2021 p. 15 prints 275 TEUR; JA 2019 reports 263,597 EUR; Plan 2023 prints 264 TEUR.",
        note="Plan 2021 druckt 275.000 EUR; Jahresabschluss 2019 weist 263.597 EUR aus.",
        note_en="Plan 2021 prints €275,000; 2019 annual accounts report €263,597.",
    )
    rec = reconcile_tax_overviews(
        [plan_2021, plan_2023],
        accounts_by_year=accounts_2019,
        column_corrections=(),
        cell_corrections=(cell_corr,),
        ars=ARS,
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert all(not d.overridden for d in rec.accounts_diffs)
    cell_records = [c for c in rec.corrections if c.line_code == "gewerbesteuerumlage"]
    assert len(cell_records) == 1
    assert cell_records[0].kind != "accounts_override"
    assert cell_records[0].kind == "accounts_diff"


def test_recomputed_total_from_multiple_sources_is_marked_calculated_and_cites_sources() -> None:
    """L4: a total recomputed after an accounts override is marked calculated and cites every source."""
    from datetime import UTC, datetime

    import jsonschema
    import yaml

    from haushalt.answers import (
        PublishedRelease,
        ReleaseRow,
        TaxOverviewRow,
        get_tax_overview,
    )

    sha_2021 = "6" * 64
    sha_ja19 = "8" * 64
    plan_2021 = _make_loaded_table(
        source_plan_year=2021,
        sha=sha_2021,
        page=15,
        columns=[(2019, "result", "Ergebnis", ())],
        rows=[
            ("grundsteuer_b", "revenue", False, "Grundsteuer B", {2019: 1828}),
            (
                "summe_allgemeine_deckungsmittel",
                "revenue",
                True,
                "Summe der allgemeinen Deckungsmittel",
                {2019: 1828},
            ),
            ("kreisumlage", "levy", False, "Kreisumlage", {2019: 4043}),
            ("gewerbesteuerumlage", "levy", False, "Gewerbesteuerumlage", {2019: 275}),
            ("summe_umlagen", "levy", True, "Summe der Umlagen", {2019: 4318}),
            (
                "differenz",
                "balance",
                True,
                "Differenz (Verbleib bei der Gemeinde)",
                {2019: -2490},
            ),
        ],
    )
    accounts_2019 = {
        2019: {
            "4012000": AccountsSingleAccount(2019, "4012000", 182_781_708, sha_ja19, 98),
            "5372000": AccountsSingleAccount(2019, "5372000", 404_300_000, sha_ja19, 99),
            "5341000": AccountsSingleAccount(2019, "5341000", 26_359_700, sha_ja19, 100),
        }
    }
    rec = reconcile_tax_overviews(
        [plan_2021],
        accounts_by_year=accounts_2019,
        column_corrections=(),
        ars=ARS,
        profile=SCHLESWIG_HOLSTEIN,
    )
    selected_2019 = {r.line_code: r for r in rec.rows if r.fiscal_year == 2019 and r.selected}
    levy_total = selected_2019["summe_umlagen"]
    assert levy_total.amount_eur == 4_306_597
    assert levy_total.source_kind == "calculated"
    assert levy_total.document_sha256 is None
    assert levy_total.page is None
    levy_sources = {
        (s.source_kind, s.source_plan_year, s.document_sha256, s.page)
        for s in levy_total.calculated_sources
    }
    assert levy_sources == {
        ("annual_accounts", 2019, sha_ja19, 100),
        ("budget_plan", 2021, sha_2021, 15),
    }

    diff_total = selected_2019["differenz"]
    assert diff_total.amount_eur == 1_828_000 - 4_306_597
    assert diff_total.source_kind == "calculated"
    assert diff_total.document_sha256 is None
    assert diff_total.page is None
    diff_sources = {
        (s.source_kind, s.source_plan_year, s.document_sha256, s.page)
        for s in diff_total.calculated_sources
    }
    assert diff_sources == {
        ("annual_accounts", 2019, sha_ja19, 100),
        ("budget_plan", 2021, sha_2021, 15),
    }

    # Verify serialized read-API answer validates against OpenAPI schema and cites sources.
    release = PublishedRelease(
        release=ReleaseRow(
            release_id=1,
            dataset_id="haushalt",
            label="2026-12-23.1",
            released_at=datetime(2026, 12, 23, tzinfo=UTC),
            licence="CC-BY-4.0",
            ars=ARS,
            area_name="Musterstadt",
            note=None,
        ),
        documents=(),
        units=(),
        amounts=(),
        tax_overview=tuple(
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
                calculated_sources=r.calculated_sources,
            )
            for r in rec.rows
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )
    payload = get_tax_overview(release, ARS)
    repo_root = Path(__file__).resolve().parents[4]
    spec = yaml.safe_load(
        (repo_root / "spec/api/haushalt.openapi.yaml").read_text(encoding="utf-8")
    )
    schema = {
        "$ref": "#/components/schemas/TaxOverview",
        "components": spec["components"],
    }
    jsonschema.validate(payload, schema)
    umlagen_line = next(line for line in payload["lines"] if line["code"] == "summe_umlagen")
    val_2019 = umlagen_line["values"][0]
    assert val_2019["source_kind"] == "calculated"
    assert val_2019["document_sha256"] is None
    assert val_2019["page"] is None
    assert {
        (s["source_kind"], s["source_plan_year"], s["document_sha256"], s["page"])
        for s in val_2019["sources"]
    } == {
        ("annual_accounts", 2019, sha_ja19, 100),
        ("budget_plan", 2021, sha_2021, 15),
    }
