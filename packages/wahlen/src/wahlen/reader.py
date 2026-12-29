"""Sandboxed entry points for reading official election files via ``malenter.sandbox``.

Every election file passes :func:`malenter.intake.preflight_file` in the parent
and deep structural inspection inside ``bwrap`` before any reader in
``election_files`` opens it. Coded ``wahlen-sh.de`` CSV downloads read their
companion ``.xlsx`` workbook in a separate sandbox first and hand the validated
:class:`CompanionMap` to the CSV sandbox as plain JSON data, keeping every
sandbox invocation strictly single-file.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from election_files.area_totals import AreaTotals
from election_files.reading import ElectionFileError, Reading
from election_files.wahlen_sh_companion import CompanionMap
from malenter._sandbox_codec import to_json_data
from malenter.intake import IntakeException, preflight_file
from malenter.sandbox import DEFAULT_LIMITS, SandboxLimits, run_reader_in_sandbox

# Unkeyed whole-country Bundeswahlleiterin ZIPs hold ~95,000 units and serialize
# to up to ~524 MiB of typed JSON (~3.6 GiB RSS for btw21_wbz.zip). Keyed reads
# (including ``wahlen freeze``) and all non-federal files stay on DEFAULT_LIMITS.
_UNKEYED_FEDERAL_LIMITS = SandboxLimits(
    memory_bytes=6 * 1024 * 1024 * 1024,
    max_output_bytes=768 * 1024 * 1024,
)


def read_federal_zip_sandboxed(
    path: Path,
    *,
    key: str | None = None,
    publisher_url: str | None = None,
    max_member_bytes: int | None = None,
    intake_exceptions: Sequence[IntakeException] = (),
    limits: SandboxLimits | None = None,
) -> Reading:
    """Read one Bundeswahlleiterin ZIP archive inside ``malenter.sandbox``."""
    kwargs: dict[str, Any] = {
        "key": key,
        "publisher_url": publisher_url,
    }
    if max_member_bytes is not None:
        kwargs["max_member_bytes"] = max_member_bytes
    effective_limits = (
        limits
        if limits is not None
        else (_UNKEYED_FEDERAL_LIMITS if key is None else DEFAULT_LIMITS)
    )
    return run_reader_in_sandbox(
        path,
        "election_files.federal:read_federal_zip",
        Reading,
        kind="zip",
        kwargs=kwargs,
        exceptions=intake_exceptions,
        error_types=(ElectionFileError,),
        limits=effective_limits,
    )


_LOCAL_SUFFIX_KINDS: dict[str, str] = {
    ".pdf": "pdf",
    ".html": "html",
    ".htm": "html",
    ".js": "js",
}


def read_election_file_sandboxed(
    path: Path,
    *,
    key: str | None = None,
    area_name: str | None = None,
    companion: Path | None = None,
    publisher_url: str | None = None,
    max_member_bytes: int | None = None,
    state_prefix: str | None = None,
    intake_exceptions: Sequence[IntakeException] = (),
    limits: SandboxLimits | None = None,
) -> Reading:
    """Read any supported election file (``.zip``, ``.csv``, ``.xls``, ``.xlsx``, ``.js``, ``.html``, ``.htm``, ``.pdf``) in ``bwrap``.

    For coded ``.csv`` downloads, the CSV passes parent preflight first, then
    the companion ``.xlsx`` is checked and parsed in its own single-file
    sandbox, and finally the CSV is checked and parsed in a second single-file
    sandbox receiving only the validated companion mapping as plain data.
    For local result pages and municipal tables (``.js``, ``.html``, ``.htm``,
    ``.pdf``), ``area_name`` selects the municipality when a page covers more
    than one area.
    """
    suffix = path.suffix.lower()
    if suffix == ".zip":
        return read_federal_zip_sandboxed(
            path,
            key=key,
            publisher_url=publisher_url,
            max_member_bytes=max_member_bytes,
            intake_exceptions=intake_exceptions,
            limits=limits,
        )

    effective_limits = limits if limits is not None else DEFAULT_LIMITS

    if suffix in {".xls", ".xlsx"}:
        kind = "xls" if suffix == ".xls" else "xlsx"
        sheet_kwargs: dict[str, Any] = {
            "key": key,
            "publisher_url": publisher_url,
            "state_prefix": state_prefix,
        }
        if max_member_bytes is not None:
            sheet_kwargs["max_member_bytes"] = max_member_bytes
        return run_reader_in_sandbox(
            path,
            "election_files.dispatch:read_election_file",
            Reading,
            kind=kind,
            kwargs=sheet_kwargs,
            exceptions=intake_exceptions,
            error_types=(ElectionFileError,),
            limits=effective_limits,
        )

    if suffix == ".csv":
        # Preflight the CSV in the parent first so an oversized or binary-disguised
        # CSV is refused immediately before spawning a companion sandbox.
        preflight_file(path, kind="csv", exceptions=intake_exceptions)
        if companion is None:
            raise ElectionFileError(
                f"Coded CSV {path.name} requires a companion field-name workbook (--companion)"
            )
        comp_kwargs: dict[str, Any] = {}
        if max_member_bytes is not None:
            comp_kwargs["max_member_bytes"] = max_member_bytes
        companion_map = run_reader_in_sandbox(
            companion,
            "election_files.wahlen_sh_companion:read_companion_xlsx",
            CompanionMap,
            kind="xlsx",
            kwargs=comp_kwargs,
            exceptions=intake_exceptions,
            error_types=(ElectionFileError,),
            limits=effective_limits,
        )
        csv_kwargs: dict[str, Any] = {
            "companion_map": to_json_data(companion_map),
            "key": key,
            "publisher_url": publisher_url,
            "state_prefix": state_prefix,
        }
        if max_member_bytes is not None:
            csv_kwargs["max_member_bytes"] = max_member_bytes
        return run_reader_in_sandbox(
            path,
            "election_files.wahlen_sh_csv:read_wahlen_sh_csv",
            Reading,
            kind="csv",
            kwargs=csv_kwargs,
            exceptions=intake_exceptions,
            error_types=(ElectionFileError,),
            limits=effective_limits,
        )

    if suffix in _LOCAL_SUFFIX_KINDS:
        local_kwargs: dict[str, Any] = {
            "key": key,
            "area_name": area_name,
            "publisher_url": publisher_url,
        }
        return run_reader_in_sandbox(
            path,
            "election_files.dispatch:read_election_file",
            Reading,
            kind=_LOCAL_SUFFIX_KINDS[suffix],
            kwargs=local_kwargs,
            exceptions=intake_exceptions,
            error_types=(ElectionFileError,),
            limits=effective_limits,
        )

    # Let parent preflight refuse missing files and unsupported suffixes consistently.
    preflight_file(path, exceptions=intake_exceptions)
    raise ElectionFileError(
        f"Unsupported election file extension {path.suffix!r} for {path.name}; "
        "expected .zip, .csv, .xls, .xlsx, .js, .html, .htm, or .pdf"
    )


def total_federal_zip_sandboxed(
    path: Path,
    *,
    area_key_prefix: str | None = None,
    publisher_url: str | None = None,
    max_member_bytes: int | None = None,
    intake_exceptions: Sequence[IntakeException] = (),
    limits: SandboxLimits | None = None,
) -> AreaTotals:
    """Sum one Bundeswahlleiterin ZIP archive inside ``malenter.sandbox`` (< 2 GiB)."""
    kwargs: dict[str, Any] = {
        "area_key_prefix": area_key_prefix,
        "publisher_url": publisher_url,
    }
    if max_member_bytes is not None:
        kwargs["max_member_bytes"] = max_member_bytes
    effective_limits = limits if limits is not None else DEFAULT_LIMITS
    return run_reader_in_sandbox(
        path,
        "election_files.federal_totals:total_federal_zip",
        AreaTotals,
        kind="zip",
        kwargs=kwargs,
        exceptions=intake_exceptions,
        error_types=(ElectionFileError,),
        limits=effective_limits,
    )


def total_state_workbook_sandboxed(
    path: Path,
    *,
    area_key_prefix: str | None = None,
    publisher_url: str | None = None,
    max_member_bytes: int | None = None,
    state_prefix: str | None = None,
    intake_exceptions: Sequence[IntakeException] = (),
    limits: SandboxLimits | None = None,
) -> AreaTotals:
    """Sum one statistical-office polling-district workbook inside ``malenter.sandbox``."""
    suffix = path.suffix.lower()
    if suffix not in {".xls", ".xlsx"}:
        preflight_file(path, exceptions=intake_exceptions)
        raise ElectionFileError(
            f"Unsupported state workbook extension {path.suffix!r} for {path.name}"
        )
    kind = "xls" if suffix == ".xls" else "xlsx"
    kwargs: dict[str, Any] = {
        "area_key_prefix": area_key_prefix,
        "publisher_url": publisher_url,
        "state_prefix": state_prefix,
    }
    if max_member_bytes is not None:
        kwargs["max_member_bytes"] = max_member_bytes
    effective_limits = limits if limits is not None else DEFAULT_LIMITS
    return run_reader_in_sandbox(
        path,
        "election_files.state_workbook_totals:total_state_workbook",
        AreaTotals,
        kind=kind,
        kwargs=kwargs,
        exceptions=intake_exceptions,
        error_types=(ElectionFileError,),
        limits=effective_limits,
    )


def total_wahlen_sh_csv_sandboxed(
    path: Path,
    *,
    companion: Path | None = None,
    area_key_prefix: str | None = None,
    publisher_url: str | None = None,
    max_member_bytes: int | None = None,
    state_prefix: str | None = None,
    intake_exceptions: Sequence[IntakeException] = (),
    limits: SandboxLimits | None = None,
) -> AreaTotals:
    """Sum one ``wahlen-sh.de`` coded CSV inside ``malenter.sandbox`` (companion first)."""
    preflight_file(path, kind="csv", exceptions=intake_exceptions)
    if companion is None:
        raise ElectionFileError(
            f"Coded CSV {path.name} requires a companion field-name workbook (--companion)"
        )
    effective_limits = limits if limits is not None else DEFAULT_LIMITS
    comp_kwargs: dict[str, Any] = {}
    if max_member_bytes is not None:
        comp_kwargs["max_member_bytes"] = max_member_bytes
    companion_map = run_reader_in_sandbox(
        companion,
        "election_files.wahlen_sh_companion:read_companion_xlsx",
        CompanionMap,
        kind="xlsx",
        kwargs=comp_kwargs,
        exceptions=intake_exceptions,
        error_types=(ElectionFileError,),
        limits=effective_limits,
    )
    csv_kwargs: dict[str, Any] = {
        "companion_map": to_json_data(companion_map),
        "area_key_prefix": area_key_prefix,
        "publisher_url": publisher_url,
        "state_prefix": state_prefix,
    }
    if max_member_bytes is not None:
        csv_kwargs["max_member_bytes"] = max_member_bytes
    return run_reader_in_sandbox(
        path,
        "election_files.wahlen_sh_totals:total_wahlen_sh_csv",
        AreaTotals,
        kind="csv",
        kwargs=csv_kwargs,
        exceptions=intake_exceptions,
        error_types=(ElectionFileError,),
        limits=effective_limits,
    )


def read_report_transcription_sandboxed(
    path: Path,
    *,
    key: str | None = None,
    publisher_url: str | None = None,
    expected_report_sha256: str | None = None,
    expected_report_filename: str | None = None,
    intake_exceptions: Sequence[IntakeException] = (),
    limits: SandboxLimits | None = None,
) -> Reading:
    """Read one printed-report transcription JSON inside ``malenter.sandbox``."""
    kwargs: dict[str, Any] = {
        "key": key,
        "publisher_url": publisher_url,
        "expected_report_sha256": expected_report_sha256,
        "expected_report_filename": expected_report_filename,
    }
    effective_limits = limits if limits is not None else DEFAULT_LIMITS
    return run_reader_in_sandbox(
        path,
        "election_files.report_transcription:read_report_transcription",
        Reading,
        kind="json",
        kwargs=kwargs,
        exceptions=intake_exceptions,
        error_types=(ElectionFileError,),
        limits=effective_limits,
    )


def total_report_transcription_sandboxed(
    path: Path,
    *,
    area_key_prefix: str | None = None,
    publisher_url: str | None = None,
    expected_report_sha256: str | None = None,
    expected_report_filename: str | None = None,
    intake_exceptions: Sequence[IntakeException] = (),
    limits: SandboxLimits | None = None,
) -> AreaTotals:
    """Extract higher-area reference totals from a transcription JSON inside ``malenter.sandbox``."""
    kwargs: dict[str, Any] = {
        "area_key_prefix": area_key_prefix,
        "publisher_url": publisher_url,
        "expected_report_sha256": expected_report_sha256,
        "expected_report_filename": expected_report_filename,
    }
    effective_limits = limits if limits is not None else DEFAULT_LIMITS
    return run_reader_in_sandbox(
        path,
        "election_files.report_transcription:total_report_transcription",
        AreaTotals,
        kind="json",
        kwargs=kwargs,
        exceptions=intake_exceptions,
        error_types=(ElectionFileError,),
        limits=effective_limits,
    )


__all__ = [
    "read_election_file_sandboxed",
    "read_federal_zip_sandboxed",
    "read_report_transcription_sandboxed",
    "total_federal_zip_sandboxed",
    "total_report_transcription_sandboxed",
    "total_state_workbook_sandboxed",
    "total_wahlen_sh_csv_sandboxed",
]
