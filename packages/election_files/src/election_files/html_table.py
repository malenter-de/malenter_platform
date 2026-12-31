"""Reader for spreadsheet-exported single-area HTML election result tables.

Parses static HTML tables exported from spreadsheets (such as Excel 9 HTML
municipal election summary tables) using ``html_grid.extract_html_grid``
(stdlib ``html.parser`` only). Recomputes every printed share after the file's
own rounding and verifies every column sum against its printed total.
"""

from __future__ import annotations

import re
from functools import partial
from pathlib import Path

from election_files.html_checks import (
    collect_extra_col_notes,
    find_html_area_heading,
    verify_html_totals_and_shares,
)
from election_files.html_grid import ParsedHtmlRow, extract_html_grid
from election_files.local_common import (
    DEFAULT_LOCAL_LIMITS,
    LocalReaderLimits,
    check_option_vote_counts,
    check_share,
    classify_local_option_kind,
    decode_text_checked,
    has_turnout_or_total_word,
    infer_election_kind_and_year,
    infer_result_status_from_texts,
    is_municipality_key,
    is_total_row_label,
    parse_german_int,
    parse_german_share,
    parse_supplied_area_key,
    pure_status_from_text,
    read_bounded_bytes,
    refusal,
)
from election_files.reading import (
    AreaRef,
    Contest,
    DocumentMeta,
    ElectionMeta,
    Option,
    OptionSeat,
    OptionVote,
    PostalMode,
    Reading,
    ReadingNote,
    SeatAllocation,
    Turnout,
    Unit,
    UnitContestResult,
    format_reader,
)

_TABLE_TAG_RE = re.compile(r"<table\b", re.IGNORECASE)
_PCWAHL_MARKER_RE = re.compile(r"\b(?:var\s+)?(?:beznamen|pnamen|banz)\s*=", re.IGNORECASE)

_TURNOUT_LABELS: dict[str, str] = {
    "wahlberechtigte": "entitled",
    "wahlberechtigt": "entitled",
    "wähler/-innen": "voters",
    "wählerinnen und wähler": "voters",
    "wähler": "voters",
    "wählende": "voters",
    "ungültig": "invalid",
    "ungültige": "invalid",
    "ungültige stimmen": "invalid",
    "gültig": "valid",
    "gültige": "valid",
    "gültige stimmen": "valid",
    "briefwähler": "voters_postal",
    "briefwähler/-innen": "voters_postal",
    "darunter briefwähler": "voters_postal",
}
_TURNOUT_SHARE_LABELS = frozenset({"wahlbeteiligung", "beteiligung"})


def is_html_election_table(text: str) -> bool:
    """Return True if ``text`` looks like a static HTML election result table."""
    if _PCWAHL_MARKER_RE.search(text):
        return False
    if not _TABLE_TAG_RE.search(text):
        return False
    low = text.lower()
    return "wahlberechtigte" in low and ("anzahl" in low or "gültig" in low or "gueltig" in low)


def _find_header_columns(
    rows: tuple[ParsedHtmlRow, ...], *, filename: str
) -> tuple[int, int, int | None, int | None]:
    """Return ``(header_row_idx, votes_col, share_col, seats_col)``."""
    for r_idx, row in enumerate(rows):
        votes_col: int | None = None
        share_col: int | None = None
        seats_col: int | None = None
        for c_idx, cell in enumerate(row.cells):
            low = cell.strip().lower()
            if low in ("anzahl", "stimmen", "stimmen absolut"):
                votes_col = c_idx
            elif low in ("in %", "%", "anteil in %", "prozent"):
                share_col = c_idx
            elif low == "sitze":
                seats_col = c_idx
        if votes_col is not None:
            return r_idx, votes_col, share_col, seats_col
    raise refusal(
        "missing_table_header",
        filename,
        f"file {filename!r} does not fit format 'html_table': "
        "could not locate an 'Anzahl'/'Stimmen' column header in HTML table",
    )


