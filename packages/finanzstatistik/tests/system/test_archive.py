"""System tests against the archived official finance-statistics files.

Reads the datasets data root pointed to by ``FINANZSTATISTIK_ARCHIVE`` and
skips cleanly when the environment variable is unset. Covers the complete
history across all three sources: core-budget debt (2009-2020 PDFs + 2021-2024
XLSXs), Realsteuervergleich L II 7 (2004-2011 checked-in transcription +
2012-2024 XLSXs), and Wegweiser Kommune (2006-2024 CSV), plus the cross-source
comparison check.
"""

from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import psycopg
import pytest

from finanzstatistik.bylaw_reader import BylawTaxRatesError, read_bylaw_pdf
from finanzstatistik.compare import (
    compare_observations,
    format_comparison_report,
    verify_tax_rate_agreement,
)
from finanzstatistik.debt_pdf_reader import read_debt_pdf
from finanzstatistik.debt_reader import read_debt_workbook
from finanzstatistik.instance import ars_to_ags, load_instance, load_source
from finanzstatistik.load import (
    match_debt_record,
    match_real_tax_record,
    prepare_files,
    sha256_file,
)
from finanzstatistik.realsteuer_reader import (
    read_real_tax_transcription,
    read_real_tax_workbook,
)
from finanzstatistik.wegweiser_reader import read_wegweiser_csv
from malenter import db

REPO_ROOT = Path(__file__).resolve().parents[4]
EXPECTED_TARGET_AGS = "01055028"
EXPECTED_2024_DEBT_TOTAL_EUR = Decimal("19659197")
EXPECTED_2024_DEBT_PER_RESIDENT_WHOLE_EUR = Decimal("1803")

# Expected core-budget debt totals (in EUR, scaled from 1,000 EUR PDFs) for 2009-2020.
EXPECTED_DEBT_PDF_TOTALS_EUR: dict[int, Decimal] = {
    2009: Decimal("2699000"),
    2010: Decimal("5335000"),
    2011: Decimal("4944000"),
    2012: Decimal("5245000"),
    2013: Decimal("5214000"),
    2014: Decimal("4819000"),
    2015: Decimal("5715000"),
    2016: Decimal("7268000"),
    2017: Decimal("8075000"),
    2018: Decimal("8672000"),
    2019: Decimal("9589000"),
    2020: Decimal("12414000"),
}


def _find_instance_for_ags(target_ags: str) -> Path:
    instances_root = REPO_ROOT / "instances"
    matches = [
        inst_dir
        for inst_dir in sorted(instances_root.iterdir())
        if (inst_dir / "instance.toml").is_file()
        and ars_to_ags(load_instance(inst_dir).area.ars) == target_ags
    ]
    assert len(matches) == 1, f"Expected 1 instance matching AGS {target_ags}, got {matches}"
    return matches[0]


def _archive_debt_files(archive_root: Path) -> tuple[list[Path], Path, list[Path]]:
    """Return ``(pdfs_2009_2020, xlsx_2021, xlsxs_2022_2024)`` from the archive."""
    debt_root = archive_root / "OPENDATA_SH" / "SCHULDEN_KERNHAUSHALTE"
    assert debt_root.is_dir(), f"Missing debt archive directory: {debt_root}"

    pdf_dirs = ["2009-2010", *(str(y) for y in range(2011, 2021))]
    pdfs: list[Path] = []
    for sub in pdf_dirs:
        matches = sorted((debt_root / sub).glob("*.pdf"))
        assert len(matches) == 1, f"Expected 1 debt .pdf in {sub}, found {matches}"
        pdfs.append(matches[0])

    matches_2021 = sorted((debt_root / "2021").glob("*.xlsx"))
    assert len(matches_2021) == 1, f"Expected 1 debt .xlsx for 2021, found {matches_2021}"

    files_2022_2024: list[Path] = []
    for year in (2022, 2023, 2024):
        matches = sorted((debt_root / str(year)).glob("*.xlsx"))
        assert len(matches) == 1, f"Expected 1 debt .xlsx for {year}, found {matches}"
        files_2022_2024.append(matches[0])
    return pdfs, matches_2021[0], files_2022_2024


def _archive_realsteuer_files(archive_root: Path) -> tuple[dict[int, Path], list[Path]]:
    """Return ``(pdfs_2004_2011_by_year, xlsxs_2012_2024)`` from the archive."""
    rt_root = archive_root / "OPENDATA_SH" / "REALSTEUERVERGLEICH"
    assert rt_root.is_dir(), f"Missing Realsteuer archive directory: {rt_root}"

    pdfs_by_year: dict[int, Path] = {}
    for year in range(2004, 2012):
        matches = sorted((rt_root / str(year)).glob("*.pdf"))
        assert len(matches) == 1, f"Expected 1 Realsteuer .pdf for {year}, found {matches}"
        pdfs_by_year[year] = matches[0]

    xlsxs: list[Path] = []
    for year in range(2012, 2025):
        matches = sorted((rt_root / str(year)).glob("*.xlsx"))
        assert len(matches) == 1, f"Expected 1 Realsteuer .xlsx for {year}, found {matches}"
        xlsxs.append(matches[0])
    return pdfs_by_year, xlsxs


