"""Position-based reader for local PDF election result tables.

Supports both gridded multi-page tables with paired votes and ``in %`` rows
and ungridded tables with inline turnout shares and side summary charts.
Position determines each column; any cell straddling or sitting between two
columns refuses the file. Every printed share is recomputed and compared after
the table's own rounding, every column sum is verified against the printed
total row, side boxes outside the main table are never read as rows, and all
non-table remarks are preserved as notes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from election_files.local_common import (
    DEFAULT_LOCAL_LIMITS,
    LocalReaderLimits,
    check_share,
    classify_local_option_kind,
    infer_election_kind_and_year,
    infer_result_status,
    is_municipality_key,
    parse_german_int,
    parse_german_share,
    parse_supplied_area_key,
    refusal,
)
from election_files.pdf_columns import (
    PdfColumn,
    PdfTableLayout,
    assign_row_words,
    detect_table_layout,
)
from election_files.pdf_extract import PdfPageGeometry, extract_pdf_geometry
from election_files.reading import (
    AreaRef,
    Contest,
    DocumentMeta,
    ElectionMeta,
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

_TOTAL_LABEL_RE = re.compile(r"^(?:gesamt|gesamtstimmen|insgesamt|summe)\b", re.IGNORECASE)
_SHARE_LABEL_RE = re.compile(r"^(?:in\s*%|%)$", re.IGNORECASE)


@dataclass
class _ParsedTableRow:
    """One parsed numeric data or total row from a PDF election table."""

    is_total: bool
    source_ref: str
    number: str
    name: str
    ints: dict[int, int]  # col_index -> integer value
    inline_shares: dict[int, str]  # col_index -> raw share text
    paired_shares: dict[int, str]  # col_index -> raw share text from following 'in %' row
    paired_share_ref: str | None = None


def _parse_numeric_cells(
    col_map: dict[int, list[str]],
    columns: tuple[PdfColumn, ...],
    *,
    filename: str,
    ref: str,
) -> tuple[dict[int, int], dict[int, str]]:
    """Parse integer and inline-share cells for a data or total row."""
    ints: dict[int, int] = {}
    inline_shares: dict[int, str] = {}
    for col in columns:
        if col.role in ("number", "name"):
            continue
        raw = " ".join(col_map.get(col.index, ())).strip()
        if not raw:
            continue
        if col.role == "turnout_share":
            inline_shares[col.index] = raw
        else:
            if "%" in raw:
                raise refusal(
                    "share_in_votes_column",
                    ref,
                    f"percentage {raw!r} found in count column {col.heading!r}",
                )
            ints[col.index] = parse_german_int(raw, place=ref)
    return ints, inline_shares


def _check_row_identities(
    row: _ParsedTableRow,
    role_to_col: dict[str, int],
    option_cols: list[PdfColumn],
    *,
    filename: str,
) -> None:
    """Verify per-row turnout and option-vote sum identities."""
    voters_idx = role_to_col.get("voters")
    invalid_idx = role_to_col.get("invalid")
    valid_idx = role_to_col.get("valid")
    voters = row.ints.get(voters_idx) if voters_idx is not None else None
    invalid = row.ints.get(invalid_idx) if invalid_idx is not None else None
    valid = row.ints.get(valid_idx) if valid_idx is not None else None

    if (
        voters is not None
        and invalid is not None
        and valid is not None
        and invalid + valid != voters
    ):
        raise refusal(
            "column_sum_mismatch",
            row.source_ref,
            f"invalid ({invalid}) + valid ({valid}) != voters ({voters}) in {filename}",
        )
    if valid is not None and option_cols:
        opt_sum = sum(row.ints.get(c.index, 0) for c in option_cols)
        if opt_sum != valid:
            raise refusal(
                "column_sum_mismatch",
                row.source_ref,
                f"sum of option votes ({opt_sum}) != valid votes ({valid})",
            )


def _verify_column_sums(
    data_rows: list[_ParsedTableRow],
    total_row: _ParsedTableRow,
    columns: tuple[PdfColumn, ...],
) -> None:
    """Verify that every numeric column sums across ``data_rows`` to ``total_row``."""
    for col in columns:
        if col.role in ("number", "name", "turnout_share"):
            continue
        if col.index not in total_row.ints:
            continue
        expected = total_row.ints[col.index]
        actual = sum(r.ints.get(col.index, 0) for r in data_rows)
        if actual != expected:
            raise refusal(
                "column_sum_mismatch",
                total_row.source_ref,
                f"column {col.heading!r} sums to {actual}, printed total is {expected}",
            )


def _verify_row_shares(
    rows: list[_ParsedTableRow],
    columns: tuple[PdfColumn, ...],
    role_to_col: dict[str, int],
    notes: list[ReadingNote],
) -> None:
    """Recompute and compare every printed share at the table's decimal precision."""
    max_dp = 0
    for row in rows:
        for raw_sh in (*row.inline_shares.values(), *row.paired_shares.values()):
            _, dp = parse_german_share(raw_sh, place=row.paired_share_ref or row.source_ref)
            if dp > max_dp:
                max_dp = dp

    ent_idx = role_to_col.get("entitled")
    vot_idx = role_to_col.get("voters")
    val_idx = role_to_col.get("valid")

    for row in rows:
        entitled = row.ints.get(ent_idx) if ent_idx is not None else None
        voters = row.ints.get(vot_idx) if vot_idx is not None else None
        valid = row.ints.get(val_idx) if val_idx is not None else None

        for c_idx, raw_sh in row.inline_shares.items():
            col = columns[c_idx]
            if col.role == "turnout_share" and entitled and voters is not None:
                mismatch = check_share(
                    raw_sh,
                    numerator=voters,
                    denominator=entitled,
                    decimal_places=max_dp,
                    label=f"{row.name or row.number or 'Gesamt'} ({col.heading})",
                    source_ref=row.source_ref,
                )
                if mismatch is not None:
                    notes.append(mismatch)

        share_ref = row.paired_share_ref or row.source_ref
        for c_idx, raw_sh in row.paired_shares.items():
            col = columns[c_idx]
            num = row.ints.get(c_idx)
            if num is None:
                continue
            den: int | None = None
            if col.role in (
                "entitled_without_card",
                "entitled_with_card",
                "entitled_added",
                "voters",
            ):
                den = entitled
            elif col.role in (
                "voters_without_card_plus_postal",
                "voters_without_card",
                "voters_ballot_box_with_card",
                "voters_postal",
                "invalid",
                "valid",
            ):
                den = voters
            elif col.role == "option":
                den = valid
            if den and den > 0:
                mismatch = check_share(
                    raw_sh,
                    numerator=num,
                    denominator=den,
                    decimal_places=max_dp,
                    label=f"{row.name or row.number or 'Gesamt'} ({col.option_name or col.heading})",
                    source_ref=share_ref,
                )
                if mismatch is not None:
                    notes.append(mismatch)


