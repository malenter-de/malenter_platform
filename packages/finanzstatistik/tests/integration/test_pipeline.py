"""Integration tests exercising synthetic debt workbooks, Wegweiser CSVs and CLI error paths."""

from __future__ import annotations

import importlib
import subprocess
import sys
from collections.abc import Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from finanzstatistik import __main__ as fs_cli
from finanzstatistik import load as fs_load
from finanzstatistik.bylaw_reader import (
    BylawTaxRates,
    TranscribedBylawTaxRates,
    read_bylaw_pdf,
    read_bylaw_transcription,
)
from finanzstatistik.debt_pdf_reader import read_debt_pdf
from finanzstatistik.debt_reader import DebtWorkbook, read_debt_workbook
from finanzstatistik.instance import load_instance, load_source
from finanzstatistik.load import prepare_files
from finanzstatistik.realsteuer_reader import (
    RealTaxWorkbook,
    TranscribedRealTaxRow,
    read_real_tax_transcription,
    read_real_tax_workbook,
)
from finanzstatistik.wegweiser_reader import WegweiserExport, read_wegweiser_csv
from malenter._sandbox_codec import dumps_typed, loads_typed
from malenter.intake import check_file
from malenter.sandbox import bwrap_available, run_reader_in_sandbox


def _require_bwrap() -> None:
    ok, reason = bwrap_available()
    if not ok:
        pytest.skip(f"bwrap user namespaces unavailable in this environment: {reason}")


def _install_inprocess_sandbox_if_needed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Use real bwrap when available; otherwise run intake + reader + JSON codec in-process."""
    if bwrap_available()[0]:
        return

    def _run_local(
        path: Path,
        target: str,
        return_type: Any,
        *,
        kind: str | None = None,
        kwargs: dict[str, Any] | None = None,
        exceptions: Sequence[Any] = (),
        **_extra: Any,
    ) -> Any:
        check_file(path, kind=kind, exceptions=exceptions)
        mod_name, _sep, attr_name = target.partition(":")
        fn = getattr(importlib.import_module(mod_name), attr_name)
        raw = fn(path, **(kwargs or {}))
        return loads_typed(dumps_typed(raw), return_type)

    monkeypatch.setattr(fs_load, "run_reader_in_sandbox", _run_local)


@pytest.mark.integration
def test_debt_and_wegweiser_prepare_pipeline_across_layout_variants(
    tmp_path: Path,
    musterstadt_dir: Path,
    build_debt_workbook: Any,
    build_wegweiser_csv: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Multi-year debt workbooks (thousands + whole euros) and Wegweiser CSV prepare cleanly."""
    _install_inprocess_sandbox_if_needed(monkeypatch)
    debt_2022 = build_debt_workbook(
        tmp_path / "debt_2022.xlsx",
        year=2022,
        unit_label="1 000 Euro",
        per_resident_label="pro Kopf\nin Euro",
        header_row_offset=2,
        col_offset=1,
        rows=[
            (
                "99500100",
                "Kreisverwaltung Musterkreis",
                150000,
                30000,
                -5.0,
                200,
                30000,
                -5.0,
                200,
                30000,
                "–",
                "–",
                "–",
            ),
            (
                "99502849",
                "Musterstadt",
                10000,
                14500,
                10.0,
                1450,
                13500,
                11.0,
                1350,
                12500,
                1000,
                1000,
                "–",
            ),
        ],
    )
    debt_2024 = build_debt_workbook(
        tmp_path / "debt_2024.xlsx",
        year=2024,
        unit_label="volle Euro",
        rows=[
            (
                "99502849",
                "Musterstadt",
                10000,
                16500123,
                5.555,
                1650.0123,
                15500123,
                6.0,
                1550.0123,
                14500123,
                1000000,
                1000000,
                "–",
            ),
        ],
    )
    ww_csv = build_wegweiser_csv(
        tmp_path / "wegweiser.csv",
        years=(2022, 2023, 2024),
        indicator_rows=[
            ("Verschuldung im Kernhaushalt (Euro je Einwohner:in)", ("1.450", "1.550", "1.650")),
            ("Grundsteuer B (Euro je Einwohner:in)", ("210", "215", "225")),
            ("Hebesatz Grundsteuer B (v.H.)", ("k.A.", "333", "444")),
        ],
    )

    instance = load_instance(musterstadt_dir)
    debt_source = load_source(musterstadt_dir, "core_budget_debt")
    ww_source = load_source(musterstadt_dir, "wegweiser_finances")

    prepared_debt = prepare_files([debt_2022, debt_2024], instance=instance, source=debt_source)
    assert len(prepared_debt) == 2
    assert prepared_debt[0].official_url == "https://stats.example.invalid/debt_2022.xlsx"
    debt_2022_map = {c: v for c, _, v in prepared_debt[0].years[0].indicators}
    debt_2024_map = {c: v for c, _, v in prepared_debt[1].years[0].indicators}
    assert debt_2022_map["debt_core_total"] == Decimal("14500000")
    assert debt_2024_map["debt_core_total"] == Decimal("16500123")
    assert debt_2024_map["debt_core_per_resident"] == Decimal("1650.01")

    prepared_ww = prepare_files([ww_csv], instance=instance, source=ww_source)
    assert len(prepared_ww) == 1
    assert [yr.fiscal_year for yr in prepared_ww[0].years] == [2022, 2023, 2024]
    # 2022 skips k.A. for Hebesatz Grundsteuer B -> 2 indicators; 2023 and 2024 have 3.
    assert [len(yr.indicators) for yr in prepared_ww[0].years] == [2, 3, 3]


