"""Archive-gated integration tests for preliminary-report tax overview reconciliation.

Reads every archived budget plan (2020–2026), 1st supplementary budget 2026, and
all annual accounts (2019–2025) from ``BUDGET_PDF_ARCHIVE`` (skipped cleanly when
the environment variable is unset), reconciles them through
:mod:`haushalt.tax_overview` with and without ``instances/malente/corrections.toml``,
and validates the resulting :func:`haushalt.answers.get_tax_overview` answer
against ``spec/api/haushalt.openapi.yaml``.
"""

from __future__ import annotations

import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path

import pytest

from budget_pdf.plans import read_tables
from budget_pdf.tax_overview import read_tax_overviews
from budget_pdf.text import read_pages
from haushalt.answers import (
    PublishedRelease,
    TaxOverviewCorrectionRow,
    TaxOverviewRow,
    get_tax_overview,
)
from haushalt.freeze import load_contract_validator
from haushalt.instance import TaxOverviewCell, TaxOverviewColumn, load_corrections, load_instance
from haushalt.tax_overview import (
    AccountsSingleAccount,
    LoadedTaxOverviewAmount,
    LoadedTaxOverviewTable,
    map_tax_overviews,
    reconcile_tax_overviews,
)
from haushaltsrecht import SCHLESWIG_HOLSTEIN
from malenter.freeze import ReleaseRow
from malenter.reading import Reading

pytestmark = [pytest.mark.integration, pytest.mark.timeout(180)]

REPO_ROOT = Path(__file__).resolve().parents[4]
OPENAPI_SPEC = REPO_ROOT / "spec" / "api" / "haushalt.openapi.yaml"
INSTANCE_DIR = REPO_ROOT / "instances" / "malente"

PLANS: tuple[tuple[int, str], ...] = (
    (2020, "haushaltsplan_2020.pdf"),
    (2021, "Haushaltsplan_2021.pdf"),
    (2022, "Haushaltsplan_2022.pdf"),
    (2023, "Haushaltsplan_2023.pdf"),
    (2024, "Haushaltsplan_2024.pdf"),
    (2025, "Haushaltsplan_2025.pdf"),
    (2026, "Haushaltsplan_2026.pdf"),
)
SUPPLEMENTS: tuple[tuple[int, int, str], ...] = (
    (2025, 1, "1._Nachtragshaushaltssatzung_und_1._Nachtragshaushaltsplan_2025.pdf"),
    (2026, 1, "1._Nachtragshaushaltssatzung_und_1._Nachtragshaushaltsplan_2026_Seite_1-236.pdf"),
)
ACCOUNTS: tuple[tuple[int, str], ...] = (
    (2019, "Jahresabschluss_2019_ohne_Teilrechnungen.pdf"),
    (2020, "Jahresabschluss_2020_ohne_Teilrechnungen.pdf"),
    (2021, "Jahresabschluss_2021_ohne_Teilrechnungen.pdf"),
    (2022, "Jahresabschluss_2022_ohne_Teilrechnungen.pdf"),
    (2023, "Jahresabschluss_2023_ohne_Teilrechnungen.pdf"),
    (2024, "Jahresabschluss_2024_ohne_Teilrechnungen.pdf"),
    (2025, "Jahresabschluss_2025_ohne_Teilrechnungen.pdf"),
)


def _find_pdf(archive: Path, filename: str) -> Path | None:
    direct = archive / filename
    if direct.is_file():
        return direct
    matches = sorted(archive.rglob(filename))
    return matches[0] if matches else None


def _archive_dir() -> Path:
    raw = os.environ.get("BUDGET_PDF_ARCHIVE")  # noqa: TID251 test gate for local archive
    if not raw:
        pytest.skip("BUDGET_PDF_ARCHIVE names no archive of the budget documents")
    path = Path(raw)
    if not path.is_dir():
        pytest.skip(f"BUDGET_PDF_ARCHIVE does not exist: {path}")
    return path


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _to_loaded_tables(
    reading_tables: tuple[object, ...],
    *,
    source_kind: str,
    source_plan_year: int,
    source_supplement: int | None,
    sha: str,
    title: str,
) -> list[LoadedTaxOverviewTable]:
    from haushalt.tax_overview import MappedTaxOverviewTable

    out: list[LoadedTaxOverviewTable] = []
    for tbl in reading_tables:
        assert isinstance(tbl, MappedTaxOverviewTable)
        footnotes = json.loads(tbl.footnotes_json) if tbl.footnotes_json else {}
        out.append(
            LoadedTaxOverviewTable(
                source_kind=source_kind,
                source_plan_year=source_plan_year,
                source_supplement=source_supplement,
                document_sha256=sha,
                document_title=title,
                page=tbl.page,
                unit_eur=tbl.unit_eur,
                check_status=tbl.check_status,
                check_notes=tbl.check_notes,
                footnotes=footnotes,
                amounts=tuple(
                    LoadedTaxOverviewAmount(
                        position=a.position,
                        line_code=a.line_code,
                        section=a.section,
                        is_total=a.is_total,
                        label=a.label,
                        column_pos=a.column_pos,
                        fiscal_year=a.fiscal_year,
                        printed_kind=a.printed_kind,
                        raw_kind=a.raw_kind,
                        footnote_marks=a.footnote_marks,
                        amount_eur=a.amount_eur,
                    )
                    for a in tbl.amounts
                ),
            )
        )
    return out


