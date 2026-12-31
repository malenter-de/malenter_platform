"""Position-based reader for local PDF election result tables.

Supports both gridded multi-page tables with paired votes and ``in %`` rows
and ungridded tables with inline turnout shares and side summary charts.
Position determines each column; any cell straddling or sitting between two
columns refuses the file. Every printed share is recomputed and compared after
the table's own rounding, every column sum is verified against the printed
total row, side boxes outside the main table are never read as rows, and all
non-table remarks (above or below the table) are preserved as notes.
"""

from __future__ import annotations

import re
from pathlib import Path

from election_files.local_common import (
    DEFAULT_LOCAL_LIMITS,
    LocalReaderLimits,
    check_option_vote_counts,
    classify_local_option_kind,
    infer_election_kind_and_year,
    infer_result_status_from_texts,
    is_ballot_box_name,
    is_joined_district_number,
    is_municipality_key,
    is_municipality_part_name,
    parse_german_int,
    parse_supplied_area_key,
    pure_status_from_text,
    refusal,
)
from election_files.pdf_checks import (
    ParsedPdfRow,
    check_pdf_row_identities,
    join_stacked_status_lines,
    promote_unnumbered_sum_row,
    verify_pdf_column_sums,
    verify_pdf_row_shares,
)
from election_files.pdf_columns import (
    PdfColumn,
    PdfTableLayout,
    assign_row_words,
    detect_table_layout,
    is_pdf_total_label,
)
from election_files.pdf_extract import PdfPageGeometry, PdfWord, extract_pdf_geometry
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

_SHARE_LABEL_RE = re.compile(r"^(?:in\s*%|%)$", re.IGNORECASE)
_NUMERIC_CELL_RE = re.compile(r"^-?[\d.,]+%?$")
_POSTAL_UNIT_NAME_RE = re.compile(r"\bbriefwahl(?:bezirk|vorstand)?\b", re.IGNORECASE)
_PURE_STATUS_RE = re.compile(
    r"^(?:vorläufiges\s+endergebnis|vorlaeufiges\s+endergebnis|endergebnis|"
    r"endgültiges\s+(?:end)?ergebnis|endgueltiges\s+(?:end)?ergebnis|zwischenergebnis)$",
    re.IGNORECASE,
)
_BARE_TITLE_RE = re.compile(
    r"^(?:gemeinde|kreis|kreistags|landtags|bundestags|europa|"
    r"b(?:ü|ue)rgermeister(?:in)?-?|bm-|landrats|landr(?:ä|ae)tin-?)wahl(?:en)?"
    r"(?:\s+(?:am\s+)?(?:\d{1,2}\.\s*(?:\d{1,2}\.|[A-Za-zÄÖÜäöüß]+)\s*\d{4}|\d{4}))?$",
    re.IGNORECASE,
)


