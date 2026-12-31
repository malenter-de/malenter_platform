"""Sandboxed entry points for reading official election files via ``malenter.sandbox``.

Every election file passes :func:`malenter.intake.preflight_file` in the parent
and deep structural inspection inside ``bwrap`` before any reader in
``election_files`` opens it. Reader selection, accepted file kinds, companion
handling, options and area-totaling capabilities come strictly from
:mod:`election_files.registry`; no suffix or content rule lives here.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from election_files.area_totals import AreaTotals
from election_files.reading import ElectionFileError, Reading, ensure_format_in_error
from election_files.registry import FormatSpec, formats_for_file_kind, get_format
from malenter.intake import (
    IntakeException,
    IntakeKindMismatchError,
    IntakeResult,
    preflight_file,
)
from malenter.sandbox import DEFAULT_LIMITS, SandboxLimits, run_reader_in_sandbox

# Unkeyed whole-country polling-district archives hold ~95,000 units and
# serialize to up to ~524 MiB of typed JSON. Keyed reads and all other formats
# stay on DEFAULT_LIMITS.
_UNKEYED_LARGE_LIMITS = SandboxLimits(
    memory_bytes=6 * 1024 * 1024 * 1024,
    max_output_bytes=768 * 1024 * 1024,
)


def validate_source_file_kind(
    path: Path,
    *,
    format_name: str,
    allowed_kinds: Sequence[str],
    intake_exceptions: Sequence[IntakeException] = (),
) -> IntakeResult:
    """Verify ``path`` against ``allowed_kinds`` via ``malenter.intake`` without suffix rules."""
    try:
        return preflight_file(path, kind=allowed_kinds, exceptions=intake_exceptions)
    except IntakeKindMismatchError as exc:
        raise ElectionFileError(
            f"Declared format {format_name!r} does not fit {path.name!r}: {exc}"
        ) from exc


def _select_kwargs(
    allowed: frozenset[str],
    available: Mapping[str, Any],
) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for opt in sorted(allowed):
        if opt not in available:
            continue
        val = available[opt]
        # Preserve explicit None for options whose default is None, while omitting
        # max_member_bytes when None so the reader keeps its own byte-limit default.
        if opt == "max_member_bytes" and val is None:
            continue
        out[opt] = val
    return out


def _read_companion_for_spec(
    spec: FormatSpec,
    path: Path,
    companion: Path | None,
    *,
    max_member_bytes: int | None,
    intake_exceptions: Sequence[IntakeException],
    limits: SandboxLimits,
) -> dict[str, Any]:
    if not spec.needs_companion:
        if companion is not None:
            raise ElectionFileError(
                f"Format {spec.name!r} ({path.name}) does not accept a companion file"
            )
        return {}
    if companion is None:
        raise ElectionFileError(
            f"Format {spec.name!r} ({path.name}) requires a companion file (--companion)"
        )
    assert spec.companion_kind is not None
    assert spec.companion_reader is not None
    assert spec.companion_option is not None
    validate_source_file_kind(
        companion,
        format_name=spec.name,
        allowed_kinds=(spec.companion_kind,),
        intake_exceptions=intake_exceptions,
    )
    comp_kwargs = _select_kwargs(
        spec.companion_options,
        {"max_member_bytes": max_member_bytes},
    )
    try:
        companion_data = run_reader_in_sandbox(
            companion,
            spec.companion_reader,
            dict[str, Any],
            kind=spec.companion_kind,
            kwargs=comp_kwargs,
            exceptions=intake_exceptions,
            error_types=(ElectionFileError,),
            limits=limits,
            extra_ro_binds=spec.extra_ro_binds,
        )
    except ElectionFileError as exc:
        wrapped = ensure_format_in_error(exc, format_name=spec.name, filename=path.name)
        if wrapped is exc:
            raise
        raise wrapped from exc
    return {spec.companion_option: companion_data}


def _read_with_spec(
    path: Path,
    spec: FormatSpec,
    *,
    intake_kind: str,
    key: str | None,
    area_name: str | None,
    companion: Path | None,
    publisher_url: str | None,
    max_member_bytes: int | None,
    state_prefix: str | None,
    expected_report_sha256: str | None,
    expected_report_filename: str | None,
    intake_exceptions: Sequence[IntakeException],
    limits: SandboxLimits | None,
) -> Reading:
    effective_limits = (
        limits
        if limits is not None
        else (_UNKEYED_LARGE_LIMITS if spec.large_unkeyed and key is None else DEFAULT_LIMITS)
    )
    companion_payload = _read_companion_for_spec(
        spec,
        path,
        companion,
        max_member_bytes=max_member_bytes,
        intake_exceptions=intake_exceptions,
        limits=effective_limits,
    )
    available: dict[str, Any] = {
        "key": key,
        "area_name": area_name,
        "publisher_url": publisher_url,
        "max_member_bytes": max_member_bytes,
        "state_prefix": state_prefix,
        "expected_report_sha256": expected_report_sha256,
        "expected_report_filename": expected_report_filename,
        **companion_payload,
    }
    kwargs = _select_kwargs(spec.options, available)
    try:
        return run_reader_in_sandbox(
            path,
            spec.reader,
            Reading,
            kind=intake_kind,
            kwargs=kwargs,
            exceptions=intake_exceptions,
            error_types=(ElectionFileError,),
            limits=effective_limits,
            extra_ro_binds=spec.extra_ro_binds,
        )
    except ElectionFileError as exc:
        wrapped = ensure_format_in_error(exc, format_name=spec.name, filename=path.name)
        if wrapped is exc:
            raise
        raise wrapped from exc


def read_election_file_sandboxed(
    path: Path,
    *,
    source_format: str | None = None,
    key: str | None = None,
    area_name: str | None = None,
    companion: Path | None = None,
    publisher_url: str | None = None,
    max_member_bytes: int | None = None,
    state_prefix: str | None = None,
    expected_report_sha256: str | None = None,
    expected_report_filename: str | None = None,
    intake_exceptions: Sequence[IntakeException] = (),
    limits: SandboxLimits | None = None,
) -> Reading:
    """Read one election file inside ``bwrap`` using :mod:`election_files.registry`.

    When ``source_format`` is given, the registered reader for that exact format
    is invoked and any file-kind or content mismatch is refused naming both the
    declared format and the file. When ``source_format`` is omitted (for example
    in ad-hoc ``wahlen read`` CLI calls), ``malenter.intake.preflight_file``
    determines the file kind and the registry selects either the sole matching
    format or ``election_files.dispatch:read_election_file`` when multiple
    formats share that kind.
    """
    if source_format is not None:
        spec = get_format(source_format)
        intake_result = validate_source_file_kind(
            path,
            format_name=spec.name,
            allowed_kinds=spec.file_kinds,
            intake_exceptions=intake_exceptions,
        )
        return _read_with_spec(
            path,
            spec,
            intake_kind=intake_result.kind,
            key=key,
            area_name=area_name,
            companion=companion,
            publisher_url=publisher_url,
            max_member_bytes=max_member_bytes,
            state_prefix=state_prefix,
            expected_report_sha256=expected_report_sha256,
            expected_report_filename=expected_report_filename,
            intake_exceptions=intake_exceptions,
            limits=limits,
        )

    intake_result = preflight_file(path, kind=None, exceptions=intake_exceptions)
    candidates = formats_for_file_kind(intake_result.kind)
    if not candidates:
        raise ElectionFileError(
            f"No election file format is registered for file kind {intake_result.kind!r} "
            f"({path.name})"
        )
    if len(candidates) == 1:
        return _read_with_spec(
            path,
            candidates[0],
            intake_kind=intake_result.kind,
            key=key,
            area_name=area_name,
            companion=companion,
            publisher_url=publisher_url,
            max_member_bytes=max_member_bytes,
            state_prefix=state_prefix,
            expected_report_sha256=expected_report_sha256,
            expected_report_filename=expected_report_filename,
            intake_exceptions=intake_exceptions,
            limits=limits,
        )

    # Multiple formats share this file kind (e.g. spreadsheets or HTML): pre-read
    # companion if supplied for a companion-needing candidate, then let the
    # election_files dispatcher choose by content inside the sandbox.
    effective_limits = limits if limits is not None else DEFAULT_LIMITS
    union_options = frozenset().union(*(s.options for s in candidates))
    companion_payload: dict[str, Any] = {}
    if companion is not None:
        comp_specs = [s for s in candidates if s.needs_companion]
        if len(comp_specs) != 1:
            raise ElectionFileError(
                f"Cannot resolve --companion for {path.name!r} without an explicit format"
            )
        companion_payload = _read_companion_for_spec(
            comp_specs[0],
            path,
            companion,
            max_member_bytes=max_member_bytes,
            intake_exceptions=intake_exceptions,
            limits=effective_limits,
        )
    available: dict[str, Any] = {
        "key": key,
        "area_name": area_name,
        "publisher_url": publisher_url,
        "max_member_bytes": max_member_bytes,
        "state_prefix": state_prefix,
        **companion_payload,
    }
    kwargs = _select_kwargs(union_options, available)
    return run_reader_in_sandbox(
        path,
        "election_files.dispatch:read_election_file",
        Reading,
        kind=intake_result.kind,
        kwargs=kwargs,
        exceptions=intake_exceptions,
        error_types=(ElectionFileError,),
        limits=effective_limits,
    )


def total_election_file_sandboxed(
    path: Path,
    *,
    source_format: str,
    area_key_prefix: str | None = None,
    companion: Path | None = None,
    publisher_url: str | None = None,
    max_member_bytes: int | None = None,
    state_prefix: str | None = None,
    expected_report_sha256: str | None = None,
    expected_report_filename: str | None = None,
    intake_exceptions: Sequence[IntakeException] = (),
    limits: SandboxLimits | None = None,
) -> AreaTotals:
    """Sum an election file inside ``bwrap`` via the format's registered totals reader."""
    spec = get_format(source_format)
    if spec.totals_reader is None:
        raise ElectionFileError(
            f"Format {spec.name!r} ({path.name}) does not provide an area-totals reader"
        )
    intake_result = validate_source_file_kind(
        path,
        format_name=spec.name,
        allowed_kinds=spec.file_kinds,
        intake_exceptions=intake_exceptions,
    )
    effective_limits = limits if limits is not None else DEFAULT_LIMITS
    companion_payload = _read_companion_for_spec(
        spec,
        path,
        companion,
        max_member_bytes=max_member_bytes,
        intake_exceptions=intake_exceptions,
        limits=effective_limits,
    )
    available: dict[str, Any] = {
        "area_key_prefix": area_key_prefix,
        "publisher_url": publisher_url,
        "max_member_bytes": max_member_bytes,
        "state_prefix": state_prefix,
        "expected_report_sha256": expected_report_sha256,
        "expected_report_filename": expected_report_filename,
        **companion_payload,
    }
    kwargs = _select_kwargs(spec.totals_options, available)
    try:
        return run_reader_in_sandbox(
            path,
            spec.totals_reader,
            AreaTotals,
            kind=intake_result.kind,
            kwargs=kwargs,
            exceptions=intake_exceptions,
            error_types=(ElectionFileError,),
            limits=effective_limits,
            extra_ro_binds=spec.extra_ro_binds,
        )
    except ElectionFileError as exc:
        wrapped = ensure_format_in_error(exc, format_name=spec.name, filename=path.name)
        if wrapped is exc:
            raise
        raise wrapped from exc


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
    return read_election_file_sandboxed(
        path,
        source_format="federal_zip",
        key=key,
        publisher_url=publisher_url,
        max_member_bytes=max_member_bytes,
        intake_exceptions=intake_exceptions,
        limits=limits,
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
    """Sum one Bundeswahlleiterin ZIP archive inside ``malenter.sandbox``."""
    return total_election_file_sandboxed(
        path,
        source_format="federal_zip",
        area_key_prefix=area_key_prefix,
        publisher_url=publisher_url,
        max_member_bytes=max_member_bytes,
        intake_exceptions=intake_exceptions,
        limits=limits,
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
    return total_election_file_sandboxed(
        path,
        source_format="state_workbook",
        area_key_prefix=area_key_prefix,
        publisher_url=publisher_url,
        max_member_bytes=max_member_bytes,
        state_prefix=state_prefix,
        intake_exceptions=intake_exceptions,
        limits=limits,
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
    """Sum one ``wahlen-sh.de`` coded CSV inside ``malenter.sandbox``."""
    return total_election_file_sandboxed(
        path,
        source_format="wahlen_sh_csv",
        companion=companion,
        area_key_prefix=area_key_prefix,
        publisher_url=publisher_url,
        max_member_bytes=max_member_bytes,
        state_prefix=state_prefix,
        intake_exceptions=intake_exceptions,
        limits=limits,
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
    return read_election_file_sandboxed(
        path,
        source_format="report_transcription",
        key=key,
        publisher_url=publisher_url,
        expected_report_sha256=expected_report_sha256,
        expected_report_filename=expected_report_filename,
        intake_exceptions=intake_exceptions,
        limits=limits,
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
    return total_election_file_sandboxed(
        path,
        source_format="report_transcription",
        area_key_prefix=area_key_prefix,
        publisher_url=publisher_url,
        expected_report_sha256=expected_report_sha256,
        expected_report_filename=expected_report_filename,
        intake_exceptions=intake_exceptions,
        limits=limits,
    )


__all__ = [
    "read_election_file_sandboxed",
    "read_federal_zip_sandboxed",
    "read_report_transcription_sandboxed",
    "total_election_file_sandboxed",
    "total_federal_zip_sandboxed",
    "total_report_transcription_sandboxed",
    "total_state_workbook_sandboxed",
    "total_wahlen_sh_csv_sandboxed",
    "validate_source_file_kind",
]
