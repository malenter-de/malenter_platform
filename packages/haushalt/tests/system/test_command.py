"""System tests for the ``python -m haushalt load`` CLI in a fresh interpreter."""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import psycopg
import pytest

from malenter import db


@pytest.mark.system
# Two fresh interpreters; five seconds are not enough on a busy machine.
@pytest.mark.timeout(60)
def test_cli_reports_missing_database_url_in_fresh_interpreter(
    tmp_path: Path,
    musterstadt_dir: Path,
) -> None:
    """Even without a database server, the installed CLI starts cleanly and reports missing config."""
    pdf = tmp_path / "Haushaltsplan_2026.pdf"
    pdf.write_bytes(b"%PDF-1.7\n")

    run = subprocess.run(
        [
            sys.executable,
            "-m",
            "haushalt",
            "load",
            "--instance",
            str(musterstadt_dir),
            "--source",
            "budget_documents",
            "--plan-year",
            "2026",
            "--fetched-at",
            "2026-12-16",
            str(pdf),
        ],
        env={"PATH": ""},
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 1
    assert run.stdout == ""
    assert "MALENTER_DATABASE_URL" in run.stderr


@pytest.mark.system
@pytest.mark.timeout(30)
def test_cli_load_command_reads_pdf_loads_db_and_prints_summary(
    database_url: str,
    cli_database_env: dict[str, str],
    tmp_path: Path,
    musterstadt_dir: Path,
    sheet: type[Any],
    table_rows: Callable[..., dict[int, list[int]]],
    plan_pdf: Callable[[Path, list[Any], str], Path],
) -> None:
    """Requirement 6: ``python -m haushalt load`` writes to the DB and prints one summary line."""
    db.upgrade(database_url, "head")

    page = (
        sheet(
            "result",
            year=2026,
            units=(("Produktbudget", "120101", "1.1.1.20", "Hauptamt"),),
        )
        .rows(table_rows("result", base=100))
        .page(1)
    )
    pdf = plan_pdf(tmp_path / "Haushaltsplan_2026.pdf", [page], "plain")

    run = subprocess.run(
        [
            sys.executable,
            "-m",
            "haushalt",
            "load",
            "--instance",
            str(musterstadt_dir),
            "--source",
            "budget_documents",
            "--plan-year",
            "2026",
            "--fetched-at",
            "2026-12-16T10:30:00Z",
            str(pdf),
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert run.returncode == 0, run.stderr
    assert run.stderr == ""
    lines = run.stdout.strip().splitlines()
    assert len(lines) == 1
    assert lines[0].startswith(
        "load 1: 1 units, 1 tables "
        "(1 exact, 0 rounding, 0 sums_only, 0 unchecked, 0 failed, 0 incomplete), "
    )

    with psycopg.connect(database_url) as conn:
        assert conn.execute("SELECT id, plan_year FROM haushalt.load").fetchall() == [(1, 2026)]
        assert conn.execute("SELECT count(*) FROM haushalt.plan_table").fetchone() == (1,)

    # Unknown filename exits 1 with stderr and writes no second load.
    unknown_pdf = plan_pdf(tmp_path / "NotInState_2026.pdf", [page], "plain")
    bad = subprocess.run(
        [
            sys.executable,
            "-m",
            "haushalt",
            "load",
            "--instance",
            str(musterstadt_dir),
            "--source",
            "budget_documents",
            "--plan-year",
            "2026",
            "--fetched-at",
            "2026-12-16",
            str(unknown_pdf),
        ],
        env=cli_database_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert bad.returncode == 1
    assert "NotInState_2026.pdf" in bad.stderr
    with psycopg.connect(database_url) as conn:
        assert conn.execute("SELECT count(*) FROM haushalt.load").fetchone() == (1,)
