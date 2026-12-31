"""Header parsing, merged-heading validation and headerless specs for state workbooks."""

from __future__ import annotations

import re
from datetime import date

from election_files.excel_io import SheetData, cell_at
from election_files.reading import (
    ContestKind,
    ElectionFileError,
    ElectionKind,
    Option,
    ReadingNote,
    ResultStatus,
    UnknownColumnError,
)
from election_files.state_keys import (
    clean_wrapped_heading,
    infer_state_prefix_from_text,
    parse_german_date,
)
from election_files.state_workbook_spec import (
    ContestSpec,
    OptionCol,
    WorkbookSpec,
    spec_from_headerless,
)
from election_files.state_workbook_spec import (
    classify_option as _classify_option,
)

_CODE_D_RE = re.compile(r"^D(\d+)$")
_CODE_F_RE = re.compile(r"^F(\d+)$")
_YEAR_RE = re.compile(r"\b(19\d{2}|20\d{2})\b")

_META_HEADING_ROLES: dict[str, str] = {
    "statistische kennziffer": "statistical_key",
    "stat. kennziffer": "statistical_key",
    "kreisname": "district_name",
    "kreis": "district_name",
    "gemeindename": "municipality_name",
    "name bzw. bezeichnung des wahlbezirkes": "unit_name",
    "name bzw. bezeichnung des wahlbezirks": "unit_name",
    "ämterschlüssel": "association_code",
    "ämtername": "association_name",
    "landtagswahl-kreis-nr.": "state_constituency_no",
    "landtagswahlkreis-nr.": "state_constituency_no",
    "landtagswahlkreis nr.": "state_constituency_no",
    "landtagswahl-kreisname": "state_constituency_name",
    "landtagswahlkreisname": "state_constituency_name",
    "bundestagswahl-kreis-nr.": "federal_constituency_no",
    "bundestagswahlkreis-nr.": "federal_constituency_no",
    "bundestagswahlkreis nr.": "federal_constituency_no",
    "bundestagswahl-kreisname": "federal_constituency_name",
    "bundestagswahlkreisname": "federal_constituency_name",
    "gemeindegrößenklassenschlüssel": "size_class_code",
    "gemeindegrößen-klassenschlüssel": "size_class_code",
    "bezeichnung der gemeindegrößenklasse": "size_class_name",
    "bezeichnung der gemeindegrößen-klasse": "size_class_name",
    "gemeindegrößenklasse nach § 8 gkwg": "gkwg_size_class_code",
    "bezeichnung der gemeindegrößenklasse nach § 8 gkwg": "gkwg_size_class_name",
    "landesschlüssel": "state_prefix_col",
}

_TURNOUT_CODES: dict[str, str] = {
    "A1": "entitled_without_card",
    "A2": "entitled_with_card",
    "A3": "entitled_added",
    "A": "entitled",
    "B1": "voters_without_card",
    "B2a": "voters_ballot_box_with_card",
    "B2b": "voters_postal",
    "B": "voters",
}


def _strip_vote_suffix(raw_name: str, contest_kind: ContestKind) -> str:
    cleaned = clean_wrapped_heading(raw_name)
    if contest_kind == "first_vote":
        cleaned = re.sub(r"\s+Erststimmen$", "", cleaned, flags=re.IGNORECASE).strip()
    elif contest_kind == "second_vote":
        cleaned = re.sub(r"\s+Zweitstimmen$", "", cleaned, flags=re.IGNORECASE).strip()
    return cleaned


def find_code_row(sheet: SheetData) -> int | None:
    """Locate the letter-code row (``A, B, C, D``) within the first 15 rows."""
    for idx in range(min(len(sheet.rows), 15)):
        cells = {str(c).strip() for c in sheet.rows[idx] if isinstance(c, str) and c.strip()}
        if {"A", "B", "C", "D"}.issubset(cells):
            return idx
    return None


def _propagate_merged_grid(sheet: SheetData, max_row_idx: int, width: int) -> list[list[str]]:
    grid: list[list[str]] = []
    for r_idx in range(max_row_idx):
        row = sheet.rows[r_idx]
        line = [
            clean_wrapped_heading(str(row[c])) if c < len(row) and row[c] not in (None, "") else ""
            for c in range(width)
        ]
        grid.append(line)
    for m in sheet.merges:
        if m.min_row > max_row_idx:
            continue
        top_text = grid[m.min_row - 1][m.min_col] if m.min_col < width else ""
        if not top_text:
            continue
        for r in range(m.min_row - 1, min(m.max_row, max_row_idx)):
            for c in range(m.min_col, min(m.max_col + 1, width)):
                if not grid[r][c]:
                    grid[r][c] = top_text
    return grid


