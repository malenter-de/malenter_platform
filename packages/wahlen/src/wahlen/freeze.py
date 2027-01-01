"""Freeze all ``wahlen`` read-API views to validated, deterministic JSON files.

Reads official files strictly through ``election_files`` after verifying every
file's SHA-256 against the instance's ``sources.toml``, checks every rule,
validates every answer against ``spec/api/wahlen.openapi.yaml``, and writes
deterministic UTF-8 JSON via :mod:`malenter.freeze`. Also freezes
``coming.json``, ``council.json`` and ``direct-votes.json`` when
``coming.toml`` / ``council.toml`` / ``votes.toml`` are present in the
instance.
"""

from __future__ import annotations

import sys
from collections.abc import Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Any

from election_files.reading import ElectionFileError
from election_files.registry import get_format
from malenter.freeze import (
    ContractValidationError,
    ContractValidator,
    format_iso_utc,
    load_contract_validator,
    resolve_default_spec,
    write_frozen_answers,
)
from malenter.instance import ars_on_date
from malenter.intake import IntakeError, IntakeException
from malenter.load import sha256_file
from malenter.sandbox import SandboxError
from wahlen._freeze_refs import (
    SourceHashMismatchError as SourceHashMismatchError,
)
from wahlen._freeze_refs import (
    merge_election_references,
    read_reference_source_input,
    read_reference_totals_for_source,
    source_filename_label,
)
from wahlen._freeze_refs import (
    wrap_declared_source_error as _wrap_declared_source_error,
)
from wahlen.answers import (
    _ELECTION_KIND_ORDER,
    PreparedWahlenData,
    get_coming_elections,
    get_council,
    get_direct_votes,
    get_election,
    get_elections,
    get_history,
    get_place,
    get_turnout_history,
    list_election_areas,
    list_places,
    prepare_wahlen_data,
)
from wahlen.answers_records import (
    format_omitted_coming_notice,
    release_date_from_meta,
    split_coming_elections,
)
from wahlen.instance import (
    ElectionDecl,
    ElectionsInstanceConfig,
    ElectionSourceDecl,
    load_elections_instance,
)
from wahlen.model import (
    ElectionInput,
    ReleaseMeta,
    raise_if_key_not_found,
    reading_to_election_input,
)
from wahlen.parties import PartyRegistry
from wahlen.reader import (
    read_election_file_sandboxed,
    total_election_file_sandboxed,
    validate_source_file_kind,
)
from wahlen.references import ReferenceRegistry
from wahlen.references import load_reference_registry as load_reference_registry
from wahlen.votes import DirectVotesConfig

