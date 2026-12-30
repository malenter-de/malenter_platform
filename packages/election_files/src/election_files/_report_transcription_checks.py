"""Schema parsing and strict proof checks for printed-report transcriptions.

Shared by :mod:`election_files.report_transcription` so both the municipality
reader and the higher-area totals reader enforce identical heading-order,
turnout-parts, ballots-sum, option-sum, seat-sum, and printed-percentage
checks. Knows no municipality, state, year, or party.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import Any, cast

from election_files._report_transcription_percents import verify_printed_percents
from election_files.local_common import (
    LocalReaderLimits,
    decode_text_checked,
    read_bounded_bytes,
)
from election_files.reading import (
    ELECTION_KINDS,
    OPTION_KINDS,
    RESULT_STATUSES,
    ElectionFileError,
    ElectionKind,
    ElectionMeta,
    OptionKind,
    ReadingNote,
    ResultStatus,
    Turnout,
)
from election_files.state_keys import check_turnout_parts, make_turnout

REPORT_TRANSCRIPTION_FORMAT = "report_transcription"
REPORT_TRANSCRIPTION_SCHEMA_VERSION = 1

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

_VOTE_ROLES = frozenset(
    {
        "entitled",
        "entitled_without_card",
        "entitled_with_card",
        "entitled_added",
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
_SEAT_ROLES = frozenset({"seats_total", "seats_option"})
_ALL_ROLES = _VOTE_ROLES | _SEAT_ROLES


@dataclass(frozen=True)
class HeadingSpec:
    """One printed table heading in its printed order."""

    column: str
    role: str
    option_kind: OptionKind | None = None


@dataclass(frozen=True)
class ReportMeta:
    """Bibliographic identity and SHA-256 of the transcribed official PDF report."""

    file: str
    sha256: str
    title: str
    publisher: str
    table: str
    pdf_pages: tuple[int, ...]
    printed_pages: tuple[str, ...]
    pdf_page_count: int


def req_mapping(value: Any, *, ctx: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ElectionFileError(f"{ctx}: expected a JSON object")
    return value


def req_str(mapping: Mapping[str, Any], key: str, *, ctx: str) -> str:
    value = mapping.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ElectionFileError(f"{ctx}: field {key!r} must be a non-empty string")
    return value.strip()


def opt_str(mapping: Mapping[str, Any], key: str, *, ctx: str) -> str | None:
    value = mapping.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ElectionFileError(f"{ctx}: field {key!r} must be a non-empty string or null")
    return value.strip()


def opt_nonneg_int(value: Any, *, ctx: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ElectionFileError(f"{ctx}: expected non-negative integer or null, got {value!r}")
    return value


def parse_int_list(value: Any, *, ctx: str) -> tuple[int, ...]:
    if not isinstance(value, list) or not value:
        raise ElectionFileError(f"{ctx}: must be a non-empty list of positive page numbers")
    out: list[int] = []
    for item in value:
        if isinstance(item, bool) or not isinstance(item, int) or item < 1:
            raise ElectionFileError(f"{ctx}: invalid PDF page number {item!r}")
        out.append(item)
    return tuple(out)


def parse_str_list(value: Any, *, ctx: str) -> tuple[str, ...]:
    if not isinstance(value, list):
        raise ElectionFileError(f"{ctx}: must be a list of strings")
    out: list[str] = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            raise ElectionFileError(f"{ctx}: list entries must be non-empty strings")
        out.append(item.strip())
    return tuple(out)


def _opt_bool(mapping: Mapping[str, Any], key: str, *, ctx: str, default: bool = True) -> bool:
    raw = mapping.get(key, default)
    if not isinstance(raw, bool):
        raise ElectionFileError(f"{ctx}: {key} must be a boolean, got {raw!r}")
    return raw


def parse_prints_percents(mapping: Mapping[str, Any], *, ctx: str) -> bool:
    """Read optional boolean ``prints_percents`` (default True)."""
    return _opt_bool(mapping, "prints_percents", ctx=ctx)


def parse_percents_reason(mapping: Mapping[str, Any], *, ctx: str) -> str | None:
    """Read optional non-empty ``percents_reason`` string."""
    return opt_str(mapping, "percents_reason", ctx=ctx)


def parse_prints_turnout_percent(mapping: Mapping[str, Any], *, ctx: str) -> bool:
    """Read optional boolean ``prints_turnout_percent`` (default True)."""
    return _opt_bool(mapping, "prints_turnout_percent", ctx=ctx)


def parse_turnout_percent_reason(mapping: Mapping[str, Any], *, ctx: str) -> str | None:
    """Read optional non-empty ``turnout_percent_reason`` string."""
    return opt_str(mapping, "turnout_percent_reason", ctx=ctx)


def parse_missing_reasons(mapping: Mapping[str, Any], *, ctx: str) -> dict[str, str]:
    """Read optional ``missing`` map ``{column_or_block: non_empty_reason}``."""
    raw = mapping.get("missing")
    if raw is None:
        return {}
    obj = req_mapping(raw, ctx=f"{ctx}.missing")
    out: dict[str, str] = {}
    for key, val in obj.items():
        if not isinstance(key, str) or not key.strip():
            raise ElectionFileError(f"{ctx}.missing: keys must be non-empty strings")
        if not isinstance(val, str) or not val.strip():
            raise ElectionFileError(f"{ctx}.missing[{key!r}]: reason must be a non-empty string")
        out[key.strip()] = val.strip()
    return out


def format_source_ref(
    report_file: str,
    table: str,
    pdf_pages: Sequence[int],
    printed_pages: Sequence[str],
) -> str:
    pdf_str = ",".join(str(p) for p in pdf_pages)
    if printed_pages:
        pr_str = ",".join(printed_pages)
        return f"{report_file}:pdf p.{pdf_str} (printed p.{pr_str}):{table}"
    return f"{report_file}:pdf p.{pdf_str}:{table}"


def load_json_payload(path: Path, *, limits: LocalReaderLimits) -> Mapping[str, Any]:
    raw_bytes, _ = read_bounded_bytes(path, limits=limits)
    text = decode_text_checked(raw_bytes, filename=path.name, limits=limits)
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ElectionFileError(f"{path.name}: invalid JSON: {exc}") from exc
    data = req_mapping(parsed, ctx=path.name)
    if data.get("format") != REPORT_TRANSCRIPTION_FORMAT:
        raise ElectionFileError(
            f"{path.name}: expected format {REPORT_TRANSCRIPTION_FORMAT!r}, "
            f"got {data.get('format')!r}"
        )
    if data.get("schema_version") != REPORT_TRANSCRIPTION_SCHEMA_VERSION:
        raise ElectionFileError(
            f"{path.name}: unsupported schema_version {data.get('schema_version')!r}"
        )
    return data


def check_pdf_page_bound(page: int, *, pdf_page_count: int, ctx: str) -> None:
    """Refuse a 1-based PDF page number exceeding ``report.pdf_page_count``."""
    if page > pdf_page_count:
        raise ElectionFileError(
            f"{ctx}: page {page} exceeds report.pdf_page_count ({pdf_page_count})"
        )


def parse_report_meta(
    raw: Mapping[str, Any],
    *,
    filename: str,
    expected_report_sha256: str | None,
    expected_report_filename: str | None,
) -> ReportMeta:
    rep = req_mapping(raw.get("report"), ctx=f"{filename}:report")
    r_file = req_str(rep, "file", ctx=f"{filename}:report")
    r_sha = req_str(rep, "sha256", ctx=f"{filename}:report").lower()
    if not _SHA256_RE.fullmatch(r_sha):
        raise ElectionFileError(f"{filename}:report.sha256 is not a 64-hex SHA-256: {r_sha!r}")
    if expected_report_sha256 is not None and r_sha != expected_report_sha256.lower():
        raise ElectionFileError(
            f"{filename}: report SHA-256 {r_sha} does not match registered source "
            f"{expected_report_sha256.lower()}"
        )
    if expected_report_filename is not None and r_file != expected_report_filename:
        raise ElectionFileError(
            f"{filename}: report file {r_file!r} does not match registered source "
            f"{expected_report_filename!r}"
        )
    pdf_pages = parse_int_list(rep.get("pdf_pages"), ctx=f"{filename}:report.pdf_pages")
    pdf_page_count = opt_nonneg_int(
        rep.get("pdf_page_count"), ctx=f"{filename}:report.pdf_page_count"
    )
    if pdf_page_count is None or pdf_page_count < 1:
        raise ElectionFileError(f"{filename}:report.pdf_page_count must be a positive integer")
    for page in pdf_pages:
        check_pdf_page_bound(
            page, pdf_page_count=pdf_page_count, ctx=f"{filename}:report.pdf_pages"
        )
    return ReportMeta(
        file=r_file,
        sha256=r_sha,
        title=req_str(rep, "title", ctx=f"{filename}:report"),
        publisher=req_str(rep, "publisher", ctx=f"{filename}:report"),
        table=req_str(rep, "table", ctx=f"{filename}:report"),
        pdf_pages=pdf_pages,
        printed_pages=parse_str_list(
            rep.get("printed_pages", []), ctx=f"{filename}:report.printed_pages"
        ),
        pdf_page_count=pdf_page_count,
    )


def parse_election_meta(
    raw: Mapping[str, Any], *, filename: str
) -> tuple[ElectionMeta, ResultStatus]:
    el = req_mapping(raw.get("election"), ctx=f"{filename}:election")
    kind_raw = req_str(el, "kind", ctx=f"{filename}:election")
    if kind_raw not in ELECTION_KINDS:
        raise ElectionFileError(f"{filename}: unsupported election kind {kind_raw!r}")
    date_raw = req_str(el, "election_date", ctx=f"{filename}:election")
    try:
        el_date = date.fromisoformat(date_raw)
    except ValueError as exc:
        raise ElectionFileError(f"{filename}: invalid election_date {date_raw!r}: {exc}") from exc
    year = el.get("year")
    if isinstance(year, bool) or not isinstance(year, int) or year != el_date.year:
        raise ElectionFileError(
            f"{filename}: election.year ({year!r}) must equal election_date.year ({el_date.year})"
        )
    round_no = opt_nonneg_int(el.get("round"), ctx=f"{filename}:election.round")
    if round_no == 0:
        raise ElectionFileError(f"{filename}: election.round must be >= 1 or null")
    status_raw = req_str(el, "result_status", ctx=f"{filename}:election")
    if status_raw not in RESULT_STATUSES:
        raise ElectionFileError(f"{filename}: unsupported result_status {status_raw!r}")
    return (
        ElectionMeta(
            kind=cast("ElectionKind", kind_raw),
            election_date=el_date,
            year=year,
            round=round_no,
        ),
        cast("ResultStatus", status_raw),
    )


def parse_headings(raw_headings: Any, *, ctx: str) -> tuple[HeadingSpec, ...]:
    if not isinstance(raw_headings, list) or not raw_headings:
        raise ElectionFileError(f"{ctx}: headings must be a non-empty list")
    seen: set[str] = set()
    out: list[HeadingSpec] = []
    for idx, item in enumerate(raw_headings):
        h = req_mapping(item, ctx=f"{ctx}.headings[{idx}]")
        col = req_str(h, "column", ctx=f"{ctx}.headings[{idx}]")
        if col in seen:
            raise ElectionFileError(f"{ctx}: duplicate heading column {col!r}")
        seen.add(col)
        role = req_str(h, "role", ctx=f"{ctx}.headings[{idx}]")
        if role not in _ALL_ROLES:
            raise ElectionFileError(f"{ctx}: unknown heading role {role!r} on column {col!r}")
        opt_kind: OptionKind | None = None
        if role in ("option", "seats_option"):
            ok_raw = req_str(h, "option_kind", ctx=f"{ctx}.headings[{idx}]")
            if ok_raw not in OPTION_KINDS:
                raise ElectionFileError(
                    f"{ctx}: unsupported option_kind {ok_raw!r} on column {col!r}"
                )
            opt_kind = cast("OptionKind", ok_raw)
        elif "option_kind" in h and h["option_kind"] is not None:
            raise ElectionFileError(f"{ctx}: non-option column {col!r} must not set option_kind")
        out.append(HeadingSpec(column=col, role=role, option_kind=opt_kind))
    return tuple(out)


_NON_POSTAL_REMARK_ROLES = (
    "entitled",
    "entitled_without_card",
    "entitled_with_card",
    "voters_without_card",
    "invalid",
    "voters_postal",
)


def _check_missing_vote_column_remarks(
    *,
    role_val: Mapping[str, int | None],
    col_by_role: Mapping[str, str],
    counts: Mapping[str, int | None],
    turnout: Turnout,
    is_postal_row: bool,
    missing: Mapping[str, str],
    allow_proven_zero_roles: frozenset[str],
    ctx: str,
) -> None:
    """Refuse unexplained nulls on printed turnout/ballot columns and stale ``missing`` keys."""
    for col in missing:
        if col not in counts:
            raise ElectionFileError(f"{ctx}.missing: unknown column {col!r} (not in headings)")
        if counts[col] is not None:
            raise ElectionFileError(
                f"{ctx}.missing[{col!r}]: column is non-null ({counts[col]}) and cannot be "
                "declared missing"
            )
    required = ("invalid", "voters_postal") if is_postal_row else _NON_POSTAL_REMARK_ROLES
    for role in required:
        if role in role_val and role_val[role] is None:
            col = col_by_role[role]
            if col not in missing:
                raise ElectionFileError(
                    f"{ctx}: null {role} count on {col!r} requires a missing[{col!r}] remark"
                )
    proven_zero = set(allow_proven_zero_roles)
    if (
        turnout.entitled is not None
        and turnout.entitled_without_card is not None
        and turnout.entitled_with_card is not None
        and turnout.entitled_without_card + turnout.entitled_with_card == turnout.entitled
    ):
        proven_zero.add("entitled_added")
    if (
        turnout.voters_with_card is not None
        and turnout.voters_postal is not None
        and turnout.voters_with_card == turnout.voters_postal
    ):
        proven_zero.add("voters_ballot_box_with_card")
    if turnout.voters is not None and turnout.voters_without_card == turnout.voters:
        proven_zero.add("voters_with_card")
    cond = (
        ("voters_with_card",)
        if is_postal_row
        else (
            "entitled_added",
            "voters_ballot_box_with_card",
            "voters_with_card",
        )
    )
    for role in cond:
        if role in role_val and role_val[role] is None and role not in proven_zero:
            col = col_by_role[role]
            if col not in missing:
                raise ElectionFileError(
                    f"{ctx}: null {role} count on {col!r} requires a missing[{col!r}] remark"
                )


def validate_vote_counts(
    raw_counts: Any,
    headings: Sequence[HeadingSpec],
    *,
    is_postal_row: bool,
    printed_percents: Any,
    prints_percents: bool = True,
    percents_reason: str | None = None,
    prints_turnout_percent: bool = True,
    turnout_percent_reason: str | None = None,
    missing: Mapping[str, str] | None = None,
    allow_proven_zero_roles: frozenset[str] = frozenset(),
    notes: list[ReadingNote] | None = None,
    filename: str,
    source_ref: str,
    ctx: str,
) -> tuple[dict[str, int | None], Turnout, list[tuple[int, int | None]]]:
    """Validate heading order, turnout parts, ballots==voters, option sum==valid, printed %."""
    counts_raw = req_mapping(raw_counts, ctx=f"{ctx}.counts")
    heading_cols = [h.column for h in headings]
    if list(counts_raw.keys()) != heading_cols:
        raise ElectionFileError(f"{ctx}.counts: keys must match headings in exact printed order")

    counts: dict[str, int | None] = {}
    role_val: dict[str, int | None] = {}
    col_by_role: dict[str, str] = {}
    role_by_col: dict[str, str] = {}
    option_values: list[tuple[int, int | None]] = []
    opt_pos = 0
    for h in headings:
        if h.role not in _VOTE_ROLES:
            raise ElectionFileError(f"{ctx}: unexpected seat role {h.role!r} in vote row")
        role_by_col[h.column] = h.role
        val = opt_nonneg_int(counts_raw[h.column], ctx=f"{ctx}.counts[{h.column!r}]")
        counts[h.column] = val
        if h.role == "option":
            opt_pos += 1
            option_values.append((opt_pos, val))
        else:
            if h.role in role_val:
                raise ElectionFileError(f"{ctx}: duplicate non-option role {h.role!r}")
            role_val[h.role] = val
            col_by_role[h.role] = h.column

    turnout = make_turnout(
        filename=filename,
        source_ref=source_ref,
        entitled=role_val.get("entitled"),
        entitled_without_card=role_val.get("entitled_without_card"),
        entitled_with_card=role_val.get("entitled_with_card"),
        entitled_added=role_val.get("entitled_added"),
        voters=role_val.get("voters"),
        voters_without_card=role_val.get("voters_without_card"),
        voters_with_card=role_val.get("voters_with_card"),
        voters_ballot_box_with_card=role_val.get("voters_ballot_box_with_card"),
        voters_postal=role_val.get("voters_postal"),
        invalid=role_val.get("invalid"),
        valid=role_val.get("valid"),
    )
    missing_map = {} if missing is None else missing
    _check_missing_vote_column_remarks(
        role_val=role_val,
        col_by_role=col_by_role,
        counts=counts,
        turnout=turnout,
        is_postal_row=is_postal_row,
        missing=missing_map,
        allow_proven_zero_roles=allow_proven_zero_roles,
        ctx=ctx,
    )
    if notes is not None:
        for col, reason in missing_map.items():
            notes.append(
                ReadingNote(
                    code="source_remark",
                    message=f"Missing {col}: {reason}",
                    source_ref=source_ref,
                )
            )
    ent_added_col = col_by_role.get("entitled_added")
    if ent_added_col is not None and ent_added_col in missing_map:
        if (
            turnout.entitled is not None
            and turnout.entitled_without_card is not None
            and turnout.entitled_with_card is not None
            and turnout.entitled_without_card + turnout.entitled_with_card > turnout.entitled
        ):
            ent_known = turnout.entitled_without_card + turnout.entitled_with_card
            raise ElectionFileError(
                f"{ctx}: entitled parts ({ent_known}) exceed printed entitled ({turnout.entitled})"
            )
        check_turnout_parts(
            replace(turnout, entitled=None),
            is_postal_row=is_postal_row,
            filename=filename,
            source_ref=source_ref,
        )
    else:
        check_turnout_parts(
            turnout,
            is_postal_row=is_postal_row,
            filename=filename,
            source_ref=source_ref,
        )
    bb_wc_col = col_by_role.get("voters_ballot_box_with_card")
    po_col = col_by_role.get("voters_postal")
    if turnout.voters_with_card is not None and bb_wc_col is not None and po_col is not None:
        card_parts = (turnout.voters_ballot_box_with_card or 0) + (turnout.voters_postal or 0)
        if bb_wc_col in missing_map or po_col in missing_map:
            if card_parts > turnout.voters_with_card:
                raise ElectionFileError(
                    f"{ctx}: voter-with-card parts ({card_parts}) exceed printed "
                    f"voters_with_card ({turnout.voters_with_card})"
                )
        elif not (is_postal_row and card_parts == 0) and card_parts != turnout.voters_with_card:
            raise ElectionFileError(
                f"{ctx}: voter-with-card parts sum to {card_parts}, printed voters_with_card "
                f"is {turnout.voters_with_card}"
            )
    if (
        not is_postal_row
        and turnout.entitled is not None
        and turnout.voters is not None
        and turnout.voters > turnout.entitled
    ):
        raise ElectionFileError(
            f"{ctx}: voters ({turnout.voters}) exceed entitled ({turnout.entitled})"
        )
    if turnout.voters is None or turnout.valid is None:
        raise ElectionFileError(f"{ctx}: vote row must provide non-null voters and valid")
    if turnout.voters_postal is not None and turnout.voters_postal > turnout.voters:
        raise ElectionFileError(
            f"{ctx}: voters_postal ({turnout.voters_postal}) exceeds voters ({turnout.voters})"
        )
    if turnout.voters_with_card is not None and turnout.voters_with_card > turnout.voters:
        raise ElectionFileError(
            f"{ctx}: voters_with_card ({turnout.voters_with_card}) exceeds voters ({turnout.voters})"
        )
    if turnout.invalid is not None and turnout.invalid + turnout.valid != turnout.voters:
        raise ElectionFileError(
            f"{ctx}: invalid ({turnout.invalid}) + valid ({turnout.valid}) != "
            f"voters ({turnout.voters})"
        )

    opt_sum = sum(v for _, v in option_values if v is not None)
    if opt_sum != turnout.valid:
        raise ElectionFileError(
            f"{ctx}: option votes sum to {opt_sum}, printed valid is {turnout.valid}"
        )

    verify_printed_percents(
        printed_percents,
        prints_percents=prints_percents,
        percents_reason=percents_reason,
        prints_turnout_percent=prints_turnout_percent,
        turnout_percent_reason=turnout_percent_reason,
        is_postal_row=is_postal_row,
        counts=counts,
        role_by_col=role_by_col,
        col_by_role=col_by_role,
        missing=missing_map,
        entitled=turnout.entitled,
        voters=turnout.voters,
        valid=turnout.valid,
        source_ref=source_ref,
        notes=notes,
        ctx=ctx,
    )
    return counts, turnout, option_values
