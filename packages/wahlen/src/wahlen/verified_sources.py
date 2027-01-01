"""Read and verify declared election archive files behind the safe-intake sandbox.

Single source-reading and hash-verification path shared by both the database
loader (:mod:`wahlen.load`) and file-based freezing (:mod:`wahlen.freeze`).
Verifies SHA-256 digests against ``sources.toml``, selects registered
``election_files`` readers, extracts larger-area reference totals, and merges
primary and ``role='reference'`` totals.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Any

from election_files import AreaTotals, ElectionFileError
from election_files.reading import UnknownColumnError
from election_files.registry import get_format
from malenter.instance import ars_on_date
from malenter.intake import IntakeError, IntakeException
from malenter.load import sha256_file
from malenter.sandbox import SandboxError
from wahlen.instance import ElectionDecl, ElectionsInstanceConfig, ElectionSourceDecl
from wahlen.load_source import default_reader_label
from wahlen.model import (
    ElectionInput,
    raise_if_key_not_found,
    reading_to_election_input,
)
from wahlen.parties import PartyRegistry
from wahlen.reader import (
    read_election_file_sandboxed,
    total_election_file_sandboxed,
    validate_source_file_kind,
)
from wahlen.references import (
    ReferenceRegistry,
    ReferenceTotalInput,
    area_totals_to_reference_input,
    load_reference_registry,
)

MAX_CONCURRENT_READS = 4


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


def _resolve_archive_root(
    archives: Path | Mapping[str, Path],
    archive_name: str | None,
    *,
    source_id: str,
) -> Path:
    if isinstance(archives, Mapping):
        if archive_name is not None:
            if archive_name not in archives:
                avail = ", ".join(sorted(archives)) or "(none)"
                raise FileNotFoundError(
                    f"Source {source_id!r} requires archive root {archive_name!r}, "
                    f"which was not provided (available: {avail})"
                )
            return archives[archive_name]
        if "default" in archives:
            return archives["default"]
        raise ValueError(
            f"Source {source_id!r} declares no archive name, but named archives were provided"
        )
    if archive_name is not None:
        raise ValueError(
            f"Source {source_id!r} requires named archive {archive_name!r}; "
            f"pass --archive {archive_name}=<folder>"
        )
    return archives


def _verify_file_sha256(file_path: Path, expected_sha256: str) -> str:
    if not file_path.is_file():
        raise FileNotFoundError(f"Declared election archive not found: {file_path}")
    actual_sha = sha256_file(file_path)
    if actual_sha != expected_sha256:
        raise SourceHashMismatchError(
            file_path,
            expected=expected_sha256,
            actual=actual_sha,
        )
    return actual_sha


def read_verified_election_source(
    decl: ElectionDecl,
    source_decl: ElectionSourceDecl,
    *,
    file_path: Path,
    companion_path: Path | None,
    transcription_path: Path | None = None,
    ars: str,
    area_name: str | None = None,
    intake_exceptions: Sequence[IntakeException] = (),
    verify_sha256: bool = True,
    party_registry: PartyRegistry | None = None,
    reference_registry: ReferenceRegistry | None = None,
) -> tuple[ElectionInput, str, int]:
    """Verify hashes, read ``file_path`` inside the sandbox and return ``(input, sha256, bytes)``.

    Shared single path used by both :func:`wahlen.freeze.freeze_instance` and
    the database loader so file verification, registry-driven reader selection,
    sandboxed reading and ``Reading`` -> ``ElectionInput`` conversion exist in
    one place only.
    """
    _ = party_registry
    if not file_path.is_file():
        raise FileNotFoundError(f"Declared election archive not found: {file_path}")
    sid = source_decl.meta.id
    try:
        actual_sha = (
            _verify_file_sha256(file_path, source_decl.meta.sha256)
            if verify_sha256
            else sha256_file(file_path)
        )
    except SourceHashMismatchError as exc:
        wrapped_hash = wrap_declared_source_error(
            exc,
            source_id=sid,
            format_name=source_decl.format,
            filename=file_path.name,
        )
        raise wrapped_hash from exc
    file_bytes = file_path.stat().st_size

    spec = get_format(source_decl.format)

    if spec.needs_companion and companion_path is None:
        raise ValueError(
            f"Source {sid!r} declares format={spec.name!r} for {file_path.name!r} "
            "but no companion file was provided"
        )
    if not spec.needs_companion and companion_path is not None:
        raise ValueError(
            f"Source {sid!r} declares format={spec.name!r} for {file_path.name!r} "
            "which does not accept a companion file"
        )
    if companion_path is not None:
        if not companion_path.is_file():
            raise FileNotFoundError(f"Declared election companion not found: {companion_path}")
        if verify_sha256 and source_decl.companion_sha256 is not None:
            try:
                _verify_file_sha256(companion_path, source_decl.companion_sha256)
            except SourceHashMismatchError as exc:
                wrapped_comp = wrap_declared_source_error(
                    exc,
                    source_id=sid,
                    format_name=spec.name,
                    filename=file_path.name,
                )
                raise wrapped_comp from exc

    if spec.needs_transcription and transcription_path is None:
        raise ValueError(
            f"Source {sid!r} declares format={spec.name!r} for {file_path.name!r} "
            "but no transcription file was provided"
        )
    if not spec.needs_transcription and transcription_path is not None:
        raise ValueError(
            f"Source {sid!r} declares format={spec.name!r} for {file_path.name!r} "
            "which does not accept a transcription file"
        )
    if transcription_path is not None and not transcription_path.is_file():
        raise FileNotFoundError(f"Declared report transcription not found: {transcription_path}")

    eff_area_name = (
        source_decl.area_name or area_name
        if spec.accepts_default_area_name
        else source_decl.area_name
    )
    target_path = transcription_path if spec.needs_transcription else file_path
    assert target_path is not None
    ref_reg = load_reference_registry() if reference_registry is None else reference_registry

    if source_decl.meta.role == "reference":
        try:
            ref_input = read_reference_source_input(
                decl,
                source_decl,
                file_path=file_path,
                companion_path=companion_path,
                transcription_path=transcription_path,
                actual_sha=actual_sha,
                ars=ars,
                intake_exceptions=intake_exceptions,
                reference_registry=ref_reg,
                total_reader=total_election_file_sandboxed,
            )
        except (ElectionFileError, IntakeError, SandboxError) as exc:
            wrapped = wrap_declared_source_error(
                exc,
                source_id=sid,
                format_name=spec.name,
                filename=file_path.name,
            )
            if wrapped is exc:
                raise
            raise wrapped from exc
        return ref_input, actual_sha, file_bytes

    try:
        if spec.source_file_kinds is not None:
            validate_source_file_kind(
                file_path,
                format_name=spec.name,
                allowed_kinds=spec.source_file_kinds,
                intake_exceptions=intake_exceptions,
            )
        reading = read_election_file_sandboxed(
            target_path,
            source_format=spec.name,
            key=ars,
            area_name=eff_area_name,
            companion=companion_path,
            publisher_url=source_decl.meta.official_url,
            state_prefix=source_decl.state_prefix,
            member=source_decl.member,
            area_key=source_decl.area_key,
            encoding=source_decl.encoding,
            expected_report_sha256=actual_sha,
            expected_report_filename=file_path.name,
            intake_exceptions=intake_exceptions,
        )
    except (ElectionFileError, IntakeError, SandboxError) as exc:
        wrapped = wrap_declared_source_error(
            exc,
            source_id=sid,
            format_name=spec.name,
            filename=file_path.name,
        )
        if wrapped is exc:
            raise
        raise wrapped from exc

    raise_if_key_not_found(
        reading.notes,
        election=decl.slug,
        election_date=decl.election_date,
        key=ars,
        filename=source_filename_label(source_decl),
        source_id=sid,
        format_name=spec.name,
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
        reference_registry=ref_reg,
        total_reader=total_election_file_sandboxed,
    )

    election_input = reading_to_election_input(
        reading,
        slug=decl.slug,
        kind=decl.kind,
        election_date=decl.election_date,
        round_no=decl.round,
        title=decl.title,
        sources=(source_decl.meta,),
        votes_per_voter=decl.votes_per_voter,
        reader_notes=(decl.note,) if decl.note is not None else (),
    )
    if references or reference_error is not None:
        election_input = replace(
            election_input,
            references=tuple(references),
            reference_error=reference_error,
        )
    return election_input, actual_sha, file_bytes


def _read_verified_source(
    decl: ElectionDecl,
    source_decl: ElectionSourceDecl,
    *,
    archive_dir: Path | Mapping[str, Path],
    ars: str,
    area_name: str | None = None,
    instance_root: Path | None = None,
    intake_exceptions: Sequence[IntakeException] = (),
    party_registry: PartyRegistry | None = None,
) -> ElectionInput:
    root = _resolve_archive_root(archive_dir, source_decl.archive, source_id=source_decl.meta.id)
    file_path = root / source_decl.file
    companion_path = root / source_decl.companion if source_decl.companion is not None else None
    transcription_path = (
        instance_root / "elections" / source_decl.transcription
        if source_decl.transcription is not None and instance_root is not None
        else None
    )
    election_input, _, _ = read_verified_election_source(
        decl,
        source_decl,
        file_path=file_path,
        companion_path=companion_path,
        transcription_path=transcription_path,
        ars=ars,
        area_name=area_name,
        intake_exceptions=intake_exceptions,
        verify_sha256=True,
        party_registry=party_registry,
    )
    return election_input


def load_election_inputs_from_archive(
    cfg: ElectionsInstanceConfig,
    archive_dir: Path | Mapping[str, Path],
) -> tuple[ElectionInput, ...]:
    """Verify SHA-256 and read every declared election from ``archive_dir`` behind the sandbox."""
    tasks: list[tuple[ElectionDecl, ElectionSourceDecl]] = [
        (decl, source_decl) for decl in cfg.elections for source_decl in decl.sources
    ]

    def _run_one(item: tuple[ElectionDecl, ElectionSourceDecl]) -> ElectionInput:
        decl, source_decl = item
        return _read_verified_source(
            decl,
            source_decl,
            archive_dir=archive_dir,
            ars=ars_on_date(cfg.area, decl.election_date),
            area_name=cfg.area.name,
            instance_root=cfg.root,
            intake_exceptions=cfg.intake_exceptions,
            party_registry=cfg.parties,
        )

    if len(tasks) <= 1:
        read_results = [_run_one(item) for item in tasks]
    else:
        workers = min(MAX_CONCURRENT_READS, len(tasks))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            read_results = list(pool.map(_run_one, tasks))

    by_source_id = {
        source_decl.meta.id: result
        for (_decl, source_decl), result in zip(tasks, read_results, strict=True)
    }

    inputs: list[ElectionInput] = []
    for decl in cfg.elections:
        primary_decl = next(s for s in decl.sources if s.meta.role == "primary")
        second_decls = [s for s in decl.sources if s.meta.role == "second_source"]
        ref_decls = [s for s in decl.sources if s.meta.role == "reference"]

        primary_in = by_source_id[primary_decl.meta.id]
        second_inputs = [by_source_id[second_decl.meta.id] for second_decl in second_decls]
        ref_inputs = [by_source_id[ref_decl.meta.id] for ref_decl in ref_decls]
        all_sources = [
            primary_decl.meta,
            *(second_decl.meta for second_decl in second_decls),
            *(ref_decl.meta for ref_decl in ref_decls),
        ]
        combined_refs, official_checks, combined_ref_error = merge_election_references(
            primary_in.references,
            primary_in.reference_error,
            [(ri.references, ri.reference_error) for ri in ref_inputs],
        )

        inputs.append(
            ElectionInput(
                slug=primary_in.slug,
                kind=primary_in.kind,
                election_date=primary_in.election_date,
                round=primary_in.round,
                title=primary_in.title,
                result_status=primary_in.result_status,
                contests=primary_in.contests,
                units=primary_in.units,
                printed_totals=primary_in.printed_totals,
                notes=primary_in.notes,
                sources=tuple(all_sources),
                second_sources=tuple(second_inputs),
                reader_notes=primary_in.reader_notes,
                references=combined_refs,
                official_reference_checks=official_checks,
                reference_error=combined_ref_error,
            )
        )
    return tuple(inputs)


__all__ = [
    "MAX_CONCURRENT_READS",
    "DeclaredSourceError",
    "SourceHashMismatchError",
    "load_election_inputs_from_archive",
    "merge_election_references",
    "read_reference_source_input",
    "read_reference_totals_for_source",
    "read_verified_election_source",
    "source_filename_label",
    "wrap_declared_source_error",
]
