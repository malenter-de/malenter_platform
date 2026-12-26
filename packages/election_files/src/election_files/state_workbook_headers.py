"""Header parsing, merged-heading validation and headerless specs for state workbooks."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from election_files.excel_io import SheetData, cell_at
from election_files.headerless import HeaderlessLayout
from election_files.reading import (
    Contest,
    ContestKind,
    ElectionFileError,
    ElectionKind,
    Option,
    OptionKind,
    ReadingNote,
    ResultStatus,
    UnknownColumnError,
)
from election_files.state_keys import clean_wrapped_heading, infer_state_prefix_from_text

_CODE_D_RE = re.compile(r"^D(\d+)$")
_CODE_F_RE = re.compile(r"^F(\d+)$")
_YEAR_RE = re.compile(r"\b(19\d{2}|20\d{2})\b")
_GERMAN_DATE_RE = re.compile(
    r"\b(\d{1,2})\.\s*(Januar|Februar|März|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember)\s+(\d{4})\b",
    re.IGNORECASE,
)
_MONTHS_DE: dict[str, int] = {
    "januar": 1,
    "februar": 2,
    "märz": 3,
    "april": 4,
    "mai": 5,
    "juni": 6,
    "juli": 7,
    "august": 8,
    "september": 9,
    "oktober": 10,
    "november": 11,
    "dezember": 12,
}

_META_HEADING_ROLES: dict[str, str] = {
    "statistische kennziffer": "statistical_key",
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
    "bezeichnung der gemeindegrößenklasse": "size_class_name",
    "gemeindegrößenklasse nach § 8 gkwg": "gkwg_size_class_code",
    "bezeichnung der gemeindegrößenklasse nach § 8 gkwg": "gkwg_size_class_name",
    "landesschlüssel": "state_prefix_col",
}

_GROUP_OPTION_NAMES: frozenset[str] = frozenset({"übrige", "sonstige", "wählergruppen", "ezb"})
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


@dataclass(frozen=True)
class OptionCol:
    """One option column located in a state workbook."""

    col_idx: int
    option: Option


@dataclass(frozen=True)
class ContestSpec:
    """Column indices for one contest inside a state workbook."""

    kind: ContestKind
    position: int
    invalid_col: int | None
    valid_col: int
    options: tuple[OptionCol, ...]

    def to_contest(self) -> Contest:
        return Contest(
            kind=self.kind,
            position=self.position,
            options=tuple(c.option for c in self.options),
        )


@dataclass(frozen=True)
class WorkbookSpec:
    """Normalized structural specification for reading a state workbook sheet."""

    data_start_idx: int
    roles: dict[str, int]
    contests: tuple[ContestSpec, ...]
    election_kind: ElectionKind | None
    mixed_kreisfreie: bool
    election_date: date | None
    year: int | None
    result_status: ResultStatus
    state_prefix: str | None
    notes: tuple[ReadingNote, ...]


def _classify_option(
    name: str, contest_kind: ContestKind, override: OptionKind | None
) -> OptionKind:
    if override is not None:
        return override
    low = name.strip().lower()
    if low in _GROUP_OPTION_NAMES:
        return "group"
    if contest_kind == "first_vote":
        return "candidate"
    if "," in name and not any(
        tok in low for tok in ("e.v.", "partei", "gemeinschaft", "bündnis", "liste", "initiative")
    ):
        return "candidate"
    return "list"


def _strip_vote_suffix(raw_name: str, contest_kind: ContestKind) -> str:
    cleaned = clean_wrapped_heading(raw_name)
    if contest_kind == "first_vote":
        cleaned = re.sub(r"\s+Erststimmen$", "", cleaned, flags=re.IGNORECASE).strip()
    elif contest_kind == "second_vote":
        cleaned = re.sub(r"\s+Zweitstimmen$", "", cleaned, flags=re.IGNORECASE).strip()
    return cleaned


def find_code_row(sheet: SheetData) -> int | None:
    """Locate the letter-code row (``A, B, C, D, D1``) within the first 15 rows."""
    for idx in range(min(len(sheet.rows), 15)):
        cells = {str(c).strip() for c in sheet.rows[idx] if isinstance(c, str) and c.strip()}
        if {"A", "B", "C", "D", "D1"}.issubset(cells):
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

    el_date: date | None = None
    year: int | None = None
    dm = _GERMAN_DATE_RE.search(joined)
    if dm:
        try:
            el_date = date(int(dm.group(3)), _MONTHS_DE[dm.group(2).lower()], int(dm.group(1)))
        except ValueError as exc:
            raise ElectionFileError(
                f"Invalid election date {dm.group(0)!r} in {filename} ({sheet_name}): {exc}"
            ) from exc
        year = el_date.year
    else:
        ym = _YEAR_RE.search(joined)
        if ym:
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


def parse_headed_spec(sheet: SheetData, code_row_idx: int, *, filename: str) -> WorkbookSpec:
    """Parse multi-row headings and letter codes of a headed statistical-office sheet."""
    code_row = sheet.rows[code_row_idx]
    width = len(code_row)
    codes = [str(cell_at(code_row, c) or "").strip() for c in range(width)]
    _validate_merged_headers(sheet, code_row_idx, codes, filename=filename)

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

    grid = _propagate_merged_grid(sheet, code_row_idx, width)
    roles: dict[str, int] = {}
    seen_codes: set[str] = set()
    has_second = "F" in codes
    d_inv = d_val = f_inv = f_val = None
    d_opts: list[OptionCol] = []
    f_opts: list[OptionCol] = []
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
            role = _META_HEADING_ROLES.get(stack_low)
            if role is None:
                raise UnknownColumnError(stack_text, member=f"{filename}:{sheet.name}")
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
            opt_name = _strip_vote_suffix(dedup_texts[-1] if dedup_texts else "", first_kind)
            if not opt_name:
                raise ElectionFileError(
                    f"Option code {code!r} at column {c + 1} has no heading in "
                    f"{filename} ({sheet.name})"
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
            opt_name = _strip_vote_suffix(dedup_texts[-1] if dedup_texts else "", "second_vote")
            if not opt_name:
                raise ElectionFileError(
                    f"Option code {code!r} at column {c + 1} has no heading in "
                    f"{filename} ({sheet.name})"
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
            raise UnknownColumnError(code, member=f"{filename}:{sheet.name}")

    for req in ("statistical_key", "entitled", "voters"):
        if req not in roles:
            raise ElectionFileError(
                f"Missing required column role {req!r} in {filename} ({sheet.name})"
            )
    if d_val is None or not d_opts:
        raise ElectionFileError(f"Missing primary contest columns in {filename} ({sheet.name})")

    contests: list[ContestSpec] = [ContestSpec(first_kind, 1, d_inv, d_val, tuple(d_opts))]
    if has_second:
        if f_val is None or not f_opts:
            raise ElectionFileError(f"Incomplete second-vote contest in {filename} ({sheet.name})")
        contests.append(ContestSpec("second_vote", 2, f_inv, f_val, tuple(f_opts)))

    el_kind, mixed, el_date, year, status, state_prefix = _infer_meta_from_title(
        title_lines, filename=filename, sheet_name=sheet.name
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
        notes=(),
    )


def spec_from_headerless(layout: HeaderlessLayout, *, filename: str) -> WorkbookSpec:
    """Build a ``WorkbookSpec`` from a SHA-256-registered ``HeaderlessLayout``."""
    roles: dict[str, int] = {}
    first_inv = first_val = second_inv = second_val = single_inv = single_val = None
    first_opts: list[OptionCol] = []
    second_opts: list[OptionCol] = []
    single_opts: list[OptionCol] = []

    for idx, col in enumerate(layout.columns):
        role = col.role
        if role == "first_invalid":
            first_inv = idx
        elif role == "first_valid":
            first_val = idx
        elif role == "first_option":
            opt = Option(
                len(first_opts) + 1,
                _classify_option(col.heading, "first_vote", col.option_kind),
                col.heading,
                col.heading,
                col.code,
            )
            first_opts.append(OptionCol(idx, opt))
        elif role == "second_invalid":
            second_inv = idx
        elif role == "second_valid":
            second_val = idx
        elif role == "second_option":
            opt = Option(
                len(second_opts) + 1,
                _classify_option(col.heading, "second_vote", col.option_kind),
                col.heading,
                col.heading,
                col.code,
            )
            second_opts.append(OptionCol(idx, opt))
        elif role == "single_invalid":
            single_inv = idx
        elif role == "single_valid":
            single_val = idx
        elif role == "single_option":
            opt = Option(
                len(single_opts) + 1,
                _classify_option(col.heading, "single", col.option_kind),
                col.heading,
                col.heading,
                col.code,
            )
            single_opts.append(OptionCol(idx, opt))
        else:
            roles[role] = idx

    contests: list[ContestSpec] = []
    if first_val is not None:
        contests.append(ContestSpec("first_vote", 1, first_inv, first_val, tuple(first_opts)))
    if second_val is not None:
        contests.append(ContestSpec("second_vote", 2, second_inv, second_val, tuple(second_opts)))
    if single_val is not None:
        contests.append(ContestSpec("single", 1, single_inv, single_val, tuple(single_opts)))
    if not contests:
        raise ElectionFileError(f"Headerless layout for {filename} declares no contests")

    notes: list[ReadingNote] = [
        ReadingNote(
            code="headerless_layout",
            message=(
                f"Headerless workbook read by declared layout from {layout.description_document} "
                f"(p. {layout.description_page}, sha256={layout.sha256})"
            ),
        )
    ]
    if layout.note:
        notes.append(ReadingNote(code="source_remark", message=layout.note))
    return WorkbookSpec(
        data_start_idx=0,
        roles=roles,
        contests=tuple(contests),
        election_kind=layout.election_kind,
        mixed_kreisfreie=layout.mixed_kreisfreie,
        election_date=layout.election_date,
        year=layout.year,
        result_status=layout.result_status,
        state_prefix=layout.state_prefix,
        notes=tuple(notes),
    )
