"""The command end to end, in a fresh interpreter: on a plan written here, and on the archive.

The archived plans are no part of the repository (AGENTS.md: originals are
archived, never served). The second test reads them where
`BUDGET_PDF_ARCHIVE` points, the folder of one version of the dataset
`MALENTE_DE/HAUSHALT` (the fixture `archive`), and is skipped where that
is unset.
"""

from __future__ import annotations

import csv
import subprocess
import sys

import pytest

pytestmark = pytest.mark.system

PLANS = [f"Haushaltsplan_{year}.pdf" for year in (2021, 2023, 2024, 2025, 2026)]

# Tables the source itself gets wrong, which the reader reports instead of
# guessing: in both years the general finance product prints row 39
# ("Aufnahme von Kassenkrediten") with the number 38.
KNOWN = {
    ("Haushaltsplan_2021", "financial", "612"),
    ("Haushaltsplan_2023", "financial", "61200"),
}


def command(*args: str) -> subprocess.Popen[str]:
    """Start `python -m budget_pdf` in a fresh interpreter."""
    return subprocess.Popen(
        [sys.executable, "-m", "budget_pdf", *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )


def test_a_plan_goes_from_pdf_to_csv(tmp_path, sheet, table_rows, plan_pdf) -> None:
    pages = [sheet("financial").rows(table_rows("financial")).page()]
    path = plan_pdf(tmp_path / "Haushaltsplan_2026.pdf", pages)

    run = command(str(path), "--out", str(tmp_path / "out"))
    out, err = run.communicate(timeout=60)

    assert run.returncode == 0, err
    assert "1 tables (1 exact" in out
    assert (tmp_path / "out" / "Haushaltsplan_2026.tables.csv").is_file()


@pytest.mark.timeout(1800)
def test_every_archived_plan_reads_whole_and_adds_up(tmp_path, archive) -> None:
    folder = archive / "Finanzen"
    runs = [command(str(folder / plan), "--out", str(tmp_path)) for plan in PLANS]
    for run in runs:
        _, err = run.communicate(timeout=1800)
        assert run.returncode in (0, 1), err

    needing_a_person = set()
    for plan in PLANS:
        stem = plan.removesuffix(".pdf")
        with (tmp_path / f"{stem}.tables.csv").open(encoding="utf-8") as handle:
            tables = list(csv.DictReader(handle))
        assert tables, plan
        for table in tables:
            assert table["status"] != "failed", table
            if table["status"] == "incomplete":
                needing_a_person.add((stem, table["statement"], table["key"]))
    assert needing_a_person == KNOWN
