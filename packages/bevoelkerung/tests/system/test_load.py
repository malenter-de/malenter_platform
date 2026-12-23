"""System tests for loading population workbooks into PostgreSQL under ``malenter_loader``.

Every database test uses the shared ``database_url`` fixture from
``packages/malenter/tests/conftest.py`` (which skips cleanly when
``MALENTER_TEST_DATABASE_URL`` is unset) and runs under ``just test-db``.
"""

from __future__ import annotations

import subprocess
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import psycopg
import pytest
from psycopg import sql

from bevoelkerung.instance import load_instance, load_source
from bevoelkerung.load import load_files, sha256_file
from malenter import db


@pytest.mark.system
@pytest.mark.timeout(30)
def test_load_population_end_to_end_idempotent_and_replaceable(
    database_url: str,
    tmp_path: Path,
    musterstadt_dir: Path,
    build_workbook: Any,
) -> None:
    """Load writes as ``malenter_loader``, re-load changes nothing, new checksum replaces the row."""
    db.upgrade(database_url, "head")
    instance = load_instance(musterstadt_dir)
    source = load_source(musterstadt_dir, "population")

    wb_2025_v1 = build_workbook(
        tmp_path / "pop_2025_v1.xlsx",
        quarter_label="4. Quartal 2025",
        basis_line="Ergebnisse der Fortschreibung auf Basis des Zensus 2022",
        table_title="Tabelle 1: Bevölkerung am 31. Dezember 2025 nach Gemeinden und Kreisen",
        rows=[
            ("99055001", "Nachbardorf", 400, 420, 820),
            ("99055028", "Musterstadt", 500, 550, 1050),
        ],
    )
    wb_2025_v2 = build_workbook(
        tmp_path / "pop_2025_v2.xlsx",
        quarter_label="4. Quartal 2025",
        basis_line="Ergebnisse der Fortschreibung auf Basis des Zensus 2022",
        table_title="Tabelle 1: Bevölkerung am 31. Dezember 2025 nach Gemeinden und Kreisen",
        rows=[
            ("99055001", "Nachbardorf", 400, 420, 820),
            ("99055028", "Musterstadt", 505, 555, 1060),
        ],
    )
    sha_v1 = sha256_file(wb_2025_v1)
    sha_v2 = sha256_file(wb_2025_v2)
    assert sha_v1 != sha_v2

    fetched_1 = datetime(2026, 12, 17, 10, 0, tzinfo=UTC)
    fetched_2 = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)

    # 1. Initial load under an explicit malenter_loader session role.
    with psycopg.connect(database_url) as conn:
        conn.execute("SET ROLE malenter_loader")
        conn.commit()
        first = load_files(
            conn, [wb_2025_v1], instance=instance, source=source, fetched_at=fetched_1
        )

    assert len(first) == 1
    assert first[0].action == "inserted"
    assert first[0].residents == 1050

    with psycopg.connect(database_url) as conn:
        area_row = conn.execute(
            "SELECT level, ars, name FROM core.area WHERE id = %s",
            (first[0].area_id,),
        ).fetchone()
        assert area_row == ("municipality", "990550028028", "Musterstadt")

        src_row = conn.execute(
            "SELECT id, title, publisher, address, licence FROM core.source WHERE id = %s",
            (source.id,),
        ).fetchone()
        assert src_row == (
            "musterland_population",
            "Bevölkerung der Gemeinden im Musterland",
            "Statistisches Landesamt Musterland",
            "https://opendata.example.invalid",
            "DL-DE-BY-2.0",
        )

        doc_row = conn.execute(
            """
            SELECT source_id, kind, official_url, filename, sha256, bytes, pages, fetched_at
            FROM core.document
            WHERE id = %s
            """,
            (first[0].document_id,),
        ).fetchone()
        assert doc_row == (
            "musterland_population",
            "population",
            "https://stats.example.invalid/pop_2025.xlsx",
            "pop_2025_v1.xlsx",
            sha_v1,
            wb_2025_v1.stat().st_size,
            None,
            fetched_1,
        )

        pop_row_1 = conn.execute(
            """
            SELECT id, area_id, reference_date, residents, male, female, basis, document_id, loaded_at
            FROM bevoelkerung.population
            """
        ).fetchall()
        assert len(pop_row_1) == 1
        assert pop_row_1[0][:8] == (
            first[0].row_id,
            first[0].area_id,
            date(2025, 12, 31),
            1050,
            500,
            550,
            "Zensus 2022",
            first[0].document_id,
        )
        loaded_at_1 = pop_row_1[0][8]

    # 2. Second load of the exact same file changes nothing (including loaded_at).
    with psycopg.connect(database_url) as conn:
        second = load_files(
            conn, [wb_2025_v1], instance=instance, source=source, fetched_at=fetched_2
        )

    assert len(second) == 1
    assert second[0].action == "unchanged"
    assert second[0].row_id == first[0].row_id
    assert second[0].document_id == first[0].document_id

    with psycopg.connect(database_url) as conn:
        assert conn.execute("SELECT count(*) FROM core.document").fetchone() == (1,)
        pop_row_2 = conn.execute(
            "SELECT id, residents, document_id, loaded_at FROM bevoelkerung.population"
        ).fetchall()
        assert pop_row_2 == [(first[0].row_id, 1050, first[0].document_id, loaded_at_1)]

    # 3. Loading a file with a different checksum for the same date replaces the row.
    with psycopg.connect(database_url) as conn:
        third = load_files(
            conn, [wb_2025_v2], instance=instance, source=source, fetched_at=fetched_2
        )

    assert len(third) == 1
    assert third[0].action == "updated"
    assert third[0].row_id == first[0].row_id
    assert third[0].document_id != first[0].document_id

    with psycopg.connect(database_url) as conn:
        assert conn.execute("SELECT count(*) FROM core.document").fetchone() == (2,)
        pop_row_3 = conn.execute(
            """
            SELECT id, reference_date, residents, male, female, basis, document_id, loaded_at
            FROM bevoelkerung.population
            """
        ).fetchall()
        assert len(pop_row_3) == 1
        assert pop_row_3[0][:7] == (
            first[0].row_id,
            date(2025, 12, 31),
            1060,
            505,
            555,
            "Zensus 2022",
            third[0].document_id,
        )
        assert pop_row_3[0][7] >= loaded_at_1


