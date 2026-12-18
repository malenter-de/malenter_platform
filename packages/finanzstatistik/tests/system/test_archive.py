"""System tests against the archived official finance-statistics files.

Reads the datasets data root pointed to by ``FINANZSTATISTIK_ARCHIVE`` and
skips cleanly when the environment variable is unset. Only the two reference
figures permitted by the specification (2024 core-budget debt total and per
inhabitant for key ``01055028``) appear here.
"""

from __future__ import annotations

import ast
import re
import subprocess
import sys
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import psycopg
import pytest

from finanzstatistik.debt_reader import read_debt_workbook
from finanzstatistik.instance import ars_to_ags, load_instance, load_source
from finanzstatistik.load import match_debt_record, prepare_files
from finanzstatistik.wegweiser_reader import read_wegweiser_csv
from malenter import db

REPO_ROOT = Path(__file__).resolve().parents[4]
EXPECTED_TARGET_AGS = "01055028"
EXPECTED_2024_DEBT_TOTAL_EUR = Decimal("19659197")
EXPECTED_2024_DEBT_PER_RESIDENT_WHOLE_EUR = Decimal("1803")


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


def _archive_debt_files(archive_root: Path) -> tuple[list[Path], Path]:
    debt_root = archive_root / "OPENDATA_SH" / "SCHULDEN_KERNHAUSHALTE"
    assert debt_root.is_dir(), f"Missing debt archive directory: {debt_root}"
    files_2022_2024: list[Path] = []
    for year in (2022, 2023, 2024):
        matches = sorted((debt_root / str(year)).glob("*.xlsx"))
        assert len(matches) == 1, f"Expected 1 debt .xlsx for {year}, found {matches}"
        files_2022_2024.append(matches[0])
    matches_2021 = sorted((debt_root / "2021").glob("*.xlsx"))
    assert len(matches_2021) == 1, f"Expected 1 debt .xlsx for 2021, found {matches_2021}"
    return files_2022_2024, matches_2021[0]


def _archive_wegweiser_csv(archive_root: Path) -> Path:
    ww_root = archive_root / "WEGWEISER_KOMMUNE"
    assert ww_root.is_dir(), f"Missing Wegweiser archive directory: {ww_root}"
    csvs = sorted(ww_root.glob("FINANZEN_*/*/*.csv"))
    assert csvs, f"No Wegweiser finance CSV found under {ww_root}"
    return csvs[-1]


@pytest.mark.system
@pytest.mark.timeout(30)
def test_archive_files_parse_and_find_expected_2024_debt_figures(
    finanzstatistik_archive: Path,
) -> None:
    """2021-2024 debt workbooks and Wegweiser CSV parse cleanly; 2021 yields non-public indicators only."""
    debt_files, debt_2021 = _archive_debt_files(finanzstatistik_archive)
    ww_csv = _archive_wegweiser_csv(finanzstatistik_archive)

    instance_dir = _find_instance_for_ags(EXPECTED_TARGET_AGS)
    instance = load_instance(instance_dir)
    debt_source = load_source(instance_dir, "core_budget_debt")
    ww_source = load_source(instance_dir, "wegweiser_finances")

    wb_2021 = read_debt_workbook(debt_2021)
    assert wb_2021.fiscal_year == 2021
    assert len(wb_2021.records) > 1000
    rec_2021 = match_debt_record(
        wb_2021,
        ars=instance.area.ars,
        state_code=debt_source.state_code,
        filename=debt_2021.name,
    )
    assert rec_2021.total_eur is None
    assert rec_2021.per_resident_eur is None
    assert {code for code, _ in rec_2021.to_indicator_values()} == {
        "debt_non_public_total",
        "debt_investment_credits",
        "debt_cash_credits",
    }

    debt_2024_rec = None
    for path in debt_files:
        wb = read_debt_workbook(path)
        assert len(wb.records) > 1000
        rec = match_debt_record(
            wb,
            ars=instance.area.ars,
            state_code=debt_source.state_code,
            filename=path.name,
        )
        if wb.fiscal_year == 2024:
            debt_2024_rec = rec

    assert debt_2024_rec is not None
    assert debt_2024_rec.total_eur == EXPECTED_2024_DEBT_TOTAL_EUR
    assert debt_2024_rec.per_resident_eur is not None
    assert (
        debt_2024_rec.per_resident_eur.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        == EXPECTED_2024_DEBT_PER_RESIDENT_WHOLE_EUR
    )

    prepared_debt = prepare_files([debt_2021, *debt_files], instance=instance, source=debt_source)
    assert [p.years[0].fiscal_year for p in prepared_debt] == [2021, 2022, 2023, 2024]

    ww_export = read_wegweiser_csv(ww_csv)
    assert 2024 in ww_export.years
    ww_2024_debt = [
        obs
        for obs in ww_export.records
        if obs.fiscal_year == 2024 and obs.indicator == "wegweiser_debt_core_per_resident"
    ]
    assert len(ww_2024_debt) == 1
    assert ww_2024_debt[0].value == EXPECTED_2024_DEBT_PER_RESIDENT_WHOLE_EUR

    prepared_ww = prepare_files([ww_csv], instance=instance, source=ww_source)
    assert len(prepared_ww) == 1


