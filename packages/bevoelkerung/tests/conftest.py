"""Shared fixtures and synthetic workbook builders for ``bevoelkerung`` tests."""

from __future__ import annotations

import importlib.util
import os
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType
from typing import Any

import openpyxl
import pytest

PACKAGES_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = PACKAGES_DIR.parent
POPULATION_ARCHIVE_ENV = "POPULATION_ARCHIVE"
POPULATION_HISTORY_ARCHIVE_ENV = "POPULATION_HISTORY_ARCHIVE"


def _load_sibling_conftest(package: str) -> ModuleType:
    path = PACKAGES_DIR / package / "tests" / "conftest.py"
    name = f"_shared_{package}_conftest"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        msg = f"Could not load shared test module from {path}"
        raise RuntimeError(msg)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_malenter_conftest = _load_sibling_conftest("malenter")

# Re-export the shared PostgreSQL database & sandbox-worker fixtures from packages/malenter/tests/conftest.py.
database_url = _malenter_conftest.database_url
cli_database_env = _malenter_conftest.cli_database_env
sandbox_worker_if_no_bwrap = _malenter_conftest.sandbox_worker_if_no_bwrap
sandbox_worker_without_bwrap = _malenter_conftest.sandbox_worker_without_bwrap


@pytest.fixture
def population_archive() -> Path:
    """Return the path to archived official population workbooks or skip when unset."""
    raw = os.environ.get(POPULATION_ARCHIVE_ENV, "").strip()
    if not raw:
        pytest.skip(f"{POPULATION_ARCHIVE_ENV} is not set")
    archive_dir = Path(raw).expanduser()
    assert archive_dir.is_dir(), f"{POPULATION_ARCHIVE_ENV} is not a directory: {archive_dir}"
    return archive_dir


@pytest.fixture
def population_history_archive() -> Path:
    """Return the path to the archived regional-database timeline CSV or skip when unset."""
    raw = os.environ.get(POPULATION_HISTORY_ARCHIVE_ENV, "").strip()
    if not raw:
        pytest.skip(f"{POPULATION_HISTORY_ARCHIVE_ENV} is not set")
    archive_path = Path(raw).expanduser()
    assert archive_path.exists(), f"{POPULATION_HISTORY_ARCHIVE_ENV} does not exist: {archive_path}"
    return archive_path


def write_population_timeline_csv(
    path: Path,
    *,
    area_name: str = "Musterstadt",
    day_month: str = "31.12.",
    rows: Sequence[tuple[int, Sequence[int], int]],
    age_groups: Sequence[str] = (
        "0-17 Jahre",
        "18-24 Jahre",
        "25-29 Jahre",
        "30-49 Jahre",
        "50-64 Jahre",
        "65 Jahre und älter",
    ),
    footnote: str = (
        "Grundlage sind die Fortschreibungsergebnisse auf Basis der Volkszählung 1987 "
        "(bis einschließlich 31.12.2010), des Zensus 2011 (ab dem 31.12.2011) und des "
        "Zensus 2022 (ab dem 31.12.2022)."
    ),
    with_bom: bool = True,
) -> Path:
    """Write a synthetic regional-database population time-series CSV for testing."""
    group_header = '""'
    sub_header = "Zeit"
    for label in age_groups:
        group_header += f";{label};"
        sub_header += ";Anzahl;%"
    group_header += ";Insgesamt"
    sub_header += ";Anzahl;%"

    lines = [
        f"Zeitreihe für {area_name}",
        '""',
        f"Bevölkerungsstand nach Altersgruppen in {area_name} am {day_month}",
        '""',
        group_header,
        sub_header,
    ]
    for year, counts, total in rows:
        cells = [str(year)]
        for count in counts:
            pct = f"{(count / total * 100.0) if total else 0.0:.1f}".replace(".", ",")
            cells.append(f"{count} ")
            cells.append(f"{pct} ")
        cells.append(f"{total} ")
        cells.append("100,0 ")
        lines.append(";".join(cells))
    lines.extend(
        [
            '""',
            "Informationen zur Bevölkerungsstatistik",
            footnote,
            '""',
            "© Statistisches Landesamt Musterland 2026",
        ]
    )
    text = "\n".join(lines) + "\n"
    encoding = "utf-8-sig" if with_bom else "utf-8"
    path.write_text(text, encoding=encoding)
    return path


@pytest.fixture
def build_timeline_csv() -> Any:
    """Return the synthetic population time-series CSV builder helper."""
    return write_population_timeline_csv


