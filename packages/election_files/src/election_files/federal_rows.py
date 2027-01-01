"""Row parsing helpers for federal election CSVs."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from election_files.federal_checks import (
    RowCheckInput,
    validate_contest_options,
)
from election_files.federal_columns import (
    ContestColumns,
    QueryKey,
    ResultHeader,
    RowKey,
    clean_optional_label,
    extract_row_key,
    infer_association_width,
    key_matches,
    parse_optional_int,
    parse_result_header,
)
from election_files.reading import (
    Contest,
    ContestKind,
    ElectionFileError,
    Option,
    OptionVote,
    ReadingNote,
    Turnout,
    UnitContestResult,
)
from election_files.zip_io import (
    decode_text_bytes,
    detect_delimiter,
    parse_csv_with_line_numbers,
)


@dataclass(frozen=True)
class ParsedRow:
    """Intermediate row parsed from one federal result CSV member."""

    source_ref: str
    row_key: RowKey
    number: str
    unit_kind_code: str
    municipality_name: str | None
    district_name: str | None
    merged_code: str | None
    contest_results: tuple[UnitContestResult, ...]
    notes: tuple[ReadingNote, ...]


@dataclass(frozen=True)
class ParsedTable:
    """All filtered rows, cross-unit lookup tables and metadata from one CSV member."""

    member_name: str
    preamble: tuple[str, ...]
    is_municipality_level: bool
    contests: tuple[Contest, ...]
    rows: tuple[ParsedRow, ...]
    table_notes: tuple[ReadingNote, ...]
    ballot_box_voters_by_scope: dict[tuple[str, str | None], int]
    postal_voters_by_scope: dict[tuple[str, str | None], int]
    has_postal_by_scope: frozenset[tuple[str, str | None]]
    joint_postal_keys: dict[tuple[str, str, str, str], tuple[str, ...]]
    joint_postal_members: dict[tuple[str, str, str, str], frozenset[str]]
    postal_ags: frozenset[str]
    assoc_999_postal_keys: dict[tuple[str, str, str, str], tuple[str, ...]]


def _parse_turnout_and_votes(
    row: list[str],
    header: ResultHeader,
    contest_cols: ContestColumns,
    *,
    headings: list[str],
    source_ref: str,
    row_notes: list[ReadingNote],
    entitled: int | None,
    voters: int | None,
) -> UnitContestResult:
    def opt_turnout(role: str) -> int | None:
        idx = header.roles.get(role)
        if idx is None:
            return None
        return parse_optional_int(row[idx], column=headings[idx], source_ref=source_ref)

    invalid_val = (
        parse_optional_int(
            row[contest_cols.invalid_index],
            column=headings[contest_cols.invalid_index],
            source_ref=source_ref,
        )
        if contest_cols.invalid_index is not None
        else None
    )
    valid_val = parse_optional_int(
        row[contest_cols.valid_index],
        column=headings[contest_cols.valid_index],
        source_ref=source_ref,
    )
    turnout = Turnout(
        entitled=entitled,
        entitled_without_card=opt_turnout("entitled_without_card"),
        entitled_with_card=opt_turnout("entitled_with_card"),
        entitled_added=opt_turnout("entitled_added"),
        voters=voters,
        voters_with_card=opt_turnout("voters_with_card"),
        invalid=invalid_val,
        valid=valid_val,
    )
    votes: list[OptionVote] = []
    for opt_col in contest_cols.options:
        parsed = parse_optional_int(
            row[opt_col.column_index],
            column=opt_col.option.source_column,
            source_ref=source_ref,
            is_option_column=True,
        )
        # Null is not zero: empty cell omits the option vote rather than turning it into 0.
        if parsed is not None:
            if parsed < 0:
                row_notes.append(
                    ReadingNote(
                        code="negative_vote_count",
                        message=(
                            f"Source printed negative vote count {parsed} in column "
                            f"{opt_col.option.source_column!r}"
                        ),
                        source_ref=source_ref,
                        amount=parsed,
                        contest=contest_cols.kind,
                    )
                )
            votes.append(OptionVote(option_position=opt_col.option.position, votes=parsed))
    return UnitContestResult(
        contest_kind=contest_cols.kind,
        contest_position=contest_cols.position,
        turnout=turnout,
        votes=tuple(votes),
    )


def _extract_district_name(
    row: list[str],
    roles: dict[str, int],
    *,
    number: str,
    trailing_overflow: list[str] | None = None,
) -> str | None:
    if "district_name_anlage30" in roles:
        base = row[roles["district_name_anlage30"]]
        if trailing_overflow:
            base = ";".join([base, *trailing_overflow])
        name = clean_optional_label(base)
        if name is not None:
            return name
    if "unshortened_district_name" in roles:
        base = row[roles["unshortened_district_name"]]
        if trailing_overflow and "district_name_anlage30" not in roles:
            base = ";".join([base, *trailing_overflow])
        name = clean_optional_label(base)
        if name is not None and name != number:
            return name
    return None


def _merged_scope(row_key: RowKey, merged_code: str) -> tuple[str, ...]:
    if row_key.constituency is not None:
        return (row_key.constituency, merged_code)
    return (row_key.state, row_key.region, row_key.district, merged_code)


def nonzero_code(raw: str) -> str | None:
    """Return a stripped code unless empty or all zeros."""
    cleaned = raw.strip()
    if not cleaned or not cleaned.strip("0"):
        return None
    return cleaned


def _check_offenders_on_full_file(
    numbered_rows: list[tuple[int, list[str]]],
    header: ResultHeader,
    headings: list[str],
    member_name: str,
    contest_index: int,
    candidates: Sequence[Option],
) -> tuple[list[Option], bool]:
    """Verify candidate non-option headings and whether any row adds up across the full file."""
    ccols = header.contests[contest_index]
    col_by_heading = {oc.option.source_column: oc.column_index for oc in ccols.options}
    remaining = list(candidates)
    has_valid_row = False
    for line_no, row in numbered_rows:
        if not remaining and has_valid_row:
            break
        if not row or not any(c.strip() for c in row):
            continue
        source_ref = f"{member_name}:line {line_no}"
        valid_val = parse_optional_int(
            row[ccols.valid_index], column=headings[ccols.valid_index], source_ref=source_ref
        )
        if valid_val is None:
            continue
        row_sum = 0
        vals_by_col: dict[int, int] = {}
        for oc in ccols.options:
            val = parse_optional_int(
                row[oc.column_index],
                column=oc.option.source_column,
                source_ref=source_ref,
                is_option_column=True,
            )
            if val is not None:
                row_sum += val
                vals_by_col[oc.column_index] = val
        if row_sum == valid_val:
            has_valid_row = True
            remaining = [
                opt
                for opt in remaining
                if vals_by_col.get(col_by_heading[opt.source_column], 0) == 0
            ]
        else:
            remaining = [
                opt
                for opt in remaining
                if (row_sum - vals_by_col.get(col_by_heading[opt.source_column], 0)) == valid_val
            ]
    return remaining, has_valid_row


def parse_result_csv(
    raw: bytes,
    *,
    member_name: str,
    default_contest_kind: ContestKind,
    contest_position: int,
    query_key: QueryKey | None,
) -> ParsedTable:
    """Decode and parse one federal election result CSV member."""
    text = decode_text_bytes(raw, member_name=member_name)
    delimiter = detect_delimiter(text.splitlines())
    preamble, _hdr_line, header_cells, numbered_rows = parse_csv_with_line_numbers(
        text, delimiter, member_name=member_name
    )
    header = parse_result_header(
        header_cells,
        member_name=member_name,
        default_contest_kind=default_contest_kind,
        contest_position=contest_position,
    )
    expected_width = len(header_cells)
    headings = [c.strip() for c in header_cells]
    vg_width = infer_association_width([r for _, r in numbered_rows], header.roles)

    preamble_low = " ".join(preamble).lower()
    base_low = Path(member_name).name.lower()
    is_muni_level = (
        "unit_number" not in header.roles
        or "nach gemeinden" in preamble_low
        or "gemeinden" in base_low
    )

    unit_num_idx = header.roles.get("unit_number")
    kind_idx = header.roles["unit_kind_code"]
    muni_name_idx = header.roles.get("municipality_name")
    merged_idx = header.roles.get("merged_ballot_box_code")
    entitled_idx = header.roles["entitled"]
    voters_idx = header.roles["voters"]
    has_trailing_name = (
        "district_name_anlage30" in header.roles or "unshortened_district_name" in header.roles
    )

    parsed_rows: list[ParsedRow] = []
    saw_data_row = False
    bb_voters_by_scope: dict[tuple[str, str | None], int] = defaultdict(int)
    postal_voters_by_scope: dict[tuple[str, str | None], int] = defaultdict(int)
    has_postal_scopes: set[tuple[str, str | None]] = set()
    postal_ags: set[str] = set()
    assoc_999_postal: dict[tuple[str, str, str, str], list[str]] = defaultdict(list)
    merged_receivers: dict[tuple[str, ...], list[tuple[str, str]]] = defaultdict(list)
    joint_postal_map: dict[tuple[str, str, str, str], list[str]] = defaultdict(list)
    joint_postal_members_map: dict[tuple[str, str, str, str], set[str]] = defaultdict(set)

    for line_no, row in numbered_rows:
        if not row or not any(c.strip() for c in row):
            continue
        saw_data_row = True
        source_ref = f"{member_name}:line {line_no}"
        if len(row) != expected_width:
            raise ElectionFileError(
                f"Row has {len(row)} columns, expected {expected_width} ({source_ref})"
            )
        trailing_overflow: list[str] = []
        for empty_idx in header.trailing_empty_indices:
            if row[empty_idx].strip():
                if not has_trailing_name:
                    raise ElectionFileError(
                        f"Unexpected data {row[empty_idx]!r} in trailing empty column "
                        f"{empty_idx + 1} ({source_ref})"
                    )
                trailing_overflow.append(row[empty_idx])

        row_key = extract_row_key(row, header.roles, vg_width=vg_width)
        unit_kind_code = row[kind_idx].strip()
        number = "" if (is_muni_level or unit_num_idx is None) else row[unit_num_idx].strip()
        merged_code = nonzero_code(row[merged_idx]) if merged_idx is not None else None
        pg = nonzero_code(row_key.postal_group) if row_key.postal_group is not None else None

        # Index cross-unit references and scope totals before key filtering (M1, M2).
        row_entitled = parse_optional_int(
            row[entitled_idx], column=headings[entitled_idx], source_ref=source_ref
        )
        row_voters = parse_optional_int(
            row[voters_idx], column=headings[voters_idx], source_ref=source_ref
        )
        scope = (row_key.ags, row_key.constituency)
        if unit_kind_code == "5":
            has_postal_scopes.add(scope)
            postal_ags.add(row_key.ags)
            if row_voters is not None:
                postal_voters_by_scope[scope] += row_voters
            if pg is not None:
                pg_scope = (row_key.state, row_key.region, row_key.district, pg)
                if row_key.area_key not in joint_postal_map[pg_scope]:
                    joint_postal_map[pg_scope].append(row_key.area_key)
            if (
                row_key.municipality == "999"
                and row_key.association is not None
                and row_key.association.strip("0")
            ):
                asc_scope = (
                    row_key.state,
                    row_key.region,
                    row_key.district,
                    row_key.association.lstrip("0"),
                )
                if row_key.area_key not in assoc_999_postal[asc_scope]:
                    assoc_999_postal[asc_scope].append(row_key.area_key)
        else:
            if row_voters is not None:
                bb_voters_by_scope[scope] += row_voters
            if pg is not None:
                pg_scope = (row_key.state, row_key.region, row_key.district, pg)
                joint_postal_members_map[pg_scope].add(row_key.area_key)
            if merged_code is not None and ((row_entitled or 0) > 0 or (row_voters or 0) > 0):
                merged_receivers[_merged_scope(row_key, merged_code)].append(
                    (row_key.area_key, number)
                )

        if query_key is not None and not key_matches(query_key, row_key):
            continue

        muni_name = clean_optional_label(row[muni_name_idx]) if muni_name_idx is not None else None
        district_name = (
            None
            if is_muni_level
            else _extract_district_name(
                row, header.roles, number=number, trailing_overflow=trailing_overflow or None
            )
        )
        row_notes: list[ReadingNote] = []
        if trailing_overflow:
            row_notes.append(
                ReadingNote(
                    code="trailing_name_overflow",
                    message=(
                        f"District name overflowed into {len(trailing_overflow)} trailing empty "
                        "column(s) due to an unquoted delimiter; rejoined"
                    ),
                    source_ref=source_ref,
                )
            )
        if unit_kind_code == "6":
            row_notes.append(
                ReadingNote(
                    code="special_district",
                    message=(
                        f"Bezirksart '6' (special polling district) for unit "
                        f"{number or row_key.area_key}"
                    ),
                    source_ref=source_ref,
                )
            )
        elif unit_kind_code == "8":
            row_notes.append(
                ReadingNote(
                    code="unassigned_voters_district",
                    message=(
                        "Bezirksart '8' (district for entitled voters without further details) "
                        f"for unit {number or row_key.area_key}"
                    ),
                    source_ref=source_ref,
                )
            )
        elif unit_kind_code not in {"0", "5"}:
            row_notes.append(
                ReadingNote(
                    code="unexpected_district_type",
                    message=(
                        f"Undocumented Bezirksart {unit_kind_code!r} for unit "
                        f"{number or row_key.area_key}; treated as ballot-box unit"
                    ),
                    source_ref=source_ref,
                )
            )

        contest_results = tuple(
            _parse_turnout_and_votes(
                row,
                header,
                ccols,
                headings=headings,
                source_ref=source_ref,
                row_notes=row_notes,
                entitled=row_entitled,
                voters=row_voters,
            )
            for ccols in header.contests
        )
        parsed_rows.append(
            ParsedRow(
                source_ref=source_ref,
                row_key=row_key,
                number=number,
                unit_kind_code=unit_kind_code,
                municipality_name=muni_name,
                district_name=district_name,
                merged_code=merged_code,
                contest_results=contest_results,
                notes=tuple(row_notes),
            )
        )

    if not saw_data_row:
        raise ElectionFileError(f"Result CSV {member_name!r} contains headings but no data rows")

    # Attach M2 merged_ballot_box notes on zeroed giving ballot boxes.
    enriched_rows: list[ParsedRow] = []
    for prow in parsed_rows:
        extra: list[ReadingNote] = []
        if prow.unit_kind_code != "5" and prow.merged_code is not None:
            t0 = prow.contest_results[0].turnout
            if (t0.entitled or 0) == 0 and (t0.voters or 0) == 0:
                targets = merged_receivers.get(_merged_scope(prow.row_key, prow.merged_code), [])
                partner_area: str | None = None
                partner_number: str | None = None
                if targets:
                    if len(targets) == 1:
                        p_area, p_num = targets[0]
                        partner_area = p_area or None
                        partner_number = p_num or None
                    target_desc = ", ".join(f"{num} ({key})" for key, num in targets)
                    msg = (
                        f"Ballot box {prow.number or prow.row_key.area_key} "
                        f"(code {prow.merged_code}) was counted in {target_desc}"
                    )
                else:
                    msg = (
                        f"Ballot box {prow.number or prow.row_key.area_key} "
                        f"(code {prow.merged_code}) was counted elsewhere"
                    )
                extra.append(
                    ReadingNote(
                        code="merged_ballot_box",
                        message=msg,
                        source_ref=prow.source_ref,
                        partner_area=partner_area,
                        partner_number=partner_number,
                    )
                )
        if extra:
            prow = ParsedRow(
                source_ref=prow.source_ref,
                row_key=prow.row_key,
                number=prow.number,
                unit_kind_code=prow.unit_kind_code,
                municipality_name=prow.municipality_name,
                district_name=prow.district_name,
                merged_code=prow.merged_code,
                contest_results=prow.contest_results,
                notes=(*prow.notes, *extra),
            )
        enriched_rows.append(prow)

    # M3 + L3: validate options against printed valid votes, judging non-option
    # candidates on the entire file when key-filtered so a single typo never
    # turns a real party into UnknownColumnError.
    raw_contests = tuple(c.to_contest() for c in header.contests)
    check_inputs = [RowCheckInput(r.source_ref, r.contest_results) for r in enriched_rows]
    checked_contests, checked_ucs, table_notes = validate_contest_options(
        raw_contests,
        check_inputs,
        member_name=member_name,
        full_file_check=(
            None
            if query_key is None
            else (
                lambda c_idx, cands: _check_offenders_on_full_file(
                    numbered_rows, header, headings, member_name, c_idx, cands
                )
            )
        ),
    )
    final_rows = tuple(
        ParsedRow(
            source_ref=r.source_ref,
            row_key=r.row_key,
            number=r.number,
            unit_kind_code=r.unit_kind_code,
            municipality_name=r.municipality_name,
            district_name=r.district_name,
            merged_code=r.merged_code,
            contest_results=ucs,
            notes=r.notes,
        )
        for r, ucs in zip(enriched_rows, checked_ucs, strict=True)
    )

    return ParsedTable(
        member_name=member_name,
        preamble=tuple(preamble),
        is_municipality_level=is_muni_level,
        contests=checked_contests,
        rows=final_rows,
        table_notes=tuple(table_notes),
        ballot_box_voters_by_scope=dict(bb_voters_by_scope),
        postal_voters_by_scope=dict(postal_voters_by_scope),
        has_postal_by_scope=frozenset(has_postal_scopes),
        joint_postal_keys={k: tuple(v) for k, v in joint_postal_map.items()},
        joint_postal_members={k: frozenset(v) for k, v in joint_postal_members_map.items()},
        postal_ags=frozenset(postal_ags),
        assoc_999_postal_keys={k: tuple(v) for k, v in assoc_999_postal.items()},
    )
