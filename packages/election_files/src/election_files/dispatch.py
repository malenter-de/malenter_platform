"""Unified format dispatcher for ``election_files``."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from election_files.excel_io import DEFAULT_MAX_SPREADSHEET_MEMBER_BYTES, read_workbook_sheets
from election_files.federal import read_federal_zip
from election_files.headerless import HeaderlessLayout
from election_files.municipal_table import is_municipal_seat_table, read_municipal_table
from election_files.reading import ElectionFileError, Reading
from election_files.state_workbook import read_state_workbook
from election_files.wahlen_sh_companion import CompanionMap
from election_files.wahlen_sh_csv import read_wahlen_sh_csv
from election_files.zip_io import DEFAULT_MAX_MEMBER_BYTES


def read_election_file(
    path: Path,
    *,
    key: str | None = None,
    companion: Path | None = None,
    companion_map: CompanionMap | Mapping[str, Any] | None = None,
    publisher_url: str | None = None,
    max_member_bytes: int | None = None,
    state_prefix: str | None = None,
    extra_headerless_layouts: Mapping[str, HeaderlessLayout] | None = None,
) -> Reading:
    """Detect the election file format by extension and header structure and read it.

    Supported formats:
    - ``.zip``: Bundeswahlleiterin polling-district archive.
    - ``.csv``: ``wahlen-sh.de`` coded CSV download (requires ``companion``).
    - ``.xls`` / ``.xlsx``: statistical-office district workbook (headed with
      letter codes or SHA-256-registered headerless) or municipality seat table.
    """
    if not path.is_file():
        raise ElectionFileError(f"Election file not found: {path}")
    suffix = path.suffix.lower()
    if suffix == ".zip":
        zip_limit = DEFAULT_MAX_MEMBER_BYTES if max_member_bytes is None else max_member_bytes
        return read_federal_zip(
            path,
            key=key,
            publisher_url=publisher_url,
            max_member_bytes=zip_limit,
        )
    sheet_limit = (
        DEFAULT_MAX_SPREADSHEET_MEMBER_BYTES if max_member_bytes is None else max_member_bytes
    )
    if suffix == ".csv":
        return read_wahlen_sh_csv(
            path,
            companion=companion,
            companion_map=companion_map,
            key=key,
            publisher_url=publisher_url,
            max_member_bytes=sheet_limit,
            state_prefix=state_prefix,
        )
    if suffix in {".xls", ".xlsx"}:
        sheets = read_workbook_sheets(path, max_member_bytes=sheet_limit)
        if is_municipal_seat_table(sheets[0]):
            return read_municipal_table(
                path,
                key=key,
                publisher_url=publisher_url,
                max_member_bytes=sheet_limit,
                _sheets=sheets,
            )
        return read_state_workbook(
            path,
            key=key,
            publisher_url=publisher_url,
            max_member_bytes=sheet_limit,
            state_prefix=state_prefix,
            extra_headerless_layouts=extra_headerless_layouts,
            _sheets=sheets,
        )
    raise ElectionFileError(
        f"Unsupported election file extension {path.suffix!r} for {path.name}; "
        "expected .zip, .csv, .xls, or .xlsx"
    )