def _cell_at(row: ParsedHtmlRow, idx: int | None) -> str:
    if idx is None or idx >= len(row.cells):
        return ""
    return row.cells[idx].strip()


def _label_in_row(row: ParsedHtmlRow, votes_col: int) -> str:
    parts = [cell.strip() for cell in row.cells[:votes_col] if cell.strip()]
    return " ".join(parts)


@format_reader("html_table")
def read_html_table(
    path: Path,
    *,
    key: str | None = None,
    area_name: str | None = None,
    publisher_url: str | None = None,
    limits: LocalReaderLimits = DEFAULT_LOCAL_LIMITS,
) -> Reading:
    """Read a spreadsheet-exported single-area HTML election table.

    Args:
        path: Path to the HTML table file.
        key: Caller-supplied regional key (mandatory; HTML tables carry no ARS).
        area_name: Optional area name to verify against the table's heading.
        publisher_url: Optional publisher URL for ``document.publisher_url``.
        limits: Pre-parse and parse-time safety limits.

    Returns:
        Neutral ``Reading`` with ``units=()`` and one ``total`` entry in
        ``printed_totals`` (``area_key_source="supplied"``).
    """
    raw, sha256 = read_bounded_bytes(path, limits=limits)
    filename = path.name
    supplied_key = parse_supplied_area_key(key, filename=filename)
    text = decode_text_checked(raw, filename=filename, limits=limits)

    from election_files.pcwahl_extract import is_pcwahl_html

    if is_pcwahl_html(text):
        raise refusal(
            "wrong_format",
            filename,
            f"file {filename!r} does not fit format 'html_table' (contains PC-Wahl arrays; expected 'pcwahl_html')",
        )
    grid = extract_html_grid(text, filename=filename, limits=limits)
    rows = grid.rows
    if not rows:
        raise refusal(
            "empty_html_table",
            filename,
            f"file {filename!r} does not fit format 'html_table': no visible HTML table rows found",
        )

    hdr_idx, votes_col, share_col, seats_col = _find_header_columns(rows, filename=filename)
    area_heading, preamble_texts, preamble_remarks = find_html_area_heading(
        rows[:hdr_idx], area_name=area_name, filename=filename
    )
    hdr_row = rows[hdr_idx]
    for c_idx, cell in enumerate(hdr_row.cells):
        cell_txt = cell.strip()
        if not cell_txt or c_idx in (votes_col, share_col, seats_col):
            continue
        preamble_texts.append(cell_txt)
        if pure_status_from_text(cell_txt) == "unstated":
            preamble_remarks.append((hdr_row.line, cell_txt))
    title_text = " ".join(part for part in [grid.title_text, *preamble_texts] if part)

    el_kind, el_date, el_year = infer_election_kind_and_year(title_text, filename=filename)
    notes: list[ReadingNote] = []

    turnout_vals: dict[str, int] = {}
    turnout_shares: list[tuple[str, str, int, int, str]] = []
    option_rows: list[tuple[int, str, int | None, str, int | None]] = []
    total_row: tuple[int, int, str, int | None] | None = None
    total_row_label: str | None = None
    in_options = False
    trailing_remarks: list[tuple[int, str]] = []

    for row in rows[hdr_idx + 1 :]:
        if seats_col is None:
            found_sitze = False
            for c_idx, cell in enumerate(row.cells):
                if cell.strip().lower() == "sitze":
                    seats_col = c_idx
                    in_options = True
                    found_sitze = True
                    break
            if found_sitze and not _label_in_row(row, votes_col):
                notes.extend(
                    ReadingNote(
                        code="source_remark",
                        message=f"Text beside the seats heading: {cell.strip()!r}",
                        source_ref=f"{filename}:line {row.line}",
                    )
                    for c_idx, cell in enumerate(row.cells)
                    if cell.strip() and c_idx != seats_col
                )
                continue

        label = _label_in_row(row, votes_col)
        votes_raw = _cell_at(row, votes_col)
        share_raw = _cell_at(row, share_col)
        seats_raw = _cell_at(row, seats_col)
        if not any(c.strip() for c in row.cells):
            continue

        if total_row is not None:
            non_empty = " ".join(c.strip() for c in row.cells if c.strip())
            if non_empty:
                trailing_remarks.append((row.line, non_empty))
            continue

        low_label = label.rstrip(":").strip().lower()
        ref = f"{filename}:line {row.line}"
        note_extra_cells = partial(
            collect_extra_col_notes,
            row,
            votes_col=votes_col,
            share_col=share_col,
            seats_col=seats_col,
            header_cells=hdr_row.cells,
            ref=ref,
            notes=notes,
        )
        if low_label in _TURNOUT_SHARE_LABELS and share_raw and not votes_raw:
            note_extra_cells(row_label=label)
            if "voters" in turnout_vals and "entitled" in turnout_vals:
                turnout_shares.append(
                    (label, share_raw, turnout_vals["voters"], turnout_vals["entitled"], ref)
                )
            else:
                notes.append(
                    ReadingNote(
                        code="source_remark",
                        message=(
                            f"Unchecked printed share ({label}): {share_raw!r} "
                            "(missing voters/entitled denominator)"
                        ),
                        source_ref=ref,
                    )
                )
            continue

        if low_label in _TURNOUT_LABELS and not in_options:
            field = _TURNOUT_LABELS[low_label]
            if "%" in votes_raw:
                raise refusal(
                    "share_in_votes_column",
                    ref,
                    f"percentage {votes_raw!r} found in votes column for {label!r}",
                )
            val = parse_german_int(votes_raw, place=ref)
            if val < 0:
                raise refusal(
                    "negative_turnout_count",
                    ref,
                    f"turnout count for {label!r} must be >= 0, got {val}",
                )
            if field in turnout_vals and turnout_vals[field] != val:
                raise refusal(
                    "duplicate_turnout_row",
                    ref,
                    f"conflicting duplicate {label!r} row: {val} disagrees with {turnout_vals[field]}",
                )
            turnout_vals[field] = val
            if share_raw:
                if field == "voters" and "entitled" in turnout_vals:
                    turnout_shares.append((label, share_raw, val, turnout_vals["entitled"], ref))
                elif field in ("invalid", "valid", "voters_postal") and "voters" in turnout_vals:
                    turnout_shares.append((label, share_raw, val, turnout_vals["voters"], ref))
                elif field == "entitled" and val > 0:
                    turnout_shares.append((label, share_raw, val, val, ref))
                else:
                    notes.append(
                        ReadingNote(
                            code="source_remark",
                            message=(
                                f"Unchecked printed share ({label}): {share_raw!r} "
                                "(denominator unavailable)"
                            ),
                            source_ref=ref,
                        )
                    )
            if field == "valid":
                in_options = True
            note_extra_cells(row_label=label)
            continue

        if is_total_row_label(label):
            if not in_options:
                raise refusal(
                    "unknown_turnout_row",
                    ref,
                    f"total row {label!r} appeared before valid-votes row",
                )
            if "%" in votes_raw:
                raise refusal(
                    "share_in_votes_column",
                    ref,
                    f"percentage {votes_raw!r} found in votes column for total row",
                )
            total_votes = parse_german_int(votes_raw, place=ref)
            total_seats = parse_german_int(seats_raw, place=ref) if seats_raw else None
            if total_seats is not None and total_seats < 0:
                raise refusal(
                    "negative_seat_count",
                    ref,
                    f"total seats must be >= 0, got {total_seats}",
                )
            total_row = (row.line, total_votes, share_raw, total_seats)
            total_row_label = label
            note_extra_cells(row_label=label)
            continue

        if not label and (votes_raw or seats_raw):
            raise refusal(
                "unlabeled_vote_row",
                ref,
                "found vote or seat count in HTML table row without a label",
                snippet=votes_raw or seats_raw,
            )

        if label and (votes_raw or seats_raw):
            if not in_options:
                raise refusal(
                    "unknown_turnout_row",
                    ref,
                    f"unrecognized row before valid-votes row: {label!r}",
                )
            if has_turnout_or_total_word(label):
                raise refusal(
                    "unexpected_turnout_or_total_row",
                    ref,
                    f"unexpected turnout or total label after valid-votes row: {label!r}",
                )
            if votes_raw and "%" in votes_raw:
                raise refusal(
                    "share_in_votes_column",
                    ref,
                    f"percentage {votes_raw!r} found in votes column for option {label!r}",
                )
            votes_val = parse_german_int(votes_raw, place=ref) if votes_raw else None
            seats_val = parse_german_int(seats_raw, place=ref) if seats_raw else None
            if seats_val is not None and seats_val < 0:
                raise refusal(
                    "negative_seat_count",
                    ref,
                    f"seat count for {label!r} must be >= 0, got {seats_val}",
                )
            option_rows.append((row.line, label, votes_val, share_raw, seats_val))
            note_extra_cells(row_label=label)
        else:
            if share_raw:
                notes.append(
                    ReadingNote(
                        code="source_remark",
                        message=(
                            f"Unchecked printed share ({label or 'unlabeled row'}): "
                            f"{share_raw!r} (count cell is empty)"
                        ),
                        source_ref=ref,
                    )
                )
            elif label:
                trailing_remarks.append((row.line, label))
            note_extra_cells(row_label=label or f"row {row.line}")

    if not option_rows:
        raise refusal("no_options_found", filename, "no option vote rows found in HTML table")
    if "entitled" not in turnout_vals or "voters" not in turnout_vals:
        raise refusal(
            "missing_turnout_rows",
            filename,
            "HTML table is missing required Wahlberechtigte or Wähler rows",
        )

    status_sources: list[tuple[str, str]] = []
    if grid.title_text:
        status_sources.append((filename, grid.title_text))
    status_sources.extend((f"{filename}:line {ln}", txt) for ln, txt in grid.outside_text)
    status_sources.extend((filename, txt) for txt in preamble_texts)
    status_sources.extend((f"{filename}:line {ln}", txt) for ln, txt in trailing_remarks)
    result_status, status_notes = infer_result_status_from_texts(
        status_sources, default_ref=filename
    )
    notes.extend(status_notes)

    verify_html_totals_and_shares(
        filename=filename,
        turnout_vals=turnout_vals,
        turnout_shares=turnout_shares,
        option_rows=option_rows,
        total_row=total_row,
        notes=notes,
    )

    valid = turnout_vals.get("valid")
    share_denom = (
        valid if valid is not None else sum(item[2] for item in option_rows if item[2] is not None)
    )
    options: list[Option] = []
    votes_list: list[OptionVote] = []
    seat_options: list[OptionSeat] = []
    for idx, (row_line, label, votes_val, share_raw, seats_val) in enumerate(option_rows, start=1):
        ref = f"{filename}:line {row_line}"
        options.append(
            Option(
                position=idx,
                kind=classify_local_option_kind(label, election_kind=el_kind),
                printed_name=label,
                printed_short=label,
                source_column=f"row {row_line}: {label}",
            )
        )
        if votes_val is not None:
            votes_list.append(OptionVote(option_position=idx, votes=votes_val))
            if votes_val < 0:
                notes.append(
                    ReadingNote(
                        code="negative_vote_count",
                        message=f"Source printed negative vote count {votes_val} for option {label!r}",
                        source_ref=ref,
                        amount=votes_val,
                        contest="single",
                    )
                )
        if share_raw:
            if votes_val is not None and share_denom > 0:
                _, dp = parse_german_share(share_raw, place=ref)
                mismatch = check_share(
                    share_raw,
                    numerator=votes_val,
                    denominator=share_denom,
                    decimal_places=dp,
                    label=label,
                    source_ref=ref,
                )
                if mismatch is not None:
                    notes.append(mismatch)
            else:
                notes.append(
                    ReadingNote(
                        code="source_remark",
                        message=(
                            f"Unchecked printed share ({label}): {share_raw!r} "
                            "(count cell is empty)"
                        ),
                        source_ref=ref,
                    )
                )
        if seats_val is not None:
            seat_options.append(OptionSeat(option_position=idx, seats=seats_val))

    seat_alloc: SeatAllocation | None = None
    if seat_options or (total_row is not None and total_row[3] is not None):
        seat_alloc = SeatAllocation(
            regular=None,
            awarded=total_row[3] if total_row is not None else None,
            options=tuple(seat_options),
        )

    total_source_ref = f"{filename}:line {rows[hdr_idx].line}"
    check_option_vote_counts(
        [(label, votes_val) for _, label, votes_val, _, _ in option_rows if votes_val is not None],
        voters=turnout_vals["voters"],
        source_ref=total_source_ref,
        notes=notes,
        check_negative=False,
    )
    voters_postal = turnout_vals.get("voters_postal")
    postal_mode: PostalMode | None
    if voters_postal is not None:
        postal_mode = "included"
    else:
        postal_mode = None
        notes.append(
            ReadingNote(
                code="postal_mode_unstated",
                message=f"File does not state postal-vote coverage for total unit in {filename}",
                source_ref=total_source_ref,
            )
        )

    notes.append(
        ReadingNote(
            code="source_remark",
            message=(
                f"Area key supplied: {supplied_key!r} was supplied by the caller; "
                f"{filename} carries no regional key."
            ),
            source_ref=filename,
        )
    )
    if area_name is not None:
        notes.append(
            ReadingNote(
                code="source_remark",
                message=f"Area name supplied: {area_name!r} was supplied by the caller.",
                source_ref=filename,
            )
        )
    for s_line, href in grid.external_stylesheets:
        notes.append(
            ReadingNote(
                code="source_remark",
                message=(
                    f"External stylesheet not loaded ({href!r}): CSS visibility rules "
                    "defined outside this file are not evaluated."
                ),
                source_ref=f"{filename}:line {s_line}",
            )
        )
    for r_line, r_text in [*grid.outside_text, *preamble_remarks, *trailing_remarks]:
        notes.append(
            ReadingNote(
                code="source_remark",
                message=r_text,
                source_ref=f"{filename}:line {r_line}",
            )
        )

    area_label = area_heading or area_name
    area_refs: list[AreaRef] = []
    if is_municipality_key(supplied_key):
        area_refs.append(AreaRef("municipality", supplied_key, area_label))
    elif len(supplied_key) == 5:
        area_refs.append(AreaRef("district", supplied_key, area_label))
    elif len(supplied_key) == 2:
        area_refs.append(AreaRef("state", supplied_key, area_label))

    printed_total_name = area_heading or total_row_label
    total_unit = Unit(
        area_key=supplied_key,
        number="",
        printed_name=printed_total_name,
        kind="total",
        postal_mode=postal_mode,
        source_ref=f"{filename}:line {rows[hdr_idx].line}",
        areas=tuple(area_refs),
        contests=(
            UnitContestResult(
                contest_kind="single",
                contest_position=1,
                turnout=Turnout(
                    entitled=turnout_vals["entitled"],
                    voters=turnout_vals["voters"],
                    voters_postal=voters_postal,
                    invalid=turnout_vals.get("invalid"),
                    valid=valid,
                ),
                votes=tuple(votes_list),
                seats=seat_alloc,
            ),
        ),
        area_key_source="supplied",
    )

    return Reading(
        document=DocumentMeta(sha256=sha256, filename=filename, publisher_url=publisher_url),
        election=ElectionMeta(kind=el_kind, election_date=el_date, year=el_year),
        result_status=result_status,
        contests=(Contest(kind="single", position=1, options=tuple(options)),),
        units=(),
        printed_totals=(total_unit,),
        notes=tuple(notes),
    )
