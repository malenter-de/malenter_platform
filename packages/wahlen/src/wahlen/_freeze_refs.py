"""Reference-area total extraction helper for :mod:`wahlen.freeze`."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from election_files import AreaTotals, ElectionFileError
from election_files.registry import get_format
from malenter.intake import IntakeException
from wahlen.instance import ElectionDecl, ElectionSourceDecl
from wahlen.load_source import default_reader_label
from wahlen.reader import total_election_file_sandboxed
from wahlen.references import (
    ReferenceRegistry,
    ReferenceTotalInput,
    area_totals_to_reference_input,
    load_reference_registry,
)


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
    """Extract reference-area totals for a primary election source inside the sandbox."""
    spec = get_format(source_decl.format)
    if source_decl.meta.role != "primary" or not spec.can_total_area:
        return [], None

    ref_reg = load_reference_registry() if reference_registry is None else reference_registry
    expected_area, _ = ref_reg.expected_for(decl.kind, ars)
    if expected_area is None or expected_area.level not in spec.totals_area_levels:
        return [], None

    target_path = transcription_path if spec.needs_transcription else file_path
    assert target_path is not None

    area_totals: AreaTotals | None = None
    reference_error: str | None = None
    kwargs: dict[str, Any] = {
        "source_format": spec.name,
        "companion": companion_path,
        "area_key_prefix": expected_area.prefix,
        "publisher_url": source_decl.meta.official_url,
        "state_prefix": source_decl.state_prefix,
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
                area=expected_area,
                election_kind=decl.kind,
                election_date=decl.election_date,
                round_no=decl.round,
                source_key=source_decl.meta.id,
                reader=default_reader_label(spec.totals_reader_tag),
                filename=Path(source_decl.file).name,
            )
        )
    return references, reference_error