def _validate_merged_headers(
    sheet: SheetData,
    code_row_idx: int,
    codes: list[str],
    *,
    filename: str,
) -> None:
    """Verify that merged group headings above the code row match the codes below them."""
    code_row_1based = code_row_idx + 1
    for m in sheet.merges:
        if m.min_row >= code_row_1based or m.min_col == m.max_col:
            continue
        raw_val = cell_at(sheet.rows[m.min_row - 1], m.min_col)
        if not isinstance(raw_val, str) or not raw_val.strip():
            continue
        label = clean_wrapped_heading(raw_val).lower()
        span_codes = [codes[c] for c in range(m.min_col, min(m.max_col + 1, len(codes)))]
        if not any(span_codes):
            continue
        if label.startswith("wahlberechtigte"):
            if not set(span_codes).issubset({"A1", "A2", "A3", "A"}):
                raise ElectionFileError(
                    f"Merged heading {raw_val.strip()!r} ({m.ref}) shifted over codes "
                    f"{span_codes!r} in {filename} ({sheet.name})"
                )
        elif label.startswith(("wähler", "waehler")):
            if not set(span_codes).issubset({"B1", "B2a", "B2b", "B"}):
                raise ElectionFileError(
                    f"Merged heading {raw_val.strip()!r} ({m.ref}) shifted over codes "
                    f"{span_codes!r} in {filename} ({sheet.name})"
                )
        elif label == "stimmen":
            if not set(span_codes).issubset({"C", "D", "E", "F"}):
                raise ElectionFileError(
                    f"Merged heading {raw_val.strip()!r} ({m.ref}) shifted over codes "
                    f"{span_codes!r} in {filename} ({sheet.name})"
                )
        elif "von den gültigen stimmen" in label and not all(
            _CODE_D_RE.fullmatch(c) or _CODE_F_RE.fullmatch(c) for c in span_codes
        ):
            raise ElectionFileError(
                f"Merged heading {raw_val.strip()!r} ({m.ref}) shifted over non-option "
                f"codes {span_codes!r} in {filename} ({sheet.name})"
            )


def _check_code_heading_alignment(
    code: str,
    col_stack_low: str,
    *,
    filename: str,
    sheet_name: str,
    col_idx: int,
) -> None:
    """Confirm that each letter code aligns with the text heading directly above it."""
    rules: dict[str, tuple[str, ...]] = {
        "A1": ("ohne",),
        "A2": ("mit",),
        "A3": ("§", "nicht im", "lwo", "gkwo"),
        "A": ("insgesamt", "gesamt"),
        "B1": ("stimmabgabe", "ohne wahlschein"),
        "B2a": ("mit wahlschein",),
        "B2b": ("briefwähl", "briefwaehl"),
        "B": ("insgesamt", "gesamt"),
        "C": ("ungültig", "ungueltig"),
        "D": ("gültig", "gueltig"),
        "E": ("ungültig", "ungueltig"),
        "F": ("gültig", "gueltig"),
    }
    needles = rules.get(code)
    if needles is None:
        return
    if not any(n in col_stack_low for n in needles):
        raise ElectionFileError(
            f"Code {code!r} at column {col_idx + 1} does not align with heading "
            f"{col_stack_low!r} in {filename} ({sheet_name})"
        )
    if code == "A1" and "mit sperrvermerk" in col_stack_low:
        raise ElectionFileError(
            f"Code 'A1' at column {col_idx + 1} misaligned under 'mit Sperrvermerk' "
            f"in {filename} ({sheet_name})"
        )


def _infer_meta_from_title(
    title_lines: list[str],
    *,
    filename: str,
    sheet_name: str,
) -> tuple[ElectionKind | None, bool, date | None, int | None, ResultStatus, str | None]:
    joined = " ".join(title_lines)
    low = joined.lower()
    el_kind: ElectionKind | None = None
    mixed = False
    if "landtagswahl" in low:
        el_kind = "state"
    elif "bundestagswahl" in low:
        el_kind = "federal"
    elif "europawahl" in low:
        el_kind = "european"
    elif (
        "gemeindewahlen in den kreisfreien städten" in low
        or "kreiswahl" in low
        or "kommunalwahl" in low
    ):
        el_kind = "district_council"
        mixed = True

    el_date = parse_german_date(joined, filename=filename, sheet_name=sheet_name)
    year: int | None = el_date.year if el_date is not None else None
    if year is None and (ym := _YEAR_RE.search(joined)):
        year = int(ym.group(1))

    if "berichtig" in low or "korrektur" in low:
        status: ResultStatus = "corrected"
    elif "endgültig" in low or "endgueltig" in low:
        status = "final"
    elif "vorläufig" in low or "vorlaeufig" in low:
        status = "preliminary"
    else:
        status = "unstated"

    state_prefix = infer_state_prefix_from_text(joined)
    return el_kind, mixed, el_date, year, status, state_prefix


