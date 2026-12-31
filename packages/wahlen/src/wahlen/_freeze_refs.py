"""Reference-area total extraction and merge helpers for :mod:`wahlen.freeze`."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from election_files import AreaTotals, ElectionFileError
from election_files.reading import UnknownColumnError
from election_files.registry import get_format
from malenter.intake import IntakeError, IntakeException
from malenter.sandbox import SandboxError
from wahlen.instance import ElectionDecl, ElectionSourceDecl
from wahlen.load_source import default_reader_label
from wahlen.model import ElectionInput
from wahlen.reader import total_election_file_sandboxed, validate_source_file_kind
from wahlen.references import (
    ReferenceRegistry,
    ReferenceTotalInput,
    area_totals_to_reference_input,
    load_reference_registry,
)


class SourceHashMismatchError(ValueError):
    """Raised when an archive file's SHA-256 does not match ``sources.toml``."""

    def __init__(self, path: Path, *, expected: str, actual: str) -> None:
        self.path = path
        self.expected = expected
        self.actual = actual
        super().__init__(f"{path}: SHA-256 mismatch (expected {expected}, got {actual})")


type DeclaredSourceError = ElectionFileError | IntakeError | SandboxError | SourceHashMismatchError


def wrap_declared_source_error(
    exc: DeclaredSourceError,
    *,
    source_id: str,
    format_name: str,
    filename: str,
) -> DeclaredSourceError:
    """Ensure a declared-source refusal names source id, format and file while keeping its type."""
    msg = str(exc)
    missing: list[str] = []
    if f"Source {source_id!r}" not in msg:
        missing.append(f"Source {source_id!r}")
    if f"{format_name!r}" not in msg:
        missing.append(f"format {format_name!r}")
    if filename not in msg:
        missing.append(f"file {filename!r}")
    if not missing:
        return exc
    new_msg = f"{', '.join(missing)}: {msg}"
    if isinstance(exc, UnknownColumnError):
        wrapped_unk = UnknownColumnError(exc.heading, member=exc.member)
        wrapped_unk.args = (new_msg,)
        return wrapped_unk
    if isinstance(exc, SourceHashMismatchError):
        wrapped_hash = SourceHashMismatchError(exc.path, expected=exc.expected, actual=exc.actual)
        wrapped_hash.args = (new_msg,)
        return wrapped_hash
    cls: Any = type(exc)
    try:
        wrapped: DeclaredSourceError = cls(new_msg)
        return wrapped
    except TypeError:
        exc.args = (new_msg,)
        return exc


def source_filename_label(source_decl: ElectionSourceDecl) -> str:
    """Return a stable human-readable file label including any declared ZIP member."""
    base = Path(source_decl.file).name
    return f"{base}:{source_decl.member}" if source_decl.member is not None else base


def merge_election_references(
    primary_refs: Sequence[ReferenceTotalInput],
    primary_error: str | None,
    reference_sources: Sequence[tuple[Sequence[ReferenceTotalInput], str | None]],
) -> tuple[tuple[ReferenceTotalInput, ...], tuple[ReferenceTotalInput, ...], str | None]:
    """Merge reference totals from a primary source and zero or more ``role='reference'`` sources.

    When the primary source already supplies a reference area (for example a
    summed polling-district archive), a ``role='reference'`` source for the same
    area is attached as an official cross-check target rather than replacing it.
    When the primary source supplies no reference for that area, the
    ``role='reference'`` source provides the election's reference totals directly.
    """
    combined_refs: list[ReferenceTotalInput] = list(primary_refs)
    present_area_keys = {ref.area.key for ref in combined_refs}
    official_checks: list[ReferenceTotalInput] = []
    errors: list[str] = []
    if primary_error is not None:
        errors.append(primary_error)
    for src_refs, src_err in reference_sources:
        if src_err is not None:
            errors.append(src_err)
        for ref in src_refs:
            official_ref = replace(ref, is_official_total=True)
            if official_ref.area.key not in present_area_keys:
                combined_refs.append(official_ref)
                present_area_keys.add(official_ref.area.key)
            else:
                official_checks.append(official_ref)
    combined_error = "; ".join(errors) if errors else None
    return tuple(combined_refs), tuple(official_checks), combined_error