def _build_unit(
    row: _ParsedTableRow,
    *,
    supplied_key: str,
    area_name: str | None,
    role_to_col: dict[str, int],
    option_cols: list[PdfColumn],
    has_combined_postal_col: bool,
    has_separate_postal_unit: bool,
    notes: list[ReadingNote],
) -> Unit:
    """Convert one parsed PDF table row into a ``Unit``."""

    def get(role: str) -> int | None:
        return row.ints.get(role_to_col[role]) if role in role_to_col else None

    entitled = get("entitled")
    voters = get("voters")
    voters_postal = get("voters_postal")

    kind: UnitKind
    if row.is_total:
        kind = "total"
    elif entitled == 0:
        kind = "postal"
    else:
        kind = "ballot_box"

    postal_mode: PostalMode | None
    if kind == "postal":
        postal_mode = None
    elif has_combined_postal_col or voters_postal is not None:
        postal_mode = "included"
    elif voters is not None and entitled is not None and voters > entitled:
        postal_mode = None
        notes.append(
            ReadingNote(
                code="collects_other_postal_votes",
                message=f"Unit {row.name or row.number!r} has voters ({voters}) > entitled ({entitled})",
                source_ref=row.source_ref,
            )
        )
    elif has_separate_postal_unit:
        postal_mode = "included" if kind == "total" else "separate"
    else:
        postal_mode = None
        notes.append(
            ReadingNote(
                code="postal_mode_unstated",
                message=f"File does not state postal-vote coverage for unit {row.name or row.number or 'Gesamt'!r}",
                source_ref=row.source_ref,
            )
        )

    turnout = Turnout(
        entitled=entitled,
        entitled_without_card=get("entitled_without_card"),
        entitled_with_card=get("entitled_with_card"),
        entitled_added=get("entitled_added"),
        voters=voters,
        voters_without_card=get("voters_without_card"),
        voters_ballot_box_with_card=get("voters_ballot_box_with_card"),
        voters_postal=voters_postal,
        invalid=get("invalid"),
        valid=get("valid"),
    )
    votes = tuple(
        OptionVote(option_position=idx + 1, votes=row.ints[c.index])
        for idx, c in enumerate(option_cols)
        if c.index in row.ints
    )

    area_refs: list[AreaRef] = []
    if is_municipality_key(supplied_key):
        area_refs.append(AreaRef("municipality", supplied_key, area_name))
    elif len(supplied_key) == 5:
        area_refs.append(AreaRef("district", supplied_key, area_name))
    elif len(supplied_key) == 2:
        area_refs.append(AreaRef("state", supplied_key, area_name))

    printed_name = (area_name or row.name) if row.is_total else (row.name or None)
    return Unit(
        area_key=supplied_key,
        number="" if row.is_total else row.number,
        printed_name=printed_name,
        kind=kind,
        postal_mode=postal_mode,
        source_ref=row.source_ref,
        areas=tuple(area_refs),
        contests=(
            UnitContestResult(
                contest_kind="single",
                contest_position=1,
                turnout=turnout,
                votes=votes,
            ),
        ),
        area_key_source="supplied",
    )


