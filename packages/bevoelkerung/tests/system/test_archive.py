"""System tests against the archived official population workbooks.

Reads the directory pointed to by ``POPULATION_ARCHIVE`` and skips cleanly when
the environment variable is unset.
"""

from __future__ import annotations

import subprocess
import sys
from datetime import date
from pathlib import Path

import psycopg
import pytest

from bevoelkerung.instance import ars_to_ags, load_instance, load_source
from bevoelkerung.load import prepare_files, verify_overlap
from bevoelkerung.reader import read_timeline_csv, read_workbook
from malenter import db

REPO_ROOT = Path(__file__).resolve().parents[4]
EXPECTED_TARGET_AGS = "01055028"
EXPECTED_ARCHIVE_FIGURES: dict[date, tuple[int, str]] = {
    date(2018, 12, 31): (10773, "Zensus 2011"),
    date(2019, 12, 31): (10864, "Zensus 2011"),
    date(2020, 12, 31): (10895, "Zensus 2011"),
    date(2021, 12, 31): (10851, "Zensus 2011"),
    date(2022, 12, 31): (10836, "Zensus 2022"),
    date(2023, 12, 31): (10881, "Zensus 2022"),
    date(2024, 12, 31): (10858, "Zensus 2022"),
    date(2025, 12, 31): (10842, "Zensus 2022"),
}
EXPECTED_HISTORY_SPOT_CHECKS: dict[date, tuple[int, str]] = {
    date(2000, 12, 31): (10720, "Volkszählung 1987"),
    date(2003, 12, 31): (10763, "Volkszählung 1987"),
    date(2010, 12, 31): (10810, "Volkszählung 1987"),
    date(2011, 12, 31): (10489, "Zensus 2011"),
    date(2017, 12, 31): (10607, "Zensus 2011"),
    date(2018, 12, 31): (10773, "Zensus 2011"),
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


@pytest.mark.system
@pytest.mark.timeout(30)
def test_archive_workbooks_parse_all_eight_years_and_match_expected_figures(
    population_archive: Path,
) -> None:
    """Every archived A I 2 workbook (2018-2025) parses cleanly and prepares against the instance."""
    xlsx_files = sorted(population_archive.glob("*-12-31/*.xlsx"))
    assert len(xlsx_files) == 8, (
        f"Expected 8 workbooks under {population_archive}, found {len(xlsx_files)}"
    )

    observed: dict[date, tuple[int, str]] = {}
    for xlsx_path in xlsx_files:
        wb = read_workbook(xlsx_path)
        assert len(wb.records) > 1000
        matches = [rec for rec in wb.records if rec.ags == EXPECTED_TARGET_AGS]
        assert len(matches) == 1, f"{xlsx_path.name}: expected 1 match for {EXPECTED_TARGET_AGS}"
        observed[wb.reference_date] = (matches[0].total, wb.basis)

    assert observed == EXPECTED_ARCHIVE_FIGURES

    instance_dir = _find_instance_for_ags(EXPECTED_TARGET_AGS)
    instance = load_instance(instance_dir)
    source = load_source(instance_dir, "population")
    prepared = prepare_files(xlsx_files, instance=instance, source=source)
    assert {p.workbook.reference_date: (p.record.total, p.workbook.basis) for p in prepared} == (
        EXPECTED_ARCHIVE_FIGURES
    )


@pytest.mark.system
@pytest.mark.timeout(60)
def test_archive_loads_all_eight_years_into_database(
    population_archive: Path,
    database_url: str,
    cli_database_env: dict[str, str],
) -> None:
    """Requirement 7: load all eight archived files into PostgreSQL and verify dates, counts and censuses."""
    db.upgrade(database_url, "head")
    xlsx_files = sorted(population_archive.glob("*-12-31/*.xlsx"))
    assert len(xlsx_files) == 8
    instance_dir = _find_instance_for_ags(EXPECTED_TARGET_AGS)

    cmd = [
        sys.executable,
        "-m",
        "bevoelkerung",
        "load",
        "--instance",
        str(instance_dir),
        "--source",
        "population",
        "--fetched-at",
        "2026-12-17",
        *(str(p) for p in xlsx_files),
    ]
    first = subprocess.run(cmd, env=cli_database_env, capture_output=True, text=True, check=False)
    assert first.returncode == 0, first.stderr
    assert len(first.stdout.strip().splitlines()) == 8

    with psycopg.connect(database_url) as conn:
        rows = conn.execute(
            """
            SELECT p.reference_date, p.residents, p.male, p.female, p.basis, d.kind, d.official_url
            FROM bevoelkerung.population p
            JOIN core.document d ON d.id = p.document_id
            ORDER BY p.reference_date
            """
        ).fetchall()

    assert len(rows) == 8
    observed: dict[date, tuple[int, str]] = {}
    for ref_date, residents, male, female, basis, kind, official_url in rows:
        assert male + female == residents
        assert kind == "population"
        assert official_url.startswith("https://")
        observed[ref_date] = (residents, basis)
    assert observed == EXPECTED_ARCHIVE_FIGURES

    # Second load of the same eight files changes nothing.
    second = subprocess.run(cmd, env=cli_database_env, capture_output=True, text=True, check=False)
    assert second.returncode == 0, second.stderr
    assert all(": unchanged " in line for line in second.stdout.strip().splitlines())


def _resolve_history_csv(archive_path: Path) -> Path:
    if archive_path.is_file():
        return archive_path
    candidates = sorted(p for p in archive_path.rglob("*") if p.is_file() and p.name == "770")
    assert len(candidates) == 1, (
        f"Expected one timeline CSV under {archive_path}, found {candidates}"
    )
    return candidates[0]


@pytest.mark.system
@pytest.mark.timeout(30)
def test_archive_history_csv_parses_all_26_years_and_agrees_with_all_eight_workbooks(
    population_archive: Path,
    population_history_archive: Path,
) -> None:
    """Real 2000-2025 CSV parses all three census eras and agrees with every 2018-2025 workbook."""
    csv_path = _resolve_history_csv(population_history_archive)
    timeline = read_timeline_csv(csv_path)
    assert len(timeline.figures) == 26
    by_date = {fig.reference_date: (fig.residents, fig.basis) for fig in timeline.figures}

    for expected_date, expected_val in EXPECTED_HISTORY_SPOT_CHECKS.items():
        assert by_date[expected_date] == expected_val
    for expected_date, expected_val in EXPECTED_ARCHIVE_FIGURES.items():
        assert by_date[expected_date] == expected_val

    xlsx_files = sorted(population_archive.glob("*-12-31/*.xlsx"))
    assert len(xlsx_files) == 8
    workbooks = [read_workbook(p) for p in xlsx_files]

    instance_dir = _find_instance_for_ags(EXPECTED_TARGET_AGS)
    instance = load_instance(instance_dir)
    verified = verify_overlap(
        workbooks,
        timeline,
        ars=instance.area.ars,
        expected_area_name=instance.area.name,
    )
    assert verified == tuple(sorted(EXPECTED_ARCHIVE_FIGURES))

    hist_source = load_source(instance_dir, "population_history")
    prepared = prepare_files([csv_path], instance=instance, source=hist_source)
    assert len(prepared) == 26
    assert all(p.male is None and p.female is None for p in prepared)


@pytest.mark.system
@pytest.mark.timeout(60)
def test_archive_loads_both_sources_and_keeps_workbooks_for_2018_to_2025(
    population_archive: Path,
    population_history_archive: Path,
    database_url: str,
    cli_database_env: dict[str, str],
) -> None:
    """Loading workbooks then CSV leaves 2000-2017 from CSV (null sex) and 2018-2025 from workbooks."""
    db.upgrade(database_url, "head")
    xlsx_files = sorted(population_archive.glob("*-12-31/*.xlsx"))
    csv_path = _resolve_history_csv(population_history_archive)
    instance_dir = _find_instance_for_ags(EXPECTED_TARGET_AGS)

    wb_run = subprocess.run(
        [
            sys.executable,
            "-m",
            "bevoelkerung",
            "load",
            "--instance",
            str(instance_dir),
            "--source",
            "population",
            "--fetched-at",
            "2026-12-17",
            *(str(p) for p in xlsx_files),
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert wb_run.returncode == 0, wb_run.stderr

    csv_run = subprocess.run(
        [
            sys.executable,
            "-m",
            "bevoelkerung",
            "load",
            "--instance",
            str(instance_dir),
            "--source",
            "population_history",
            "--fetched-at",
            "2026-12-22",
            str(csv_path),
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert csv_run.returncode == 0, csv_run.stderr
    lines = csv_run.stdout.strip().splitlines()
    assert len(lines) == 26
    assert sum(": inserted " in line for line in lines) == 18
    assert sum(": verified " in line for line in lines) == 8

    with psycopg.connect(database_url) as conn:
        rows = conn.execute(
            """
            SELECT p.reference_date, p.residents, p.male, p.female, p.basis, d.source_id
            FROM bevoelkerung.population p
            JOIN core.document d ON d.id = p.document_id
            ORDER BY p.reference_date
            """
        ).fetchall()

    assert len(rows) == 26
    for ref_date, residents, male, female, basis, source_id in rows:
        if ref_date.year < 2018:
            assert male is None and female is None
            assert source_id == "sh_population_timeline"
            expected_basis = "Volkszählung 1987" if ref_date.year <= 2010 else "Zensus 2011"
            assert basis == expected_basis
        else:
            assert male is not None and female is not None and male + female == residents
            assert source_id == "sh_population_municipalities"
            assert (residents, basis) == EXPECTED_ARCHIVE_FIGURES[ref_date]