def _parse_numeric_cells(
    col_map: dict[int, list[str]],
    columns: tuple[PdfColumn, ...],
    *,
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


def _build_unit(
    row: ParsedPdfRow,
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
        val = row.ints.get(role_to_col[role]) if role in role_to_col else None
        if val is not None and val < 0:
            raise refusal(
                "negative_turnout_count",
                row.source_ref,
                f"turnout.{role} count must be >= 0, got {val}",
            )
        return val

    entitled = get("entitled")
    voters = get("voters")
    voters_postal = get("voters_postal")

    kind: UnitKind
    unit_number = "" if row.is_total else row.number
    if row.is_total:
        kind = "total"
    elif entitled == 0 or (entitled is None and _POSTAL_UNIT_NAME_RE.search(row.name)):
        kind = "postal"
        if entitled is None:
            notes.append(
                ReadingNote(
                    code="source_remark",
                    message=(
                        f"Postal row {row.name!r} leaves Wahlberechtigte blank; "
                        "classified as 'postal' from printed label."
                    ),
                    source_ref=row.source_ref,
                )
            )
    elif is_municipality_part_name(row.name) or is_joined_district_number(row.number):
        kind = "municipality_part"
        unit_number = ""
    elif row.number or is_ballot_box_name(row.name):
        kind = "ballot_box"
    else:
        kind = "municipality_part"
        unit_number = ""
        notes.append(
            ReadingNote(
                code="source_remark",
                message=(
                    f"Unclassified unit name {row.name!r}: neither district number, polling "
                    "venue nor joined-district wording; emitted as 'municipality_part'."
                ),
                source_ref=row.source_ref,
            )
        )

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
                message=(
                    f"File does not state postal-vote coverage for unit "
                    f"{row.name or row.number or 'Gesamt'!r}"
                ),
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
    check_option_vote_counts(
        [
            (c.option_name or c.heading, row.ints[c.index])
            for c in option_cols
            if c.index in row.ints
        ],
        voters=voters,
        source_ref=row.source_ref,
        notes=notes,
    )

    area_refs: list[AreaRef] = []
    if is_municipality_key(supplied_key):
        area_refs.append(AreaRef("municipality", supplied_key, area_name))
    elif len(supplied_key) == 5:
        area_refs.append(AreaRef("district", supplied_key, area_name))
    elif len(supplied_key) == 2:
        area_refs.append(AreaRef("state", supplied_key, area_name))

    printed_name = row.name or None
    return Unit(
        area_key=supplied_key,
        number=unit_number,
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


def _line_has_numeric_cells(words: tuple[PdfWord, ...], layout: PdfTableLayout) -> bool:
    """Return True if any word inside the numeric table columns looks like a number/share."""
    return any(
        w.x0 >= layout.first_numeric_x0 - 2.0
        and w.x1 <= layout.table_x1 + 10.0
        and bool(_NUMERIC_CELL_RE.match(w.text))
        for w in words
    )


def _extract_rows_from_pages(
    pages_geom: tuple[PdfPageGeometry, ...],
    layout: PdfTableLayout,
    *,
    filename: str,
) -> tuple[
    list[tuple[str, str, float]],
    list[ParsedPdfRow],
    ParsedPdfRow | None,
    list[tuple[str, str]],
    list[tuple[str, str, float]],
]:
    """Walk all PDF pages and return preamble, data rows, total row, side texts, remarks."""
    preamble: list[tuple[str, str, float]] = []
    data_rows: list[ParsedPdfRow] = []
    total_row: ParsedPdfRow | None = None
    side_texts: list[tuple[str, str]] = []
    remarks: list[tuple[str, str, float]] = []
    last_row: ParsedPdfRow | None = None

    num_col = next((c.index for c in layout.columns if c.role == "number"), None)
    name_col = next((c.index for c in layout.columns if c.role == "name"), None)
    first_hdr_idx = layout.header_line_indices[0]
    hdr_set = set(layout.header_line_indices)

    for page in pages_geom:
        for l_idx, line in enumerate(page.lines):
            ref = f"{filename}:page {page.page}:y={line.y0:.1f}"
            if page.page == 1 and l_idx < first_hdr_idx:
                preamble.append((ref, line.text, line.y0))
                continue
            if (page.page == 1 and l_idx in hdr_set) or (
                page.page > 1 and line.text in layout.header_signatures
            ):
                hdr_outside = [
                    w.text
                    for w in line.words
                    if w.x0 > layout.table_x1 + 10.0 or w.x1 < layout.table_x0 - 10.0
                ]
                if hdr_outside:
                    side_texts.append((ref, " ".join(hdr_outside)))
                continue

            # Free-form prose lines below the total row (containing no numbers in the
            # table's numeric columns) are remarks rather than column-aligned cells.
            if total_row is not None and not _line_has_numeric_cells(line.words, layout):
                outside_only = [
                    w.text
                    for w in line.words
                    if w.x0 > layout.table_x1 + 10.0 or w.x1 < layout.table_x0 - 10.0
                ]
                inside_only = [
                    w.text
                    for w in line.words
                    if not (w.x0 > layout.table_x1 + 10.0 or w.x1 < layout.table_x0 - 10.0)
                ]
                if outside_only:
                    side_texts.append((ref, " ".join(outside_only)))
                if inside_only:
                    remarks.append((ref, " ".join(inside_only), line.y0))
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
                    w.text
                    for w in line.words
                    if not (w.x0 > layout.table_x1 + 10.0 or w.x1 < layout.table_x0 - 10.0)
                ).strip()
                if row_text:
                    remarks.append((ref, row_text, line.y0))
                continue

            ints, inline_shares = _parse_numeric_cells(col_map, layout.columns, ref=ref)
            raw_number = " ".join(col_map.get(num_col, ())).strip() if num_col is not None else ""
            is_total = (not raw_number) and is_pdf_total_label(left_text)
            number_val = "" if is_total else raw_number
            name_val = (
                left_text
                if is_total
                else " ".join(col_map.get(name_col, ()))
                if name_col is not None
                else ""
            )
            parsed = ParsedPdfRow(
                is_total=is_total,
                source_ref=ref,
                number=number_val.strip(),
                name=name_val.strip(),
                ints=ints,
                inline_shares=inline_shares,
                paired_shares={},
            )
            if is_total:
                if total_row is not None:
                    raise refusal(
                        "multiple_total_rows",
                        ref,
                        f"found multiple total/subtotal rows ({left_text!r}); "
                        f"previous total at {total_row.source_ref}",
                    )
                total_row = parsed
            else:
                data_rows.append(parsed)
            last_row = parsed

    return preamble, data_rows, total_row, side_texts, remarks


def _collect_preamble_remarks(preamble: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Return every preamble line that is not strictly a bare title or bare status."""
    out: list[tuple[str, str]] = []
    for ref, text in preamble:
        stripped = " ".join(text.split())
        if not stripped:
            continue
        if (
            _PURE_STATUS_RE.fullmatch(stripped)
            or pure_status_from_text(stripped) != "unstated"
            or _BARE_TITLE_RE.fullmatch(stripped)
        ):
            continue
        out.append((ref, stripped))
    return out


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
    if total_row is None:
        total_row = promote_unnumbered_sum_row(data_rows, layout.columns)
    if not data_rows and total_row is None:
        raise refusal(
            "empty_pdf_table",
            filename,
            f"file {filename!r} does not fit format 'pdf_table': no election data rows found in PDF table",
        )

    role_to_col = {c.role: c.index for c in layout.columns if c.role != "option"}
    option_cols = [c for c in layout.columns if c.role == "option"]
    if not option_cols:
        raise refusal("no_options_found", filename, "no party or candidate columns found in PDF")

    all_rows = [*data_rows, *([total_row] if total_row is not None else [])]
    for row in all_rows:
        check_pdf_row_identities(row, role_to_col, option_cols, filename=filename)
    if total_row is not None and data_rows:
        verify_pdf_column_sums(data_rows, total_row, layout.columns)

    preamble_joined_lines = join_stacked_status_lines(preamble)
    remarks_joined_lines = join_stacked_status_lines(remarks)
    preamble_joined = " ".join(txt for _, txt in preamble_joined_lines)
    el_kind, el_date, el_year = infer_election_kind_and_year(preamble_joined, filename=filename)
    result_status, status_notes = infer_result_status_from_texts(
        [*preamble_joined_lines, *remarks_joined_lines, *side_texts], default_ref=filename
    )
    notes: list[ReadingNote] = list(status_notes)
    if total_row is None and data_rows:
        notes.append(
            ReadingNote(
                code="source_remark",
                message="No printed total row found; column sums were not verified against a printed total.",
                source_ref=f"{filename}:page 1",
            )
        )

    verify_pdf_row_shares(all_rows, layout.columns, role_to_col, notes)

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
    has_separate_postal = any(
        (ent_idx is not None and r.ints.get(ent_idx) == 0)
        or (
            (ent_idx is None or r.ints.get(ent_idx) is None)
            and _POSTAL_UNIT_NAME_RE.search(r.name) is not None
        )
        for r in data_rows
    )

    option_objs: list[Option] = []
    for idx, c in enumerate(option_cols):
        opt_label = (c.option_name or c.heading).strip()
        if not opt_label:
            raise refusal(
                "empty_option_name",
                f"{filename}:page 1",
                f"PDF option column {idx + 1} has an empty heading",
            )
        option_objs.append(
            Option(
                position=idx + 1,
                kind=classify_local_option_kind(opt_label, election_kind=el_kind),
                printed_name=opt_label,
                printed_short=opt_label,
                source_column=f"{c.code}: {opt_label}" if c.code else c.heading,
            )
        )
    options = tuple(option_objs)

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
    for ref, txt in [*_collect_preamble_remarks(preamble_joined_lines), *remarks_joined_lines]:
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