@pytest.mark.system
@pytest.mark.timeout(60)
def test_archive_loads_debt_2022_to_2024_and_wegweiser_into_database(
    finanzstatistik_archive: Path,
    database_url: str,
    cli_database_env: dict[str, str],
) -> None:
    """Requirement 9 + M2: load 2021-2024 debt files and Wegweiser export and verify the 2024 figures."""
    db.upgrade(database_url, "head")
    debt_files, debt_2021 = _archive_debt_files(finanzstatistik_archive)
    ww_csv = _archive_wegweiser_csv(finanzstatistik_archive)
    instance_dir = _find_instance_for_ags(EXPECTED_TARGET_AGS)

    debt_cmd = [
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
        str(debt_2021),
        *(str(p) for p in debt_files),
    ]
    debt_run = subprocess.run(
        debt_cmd, env=cli_database_env, capture_output=True, text=True, check=False
    )
    assert debt_run.returncode == 0, debt_run.stderr
    assert len(debt_run.stdout.strip().splitlines()) == 4

    ww_cmd = [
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
    ]
    ww_run = subprocess.run(
        ww_cmd, env=cli_database_env, capture_output=True, text=True, check=False
    )
    assert ww_run.returncode == 0, ww_run.stderr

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

        years_loaded = [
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
        assert years_loaded == [2021, 2022, 2023, 2024]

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

    # Second run of both commands changes nothing.
    debt_run_2 = subprocess.run(
        debt_cmd, env=cli_database_env, capture_output=True, text=True, check=False
    )
    assert debt_run_2.returncode == 0, debt_run_2.stderr
    assert all(": unchanged " in line for line in debt_run_2.stdout.strip().splitlines())

    ww_run_2 = subprocess.run(
        ww_cmd, env=cli_database_env, capture_output=True, text=True, check=False
    )
    assert ww_run_2.returncode == 0, ww_run_2.stderr
    assert ": unchanged " in ww_run_2.stdout


@pytest.mark.system
@pytest.mark.timeout(30)
def test_no_non_archive_test_file_embeds_real_archive_figures(
    finanzstatistik_archive: Path,
) -> None:
    """No test file outside ``test_archive.py`` may embed figures from the archived files (M1)."""
    debt_files, debt_2021 = _archive_debt_files(finanzstatistik_archive)
    ww_csv = _archive_wegweiser_csv(finanzstatistik_archive)
    instance_dir = _find_instance_for_ags(EXPECTED_TARGET_AGS)
    instance = load_instance(instance_dir)
    debt_source = load_source(instance_dir, "core_budget_debt")

    # Collect every non-trivial figure from the target municipality's real debt rows
    # (both raw thousands and scaled euros) and its real Wegweiser CSV cells.
    forbidden_values: set[Decimal] = set()
    for path in (debt_2021, *debt_files):
        wb = read_debt_workbook(path)
        rec = match_debt_record(
            wb,
            ars=instance.area.ars,
            state_code=debt_source.state_code,
            filename=path.name,
        )
        for _, val in rec.to_indicator_values():
            forbidden_values.add(val.normalize())
            if wb.unit_multiplier > 1 and val != 0:
                forbidden_values.add((val / Decimal(wb.unit_multiplier)).normalize())

    ww_export = read_wegweiser_csv(ww_csv)
    for obs in ww_export.records:
        if obs.value is not None:
            forbidden_values.add(obs.value.normalize())

    # Ignore small integers (-99..99), calendar years (2000..2100), and round powers of 10
    # that naturally appear in synthetic arithmetic (0, 100, 1000, ...).
    def _is_meaningful_real_figure(val: Decimal) -> bool:
        if val == val.to_integral_value():
            iv = int(val)
            if -99 <= iv <= 99 or 2000 <= iv <= 2100:
                return False
            if iv > 0 and set(str(iv)) <= {"0", "1"} and str(iv).count("1") == 1:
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