def read_reference_totals_for_source(
    decl: ElectionDecl,
    source_decl: ElectionSourceDecl,
    *,
    file_path: Path,
    companion_path: Path | None,
    transcription_path: Path | None,
    actual_sha: str,
    ars: str,
    intake_exceptions: Sequence[IntakeException],
    reference_registry: ReferenceRegistry | None,
    total_reader: Callable[..., AreaTotals] = total_election_file_sandboxed,
) -> tuple[list[ReferenceTotalInput], str | None]:
    """Extract reference-area totals for a primary or reference election source inside the sandbox."""
    spec = get_format(source_decl.format)
    role = source_decl.meta.role
    if role not in ("primary", "reference") or not spec.can_total_area:
        return [], None

    ref_reg = load_reference_registry() if reference_registry is None else reference_registry
    expected_area, _ = ref_reg.expected_for(decl.kind, ars)
    if expected_area is None or expected_area.level not in spec.totals_area_levels:
        if role == "reference":
            raise ElectionFileError(
                f"Reference source {source_decl.meta.id!r} (format {spec.name!r}) does not "
                f"supply a matching reference area for election kind {decl.kind!r}"
            )
        return [], None

    resolved_area = ref_reg.area_for(expected_area, decl.kind, decl.election_date)
    target_path = transcription_path if spec.needs_transcription else file_path
    assert target_path is not None

    area_totals: AreaTotals | None = None
    reference_error: str | None = None
    kwargs: dict[str, Any] = {
        "source_format": spec.name,
        "companion": companion_path,
        "area_key_prefix": resolved_area.prefix,
        "publisher_url": source_decl.meta.official_url,
        "state_prefix": source_decl.state_prefix,
        "member": source_decl.member,
        "area_key": source_decl.area_key,
        "encoding": source_decl.encoding,
        "expected_report_sha256": actual_sha,
        "expected_report_filename": file_path.name,
        "intake_exceptions": intake_exceptions,
    }
    try:
        area_totals = total_reader(target_path, **kwargs)
    except ElectionFileError as exc:
        reference_error = str(exc)

    references: list[ReferenceTotalInput] = []
    if area_totals is not None and area_totals.totals:
        references.append(
            area_totals_to_reference_input(
                area_totals,
                area=resolved_area,
                election_kind=decl.kind,
                election_date=decl.election_date,
                round_no=decl.round,
                source_key=source_decl.meta.id,
                reader=default_reader_label(spec.totals_reader_tag),
                filename=source_filename_label(source_decl),
                is_official_total=(role == "reference"),
            )
        )
    elif role == "reference" and reference_error is None:
        reference_error = (
            f"Reference source {source_decl.meta.id!r} ({source_filename_label(source_decl)}) "
            "produced no area totals"
        )
    return references, reference_error


def read_reference_source_input(
    decl: ElectionDecl,
    source_decl: ElectionSourceDecl,
    *,
    file_path: Path,
    companion_path: Path | None,
    transcription_path: Path | None,
    actual_sha: str,
    ars: str,
    intake_exceptions: Sequence[IntakeException],
    reference_registry: ReferenceRegistry,
    total_reader: Callable[..., AreaTotals] = total_election_file_sandboxed,
) -> ElectionInput:
    """Validate and read a ``role='reference'`` source into a lightweight :class:`ElectionInput`."""
    spec = get_format(source_decl.format)
    if spec.source_file_kinds is not None:
        validate_source_file_kind(
            file_path,
            format_name=spec.name,
            allowed_kinds=spec.source_file_kinds,
            intake_exceptions=intake_exceptions,
        )
    references, reference_error = read_reference_totals_for_source(
        decl,
        source_decl,
        file_path=file_path,
        companion_path=companion_path,
        transcription_path=transcription_path,
        actual_sha=actual_sha,
        ars=ars,
        intake_exceptions=intake_exceptions,
        reference_registry=reference_registry,
        total_reader=total_reader,
    )
    ref_status = references[0].result_status if references else "unstated"
    return ElectionInput(
        slug=decl.slug,
        kind=decl.kind,
        election_date=decl.election_date,
        round=decl.round,
        title=decl.title,
        result_status=ref_status,
        contests=(),
        units=(),
        printed_totals=(),
        notes=(),
        sources=(source_decl.meta,),
        reader_notes=(decl.note,) if decl.note is not None else (),
        references=tuple(references),
        reference_error=reference_error,
    )