def _extract_accounts_single_items(
    archive: Path,
    *,
    years: set[int] | None = None,
) -> dict[int, dict[str, AccountsSingleAccount]]:
    by_year: dict[int, dict[str, AccountsSingleAccount]] = {}
    for fy, filename in ACCOUNTS:
        if years is not None and fy not in years:
            continue
        pdf = _find_pdf(archive, filename)
        if pdf is None:
            continue
        sha = _sha256(pdf)
        reading = read_tables(read_pages(pdf), profile=SCHLESWIG_HOLSTEIN)
        year_items: dict[str, AccountsSingleAccount] = {}
        for table in reading.tables:
            if table.statement != "result":
                continue
            actual_cols = [c.number for c in table.columns if c.kind == "result" and c.year == fy]
            if not actual_cols:
                continue
            col_no = actual_cols[0]
            for row in table.rows.values():
                for item in row.items:
                    if col_no in item.amounts:
                        year_items[item.number] = AccountsSingleAccount(
                            fiscal_year=fy,
                            item_no=item.number,
                            amount_cents=item.amounts[col_no],
                            document_sha256=sha,
                            page=item.page,
                        )
        if year_items:
            by_year[fy] = year_items
    return by_year


def test_archive_tax_overview_reconciles_all_plans_accounts_and_supplement() -> None:
    """All archived plans + 2026 supplement + 2019–2025 accounts reconcile and validate."""
    archive = _archive_dir()
    loaded_tables: list[LoadedTaxOverviewTable] = []
    for year, filename in PLANS:
        pdf = _find_pdf(archive, filename)
        if pdf is None:
            pytest.skip(f"Missing archived plan: {filename}")
        overview_reading = read_tax_overviews(
            read_pages(pdf, range(1, 50)), profile=SCHLESWIG_HOLSTEIN
        )
        reading = Reading(tax_overviews=overview_reading.tables)
        loaded_tables.extend(
            _to_loaded_tables(
                map_tax_overviews(reading, profile=SCHLESWIG_HOLSTEIN),
                source_kind="budget_plan",
                source_plan_year=year,
                source_supplement=None,
                sha=_sha256(pdf),
                title=f"Haushaltsplan {year}",
            )
        )
    for year, supp_no, filename in SUPPLEMENTS:
        pdf = _find_pdf(archive, filename)
        if pdf is None:
            continue
        overview_reading = read_tax_overviews(
            read_pages(pdf, range(1, 50)), profile=SCHLESWIG_HOLSTEIN
        )
        reading = Reading(tax_overviews=overview_reading.tables)
        loaded_tables.extend(
            _to_loaded_tables(
                map_tax_overviews(reading, profile=SCHLESWIG_HOLSTEIN),
                source_kind="supplementary_budget",
                source_plan_year=year,
                source_supplement=supp_no,
                sha=_sha256(pdf),
                title=f"{supp_no}. Nachtrag {year}",
            )
        )

    accounts_by_year = _extract_accounts_single_items(archive)
    assert set(accounts_by_year) >= {2019, 2020, 2021, 2022, 2023, 2024, 2025}

    instance = load_instance(INSTANCE_DIR)
    all_corrs = load_corrections(INSTANCE_DIR, instance=instance)
    col_corrs = tuple(c for c in all_corrs if isinstance(c, TaxOverviewColumn))
    cell_corrs = tuple(c for c in all_corrs if isinstance(c, TaxOverviewCell))
    assert len(col_corrs) >= 2
    assert len(cell_corrs) >= 1

    ars = instance.area.ars
    rec = reconcile_tax_overviews(
        loaded_tables,
        accounts_by_year=accounts_by_year,
        column_corrections=col_corrs,
        cell_corrections=cell_corrs,
        ars=ars,
        profile=SCHLESWIG_HOLSTEIN,
    )
    assert rec.skipped_tables == ()
    assert rec.unapplied_corrections == ()
    # Uncompared non-total result lines (e.g. sonstige_finanzzuweisungen, 4112000 in 2019–2020)
    # and unlabeled older-plan columns are explicitly tracked.
    assert any(u.line_code == "sonstige_finanzzuweisungen" for u in rec.uncompared_lines)
    assert any(
        u.line_code == "schluesselzuweisungen_15_fag" and u.fiscal_year == 2019
        for u in rec.uncompared_lines
    )
    # R3 M1: assert the exact resolved kind of every unlabeled column across plans 2020–2024.
    expected_unlabeled = {
        (2020, None, 12, 2016): "result",
        (2020, None, 12, 2017): "result",
        (2020, None, 12, 2018): "result",
        (2020, None, 12, 2019): "result",
        (2020, None, 12, 2020): "plan",
        (2021, None, 15, 2017): "result",
        (2021, None, 15, 2018): "result",
        (2021, None, 15, 2019): "result",
        (2021, None, 15, 2020): "plan",
        (2021, None, 15, 2021): "plan",
        (2023, None, 24, 2019): "result",
        (2023, None, 24, 2020): "result",
        (2023, None, 24, 2021): "result",
        (2023, None, 24, 2022): "plan",
        (2023, None, 24, 2023): "plan",
        (2024, None, 22, 2020): "result",
        (2024, None, 22, 2021): "result",
        (2024, None, 22, 2022): "plan",
        (2024, None, 22, 2023): "plan",
        (2024, None, 22, 2024): "plan",
    }
    actual_unlabeled = {
        (py, supp, page, fy): kind for py, supp, page, fy, kind in rec.classified_unlabeled
    }
    assert actual_unlabeled == expected_unlabeled
    # 1st supplement 2026 col 2024 printed "Ergebnis" diffs are reported (overridden=False since
    # corrections.toml reclassifies it as plan), and both Plan 2020 col 2019 and Plan 2021 col 2019
    # gewerbesteuerumlage (275 TEUR vs 263,597 EUR) are listed and superseded by Plan 2023 (264 TEUR).
    assert not any(d.overridden for d in rec.accounts_diffs)
    assert any(
        d.source_plan_year == 2026
        and d.source_supplement == 1
        and d.line_code == "gewerbesteuer"
        and not d.overridden
        for d in rec.accounts_diffs
    )
    assert any(
        d.source_plan_year == 2020
        and d.fiscal_year == 2019
        and d.line_code == "gewerbesteuerumlage"
        and not d.overridden
        for d in rec.accounts_diffs
    )
    assert any(
        d.source_plan_year == 2021
        and d.fiscal_year == 2019
        and d.line_code == "gewerbesteuerumlage"
        and not d.overridden
        for d in rec.accounts_diffs
    )

    rel = PublishedRelease(
        release=ReleaseRow(
            release_id=1,
            dataset_id="haushalt",
            label="2026-12-22.1",
            released_at=datetime(2026, 12, 22, 12, 0, tzinfo=UTC),
            licence="CC-BY-4.0",
            ars=ars,
            area_name=instance.area.name,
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
            )
            for r in rec.rows
        ),
        tax_overview_corrections=tuple(
            TaxOverviewCorrectionRow(
                ars=ars,
                position=idx,
                kind=c.kind,
                fiscal_year=c.fiscal_year,
                source_plan_year=c.source_plan_year,
                source_supplement=c.source_supplement,
                document_sha256=c.document_sha256,
                page=c.page,
                printed_head=c.printed_head,
                resolved_kind=c.resolved_kind,
                line_code=c.line_code,
                printed_eur=c.printed_eur,
                accounts_eur=c.accounts_eur,
                note=c.note,
                note_en=c.note_en,
            )
            for idx, c in enumerate(rec.corrections, start=1)
        ),
        profile=SCHLESWIG_HOLSTEIN,
    )

    payload = get_tax_overview(rel, ars)
    load_contract_validator(OPENAPI_SPEC).validate(
        "getTaxOverview", f"/v1/budget/{ars}/tax-overview", payload
    )

    # Full 2016–2026 series.
    assert payload["years"] == list(range(2016, 2027))

    # Cameral break before 2019 from plan 2020 footnote.
    assert len(payload["breaks"]) == 1
    assert payload["breaks"][0]["fiscal_year"] == 2019
    assert payload["breaks"][0]["kind"] == "accounting_basis"

    lines_by_code = {line["code"]: line for line in payload["lines"]}

    # 2019 Gewerbesteuerumlage selects Plan 2023 (264 TEUR, verified within rounding of JA 2019),
    # NOT annual_accounts displaced by older Plan 2021's misprinted 275 TEUR (F5).
    gwu_2019 = next(
        v for v in lines_by_code["gewerbesteuerumlage"]["values"] if v["fiscal_year"] == 2019
    )
    assert gwu_2019["kind"] == "result"
    assert gwu_2019["amount_eur"] == 264_000
    assert gwu_2019["precision_eur"] == 1000
    assert gwu_2019["source_kind"] == "budget_plan"
    assert gwu_2019["source_plan_year"] == 2023
    assert any(
        o["source_plan_year"] == 2021 and o["amount_eur"] == 275_000 for o in gwu_2019["others"]
    )

    # 2024 Gewerbesteuer comes from Plan 2026 result (2,143 TEUR), NOT 1st supp's mislabeled 1,950 TEUR.
    gew_2024 = next(v for v in lines_by_code["gewerbesteuer"]["values"] if v["fiscal_year"] == 2024)
    assert gew_2024["kind"] == "result"
    assert gew_2024["amount_eur"] == 2_143_000
    assert gew_2024["source_kind"] == "budget_plan"
    assert gew_2024["source_plan_year"] == 2026
    assert any(
        o["source_kind"] == "supplementary_budget"
        and o["kind"] == "plan"
        and o["amount_eur"] == 1_950_000
        for o in gew_2024["others"]
    )

    # 2026 in-force figures come from 1st supplement 2026 p.12.
    expected_2026 = {
        "grundsteuer_b": 2_470_000,
        "gewerbesteuer": 2_650_000,
        "einkommensteuer_anteil": 6_000_000,
        "kreisumlage": 4_888_000,
        "summe_umlagen": 5_133_000,
    }
    for code, expected_eur in expected_2026.items():
        val = next(v for v in lines_by_code[code]["values"] if v["fiscal_year"] == 2026)
        assert val["kind"] == "plan"
        assert val["precision_eur"] == 1000
        assert val["source_kind"] == "supplementary_budget"
        assert val["supplement"] == 1
        assert val["page"] == 12
        assert val["amount_eur"] == expected_eur