def _archive_wegweiser_csv(archive_root: Path) -> Path:
    ww_root = archive_root / "WEGWEISER_KOMMUNE"
    assert ww_root.is_dir(), f"Missing Wegweiser archive directory: {ww_root}"
    csvs = sorted(ww_root.glob("FINANZEN_*/*/*.csv"))
    assert csvs, f"No Wegweiser finance CSV found under {ww_root}"
    return csvs[-1]


def _archive_bylaw_files(archive_root: Path) -> tuple[Path, list[Path], dict[int, Path]]:
    """Return ``(haushalt_root, standalone_bylaw_pdfs_2020_2026, plan_pdfs_by_year)``."""
    haushalt_root = archive_root / "MALENTE_DE" / "HAUSHALT" / "2026-12-16"
    assert haushalt_root.is_dir(), f"Missing budget archive directory: {haushalt_root}"

    bylaws = [
        haushalt_root / "Finanzen" / "haushaltssatzung2020.pdf",
        haushalt_root
        / "Aktuelles"
        / "Amtl._Bekanntmachungen"
        / "2021"
        / "27.12.2021"
        / "haushaltssatzung_bekanntmachung.pdf",
        haushalt_root / "Finanzen" / "Haushaltssatzung_2022.pdf",
        haushalt_root
        / "Finanzen"
        / "Haushaltssatzung_Gemeinde_Malente_fuer_das_Haushaltsjahr_2023.pdf",
        haushalt_root
        / "Satzungen"
        / "Finanzen_Steuern"
        / "Haushaltssatzung_Gemeinde_Malente_fuer_das_Haushaltsjahr_2024.pdf",
        haushalt_root / "Finanzen" / "Haushaltssatzung_2025_01.pdf",
        haushalt_root / "Finanzen" / "Haushaltssatzung_2026.pdf",
    ]
    for path in bylaws:
        assert path.is_file(), f"Missing archived budget bylaw PDF: {path}"

    plans = {
        2020: haushalt_root / "Finanzen" / "haushaltsplan_2020.pdf",
        2021: haushalt_root / "Finanzen" / "Haushaltsplan_2021.pdf",
        2022: haushalt_root / "Finanzen" / "Haushaltsplan_2022.pdf",
        2023: haushalt_root / "Finanzen" / "Haushaltsplan_2023.pdf",
        2024: haushalt_root / "Finanzen" / "Haushaltsplan_2024.pdf",
        2025: haushalt_root / "Finanzen" / "Haushaltsplan_2025.pdf",
        2026: haushalt_root / "Finanzen" / "Haushaltsplan_2026.pdf",
    }
    for path in plans.values():
        assert path.is_file(), f"Missing archived budget plan PDF: {path}"
    return haushalt_root, bylaws, plans


