"""Reference-area total extraction helper for :mod:`wahlen.freeze`."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from election_files import ElectionFileError
from malenter.intake import IntakeException
from wahlen.instance import ElectionDecl, ElectionSourceDecl
from wahlen.load_source import default_reader_label
from wahlen.references import (
    ReferenceRegistry,
    ReferenceTotalInput,
    area_totals_to_reference_input,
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
) -> tuple[list[ReferenceTotalInput], str | None]:
    """Extract reference-area totals for a primary election source inside the sandbox."""
    if source_decl.meta.role != "primary" or source_decl.format not in (
        "federal_zip",
        "state_workbook",
        "wahlen_sh_csv",
        "report_transcription",
    ):
        return [], None

    import wahlen.freeze as _freeze

    ref_reg = (
        _freeze.load_reference_registry() if reference_registry is None else reference_registry
    )
    expected_area, _ = ref_reg.expected_for(decl.kind, ars)
    area_totals = None
    reader_tag: str | None = None
    reference_error: str | None = None

    if (
        source_decl.format == "federal_zip"
        and expected_area is not None
        and expected_area.level == "country"
    ):
        reader_tag = "federal_zip_totals"
        try:
            area_totals = _freeze.total_federal_zip_sandboxed(
                file_path,
                area_key_prefix=expected_area.prefix,
                publisher_url=source_decl.meta.official_url,
                intake_exceptions=intake_exceptions,
            )
        except ElectionFileError as exc:
            reference_error = str(exc)
    elif (
        source_decl.format == "state_workbook"
        and expected_area is not None
        and expected_area.level == "state"
    ):
        reader_tag = "state_workbook_totals"
        try:
            area_totals = _freeze.total_state_workbook_sandboxed(
                file_path,
                area_key_prefix=expected_area.prefix,
                publisher_url=source_decl.meta.official_url,
                state_prefix=source_decl.state_prefix,
                intake_exceptions=intake_exceptions,
            )
        except ElectionFileError as exc:
            reference_error = str(exc)
    elif (
        source_decl.format == "wahlen_sh_csv"
        and expected_area is not None
        and expected_area.level == "state"
    ):
        reader_tag = "wahlen_sh_csv_totals"
        try:
            area_totals = _freeze.total_wahlen_sh_csv_sandboxed(
                file_path,
                companion=companion_path,
                area_key_prefix=expected_area.prefix,
                publisher_url=source_decl.meta.official_url,
                state_prefix=source_decl.state_prefix,
                intake_exceptions=intake_exceptions,
            )
        except ElectionFileError as exc:
            reference_error = str(exc)
    elif (
        source_decl.format == "report_transcription"
        and expected_area is not None
        and expected_area.level == "state"
    ):
        assert transcription_path is not None
        reader_tag = "report_transcription_totals"
        try:
            area_totals = _freeze.total_report_transcription_sandboxed(
                transcription_path,
                area_key_prefix=expected_area.prefix,
                publisher_url=source_decl.meta.official_url,
                expected_report_sha256=actual_sha,
                expected_report_filename=file_path.name,
                intake_exceptions=intake_exceptions,
            )
        except ElectionFileError as exc:
            reference_error = str(exc)

    references: list[ReferenceTotalInput] = []
    if area_totals is not None and area_totals.totals and expected_area is not None:
        assert reader_tag is not None
        references.append(
            area_totals_to_reference_input(
                area_totals,
                area=expected_area,
                election_kind=decl.kind,
                election_date=decl.election_date,
                round_no=decl.round,
                source_key=source_decl.meta.id,
                reader=default_reader_label(reader_tag),
                filename=Path(source_decl.file).name,
            )
        )
    return references, reference_error