def write_population_workbook(
    path: Path,
    *,
    rows: Sequence[tuple[Any, Any, Any, Any, Any]],
    quarter_label: str | None = "4. Quartal 2025",
    basis_line: str | None = "Ergebnisse der Fortschreibung auf Basis des Zensus 2022",
    table_title: str
    | None = "Tabelle 1: Bevölkerung am 31. Dezember 2025 nach Gemeinden und Kreisen",
    sheet_name: str = "T1_1",
    include_cover: bool = True,
    include_t2: bool = True,
    header_row_offset: int = 0,
    col_offset: int = 0,
    column_order: tuple[str, ...] = ("ags", "name", "male", "female", "total"),
    single_header_row: bool = False,
) -> Path:
    """Build a small synthetic population workbook with ``openpyxl`` for testing."""
    wb = openpyxl.Workbook()
    first_ws = wb.active
    assert first_ws is not None

    if include_cover:
        cover = first_ws
        cover.title = "V0_1"
        cover.cell(row=3, column=1, value="Statistisches Amt")
        cover.cell(row=15, column=4, value="STATISTISCHE BERICHTE")
        cover.cell(row=18, column=1, value="Bevölkerung der Gemeinden")
        if quarter_label is not None:
            cover.cell(row=20, column=2, value=quarter_label)
        if basis_line is not None:
            cover.cell(row=21, column=1, value=basis_line)
        cover.cell(row=23, column=1, value="Herausgegeben am: 12. Juni 2026")
        ws = wb.create_sheet(sheet_name)
    else:
        ws = first_ws
        ws.title = sheet_name

    r = 1 + header_row_offset
    if table_title is not None:
        ws.cell(row=r, column=1 + col_offset, value=table_title)
        r += 1
    if not include_cover and basis_line is not None:
        ws.cell(row=r, column=1 + col_offset, value=basis_line)
        r += 1

    r += 1  # blank spacer row like the real workbooks

    labels = {
        "ags": "AGS",
        "name": "KREISFREIE STADT\nKreis\nGemeinde",
        "male": "männlich",
        "female": "weiblich",
        "total": "insgesamt",
    }

    if single_header_row:
        for idx, col_key in enumerate(column_order):
            ws.cell(row=r, column=1 + col_offset + idx, value=labels[col_key])
        r += 1
    else:
        for idx, col_key in enumerate(column_order):
            if col_key in {"ags", "name"}:
                ws.cell(row=r, column=1 + col_offset + idx, value=labels[col_key])
            elif col_key == "male":
                ws.cell(row=r, column=1 + col_offset + idx, value="Geschlecht")
        r += 1
        for idx, col_key in enumerate(column_order):
            if col_key in {"male", "female", "total"}:
                ws.cell(row=r, column=1 + col_offset + idx, value=labels[col_key])
        r += 1

    r += 1  # blank row between header and first data row

    field_index = {"ags": 0, "name": 1, "male": 2, "female": 3, "total": 4}
    for row_vals in rows:
        for idx, col_key in enumerate(column_order):
            ws.cell(row=r, column=1 + col_offset + idx, value=row_vals[field_index[col_key]])
        r += 1

    if include_t2:
        t2 = wb.create_sheet("T2_1")
        t2.cell(row=1, column=1, value="Tabelle 2: Bevölkerung am 31. Dezember 2025 nach Ämtern")
        t2.cell(row=3, column=1, value="Amtsschlüssel")
        t2.cell(row=3, column=2, value="Amt\namtsfreie Gemeinde\nStadt")
        t2.cell(row=3, column=3, value="Geschlecht")
        t2.cell(row=4, column=3, value="männlich")
        t2.cell(row=4, column=4, value="weiblich")
        t2.cell(row=4, column=5, value="insgesamt")
        t2.cell(row=6, column=1, value="9901")
        t2.cell(row=6, column=2, value="Musteramt")
        t2.cell(row=6, column=3, value=100)
        t2.cell(row=6, column=4, value=120)
        t2.cell(row=6, column=5, value=220)

    wb.save(path)
    wb.close()
    return path


@pytest.fixture
def build_workbook() -> Any:
    """Return the synthetic population workbook builder helper."""
    return write_population_workbook


@pytest.fixture
def musterstadt_dir(tmp_path: Path) -> Path:
    """Create a synthetic test instance directory with ``instance.toml`` and ``sources/population.toml``."""
    inst = tmp_path / "musterstadt"
    sources = inst / "sources"
    sources.mkdir(parents=True)
    (inst / "instance.toml").write_text(
        """
[area]
ars = "990550028028"
name = "Musterstadt"
level = "municipality"
""".strip()
        + "\n",
        encoding="utf-8",
    )
    (sources / "population.toml").write_text(
        """
id = "musterland_population"
title = "Bevölkerung der Gemeinden im Musterland"
publisher = "Statistisches Landesamt Musterland"
address = "https://opendata.example.invalid"
licence = "DL-DE-BY-2.0"

[files]
"2021-12-31" = "https://stats.example.invalid/pop_2021.xlsx"
"2022-12-31" = "https://stats.example.invalid/pop_2022.xlsx"
"2025-12-31" = "https://stats.example.invalid/pop_2025.xlsx"
""".strip()
        + "\n",
        encoding="utf-8",
    )
    (sources / "population_history.toml").write_text(
        """
id = "musterland_population_timeline"
format = "timeline_csv"
workbook_source = "population"
title = "Bevölkerungsstand nach Altersgruppen in Musterstadt am 31.12."
publisher = "Statistisches Landesamt Musterland"
address = "https://opendata.example.invalid"
licence = "DL-DE-BY-2.0"

[files]
export = "https://region.example.invalid/detail_timelineexport/999/"
""".strip()
        + "\n",
        encoding="utf-8",
    )
    return inst