@pytest.mark.system
@pytest.mark.timeout(180)
def test_archive_all_years_parse_validate_and_cross_source_compare(
    finanzstatistik_archive: Path,
) -> None:
    """All debt (2009-2024), Realsteuer (2004-2024) and Wegweiser (2006-2024) files parse and compare."""
    debt_pdfs, debt_2021, debt_xlsxs = _archive_debt_files(finanzstatistik_archive)
    rt_pdfs, rt_xlsxs = _archive_realsteuer_files(finanzstatistik_archive)
    ww_csv = _archive_wegweiser_csv(finanzstatistik_archive)
    haushalt_root, bylaw_pdfs, plan_pdfs = _archive_bylaw_files(finanzstatistik_archive)

    instance_dir = _find_instance_for_ags(EXPECTED_TARGET_AGS)
    instance = load_instance(instance_dir)
    debt_source = load_source(instance_dir, "core_budget_debt")
    rt_source = load_source(instance_dir, "real_tax_comparison")
    bylaw_source = load_source(instance_dir, "budget_bylaw_tax_rates")
    ww_source = load_source(instance_dir, "wegweiser_finances")
    rt_csv = instance_dir / "sources" / "real_tax_comparison_2004_2011.csv"
    assert rt_csv.is_file()

    # 1. Debt 2009-2020 PDFs + 2021-2024 XLSXs (verify >1,000 municipalities per table).
    for pdf_path in debt_pdfs:
        for wb in read_debt_pdf(pdf_path):
            assert len(wb.records) > 1000, f"{pdf_path.name} ({wb.fiscal_year}): too few rows"
    wb_2021 = read_debt_workbook(debt_2021)
    assert wb_2021.fiscal_year == 2021
    assert len(wb_2021.records) > 1000

    prepared_debt = prepare_files(
        [*debt_pdfs, debt_2021, *debt_xlsxs],
        instance=instance,
        source=debt_source,
    )
    debt_by_ind: dict[str, dict[int, Decimal]] = {}
    for item in prepared_debt:
        for yr in item.years:
            for code, _, val in yr.indicators:
                debt_by_ind.setdefault(code, {})[yr.fiscal_year] = val

    for year, expected_total in EXPECTED_DEBT_PDF_TOTALS_EUR.items():
        assert debt_by_ind["debt_core_total"][year] == expected_total
    # 2010 total cash credits (2,000 of 5,335 thousand EUR); 2021 absent from total cash credits
    # while debt_cash_credits (non-public) covers 2021-2024.
    assert debt_by_ind["debt_cash_credits_total"][2010] == Decimal("2000000")
    assert set(debt_by_ind["debt_cash_credits_total"]) == (set(range(2010, 2025)) - {2021})
    assert set(debt_by_ind["debt_cash_credits"]) == {2021, 2022, 2023, 2024}
    # 2022-2024 workbooks: verify >1,000 municipalities and that rows with non-zero public
    # cash credits sum both parts (M1/M2).
    for xlsx_path in debt_xlsxs:
        wb = read_debt_workbook(xlsx_path)
        assert len(wb.records) > 1000, f"{xlsx_path.name}: too few rows"
        pub_cash_recs = [
            r
            for r in wb.records
            if getattr(r, "public_cash_credits_eur", None) is not None
            and r.public_cash_credits_eur > 0
        ]
        assert pub_cash_recs, f"{xlsx_path.name}: expected rows with public cash credits > 0"
        for rec in pub_cash_recs:
            assert rec.cash_credits_eur is not None
            assert rec.public_cash_credits_eur is not None
            assert rec.total_cash_credits_eur == rec.cash_credits_eur + rec.public_cash_credits_eur
    # 2021 is absent from total / per-resident / public, bridged by non-public (unbroken 2012-2024).
    assert 2021 not in debt_by_ind["debt_core_total"]
    assert 2021 not in debt_by_ind["debt_core_per_resident"]
    assert set(debt_by_ind["debt_non_public_total"]) == set(range(2012, 2025))
    assert debt_by_ind["debt_core_total"][2024] == EXPECTED_2024_DEBT_TOTAL_EUR
    assert (
        debt_by_ind["debt_core_per_resident"][2024].quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        == EXPECTED_2024_DEBT_PER_RESIDENT_WHOLE_EUR
    )

    # 2. Realsteuer 2004-2011 transcription (every SHA-256 + byte size verified against archived PDFs)
    #    and 2012-2024 XLSX workbooks.
    transcribed_rows = read_real_tax_transcription(rt_csv)
    assert [row.fiscal_year for row in transcribed_rows] == list(range(2004, 2012))
    for row in transcribed_rows:
        pdf_path = rt_pdfs[row.fiscal_year]
        assert pdf_path.name == row.document_filename
        assert sha256_file(pdf_path) == row.document_sha256
        assert pdf_path.stat().st_size == row.document_bytes

    for xlsx_path in rt_xlsxs:
        rt_wb = read_real_tax_workbook(xlsx_path)
        assert len(rt_wb.records) > 1000, f"{xlsx_path.name}: too few rows"

    prepared_rt = prepare_files([rt_csv, *rt_xlsxs], instance=instance, source=rt_source)
    rt_by_ind: dict[str, dict[int, Decimal]] = {}
    for item in prepared_rt:
        for yr in item.years:
            for code, _, val in yr.indicators:
                rt_by_ind.setdefault(code, {})[yr.fiscal_year] = val

    assert set(rt_by_ind["property_tax_b_revenue"]) == set(range(2004, 2025))
    assert set(rt_by_ind["tax_strength_total"]) == set(range(2004, 2025))
    assert set(rt_by_ind["shared_taxes_share"]) == set(range(2004, 2025))
    assert set(rt_by_ind["income_tax_share"]) == set(range(2012, 2025))
    assert set(rt_by_ind["turnover_tax_share"]) == set(range(2012, 2025))

    # 3. Wegweiser 2006-2024 CSV.
    prepared_ww = prepare_files([ww_csv], instance=instance, source=ww_source)
    ww_by_ind: dict[str, dict[int, Decimal]] = {}
    for item in prepared_ww:
        for yr in item.years:
            for code, _, val in yr.indicators:
                ww_by_ind.setdefault(code, {})[yr.fiscal_year] = val
    assert ww_by_ind["wegweiser_debt_core_per_resident"][2024] == (
        EXPECTED_2024_DEBT_PER_RESIDENT_WHOLE_EUR
    )

    # 3b. Municipal budget bylaws (2020-2026 standalone enacted PDFs, plus plan-embedded check).
    prepared_bylaws = prepare_files(bylaw_pdfs, instance=instance, source=bylaw_source)
    bylaw_by_ind: dict[str, dict[int, Decimal]] = {}
    for item in prepared_bylaws:
        assert len(item.years) == 1
        yr = item.years[0]
        assert yr.page == 1
        for code, _, val in yr.indicators:
            bylaw_by_ind.setdefault(code, {})[yr.fiscal_year] = val

    expected_bylaw_rates: dict[int, tuple[Decimal, Decimal, Decimal]] = {
        2020: (Decimal("380.00"), Decimal("425.00"), Decimal("380.00")),
        2021: (Decimal("380.00"), Decimal("425.00"), Decimal("380.00")),
        2022: (Decimal("380.00"), Decimal("425.00"), Decimal("380.00")),
        2023: (Decimal("380.00"), Decimal("425.00"), Decimal("380.00")),
        2024: (Decimal("380.00"), Decimal("425.00"), Decimal("380.00")),
        2025: (Decimal("540.00"), Decimal("600.00"), Decimal("380.00")),
        2026: (Decimal("540.00"), Decimal("600.00"), Decimal("380.00")),
    }
    for yr_num, (exp_a, exp_b, exp_gw) in expected_bylaw_rates.items():
        assert bylaw_by_ind["bylaw_property_tax_a_rate"][yr_num] == exp_a
        assert bylaw_by_ind["bylaw_property_tax_b_rate"][yr_num] == exp_b
        assert bylaw_by_ind["bylaw_trade_tax_rate"][yr_num] == exp_gw

    # Cross-check enacted plan-embedded bylaw pages (2023, 2024, 2026) and confirm draft plans
    # (2021, 2022 carrying "vom xx.xx.xxxx", plus Finanzen/Haushaltssatzung_2021.pdf) and
    # unreadable plans (2020, 2025) are refused.
    for yr_num, expected_page in ((2023, 3), (2024, 3), (2026, 3)):
        plan_rates = read_bylaw_pdf(plan_pdfs[yr_num])
        assert plan_rates.fiscal_year == yr_num
        assert plan_rates.page == expected_page
        assert (
            plan_rates.property_tax_a_rate_pct,
            plan_rates.property_tax_b_rate_pct,
            plan_rates.trade_tax_rate_pct,
        ) == expected_bylaw_rates[yr_num]
    for refused_year in (2020, 2021, 2022, 2025):
        with pytest.raises(BylawTaxRatesError):
            read_bylaw_pdf(plan_pdfs[refused_year])
    draft_copy_2021 = haushalt_root / "Finanzen" / "Haushaltssatzung_2021.pdf"
    if draft_copy_2021.is_file():
        with pytest.raises(BylawTaxRatesError):
            read_bylaw_pdf(draft_copy_2021)

    # Prove 2025 property tax reform break sentence from Jahresabschluss 2025 on disk:
    # - PDF p. 48 (Lagebericht p. 8) attributes the 2025 revenue jump to the Grundsteuerreform.
    # - PDF p. 74 (Ergebnisrechnung 2025) prints 2024 and 2025 actual revenue for 4011000
    #   Grundsteuer A and 4012000 Grundsteuer B; dividing revenue by the enacted rate shows the
    #   effective tax base moved materially between 2024 and 2025 as well.
    from pdfminer.high_level import extract_pages, extract_text
    from pdfminer.layout import LTTextContainer, LTTextLine

    ja_2025 = haushalt_root / "Finanzen" / "Jahresabschluss_2025_ohne_Teilrechnungen.pdf"
    assert ja_2025.is_file()
    ja_2025_p48 = extract_text(str(ja_2025), page_numbers=[47]) or ""
    assert "Grundsteuerreform" in ja_2025_p48

    p74_rows: dict[str, list[tuple[float, str]]] = {}
    for layout in extract_pages(str(ja_2025), page_numbers=[73]):
        fragments: list[tuple[float, float, str]] = []
        for element in layout:
            if isinstance(element, LTTextContainer):
                for line in element:
                    if isinstance(line, LTTextLine):
                        text = " ".join(line.get_text().split())
                        if text:
                            fragments.append((line.y0, line.x0, text))
        for y0, x0, text in fragments:
            for key in ("4011000 Grundsteuer A", "4012000 Grundsteuer B"):
                if text == key:
                    row_vals = sorted(
                        (fx, ft) for fy, fx, ft in fragments if abs(fy - y0) <= 2.5 and fx > x0
                    )
                    p74_rows[key] = row_vals

    def _parse_de_eur(raw: str) -> Decimal:
        return Decimal(raw.replace(".", "").replace(",", "."))

    # Columns after label on p. 74: [0] 2024 actual (Vorjahr), [1] 2025 budget, [2] 2025 actual.
    ga_2024_rev = _parse_de_eur(p74_rows["4011000 Grundsteuer A"][0][1])
    ga_2025_rev = _parse_de_eur(p74_rows["4011000 Grundsteuer A"][2][1])
    gb_2024_rev = _parse_de_eur(p74_rows["4012000 Grundsteuer B"][0][1])
    gb_2025_rev = _parse_de_eur(p74_rows["4012000 Grundsteuer B"][2][1])
    assert (ga_2024_rev, ga_2025_rev) == (Decimal("75847.56"), Decimal("101564.98"))
    assert (gb_2024_rev, gb_2025_rev) == (Decimal("1852881.69"), Decimal("2427477.12"))

    ga_base_2024 = ga_2024_rev / (bylaw_by_ind["bylaw_property_tax_a_rate"][2024] / Decimal("100"))
    ga_base_2025 = ga_2025_rev / (bylaw_by_ind["bylaw_property_tax_a_rate"][2025] / Decimal("100"))
    gb_base_2024 = gb_2024_rev / (bylaw_by_ind["bylaw_property_tax_b_rate"][2024] / Decimal("100"))
    gb_base_2025 = gb_2025_rev / (bylaw_by_ind["bylaw_property_tax_b_rate"][2025] / Decimal("100"))
    assert abs(ga_base_2025 / ga_base_2024 - Decimal("1")) > Decimal("0.05")
    assert abs(gb_base_2025 / gb_base_2024 - Decimal("1")) > Decimal("0.05")

    # 4. Cross-source comparison build check (debt per resident, property tax B per resident,
    #    and exact 2020-2024 tax-rate agreement between budget bylaws and Realsteuervergleich).
    merged: dict[str, dict[int, Decimal]] = {}
    for src_map in (debt_by_ind, rt_by_ind, bylaw_by_ind, ww_by_ind):
        for code, year_map in src_map.items():
            merged[code] = dict(year_map)
    reports = compare_observations(merged)
    report_text = format_comparison_report(reports)
    assert "debt_per_resident" in report_text
    assert "property_tax_b_per_resident" in report_text
    assert "property_tax_a_rate" in report_text
    assert "property_tax_b_rate" in report_text
    assert "trade_tax_rate" in report_text

    debt_cmp, gb_cmp, rate_a_cmp, rate_b_cmp, rate_gw_cmp = reports
    # Overlapping years: debt 2009-2024 except 2021 (15 years); property tax B 2006-2024 (19 years).
    assert debt_cmp.overlapping_years == tuple(y for y in range(2009, 2025) if y != 2021)
    assert gb_cmp.overlapping_years == tuple(range(2006, 2025))
    # Budget bylaws vs Realsteuervergleich: exact agreement across all 5 overlapping years 2020-2024.
    for rate_cmp in (rate_a_cmp, rate_b_cmp, rate_gw_cmp):
        assert rate_cmp.overlapping_years == (2020, 2021, 2022, 2023, 2024)
        assert rate_cmp.differences_above_rounding == ()
    verify_tax_rate_agreement(merged)
    # Differences above 0.50 EUR rounding: 2016 (SN 31.12.2015 pop fallback) and 2022/2023
    # (Zensus 2022 vs 2011) are document-explained; property tax B 2008 (107.66 vs 107) is
    # unexplained by the available documents.
    assert [c.fiscal_year for c in debt_cmp.differences_above_rounding] == [2016, 2022, 2023]
    assert [c.fiscal_year for c in gb_cmp.differences_above_rounding] == [2008, 2016, 2022, 2023]

    # 5. Empirical check of Wegweiser's Zensus-2011 switchover year (M1):
    # Compare Statistikamt Nord's printed totals divided by Wegweiser's per-resident values
    # against the printed population counts in 2011 (1987 basis), 2012 (1987 basis), and
    # 2013 (Zensus 2011), and verify that the declared break matches the actual switchover year.
    for total_code, ww_code in (
        ("debt_core_total", "wegweiser_debt_core_per_resident"),
        ("property_tax_b_revenue", "grundsteuer_b_per_resident"),
    ):
        implied_2011 = (debt_by_ind if total_code in debt_by_ind else rt_by_ind)[total_code][
            2011
        ] / ww_by_ind[ww_code][2011]
        implied_2012 = (debt_by_ind if total_code in debt_by_ind else rt_by_ind)[total_code][
            2012
        ] / ww_by_ind[ww_code][2012]
        implied_2013 = (debt_by_ind if total_code in debt_by_ind else rt_by_ind)[total_code][
            2013
        ] / ww_by_ind[ww_code][2013]
        assert Decimal("10750") <= implied_2011 <= Decimal("10900")
        assert Decimal("10750") <= implied_2012 <= Decimal("10900")
        assert Decimal("10300") <= implied_2013 <= Decimal("10450")
        ww_pop_break_years = {
            brk.fiscal_year
            for brk in ww_source.breaks
            if brk.kind == "population_basis" and ww_code in brk.indicators
        }
        assert ww_pop_break_years == {2013, 2022}


