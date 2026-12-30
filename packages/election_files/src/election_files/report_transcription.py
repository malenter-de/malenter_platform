"""Reader and area-totals extractor for verified printed-report transcriptions.

Turns one generic JSON transcription of a printed official election report into
the standard :class:`election_files.reading.Reading` (for municipality rows and
seat tables) or :class:`election_files.area_totals.AreaTotals` (for printed
higher-area reference tables). Knows no municipality, state, year, or party.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any, cast

from election_files._report_transcription_checks import (
    REPORT_TRANSCRIPTION_FORMAT,
    REPORT_TRANSCRIPTION_SCHEMA_VERSION,
    format_source_ref,
    load_json_payload,
    opt_nonneg_int,
    opt_str,
    parse_election_meta,
    parse_headings,
    parse_int_list,
    parse_missing_reasons,
    parse_prints_percents,
    parse_prints_turnout_percent,
    parse_report_meta,
    parse_str_list,
    req_mapping,
    req_str,
    validate_vote_counts,
)
from election_files._report_transcription_refs import total_report_transcription
from election_files._report_transcription_seats import (
    derive_proven_zero_direct_seats,
    validate_seat_row,
)
from election_files.federal_columns import parse_query_key
from election_files.local_common import DEFAULT_LOCAL_LIMITS, LocalReaderLimits
from election_files.reading import (
    CONTEST_KINDS,
    POSTAL_MODES,
    Contest,
    ContestKind,
    DocumentMeta,
    ElectionFileError,
    Option,
    OptionVote,
    PostalMode,
    Reading,
    ReadingNote,
    Turnout,
    Unit,
    UnitContestResult,
    UnitKind,
)
from election_files.state_keys import (
    ags_matches_query,
    build_state_areas,
    normalize_portal_area_key,
)

_ALL_ROW_KINDS = frozenset(
    {
        "municipality_total",
        "municipality_ballot_box",
        "amt_total",
        "amt_postal",
        "municipality_seats",
    }
)
_SPLIT_SUM_ROLES = frozenset(
    {
        "voters",
        "voters_without_card",
        "voters_with_card",
        "voters_ballot_box_with_card",
        "voters_postal",
        "invalid",
        "valid",
        "option",
    }
)


def _extract_evidence_notes(
    evidence: Mapping[str, Any],
    *,
    report_file: str,
    notes: list[ReadingNote],
) -> tuple[str | None, str | None, bool, bool]:
    """Validate evidence blocks, emit remark notes, and return postal/amt/election_kind flags."""
    postal_basis: str | None = None
    postal_reason: str | None = None
    has_amt_evidence = False
    has_election_kind_evidence = False

    if "election_kind" in evidence and evidence["election_kind"] is not None:
        ek = req_mapping(evidence["election_kind"], ctx=f"{report_file}:evidence.election_kind")
        quote = req_str(ek, "quote", ctx=f"{report_file}:evidence.election_kind")
        pdf_p = opt_nonneg_int(
            ek.get("pdf_page"), ctx=f"{report_file}:evidence.election_kind.pdf_page"
        )
        if not pdf_p:
            raise ElectionFileError(f"{report_file}: evidence.election_kind requires pdf_page")
        has_election_kind_evidence = True
        notes.append(
            ReadingNote(
                code="source_remark",
                message=f"Election kind evidence: {quote}",
                source_ref=f"{report_file}:pdf p.{pdf_p}",
            )
        )

    if "postal" in evidence and evidence["postal"] is not None:
        po = req_mapping(evidence["postal"], ctx=f"{report_file}:evidence.postal")
        postal_basis = req_str(po, "basis", ctx=f"{report_file}:evidence.postal")
        if postal_basis not in ("included", "excluded", "unknown"):
            raise ElectionFileError(
                f"{report_file}: evidence.postal.basis must be included, excluded, or unknown"
            )
        postal_reason = opt_str(po, "reason", ctx=f"{report_file}:evidence.postal")
        quote = opt_str(po, "quote", ctx=f"{report_file}:evidence.postal")
        pdf_p = opt_nonneg_int(po.get("pdf_page"), ctx=f"{report_file}:evidence.postal.pdf_page")
        if postal_basis == "unknown" and not postal_reason:
            raise ElectionFileError(
                f"{report_file}: evidence.postal with basis 'unknown' requires a non-empty reason"
            )
        if postal_basis in ("included", "excluded") and not (quote and pdf_p):
            raise ElectionFileError(
                f"{report_file}: evidence.postal with basis {postal_basis!r} requires "
                "quote and pdf_page"
            )
        ref = f"{report_file}:pdf p.{pdf_p}" if pdf_p else report_file
        notes.append(
            ReadingNote(
                code="source_remark",
                message=f"Postal basis ({postal_basis}): {postal_reason or quote}",
                source_ref=ref,
            )
        )

    if "amt_equivalence" in evidence and evidence["amt_equivalence"] is not None:
        ae = req_mapping(evidence["amt_equivalence"], ctx=f"{report_file}:evidence.amt_equivalence")
        quote = req_str(ae, "quote", ctx=f"{report_file}:evidence.amt_equivalence")
        pdf_p = opt_nonneg_int(
            ae.get("pdf_page"), ctx=f"{report_file}:evidence.amt_equivalence.pdf_page"
        )
        if not pdf_p:
            raise ElectionFileError(f"{report_file}: evidence.amt_equivalence requires pdf_page")
        has_amt_evidence = True
        notes.append(
            ReadingNote(
                code="source_remark",
                message=f"Amt equivalence: {quote}",
                source_ref=f"{report_file}:pdf p.{pdf_p}",
            )
        )

    return postal_basis, postal_reason, has_amt_evidence, has_election_kind_evidence


def is_report_transcription_json(text: str) -> bool:
    """Return True when ``text`` is a JSON object declaring ``format = 'report_transcription'``."""
    stripped = text.lstrip()
    if not stripped.startswith("{"):
        return False
    try:
        parsed = json.loads(stripped)
    except json.JSONDecodeError:
        return False
    return (
        isinstance(parsed, dict)
        and parsed.get("format") == REPORT_TRANSCRIPTION_FORMAT
        and parsed.get("schema_version") == REPORT_TRANSCRIPTION_SCHEMA_VERSION
    )


def read_report_transcription(
    path: Path,
    *,
    key: str | None = None,
    publisher_url: str | None = None,
    expected_report_sha256: str | None = None,
    expected_report_filename: str | None = None,
    limits: LocalReaderLimits | None = None,
) -> Reading:
    """Read and strictly verify one printed-report transcription JSON into a :class:`Reading`."""
    eff_limits = DEFAULT_LOCAL_LIMITS if limits is None else limits
    query_key = parse_query_key(key) if key is not None else None
    data = load_json_payload(path, limits=eff_limits)
    report = parse_report_meta(
        data,
        filename=path.name,
        expected_report_sha256=expected_report_sha256,
        expected_report_filename=expected_report_filename,
    )
    election_meta, result_status = parse_election_meta(data, filename=path.name)

    notes: list[ReadingNote] = []
    evidence = req_mapping(data.get("evidence", {}), ctx=f"{path.name}:evidence")
    postal_basis, postal_reason, has_amt_evidence, has_election_kind_evidence = (
        _extract_evidence_notes(evidence, report_file=report.file, notes=notes)
    )
    if (
        election_meta.kind in ("district_council", "municipal_council")
        and not has_election_kind_evidence
    ):
        raise ElectionFileError(
            f"{path.name}: {election_meta.kind} election requires evidence.election_kind "
            "(quote and pdf_page)"
        )
    report_pages = frozenset(report.pdf_pages)

    raw_contests = data.get("contests")
    if not isinstance(raw_contests, list) or not raw_contests:
        raise ElectionFileError(f"{path.name}: contests must be a non-empty list")

    contests_out: list[Contest] = []
    unit_order: list[tuple[str, UnitKind, PostalMode | None]] = []
    unit_meta: dict[tuple[str, UnitKind, PostalMode | None], tuple[str, str, str | None]] = {}
    unit_results: dict[tuple[str, UnitKind, PostalMode | None], list[UnitContestResult]] = {}

    for c_idx, c_raw in enumerate(raw_contests):
        c_ctx = f"{path.name}:contests[{c_idx}]"
        c_obj = req_mapping(c_raw, ctx=c_ctx)
        ck_raw = req_str(c_obj, "kind", ctx=c_ctx)
        if ck_raw not in CONTEST_KINDS:
            raise ElectionFileError(f"{c_ctx}: unsupported contest kind {ck_raw!r}")
        c_kind = cast("ContestKind", ck_raw)
        c_pos = opt_nonneg_int(c_obj.get("position"), ctx=f"{c_ctx}.position")
        if c_pos is None or c_pos < 1:
            raise ElectionFileError(f"{c_ctx}: position must be a positive integer")
        headings = parse_headings(c_obj.get("headings"), ctx=c_ctx)
        options = tuple(
            Option(
                position=idx,
                kind=h.option_kind,
                printed_name=h.column,
                printed_short=h.column,
                source_column=h.column,
            )
            for idx, h in enumerate(
                (h for h in headings if h.role in ("option", "seats_option")), start=1
            )
            if h.option_kind is not None
        )
        contests_out.append(Contest(kind=c_kind, position=c_pos, options=options))

        raw_rows = c_obj.get("rows")
        if not isinstance(raw_rows, list) or not raw_rows:
            raise ElectionFileError(f"{c_ctx}: rows must be a non-empty list")

        area_rows: dict[str, dict[str, tuple[Mapping[str, Any], str, str]]] = {}
        for r_idx, r_raw in enumerate(raw_rows):
            r_ctx = f"{c_ctx}.rows[{r_idx}]"
            r_obj = req_mapping(r_raw, ctx=r_ctx)
            r_kind = req_str(r_obj, "row_kind", ctx=r_ctx)
            if r_kind not in _ALL_ROW_KINDS:
                raise ElectionFileError(f"{r_ctx}: unsupported row_kind {r_kind!r}")
            raw_area_key = req_str(r_obj, "area_key", ctx=r_ctx)
            area_key, ags, _assoc, _ward = normalize_portal_area_key(raw_area_key, source_ref=r_ctx)
            r_pdf_pages = parse_int_list(r_obj.get("pdf_pages"), ctx=f"{r_ctx}.pdf_pages")
            outside_pages = [p for p in r_pdf_pages if p not in report_pages]
            if outside_pages:
                raise ElectionFileError(
                    f"{r_ctx}.pdf_pages: page(s) {outside_pages} outside report.pdf_pages "
                    f"{list(report.pdf_pages)}"
                )
            r_printed_pages = parse_str_list(
                r_obj.get("printed_pages", []), ctx=f"{r_ctx}.printed_pages"
            )
            r_table = req_str(r_obj, "table", ctx=r_ctx)
            r_source_ref = format_source_ref(report.file, r_table, r_pdf_pages, r_printed_pages)
            if r_kind in area_rows.setdefault(area_key, {}):
                raise ElectionFileError(f"{r_ctx}: duplicate row_kind {r_kind!r} for {area_key}")
            area_rows[area_key][r_kind] = (r_obj, ags, r_source_ref)

        for area_key, by_kind in area_rows.items():
            first_ags = next(iter(by_kind.values()))[1]
            matches_query = query_key is None or ags_matches_query(query_key, first_ags)

            if "municipality_seats" in by_kind:
                if len(by_kind) != 1:
                    raise ElectionFileError(
                        f"{c_ctx}: municipality_seats cannot be combined with vote rows"
                    )
                r_obj, ags, src_ref = by_kind["municipality_seats"]
                seat_remarks = parse_str_list(r_obj.get("remarks", []), ctx=f"{c_ctx}.remarks")
                seat_missing = parse_missing_reasons(r_obj, ctx=f"{c_ctx}:{area_key}")
                alloc = validate_seat_row(
                    r_obj, headings, missing=seat_missing, ctx=f"{c_ctx}:{area_key}"
                )
                for col, reason in seat_missing.items():
                    if matches_query:
                        notes.append(
                            ReadingNote(
                                code="source_remark",
                                message=f"Missing {col}: {reason}",
                                source_ref=src_ref,
                            )
                        )
                for rem in seat_remarks:
                    if matches_query:
                        notes.append(
                            ReadingNote(code="source_remark", message=rem, source_ref=src_ref)
                        )
                if matches_query:
                    notes.append(
                        ReadingNote(
                            code="postal_mode_unstated",
                            message=(
                                "Seats-only table prints council seats without vote counts "
                                "or postal-vote breakdown."
                            ),
                            source_ref=src_ref,
                        )
                    )
                    ukey: tuple[str, UnitKind, PostalMode | None] = (area_key, "total", None)
                    if ukey not in unit_results:
                        unit_order.append(ukey)
                        unit_meta[ukey] = (ags, src_ref, opt_str(r_obj, "printed_name", ctx=c_ctx))
                        unit_results[ukey] = []
                    unit_results[ukey].append(
                        UnitContestResult(
                            contest_kind=c_kind,
                            contest_position=c_pos,
                            turnout=Turnout(),
                            votes=(),
                            seats=alloc,
                        )
                    )
                continue

            if "municipality_total" in by_kind:
                if len(by_kind) != 1:
                    raise ElectionFileError(
                        f"{c_ctx}: municipality_total cannot be mixed with split-table rows"
                    )
                r_obj, ags, src_ref = by_kind["municipality_total"]
                pm_raw = r_obj.get("postal_mode")
                if pm_raw is not None and pm_raw not in POSTAL_MODES:
                    raise ElectionFileError(f"{c_ctx}: invalid postal_mode {pm_raw!r}")
                p_mode = cast("PostalMode | None", pm_raw)
                if p_mode is None and postal_basis != "unknown":
                    raise ElectionFileError(
                        f"{c_ctx}: postal_mode=null requires evidence.postal.basis='unknown'"
                    )
                if p_mode in ("included", "excluded") and postal_basis != p_mode:
                    raise ElectionFileError(
                        f"{c_ctx}: row postal_mode={p_mode!r} does not match "
                        f"evidence.postal.basis={postal_basis!r}"
                    )
                row_remarks = parse_str_list(r_obj.get("remarks", []), ctx=f"{c_ctx}.remarks")
                row_missing = parse_missing_reasons(r_obj, ctx=f"{c_ctx}:{area_key}")
                _counts, turnout, opt_vals = validate_vote_counts(
                    r_obj.get("counts"),
                    headings,
                    is_postal_row=False,
                    printed_percents=r_obj.get("printed_percents"),
                    prints_percents=parse_prints_percents(r_obj, ctx=f"{c_ctx}:{area_key}"),
                    prints_turnout_percent=parse_prints_turnout_percent(
                        r_obj, ctx=f"{c_ctx}:{area_key}"
                    ),
                    remarks=row_remarks,
                    missing=row_missing,
                    notes=notes if matches_query else None,
                    filename=report.file,
                    source_ref=src_ref,
                    ctx=f"{c_ctx}:{area_key}",
                )
                if matches_query:
                    if p_mode is None:
                        notes.append(
                            ReadingNote(
                                code="postal_mode_unstated",
                                message=postal_reason
                                or "Report does not state postal-vote handling.",
                                source_ref=src_ref,
                            )
                        )
                    for rem in row_remarks:
                        notes.append(
                            ReadingNote(code="source_remark", message=rem, source_ref=src_ref)
                        )
                    ukey = (area_key, "total", p_mode)
                    if ukey not in unit_results:
                        unit_order.append(ukey)
                        unit_meta[ukey] = (ags, src_ref, opt_str(r_obj, "printed_name", ctx=c_ctx))
                        unit_results[ukey] = []
                    votes = tuple(
                        OptionVote(option_position=pos, votes=v)
                        for pos, v in opt_vals
                        if v is not None
                    )
                    unit_results[ukey].append(
                        UnitContestResult(
                            contest_kind=c_kind,
                            contest_position=c_pos,
                            turnout=turnout,
                            votes=votes,
                        )
                    )
                continue

            required_split = {"municipality_ballot_box", "amt_total", "amt_postal"}
            if set(by_kind) != required_split:
                raise ElectionFileError(
                    f"{c_ctx}:{area_key}: split-table election must carry all of "
                    f"{sorted(required_split)}, got {sorted(by_kind)}"
                )
            if not has_amt_evidence:
                raise ElectionFileError(
                    f"{c_ctx}:{area_key}: split-table election requires evidence.amt_equivalence"
                )
            bb_obj, ags, bb_ref = by_kind["municipality_ballot_box"]
            amt_obj, _ags2, amt_ref = by_kind["amt_total"]
            po_obj, _ags3, po_ref = by_kind["amt_postal"]
            bb_remarks = parse_str_list(bb_obj.get("remarks", []), ctx=f"{c_ctx}.remarks")
            amt_remarks = parse_str_list(amt_obj.get("remarks", []), ctx=f"{c_ctx}.remarks")
            po_remarks = parse_str_list(po_obj.get("remarks", []), ctx=f"{c_ctx}.remarks")
            bb_missing = parse_missing_reasons(bb_obj, ctx=f"{c_ctx}:{area_key}:ballot_box")
            amt_missing = parse_missing_reasons(amt_obj, ctx=f"{c_ctx}:{area_key}:amt_total")
            po_missing = parse_missing_reasons(po_obj, ctx=f"{c_ctx}:{area_key}:amt_postal")
            bb_counts, bb_turnout, bb_opts = validate_vote_counts(
                bb_obj.get("counts"),
                headings,
                is_postal_row=False,
                printed_percents=bb_obj.get("printed_percents"),
                prints_percents=parse_prints_percents(bb_obj, ctx=f"{c_ctx}:{area_key}:ballot_box"),
                prints_turnout_percent=parse_prints_turnout_percent(
                    bb_obj, ctx=f"{c_ctx}:{area_key}:ballot_box"
                ),
                remarks=bb_remarks,
                missing=bb_missing,
                allow_proven_zero_roles=frozenset({"voters_with_card"}),
                notes=notes if matches_query else None,
                filename=report.file,
                source_ref=bb_ref,
                ctx=f"{c_ctx}:{area_key}:ballot_box",
            )
            amt_counts, amt_turnout, _amt_opts = validate_vote_counts(
                amt_obj.get("counts"),
                headings,
                is_postal_row=False,
                printed_percents=amt_obj.get("printed_percents"),
                prints_percents=parse_prints_percents(amt_obj, ctx=f"{c_ctx}:{area_key}:amt_total"),
                prints_turnout_percent=parse_prints_turnout_percent(
                    amt_obj, ctx=f"{c_ctx}:{area_key}:amt_total"
                ),
                remarks=amt_remarks,
                missing=amt_missing,
                notes=notes if matches_query else None,
                filename=report.file,
                source_ref=amt_ref,
                ctx=f"{c_ctx}:{area_key}:amt_total",
            )
            po_counts, po_turnout, po_opts = validate_vote_counts(
                po_obj.get("counts"),
                headings,
                is_postal_row=True,
                printed_percents=po_obj.get("printed_percents"),
                prints_percents=parse_prints_percents(po_obj, ctx=f"{c_ctx}:{area_key}:amt_postal"),
                prints_turnout_percent=parse_prints_turnout_percent(
                    po_obj, ctx=f"{c_ctx}:{area_key}:amt_postal"
                ),
                remarks=po_remarks,
                missing=po_missing,
                notes=notes if matches_query else None,
                filename=report.file,
                source_ref=po_ref,
                ctx=f"{c_ctx}:{area_key}:amt_postal",
            )
            if bb_turnout.entitled is None or amt_turnout.entitled != bb_turnout.entitled:
                raise ElectionFileError(
                    f"{c_ctx}:{area_key}: Amt entitled ({amt_turnout.entitled}) does not equal "
                    f"municipality entitled ({bb_turnout.entitled})"
                )
            for ent_f in ("entitled_without_card", "entitled_with_card", "entitled_added"):
                if getattr(amt_turnout, ent_f) != getattr(bb_turnout, ent_f):
                    raise ElectionFileError(
                        f"{c_ctx}:{area_key}: Amt {ent_f} differs from municipality {ent_f}"
                    )
            for h in headings:
                if h.role in _SPLIT_SUM_ROLES:
                    bb_v = bb_counts[h.column] or 0
                    po_v = po_counts[h.column] or 0
                    amt_v = amt_counts[h.column] or 0
                    if bb_v + po_v != amt_v:
                        raise ElectionFileError(
                            f"{c_ctx}:{area_key}: column {h.column!r} ballot_box ({bb_v}) + "
                            f"postal ({po_v}) != Amt total ({amt_v})"
                        )
            if matches_query:
                for row_remarks, ref in (
                    (bb_remarks, bb_ref),
                    (amt_remarks, amt_ref),
                    (po_remarks, po_ref),
                ):
                    for rem in row_remarks:
                        notes.append(ReadingNote(code="source_remark", message=rem, source_ref=ref))
                bb_key: tuple[str, UnitKind, PostalMode | None] = (area_key, "total", "excluded")
                po_key: tuple[str, UnitKind, PostalMode | None] = (area_key, "postal", None)
                if bb_key not in unit_results:
                    unit_order.append(bb_key)
                    unit_meta[bb_key] = (ags, bb_ref, opt_str(bb_obj, "printed_name", ctx=c_ctx))
                    unit_results[bb_key] = []
                if po_key not in unit_results:
                    unit_order.append(po_key)
                    unit_meta[po_key] = (ags, po_ref, opt_str(po_obj, "printed_name", ctx=c_ctx))
                    unit_results[po_key] = []

                bb_votes_list: list[OptionVote] = []
                po_votes_list: list[OptionVote] = []
                for (pos, bv), (_, pv) in zip(bb_opts, po_opts, strict=True):
                    if bv is None and pv is None:
                        continue
                    bb_votes_list.append(
                        OptionVote(option_position=pos, votes=0 if bv is None else bv)
                    )
                    po_votes_list.append(
                        OptionVote(option_position=pos, votes=0 if pv is None else pv)
                    )
                unit_results[bb_key].append(
                    UnitContestResult(
                        contest_kind=c_kind,
                        contest_position=c_pos,
                        turnout=bb_turnout,
                        votes=tuple(bb_votes_list),
                    )
                )
                unit_results[po_key].append(
                    UnitContestResult(
                        contest_kind=c_kind,
                        contest_position=c_pos,
                        turnout=po_turnout,
                        votes=tuple(po_votes_list),
                    )
                )

    printed_totals: list[Unit] = []
    for ukey in unit_order:
        area_key, u_kind, p_mode = ukey
        ags, src_ref, printed_name = unit_meta[ukey]
        printed_totals.append(
            Unit(
                area_key=area_key,
                number="",
                printed_name=printed_name,
                kind=u_kind,
                postal_mode=p_mode,
                source_ref=src_ref,
                areas=build_state_areas(
                    ags=ags,
                    area_key=area_key,
                    municipality_name=printed_name if u_kind == "total" else None,
                ),
                contests=tuple(unit_results[ukey]),
            )
        )

    if query_key is not None and not printed_totals:
        notes.append(
            ReadingNote(
                code="key_not_found",
                message=f"Official key {query_key.raw!r} matched no rows in {path.name}",
            )
        )

    return Reading(
        document=DocumentMeta(
            sha256=report.sha256,
            filename=report.file,
            publisher_url=publisher_url,
        ),
        election=election_meta,
        result_status=result_status,
        contests=tuple(contests_out),
        units=(),
        printed_totals=tuple(printed_totals),
        notes=tuple(notes),
    )


__all__ = [
    "REPORT_TRANSCRIPTION_FORMAT",
    "REPORT_TRANSCRIPTION_SCHEMA_VERSION",
    "derive_proven_zero_direct_seats",
    "is_report_transcription_json",
    "read_report_transcription",
    "total_report_transcription",
]