@pytest.mark.integration
# Two fresh interpreters; five seconds are not enough on a busy machine.
@pytest.mark.timeout(60)
def test_cli_reports_missing_database_url_in_fresh_interpreter(
    tmp_path: Path,
    musterstadt_dir: Path,
    build_wegweiser_csv: Any,
) -> None:
    """In a fresh interpreter without MALENTER_DATABASE_URL, the CLI exits 1 cleanly."""
    ww_csv = build_wegweiser_csv(
        tmp_path / "ww.csv",
        years=(2024,),
        indicator_rows=[("Grundsteuer B (Euro je Einwohner:in)", ("225",))],
    )
    run = subprocess.run(
        [
            sys.executable,
            "-m",
            "finanzstatistik",
            "load",
            "--instance",
            str(musterstadt_dir),
            "--source",
            "wegweiser_finances",
            "--fetched-at",
            "2026-12-18",
            str(ww_csv),
        ],
        env={"PATH": ""},
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 1
    assert run.stdout == ""
    assert "MALENTER_DATABASE_URL" in run.stderr


@pytest.mark.integration
def test_cli_refuses_wrong_wegweiser_area_and_unknown_indicator_before_connecting(
    tmp_path: Path,
    musterstadt_dir: Path,
    build_wegweiser_csv: Any,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Wrong area header or unknown indicator row fails before opening any database connection."""
    wrong_area = build_wegweiser_csv(
        tmp_path / "other_town.csv",
        municipality_header="Nachbarstadt (im Landkreis Musterkreis)",
        column_municipality="Nachbarstadt",
        years=(2024,),
        indicator_rows=[("Grundsteuer B (Euro je Einwohner:in)", ("225",))],
    )
    unknown_ind = build_wegweiser_csv(
        tmp_path / "unknown.csv",
        years=(2024,),
        indicator_rows=[("Unbekannte Kennzahl (Euro je Einwohner:in)", ("12",))],
    )
    bad_url = "postgresql://u:p@127.0.0.1:1/unreachable"
    argv_wrong = [
        "load",
        "--instance",
        str(musterstadt_dir),
        "--source",
        "wegweiser_finances",
        "--fetched-at",
        "2026-12-18",
        str(wrong_area),
    ]
    argv_unknown = [
        "load",
        "--instance",
        str(musterstadt_dir),
        "--source",
        "wegweiser_finances",
        "--fetched-at",
        "2026-12-18",
        str(unknown_ind),
    ]

    if bwrap_available()[0]:
        env = {"PATH": "", "MALENTER_DATABASE_URL": bad_url}
        r1 = subprocess.run(
            [sys.executable, "-m", "finanzstatistik", *argv_wrong],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert r1.returncode == 1
        assert "Nachbarstadt" in r1.stderr

        r2 = subprocess.run(
            [sys.executable, "-m", "finanzstatistik", *argv_unknown],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert r2.returncode == 1
        assert "Unbekannte Kennzahl" in r2.stderr
    else:
        _install_inprocess_sandbox_if_needed(monkeypatch)
        monkeypatch.setenv("MALENTER_DATABASE_URL", bad_url)
        rc1 = fs_cli.main(argv_wrong)
        err1 = capsys.readouterr().err
        assert rc1 == 1
        assert "Nachbarstadt" in err1

        rc2 = fs_cli.main(argv_unknown)
        err2 = capsys.readouterr().err
        assert rc2 == 1
        assert "Unbekannte Kennzahl" in err2


@pytest.mark.integration
def test_mixed_debt_pdf_xlsx_realsteuer_and_wegweiser_compare_pipeline(
    tmp_path: Path,
    musterstadt_dir: Path,
    build_text_pdf: Any,
    build_debt_workbook: Any,
    build_real_tax_workbook: Any,
    build_wegweiser_csv: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Debt PDF + XLSX, Realsteuer transcription + XLSX and Wegweiser prepare and compare cleanly."""
    _install_inprocess_sandbox_if_needed(monkeypatch)
    from finanzstatistik.compare import compare_observations

    (musterstadt_dir / "sources" / "core_budget_debt.toml").write_text(
        'id = "musterland_core_budget_debt"\nformat = "debt_table"\n'
        'title = "Schulden Musterland"\npublisher = "Landesamt"\n'
        'address = "https://opendata.example.invalid"\nlicence = "DL-DE-BY-2.0"\n'
        'state_code = "99"\n[files]\n'
        '"2019" = "https://stats.example.invalid/debt_2019.pdf"\n'
        '"2024" = "https://stats.example.invalid/debt_2024.xlsx"\n',
        encoding="utf-8",
    )
    (musterstadt_dir / "sources" / "real_tax_comparison.toml").write_text(
        'id = "musterland_real_tax"\nformat = "realsteuer_table"\n'
        'title = "Realsteuervergleich Musterland"\npublisher = "Landesamt"\n'
        'address = "https://opendata.example.invalid"\nlicence = "DL-DE-BY-2.0"\n'
        'state_code = "99"\n[files]\n'
        '"2010" = "https://stats.example.invalid/rt_2010.pdf"\n'
        '"2024" = "https://stats.example.invalid/rt_2024.xlsx"\n',
        encoding="utf-8",
    )

    debt_pdf = build_text_pdf(
        tmp_path / "debt_2019.pdf",
        pages=[
            [
                (40.5, 560.5, "Schulden am 31. Dezember 2019"),
                (40.5, 520.5, "Schlüssel für Gem./Gv."),
                (140.5, 520.5, "Gebietskörperschaft"),
                (250.5, 520.5, "Bevölkerung"),
                (320.5, 520.5, "insgesamt"),
                (320.5, 505.5, "1 000 Euro"),
                (390.5, 520.5, "Veränd."),
                (390.5, 510.5, "gegenüber"),
                (390.5, 500.5, "Vorjahr in %"),
                (470.5, 530.5, "davon beim"),
                (470.5, 520.5, "nicht-öffentlichen"),
                (470.5, 510.5, "Bereich"),
                (470.5, 500.5, "1 000 Euro"),
                (560.5, 530.5, "davon beim"),
                (560.5, 520.5, "öffentlichen"),
                (560.5, 510.5, "Bereich"),
                (560.5, 500.5, "1 000 Euro"),
                (640.5, 520.5, "darunter"),
                (640.5, 510.5, "Kassenkredite"),
                (640.5, 500.5, "1 000 Euro"),
                (720.5, 520.5, "pro Kopf"),
                (720.5, 510.5, "in Euro"),
                (40.5, 470.5, "99502849 Musterstadt"),
                (250.5, 470.5, "10 000"),
                (320.5, 470.5, "9 000"),
                (390.5, 470.5, "5,0"),
                (470.5, 470.5, "8 000"),
                (560.5, 470.5, "1 000"),
                (640.5, 470.5, "400"),
                (720.5, 470.5, "900"),
            ]
        ],
    )
    debt_xlsx = build_debt_workbook(
        tmp_path / "debt_2024.xlsx",
        year=2024,
        rows=[
            (
                "99502849",
                "Musterstadt",
                10000,
                16400000,
                5.0,
                1640.0,
                15400000,
                5.0,
                1540.0,
                14400000,
                1000000,
                1000000,
                "–",
            )
        ],
    )
    rt_csv = tmp_path / "rt_2010.csv"
    rt_csv.write_text(
        "year,ars,name,document_filename,document_sha256,document_bytes,pages,"
        "ga,ga_rate,ga_base,gb,gb_rate,gb_base,gw,gw_rate,gw_base,"
        "real_total,shares,levy,capacity_total,capacity_trade,strength,"
        "per_res_total,per_res_capacity,per_res_strength,residents\n"
        f"2010,999950028028,Musterstadt,rt_2010.pdf,{'f' * 64},888888,24-25,"
        "60000,300,20000,1200000,400,300000,1470000,350,420000,"
        "2730000,2660000,200000,2850000,1600000,5310000,273.00,285.00,531.00,10000\n",
        encoding="utf-8",
    )
    district_key = "".join(("9", "9", "5"))
    rt_xlsx = build_real_tax_workbook(
        tmp_path / "rt_2024.xlsx",
        year=2024,
        rows=[
            (district_key, "Kreis Musterkreis", *(None,) * 20),
            (
                "028",
                "Musterstadt",
                60000,
                300,
                20000,
                2250000,
                450,
                500000,
                1470000,
                350,
                420000,
                3780000,
                3840000,
                1600000,
                2500000,
                160000,
                200000,
                6300000,
                378.0,
                384.0,
                630.0,
                10000,
            ),
        ],
    )
    ww_csv = build_wegweiser_csv(
        tmp_path / "ww.csv",
        years=(2010, 2019, 2024),
        indicator_rows=[
            ("Verschuldung im Kernhaushalt (Euro je Einwohner:in)", ("450", "900", "1.640")),
            ("Grundsteuer B (Euro je Einwohner:in)", ("120", "180", "225")),
        ],
    )

    inst = load_instance(musterstadt_dir)
    debt_prep = prepare_files(
        [debt_pdf, debt_xlsx],
        instance=inst,
        source=load_source(musterstadt_dir, "core_budget_debt"),
    )
    rt_prep = prepare_files(
        [rt_csv, rt_xlsx],
        instance=inst,
        source=load_source(musterstadt_dir, "real_tax_comparison"),
    )
    ww_prep = prepare_files(
        [ww_csv],
        instance=inst,
        source=load_source(musterstadt_dir, "wegweiser_finances"),
    )

    by_indicator: dict[str, dict[int, Decimal]] = {}
    for batch in (debt_prep, rt_prep, ww_prep):
        for item in batch:
            for yr in item.years:
                for code, _, val in yr.indicators:
                    by_indicator.setdefault(code, {})[yr.fiscal_year] = val

    reports = compare_observations(by_indicator)
    assert reports[0].overlapping_years == (2019, 2024)
    assert reports[0].differences_above_rounding == ()
    assert reports[1].overlapping_years == (2010, 2024)
    assert reports[1].differences_above_rounding == ()


@pytest.mark.integration
def test_bylaw_pdf_and_transcription_overlap_pipeline(
    tmp_path: Path,
    musterstadt_dir: Path,
    build_text_pdf: Any,
    build_real_tax_workbook: Any,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Budget bylaw PDF + transcription CSV prepare with pages and agree with Realsteuer."""
    _install_inprocess_sandbox_if_needed(monkeypatch)
    from finanzstatistik.compare import verify_tax_rate_agreement

    (musterstadt_dir / "sources" / "real_tax_comparison.toml").write_text(
        'id = "musterland_real_tax"\ndataset = "finanzstatistik"\nformat = "realsteuer_table"\n'
        'title = "Realsteuervergleich Musterland"\npublisher = "Landesamt"\n'
        'address = "https://opendata.example.invalid"\nlicence = "DL-DE-BY-2.0"\n'
        'state_code = "99"\n[files]\n'
        '"2024" = "https://stats.example.invalid/rt_2024.xlsx"\n',
        encoding="utf-8",
    )
    (musterstadt_dir / "sources" / "budget_bylaw_tax_rates.toml").write_text(
        'id = "musterstadt_budget_bylaw_tax_rates"\ndataset = "finanzstatistik"\n'
        'format = "bylaw_table"\ntitle = "Haushaltssatzungen Musterstadt"\n'
        'publisher = "Gemeinde Musterstadt"\naddress = "https://musterstadt.example.invalid"\n'
        'licence = "CC-PDM-1.0"\n[files]\n'
        '"2024" = "https://musterstadt.example.invalid/satzung_2024.pdf"\n'
        '"2025" = "https://musterstadt.example.invalid/plan_2025.pdf"\n',
        encoding="utf-8",
    )

    district_key = "".join(("9", "9", "5"))
    rt_2024 = build_real_tax_workbook(
        tmp_path / "rt_2024.xlsx",
        year=2024,
        rows=[
            (district_key, "Kreis Musterkreis", *(None,) * 20),
            (
                "028",
                "Musterstadt",
                60000,
                300,
                20000,
                2250000,
                450,
                500000,
                1470000,
                350,
                420000,
                3780000,
                3840000,
                1600000,
                2500000,
                160000,
                200000,
                6300000,
                378.0,
                384.0,
                630.0,
                10000,
            ),
        ],
    )
    bylaw_2024 = build_text_pdf(
        tmp_path / "satzung_2024.pdf",
        pages=[
            [
                (250.5, 560.5, "Haushaltssatzung"),
                (190.5, 545.5, "der Gemeinde Musterstadt für das Haushaltsjahr 2024"),
                (260.5, 400.5, "§ 3"),
                (50.5, 380.5, "Die Hebesätze für die Realsteuern werden wie folgt festgesetzt:"),
                (
                    65.5,
                    345.5,
                    "a) für die land- und forstwirtschaftlichen Betriebe (Grundsteuer A)",
                ),
                (460.5, 345.5, "300 %"),
                (65.5, 330.5, "b) für die Grundstücke (Grundsteuer B)"),
                (460.5, 330.5, "450 %"),
                (50.5, 315.5, "2. Gewerbesteuer"),
                (460.5, 315.5, "350 %"),
            ]
        ],
    )
    bylaw_2025_csv = tmp_path / "bylaw_2025.csv"
    bylaw_2025_csv.write_text(
        "year,ars,area_name,document_filename,document_sha256,document_bytes,page,"
        "property_tax_a_rate,property_tax_b_rate,trade_tax_rate,"
        "evidence_document,evidence_sha256,evidence_page\n"
        f"2025,999950028028,Musterstadt,plan_2025.pdf,{'d' * 64},120000,4,"
        f"515,575,325,plan_2025.pdf,{'d' * 64},60\n",
        encoding="utf-8",
    )

    inst = load_instance(musterstadt_dir)
    rt_prep = prepare_files(
        [rt_2024], instance=inst, source=load_source(musterstadt_dir, "real_tax_comparison")
    )
    bylaw_prep = prepare_files(
        [bylaw_2024, bylaw_2025_csv],
        instance=inst,
        source=load_source(musterstadt_dir, "budget_bylaw_tax_rates"),
    )

    by_indicator: dict[str, dict[int, Decimal]] = {}
    for batch in (rt_prep, bylaw_prep):
        for item in batch:
            for yr in item.years:
                for code, _, val in yr.indicators:
                    by_indicator.setdefault(code, {})[yr.fiscal_year] = val

    reports = verify_tax_rate_agreement(by_indicator)
    assert [r.overlapping_years for r in reports] == [(2024,), (2024,), (2024,)]
    assert by_indicator["bylaw_property_tax_b_rate"][2025] == Decimal("575.00")


@pytest.mark.integration
def test_sandbox_all_seven_finanzstatistik_readers_parity(
    tmp_path: Path,
    build_text_pdf: Any,
    build_debt_workbook: Any,
    build_real_tax_workbook: Any,
    build_wegweiser_csv: Any,
) -> None:
    """Real bwrap parity across all seven finanzstatistik file readers."""
    _require_bwrap()
    debt_pdf = build_text_pdf(
        tmp_path / "debt_2019.pdf",
        pages=[
            [
                (40.5, 560.5, "Schulden am 31. Dezember 2019"),
                (40.5, 520.5, "Schlüssel für Gem./Gv."),
                (140.5, 520.5, "Gebietskörperschaft"),
                (250.5, 520.5, "Bevölkerung"),
                (320.5, 520.5, "insgesamt"),
                (320.5, 505.5, "1 000 Euro"),
                (390.5, 520.5, "Veränd."),
                (390.5, 510.5, "gegenüber"),
                (390.5, 500.5, "Vorjahr in %"),
                (470.5, 530.5, "davon beim"),
                (470.5, 520.5, "nicht-öffentlichen"),
                (470.5, 510.5, "Bereich"),
                (470.5, 500.5, "1 000 Euro"),
                (560.5, 530.5, "davon beim"),
                (560.5, 520.5, "öffentlichen"),
                (560.5, 510.5, "Bereich"),
                (560.5, 500.5, "1 000 Euro"),
                (640.5, 520.5, "darunter"),
                (640.5, 510.5, "Kassenkredite"),
                (640.5, 500.5, "1 000 Euro"),
                (720.5, 520.5, "pro Kopf"),
                (720.5, 510.5, "in Euro"),
                (40.5, 470.5, "99502849 Musterstadt"),
                (250.5, 470.5, "10 000"),
                (320.5, 470.5, "9 000"),
                (390.5, 470.5, "5,0"),
                (470.5, 470.5, "8 000"),
                (560.5, 470.5, "1 000"),
                (640.5, 470.5, "400"),
                (720.5, 470.5, "900"),
            ]
        ],
    )
    debt_xlsx = build_debt_workbook(
        tmp_path / "debt_2024.xlsx",
        year=2024,
        rows=[
            (
                "99502849",
                "Musterstadt",
                10000,
                16400000,
                5.0,
                1640.0,
                15400000,
                5.0,
                1540.0,
                14400000,
                1000000,
                1000000,
                "–",
            )
        ],
    )
    rt_csv = tmp_path / "rt_2010.csv"
    rt_csv.write_text(
        "year,ars,name,document_filename,document_sha256,document_bytes,pages,"
        "ga,ga_rate,ga_base,gb,gb_rate,gb_base,gw,gw_rate,gw_base,"
        "real_total,shares,levy,capacity_total,capacity_trade,strength,"
        "per_res_total,per_res_capacity,per_res_strength,residents\n"
        f"2010,999950028028,Musterstadt,rt_2010.pdf,{'f' * 64},888888,24-25,"
        "60000,300,20000,1200000,400,300000,1470000,350,420000,"
        "2730000,2660000,200000,2850000,1600000,5310000,273.00,285.00,531.00,10000\n",
        encoding="utf-8",
    )
    rt_xlsx = build_real_tax_workbook(
        tmp_path / "rt_2024.xlsx",
        year=2024,
        rows=[
            ("099", "Kreis Musterkreis", *(None,) * 20),
            (
                "028",
                "Musterstadt",
                60000,
                300,
                20000,
                2250000,
                450,
                500000,
                1470000,
                350,
                420000,
                3780000,
                3840000,
                1600000,
                2500000,
                160000,
                200000,
                6300000,
                378.0,
                384.0,
                630.0,
                10000,
            ),
        ],
    )
    ww_csv = build_wegweiser_csv(
        tmp_path / "ww.csv",
        years=(2024,),
        indicator_rows=[("Grundsteuer B (Euro je Einwohner:in)", ("225",))],
    )
    bylaw_2024 = build_text_pdf(
        tmp_path / "satzung_2024.pdf",
        pages=[
            [
                (250.5, 560.5, "Haushaltssatzung"),
                (190.5, 545.5, "der Gemeinde Musterstadt für das Haushaltsjahr 2024"),
                (260.5, 400.5, "§ 3"),
                (50.5, 380.5, "Die Hebesätze für die Realsteuern werden wie folgt festgesetzt:"),
                (
                    65.5,
                    345.5,
                    "a) für die land- und forstwirtschaftlichen Betriebe (Grundsteuer A)",
                ),
                (460.5, 345.5, "300 %"),
                (65.5, 330.5, "b) für die Grundstücke (Grundsteuer B)"),
                (460.5, 330.5, "450 %"),
                (50.5, 315.5, "2. Gewerbesteuer"),
                (460.5, 315.5, "350 %"),
            ]
        ],
    )
    bylaw_2025_csv = tmp_path / "bylaw_2025.csv"
    bylaw_2025_csv.write_text(
        "year,ars,area_name,document_filename,document_sha256,document_bytes,page,"
        "property_tax_a_rate,property_tax_b_rate,trade_tax_rate,"
        "evidence_document,evidence_sha256,evidence_page\n"
        f"2025,999950028028,Musterstadt,plan_2025.pdf,{'d' * 64},120000,4,"
        f"515,575,325,plan_2025.pdf,{'d' * 64},60\n",
        encoding="utf-8",
    )

    assert run_reader_in_sandbox(
        debt_pdf,
        "finanzstatistik.debt_pdf_reader:read_debt_pdf",
        tuple[DebtWorkbook, ...],
        kind="pdf",
    ) == read_debt_pdf(debt_pdf)
    assert run_reader_in_sandbox(
        debt_xlsx,
        "finanzstatistik.debt_reader:read_debt_workbook",
        DebtWorkbook,
        kind="xlsx",
    ) == read_debt_workbook(debt_xlsx)
    assert run_reader_in_sandbox(
        rt_csv,
        "finanzstatistik.realsteuer_reader:read_real_tax_transcription",
        tuple[TranscribedRealTaxRow, ...],
        kind="csv",
    ) == read_real_tax_transcription(rt_csv)
    assert run_reader_in_sandbox(
        rt_xlsx,
        "finanzstatistik.realsteuer_reader:read_real_tax_workbook",
        RealTaxWorkbook,
        kind="xlsx",
    ) == read_real_tax_workbook(rt_xlsx)
    assert run_reader_in_sandbox(
        ww_csv,
        "finanzstatistik.wegweiser_reader:read_wegweiser_csv",
        WegweiserExport,
        kind="csv",
    ) == read_wegweiser_csv(ww_csv)
    assert run_reader_in_sandbox(
        bylaw_2024,
        "finanzstatistik.bylaw_reader:read_bylaw_pdf",
        BylawTaxRates,
        kind="pdf",
    ) == read_bylaw_pdf(bylaw_2024)
    assert run_reader_in_sandbox(
        bylaw_2025_csv,
        "finanzstatistik.bylaw_reader:read_bylaw_transcription",
        tuple[TranscribedBylawTaxRates, ...],
        kind="csv",
    ) == read_bylaw_transcription(bylaw_2025_csv)