@pytest.mark.system
@pytest.mark.timeout(30)
def test_cli_loads_multiple_files_and_rolls_back_on_error(
    database_url: str,
    cli_database_env: dict[str, str],
    tmp_path: Path,
    musterstadt_dir: Path,
    build_workbook: Any,
) -> None:
    """``python -m bevoelkerung load`` loads multiple files cleanly and leaves nothing on failure."""
    db.upgrade(database_url, "head")

    wb_2021 = build_workbook(
        tmp_path / "pop_2021.xlsx",
        quarter_label="4. Quartal 2021",
        basis_line="Ergebnisse der Fortschreibung auf Basis des Zensus 2011",
        table_title="Tabelle 1: Bevölkerung am 31. Dezember 2021 nach Gemeinden und Kreisen",
        rows=[("99055028", "Musterstadt", 490, 510, 1000)],
    )
    wb_2022 = build_workbook(
        tmp_path / "pop_2022.xlsx",
        quarter_label="4. Quartal 2022",
        basis_line="Ergebnisse der Fortschreibung auf Basis des Zensus 2022",
        table_title="Tabelle 1: Bevölkerung am 30. Dezember 2022 nach Gemeinden und Kreisen",
        rows=[("99055028", "Musterstadt", 495, 525, 1020)],
    )
    wb_bad_date = build_workbook(
        tmp_path / "pop_2024.xlsx",
        quarter_label="4. Quartal 2024",
        basis_line="Ergebnisse der Fortschreibung auf Basis des Zensus 2022",
        table_title="Tabelle 1: Bevölkerung am 31. Dezember 2024 nach Gemeinden und Kreisen",
        rows=[("99055028", "Musterstadt", 500, 530, 1030)],
    )

    # One undeclared date in a batch aborts before writing anything.
    bad_run = subprocess.run(
        [
            sys.executable,
            "-m",
            "bevoelkerung",
            "load",
            "--instance",
            str(musterstadt_dir),
            "--source",
            "population",
            "--fetched-at",
            "2026-12-17",
            str(wb_2021),
            str(wb_bad_date),
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad_run.returncode == 1
    assert "2024-12-31" in bad_run.stderr

    with psycopg.connect(database_url) as conn:
        for schema, table in (
            ("core", "area"),
            ("core", "source"),
            ("core", "document"),
            ("bevoelkerung", "population"),
        ):
            assert conn.execute(
                sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier(schema, table))
            ).fetchone() == (0,)

    # Valid batch commits all files and prints one summary line per file.
    good_run = subprocess.run(
        [
            sys.executable,
            "-m",
            "bevoelkerung",
            "load",
            "--instance",
            str(musterstadt_dir),
            "--source",
            "population",
            "--fetched-at",
            "2026-12-17",
            str(wb_2021),
            str(wb_2022),
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert good_run.returncode == 0, good_run.stderr
    assert good_run.stderr == ""
    out_lines = good_run.stdout.strip().splitlines()
    assert len(out_lines) == 2
    assert out_lines[0].startswith("2021-12-31: inserted (1000 residents, Zensus 2011, ")
    assert out_lines[1].startswith("2022-12-31: inserted (1020 residents, Zensus 2022, ")

    with psycopg.connect(database_url) as conn:
        rows = conn.execute(
            """
            SELECT reference_date, residents, basis
            FROM bevoelkerung.population
            ORDER BY reference_date
            """
        ).fetchall()
        assert rows == [
            (date(2021, 12, 31), 1000, "Zensus 2011"),
            (date(2022, 12, 31), 1020, "Zensus 2022"),
        ]


@pytest.mark.system
@pytest.mark.timeout(30)
def test_load_timeline_csv_verifies_workbook_overlap_and_rolls_back_on_mismatch(
    database_url: str,
    cli_database_env: dict[str, str],
    tmp_path: Path,
    musterstadt_dir: Path,
    build_workbook: Any,
    build_timeline_csv: Any,
) -> None:
    """Two-source load enforces complete workbook overlap, rolls back on mismatch, and supports --verify-timeline."""
    db.upgrade(database_url, "head")
    instance = load_instance(musterstadt_dir)
    wb_source = load_source(musterstadt_dir, "population")
    hist_source = load_source(musterstadt_dir, "population_history")

    wb_2021 = build_workbook(
        tmp_path / "pop_2021.xlsx",
        quarter_label="4. Quartal 2021",
        basis_line="Ergebnisse der Fortschreibung auf Basis des Zensus 2011",
        table_title="Tabelle 1: Bevölkerung am 31. Dezember 2021 nach Gemeinden und Kreisen",
        rows=[("99055028", "Musterstadt", 490, 510, 1000)],
    )
    wb_2022 = build_workbook(
        tmp_path / "pop_2022.xlsx",
        quarter_label="4. Quartal 2022",
        basis_line="Ergebnisse der Fortschreibung auf Basis des Zensus 2022",
        table_title="Tabelle 1: Bevölkerung am 30. Dezember 2022 nach Gemeinden und Kreisen",
        rows=[("99055028", "Musterstadt", 495, 525, 1020)],
    )
    wb_2025 = build_workbook(
        tmp_path / "pop_2025.xlsx",
        quarter_label="4. Quartal 2025",
        basis_line="Ergebnisse der Fortschreibung auf Basis des Zensus 2022",
        table_title="Tabelle 1: Bevölkerung am 31. Dezember 2025 nach Gemeinden und Kreisen",
        rows=[("99055028", "Musterstadt", 500, 550, 1050)],
    )

    def _history_rows(
        *,
        total_2015: int = 990,
        total_2021: int = 1000,
        total_2022: int = 1020,
        total_2025: int = 1050,
    ) -> list[tuple[int, list[int], int]]:
        totals = {
            2010: 980,
            2011: 975,
            2012: 978,
            2013: 982,
            2014: 986,
            2015: total_2015,
            2016: 992,
            2017: 994,
            2018: 996,
            2019: 997,
            2020: 998,
            2021: total_2021,
            2022: total_2022,
            2023: 1030,
            2024: 1040,
            2025: total_2025,
        }
        return [
            (year, [150, 60, 40, 215, 250, total - 715], total) for year, total in totals.items()
        ]

    csv_ok = build_timeline_csv(
        tmp_path / "770_ok",
        area_name="Musterstadt",
        rows=_history_rows(),
    )
    csv_bad = build_timeline_csv(
        tmp_path / "770_bad",
        area_name="Musterstadt",
        rows=_history_rows(total_2021=1001),
    )

    with psycopg.connect(database_url) as conn:
        load_files(
            conn,
            [wb_2021, wb_2022, wb_2025],
            instance=instance,
            source=wb_source,
            fetched_at="2026-12-17",
        )

    # A mismatching CSV rolls back completely so no historical year is inserted either.
    from bevoelkerung.load import LoadError

    with psycopg.connect(database_url) as conn, pytest.raises(LoadError, match=r"2021-12-31"):
        load_files(conn, [csv_bad], instance=instance, source=hist_source, fetched_at="2026-12-22")

    with psycopg.connect(database_url) as conn:
        assert conn.execute("SELECT count(*) FROM bevoelkerung.population").fetchone() == (3,)

    # Agreeing CSV inserts non-workbook years with null male/female and verifies 2021, 2022, 2025.
    with psycopg.connect(database_url) as conn:
        results = load_files(
            conn, [csv_ok], instance=instance, source=hist_source, fetched_at="2026-12-22"
        )
    by_action = {r.reference_date: r.action for r in results}
    assert by_action[date(2010, 12, 31)] == "inserted"
    assert by_action[date(2015, 12, 31)] == "inserted"
    assert by_action[date(2021, 12, 31)] == "verified"
    assert by_action[date(2022, 12, 31)] == "verified"
    assert by_action[date(2025, 12, 31)] == "verified"

    with psycopg.connect(database_url) as conn:
        rows = conn.execute(
            """
            SELECT p.reference_date, p.residents, p.male, p.female, p.basis, d.source_id
            FROM bevoelkerung.population p
            JOIN core.document d ON d.id = p.document_id
            WHERE p.reference_date IN ('2010-12-31', '2015-12-31', '2021-12-31', '2022-12-31', '2025-12-31')
            ORDER BY p.reference_date
            """
        ).fetchall()
    assert rows == [
        (
            date(2010, 12, 31),
            980,
            None,
            None,
            "Volkszählung 1987",
            "musterland_population_timeline",
        ),
        (date(2015, 12, 31), 990, None, None, "Zensus 2011", "musterland_population_timeline"),
        (date(2021, 12, 31), 1000, 490, 510, "Zensus 2011", "musterland_population"),
        (date(2022, 12, 31), 1020, 495, 525, "Zensus 2022", "musterland_population"),
        (date(2025, 12, 31), 1050, 500, 550, "Zensus 2022", "musterland_population"),
    ]

    # Basis mismatch with equal resident count also fails and rolls back.
    csv_bad_basis = build_timeline_csv(
        tmp_path / "770_bad_basis",
        area_name="Musterstadt",
        rows=_history_rows(),
        footnote=(
            "Grundlage sind die Fortschreibungsergebnisse auf Basis der Volkszählung 1987 "
            "(bis einschließlich 31.12.2010) und des Zensus 2022 (ab dem 31.12.2011)."
        ),
    )
    with psycopg.connect(database_url) as conn, pytest.raises(LoadError, match=r"2021-12-31"):
        load_files(
            conn, [csv_bad_basis], instance=instance, source=hist_source, fetched_at="2026-12-22"
        )

    # Corrected workbook changing total while timeline CSV is loaded is refused without --verify-timeline.
    wb_2022_korr = build_workbook(
        tmp_path / "pop_2022_korr.xlsx",
        quarter_label="4. Quartal 2022",
        basis_line="Ergebnisse der Fortschreibung auf Basis des Zensus 2022",
        table_title="Tabelle 1: Bevölkerung am 31. Dezember 2022 nach Gemeinden und Kreisen",
        rows=[("99055028", "Musterstadt", 500, 525, 1025)],
    )
    with psycopg.connect(database_url) as conn, pytest.raises(LoadError, match=r"2022-12-31"):
        load_files(
            conn, [wb_2022_korr], instance=instance, source=wb_source, fetched_at="2026-12-23"
        )

    with psycopg.connect(database_url) as conn:
        assert conn.execute(
            "SELECT residents FROM bevoelkerung.population WHERE reference_date = %s",
            (date(2022, 12, 31),),
        ).fetchone() == (1020,)

    # Review 2 L1 & L3: coordinated revision of 2015 (history) and 2022 (workbook) via CLI --verify-timeline.
    csv_revised = build_timeline_csv(
        tmp_path / "770_revised",
        area_name="Musterstadt",
        rows=_history_rows(total_2015=995, total_2022=1025),
    )
    wb_cli = subprocess.run(
        [
            sys.executable,
            "-m",
            "bevoelkerung",
            "load",
            "--instance",
            str(musterstadt_dir),
            "--source",
            "population",
            "--fetched-at",
            "2026-12-23",
            "--verify-timeline",
            str(csv_revised),
            str(wb_2022_korr),
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert wb_cli.returncode == 0, wb_cli.stderr
    assert "2022-12-31: updated (1025 residents, Zensus 2022" in wb_cli.stdout

    csv_cli = subprocess.run(
        [
            sys.executable,
            "-m",
            "bevoelkerung",
            "load",
            "--instance",
            str(musterstadt_dir),
            "--source",
            "population_history",
            "--fetched-at",
            "2026-12-23",
            str(csv_revised),
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert csv_cli.returncode == 0, csv_cli.stderr

    with psycopg.connect(database_url) as conn:
        revised_rows = conn.execute(
            """
            SELECT reference_date, residents
            FROM bevoelkerung.population
            WHERE reference_date IN ('2015-12-31', '2022-12-31')
            ORDER BY reference_date
            """
        ).fetchall()
    assert revised_rows == [(date(2015, 12, 31), 995), (date(2022, 12, 31), 1025)]


@pytest.mark.system
@pytest.mark.timeout(30)
def test_load_corrected_workbook_after_timeline_end_and_missing_incoming_year(
    database_url: str,
    tmp_path: Path,
    musterstadt_dir: Path,
    build_workbook: Any,
    build_timeline_csv: Any,
) -> None:
    """L1 & L2 end-to-end: year after timeline CSV end updates cleanly; --verify-timeline rejects missing incoming year."""
    from bevoelkerung.load import LoadError
    from bevoelkerung.reader import read_timeline_csv

    db.upgrade(database_url, "head")
    pop_toml = musterstadt_dir / "sources" / "population.toml"
    pop_toml.write_text(
        pop_toml.read_text(encoding="utf-8")
        + '"2026-12-31" = "https://stats.example.invalid/pop_2026.xlsx"\n',
        encoding="utf-8",
    )
    instance = load_instance(musterstadt_dir)
    wb_source = load_source(musterstadt_dir, "population")
    hist_source = load_source(musterstadt_dir, "population_history")

    wb_2021 = build_workbook(
        tmp_path / "pop_2021.xlsx",
        quarter_label="4. Quartal 2021",
        basis_line="Ergebnisse der Fortschreibung auf Basis des Zensus 2011",
        table_title="Tabelle 1: Bevölkerung am 31. Dezember 2021 nach Gemeinden und Kreisen",
        rows=[("99055028", "Musterstadt", 490, 510, 1000)],
    )
    wb_2022 = build_workbook(
        tmp_path / "pop_2022.xlsx",
        quarter_label="4. Quartal 2022",
        basis_line="Ergebnisse der Fortschreibung auf Basis des Zensus 2022",
        table_title="Tabelle 1: Bevölkerung am 31. Dezember 2022 nach Gemeinden und Kreisen",
        rows=[("99055028", "Musterstadt", 495, 525, 1020)],
    )
    wb_2025 = build_workbook(
        tmp_path / "pop_2025.xlsx",
        quarter_label="4. Quartal 2025",
        basis_line="Ergebnisse der Fortschreibung auf Basis des Zensus 2022",
        table_title="Tabelle 1: Bevölkerung am 31. Dezember 2025 nach Gemeinden und Kreisen",
        rows=[("99055028", "Musterstadt", 500, 550, 1050)],
    )
    wb_2026 = build_workbook(
        tmp_path / "pop_2026.xlsx",
        quarter_label="4. Quartal 2026",
        basis_line="Ergebnisse der Fortschreibung auf Basis des Zensus 2022",
        table_title="Tabelle 1: Bevölkerung am 31. Dezember 2026 nach Gemeinden und Kreisen",
        rows=[("99055028", "Musterstadt", 510, 550, 1060)],
    )
    wb_2026_korr = build_workbook(
        tmp_path / "pop_2026_korr.xlsx",
        quarter_label="4. Quartal 2026",
        basis_line="Ergebnisse der Fortschreibung auf Basis des Zensus 2022",
        table_title="Tabelle 1: Bevölkerung am 31. Dezember 2026 nach Gemeinden und Kreisen",
        rows=[("99055028", "Musterstadt", 515, 555, 1070)],
    )
    csv_2025 = build_timeline_csv(
        tmp_path / "770_2025",
        area_name="Musterstadt",
        # A timeline without a gap; the workbooks prove 2021, 2022 and 2025.
        rows=[
            *((year, [145, 55, 45, 220, 250, 275], 990) for year in range(2015, 2021)),
            (2021, [150, 60, 40, 215, 250, 285], 1000),
            *((year, [145, 55, 45, 220, 255, 300], 1020) for year in range(2022, 2025)),
            (2025, [140, 60, 45, 225, 260, 320], 1050),
        ],
    )
    # Remove 2026 from population.toml temporarily so the 2000-2025 CSV can be loaded first.
    pop_toml_2025 = pop_toml.read_text(encoding="utf-8").replace(
        '"2026-12-31" = "https://stats.example.invalid/pop_2026.xlsx"\n', ""
    )
    pop_toml.write_text(pop_toml_2025, encoding="utf-8")
    wb_source_2025 = load_source(musterstadt_dir, "population")
    with psycopg.connect(database_url) as conn:
        load_files(
            conn,
            [wb_2021, wb_2022, wb_2025],
            instance=instance,
            source=wb_source_2025,
            fetched_at="2026-12-22",
        )
        load_files(conn, [csv_2025], instance=instance, source=hist_source, fetched_at="2026-12-22")

    # Now add 2026 workbook (year after the 2015-2025 timeline CSV), then correct 2026 (L1).
    pop_toml.write_text(
        pop_toml_2025 + '"2026-12-31" = "https://stats.example.invalid/pop_2026.xlsx"\n',
        encoding="utf-8",
    )
    wb_source = load_source(musterstadt_dir, "population")
    with psycopg.connect(database_url) as conn:
        load_files(conn, [wb_2026], instance=instance, source=wb_source, fetched_at="2027-06-20")
        # L2: --verify-timeline fails when the CSV lacks 2026.
        with pytest.raises(LoadError, match=r"2026-12-31"):
            load_files(
                conn,
                [wb_2026_korr],
                instance=instance,
                source=wb_source,
                fetched_at="2027-07-01",
                verify_timeline=read_timeline_csv(csv_2025),
                verify_timeline_name="770_2025",
            )
        # L1: without --verify-timeline, corrected 2026 updates cleanly because 2026 > 2025.
        updated = load_files(
            conn, [wb_2026_korr], instance=instance, source=wb_source, fetched_at="2027-07-01"
        )
        assert updated[0].action == "updated"
        assert updated[0].residents == 1070
