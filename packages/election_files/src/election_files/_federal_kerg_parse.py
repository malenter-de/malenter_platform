"""Row extraction and arithmetic verification for Bundeswahlleiterin ``*_kerg.csv`` tables.

Delegates decoding, title parsing and strict header resolution to
:mod:`election_files._federal_kerg_header`, locates the unique row matching
``area_key``, parses integer counts and checks every contest's option sum
against printed valid votes. Knows no municipality, year, or party.
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass

from election_files._federal_kerg_header import (
    decode_kerg_csv_bytes,
    has_c1_or_replacement,
    is_second_header_row,
    parse_kerg_header,
    parse_kerg_preamble,
)
from election_files.reading import (
    Contest,
    ElectionFileError,
    ElectionMeta,
    Option,
    ReadingNote,
    ResultStatus,
)

_INT_RE = re.compile(r"^[0-9]+$")
_DASH_TOKENS = frozenset({"-", "–", "—"})


@dataclass(frozen=True)
class ParsedKergContest:
    """Checked counts for one contest on the selected area row."""

    contest: Contest
    entitled: int
    voters: int
    invalid: int
    valid: int
    votes: tuple[tuple[int, int], ...]


@dataclass(frozen=True)
class ParsedKergArea:
    """Complete parsed result for one area row inside a ``*_kerg.csv`` member."""

    election: ElectionMeta
    result_status: ResultStatus
    area_key: str
    area_name: str
    source_ref: str
    contests: tuple[ParsedKergContest, ...]
    notes: tuple[ReadingNote, ...]


def _parse_required_int(raw: str, *, column: str, source_ref: str) -> int:
    clean = raw.strip()
    if not clean or not _INT_RE.fullmatch(clean):
        raise ElectionFileError(
            f"{source_ref}: expected non-negative integer in column {column!r}, got {raw!r}"
        )
    return int(clean)


def _parse_optional_option_int(raw: str, *, column: str, source_ref: str) -> int | None:
    clean = raw.strip()
    if not clean or clean in _DASH_TOKENS:
        return None
    if not _INT_RE.fullmatch(clean):
        raise ElectionFileError(
            f"{source_ref}: expected non-negative integer in party column {column!r}, got {raw!r}"
        )
    return int(clean)


def parse_kerg_csv(
    raw: bytes,
    *,
    member_name: str,
    area_key: str = "999",
    encoding: str | None = None,
) -> ParsedKergArea:
    """Decode and parse one ``*_kerg.csv`` member and return verified counts for ``area_key``."""
    clean_area_key = area_key.strip()
    if not clean_area_key:
        raise ElectionFileError(f"{member_name!r}: area_key must be a non-empty string")

    text, _used_encoding = decode_kerg_csv_bytes(raw, member_name=member_name, encoding=encoding)
    stream = io.StringIO(text, newline="")
    reader = csv.reader(stream, delimiter=";")

    preamble_lines: list[str] = []
    h1: list[str] | None = None
    h2: list[str] | None = None
    pending_data: list[tuple[int, list[str]]] = []

    try:
        while True:
            start_line = reader.line_num + 1
            try:
                row = next(reader)
            except StopIteration:
                break
            if not row or not any(cell.strip() for cell in row):
                continue
            if row[0].strip().startswith("#"):
                preamble_lines.append(" ".join(c.strip() for c in row if c.strip()))
                continue
            h1 = row
            break

        if h1 is None:
            raise ElectionFileError(f"{member_name!r}: no column header row found")

        while True:
            start_line = reader.line_num + 1
            try:
                next_row = next(reader)
            except StopIteration:
                break
            if not next_row or not any(cell.strip() for cell in next_row):
                continue
            if is_second_header_row(h1, next_row):
                h2 = next_row
            else:
                pending_data.append((start_line, next_row))
            break

        all_rows = list(pending_data)
        while True:
            start_line = reader.line_num + 1
            try:
                data_row = next(reader)
            except StopIteration:
                break
            if data_row and any(cell.strip() for cell in data_row):
                all_rows.append((start_line, data_row))
    except csv.Error as exc:
        raise ElectionFileError(
            f"{member_name!r}: malformed CSV near line {reader.line_num + 1}: {exc}"
        ) from exc

    election_meta, result_status = parse_kerg_preamble(preamble_lines, member_name=member_name)
    layout = parse_kerg_header(h1, h2, member_name=member_name)

    matched = [
        (ln, row)
        for ln, row in all_rows
        if layout.key_index < len(row) and row[layout.key_index].strip() == clean_area_key
    ]
    if not matched:
        raise ElectionFileError(f"{member_name!r}: area key {clean_area_key!r} not found in table")
    if len(matched) > 1:
        lines_s = ", ".join(str(ln) for ln, _ in matched)
        raise ElectionFileError(
            f"{member_name!r}: area key {clean_area_key!r} appears {len(matched)} times "
            f"(lines {lines_s})"
        )

    line_no, row = matched[0]
    source_ref = f"{member_name}:line {line_no}"
    if len(row) < layout.width:
        raise ElectionFileError(
            f"{source_ref}: row has {len(row)} columns, expected at least {layout.width}"
        )
    for extra_idx in range(layout.width, len(row)):
        if row[extra_idx].strip():
            raise ElectionFileError(
                f"{source_ref}: unexpected data {row[extra_idx]!r} in unnamed column {extra_idx + 1}"
            )

    area_name = row[layout.name_index].strip()
    if not area_name:
        raise ElectionFileError(f"{source_ref}: area name is empty for area key {clean_area_key!r}")
    if has_c1_or_replacement(area_name):
        raise ElectionFileError(f"{source_ref}: area name {area_name!r} contains undecodable bytes")

    entitled = _parse_required_int(
        row[layout.entitled_index], column="Wahlberechtigte", source_ref=source_ref
    )
    voters = _parse_required_int(row[layout.voters_index], column="Wähler", source_ref=source_ref)

    parsed_contests: list[ParsedKergContest] = []
    notes: list[ReadingNote] = []
    for cl in layout.contests:
        invalid = _parse_required_int(
            row[cl.invalid_index], column=f"Ungültige ({cl.kind})", source_ref=source_ref
        )
        valid = _parse_required_int(
            row[cl.valid_index], column=f"Gültige ({cl.kind})", source_ref=source_ref
        )
        kept_options: list[Option] = []
        votes: list[tuple[int, int]] = []
        for ocol in cl.options:
            val = _parse_optional_option_int(
                row[ocol.column_index],
                column=ocol.option.source_column,
                source_ref=source_ref,
            )
            if val is None:
                continue
            pos = len(kept_options) + 1
            kept_options.append(
                Option(
                    position=pos,
                    kind=ocol.option.kind,
                    printed_name=ocol.option.printed_name,
                    printed_short=ocol.option.printed_short,
                    source_column=ocol.option.source_column,
                )
            )
            votes.append((pos, val))

        option_sum = sum(v for _, v in votes)
        if option_sum != valid:
            raise ElectionFileError(
                f"{source_ref}: {cl.kind} option votes add up to {option_sum}, "
                f"expected valid votes {valid}"
            )
        if invalid + valid != voters:
            diff = (invalid + valid) - voters
            notes.append(
                ReadingNote(
                    code="ballots_voters_mismatch",
                    message=(
                        f"{cl.kind}: invalid ({invalid}) + valid ({valid}) differs from "
                        f"voters ({voters}) by {diff:+d}"
                    ),
                    source_ref=source_ref,
                    amount=diff,
                    contest=cl.kind,
                )
            )
        parsed_contests.append(
            ParsedKergContest(
                contest=Contest(kind=cl.kind, position=cl.position, options=tuple(kept_options)),
                entitled=entitled,
                voters=voters,
                invalid=invalid,
                valid=valid,
                votes=tuple(votes),
            )
        )

    return ParsedKergArea(
        election=election_meta,
        result_status=result_status,
        area_key=clean_area_key,
        area_name=area_name,
        source_ref=source_ref,
        contests=tuple(parsed_contests),
        notes=tuple(notes),
    )


__all__ = [
    "ParsedKergArea",
    "ParsedKergContest",
    "parse_kerg_csv",
]
