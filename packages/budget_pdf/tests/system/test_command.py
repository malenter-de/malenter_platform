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

# Baseline including both dated overall Ergebnisplan and Finanzplan (+1 overall
# financial table and +324 amounts per year compared to result-only baseline):
# stem -> (exit_code, tables, verdicts by status, amounts).
YEARLY_EXPECTED = {
    "Haushaltsplan_2021": (0, 129, {"exact": 80, "rounding": 49}, 32_859),
    "Haushaltsplan_2023": (0, 130, {"exact": 87, "rounding": 43}, 27_039),
    "Haushaltsplan_2024": (0, 128, {"exact": 74, "rounding": 54}, 26_546),
    "Haushaltsplan_2025": (0, 140, {"exact": 84, "rounding": 56}, 28_979),
    "Haushaltsplan_2026": (0, 260, {"exact": 172, "rounding": 88}, 53_466),
}

# Non-table outlined annex pages (drawn as filled vector curves with text footers
# such as `583 / 621` or `Seite 4 von 157`) detected once outlined detection looks
# at drawn curves rather than footer length.
YEARLY_OUTLINED = {
    "Haushaltsplan_2021": [584, 585, 587, 589, 590, 592, 594],
    "Haushaltsplan_2023": [],
    "Haushaltsplan_2024": [],
    "Haushaltsplan_2025": [
        *range(427, 442),
        *range(451, 462),
        *range(463, 467),
        *range(468, 478),
        *range(480, 486),
        *range(487, 498),
        *range(499, 503),
        *range(504, 509),
        *range(510, 515),
    ],
    "Haushaltsplan_2026": [
        *range(618, 640),
        *range(641, 653),
        654,
        *range(656, 667),
        *range(668, 694),
        *range(696, 718),
        *range(719, 731),
        732,
        *range(734, 756),
    ],
}

