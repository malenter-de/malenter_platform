"""Shared fixtures and synthetic file builders for ``finanzstatistik`` tests."""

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
FINANZSTATISTIK_ARCHIVE_ENV = "FINANZSTATISTIK_ARCHIVE"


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

# Re-export the shared PostgreSQL database fixtures from packages/malenter/tests/conftest.py.
database_url = _malenter_conftest.database_url
cli_database_env = _malenter_conftest.cli_database_env


@pytest.fixture
def finanzstatistik_archive() -> Path:
    """Return the datasets data root pointed to by ``FINANZSTATISTIK_ARCHIVE`` or skip."""
    raw = os.environ.get(FINANZSTATISTIK_ARCHIVE_ENV, "").strip()
    if not raw:
        pytest.skip(f"{FINANZSTATISTIK_ARCHIVE_ENV} is not set")
    archive_dir = Path(raw).expanduser()
    assert archive_dir.is_dir(), f"{FINANZSTATISTIK_ARCHIVE_ENV} is not a directory: {archive_dir}"
    return archive_dir


def write_debt_workbook(
    path: Path,
    *,
    rows: Sequence[tuple[Any, ...]],
    year: int = 2024,
    unit_label: str = "volle Euro",
    per_resident_label: str = "Betrag je Einwohner:in\nin Euro",
    sheet_name: str = "Gemeindetabelle",
    key_header: str = "Schlüssel für Gem./Gv.",
    include_cover: bool = True,
    header_row_offset: int = 0,
    col_offset: int = 0,
    non_public_only: bool = False,
    title_text: str | None = None,
) -> Path:
    """Build a synthetic core-budget debt ``.xlsx`` workbook for testing.

    For standard split workbooks (``non_public_only=False``), each tuple in ``rows`` has
    13 values matching columns A..M:
    ``(key, name, pop, total, yoy, per_res, np_total, np_yoy, np_per_res, inv, cash, pub_total, pub_cash)``.

    For ``non_public_only=True`` (mirroring the 2021 non-public-only layout), each tuple has
    8 values matching columns A..H:
    ``(key, name, pop, np_total, np_yoy, inv, cash, np_per_res)``.
    """
    wb = openpyxl.Workbook()
    first_ws = wb.active
    assert first_ws is not None

    if include_cover:
        cover = first_ws
        cover.title = "Seite 1 - Titel"
        cover.cell(row=15, column=4, value="Gemeindetabelle")
        cover.cell(row=19, column=2, value="Schulden der kommunalen Kernhaushalte")
        cover.cell(row=21, column=7, value=f"in Musterland {year}")
        cover.cell(row=23, column=5, value=f"Herausgegeben am: 3. September {year + 1}")
        ws = wb.create_sheet(sheet_name)
    else:
        ws = first_ws
        ws.title = sheet_name

    r0 = 1 + header_row_offset
    c0 = 1 + col_offset
    heading = (
        title_text
        if title_text is not None
        else f"Schulden der kommunalen Kernhaushalte in Musterland am 31.12.{year} – Gemeindetabelle"
    )
    if heading:
        ws.cell(row=r0, column=c0, value=heading)

    hdr = r0 + 2
    if non_public_only:
        ws.cell(row=hdr, column=c0, value=key_header)
        ws.cell(row=hdr, column=c0 + 1, value="Gebietskörperschaft")
        ws.cell(row=hdr, column=c0 + 2, value=f"Bevölkerung am 30.06.{year}")
        ws.cell(
            row=hdr,
            column=c0 + 3,
            value=f"Schulden beim nicht-öffentlichen Bereich\nam 31.12.{year}",
        )
        ws.merge_cells(start_row=hdr, start_column=c0 + 3, end_row=hdr, end_column=c0 + 7)
        ws.cell(row=hdr + 1, column=c0 + 3, value="insgesamt")
        ws.merge_cells(start_row=hdr + 1, start_column=c0 + 3, end_row=hdr + 2, end_column=c0 + 4)
        ws.cell(row=hdr + 1, column=c0 + 5, value="davon")
        ws.merge_cells(start_row=hdr + 1, start_column=c0 + 5, end_row=hdr + 1, end_column=c0 + 6)
        ws.cell(row=hdr + 1, column=c0 + 7, value="pro Kopf")
        ws.cell(row=hdr + 2, column=c0 + 5, value="Investitions-kredite")
        ws.cell(row=hdr + 2, column=c0 + 6, value="Kassen-kredite")
        ws.cell(row=hdr + 3, column=c0 + 3, value=unit_label)
        ws.cell(row=hdr + 3, column=c0 + 4, value="Veränd. gegenüber Vorjahr\nin %")
        ws.cell(row=hdr + 3, column=c0 + 5, value=unit_label)
        ws.merge_cells(start_row=hdr + 3, start_column=c0 + 5, end_row=hdr + 3, end_column=c0 + 6)
        ws.cell(row=hdr + 3, column=c0 + 7, value="Euro")
        data_start = hdr + 5
    else:
        ws.cell(row=hdr, column=c0, value=key_header)
        ws.merge_cells(start_row=hdr, start_column=c0, end_row=hdr + 4, end_column=c0)
        ws.cell(row=hdr, column=c0 + 1, value="Gebietskörperschaft")
        ws.merge_cells(start_row=hdr, start_column=c0 + 1, end_row=hdr + 4, end_column=c0 + 1)
        ws.cell(row=hdr, column=c0 + 2, value=f"Bevölkerung am 30.06.{year}")
        ws.merge_cells(start_row=hdr, start_column=c0 + 2, end_row=hdr + 4, end_column=c0 + 2)
        ws.cell(row=hdr, column=c0 + 3, value="Insgesamt")
        ws.merge_cells(start_row=hdr, start_column=c0 + 3, end_row=hdr + 3, end_column=c0 + 5)
        ws.cell(row=hdr, column=c0 + 6, value="davon")
        ws.merge_cells(start_row=hdr, start_column=c0 + 6, end_row=hdr, end_column=c0 + 12)

        ws.cell(row=hdr + 1, column=c0 + 6, value="beim nicht-öffentlichen Bereich")
        ws.merge_cells(start_row=hdr + 1, start_column=c0 + 6, end_row=hdr + 1, end_column=c0 + 10)
        ws.cell(row=hdr + 1, column=c0 + 11, value="beim öffentlichen Bereich")
        ws.merge_cells(start_row=hdr + 1, start_column=c0 + 11, end_row=hdr + 1, end_column=c0 + 12)

        ws.cell(row=hdr + 2, column=c0 + 6, value="insgesamt")
        ws.merge_cells(start_row=hdr + 2, start_column=c0 + 6, end_row=hdr + 3, end_column=c0 + 8)
        ws.cell(row=hdr + 2, column=c0 + 9, value="davon")
        ws.merge_cells(start_row=hdr + 2, start_column=c0 + 9, end_row=hdr + 2, end_column=c0 + 10)
        ws.cell(row=hdr + 2, column=c0 + 11, value="insgesamt")
        ws.merge_cells(start_row=hdr + 2, start_column=c0 + 11, end_row=hdr + 3, end_column=c0 + 11)
        ws.cell(row=hdr + 2, column=c0 + 12, value="darunter\nKassen-\nkredite")
        ws.merge_cells(start_row=hdr + 2, start_column=c0 + 12, end_row=hdr + 3, end_column=c0 + 12)

        ws.cell(row=hdr + 3, column=c0 + 9, value="Investitions-kredite")
        ws.cell(row=hdr + 3, column=c0 + 10, value="Kassen-kredite")

        ws.cell(row=hdr + 4, column=c0 + 3, value=unit_label)
        ws.cell(row=hdr + 4, column=c0 + 4, value="Veränd. gegenüber Vorjahr\nin %")
        ws.cell(row=hdr + 4, column=c0 + 5, value=per_resident_label)
        ws.cell(row=hdr + 4, column=c0 + 6, value=unit_label)
        ws.cell(row=hdr + 4, column=c0 + 7, value="Veränd. gegenüber Vorjahr\nin %")
        ws.cell(row=hdr + 4, column=c0 + 8, value=per_resident_label)
        ws.cell(row=hdr + 4, column=c0 + 9, value=unit_label)
        ws.merge_cells(start_row=hdr + 4, start_column=c0 + 9, end_row=hdr + 4, end_column=c0 + 10)
        ws.cell(row=hdr + 4, column=c0 + 11, value=unit_label)
        ws.merge_cells(start_row=hdr + 4, start_column=c0 + 11, end_row=hdr + 4, end_column=c0 + 12)
        data_start = hdr + 6

    for offset, row_vals in enumerate(rows):
        for idx, val in enumerate(row_vals):
            ws.cell(row=data_start + offset, column=c0 + idx, value=val)

    wb.save(path)
    wb.close()
    return path


