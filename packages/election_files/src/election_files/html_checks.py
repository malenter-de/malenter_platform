"""Preamble extraction, extra-column notes, and sum/share verification for HTML tables."""

from __future__ import annotations

import re

from election_files.html_grid import ParsedHtmlRow
from election_files.local_common import (
    check_share,
    parse_german_share,
    pure_status_from_text,
    refusal,
)
from election_files.reading import ReadingNote

_PUBLISHER_HINT_RE = re.compile(
    r"\b(?:kreis|landrat|wahlleiter|kreiswahlleiter|gemeinde\s+der|stadt|amt)\b",
    re.IGNORECASE,
)
_PREAMBLE_NON_AREA_RE = re.compile(
    r"(?:wahl|20\d{2}|19\d{2}|briefwahl|bezirk|stimmen|vorläufig|vorlaeufig|"
    r"endergebnis|endgültig|endgueltig|zwischenergebnis|hinweis|anmerkung|bemerkung|stand\s*:)|"
    r"^(?:ohne|inkl\.?|einschl\.?)\b",
    re.IGNORECASE,
)
_BARE_HTML_TITLE_RE = re.compile(
    r"(?:(?:gemeinde|kreis|kreistags|landtags|bundestags|europa|"
    r"b(?:ü|ue)rgermeister(?:in)?-?|bm-|landrats)wahl(?:en)?"
    r"(?:\s+(?:am\s+)?(?:\d{1,2}\.\s*(?:\d{1,2}\.|[A-Za-zÄÖÜäöüß]+)\s*\d{4}|\d{4}))?|"
    r"vorläufiges\s+endergebnis|endergebnis|endgültiges\s+ergebnis|zwischenergebnis)",
    re.IGNORECASE,
)


def find_html_area_heading(
    header_rows: tuple[ParsedHtmlRow, ...],
) -> tuple[str | None, list[str], list[tuple[int, str]]]:
    """Separate the printed municipality heading from other preamble texts and remarks."""
    candidates: list[str] = []
    all_texts: list[str] = []
    row_texts: list[tuple[int, list[str]]] = []
    for row in header_rows:
        non_empty = [c.strip() for c in row.cells if c.strip()]
        if not non_empty:
            continue
        all_texts.extend(non_empty)
        row_texts.append((row.line, non_empty))
        if len(non_empty) == 1:
            txt = non_empty[0]
            if not _PUBLISHER_HINT_RE.search(txt) and not _PREAMBLE_NON_AREA_RE.search(txt):
                candidates.append(txt)
    area_heading = candidates[0] if candidates else None
    preamble_remarks: list[tuple[int, str]] = []
    for line, cells in row_texts:
        for txt in cells:
            if (
                txt == area_heading
                or _BARE_HTML_TITLE_RE.fullmatch(txt)
                or pure_status_from_text(txt) != "unstated"
            ):
                continue
            preamble_remarks.append((line, txt))
    return area_heading, all_texts, preamble_remarks


def collect_extra_col_notes(
    row: ParsedHtmlRow,
    *,
    votes_col: int,
    share_col: int | None,
    seats_col: int | None,
    header_cells: tuple[str, ...],
    row_label: str,
    ref: str,
    notes: list[ReadingNote],
) -> None:
    """Emit a ``source_remark`` note for any non-empty cell in an extra table column."""
    known_cols = {votes_col, share_col, seats_col}
    for c_idx in range(votes_col + 1, len(row.cells)):
        if c_idx in known_cols:
            continue
        val = row.cells[c_idx].strip()
        if not val:
            continue
        col_hdr = header_cells[c_idx].strip() if c_idx < len(header_cells) else f"col {c_idx + 1}"
        notes.append(
            ReadingNote(
                code="source_remark",
                message=f"Extra table column ({col_hdr or f'col {c_idx + 1}'} / {row_label}): {val!r}",
                source_ref=ref,
            )
        )


def verify_html_totals_and_shares(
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