# (rel_path, exit_code, (statement, status) -> count, unread non-table outlined pages)
SUPPLEMENTS = [
    (
        "Aktuelles/Amtl._Bekanntmachungen/2025/Juli/"
        "1._Nachtragshaushaltssatzung_und_1._Nachtragshaushaltsplan_2025.pdf",
        0,
        {("result", "exact"): 7, ("financial", "exact"): 7},
        [*range(52, 74)],
    ),
    (
        "Aktuelles/Amtl._Bekanntmachungen/2026/Dezember/"
        "1._Nachtragshaushaltssatzung_und_1._Nachtragshaushaltsplan_2026_Seite_1-236.pdf",
        0,
        {
            ("result", "exact"): 34,
            ("financial", "exact"): 37,
        },
        [*range(182, 204)],
    ),
    (
        "Aktuelles/Amtl._Bekanntmachungen/2026/Dezember/"
        "1._Nachtragshaushaltssatzung_und_1._Nachtragshaushaltsplan_2026_Seite_237-423.pdf",
        0,
        {},
        [40, 41, 101, 102],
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

# Six figures read from the outlined 2026 partial result plan of product 11179
# (page 40; row 5 prints 329.100 / 161.700 / 167.400, verified by row 10 totals).
SUPPLEMENT_2026_PARTIAL_11179_FIGURES = {
    (2, "previous"): 5_400,
    (2, "more"): 32_200,
    (2, "new"): 37_600,
    (5, "previous"): 329_100,
    (5, "less"): 161_700,
    (5, "new"): 167_400,
}

# Unit names on outlined 2026 supplementary plans whose missing shapes are learned
# from the document's written text layer (y, J, W); Produkt 12210 keeps U+FFFD
# for uppercase Ö (absent from the written text layer) and stays exact with a note.
SUPPLEMENT_2026_UNIT_NAMES = {
    "11181": "Asylunterkünfte",
    "11186": "Jugendzentrum/Spielplätze",
    "12210": "\ufffdffentliche Ordnung",
    "31540": "Einrichtung für Wohnungslose",
    "31550": "Einrichtungen für Spätaussiedler und Asylbewerber",
    "36600": "Einrichtungen der Jugendarbeit",
    "53300": "Wasserversorgung",
}
SUPPLEMENT_2026_AMOUNTS = 9_967

# Annual accounts (Jahresabschluss 2019..2025): pinned row 22 annual results in EUR
# and expected non-table outlined pages per file.
ACCOUNTS_EXPECTED_RESULTS = {
    2019: "-380378.34",
    2020: "-522679.35",
    2021: "-1359059.66",
    2022: "986577.64",
    2023: "347894.95",
    2024: "-2001170.43",
    2025: "2532719.63",
}
ACCOUNTS_OUTLINED = {
    2019: [],
    2020: [],
    2021: [],
    2022: [],
    2023: [],
    2024: [39, 40, 41, 42],
    2025: [],
}

# Tables the source itself gets wrong, which the reader reports instead of
# guessing: none at present.
KNOWN: set[tuple[str, str, str]] = set()

# Rows the source misnumbers and the reader places from the page's own
# evidence: in both years the general finance product prints row 39
# ("Aufnahme von Kassenkrediten") with the number 38, between rows 38 and 40.
# Row 43 then holds exactly, which confirms the placement.
NOTED = {
    ("Haushaltsplan_2021", "financial", "612"): "page 305: row 39 printed as 38",
    ("Haushaltsplan_2023", "financial", "61200"): "page 373: row 39 printed as 38",
}

# Pinned financing figures on the general finance product's partial financial plan:
# - 2021 (p. 305) and 2023 (p. 373) print rows 37 and 40 explicitly.
# - 2026 (p. 596) omits rows 37..43 and prints the financing accounts directly below
#   row 36 (`breakdown == "no"`): 6927000 (borrowing 14,084,100) and 7922000 + 7926000
#   + 7927000 (700 + 118,800 + 1,515,200 = 1,634,700, matching overall Finanzplan 2026
#   p. 101 row 40).
YEARLY_FINANCING_ROWS = {
    ("Haushaltsplan_2021", "612", "2021", "305"): {37: 8_893_750, 40: 1_100_000},
    ("Haushaltsplan_2023", "61200", "2023", "373"): {37: 3_276_400, 40: 1_113_800},
}
YEARLY_2026_FINANCING_ITEMS = {
    "6927000": 14_084_100,
    "7922000": 700,
    "7926000": 118_800,
    "7927000": 1_515_200,
}

# Older plans (2020 cent layout and 2022 pivot-table layout):
# filename -> (exit_code, year, tables, verdicts by status, amounts).
OLDER_PLANS = {
    "haushaltsplan_2020.pdf": (
        1,
        2020,
        120,
        {"exact": 115, "failed": 4, "incomplete": 1},
        18_904,
    ),
    "Haushaltsplan_2022.pdf": (
        1,
        2022,
        124,
        {"exact": 72, "rounding": 49, "incomplete": 3},
        9_417,
    ),
}

# Every table in 2020 and 2022 that is not `exact` or `rounding`, pinned with its
# pages, verdict, and per-table source defect (each verified on rendered pages):
OLDER_KNOWN = {
    # 2020 pp. 93-95 (overall Finanzplan): p. 95 leaves row 45 col 6 blank (blocking row 48
    # col 6), and p. 94 col 7 (VE) prints outflows and row 35 balance both positive.
    ("haushaltsplan_2020", "financial", "yes", "", "93 94 95", "incomplete"),
    # 2020 p. 235 (Produktgruppe 546): rows 24 and 25 both print -300,00 in col 6 while
    # row 26 prints 14.300,00 instead of 14.600,00 + (-300,00) - 300,00 = 14.000,00.
    ("haushaltsplan_2020", "result", "no", "546", "235", "failed"),
    # 2020 pp. 296-297 (Produktgruppe 611): row 21 prints 0,00 in all 5 columns while its
    # item 5592000 prints -5.000,00 and row 22 prints -5.000,00.
    ("haushaltsplan_2020", "result", "no", "611", "296 297", "failed"),
    # 2020 p. 300 (Produktgruppe 612): row 7 prints 0,00 in all 5 columns while its item
    # 4562000 prints 2.500 / 1.000 / 2.500 / 2.500 / 2.500 (rolled into row 1 in the PDF).
    ("haushaltsplan_2020", "result", "no", "612", "300", "failed"),
    # 2020 pp. 301-303 (Produktgruppe 612): row 44 col 7 (VE) prints the municipality total
    # 19.785.000,00 while row 36 col 7 is blank and row 43 col 7 is 0,00.
    ("haushaltsplan_2020", "financial", "no", "612", "301 302 303", "failed"),
    # 2022 p. 105 (misprinted as Produktgruppe 111): duplicate of p. 102 (precedes 122
    # financial plan on pp. 106-107); flagged incomplete so it is not silently filed under 111.
    ("Haushaltsplan_2022", "result", "no", "111", "105", "incomplete"),
    # 2022 p. 230 (misprinted as Produktgruppe 537): duplicate of p. 227 (precedes 546
    # financial plan on pp. 231-232); flagged incomplete.
    ("Haushaltsplan_2022", "result", "no", "537", "230", "incomplete"),
    # 2022 p. 236 (misprinted as Produktgruppe 537): duplicate of p. 227 (precedes 573
    # financial plan on pp. 237-238); flagged incomplete.
    ("Haushaltsplan_2022", "result", "no", "537", "236", "incomplete"),
}

# Three figures per older plan read directly off rendered pages (`pdftoppm -r 150`):
# stem -> {label: (overall, level, key, row, page, expected_amount_str)}.
OLDER_FIGURES = {
    "haushaltsplan_2020": {
        # Page 92 (Ergebnisplan): row 10 Erträge 2020 = 18.160.540,00 EUR.
        "overall_income": ("yes", "", "", "10", "92", "18160540.00"),
        # Page 92 (Ergebnisplan): row 22 Jahresergebnis 2020 = -2.795.540,00 EUR.
        "overall_result": ("yes", "", "", "22", "92", "-2795540.00"),
        # Page 97 (Teilergebnisplan, 1 Sachbereich Hauptamt): row 18 Aufwendungen 2020
        # printed -1.583.080,00 EUR, normalized to positive 1583080.00.
        "unit_expenses": ("no", "Sachbereich", "1", "18", "97", "1583080.00"),
    },
    "Haushaltsplan_2022": {
        # Page 91 (Ergebnisplan 2022): row 10 Erträge 2022 = 22.001.300 EUR.
        "overall_income": ("yes", "", "", "10", "91", "22001300"),
        # Page 91 (Ergebnisplan 2022): row 22 Jahresergebnis 2022 = -3.637.700 EUR.
        "overall_result": ("yes", "", "", "22", "91", "-3637700"),
        # Page 99 (Teilergebnisplan, 1 Sachbereich Hauptamt): row 18 Aufwendungen 2022
        # printed -2.350.500 EUR, normalized to positive 2350500.
        "unit_expenses": ("no", "Sachbereich", "1", "18", "99", "2350500"),
    },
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


def test_unknown_state_exits_2_with_a_sentence(tmp_path, sheet, table_rows, plan_pdf) -> None:
    pages = [sheet("financial").rows(table_rows("financial")).page()]
    path = plan_pdf(tmp_path / "Haushaltsplan_2026.pdf", pages)

    run = command("--state", "BW", str(path), "--out", str(tmp_path / "out"))
    out, err = run.communicate(timeout=60)

    assert run.returncode == 2
    assert out == ""
    assert "'BW'" in err
    assert "SH" in err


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
    noted = {}
    for plan in PLANS:
        stem = plan.removesuffix(".pdf")
        _, want_tables, want_statuses, want_amounts = YEARLY_EXPECTED[stem]
        with (tmp_path / f"{stem}.tables.csv").open(encoding="utf-8") as handle:
            tables = list(csv.DictReader(handle))
        assert len(tables) == want_tables, plan
        assert dict(Counter(t["status"] for t in tables)) == want_statuses, plan
        overall_tables = [t for t in tables if t["overall"] == "yes"]
        assert [(t["statement"], t["key"]) for t in overall_tables] == [
            ("result", ""),
            ("financial", ""),
        ], plan
        for table in tables:
            assert table["status"] != "failed", table
            assert table["supplement"] == "", table
            if table["status"] == "incomplete":
                needing_a_person.add((stem, table["statement"], table["key"]))
            if table["notes"]:
                noted[(stem, table["statement"], table["key"])] = table["notes"]
        with (tmp_path / f"{stem}.amounts.csv").open(encoding="utf-8") as handle:
            amounts = list(csv.DictReader(handle))
        assert len(amounts) == want_amounts, plan
        tables_by_id = {t["table"]: t for t in tables}
        for (p_stem, p_key, p_year, p_page), want_rows in YEARLY_FINANCING_ROWS.items():
            if p_stem != stem:
                continue
            found_rows = {
                int(a["row"]): int(a["amount"])
                for a in amounts
                if tables_by_id[a["table"]]["statement"] == "financial"
                and tables_by_id[a["table"]]["key"] == p_key
                and a["item"] == ""
                and a["kind"] == "plan"
                and a["year"] == p_year
                and a["page"] == p_page
                and int(a["row"]) in want_rows
            }
            assert found_rows == want_rows, (stem, p_key, p_page, found_rows)
        if stem == "Haushaltsplan_2026":
            found_items = {
                a["item"]: int(a["amount"])
                for a in amounts
                if tables_by_id[a["table"]]["statement"] == "financial"
                and tables_by_id[a["table"]]["key"] == "900201"
                and a["row"] == "36"
                and a["breakdown"] == "no"
                and a["kind"] == "plan"
                and a["year"] == "2026"
                and a["page"] == "596"
                and a["item"] in YEARLY_2026_FINANCING_ITEMS
            }
            assert found_items == YEARLY_2026_FINANCING_ITEMS
            assert sum(v for k, v in found_items.items() if k.startswith("792")) == 1_634_700
        with (tmp_path / f"{stem}.outlined.csv").open(encoding="utf-8") as handle:
            outlined = [int(row["page"]) for row in csv.DictReader(handle)]
        assert outlined == YEARLY_OUTLINED[stem], plan
    assert needing_a_person == KNOWN
    assert noted == NOTED


@pytest.mark.timeout(1800)
def test_archived_supplementary_budgets_read_and_check(tmp_path, archive) -> None:
    runs = [
        (rel, want_rc, command(str(archive / rel), "--out", str(tmp_path)))
        for rel, want_rc, _, _ in SUPPLEMENTS
    ]
    for rel, want_rc, run in runs:
        out, err = run.communicate(timeout=1800)
        assert run.returncode == want_rc, (rel, out, err)
        assert "skipped page" not in out, (rel, out)

    for rel, _, want_counts, want_outlined in SUPPLEMENTS:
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
            partial_result = [
                t for t in tables if t["statement"] == "result" and t["overall"] == "no"
            ]
            partial_financial = [
                t for t in tables if t["statement"] == "financial" and t["overall"] == "no"
            ]
            assert len(partial_result) == 33
            assert dict(Counter(t["status"] for t in partial_result)) == {"exact": 33}
            assert len(partial_financial) == 36
            assert dict(Counter(t["status"] for t in partial_financial)) == {"exact": 36}

            for group in (partial_result, partial_financial):
                by_key = {t["key"]: t for t in group}
                for key, expected_name in SUPPLEMENT_2026_UNIT_NAMES.items():
                    assert by_key[key]["name"] == expected_name, (key, by_key[key])
                    if "\ufffd" in expected_name:
                        assert "unknown shape in unit" in by_key[key]["notes"], by_key[key]
                    else:
                        assert by_key[key]["notes"] == "", by_key[key]

            overall_by_table = {t["table"]: t["statement"] for t in tables if t["overall"] == "yes"}
            [product_11179] = [t["table"] for t in partial_result if t["key"] == "11179"]
            [product_61200] = [t["table"] for t in partial_financial if t["key"] == "61200"]
            overall_amounts: dict[tuple[str, int, str], int] = {}
            partial_11179_amounts: dict[tuple[int, str], int] = {}
            row_39_labels: set[str] = set()
            with (tmp_path / f"{stem}.amounts.csv").open(encoding="utf-8") as handle:
                amount_rows = list(csv.DictReader(handle))
            assert len(amount_rows) == SUPPLEMENT_2026_AMOUNTS
            for row in amount_rows:
                if row["table"] in overall_by_table:
                    overall_amounts[
                        (overall_by_table[row["table"]], int(row["row"]), row["part"])
                    ] = int(row["amount"])
                if row["table"] == product_11179:
                    partial_11179_amounts[(int(row["row"]), row["part"])] = int(row["amount"])
                if row["table"] == product_61200 and row["row"] == "39" and row["item"] == "":
                    row_39_labels.add(row["label"])
            for key, expected in SUPPLEMENT_2026_FIGURES.items():
                assert overall_amounts[key] == expected, key
            for key, expected in SUPPLEMENT_2026_PARTIAL_11179_FIGURES.items():
                assert partial_11179_amounts[key] == expected, key
            assert row_39_labels == {"Aufnahme von Kassenkrediten (ohne Kontokorrent)"}


@pytest.mark.timeout(600)
def test_archived_annual_accounts_read_check_and_chain(tmp_path, archive) -> None:
    folder = archive / "Finanzen"
    years = sorted(ACCOUNTS_EXPECTED_RESULTS)
    runs = [
        (
            year,
            command(
                str(folder / f"Jahresabschluss_{year}_ohne_Teilrechnungen.pdf"),
                "--out",
                str(tmp_path),
            ),
        )
        for year in years
    ]
    for year, run in runs:
        out, err = run.communicate(timeout=600)
        assert run.returncode == 0, (year, out, err)
        assert "skipped page" not in out, (year, out)
        assert "annual_accounts" in out, (year, out)
        assert str(year) in out, (year, out)

    actual_by_year: dict[int, str] = {}
    prev_by_year: dict[int, str] = {}
    for year in years:
        stem = f"Jahresabschluss_{year}_ohne_Teilrechnungen"
        with (tmp_path / f"{stem}.tables.csv").open(encoding="utf-8") as handle:
            tables = list(csv.DictReader(handle))
        assert len(tables) == 3, year
        assert all(t["status"] == "exact" for t in tables), (year, tables)
        assert all(t["kind"] == "annual_accounts" for t in tables), (year, tables)
        assert [t["statement"] for t in tables] == ["result", "result", "financial"], year
        with (tmp_path / f"{stem}.outlined.csv").open(encoding="utf-8") as handle:
            outlined = [int(row["page"]) for row in csv.DictReader(handle)]
        assert outlined == ACCOUNTS_OUTLINED[year], year

        with (tmp_path / f"{stem}.amounts.csv").open(encoding="utf-8") as handle:
            amounts = list(csv.DictReader(handle))
        # Summary result table is table 1; detailed result table is table 2.
        for tbl_idx in ("1", "2"):
            labels_by_row = {
                a["row"]: a["label"] for a in amounts if a["table"] == tbl_idx and a["item"] == ""
            }
            assert labels_by_row["10"] == "Erträge", (year, tbl_idx)
            assert labels_by_row["17"] == "Aufwendungen", (year, tbl_idx)
            assert labels_by_row["22"] == "Jahresergebnis (= Zeilen 18 und 21)", (year, tbl_idx)
        summary_row22 = [
            a
            for a in amounts
            if a["table"] == "1" and a["row"] == "22" and a["item"] == "" and a["kind"] == "result"
        ]
        actual = next(a["amount"] for a in summary_row22 if a["year"] == str(year))
        assert actual == ACCOUNTS_EXPECTED_RESULTS[year], year
        actual_by_year[year] = actual
        if year > 2019:
            prev = next(a["amount"] for a in summary_row22 if a["year"] == str(year - 1))
            prev_by_year[year] = prev

    # Each year's previous-year column matches the prior year's annual result to the cent.
    for year in years[1:]:
        assert prev_by_year[year] == actual_by_year[year - 1], year


@pytest.mark.timeout(1200)
def test_archived_older_plans_2020_and_2022_read_and_check(tmp_path, archive) -> None:
    folder = archive / "Finanzen"
    runs = [
        (filename, command(str(folder / filename), "--out", str(tmp_path)))
        for filename in OLDER_PLANS
    ]
    for filename, run in runs:
        out, err = run.communicate(timeout=1200)
        want_rc, want_year, _, _, _ = OLDER_PLANS[filename]
        assert run.returncode == want_rc, (filename, out, err)
        assert "skipped page" not in out, (filename, out)
        assert f"[budget_plan {want_year}]" in out, (filename, out)

    non_passing = set()
    for filename, (_, want_year, want_tables, want_statuses, want_amounts) in OLDER_PLANS.items():
        stem = filename.removesuffix(".pdf")
        with (tmp_path / f"{stem}.tables.csv").open(encoding="utf-8") as handle:
            tables = list(csv.DictReader(handle))
        assert len(tables) == want_tables, stem
        assert dict(Counter(t["status"] for t in tables)) == want_statuses, stem
        assert all(t["kind"] == "budget_plan" for t in tables), stem
        assert all(t["year"] == str(want_year) for t in tables), stem
        assert all(t["supplement"] == "" for t in tables), stem

        overall_tables = [t for t in tables if t["overall"] == "yes"]
        assert [(t["statement"], t["key"]) for t in overall_tables] == [
            ("result", ""),
            ("financial", ""),
        ], stem

        seen_unit_tables: dict[tuple[str, str, str, str], str] = {}
        for t in tables:
            if t["overall"] == "no":
                unit_sig = (t["statement"], t["level"], t["key"], t["parents"])
                if unit_sig in seen_unit_tables:
                    first_page = seen_unit_tables[unit_sig]
                    assert t["status"] == "incomplete", (stem, t)
                    assert f"page {t['pages'].split()[0]}: duplicate" in t["problems"], (stem, t)
                    assert f"page {first_page}" in t["problems"], (stem, t)
                else:
                    seen_unit_tables[unit_sig] = t["pages"].split()[0]
            if t["status"] not in ("exact", "rounding"):
                non_passing.add(
                    (stem, t["statement"], t["overall"], t["key"], t["pages"], t["status"])
                )
        if stem == "Haushaltsplan_2022":
            partial = [t for t in tables if t["overall"] == "no"]
            assert all("placed by label" in t["notes"] for t in partial)

        with (tmp_path / f"{stem}.outlined.csv").open(encoding="utf-8") as handle:
            assert list(csv.DictReader(handle)) == [], stem

        with (tmp_path / f"{stem}.amounts.csv").open(encoding="utf-8") as handle:
            amounts = list(csv.DictReader(handle))
        assert len(amounts) == want_amounts, stem

        tables_by_id = {t["table"]: t for t in tables}
        for name, (overall, level, key, row_no, page_no, expected) in OLDER_FIGURES[stem].items():
            matches = [
                a
                for a in amounts
                if tables_by_id[a["table"]]["statement"] == "result"
                and tables_by_id[a["table"]]["overall"] == overall
                and tables_by_id[a["table"]]["level"] == level
                and tables_by_id[a["table"]]["key"] == key
                and a["row"] == row_no
                and a["item"] == ""
                and a["kind"] == "plan"
                and a["year"] == str(want_year)
                and a["page"] == page_no
            ]
            assert len(matches) == 1, (stem, name, matches)
            assert matches[0]["amount"] == expected, (stem, name, matches[0])

    assert non_passing == OLDER_KNOWN
