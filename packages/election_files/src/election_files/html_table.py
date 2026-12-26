"""Reader for spreadsheet-exported single-area HTML election result tables.

Parses static HTML tables exported from spreadsheets (such as Excel 9 HTML
municipal election summary tables) using ``html_grid.extract_html_grid``
(stdlib ``html.parser`` only). Recomputes every printed share after the file's
own rounding and verifies every column sum against its printed total.
"""

from __future__ import annotations

import re
from pathlib import Path

from election_files.html_grid import ParsedHtmlRow, extract_html_grid
from election_files.local_common import (
    DEFAULT_LOCAL_LIMITS,
    LocalReaderLimits,
    check_option_vote_counts,
    check_share,
    classify_local_option_kind,
    decode_text_checked,
    infer_election_kind_and_year,
    infer_result_status_from_texts,
    is_municipality_key,
    normalize_area_label,
    parse_german_int,
    parse_german_share,
    parse_supplied_area_key,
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
_TOTAL_LABELS = frozenset({"gesamt", "insgesamt", "summe", "stimmen gesamt", "gesamtstimmen"})
_PUBLISHER_HINT_RE = re.compile(
    r"\b(?:kreis|landrat|wahlleiter|kreiswahlleiter|gemeinde\s+der|stadt|amt)\b",
    re.IGNORECASE,
)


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
        "could not locate an 'Anzahl'/'Stimmen' column header in HTML table",
    )


def _cell_at(row: ParsedHtmlRow, idx: int | None) -> str:
    if idx is None or idx >= len(row.cells):
        return ""
    return row.cells[idx].strip()


def _label_in_row(row: ParsedHtmlRow, votes_col: int) -> str:
    parts = [cell.strip() for cell in row.cells[:votes_col] if cell.strip()]
    return " ".join(parts)


def _find_area_heading(header_rows: tuple[ParsedHtmlRow, ...]) -> tuple[str | None, list[str]]:
    """Separate the printed municipality heading from other preamble texts."""
    candidates: list[str] = []
    all_texts: list[str] = []
    for row in header_rows:
        non_empty = [c.strip() for c in row.cells if c.strip()]
        all_texts.extend(non_empty)
        if len(non_empty) == 1:
            txt = non_empty[0]
            if not _PUBLISHER_HINT_RE.search(txt) and not re.search(
                r"\b(?:wahl|20\d{2}|19\d{2})\b", txt, re.IGNORECASE
            ):
                candidates.append(txt)
    return (candidates[-1] if candidates else None), all_texts