def _extract_rows_from_pages(
    pages_geom: tuple[PdfPageGeometry, ...],
    layout: PdfTableLayout,
    *,
    filename: str,
) -> tuple[
    list[str],
    list[_ParsedTableRow],
    _ParsedTableRow | None,
    list[tuple[str, str]],
    list[tuple[str, str]],
]:
    """Walk all PDF pages and return preamble, data rows, total row, side texts, remarks."""
    preamble: list[str] = []
    data_rows: list[_ParsedTableRow] = []
    total_row: _ParsedTableRow | None = None
    side_texts: list[tuple[str, str]] = []
    remarks: list[tuple[str, str]] = []
    last_row: _ParsedTableRow | None = None

    num_col = next((c.index for c in layout.columns if c.role == "number"), None)
    name_col = next((c.index for c in layout.columns if c.role == "name"), None)
    first_hdr_idx = layout.header_line_indices[0]
    hdr_set = set(layout.header_line_indices)

    for page in pages_geom:
        for l_idx, line in enumerate(page.lines):
            ref = f"{filename}:page {page.page}:y={line.y0:.1f}"
            if page.page == 1 and l_idx < first_hdr_idx:
                preamble.append(line.text)
                continue
            if page.page == 1 and l_idx in hdr_set:
                continue
            if page.page > 1 and line.text in layout.header_signatures:
                continue

            # Once the printed total row has been read (and any immediate 'in %' row
            # attached to it), remaining lines are free-form remarks/footnotes rather
            # than column-aligned table cells.
            if total_row is not None:
                is_total_share = (
                    not total_row.paired_shares
                    and bool(line.words)
                    and bool(
                        _SHARE_LABEL_RE.match(
                            " ".join(
                                w.text for w in line.words if w.x1 <= layout.first_numeric_x0 + 2.0
                            ).strip()
                        )
                    )
                )
                if not is_total_share:
                    remarks.append((ref, line.text))
                    continue

            left_text, col_map, outside = assign_row_words(line, layout, filename=filename)
            if outside:
                side_texts.append((ref, " ".join(outside)))
            if not col_map and not left_text:
                continue

            if _SHARE_LABEL_RE.match(left_text):
                if last_row is None:
                    raise refusal(
                        "orphan_share_row",
                        ref,
                        "found 'in %' share row without a preceding data or total row",
                    )
                for col in layout.columns:
                    if col.role in ("number", "name"):
                        continue
                    raw_sh = " ".join(col_map.get(col.index, ())).strip()
                    if raw_sh:
                        last_row.paired_shares[col.index] = raw_sh
                last_row.paired_share_ref = ref
                continue

            has_numeric_cols = any(
                col.index in col_map for col in layout.columns if col.role not in ("number", "name")
            )
            if not has_numeric_cols:
                row_text = " ".join(
                    part
                    for part in (left_text, *(w for ws in col_map.values() for w in ws))
                    if part
                ).strip()
                if row_text:
                    remarks.append((ref, row_text))
                continue

            ints, inline_shares = _parse_numeric_cells(
                col_map, layout.columns, filename=filename, ref=ref
            )
            is_total = bool(_TOTAL_LABEL_RE.match(left_text))
            number_val = (
                ""
                if is_total
                else " ".join(col_map.get(num_col, ()))
                if num_col is not None
                else ""
            )
            name_val = (
                left_text
                if is_total
                else " ".join(col_map.get(name_col, ()))
                if name_col is not None
                else ""
            )
            parsed = _ParsedTableRow(
                is_total=is_total,
                source_ref=ref,
                number=number_val.strip(),
                name=name_val.strip(),
                ints=ints,
                inline_shares=inline_shares,
                paired_shares={},
            )
            if is_total:
                total_row = parsed
            else:
                data_rows.append(parsed)
            last_row = parsed

    return preamble, data_rows, total_row, side_texts, remarks


