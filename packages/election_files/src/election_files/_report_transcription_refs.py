"""Higher-area reference-table extractor for printed-report transcriptions.

Splits :func:`total_report_transcription` from the municipality reader so both
modules stay compact and share one strict validation core in
:mod:`election_files._report_transcription_checks`. Knows no municipality,
state, year, or party.
"""

from __future__ import annotations

from pathlib import Path
from typing import cast

from election_files._report_transcription_checks import (
    check_pdf_page_bound,
    format_source_ref,
    load_json_payload,
    opt_nonneg_int,
    opt_str,
    parse_election_meta,
    parse_headings,
    parse_int_list,
    parse_missing_reasons,
    parse_percents_reason,
    parse_prints_percents,
    parse_prints_turnout_percent,
    parse_report_meta,
    parse_str_list,
    parse_turnout_percent_reason,
    req_mapping,
    req_str,
    validate_vote_counts,
)
from election_files._totals_acc import row_matches_prefix, validate_prefix
from election_files.area_totals import (
    AreaTotals,
    BasisOptionTotal,
    BasisTotals,
    ContestTotals,
)
from election_files.local_common import DEFAULT_LOCAL_LIMITS, LocalReaderLimits
from election_files.reading import (
    CONTEST_KINDS,
    Contest,
    ContestKind,
    DocumentMeta,
    ElectionFileError,
    Option,
    ReadingNote,
    format_reader,
)
from election_files.state_keys import normalize_portal_area_key

_REFERENCE_POSTAL_MODES = frozenset({"included", "excluded", "unknown"})