def _multi_option_merge_cells(
    sheet: SheetData,
    code_row_idx: int,
    codes: list[str],
) -> set[tuple[int, int]]:
    """Return 0-based ``(row, col)`` header cells covered by merges spanning multiple options."""
    covered: set[tuple[int, int]] = set()
    width = len(codes)
    for m in sheet.merges:
        if m.min_row > code_row_idx or m.min_col == m.max_col:
            continue
        opt_cols = sum(
            1
            for c in range(m.min_col, min(m.max_col + 1, width))
            if _CODE_D_RE.fullmatch(codes[c]) or _CODE_F_RE.fullmatch(codes[c])
        )
        if opt_cols < 2:
            continue
        for r in range(m.min_row - 1, min(m.max_row, code_row_idx)):
            for c in range(m.min_col, min(m.max_col + 1, width)):
                covered.add((r, c))
    return covered


def _is_option_group_banner(text: str) -> bool:
    low = text.strip().lower()
    return low.startswith("von den gültigen stimmen") or low in {
        "erststimmen",
        "zweitstimmen",
        "stimmen",
        "gültige stimmen",
    }


def _resolve_option_heading(
    grid: list[list[str]],
    *,
    header_start: int,
    code_row_idx: int,
    col_idx: int,
    code: str,
    contest_kind: ContestKind,
    multi_opt_cells: set[tuple[int, int]],
    seen_names: dict[str, str],
    filename: str,
    sheet_name: str,
) -> str:
    """Resolve one option column's own heading, refusing multi-option merges and duplicates."""
    opt_texts: list[str] = []
    for r in range(header_start, code_row_idx):
        if (r, col_idx) in multi_opt_cells:
            continue
        t = grid[r][col_idx]
        if t and not _is_option_group_banner(t) and (not opt_texts or opt_texts[-1] != t):
            opt_texts.append(t)
    opt_name = _strip_vote_suffix(opt_texts[-1] if opt_texts else "", contest_kind)
    if not opt_name:
        raise ElectionFileError(
            f"Option code {code!r} at column {col_idx + 1} has no heading in "
            f"{filename} ({sheet_name})"
        )
    norm_name = opt_name.casefold()
    if norm_name in seen_names:
        raise ElectionFileError(
            f"Duplicate option heading {opt_name!r} for codes {seen_names[norm_name]!r} "
            f"and {code!r} in {filename} ({sheet_name})"
        )
    seen_names[norm_name] = code
    return opt_name


