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

# Re-export the shared PostgreSQL database & sandbox-worker fixtures from packages/malenter/tests/conftest.py.
database_url = _malenter_conftest.database_url
cli_database_env = _malenter_conftest.cli_database_env
sandbox_worker_if_no_bwrap = _malenter_conftest.sandbox_worker_if_no_bwrap
sandbox_worker_without_bwrap = _malenter_conftest.sandbox_worker_without_bwrap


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


def _pdf_escape(text: str) -> bytes:
    """Encode text in PDF WinAnsiEncoding (cp1252) with parentheses/backslashes escaped."""
    raw = text.encode("cp1252")
    out = bytearray()
    for b in raw:
        if b in (ord("\\"), ord("("), ord(")")):
            out.append(ord("\\"))
        out.append(b)
    return bytes(out)


def write_text_pdf(
    path: Path,
    pages: Sequence[Sequence[tuple[float, float, str]]],
    *,
    width: float = 842.0,
    height: float = 595.0,
) -> Path:
    """Build a minimal valid PDF with positioned text lines ``(x, y, text)`` per page."""
    objects: list[bytes] = []

    # 1: Catalog, 2: Pages, 3: Font (Helvetica with WinAnsiEncoding)
    page_count = len(pages)
    page_obj_nums = [4 + i * 2 for i in range(page_count)]
    kids_str = " ".join(f"{n} 0 R" for n in page_obj_nums)

    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")
    objects.append(f"<< /Type /Pages /Kids [ {kids_str} ] /Count {page_count} >>".encode("ascii"))
    objects.append(
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    )

    for idx, items in enumerate(pages):
        content_obj_num = 5 + idx * 2
        stream_lines: list[bytes] = [b"BT", b"/F1 8 Tf"]
        for x, y, text in items:
            escaped = _pdf_escape(text)
            stream_lines.append(f"1 0 0 1 {x:.1f} {y:.1f} Tm (".encode("ascii") + escaped + b") Tj")
        stream_lines.append(b"ET")
        stream_bytes = b"\n".join(stream_lines) + b"\n"

        page_dict = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {width:.0f} {height:.0f}] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_obj_num} 0 R >>"
        ).encode("ascii")
        content_obj = (
            f"<< /Length {len(stream_bytes)} >>\nstream\n".encode("ascii")
            + stream_bytes
            + b"endstream"
        )
        objects.append(page_dict)
        objects.append(content_obj)

    buf = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for obj_num, body in enumerate(objects, start=1):
        offsets.append(len(buf))
        buf.extend(f"{obj_num} 0 obj\n".encode("ascii"))
        buf.extend(body)
        buf.extend(b"\nendobj\n")

    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    buf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "ascii"
        )
    )
    path.write_bytes(bytes(buf))
    return path


