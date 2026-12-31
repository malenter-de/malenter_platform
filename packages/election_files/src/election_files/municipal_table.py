"""Reader for municipality-level municipal-election tables with seat allocations.

Reads workbooks structured as one row per municipality with repeated 3-column
option blocks ``(Stimmen, Mandate Frauen, Mandate Männer)`` under a top row
carrying ``(seq_no, option_name, option_type)`` — such as the statistical
office's final municipal-election table.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from election_files._county_summary_table import (
    is_municipality_summary_table,
    read_municipality_summary_table,
)
from election_files.excel_io import (
    DEFAULT_MAX_SPREADSHEET_MEMBER_BYTES,
    SheetData,
    assert_row_has_no_formulas,
    cell_at,
    cell_to_clean_str,
    extra_sheet_notes,
    parse_excel_int,
    read_workbook_sheets,
)
from election_files.federal_checks import RowCheckInput, validate_contest_options
from election_files.federal_columns import clean_optional_label, parse_query_key
from election_files.reading import (
    AreaRef,
    Contest,
    DocumentMeta,
    ElectionFileError,
    ElectionMeta,
    Option,
    OptionKind,
    OptionSeat,
    OptionVote,
    PostalMode,
    Reading,
    ReadingNote,
    ReadingValidationError,
    ResultStatus,
    SeatAllocation,
    Unit,
    UnitContestResult,
    UnknownColumnError,
    format_reader,
)
from election_files.state_keys import (
    ags_matches_query,
    build_state_areas,
    clean_wrapped_heading,
    infer_state_prefix_from_text,
    make_turnout,
    normalize_stat_association_key,
    parse_german_date,
)
from election_files.state_workbook_headers import find_code_row
from election_files.zip_io import sha256_file

_META_SUBHEADERS: dict[str, str] = {
    "lfd. nr": "seq_no",
    "lfd. nr.": "seq_no",
    "ämterschlüssel": "association_code",
    "gemeinde / amt": "association_or_muni",
    "gemeindekennziffer": "municipality_key",
    "gemeindename": "municipality_name",
    "regulär zu vergebende sitze nach § 8 gkwg": "seats_regular",
    "regulär zu vergebende sitze": "seats_regular",
    "tatsächlich vergebene sitze": "seats_awarded",
    "gemeindegrößenklasse": "size_class",
    "wahlberechtigte": "entitled",
    "wähler insgesamt": "voters",
    "wählende insgesamt": "voters",
    "darunter briefwähler": "voters_postal",
    "darunter briefwählende": "voters_postal",
    "ungültige stimmen": "invalid",
    "gültige stimmen": "valid",
}

_OPTION_TYPES: dict[str, OptionKind] = {
    "partei": "list",
    "wählergruppe": "list",
    "einzelkandidat/in": "candidate",
    "einzelbewerber/in": "candidate",
    "einzelbewerber:in": "candidate",
    "einzelbewerber": "candidate",
}


@dataclass(frozen=True)
class _MunicipalOptionBlock:
    votes_col: int
    women_col: int
    men_col: int
    option: Option


def is_municipal_seat_table(sheet: SheetData) -> bool:
    """Return True when ``sheet`` carries the municipal seat-table sub-header row."""
    for row in sheet.rows[:10]:
        labels = {clean_wrapped_heading(str(c)).lower() for c in row if isinstance(c, str) and c}
        if {"gemeindekennziffer", "mandate frauen", "mandate männer"}.issubset(labels):
            return True
    return False


def _locate_header_row(sheet: SheetData, *, filename: str) -> int:
    for idx in range(min(len(sheet.rows), 12)):
        labels = {
            clean_wrapped_heading(str(c)).lower()
            for c in sheet.rows[idx]
            if isinstance(c, str) and c.strip()
        }
        if "gemeindekennziffer" in labels and "gültige stimmen" in labels:
            return idx
    raise ElectionFileError(
        f"File {filename!r} does not fit format 'municipal_table': "
        f"could not locate municipal table header row in {filename} ({sheet.name})"
    )


def _parse_headers(
    sheet: SheetData, sub_idx: int, *, filename: str
) -> tuple[dict[str, int], tuple[_MunicipalOptionBlock, ...]]:
    if sub_idx == 0:
        raise ElectionFileError(
            f"Missing option-name header row above row 1 in {filename} ({sheet.name})"
        )
    top_row = sheet.rows[sub_idx - 1]
    sub_row = sheet.rows[sub_idx]
    roles: dict[str, int] = {}
    idx = 0

    while idx < len(sub_row):
        raw_h = cell_at(sub_row, idx)
        heading = clean_wrapped_heading(str(raw_h or ""))
        low = heading.lower()
        if low == "stimmen":
            break
        if not low:
            raise ElectionFileError(
                f"Blank structural header at column {idx + 1} in {filename} ({sheet.name})"
            )
        role = _META_SUBHEADERS.get(low)
        if role is None:
            raise UnknownColumnError(heading, member=f"{filename}:{sheet.name}")
        if role in roles:
            raise ElectionFileError(
                f"Duplicate structural column {heading!r} in {filename} ({sheet.name})"
            )
        roles[role] = idx
        idx += 1

    for req in ("municipality_key", "entitled", "voters", "valid"):
        if req not in roles:
            raise ElectionFileError(f"Missing required column {req!r} in {filename} ({sheet.name})")

    blocks: list[_MunicipalOptionBlock] = []
    while idx < len(sub_row):
        h0 = clean_wrapped_heading(str(cell_at(sub_row, idx) or "")).lower()
        h1 = clean_wrapped_heading(str(cell_at(sub_row, idx + 1) or "")).lower()
        h2 = clean_wrapped_heading(str(cell_at(sub_row, idx + 2) or "")).lower()
        if (h0, h1, h2) != ("stimmen", "mandate frauen", "mandate männer"):
            raise ElectionFileError(
                f"Shifted or malformed option sub-headers {(h0, h1, h2)!r} at column "
                f"{idx + 1} in {filename} ({sheet.name}:row {sub_idx + 1})"
            )
        top_seq = cell_at(top_row, idx)
        top_name = clean_wrapped_heading(str(cell_at(top_row, idx + 1) or ""))
        top_type = clean_wrapped_heading(str(cell_at(top_row, idx + 2) or ""))
        # Verify the top header triple aligns strictly with the 3 sub-header columns.
        seq_int = parse_excel_int(
            top_seq,
            filename=filename,
            sheet=sheet.name,
            row_no=sub_idx,
            col_name=f"col {idx + 1} option number",
        )
        if seq_int is None or not top_name or top_type.lower() not in _OPTION_TYPES:
            raise ElectionFileError(
                f"Misaligned option header triple {(top_seq, top_name, top_type)!r} at "
                f"column {idx + 1} in {filename} ({sheet.name}:row {sub_idx})"
            )
        opt = Option(
            position=len(blocks) + 1,
            kind=_OPTION_TYPES[top_type.lower()],
            printed_name=top_name,
            printed_short=top_name,
            source_column=f"{seq_int}: {top_name} ({top_type})",
        )
        blocks.append(_MunicipalOptionBlock(idx, idx + 1, idx + 2, opt))
        idx += 3

    if not blocks:
        raise ElectionFileError(f"No option columns found in {filename} ({sheet.name})")
    return roles, tuple(blocks)


def _infer_title_meta(
    sheet: SheetData, sub_idx: int, *, filename: str
) -> tuple[date | None, int | None, ResultStatus]:
    joined = " ".join(
        clean_wrapped_heading(str(v))
        for r in range(max(0, sub_idx - 1))
        for v in sheet.rows[r]
        if isinstance(v, str) and v.strip()
    )
    low = joined.lower()
    el_date = parse_german_date(joined, filename=filename, sheet_name=sheet.name)
    year = el_date.year if el_date is not None else None
    status: ResultStatus = (
        "corrected"
        if "berichtig" in low or "korrektur" in low
        else "final"
        if "endgültig" in low or "endgueltig" in low
        else "preliminary"
        if "vorläufig" in low or "vorlaeufig" in low
        else "unstated"
    )
    return el_date, year, status


def _check_municipal_offenders_on_full_file(
    all_rows: Sequence[tuple[int, tuple[Any, ...]]],
    blocks: tuple[_MunicipalOptionBlock, ...],
    valid_col: int,
    *,
    filename: str,
    sheet_name: str,
    candidates: Sequence[Option],
) -> tuple[list[Option], bool]:
    """Judge candidate non-option columns and valid-row presence across all municipality rows."""
    col_by_heading = {b.option.source_column: b.votes_col for b in blocks}
    remaining = list(candidates)
    has_valid_row = False
    for row_no, row in all_rows:
        if not remaining and has_valid_row:
            break
        valid_val = parse_excel_int(
            cell_at(row, valid_col),
            filename=filename,
            sheet=sheet_name,
            row_no=row_no,
            col_name="valid",
        )
        if valid_val is None:
            continue
        row_sum = 0
        vals_by_col: dict[int, int] = {}
        for blk in blocks:
            val = parse_excel_int(
                cell_at(row, blk.votes_col),
                filename=filename,
                sheet=sheet_name,
                row_no=row_no,
                col_name=f"{blk.option.printed_name} Stimmen",
            )
            if val is not None:
                row_sum += val
                vals_by_col[blk.votes_col] = val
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


def _row_has_formulas(sheet: SheetData, row_no: int, row: tuple[Any, ...]) -> bool:
    return bool(sheet.formulas_by_row and sheet.formulas_by_row.get(row_no)) or any(
        isinstance(v, str) and v.strip().startswith("=") for v in row
    )


@format_reader("municipal_table")
def read_municipal_table(
    path: Path,
    *,
    key: str | None = None,
    publisher_url: str | None = None,
    max_member_bytes: int = DEFAULT_MAX_SPREADSHEET_MEMBER_BYTES,
    state_prefix: str | None = None,
    _sheets: tuple[SheetData, ...] | None = None,
) -> Reading:
    """Read one municipality-per-row municipal-election or summary workbook."""
    sheets = _sheets or read_workbook_sheets(path, max_member_bytes=max_member_bytes)
    sheet = sheets[0]
    if (
        not is_municipal_seat_table(sheet)
        and find_code_row(sheet) is None
        and is_municipality_summary_table(sheet)
    ):
        return read_municipality_summary_table(
            path, sheets, key=key, publisher_url=publisher_url, state_prefix=state_prefix
        )
    query_key = parse_query_key(key) if key is not None else None
    digest = sha256_file(path)
    sub_idx = _locate_header_row(sheet, filename=path.name)
    roles, blocks = _parse_headers(sheet, sub_idx, filename=path.name)
    el_date, year, status = _infer_title_meta(sheet, sub_idx, filename=path.name)

    key_col = roles["municipality_key"]
    notes: list[ReadingNote] = extra_sheet_notes(sheets)
    all_muni_rows: list[tuple[int, tuple[Any, ...]]] = []
    seen_state_codes: set[str] = set()
    matched_rows: list[tuple[str | None, str | None, str, tuple[Any, ...], int]] = []
    check_inputs: list[RowCheckInput] = []
    has_any_data_row = False

    for r_idx in range(sub_idx + 1, len(sheet.rows)):
        row = sheet.rows[r_idx]
        row_no = r_idx + 1
        if not row or not any(v not in (None, "") and str(v).strip() for v in row):
            continue
        first_text = clean_wrapped_heading(str(cell_at(row, 0) or ""))
        if first_text.lower().startswith("hinweis:"):
            notes.append(
                ReadingNote(
                    code="source_remark",
                    message=first_text,
                    source_ref=f"{sheet.name}:row {row_no}",
                )
            )
            continue

        is_summary = first_text.lower().endswith("gesamt")
        if is_summary and _row_has_formulas(sheet, row_no, row):
            notes.append(
                ReadingNote(
                    code="skipped_formula_total",
                    message=(
                        f"Skipped summary row {first_text!r} (contains spreadsheet formulas; "
                        "readers never emit synthetic sums)"
                    ),
                    source_ref=f"{sheet.name}:row {row_no}",
                )
            )
            continue

        ags: str | None = None
        summary_label: str | None = None
        raw_key = cell_to_clean_str(
            cell_at(row, key_col),
            filename=path.name,
            sheet=sheet.name,
            row_no=row_no,
            col_name="Gemeindekennziffer",
        )
        is_digits = raw_key.isascii() and raw_key.isdigit()
        has_any_data_row = True
        if is_summary:
            if not raw_key:
                summary_label = first_text
            elif is_digits and len(raw_key) in {1, 2}:
                ags, summary_label = raw_key.zfill(2), first_text
            elif is_digits and len(raw_key) in {4, 5}:
                ags, summary_label = raw_key.zfill(5), first_text
            elif is_digits and len(raw_key) in {7, 8}:
                ags = raw_key.zfill(8)
            else:
                raise ElectionFileError(
                    f"Malformed Gemeindekennziffer {raw_key!r} in {path.name} ({sheet.name}:row {row_no})"
                )
            if query_key is not None and (
                summary_label is not None or ags is None or not ags_matches_query(query_key, ags)
            ):
                continue
        else:
            if not (is_digits and len(raw_key) in {7, 8}):
                raise ElectionFileError(
                    f"Malformed Gemeindekennziffer {raw_key!r} in {path.name} ({sheet.name}:row {row_no})"
                )
            ags = raw_key.zfill(8)
            seen_state_codes.add(ags[:2])
            all_muni_rows.append((row_no, row))
            if query_key is not None and not ags_matches_query(query_key, ags):
                continue

        assert_row_has_no_formulas(sheet, row_no, filename=path.name)
        source_ref = f"{sheet.name}:row {row_no}"

        def _cell_int(
            col_i: int, col_name: str, _row: tuple[Any, ...] = row, _rno: int = row_no
        ) -> int | None:
            return parse_excel_int(
                cell_at(_row, col_i),
                filename=path.name,
                sheet=sheet.name,
                row_no=_rno,
                col_name=col_name,
            )

        def _int_role(role_name: str) -> int | None:
            idx = roles.get(role_name)
            return None if idx is None else _cell_int(idx, role_name)

        turnout = make_turnout(
            filename=path.name,
            source_ref=source_ref,
            entitled=_int_role("entitled"),
            voters=_int_role("voters"),
            voters_postal=_int_role("voters_postal"),
            invalid=_int_role("invalid"),
            valid=_int_role("valid"),
        )
        votes: list[OptionVote] = []
        raw_seats: list[OptionSeat] = []
        for blk in blocks:
            v_int = _cell_int(blk.votes_col, f"{blk.option.printed_name} Stimmen")
            if v_int is not None:
                votes.append(OptionVote(option_position=blk.option.position, votes=v_int))
            w_int = _cell_int(blk.women_col, f"{blk.option.printed_name} Mandate Frauen")
            m_int = _cell_int(blk.men_col, f"{blk.option.printed_name} Mandate Männer")
            if w_int is not None or m_int is not None:
                try:
                    raw_seats.append(
                        OptionSeat(option_position=blk.option.position, women=w_int, men=m_int)
                    )
                except ReadingValidationError as exc:
                    raise ElectionFileError(f"{exc} in {path.name} ({source_ref})") from exc

        reg_seats = _int_role("seats_regular")
        aw_seats = _int_role("seats_awarded")
        try:
            seat_alloc = (
                SeatAllocation(regular=reg_seats, awarded=aw_seats, options=tuple(raw_seats))
                if (reg_seats is not None or aw_seats is not None or raw_seats)
                else None
            )
        except ReadingValidationError as exc:
            raise ElectionFileError(f"{exc} in {path.name} ({source_ref})") from exc
        uc = UnitContestResult(
            contest_kind="single",
            contest_position=1,
            turnout=turnout,
            votes=tuple(votes),
            seats=seat_alloc,
        )
        matched_rows.append((ags, summary_label, source_ref, row, row_no))
        check_inputs.append(RowCheckInput(source_ref=source_ref, contest_results=(uc,)))

    if not has_any_data_row:
        msg = f"Municipal table {path.name} ({sheet.name}) contains headings but no data rows"
        raise ElectionFileError(msg)

    # Validate option sums and drop options with neither votes nor seats in any row read.
    initial_contest = Contest(
        kind="single",
        position=1,
        options=tuple(b.option for b in blocks),
        votes_per_voter=None,
    )
    checked_contests, checked_ucs, val_notes = validate_contest_options(
        (initial_contest,),
        check_inputs,
        member_name=f"{path.name}:{sheet.name}",
        full_file_check=(
            None
            if query_key is None
            else (
                lambda _c_idx, cands: _check_municipal_offenders_on_full_file(
                    all_muni_rows,
                    blocks,
                    roles["valid"],
                    filename=path.name,
                    sheet_name=sheet.name,
                    candidates=cands,
                )
            )
        ),
    )
    notes.extend(val_notes)

    printed_totals: list[Unit] = []
    for (ags, summary_label, source_ref, row, row_no), ucs in zip(
        matched_rows, checked_ucs, strict=True
    ):
        final_uc = ucs[0]
        postal_mode: PostalMode | None = (
            "included" if final_uc.turnout.voters_postal is not None else None
        )
        if postal_mode is None:
            label_desc = (
                f"summary row {summary_label!r}"
                if summary_label is not None
                else f"municipality total {ags}"
            )
            notes.append(
                ReadingNote(
                    code="postal_mode_unstated",
                    message=f"File does not state postal-vote coverage for {label_desc}",
                    source_ref=source_ref,
                )
            )
        if summary_label is not None:
            resolved_key = ags
            if resolved_key is None:
                if len(seen_state_codes) == 1:
                    resolved_key = next(iter(seen_state_codes))
                elif pfx := infer_state_prefix_from_text(summary_label):
                    resolved_key = pfx[:2]
                else:
                    resolved_key = summary_label
            area_name = summary_label[:-6].strip() or None
            if resolved_key.isdigit() and len(resolved_key) == 5:
                sum_areas: tuple[AreaRef, ...] = (
                    AreaRef("state", resolved_key[:2], None),
                    AreaRef("district", resolved_key, area_name),
                )
            elif resolved_key.isdigit():
                sum_areas = (AreaRef("state", resolved_key, area_name),)
            else:
                sum_areas = ()
            printed_totals.append(
                Unit(
                    resolved_key,
                    "",
                    summary_label,
                    "total",
                    postal_mode,
                    source_ref,
                    sum_areas,
                    (final_uc,),
                    None,
                )
            )
            continue

        assert ags is not None

        def _str_role(
            role_name: str, col_label: str, _row: tuple[Any, ...] = row, _rno: int = row_no
        ) -> str | None:
            if role_name not in roles:
                return None
            return clean_optional_label(
                cell_to_clean_str(
                    cell_at(_row, roles[role_name]),
                    filename=path.name,
                    sheet=sheet.name,
                    row_no=_rno,
                    col_name=col_label,
                )
            )

        muni_name = _str_role("municipality_name", "Gemeindename")
        assoc_code = _str_role("association_code", "Ämterschlüssel")
        assoc_name = _str_role("association_or_muni", "Gemeinde / Amt")
        areas = build_state_areas(
            ags=ags,
            area_key=ags,
            association_key=normalize_stat_association_key(assoc_code, ags=ags),
            association_name=assoc_name if assoc_name != muni_name else None,
            municipality_name=muni_name,
        )
        printed_totals.append(
            Unit(
                area_key=ags,
                number="",
                printed_name=None,
                kind="total",
                postal_mode=postal_mode,
                source_ref=source_ref,
                areas=areas,
                contests=(final_uc,),
                election_kind=None,
            )
        )

    if query_key is not None and not printed_totals:
        notes.append(
            ReadingNote(
                code="key_not_found",
                message=f"Official key {query_key.raw!r} matched no rows in {path.name}",
            )
        )
    return Reading(
        document=DocumentMeta(sha256=digest, filename=path.name, publisher_url=publisher_url),
        election=ElectionMeta(kind="municipal_council", election_date=el_date, year=year),
        result_status=status,
        contests=checked_contests,
        units=(),
        printed_totals=tuple(printed_totals),
        notes=tuple(notes),
    )
