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
from collections import Counter

import pytest

pytestmark = pytest.mark.system

PLANS = [f"Haushaltsplan_{year}.pdf" for year in (2021, 2023, 2024, 2025, 2026)]

# Baseline measured on main before supplementary budget support:
# stem -> (exit_code, tables, verdicts by status, amounts). Every yearly plan has 0 outlined pages.
YEARLY_EXPECTED = {
    "Haushaltsplan_2021": (1, 127, {"exact": 79, "rounding": 47, "incomplete": 1}, 32_396),
    "Haushaltsplan_2023": (1, 128, {"exact": 86, "rounding": 41, "incomplete": 1}, 26_574),
    "Haushaltsplan_2024": (0, 126, {"exact": 74, "rounding": 52}, 26_090),
    "Haushaltsplan_2025": (0, 138, {"exact": 84, "rounding": 54}, 28_511),
    "Haushaltsplan_2026": (0, 258, {"exact": 172, "rounding": 86}, 52_998),
}

SUPPLEMENTS = [
    (
        "Aktuelles/Amtl._Bekanntmachungen/2025/Juli/"
        "1._Nachtragshaushaltssatzung_und_1._Nachtragshaushaltsplan_2025.pdf",
        {("result", "exact"): 7, ("financial", "exact"): 7},
        [],
    ),
    (
        "Aktuelles/Amtl._Bekanntmachungen/2026/Dezember/"
        "1._Nachtragshaushaltssatzung_und_1._Nachtragshaushaltsplan_2026_Seite_1-236.pdf",
        {("result", "exact"): 1, ("financial", "exact"): 1},
        [*range(33, 138), *range(182, 188), *range(189, 204)],
    ),
    (
        "Aktuelles/Amtl._Bekanntmachungen/2026/Dezember/"
        "1._Nachtragshaushaltssatzung_und_1._Nachtragshaushaltsplan_2026_Seite_237-423.pdf",
        {},
        [],
    ),
]

# Twelve figures read directly from the 2026 overall supplementary plans.
SUPPLEMENT_2026_FIGURES = {
    ("result", 1, "previous"): 13_553_300,
    ("result", 1, "more"): 70_800,
    ("result", 1, "new"): 13_624_100,
    ("result", 5, "previous"): 2_888_500,
    ("result", 5, "less"): 456_200,
    ("result", 5, "new"): 2_432_300,
    ("financial", 36, "previous"): -15_290_900,
    ("financial", 36, "more"): 10_949_400,
    ("financial", 36, "new"): -4_341_500,
    ("financial", 37, "previous"): 14_084_100,
    ("financial", 37, "less"): 9_396_100,
    ("financial", 37, "new"): 4_688_000,
}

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
    runs = [(plan, command(str(folder / plan), "--out", str(tmp_path))) for plan in PLANS]
    for plan, run in runs:
        out, err = run.communicate(timeout=1800)
        stem = plan.removesuffix(".pdf")
        want_rc = YEARLY_EXPECTED[stem][0]
        assert run.returncode == want_rc, (plan, out, err)
        assert "skipped page" not in out, (plan, out)

    needing_a_person = set()
    for plan in PLANS:
        stem = plan.removesuffix(".pdf")
        _, want_tables, want_statuses, want_amounts = YEARLY_EXPECTED[stem]
        with (tmp_path / f"{stem}.tables.csv").open(encoding="utf-8") as handle:
            tables = list(csv.DictReader(handle))
        assert len(tables) == want_tables, plan
        assert dict(Counter(t["status"] for t in tables)) == want_statuses, plan
        for table in tables:
            assert table["status"] != "failed", table
            assert table["supplement"] == "", table
            assert table["overall"] == "no", table
            if table["status"] == "incomplete":
                needing_a_person.add((stem, table["statement"], table["key"]))
        with (tmp_path / f"{stem}.amounts.csv").open(encoding="utf-8") as handle:
            amounts = list(csv.DictReader(handle))
        assert len(amounts) == want_amounts, plan
        with (tmp_path / f"{stem}.outlined.csv").open(encoding="utf-8") as handle:
            assert list(csv.DictReader(handle)) == [], plan
    assert needing_a_person == KNOWN


@pytest.mark.timeout(1800)
def test_archived_supplementary_budgets_read_and_check(tmp_path, archive) -> None:
    runs = [command(str(archive / rel), "--out", str(tmp_path)) for rel, _, _ in SUPPLEMENTS]
    for run in runs:
        out, err = run.communicate(timeout=1800)
        assert run.returncode == 0, err
        assert "skipped page" not in out, out

    for rel, want_counts, want_outlined in SUPPLEMENTS:
        stem = (archive / rel).stem
        with (tmp_path / f"{stem}.tables.csv").open(encoding="utf-8") as handle:
            tables = list(csv.DictReader(handle))
        assert all(t["status"] != "failed" for t in tables), stem
        assert all(t["supplement"] == "1" for t in tables), stem
        assert dict(Counter((t["statement"], t["status"]) for t in tables)) == want_counts, stem
        with (tmp_path / f"{stem}.outlined.csv").open(encoding="utf-8") as handle:
            outlined = [int(row["page"]) for row in csv.DictReader(handle)]
        assert outlined == want_outlined, stem
        if stem.endswith("Seite_1-236"):
            statement_by_table = {t["table"]: t["statement"] for t in tables}
            with (tmp_path / f"{stem}.amounts.csv").open(encoding="utf-8") as handle:
                amounts = {
                    (statement_by_table[row["table"]], int(row["row"]), row["part"]): int(
                        row["amount"]
                    )
                    for row in csv.DictReader(handle)
                }
            for key, expected in SUPPLEMENT_2026_FIGURES.items():
                assert amounts[key] == expected, key