DEFAULT_SPEC_PATH = Path("spec/api/wahlen.openapi.yaml")
PRUNE_SUBDIR = Path("v1/elections")
MAX_CONCURRENT_READS = 4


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

    Shared single path used by both :func:`freeze_instance` and the database
    loader so file verification, registry-driven reader selection, sandboxed
    reading and ``Reading`` -> ``ElectionInput`` conversion exist in one place
    only.
    """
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
        wrapped_hash = _wrap_declared_source_error(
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
                wrapped_comp = _wrap_declared_source_error(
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
            wrapped = _wrap_declared_source_error(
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
        wrapped = _wrap_declared_source_error(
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


def default_release_meta(
    cfg: ElectionsInstanceConfig,
    *,
    release_label: str | None = None,
    released_at: str | None = None,
) -> ReleaseMeta:
    """Build deterministic ``ReleaseMeta`` derived from source retrieval dates."""
    latest_date = max(src.meta.retrieved_on for decl in cfg.elections for src in decl.sources)
    label = release_label if release_label is not None else f"{latest_date.isoformat()}.1"
    timestamp = (
        format_iso_utc(released_at)
        if released_at is not None
        else f"{latest_date.isoformat()}T00:00:00Z"
    )
    return ReleaseMeta(label=label, released_at=timestamp, licence=cfg.licence)


def build_frozen_answers(
    data: PreparedWahlenData,
    *,
    votes: DirectVotesConfig | None = None,
) -> list[tuple[str, str, dict[str, Any]]]:
    """Build every frozen answer tuple ``(operation_id, address, payload)``."""
    ars = data.area.ars
    place_list = list_places(data, ars)
    answers: list[tuple[str, str, dict[str, Any]]] = [
        ("listElectionAreas", "/v1/elections", list_election_areas(data)),
        ("getElections", f"/v1/elections/{ars}", get_elections(data, ars)),
        ("getTurnoutHistory", f"/v1/elections/{ars}/turnout", get_turnout_history(data, ars)),
        ("listPlaces", f"/v1/elections/{ars}/places", place_list),
    ]

    for pe in data.elections:
        slug = pe.election.slug
        answers.append(
            (
                "getElection",
                f"/v1/elections/{ars}/elections/{slug}",
                get_election(data, ars, slug),
            )
        )

    kinds_present = sorted({pe.election.kind for pe in data.elections})
    for kind in kinds_present:
        answers.append(
            (
                "getHistory",
                f"/v1/elections/{ars}/history/{kind}",
                get_history(data, ars, kind),
            )
        )

    for place_entry in place_list["places"]:
        p_slug = str(place_entry["slug"])
        answers.append(
            (
                "getPlace",
                f"/v1/elections/{ars}/places/{p_slug}",
                get_place(data, ars, p_slug),
            )
        )

    if data.coming is not None:
        answers.append(
            (
                "getComingElections",
                f"/v1/elections/{ars}/coming",
                get_coming_elections(data, ars),
            )
        )

    if data.council is not None:
        answers.append(
            (
                "getCouncil",
                f"/v1/elections/{ars}/council",
                get_council(data, ars),
            )
        )

    if votes is not None:
        answers.append(
            (
                "getDirectVotes",
                f"/v1/elections/{ars}/direct-votes",
                get_direct_votes(data, ars, votes),
            )
        )

    return answers


def freeze_prepared_data(
    data: PreparedWahlenData,
    out_dir: Path,
    *,
    spec_path: Path | None = None,
    votes: DirectVotesConfig | None = None,
) -> list[Path]:
    """Validate and write all frozen JSON answers for ``data`` into ``out_dir``."""
    effective_spec = resolve_default_spec(spec_path, DEFAULT_SPEC_PATH)
    validator = load_contract_validator(effective_spec)
    answers = build_frozen_answers(data, votes=votes)
    written = write_frozen_answers(
        answers,
        out_dir,
        validator=validator,
        prune_subdir=PRUNE_SUBDIR,
    )
    if data.coming is not None:
        as_of = release_date_from_meta(data.release)
        _, omitted = split_coming_elections(data.coming, as_of, kind_order=_ELECTION_KIND_ORDER)
        if omitted:
            print(format_omitted_coming_notice(omitted, as_of), file=sys.stderr)
    return written


def freeze_instance(
    instance_dir: Path,
    archive_dir: Path | Mapping[str, Path],
    out_dir: Path,
    *,
    spec_path: Path | None = None,
    release_label: str | None = None,
    released_at: str | None = None,
    catalogue_dir: Path | None = None,
) -> list[Path]:
    """Read, check, validate and freeze all election answers for an instance."""
    cfg = load_elections_instance(instance_dir, catalogue_dir=catalogue_dir)
    inputs = load_election_inputs_from_archive(cfg, archive_dir)
    release = default_release_meta(
        cfg,
        release_label=release_label,
        released_at=released_at,
    )
    data = prepare_wahlen_data(
        release=release,
        area=cfg.area,
        elections=inputs,
        places_config=cfg.places,
        party_registry=cfg.parties,
        gaps=cfg.gaps,
        accepted_checks=cfg.accepted_checks,
        coming=cfg.coming,
        council=cfg.council,
        contest_continuations=cfg.contest_continuations,
    )
    return freeze_prepared_data(data, out_dir, spec_path=spec_path, votes=cfg.votes)


__all__ = [
    "DEFAULT_SPEC_PATH",
    "ContractValidationError",
    "ContractValidator",
    "SourceHashMismatchError",
    "build_frozen_answers",
    "default_release_meta",
    "freeze_instance",
    "freeze_prepared_data",
    "load_election_inputs_from_archive",
    "read_verified_election_source",
]