def parse_headed_spec(sheet: SheetData, code_row_idx: int, *, filename: str) -> WorkbookSpec:
    """Parse multi-row headings and letter codes of a headed statistical-office sheet."""
    header_start = 0
    title_lines: list[str] = []
    for r_idx in range(code_row_idx):
        non_empty = [v for v in sheet.rows[r_idx] if v not in (None, "")]
        if len(non_empty) == 1 and r_idx == header_start:
            title_lines.append(clean_wrapped_heading(str(non_empty[0])))
            header_start = r_idx + 1
        elif not non_empty and r_idx == header_start:
            header_start = r_idx + 1
        else:
            break

    code_row = sheet.rows[code_row_idx]
    width = max(len(sheet.rows[r]) for r in range(header_start, code_row_idx + 1))
    codes = [str(cell_at(code_row, c) or "").strip() for c in range(width)]
    _validate_merged_headers(sheet, code_row_idx, codes, filename=filename)

    grid = _propagate_merged_grid(sheet, code_row_idx, width)
    multi_opt_cells = _multi_option_merge_cells(sheet, code_row_idx, codes)
    roles: dict[str, int] = {}
    seen_codes: set[str] = set()
    seen_d_names: dict[str, str] = {}
    seen_f_names: dict[str, str] = {}
    has_second = "F" in codes
    has_d_codes = any(_CODE_D_RE.fullmatch(c) for c in codes)
    d_inv = d_val = f_inv = f_val = None
    d_opts: list[OptionCol] = []
    f_opts: list[OptionCol] = []
    unknown_columns: list[str] = []
    first_kind: ContestKind = "first_vote" if has_second else "single"

    for c in range(width):
        code = codes[c]
        dedup_texts: list[str] = []
        for r in range(header_start, code_row_idx):
            t = grid[r][c]
            if t and (not dedup_texts or dedup_texts[-1] != t):
                dedup_texts.append(t)
        stack_text = " ".join(dedup_texts)
        stack_low = stack_text.lower()

        if not code:
            if not dedup_texts:
                raise ElectionFileError(
                    f"Empty heading and code at column {c + 1} in {filename} ({sheet.name})"
                )
            if not has_second and not has_d_codes and d_val is not None:
                opt_name = _resolve_option_heading(
                    grid,
                    header_start=header_start,
                    code_row_idx=code_row_idx,
                    col_idx=c,
                    code=stack_text,
                    contest_kind=first_kind,
                    multi_opt_cells=multi_opt_cells,
                    seen_names=seen_d_names,
                    filename=filename,
                    sheet_name=sheet.name,
                )
                opt = Option(
                    len(d_opts) + 1,
                    _classify_option(opt_name, first_kind, None),
                    opt_name,
                    opt_name,
                    opt_name,
                )
                d_opts.append(OptionCol(c, opt))
                continue
            role = _META_HEADING_ROLES.get(stack_low)
            if role is None:
                unknown_columns.append(stack_text)
                continue
            if role in roles:
                raise ElectionFileError(
                    f"Duplicate metadata column {stack_text!r} in {filename} ({sheet.name})"
                )
            roles[role] = c
            continue

        if code in seen_codes:
            raise ElectionFileError(
                f"Duplicate column code {code!r} at column {c + 1} in {filename} ({sheet.name})"
            )
        seen_codes.add(code)

        if code in _TURNOUT_CODES:
            _check_code_heading_alignment(
                code, stack_low, filename=filename, sheet_name=sheet.name, col_idx=c
            )
            roles[_TURNOUT_CODES[code]] = c
        elif code in {"C", "D", "E", "F"}:
            _check_code_heading_alignment(
                code, stack_low, filename=filename, sheet_name=sheet.name, col_idx=c
            )
            if code == "C":
                d_inv = c
            elif code == "D":
                d_val = c
            elif code == "E":
                f_inv = c
            else:
                f_val = c
        elif _CODE_D_RE.fullmatch(code):
            opt_name = _resolve_option_heading(
                grid,
                header_start=header_start,
                code_row_idx=code_row_idx,
                col_idx=c,
                code=code,
                contest_kind=first_kind,
                multi_opt_cells=multi_opt_cells,
                seen_names=seen_d_names,
                filename=filename,
                sheet_name=sheet.name,
            )
            opt = Option(
                len(d_opts) + 1,
                _classify_option(opt_name, first_kind, None),
                opt_name,
                opt_name,
                code,
            )
            d_opts.append(OptionCol(c, opt))
        elif _CODE_F_RE.fullmatch(code):
            opt_name = _resolve_option_heading(
                grid,
                header_start=header_start,
                code_row_idx=code_row_idx,
                col_idx=c,
                code=code,
                contest_kind="second_vote",
                multi_opt_cells=multi_opt_cells,
                seen_names=seen_f_names,
                filename=filename,
                sheet_name=sheet.name,
            )
            opt = Option(
                len(f_opts) + 1,
                _classify_option(opt_name, "second_vote", None),
                opt_name,
                opt_name,
                code,
            )
            f_opts.append(OptionCol(c, opt))
        else:
            unknown_columns.append(code)

    for req in ("statistical_key", "entitled", "voters"):
        if req not in roles:
            raise ElectionFileError(
                f"Missing required column role {req!r} in {filename} ({sheet.name})"
            )
    if d_val is None or not d_opts:
        raise ElectionFileError(f"Missing primary contest columns in {filename} ({sheet.name})")
    if unknown_columns:
        raise UnknownColumnError(unknown_columns[0], member=f"{filename}:{sheet.name}")

    contests: list[ContestSpec] = [ContestSpec(first_kind, 1, d_inv, d_val, tuple(d_opts))]
    if has_second:
        if f_val is None or not f_opts:
            raise ElectionFileError(f"Incomplete second-vote contest in {filename} ({sheet.name})")
        contests.append(ContestSpec("second_vote", 2, f_inv, f_val, tuple(f_opts)))

    el_kind, mixed, el_date, year, status, state_prefix = _infer_meta_from_title(
        title_lines, filename=filename, sheet_name=sheet.name
    )
    spec_notes: tuple[ReadingNote, ...] = ()
    if el_kind is None:
        spec_notes = (
            ReadingNote(
                code="election_kind_unstated",
                message=(
                    f"Workbook header in {filename} ({sheet.name}) does not state the election "
                    "kind; election.kind is left null for the instance declaration to specify."
                ),
            ),
        )
    return WorkbookSpec(
        data_start_idx=code_row_idx + 1,
        roles=roles,
        contests=tuple(contests),
        election_kind=el_kind,
        mixed_kreisfreie=mixed,
        election_date=el_date,
        year=year,
        result_status=status,
        state_prefix=state_prefix,
        notes=spec_notes,
    )


__all__ = [
    "ContestSpec",
    "OptionCol",
    "WorkbookSpec",
    "find_code_row",
    "parse_headed_spec",
    "spec_from_headerless",
]