def test_archive_annual_accounts_override_mislabeled_2024_without_corrections_toml() -> None:
    """Even without corrections.toml, annual accounts catch and override 1st supp 2026's 'Ergebnis 2024'."""
    archive = _archive_dir()
    supp_pdf = _find_pdf(
        archive, "1._Nachtragshaushaltssatzung_und_1._Nachtragshaushaltsplan_2026_Seite_1-236.pdf"
    )
    ja24_pdf = _find_pdf(archive, "Jahresabschluss_2024_ohne_Teilrechnungen.pdf")
    if supp_pdf is None or ja24_pdf is None:
        pytest.skip("Missing 2026 supplement or 2024 annual accounts in archive")

    supp_tables = _to_loaded_tables(
        map_tax_overviews(
            Reading(
                tax_overviews=read_tax_overviews(
                    read_pages(supp_pdf, range(1, 50)), profile=SCHLESWIG_HOLSTEIN
                ).tables
            ),
            profile=SCHLESWIG_HOLSTEIN,
        ),
        source_kind="supplementary_budget",
        source_plan_year=2026,
        source_supplement=1,
        sha=_sha256(supp_pdf),
        title="1. Nachtrag 2026",
    )
    accounts_2024 = _extract_accounts_single_items(archive, years={2024})

    instance = load_instance(INSTANCE_DIR)
    rec = reconcile_tax_overviews(
        supp_tables,
        accounts_by_year=accounts_2024,
        column_corrections=(),
        ars=instance.area.ars,
        profile=SCHLESWIG_HOLSTEIN,
    )
    # Gewerbesteuer (1,950 TEUR vs 2,143,047 EUR) and other differing accounts are caught & overridden.
    diffs_by_code = {d.line_code: d for d in rec.accounts_diffs}
    assert "gewerbesteuer" in diffs_by_code
    assert diffs_by_code["gewerbesteuer"].printed_eur == 1_950_000
    assert diffs_by_code["gewerbesteuer"].accounts_eur == 2_143_047
    assert diffs_by_code["gewerbesteuer"].overridden is True

    selected_gew = next(
        r
        for r in rec.rows
        if r.line_code == "gewerbesteuer" and r.fiscal_year == 2024 and r.selected
    )
    assert selected_gew.source_kind == "annual_accounts"
    assert selected_gew.precision_eur == 1
    assert selected_gew.amount_eur == 2_143_047

    # M4: selected totals and balance stay consistent with accounts-overridden lines.
    selected_2024 = [r for r in rec.rows if r.fiscal_year == 2024 and r.selected]
    rev_sum = sum(r.amount_eur for r in selected_2024 if r.section == "revenue" and not r.is_total)
    lev_sum = sum(r.amount_eur for r in selected_2024 if r.section == "levy" and not r.is_total)
    by_code = {r.line_code: r for r in selected_2024}
    assert by_code["summe_allgemeine_deckungsmittel"].amount_eur == rev_sum
    assert by_code["summe_umlagen"].amount_eur == lev_sum
    assert by_code["differenz"].amount_eur == rev_sum - lev_sum