def write_wegweiser_csv(
    path: Path,
    *,
    municipality_header: str = "Musterstadt (im Landkreis Musterkreis)",
    column_municipality: str = "Musterstadt",
    years: Sequence[int] = (2022, 2023, 2024),
    indicator_rows: Sequence[tuple[str, Sequence[str]]],
    include_footer: bool = True,
) -> Path:
    """Build a synthetic Latin-1 semicolon-separated Wegweiser Kommune CSV."""
    lines: list[str] = [
        "Finanzen",
        municipality_header,
        "",
    ]
    header_cols = ["Indikatoren"] + [f'"{y}\n{column_municipality}"' for y in years]
    lines.append(";".join(header_cols))
    for label, values in indicator_rows:
        lines.append(";".join([label, *values]))
    if include_footer:
        lines.extend(
            [
                "",
                '"k.A. = keine Angaben bei fehlender Verfügbarkeit."',
                "Ab dem Berichtsjahr 2011 und 2022 nach dem Zensus 2011 bzw. 2022",
                '"Quelle: Statistische Ämter der Länder, eigene Berechnungen"',
                '"Lizenz: Creative Commons Zero 1.0 (CC0 1.0)"',
            ]
        )
    path.write_bytes(("\r\n".join(lines) + "\r\n").encode("latin-1"))
    return path