@format_reader("report_transcription")
def total_report_transcription(
    path: Path,
    *,
    area_key_prefix: str | None = None,
    publisher_url: str | None = None,
    expected_report_sha256: str | None = None,
    expected_report_filename: str | None = None,
    limits: LocalReaderLimits | None = None,
) -> AreaTotals:
    """Extract strictly verified higher-area reference totals from a transcription JSON."""
    eff_limits = DEFAULT_LOCAL_LIMITS if limits is None else limits
    prefix = validate_prefix(area_key_prefix)
    data = load_json_payload(path, limits=eff_limits)
    report = parse_report_meta(
        data,
        filename=path.name,
        expected_report_sha256=expected_report_sha256,
        expected_report_filename=expected_report_filename,
    )
    election_meta, result_status = parse_election_meta(data, filename=path.name)

    raw_refs = data.get("reference_tables", [])
    if not isinstance(raw_refs, list):
        raise ElectionFileError(f"{path.name}: reference_tables must be a list")

    contests_out: list[Contest] = []
    totals_out: list[ContestTotals] = []
    notes: list[ReadingNote] = []

    for idx, r_raw in enumerate(raw_refs):
        r_ctx = f"{path.name}:reference_tables[{idx}]"
        r_obj = req_mapping(r_raw, ctx=r_ctx)
        raw_area_key = req_str(r_obj, "area_key", ctx=r_ctx)
        area_key, ags, _assoc, _ward = normalize_portal_area_key(raw_area_key, source_ref=r_ctx)
        ck_raw = req_str(r_obj, "contest_kind", ctx=r_ctx)
        if ck_raw not in CONTEST_KINDS:
            raise ElectionFileError(f"{r_ctx}: unsupported contest_kind {ck_raw!r}")
        c_kind = cast("ContestKind", ck_raw)
        c_pos = opt_nonneg_int(r_obj.get("contest_position"), ctx=f"{r_ctx}.contest_position")
        if c_pos is None or c_pos < 1:
            raise ElectionFileError(f"{r_ctx}: contest_position must be a positive integer")
        pm_raw = r_obj.get("postal_mode")
        if pm_raw not in _REFERENCE_POSTAL_MODES:
            raise ElectionFileError(
                f"{r_ctx}: reference_tables entry requires postal_mode 'included', "
                f"'excluded', or 'unknown', got {pm_raw!r}"
            )
        postal_reason = opt_str(r_obj, "postal_reason", ctx=r_ctx)
        if pm_raw == "unknown" and not postal_reason:
            raise ElectionFileError(
                f"{r_ctx}: reference_tables entry with postal_mode 'unknown' requires "
                "a non-empty postal_reason"
            )
        headings = parse_headings(r_obj.get("headings"), ctx=r_ctx)
        r_pdf_pages = parse_int_list(r_obj.get("pdf_pages"), ctx=f"{r_ctx}.pdf_pages")
        for page in r_pdf_pages:
            check_pdf_page_bound(
                page, pdf_page_count=report.pdf_page_count, ctx=f"{r_ctx}.pdf_pages"
            )
        r_printed_pages = parse_str_list(
            r_obj.get("printed_pages", []), ctx=f"{r_ctx}.printed_pages"
        )
        r_table = req_str(r_obj, "table", ctx=r_ctx)
        src_ref = format_source_ref(report.file, r_table, r_pdf_pages, r_printed_pages)
        remarks = parse_str_list(r_obj.get("remarks", []), ctx=f"{r_ctx}.remarks")
        ref_missing = parse_missing_reasons(r_obj, ctx=r_ctx)
        prints_percents = parse_prints_percents(r_obj, ctx=r_ctx)
        percents_reason = parse_percents_reason(r_obj, ctx=r_ctx)
        prints_turnout_percent = parse_prints_turnout_percent(r_obj, ctx=r_ctx)
        turnout_percent_reason = parse_turnout_percent_reason(r_obj, ctx=r_ctx)
        matched = row_matches_prefix(ags, area_key, prefix)

        _counts, turnout, opt_vals = validate_vote_counts(
            r_obj.get("counts"),
            headings,
            is_postal_row=False,
            printed_percents=r_obj.get("printed_percents"),
            prints_percents=prints_percents,
            percents_reason=percents_reason,
            prints_turnout_percent=prints_turnout_percent,
            turnout_percent_reason=turnout_percent_reason,
            missing=ref_missing,
            notes=notes if matched else None,
            filename=report.file,
            source_ref=src_ref,
            ctx=r_ctx,
        )
        if not matched:
            continue

        for rem in remarks:
            notes.append(ReadingNote(code="source_remark", message=rem, source_ref=src_ref))

        kept_options: list[Option] = []
        basis_votes: list[BasisOptionTotal] = []
        opt_headings = [h for h in headings if h.role == "option"]
        for h, (_orig_pos, val) in zip(opt_headings, opt_vals, strict=True):
            if val is None or h.option_kind is None:
                continue
            pos = len(kept_options) + 1
            kept_options.append(
                Option(
                    position=pos,
                    kind=h.option_kind,
                    printed_name=h.column,
                    printed_short=h.column,
                    source_column=h.column,
                )
            )
            basis_votes.append(BasisOptionTotal(option_position=pos, votes=val))

        empty_votes = tuple(
            BasisOptionTotal(option_position=v.option_position, votes=None) for v in basis_votes
        )
        empty_all = BasisTotals(
            basis="all",
            districts=0,
            entitled=None,
            entitled_with_card=None,
            voters=None,
            voters_with_card=None,
            invalid=None,
            valid=None,
            votes=empty_votes,
        )
        empty_bb = BasisTotals(
            basis="ballot_box",
            districts=0,
            entitled=None,
            entitled_with_card=None,
            voters=None,
            voters_with_card=None,
            invalid=None,
            valid=None,
            votes=empty_votes,
        )
        empty_po = BasisTotals(
            basis="postal",
            districts=0,
            entitled=None,
            entitled_with_card=None,
            voters=None,
            voters_with_card=None,
            invalid=None,
            valid=None,
            votes=empty_votes,
        )
        if pm_raw == "included":
            filled_all = BasisTotals(
                basis="all",
                districts=1,
                entitled=turnout.entitled,
                entitled_with_card=turnout.entitled_with_card,
                voters=turnout.voters,
                voters_with_card=turnout.voters_with_card,
                invalid=turnout.invalid,
                valid=turnout.valid,
                votes=tuple(basis_votes),
            )
            bases = (filled_all, empty_bb, empty_po)
            notes.append(
                ReadingNote(
                    code="unsplit_postal_basis",
                    message=(
                        "Printed report higher-area summary does not split ballot-box and postal "
                        "totals; ballot_box and postal totals omitted"
                    ),
                    source_ref=src_ref,
                )
            )
        elif pm_raw == "excluded":
            filled_bb = BasisTotals(
                basis="ballot_box",
                districts=1,
                entitled=turnout.entitled,
                entitled_with_card=turnout.entitled_with_card,
                voters=turnout.voters,
                voters_with_card=turnout.voters_with_card,
                invalid=turnout.invalid,
                valid=turnout.valid,
                votes=tuple(basis_votes),
            )
            bases: tuple[BasisTotals, ...] = (empty_all, filled_bb, empty_po)
            notes.append(
                ReadingNote(
                    code="postal_excluded_in_reference",
                    message=(
                        "Printed report higher-area summary excludes postal votes; all and "
                        "postal totals omitted"
                    ),
                    source_ref=src_ref,
                )
            )
        else:
            filled_unknown = BasisTotals(
                basis="unknown",
                districts=1,
                entitled=turnout.entitled,
                entitled_with_card=turnout.entitled_with_card,
                voters=turnout.voters,
                voters_with_card=turnout.voters_with_card,
                invalid=turnout.invalid,
                valid=turnout.valid,
                votes=tuple(basis_votes),
            )
            bases = (empty_all, empty_bb, empty_po, filled_unknown)
            notes.append(
                ReadingNote(
                    code="postal_mode_unstated",
                    message=f"Reference postal basis (unknown): {postal_reason}",
                    source_ref=src_ref,
                )
            )

        contests_out.append(Contest(kind=c_kind, position=c_pos, options=tuple(kept_options)))
        totals_out.append(ContestTotals(contest_kind=c_kind, contest_position=c_pos, bases=bases))

    if prefix is not None and not totals_out:
        notes.append(
            ReadingNote(
                code="key_not_found",
                message=f"Area key prefix {prefix!r} matched no reference_tables in {path.name}",
            )
        )

    return AreaTotals(
        document=DocumentMeta(
            sha256=report.sha256,
            filename=report.file,
            publisher_url=publisher_url,
        ),
        election=election_meta,
        result_status=result_status,
        area_key_prefix=prefix,
        contests=tuple(contests_out),
        totals=tuple(totals_out),
        notes=tuple(notes),
    )