@pytest.mark.system
@pytest.mark.timeout(240)
def test_archive_loads_releases_and_freezes_full_history_into_database(
    finanzstatistik_archive: Path,
    database_url: str,
    cli_database_env: dict[str, str],
    tmp_path: Path,
) -> None:
    """Load all three archived sources (2004-2024), release with breaks, and freeze validated JSON."""
    db.upgrade(database_url, "head")
    debt_pdfs, debt_2021, debt_xlsxs = _archive_debt_files(finanzstatistik_archive)
    _rt_pdfs, rt_xlsxs = _archive_realsteuer_files(finanzstatistik_archive)
    ww_csv = _archive_wegweiser_csv(finanzstatistik_archive)
    _haushalt_root, bylaw_pdfs, _plan_pdfs = _archive_bylaw_files(finanzstatistik_archive)
    instance_dir = _find_instance_for_ags(EXPECTED_TARGET_AGS)
    rt_csv = instance_dir / "sources" / "real_tax_comparison_2004_2011.csv"

    reg_run = subprocess.run(
        [sys.executable, "-m", "malenter.register", "--instance", str(instance_dir)],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert reg_run.returncode == 0, reg_run.stderr

    commands = [
        [
            sys.executable,
            "-m",
            "finanzstatistik",
            "load",
            "--instance",
            str(instance_dir),
            "--source",
            "core_budget_debt",
            "--fetched-at",
            "2026-12-18",
            *(str(p) for p in debt_pdfs),
            str(debt_2021),
            *(str(p) for p in debt_xlsxs),
        ],
        [
            sys.executable,
            "-m",
            "finanzstatistik",
            "load",
            "--instance",
            str(instance_dir),
            "--source",
            "real_tax_comparison",
            "--fetched-at",
            "2026-12-22",
            str(rt_csv),
            *(str(p) for p in rt_xlsxs),
        ],
        [
            sys.executable,
            "-m",
            "finanzstatistik",
            "load",
            "--instance",
            str(instance_dir),
            "--source",
            "budget_bylaw_tax_rates",
            "--fetched-at",
            "2026-12-16",
            *(str(p) for p in bylaw_pdfs),
        ],
        [
            sys.executable,
            "-m",
            "finanzstatistik",
            "load",
            "--instance",
            str(instance_dir),
            "--source",
            "wegweiser_finances",
            "--fetched-at",
            "2026-12-18",
            str(ww_csv),
        ],
    ]
    for cmd in commands:
        run = subprocess.run(cmd, env=cli_database_env, capture_output=True, text=True, check=False)
        assert run.returncode == 0, run.stderr

    # Second run of every load command is idempotent (unchanged).
    for cmd in commands:
        run2 = subprocess.run(
            cmd, env=cli_database_env, capture_output=True, text=True, check=False
        )
        assert run2.returncode == 0, run2.stderr
        assert all(": unchanged " in line for line in run2.stdout.strip().splitlines())

    with psycopg.connect(database_url) as conn:
        debt_total = conn.execute(
            """
            SELECT i.value, i.unit, d.kind, d.official_url
            FROM finanzstatistik.indicator i
            JOIN core.document d ON d.id = i.document_id
            WHERE i.source_id = 'sh_core_budget_debt'
              AND i.fiscal_year = 2024
              AND i.indicator = 'debt_core_total'
            """
        ).fetchone()
        assert debt_total is not None
        assert debt_total[0] == EXPECTED_2024_DEBT_TOTAL_EUR
        assert debt_total[1] == "EUR"
        assert debt_total[2] == "finance_statistics"
        assert str(debt_total[3]).startswith("https://")

        debt_per_res_xlsx = conn.execute(
            """
            SELECT value
            FROM finanzstatistik.indicator
            WHERE source_id = 'sh_core_budget_debt'
              AND fiscal_year = 2024
              AND indicator = 'debt_core_per_resident'
            """
        ).fetchone()
        assert debt_per_res_xlsx is not None
        assert (
            Decimal(debt_per_res_xlsx[0]).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
            == EXPECTED_2024_DEBT_PER_RESIDENT_WHOLE_EUR
        )

        debt_per_res_ww = conn.execute(
            """
            SELECT value
            FROM finanzstatistik.indicator
            WHERE source_id = 'wegweiser_finances'
              AND fiscal_year = 2024
              AND indicator = 'wegweiser_debt_core_per_resident'
            """
        ).fetchone()
        assert debt_per_res_ww == (EXPECTED_2024_DEBT_PER_RESIDENT_WHOLE_EUR,)

        indicators_2021 = {
            row[0]
            for row in conn.execute(
                """
                SELECT indicator
                FROM finanzstatistik.indicator
                WHERE source_id = 'sh_core_budget_debt' AND fiscal_year = 2021
                """
            ).fetchall()
        }
        assert indicators_2021 == {
            "debt_non_public_total",
            "debt_investment_credits",
            "debt_cash_credits",
        }

        debt_years = [
            row[0]
            for row in conn.execute(
                """
                SELECT DISTINCT fiscal_year
                FROM finanzstatistik.indicator
                WHERE source_id = 'sh_core_budget_debt'
                ORDER BY fiscal_year
                """
            ).fetchall()
        ]
        assert debt_years == list(range(2009, 2025))

        rt_years = [
            row[0]
            for row in conn.execute(
                """
                SELECT DISTINCT fiscal_year
                FROM finanzstatistik.indicator
                WHERE source_id = 'sh_real_tax_comparison'
                ORDER BY fiscal_year
                """
            ).fetchall()
        ]
        assert rt_years == list(range(2004, 2025))

        bylaw_rows = conn.execute(
            """
            SELECT fiscal_year, page
            FROM finanzstatistik.indicator
            WHERE source_id = 'malente_budget_bylaw_tax_rates'
              AND indicator = 'bylaw_property_tax_b_rate'
            ORDER BY fiscal_year
            """
        ).fetchall()
        assert bylaw_rows == [(yr, 1) for yr in range(2020, 2027)]

    rel_out = tmp_path / "releases"
    rel_run = subprocess.run(
        [
            sys.executable,
            "-m",
            "finanzstatistik",
            "release",
            "--instance",
            str(instance_dir),
            "--out",
            str(rel_out),
            "--released-by",
            "archive-test",
            "--note",
            "Vollstaendige Zeitreihen mit methodischen Bruechen",
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert rel_run.returncode == 0, rel_run.stderr

    api_out = tmp_path / "api"
    freeze_run = subprocess.run(
        [
            sys.executable,
            "-m",
            "finanzstatistik",
            "freeze",
            "--release",
            "latest",
            "--out",
            str(api_out),
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert freeze_run.returncode == 0, freeze_run.stderr

    inst = load_instance(instance_dir)
    payload = json.loads(
        (api_out / "v1" / "finance-stats" / f"{inst.area.ars}.json").read_text("utf-8")
    )
    by_code = {item["code"]: item for item in payload["indicators"]}
    assert [b["fiscal_year"] for b in by_code["debt_core_total"]["breaks"]] == [2010, 2016, 2019]
    assert [b["fiscal_year"] for b in by_code["debt_core_per_resident"]["breaks"]] == [
        2010,
        2013,
        2016,
        2019,
        2024,
    ]
    assert [b["fiscal_year"] for b in by_code["debt_core_yoy_pct"]["breaks"]] == [2016, 2019]
    assert [b["fiscal_year"] for b in by_code["debt_cash_credits_total"]["breaks"]] == [2016, 2019]
    assert [b["fiscal_year"] for b in by_code["debt_public_sector_total"]["breaks"]] == [
        2016,
        2019,
    ]
    assert "breaks" not in by_code["debt_cash_credits"]
    assert [b["fiscal_year"] for b in by_code["wegweiser_debt_core_per_resident"]["breaks"]] == [
        2010,
        2013,
        2022,
    ]
    assert [b["fiscal_year"] for b in by_code["debt_investment_credits_yoy_pct"]["breaks"]] == [
        2013,
        2022,
    ]
    assert [b["fiscal_year"] for b in by_code["debt_cash_credits_yoy_pct"]["breaks"]] == [
        2013,
        2022,
    ]
    assert [b["fiscal_year"] for b in by_code["tax_strength_per_resident"]["breaks"]] == [
        2013,
        2024,
    ]
    assert [b["fiscal_year"] for b in by_code["property_tax_b_per_resident"]["breaks"]] == [
        2013,
        2024,
    ]
    assert "breaks" not in by_code["property_tax_b_revenue"]
    assert [b["fiscal_year"] for b in by_code["bylaw_property_tax_a_rate"]["breaks"]] == [2025]
    assert [b["fiscal_year"] for b in by_code["bylaw_property_tax_b_rate"]["breaks"]] == [2025]
    assert "breaks" not in by_code["bylaw_trade_tax_rate"]
    assert all(pt["page"] == 1 for pt in by_code["bylaw_property_tax_b_rate"]["values"])
    assert by_code["bylaw_property_tax_b_rate"]["values"][-1] == {
        "fiscal_year": 2026,
        "value": 600.0,
        "page": 1,
    }


@pytest.mark.system
@pytest.mark.timeout(180)
def test_no_non_archive_test_file_embeds_real_archive_figures(
    finanzstatistik_archive: Path,
) -> None:
    """No test file outside ``test_archive.py`` may embed figures from the archived files."""
    debt_pdfs, debt_2021, debt_xlsxs = _archive_debt_files(finanzstatistik_archive)
    _rt_pdfs, rt_xlsxs = _archive_realsteuer_files(finanzstatistik_archive)
    ww_csv = _archive_wegweiser_csv(finanzstatistik_archive)
    instance_dir = _find_instance_for_ags(EXPECTED_TARGET_AGS)
    instance = load_instance(instance_dir)
    debt_source = load_source(instance_dir, "core_budget_debt")
    rt_source = load_source(instance_dir, "real_tax_comparison")
    rt_csv = instance_dir / "sources" / "real_tax_comparison_2004_2011.csv"

    # Collect every non-trivial figure from the target municipality's real rows across all sources.
    forbidden_values: set[Decimal] = set()
    for path in debt_pdfs:
        for wb in read_debt_pdf(path):
            rec = match_debt_record(
                wb, ars=instance.area.ars, state_code=debt_source.state_code, filename=path.name
            )
            for _, val in rec.to_indicator_values():
                forbidden_values.add(val.normalize())
                if wb.unit_multiplier > 1 and val != 0:
                    forbidden_values.add((val / Decimal(wb.unit_multiplier)).normalize())

    for path in (debt_2021, *debt_xlsxs):
        wb = read_debt_workbook(path)
        rec = match_debt_record(
            wb, ars=instance.area.ars, state_code=debt_source.state_code, filename=path.name
        )
        for _, val in rec.to_indicator_values():
            forbidden_values.add(val.normalize())
            if wb.unit_multiplier > 1 and val != 0:
                forbidden_values.add((val / Decimal(wb.unit_multiplier)).normalize())

    for tr in read_real_tax_transcription(rt_csv):
        for _, val in tr.record.to_indicator_values():
            forbidden_values.add(val.normalize())

    for path in rt_xlsxs:
        rt_wb = read_real_tax_workbook(path)
        rt_rec = match_real_tax_record(
            rt_wb, ars=instance.area.ars, state_code=rt_source.state_code, filename=path.name
        )
        for _, val in rt_rec.to_indicator_values():
            forbidden_values.add(val.normalize())

    ww_export = read_wegweiser_csv(ww_csv)
    for obs in ww_export.records:
        if obs.value is not None:
            forbidden_values.add(obs.value.normalize())

    _haushalt_root, bylaw_pdfs, _plan_pdfs = _archive_bylaw_files(finanzstatistik_archive)
    for bylaw_pdf in bylaw_pdfs:
        bylaw_rates = read_bylaw_pdf(bylaw_pdf)
        for _, val in bylaw_rates.to_indicator_values():
            forbidden_values.add(val.normalize())

    # Ignore small integers (-99..99), calendar years (2000..2100), common round multiples
    # (powers of 10, multiples of 500_000, standard tax rates / POSIX mode 0o755 = 493) that
    # naturally appear in synthetic arithmetic or file permissions.
    def _is_meaningful_real_figure(val: Decimal) -> bool:
        if val == val.to_integral_value():
            iv = int(val)
            if -99 <= iv <= 99 or 2000 <= iv <= 2100:
                return False
            if iv > 0 and set(str(iv)) <= {"0", "1"} and str(iv).count("1") == 1:
                return False
            if iv > 0 and iv % 500_000 == 0:
                return False
            if iv in {
                200,
                250,
                280,
                300,
                310,
                340,
                350,
                360,
                370,
                400,
                450,
                493,
                500,
                600,
                1500,
                2000,
            }:
                return False
        return True

    forbidden = {v for v in forbidden_values if _is_meaningful_real_figure(v)}
    assert forbidden

    german_num_re = re.compile(r"^[+-]?(?:\d{1,3}(?:\.\d{3})+|\d+)(?:,\d+)?$")
    plain_num_re = re.compile(r"^[+-]?\d+(?:\.\d+)?$")
    tests_root = Path(__file__).resolve().parents[1]
    this_file = Path(__file__).resolve()

    hits: list[str] = []
    for py_file in sorted(tests_root.rglob("*.py")):
        if py_file.resolve() == this_file:
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and not isinstance(node.value, bool):
                val_dec: Decimal | None = None
                if isinstance(node.value, (int, float)):
                    val_dec = Decimal(str(node.value)).normalize()
                elif isinstance(node.value, str):
                    s = node.value.strip()
                    if german_num_re.fullmatch(s) and ("." in s or "," in s):
                        val_dec = Decimal(s.replace(".", "").replace(",", ".")).normalize()
                    elif plain_num_re.fullmatch(s):
                        val_dec = Decimal(s).normalize()
                if val_dec is not None and val_dec in forbidden:
                    hits.append(
                        f"{py_file.relative_to(tests_root)}:{node.lineno} literal {node.value!r}"
                    )
            elif (
                isinstance(node, ast.UnaryOp)
                and isinstance(node.op, ast.USub)
                and isinstance(node.operand, ast.Constant)
                and isinstance(node.operand.value, (int, float))
                and not isinstance(node.operand.value, bool)
            ):
                neg_dec = (-Decimal(str(node.operand.value))).normalize()
                if neg_dec in forbidden:
                    hits.append(
                        f"{py_file.relative_to(tests_root)}:{node.lineno} literal -{node.operand.value!r}"
                    )

    assert not hits, "Real archived figures found in non-archive tests:\n" + "\n".join(hits)