def write_real_tax_workbook(
    path: Path,
    *,
    rows: Sequence[tuple[Any, ...]],
    year: int = 2022,
    sheet_name: str = "Tab. 6",
    key_header: str = "Nr.",
    extra_header_col: str | None = None,
) -> Path:
    """Build a synthetic Realsteuervergleich L II 7 ``.xlsx`` workbook.

    Each row tuple in ``rows`` has 22 elements matching columns A..V:
    ``(key, name, ga_rev, ga_rate, ga_base, gb_rev, gb_rate, gb_base, gw_rev,
    gw_rate, gw_base, real_total, cap_total, cap_trade, inc_share, vat_share,
    levy, strength, pr_total, pr_cap, pr_strength, residents)``.
    District heading rows may have ``None`` in numeric columns.
    """
    wb = openpyxl.Workbook()
    cover = wb.active
    assert cover is not None
    cover.title = "Inhalt"
    cover.cell(row=1, column=1, value=f"Realsteuervergleich in Musterland {year}")

    ws = wb.create_sheet(sheet_name)
    ws.cell(
        row=1,
        column=1,
        value=f"6. Realsteuer-Istaufkommen, Hebesätze, Grundbeträge und Steuerkraft {year}",
    )
    ws.cell(row=2, column=1, value="nach Gemeinden")

    hdr = 4
    ws.cell(row=hdr, column=1, value=key_header)
    ws.merge_cells(start_row=hdr, start_column=1, end_row=hdr + 2, end_column=1)
    ws.cell(row=hdr, column=2, value="Gemeinde")
    ws.merge_cells(start_row=hdr, start_column=2, end_row=hdr + 2, end_column=2)

    ws.cell(row=hdr, column=3, value="Grundsteuer A")
    ws.merge_cells(start_row=hdr, start_column=3, end_row=hdr, end_column=5)
    ws.cell(row=hdr + 1, column=3, value="Ist-aufkommen")
    ws.cell(row=hdr + 1, column=4, value="Hebe-satz")
    ws.cell(row=hdr + 1, column=5, value="Grund-beträge")
    ws.cell(row=hdr + 2, column=3, value="EUR")
    ws.cell(row=hdr + 2, column=4, value="%")
    ws.cell(row=hdr + 2, column=5, value="EUR")

    ws.cell(row=hdr, column=6, value="Grundsteuer B")
    ws.merge_cells(start_row=hdr, start_column=6, end_row=hdr, end_column=8)
    ws.cell(row=hdr + 1, column=6, value="Ist-aufkommen")
    ws.cell(row=hdr + 1, column=7, value="Hebe-satz")
    ws.cell(row=hdr + 1, column=8, value="Grund-beträge")
    ws.cell(row=hdr + 2, column=6, value="EUR")
    ws.cell(row=hdr + 2, column=7, value="%")
    ws.cell(row=hdr + 2, column=8, value="EUR")

    ws.cell(row=hdr, column=9, value="Gewerbesteuer")
    ws.merge_cells(start_row=hdr, start_column=9, end_row=hdr, end_column=11)
    ws.cell(row=hdr + 1, column=9, value="Ist-aufkommen")
    ws.cell(row=hdr + 1, column=10, value="Hebe-satz")
    ws.cell(row=hdr + 1, column=11, value="Grund-beträge")
    ws.cell(row=hdr + 2, column=9, value="EUR")
    ws.cell(row=hdr + 2, column=10, value="%")
    ws.cell(row=hdr + 2, column=11, value="EUR")

    ws.cell(row=hdr, column=12, value="Realsteuer-Istaufkommen insgesamt")
    ws.merge_cells(start_row=hdr, start_column=12, end_row=hdr + 1, end_column=12)
    ws.cell(row=hdr + 2, column=12, value="EUR")

    ws.cell(row=hdr, column=13, value="Realsteueraufbringungskraft")
    ws.merge_cells(start_row=hdr, start_column=13, end_row=hdr, end_column=14)
    ws.cell(row=hdr + 1, column=13, value="insgesamt")
    ws.cell(row=hdr + 1, column=14, value="darunter Gewerbesteuer")
    ws.cell(row=hdr + 2, column=13, value="EUR")
    ws.cell(row=hdr + 2, column=14, value="EUR")

    ws.cell(row=hdr, column=15, value="Gemeindeanteil an der")
    ws.merge_cells(start_row=hdr, start_column=15, end_row=hdr, end_column=16)
    ws.cell(row=hdr + 1, column=15, value="Einkommen-steuer")
    ws.cell(row=hdr + 1, column=16, value="Umsatz-steuer")
    ws.cell(row=hdr + 2, column=15, value="EUR")
    ws.cell(row=hdr + 2, column=16, value="EUR")

    ws.cell(row=hdr, column=17, value="Gewerbe-steuer-umlage")
    ws.merge_cells(start_row=hdr, start_column=17, end_row=hdr + 1, end_column=17)
    ws.cell(row=hdr + 2, column=17, value="EUR")

    ws.cell(row=hdr, column=18, value="Steuer-einnahmekraft insgesamt")
    ws.merge_cells(start_row=hdr, start_column=18, end_row=hdr + 1, end_column=18)
    ws.cell(row=hdr + 2, column=18, value="EUR")

    ws.cell(row=hdr, column=19, value="Je Einwohnerin / Einwohner")
    ws.merge_cells(start_row=hdr, start_column=19, end_row=hdr, end_column=21)
    ws.cell(row=hdr + 1, column=19, value="Realsteuer-Istaufkommen insgesamt")
    ws.cell(row=hdr + 1, column=20, value="Realsteuer-aufbringungskraft")
    ws.cell(row=hdr + 1, column=21, value="Steuer-einnahmekraft")
    ws.cell(row=hdr + 2, column=19, value="EUR")
    ws.cell(row=hdr + 2, column=20, value="EUR")
    ws.cell(row=hdr + 2, column=21, value="EUR")

    ws.cell(row=hdr, column=22, value=f"Einwohner am 30.06.{year}")
    ws.merge_cells(start_row=hdr, start_column=22, end_row=hdr + 2, end_column=22)

    if extra_header_col is not None:
        ws.cell(row=hdr, column=23, value=extra_header_col)

    data_start = hdr + 4
    for offset, row_vals in enumerate(rows):
        for idx, val in enumerate(row_vals):
            ws.cell(row=data_start + offset, column=1 + idx, value=val)

    wb.save(path)
    wb.close()
    return path


@pytest.fixture
def build_text_pdf() -> Any:
    """Return the synthetic positioned-text PDF builder helper."""
    return write_text_pdf


@pytest.fixture
def build_real_tax_workbook() -> Any:
    """Return the synthetic Realsteuervergleich workbook builder helper."""
    return write_real_tax_workbook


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
