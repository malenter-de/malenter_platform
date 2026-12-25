"""Row parsing and two-file pairing helpers for federal election CSVs."""

from __future__ import annotations

import csv
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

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
from election_files.federal_leitband import LeitbandIndex
from election_files.reading import (
    Contest,
    ContestKind,
    ElectionFileError,
    OptionVote,
    PostalMode,
    ReadingNote,
    Turnout,
    Unit,
    UnitContestResult,
    UnitKind,
)
from election_files.zip_io import decode_text_bytes, detect_delimiter, split_preamble_and_header


@dataclass(frozen=True)
class ParsedRow:
    """Intermediate row parsed from one federal result CSV member."""

    source_ref: str
    row_key: RowKey
    number: str
    unit_kind_code: str
    municipality_name: str | None
    district_name: str | None
    contest_results: tuple[UnitContestResult, ...]
    notes: tuple[ReadingNote, ...]


@dataclass(frozen=True)
class ParsedTable:
    """All filtered rows and metadata parsed from one federal result CSV member."""

    member_name: str
    preamble: tuple[str, ...]
    is_municipality_level: bool
    contests: tuple[Contest, ...]
    rows: tuple[ParsedRow, ...]
    has_postal_by_ags: frozenset[str]


def _parse_turnout_and_votes(
    row: list[str],
    header: ResultHeader,
    contest_cols: ContestColumns,
    *,
    headings: list[str],
    source_ref: str,
    row_notes: list[ReadingNote],
) -> UnitContestResult:
    def opt_turnout(role: str) -> int | None:
        idx = header.roles.get(role)
        if idx is None or idx >= len(row):
            return None
        return parse_optional_int(row[idx], column=headings[idx], source_ref=source_ref)

    invalid_val = (
        parse_optional_int(
            row[contest_cols.invalid_index],
            column=headings[contest_cols.invalid_index],
            source_ref=source_ref,
        )
        if contest_cols.invalid_index is not None and contest_cols.invalid_index < len(row)
        else None
    )
    valid_val = (
        parse_optional_int(
            row[contest_cols.valid_index],
            column=headings[contest_cols.valid_index],
            source_ref=source_ref,
        )
        if contest_cols.valid_index < len(row)
        else None
    )
    turnout = Turnout(
        entitled=opt_turnout("entitled"),
        entitled_without_card=opt_turnout("entitled_without_card"),
        entitled_with_card=opt_turnout("entitled_with_card"),
        entitled_added=opt_turnout("entitled_added"),
        voters=opt_turnout("voters"),
        voters_with_card=opt_turnout("voters_with_card"),
        invalid=invalid_val,
        valid=valid_val,
    )
    votes: list[OptionVote] = []
    for opt_col in contest_cols.options:
        raw_val = row[opt_col.column_index] if opt_col.column_index < len(row) else ""
        parsed = parse_optional_int(
            raw_val,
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
    if "district_name_anlage30" in roles and roles["district_name_anlage30"] < len(row):
        base = row[roles["district_name_anlage30"]]
        if trailing_overflow:
            base = ";".join([base, *trailing_overflow])
        name = clean_optional_label(base)
        if name is not None:
            return name
    if "unshortened_district_name" in roles and roles["unshortened_district_name"] < len(row):
        base = row[roles["unshortened_district_name"]]
        if trailing_overflow and "district_name_anlage30" not in roles:
            base = ";".join([base, *trailing_overflow])
        name = clean_optional_label(base)
        if name is not None and name != number:
            return name
    return None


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
    lines = text.splitlines()
    delimiter = detect_delimiter(lines)
    preamble, hdr_line, header_cells = split_preamble_and_header(
        lines, delimiter, member_name=member_name
    )
    header = parse_result_header(
        header_cells,
        member_name=member_name,
        default_contest_kind=default_contest_kind,
        contest_position=contest_position,
    )
    headings = [c.strip() for c in header_cells]
    raw_rows = list(csv.reader(lines[hdr_line:], delimiter=delimiter))
    vg_width = infer_association_width(raw_rows, header.roles)

    preamble_low = " ".join(preamble).lower()
    base_low = Path(member_name).name.lower()
    is_muni_level = (
        "unit_number" not in header.roles
        or "nach gemeinden" in preamble_low
        or "gemeinden" in base_low
    )

    parsed_rows: list[ParsedRow] = []
    has_postal_ags: set[str] = set()
    unit_num_idx = header.roles.get("unit_number")
    kind_idx = header.roles["unit_kind_code"]
    muni_name_idx = header.roles.get("municipality_name")

    has_trailing_name = (
        "district_name_anlage30" in header.roles or "unshortened_district_name" in header.roles
    )
    for offset, row in enumerate(raw_rows, start=hdr_line + 1):
        if not row or not any(c.strip() for c in row):
            continue
        source_ref = f"{member_name}:line {offset}"
        trailing_overflow: list[str] = []
        for empty_idx in header.trailing_empty_indices:
            if empty_idx < len(row) and row[empty_idx].strip():
                if not has_trailing_name:
                    raise ElectionFileError(
                        f"Unexpected data {row[empty_idx]!r} in trailing empty column "
                        f"{empty_idx + 1} ({source_ref})"
                    )
                trailing_overflow.append(row[empty_idx])
        row_key = extract_row_key(row, header.roles, vg_width=vg_width)
        unit_kind_code = row[kind_idx].strip()
        if unit_kind_code == "5":
            has_postal_ags.add(row_key.ags)
        if query_key is not None and not key_matches(query_key, row_key):
            continue

        number = ""
        if not is_muni_level and unit_num_idx is not None and unit_num_idx < len(row):
            number = row[unit_num_idx].strip()
        muni_name = (
            clean_optional_label(row[muni_name_idx])
            if muni_name_idx is not None and muni_name_idx < len(row)
            else None
        )
        district_name = (
            None
            if is_muni_level
            else _extract_district_name(
                row,
                header.roles,
                number=number,
                trailing_overflow=trailing_overflow or None,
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
                contest_results=contest_results,
                notes=tuple(row_notes),
            )
        )

    return ParsedTable(
        member_name=member_name,
        preamble=tuple(preamble),
        is_municipality_level=is_muni_level,
        contests=tuple(c.to_contest() for c in header.contests),
        rows=tuple(parsed_rows),
        has_postal_by_ags=frozenset(has_postal_ags),
    )


def district_kind_and_mode(unit_kind_code: str) -> tuple[UnitKind, PostalMode | None]:
    """Map federal ``Bezirksart`` on district rows to ``(kind, postal_mode)``."""
    if unit_kind_code == "5":
        return "postal", None
    return "ballot_box", "separate"


def total_kind_and_mode(
    unit_kind_code: str,
    *,
    ags: str,
    own_postal_ags: frozenset[str],
    peer_postal_ags: frozenset[str],
) -> tuple[UnitKind, PostalMode | None]:
    """Map federal ``Bezirksart`` on municipality-level rows to ``(kind, postal_mode)``."""
    if unit_kind_code == "5":
        return "postal", None
    if ags in own_postal_ags:
        return "total", "excluded"
    if ags in peer_postal_ags:
        return "total", "included"
    return "total", "excluded"


def row_to_unit(
    row: ParsedRow,
    *,
    kind: UnitKind,
    postal_mode: PostalMode | None,
    leitband: LeitbandIndex,
    extra_contests: tuple[UnitContestResult, ...] = (),
    source_ref_override: str | None = None,
) -> Unit:
    """Convert one parsed row (with optional paired contest results) into a ``Unit``."""
    printed_name = row.district_name or leitband.lookup_unit_name(
        row.row_key.ags, row.number, row.unit_kind_code
    )
    areas = leitband.build_areas(row.row_key, fallback_municipality_name=row.municipality_name)
    return Unit(
        area_key=row.row_key.area_key,
        number=row.number,
        printed_name=printed_name,
        kind=kind,
        postal_mode=postal_mode,
        source_ref=source_ref_override or row.source_ref,
        areas=areas,
        contests=(*row.contest_results, *extra_contests),
    )


def pair_tables(
    first: ParsedTable,
    second: ParsedTable,
    *,
    is_total: bool,
    leitband: LeitbandIndex,
    notes: list[ReadingNote],
) -> list[Unit]:
    """Pair first- and second-vote rows by key and occurrence order."""

    def make_key(r: ParsedRow) -> tuple[object, ...]:
        norm_bez = "5" if r.unit_kind_code == "5" else "0"
        return (r.row_key.pairing_key, r.number, norm_bez)

    second_buckets: dict[tuple[object, ...], list[ParsedRow]] = defaultdict(list)
    for srow in second.rows:
        second_buckets[make_key(srow)].append(srow)

    units: list[Unit] = []
    for frow in first.rows:
        notes.extend(frow.notes)
        bucket = second_buckets.get(make_key(frow))
        if bucket:
            srow = bucket.pop(0)
            notes.extend(srow.notes)
            combined_ref = f"{frow.source_ref}; {srow.source_ref}"
            if is_total:
                kind, mode = total_kind_and_mode(
                    frow.unit_kind_code,
                    ags=frow.row_key.ags,
                    own_postal_ags=first.has_postal_by_ags | second.has_postal_by_ags,
                    peer_postal_ags=frozenset(),
                )
            else:
                kind, mode = district_kind_and_mode(frow.unit_kind_code)
            if frow.district_name is None and srow.district_name is not None:
                frow = ParsedRow(
                    source_ref=frow.source_ref,
                    row_key=frow.row_key,
                    number=frow.number,
                    unit_kind_code=frow.unit_kind_code,
                    municipality_name=frow.municipality_name or srow.municipality_name,
                    district_name=srow.district_name,
                    contest_results=frow.contest_results,
                    notes=frow.notes,
                )
            units.append(
                row_to_unit(
                    frow,
                    kind=kind,
                    postal_mode=mode,
                    leitband=leitband,
                    extra_contests=srow.contest_results,
                    source_ref_override=combined_ref,
                )
            )
        else:
            notes.append(
                ReadingNote(
                    code="unpaired_contest_row",
                    message=(
                        f"Row in {first.member_name} has no matching row in {second.member_name}"
                    ),
                    source_ref=frow.source_ref,
                )
            )
            kind, mode = (
                total_kind_and_mode(
                    frow.unit_kind_code,
                    ags=frow.row_key.ags,
                    own_postal_ags=first.has_postal_by_ags,
                    peer_postal_ags=second.has_postal_by_ags,
                )
                if is_total
                else district_kind_and_mode(frow.unit_kind_code)
            )
            units.append(row_to_unit(frow, kind=kind, postal_mode=mode, leitband=leitband))

    for leftover in second_buckets.values():
        for srow in leftover:
            notes.extend(srow.notes)
            notes.append(
                ReadingNote(
                    code="unpaired_contest_row",
                    message=(
                        f"Row in {second.member_name} has no matching row in {first.member_name}"
                    ),
                    source_ref=srow.source_ref,
                )
            )
            kind, mode = (
                total_kind_and_mode(
                    srow.unit_kind_code,
                    ags=srow.row_key.ags,
                    own_postal_ags=second.has_postal_by_ags,
                    peer_postal_ags=first.has_postal_by_ags,
                )
                if is_total
                else district_kind_and_mode(srow.unit_kind_code)
            )
            units.append(row_to_unit(srow, kind=kind, postal_mode=mode, leitband=leitband))

    return units


def record_duplicate_unit_notes(units: list[Unit], notes: list[ReadingNote]) -> None:
    """Note repeated unit numbers within a municipality without renumbering anything."""
    by_area_number: dict[tuple[str, str], list[Unit]] = defaultdict(list)
    for unit in units:
        if unit.number:
            by_area_number[(unit.area_key, unit.number)].append(unit)
    for (area_key, number), group in by_area_number.items():
        if len(group) < 2:
            continue
        by_kind: dict[UnitKind, list[Unit]] = defaultdict(list)
        for u in group:
            by_kind[u.kind].append(u)
        if len(by_kind) > 1:
            refs = ", ".join(f"{u.kind} ({u.source_ref})" for u in group)
            notes.append(
                ReadingNote(
                    code="duplicate_unit_number_across_kinds",
                    message=(
                        f"Unit number {number!r} in {area_key} appears under multiple unit kinds: "
                        f"{refs}"
                    ),
                    source_ref=group[0].source_ref,
                )
            )
        for kind, kind_group in by_kind.items():
            if len(kind_group) > 1:
                refs = ", ".join(u.source_ref for u in kind_group)
                notes.append(
                    ReadingNote(
                        code="duplicate_unit_number",
                        message=(
                            f"Unit number {number!r} ({kind}) in {area_key} repeats "
                            f"{len(kind_group)} times: {refs}"
                        ),
                        source_ref=kind_group[0].source_ref,
                    )
                )
