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
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from fractions import Fraction
from pathlib import Path
from typing import Any, cast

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
    OptionSeat,
    ReadingNote,
    ResultStatus,
    SeatAllocation,
    Turnout,
)
from election_files.state_keys import check_turnout_parts, make_turnout

REPORT_TRANSCRIPTION_FORMAT = "report_transcription"
REPORT_TRANSCRIPTION_SCHEMA_VERSION = 1

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_PERCENT_RE = re.compile(r"^[0-9]+(?:[.,][0-9]+)?$")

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
    return ReportMeta(
        file=r_file,
        sha256=r_sha,
        title=req_str(rep, "title", ctx=f"{filename}:report"),
        publisher=req_str(rep, "publisher", ctx=f"{filename}:report"),
        table=req_str(rep, "table", ctx=f"{filename}:report"),
        pdf_pages=parse_int_list(rep.get("pdf_pages"), ctx=f"{filename}:report.pdf_pages"),
        printed_pages=parse_str_list(
            rep.get("printed_pages", []), ctx=f"{filename}:report.printed_pages"
        ),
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


def _round_percent_half_up(numerator: int, denominator: int, decimals: int) -> Decimal:
    """Compute ``numerator * 100 / denominator`` rounded once, half-up, to ``decimals``."""
    frac = Fraction(numerator * 100, denominator)
    scale = 10**decimals
    scaled = frac * scale
    whole, rem = divmod(scaled.numerator, scaled.denominator)
    if 2 * rem >= scaled.denominator:
        whole += 1
    quant = Decimal(1) if decimals == 0 else Decimal(f"1e-{decimals}")
    return (Decimal(whole) / Decimal(scale)).quantize(quant, rounding=ROUND_HALF_UP)


def verify_printed_percents(
    printed_percents: Any,
    *,
    counts: Mapping[str, int | None],
    role_by_col: Mapping[str, str],
    entitled: int | None,
    voters: int | None,
    valid: int | None,
    ctx: str,
) -> None:
    if printed_percents is None:
        return
    pct_map = req_mapping(printed_percents, ctx=f"{ctx}.printed_percents")
    for col, raw_pct in pct_map.items():
        if col not in role_by_col:
            raise ElectionFileError(f"{ctx}.printed_percents: column {col!r} is not in headings")
        if not isinstance(raw_pct, str) or not _PERCENT_RE.fullmatch(raw_pct.strip()):
            raise ElectionFileError(
                f"{ctx}.printed_percents[{col!r}]: invalid printed percentage {raw_pct!r}"
            )
        norm = raw_pct.strip().replace(",", ".")
        decimals = len(norm.split(".", 1)[1]) if "." in norm else 0
        try:
            expected_dec = Decimal(norm)
        except InvalidOperation as exc:
            raise ElectionFileError(
                f"{ctx}.printed_percents[{col!r}]: cannot parse {raw_pct!r}"
            ) from exc

        num = counts.get(col)
        if num is None:
            raise ElectionFileError(
                f"{ctx}.printed_percents[{col!r}]: percentage {raw_pct!r} printed for null count"
            )
        role = role_by_col[col]
        if role in ("entitled_without_card", "entitled_with_card", "entitled_added", "voters"):
            den = entitled
        elif role in (
            "voters_without_card",
            "voters_with_card",
            "voters_ballot_box_with_card",
            "voters_postal",
            "invalid",
            "valid",
        ):
            den = voters
        elif role == "option":
            den = valid
        else:
            raise ElectionFileError(
                f"{ctx}.printed_percents[{col!r}]: cannot verify percentage for role {role!r}"
            )
        if den is None or den <= 0:
            raise ElectionFileError(
                f"{ctx}.printed_percents[{col!r}]: missing or zero denominator for {raw_pct!r}"
            )
        computed = _round_percent_half_up(num, den, decimals)
        if computed != expected_dec:
            raise ElectionFileError(
                f"{ctx}.printed_percents[{col!r}]: printed {raw_pct!r} != computed {computed} "
                f"({num}/{den} at {decimals} decimal(s))"
            )


def validate_vote_counts(
    raw_counts: Any,
    headings: Sequence[HeadingSpec],
    *,
    is_postal_row: bool,
    printed_percents: Any,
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
    check_turnout_parts(
        turnout,
        is_postal_row=is_postal_row,
        filename=filename,
        source_ref=source_ref,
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
        counts=counts,
        role_by_col=role_by_col,
        entitled=turnout.entitled,
        voters=turnout.voters,
        valid=turnout.valid,
        ctx=ctx,
    )
    return counts, turnout, option_values


def validate_seat_row(
    row: Mapping[str, Any],
    headings: Sequence[HeadingSpec],
    *,
    ctx: str,
) -> SeatAllocation:
    seats_raw = req_mapping(row.get("seats"), ctx=f"{ctx}.seats")
    heading_cols = [h.column for h in headings]
    if list(seats_raw.keys()) != heading_cols:
        raise ElectionFileError(f"{ctx}.seats: keys must match headings in exact printed order")

    direct_raw = row.get("direct_seats")
    direct_map: Mapping[str, Any] | None = None
    if direct_raw is not None:
        direct_map = req_mapping(direct_raw, ctx=f"{ctx}.direct_seats")
        if list(direct_map.keys()) != heading_cols:
            raise ElectionFileError(
                f"{ctx}.direct_seats: keys must match headings in exact printed order"
            )

    seats_total: int | None = None
    direct_total: int | None = None
    opt_seats: list[OptionSeat] = []
    opt_sum = 0
    direct_sum = 0
    opt_pos = 0

    for h in headings:
        s_val = opt_nonneg_int(seats_raw[h.column], ctx=f"{ctx}.seats[{h.column!r}]")
        d_val = (
            opt_nonneg_int(direct_map[h.column], ctx=f"{ctx}.direct_seats[{h.column!r}]")
            if direct_map is not None
            else None
        )
        if h.role == "seats_total":
            if seats_total is not None:
                raise ElectionFileError(f"{ctx}: duplicate seats_total column")
            seats_total = s_val
            direct_total = d_val
        elif h.role == "seats_option":
            opt_pos += 1
            if s_val is not None:
                opt_sum += s_val
            if d_val is not None:
                direct_sum += d_val
            if s_val is not None and d_val is not None and d_val > s_val:
                raise ElectionFileError(
                    f"{ctx}: direct_seats ({d_val}) exceeds seats ({s_val}) on {h.column!r}"
                )
            if s_val is not None or d_val is not None:
                opt_seats.append(
                    OptionSeat(option_position=opt_pos, seats=s_val, direct_seats=d_val)
                )
        else:
            raise ElectionFileError(f"{ctx}: unexpected vote role {h.role!r} in seat row")

    if seats_total is None or seats_total < 1:
        raise ElectionFileError(f"{ctx}: seats_total must be a positive integer")
    if opt_sum != seats_total:
        raise ElectionFileError(
            f"{ctx}: option seats sum to {opt_sum}, printed seats_total is {seats_total}"
        )
    if direct_total is not None and direct_sum != direct_total:
        raise ElectionFileError(
            f"{ctx}: direct seats sum to {direct_sum}, printed direct_seats total is {direct_total}"
        )
    return SeatAllocation(awarded=seats_total, regular=None, options=tuple(opt_seats))


def extract_evidence_notes(
    evidence: Mapping[str, Any],
    *,
    report_file: str,
    notes: list[ReadingNote],
) -> tuple[str | None, str | None, bool]:
    """Validate evidence blocks, emit remark notes, and return postal basis/reason + amt flag."""
    postal_basis: str | None = None
    postal_reason: str | None = None
    has_amt_evidence = False

    if "election_kind" in evidence and evidence["election_kind"] is not None:
        ek = req_mapping(evidence["election_kind"], ctx=f"{report_file}:evidence.election_kind")
        quote = req_str(ek, "quote", ctx=f"{report_file}:evidence.election_kind")
        pdf_p = opt_nonneg_int(
            ek.get("pdf_page"), ctx=f"{report_file}:evidence.election_kind.pdf_page"
        )
        ref = f"{report_file}:pdf p.{pdf_p}" if pdf_p else report_file
        notes.append(
            ReadingNote(
                code="source_remark",
                message=f"Election kind evidence: {quote}",
                source_ref=ref,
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

    return postal_basis, postal_reason, has_amt_evidence
