"""Unified format dispatcher for ``election_files``."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from election_files._county_summary_table import (
    is_municipality_summary_table,
    read_municipality_summary_table,
)
from election_files.excel_io import DEFAULT_MAX_SPREADSHEET_MEMBER_BYTES, read_workbook_sheets
from election_files.federal import read_federal_zip
from election_files.headerless import HeaderlessLayout
from election_files.html_table import is_html_election_table, read_html_table
from election_files.local_common import (
    DEFAULT_LOCAL_LIMITS,
    LocalReaderLimits,
    decode_text_checked,
    read_bounded_bytes,
    refusal,
)
from election_files.municipal_table import is_municipal_seat_table, read_municipal_table
from election_files.pcwahl import read_pcwahl_html, read_pcwahl_js
from election_files.pcwahl_extract import is_pcwahl_html, is_pcwahl_js
from election_files.pdf_extract import is_pdf_bytes
from election_files.pdf_table import read_pdf_table
from election_files.reading import Reading
from election_files.report_transcription import (
    is_report_transcription_json,
    read_report_transcription,
)
from election_files.state_workbook import read_state_workbook
from election_files.state_workbook_headers import find_code_row
from election_files.wahlen_sh_companion import CompanionMap
from election_files.wahlen_sh_csv import read_wahlen_sh_csv
from election_files.zip_io import DEFAULT_MAX_MEMBER_BYTES


def read_election_file(
    path: Path,
    *,
    key: str | None = None,
    area_name: str | None = None,
    companion: Path | None = None,
    companion_map: CompanionMap | Mapping[str, Any] | None = None,
    publisher_url: str | None = None,
    max_member_bytes: int | None = None,
    state_prefix: str | None = None,
    extra_headerless_layouts: Mapping[str, HeaderlessLayout] | None = None,
    limits: LocalReaderLimits | None = None,
) -> Reading:
    """Detect the election file format by content and header structure and read it.

    Supported formats:
    - ``.zip``: Bundeswahlleiterin polling-district archive.
    - ``.csv``: ``wahlen-sh.de`` coded CSV download (requires ``companion``).
    - ``.xls`` / ``.xlsx``: statistical-office district workbook (headed with
      letter codes or SHA-256-registered headerless) or municipality seat table.
    - PDF election tables (detected by ``%PDF-`` magic bytes, independent of filename).
    - PC-Wahl JavaScript and embedded-HTML result pages (detected by content).
    - Spreadsheet-exported HTML election tables (detected by content).
    """
    if not path.is_file():
        raise refusal("file_not_found", path.name, "election file not found")

    eff_limits = DEFAULT_LOCAL_LIMITS if limits is None else limits
    with path.open("rb") as handle:
        head = handle.read(8)
    if is_pdf_bytes(head):
        return read_pdf_table(
            path,
            key=key,
            area_name=area_name,
            publisher_url=publisher_url,
            limits=eff_limits,
        )

    is_archive_or_ole = head.startswith(
        (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1")
    )
    suffix = path.suffix.lower()
    # Sniff text-based local formats by content BEFORE suffix routing so HTML/JS
    # tables saved under misleading extensions (such as Excel HTML saved as .xls)
    # reach their real content reader.
    if not is_archive_or_ole and b"\x00" not in head:
        size = path.stat().st_size
        if size > eff_limits.max_file_bytes:
            with path.open("rb") as handle:
                sample = handle.read(65_536)
            if b"\x00" not in sample:
                sample_text = sample.decode("utf-8", errors="ignore")
                if (
                    suffix in {".js", ".html", ".htm"}
                    or is_pcwahl_html(sample_text)
                    or is_html_election_table(sample_text)
                    or is_pcwahl_js(sample_text)
                ):
                    raise refusal(
                        "file_size_limit",
                        path.name,
                        f"file size {size} exceeds limit {eff_limits.max_file_bytes}",
                    )
        else:
            raw, _ = read_bounded_bytes(path, limits=eff_limits)
            if b"\x00" not in raw:
                text = decode_text_checked(raw, filename=path.name, limits=eff_limits)
                if is_pcwahl_html(text):
                    return read_pcwahl_html(
                        path,
                        key=key,
                        area_name=area_name,
                        publisher_url=publisher_url,
                        limits=eff_limits,
                    )
                if is_html_election_table(text):
                    return read_html_table(
                        path,
                        key=key,
                        area_name=area_name,
                        publisher_url=publisher_url,
                        limits=eff_limits,
                    )
                if is_pcwahl_js(text):
                    return read_pcwahl_js(
                        path,
                        key=key,
                        area_name=area_name,
                        publisher_url=publisher_url,
                        limits=eff_limits,
                    )
                if is_report_transcription_json(text):
                    return read_report_transcription(
                        path,
                        key=key,
                        publisher_url=publisher_url,
                        limits=eff_limits,
                    )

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
        if find_code_row(sheets[0]) is None and is_municipality_summary_table(sheets[0]):
            return read_municipality_summary_table(
                path,
                sheets,
                key=key,
                publisher_url=publisher_url,
                state_prefix=state_prefix,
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

    raise refusal(
        "unsupported_format",
        path.name,
        f"Unsupported election file format for {path.name!r} (extension {path.suffix!r}): "
        "content did not match PDF, PC-Wahl JS/HTML, HTML election table, .zip, .csv, .xls, or .xlsx",
    )