def read_pdf_table(
    path: Path,
    *,
    key: str | None = None,
    area_name: str | None = None,
    publisher_url: str | None = None,
    limits: LocalReaderLimits = DEFAULT_LOCAL_LIMITS,
) -> Reading:
    """Read a local election result PDF table by character position.

    Args:
        path: Path to the PDF file.
        key: Caller-supplied regional key (mandatory; PDFs carry no ARS).
        area_name: Optional area label for ``AreaRef`` and printed total.
        publisher_url: Optional publisher URL for ``document.publisher_url``.
        limits: Pre-parse and parse-time safety limits.

    Returns:
        Neutral ``Reading`` with ``area_key_source="supplied"``.
    """
    filename = path.name
    supplied_key = parse_supplied_area_key(key, filename=filename)
    extracted = extract_pdf_geometry(path, limits=limits)
    layout = detect_table_layout(extracted.pages[0], filename=filename, limits=limits)

    preamble, data_rows, total_row, side_texts, remarks = _extract_rows_from_pages(
        extracted.pages, layout, filename=filename
    )
    if not data_rows and total_row is None:
        raise refusal("empty_pdf_table", filename, "no election data rows found in PDF table")

    role_to_col = {c.role: c.index for c in layout.columns if c.role != "option"}
    option_cols = [c for c in layout.columns if c.role == "option"]
    if not option_cols:
        raise refusal("no_options_found", filename, "no party or candidate columns found in PDF")

    all_rows = [*data_rows, *([total_row] if total_row is not None else [])]
    for row in all_rows:
        _check_row_identities(row, role_to_col, option_cols, filename=filename)
    if total_row is not None and data_rows:
        _verify_column_sums(data_rows, total_row, layout.columns)

    preamble_joined = " ".join(preamble)
    el_kind, el_date, el_year = infer_election_kind_and_year(preamble_joined, filename=filename)
    result_status, status_notes = infer_result_status(preamble_joined, source_ref=filename)
    notes: list[ReadingNote] = list(status_notes)

    _verify_row_shares(all_rows, layout.columns, role_to_col, notes)

    has_combined_postal = "voters_without_card_plus_postal" in role_to_col
    if has_combined_postal:
        notes.append(
            ReadingNote(
                code="source_remark",
                message=(
                    "Combined voter column 'B1+B2b' combines ballot-box voters without polling "
                    "card and postal voters; voters_without_card and voters_postal are left null."
                ),
                source_ref=f"{filename}:page 1",
            )
        )

    ent_idx = role_to_col.get("entitled")
    has_separate_postal = any(ent_idx is not None and r.ints.get(ent_idx) == 0 for r in data_rows)

    options = tuple(
        Option(
            position=idx + 1,
            kind=classify_local_option_kind(c.option_name or c.heading, election_kind=el_kind),
            printed_name=(c.option_name or c.heading).strip(),
            printed_short=(c.option_name or c.heading).strip(),
            source_column=f"{c.code}: {c.option_name or c.heading}" if c.code else c.heading,
        )
        for idx, c in enumerate(option_cols)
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

    units = tuple(
        _build_unit(
            r,
            supplied_key=supplied_key,
            area_name=area_name,
            role_to_col=role_to_col,
            option_cols=option_cols,
            has_combined_postal_col=has_combined_postal,
            has_separate_postal_unit=has_separate_postal,
            notes=notes,
        )
        for r in data_rows
    )
    printed_totals = (
        (
            _build_unit(
                total_row,
                supplied_key=supplied_key,
                area_name=area_name,
                role_to_col=role_to_col,
                option_cols=option_cols,
                has_combined_postal_col=has_combined_postal,
                has_separate_postal_unit=has_separate_postal,
                notes=notes,
            ),
        )
        if total_row is not None
        else ()
    )

    if side_texts:
        combined_side = " | ".join(txt for _, txt in side_texts)
        notes.append(
            ReadingNote(
                code="source_remark",
                message=f"Side summary ignored outside main table bounds: {combined_side}",
                source_ref=side_texts[0][0],
            )
        )
    for ref, txt in remarks:
        notes.append(ReadingNote(code="source_remark", message=txt, source_ref=ref))

    return Reading(
        document=DocumentMeta(
            sha256=extracted.sha256, filename=filename, publisher_url=publisher_url
        ),
        election=ElectionMeta(kind=el_kind, election_date=el_date, year=el_year),
        result_status=result_status,
        contests=(Contest(kind="single", position=1, options=options),),
        units=units,
        printed_totals=printed_totals,
        notes=tuple(notes),
    )