@pytest.fixture
def build_debt_workbook() -> Any:
    """Return the synthetic debt workbook builder helper."""
    return write_debt_workbook


@pytest.fixture
def build_wegweiser_csv() -> Any:
    """Return the synthetic Wegweiser CSV builder helper."""
    return write_wegweiser_csv


@pytest.fixture
def musterstadt_dir(tmp_path: Path) -> Path:
    """Create a synthetic test instance directory with both finance-statistics sources."""
    inst = tmp_path / "musterstadt"
    sources = inst / "sources"
    sources.mkdir(parents=True)
    (inst / "instance.toml").write_text(
        """
[area]
ars = "999950028028"
name = "Musterstadt"
level = "municipality"
""".strip()
        + "\n",
        encoding="utf-8",
    )
    (sources / "core_budget_debt.toml").write_text(
        """
id = "musterland_core_budget_debt"
format = "debt_xlsx"
title = "Schulden der kommunalen Kernhaushalte im Musterland (Gemeindetabelle)"
publisher = "Statistisches Landesamt Musterland"
address = "https://opendata.example.invalid"
licence = "DL-DE-BY-2.0"
state_code = "99"

[files]
"2021" = "https://stats.example.invalid/debt_2021.xlsx"
"2022" = "https://stats.example.invalid/debt_2022.xlsx"
"2023" = "https://stats.example.invalid/debt_2023.xlsx"
"2024" = "https://stats.example.invalid/debt_2024.xlsx"
""".strip()
        + "\n",
        encoding="utf-8",
    )
    (sources / "wegweiser_finances.toml").write_text(
        """
id = "wegweiser_finances"
format = "wegweiser_csv"
title = "Wegweiser Kommune – Finanzen"
publisher = "Bertelsmann Stiftung"
address = "https://www.wegweiser-kommune.de"
licence = "CC0-1.0"
area_name = "Musterstadt (im Landkreis Musterkreis)"

[files]
export = "https://wegweiser.example.invalid/finanzen+musterstadt+2022-2024+tabelle.csv"
definitions = "https://wegweiser.example.invalid/finanzen.pdf"
""".strip()
        + "\n",
        encoding="utf-8",
    )
    return inst