def _verify_totals_and_shares(
    *,
    filename: str,
    turnout_vals: dict[str, int],
    turnout_shares: list[tuple[str, str, int, int, str]],
    option_rows: list[tuple[int, str, int | None, str, int | None]],
    total_row: tuple[int, int, str, int | None] | None,
    notes: list[ReadingNote],
) -> None:
    """Verify turnout/option sums against printed totals and check printed shares."""
    voters = turnout_vals["voters"]
    invalid = turnout_vals.get("invalid")
    valid = turnout_vals.get("valid")
    if invalid is not None and valid is not None and invalid + valid != voters:
        raise refusal(
            "column_sum_mismatch",
            filename,
            f"invalid ({invalid}) + valid ({valid}) != voters ({voters})",
        )

    sum_option_votes = sum(item[2] for item in option_rows if item[2] is not None)
    if total_row is not None:
        tot_line, tot_votes, tot_share, tot_seats = total_row
        tot_ref = f"{filename}:line {tot_line}"
        if sum_option_votes != tot_votes:
            raise refusal(
                "column_sum_mismatch",
                tot_ref,
                f"sum of option votes ({sum_option_votes}) != printed total ({tot_votes})",
            )
        if valid is not None and tot_votes != valid:
            raise refusal(
                "column_sum_mismatch",
                tot_ref,
                f"printed total ({tot_votes}) != valid votes ({valid})",
            )
        if tot_seats is not None:
            sum_option_seats = sum(item[4] or 0 for item in option_rows)
            if sum_option_seats != tot_seats:
                raise refusal(
                    "column_sum_mismatch",
                    tot_ref,
                    f"sum of option seats ({sum_option_seats}) != printed total seats ({tot_seats})",
                )
        if tot_share:
            if valid:
                _, tot_dp = parse_german_share(tot_share, place=tot_ref)
                mismatch = check_share(
                    tot_share,
                    numerator=tot_votes,
                    denominator=valid,
                    decimal_places=tot_dp,
                    label="Gesamt",
                    source_ref=tot_ref,
                )
                if mismatch is not None:
                    notes.append(mismatch)
            else:
                notes.append(
                    ReadingNote(
                        code="source_remark",
                        message=(
                            f"Unchecked printed share (Gesamt): {tot_share!r} "
                            "(valid votes denominator unavailable)"
                        ),
                        source_ref=tot_ref,
                    )
                )
    elif valid is not None and sum_option_votes != valid:
        raise refusal(
            "column_sum_mismatch",
            filename,
            f"sum of option votes ({sum_option_votes}) != valid votes ({valid})",
        )

    for label, raw_share, num, den, ref in turnout_shares:
        _, dp = parse_german_share(raw_share, place=ref)
        mismatch = check_share(
            raw_share,
            numerator=num,
            denominator=den,
            decimal_places=dp,
            label=label,
            source_ref=ref,
        )
        if mismatch is not None:
            notes.append(mismatch)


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

    grid = extract_html_grid(text, filename=filename, limits=limits)
    rows = grid.rows
    if not rows:
        raise refusal("empty_html_table", filename, "no visible HTML table rows found")

    hdr_idx, votes_col, share_col, seats_col = _find_header_columns(rows, filename=filename)
    area_heading, preamble_texts = _find_area_heading(rows[:hdr_idx])
    title_text = " ".join(part for part in [grid.title_text, *preamble_texts] if part)

    if (
        area_name is not None
        and area_heading is not None
        and normalize_area_label(area_name) != normalize_area_label(area_heading)
    ):
        raise refusal(
            "area_name_mismatch",
            filename,
            f"caller area_name {area_name!r} disagrees with table heading {area_heading!r}",
        )

    el_kind, el_date, el_year = infer_election_kind_and_year(title_text, filename=filename)
    notes: list[ReadingNote] = []

    turnout_vals: dict[str, int] = {}
    turnout_shares: list[tuple[str, str, int, int, str]] = []
    option_rows: list[tuple[int, str, int | None, str, int | None]] = []
    total_row: tuple[int, int, str, int | None] | None = None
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
                continue

        label = _label_in_row(row, votes_col)
        votes_raw = _cell_at(row, votes_col)
        share_raw = _cell_at(row, share_col)
        seats_raw = _cell_at(row, seats_col)
        if not label and not votes_raw and not share_raw and not seats_raw:
            continue

        if total_row is not None:
            non_empty = " ".join(c.strip() for c in row.cells if c.strip())
            if non_empty:
                trailing_remarks.append((row.line, non_empty))
            continue

        low_label = label.lower()
        ref = f"{filename}:line {row.line}"
        if low_label in _TURNOUT_SHARE_LABELS and share_raw and not votes_raw:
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
            continue

        if low_label in _TOTAL_LABELS:
            if "%" in votes_raw:
                raise refusal(
                    "share_in_votes_column",
                    ref,
                    f"percentage {votes_raw!r} found in votes column for total row",
                )
            total_votes = parse_german_int(votes_raw, place=ref)
            total_seats = parse_german_int(seats_raw, place=ref) if seats_raw else None
            total_row = (row.line, total_votes, share_raw, total_seats)
            continue

        if not label and votes_raw:
            raise refusal(
                "unlabeled_vote_row",
                ref,
                "found vote count in HTML table row without a label",
                snippet=votes_raw,
            )

        if label and (votes_raw or seats_raw):
            if votes_raw and "%" in votes_raw:
                raise refusal(
                    "share_in_votes_column",
                    ref,
                    f"percentage {votes_raw!r} found in votes column for option {label!r}",
                )
            in_options = True
            votes_val = parse_german_int(votes_raw, place=ref) if votes_raw else None
            seats_val = parse_german_int(seats_raw, place=ref) if seats_raw else None
            option_rows.append((row.line, label, votes_val, share_raw, seats_val))
        elif share_raw:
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

    _verify_totals_and_shares(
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
    for r_line, r_text in [*grid.outside_text, *trailing_remarks]:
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

    total_unit = Unit(
        area_key=supplied_key,
        number="",
        printed_name=area_label,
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
