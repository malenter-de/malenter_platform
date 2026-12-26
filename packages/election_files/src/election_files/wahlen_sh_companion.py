"""Companion XLSX reader for coded ``wahlen-sh.de`` CSV downloads.

Resolves coded columns (``D1``, ``F1``, …) strictly by code string, never by
column position, supporting all three published companion layouts:
1. Global 2-row header mapping (state and European elections).
2. Constituency-by-row matrix (federal elections).
3. Vertical county or municipality tables across one or more sheets (county and
   municipal elections).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, cast

from election_files.excel_io import (
    DEFAULT_MAX_SPREADSHEET_MEMBER_BYTES,
    SheetData,
    assert_row_has_no_formulas,
    cell_at,
    cell_to_clean_str,
    read_workbook_sheets,
)
from election_files.reading import (
    ElectionFileError,
    ElectionKind,
    OptionKind,
    ReadingNote,
)
from election_files.state_keys import (
    clean_wrapped_heading,
    infer_state_prefix_from_text,
    normalize_portal_area_key,
)

CompanionScope = Literal["global", "constituency", "county", "municipality"]

_CODE_RE = re.compile(r"^[DF]\d+$")
_CANDIDATE_PARTY_RE = re.compile(r"^(.+?)\s*\(([^()]+)\)\s*$")
_WK_FOOTNOTE_RE = re.compile(r"^(.+?)\s+im?\s+WK\s*(\d+)\s*$", re.IGNORECASE)
_YEAR_RE = re.compile(r"\b(19\d{2}|20\d{2})\b")
_STAND_DATE_RE = re.compile(
    r"\b(?:stand|ausdruck\s+vom|erstellt\s+am)\s*:?\s*"
    r"(?:\d{1,2}\.\d{1,2}\.(?:19|20)\d{2}|\d{8}|(?:19|20)\d{2})\b",
    re.IGNORECASE,
)
_ELECTION_YEAR_RE = re.compile(
    r"(?:bundestags|europa|eu|landtags|kreis|gemeinde|kommunal)wahl\w*[^0-9]{0,24}"
    r"\b(19\d{2}|20\d{2})\b",
    re.IGNORECASE,
)
_GROUP_NAMES: frozenset[str] = frozenset({"übrige", "sonstige", "wählergruppen", "ezb"})


@dataclass(frozen=True)
class CompanionOption:
    """Resolved label and semantic kind for one coded column in one scope."""

    printed_name: str
    printed_short: str | None
    kind: OptionKind
    shared_names: tuple[str, ...] = ()


def _merge_repeated_option(
    prev: CompanionOption,
    new: CompanionOption,
    *,
    code: str,
    scope_label: str,
    filename: str,
    location: str,
) -> CompanionOption:
    """Combine multiple independent candidates sharing one code, or refuse conflicts."""
    prev_is_candidate_group = prev.kind == "candidate" or bool(prev.shared_names)
    if prev_is_candidate_group and new.kind == "candidate":
        names = (prev.shared_names or (prev.printed_name,)) + (new.printed_name,)
        return CompanionOption(
            printed_name="; ".join(names),
            printed_short=None,
            kind="group",
            shared_names=names,
        )
    raise ElectionFileError(
        f"Companion {filename} ({location}) repeats code {code!r} for {scope_label} "
        f"with incompatible or duplicate entries ({prev.printed_name!r} [{prev.kind}] vs "
        f"{new.printed_name!r} [{new.kind}])"
    )


@dataclass
class CompanionMap:
    """Lookup index of coded column names loaded from one companion XLSX."""

    filename: str
    scope: CompanionScope
    election_kind: ElectionKind | None = None
    mixed_kreisfreie: bool = False
    year: int | None = None
    state_prefix: str | None = None
    global_codes: dict[str, CompanionOption] = field(default_factory=dict)
    scoped_codes: dict[str, dict[str, CompanionOption]] = field(default_factory=dict)
    wk_overrides: dict[str, dict[str, CompanionOption]] = field(default_factory=dict)
    area_names: dict[str, str] = field(default_factory=dict)
    notes: list[ReadingNote] = field(default_factory=list)

    def resolve(
        self,
        code: str,
        *,
        constituency: str | None = None,
        county_key: str | None = None,
        area_key: str | None = None,
        ags: str | None = None,
    ) -> CompanionOption | None:
        """Look up ``code`` in the companion by its scope, never by column position."""
        if self.scope == "global":
            if constituency:
                wk_num = _extract_wk_num(constituency)
                if wk_num and (override := self.wk_overrides.get(wk_num, {}).get(code)) is not None:
                    return override
            return self.global_codes.get(code)
        if self.scope == "constituency":
            if constituency and constituency in self.scoped_codes:
                return self.scoped_codes[constituency].get(code)
            wk_num = _extract_wk_num(constituency or "")
            if wk_num and wk_num in self.scoped_codes:
                return self.scoped_codes[wk_num].get(code)
            return None
        if self.scope == "county":
            for candidate in (county_key, area_key, ags[:5] if ags else None):
                if candidate and candidate in self.scoped_codes:
                    return self.scoped_codes[candidate].get(code)
            return None
        # municipality scope
        for candidate in (area_key, ags, ags[:5] if ags and ags[5:8] == "000" else None):
            if candidate and candidate in self.scoped_codes:
                return self.scoped_codes[candidate].get(code)
        return None


def _extract_wk_num(raw: str) -> str | None:
    text = raw.strip()
    if not text:
        return None
    head = text.split("-", 1)[0].strip()
    if head.isdigit():
        num = int(head)
        # Strip 2-digit state prefix in 4-digit codes such as "0116" -> "16".
        if len(head) == 4 and num >= 100:
            return str(num % 100)
        return str(num)
    return None


def _infer_meta_from_texts(
    texts: list[str],
) -> tuple[ElectionKind | None, bool, int | None, str | None]:
    joined = " ".join(texts)
    low = joined.lower()
    el_kind: ElectionKind | None = None
    mixed = False
    if "bundestagswahl" in low or "btw" in low:
        el_kind = "federal"
    elif "europawahl" in low or "euwahl" in low or re.search(r"\bew\d{2}\b", low):
        el_kind = "european"
    elif "landtagswahl" in low or "ltw" in low:
        el_kind = "state"
    elif "kreiswahl" in low:
        el_kind = "district_council"
        mixed = True
    elif "gemeindewahl" in low:
        el_kind = "municipal_council"

    cleaned_for_year = _STAND_DATE_RE.sub(" ", joined)
    year: int | None = None
    eym = _ELECTION_YEAR_RE.search(cleaned_for_year)
    if eym:
        year = int(eym.group(1))
    else:
        ym = _YEAR_RE.search(cleaned_for_year)
        if ym:
            year = int(ym.group(1))
        else:
            short = re.search(r"\b(?:btw|ew|ltw|kw|gw)(\d{2})\b", cleaned_for_year.lower())
            if short:
                year = 2000 + int(short.group(1))

    state_prefix = infer_state_prefix_from_text(joined)
    return el_kind, mixed, year, state_prefix


def _option_from_cell(raw_name: str, *, code: str, is_two_vote: bool) -> CompanionOption:
    name = clean_wrapped_heading(raw_name)
    low = name.lower()
    is_direct = is_two_vote and code.startswith("D")
    if low in _GROUP_NAMES:
        return CompanionOption(printed_name=name, printed_short=name, kind="group")
    if is_direct:
        match = _CANDIDATE_PARTY_RE.fullmatch(name)
        if match:
            party_short = match.group(2).strip()
            return CompanionOption(
                printed_name=name,
                printed_short=party_short or None,
                kind="candidate",
            )
        return CompanionOption(printed_name=name, printed_short=name, kind="candidate")
    return CompanionOption(printed_name=name, printed_short=name, kind="list")


def _is_vertical_table_sheet(sheet: SheetData) -> bool:
    for row in sheet.rows[:5]:
        labels = {clean_wrapped_heading(str(c)).lower() for c in row if isinstance(c, str) and c}
        if {"regionalschlüssel", "feld"}.issubset(labels):
            return True
    return False


def _parse_vertical_companion(
    sheets: tuple[SheetData, ...],
    *,
    filename: str,
) -> CompanionMap:
    drawing_texts = [t for s in sheets for t in s.drawing_texts]
    sheet_names = [s.name for s in sheets]
    el_kind, mixed, year, state_prefix = _infer_meta_from_texts(
        [*drawing_texts, *sheet_names, filename]
    )

    data_sheets = [s for s in sheets if _is_vertical_table_sheet(s)]
    if not data_sheets:
        raise ElectionFileError(f"No field-mapping sheets found in companion {filename}")

    # Determine county vs municipality scope from the first column heading.
    first_hdr = clean_wrapped_heading(str(cell_at(data_sheets[0].rows[0], 0) or "")).lower()
    scope: CompanionScope = "county" if first_hdr == "kreis" else "municipality"
    if scope == "county":
        mixed = True
        if el_kind is None:
            el_kind = "district_council"
    elif el_kind is None:
        el_kind = "municipal_council"

    cmap = CompanionMap(
        filename=filename,
        scope=scope,
        election_kind=el_kind,
        mixed_kreisfreie=mixed,
        year=year,
        state_prefix=state_prefix,
    )
    for dt in drawing_texts:
        cmap.notes.append(ReadingNote(code="companion_remark", message=dt, source_ref=filename))

    for sheet in data_sheets:
        hdr_row = sheet.rows[0]
        col_by_name = {
            clean_wrapped_heading(str(c)).lower(): idx
            for idx, c in enumerate(hdr_row)
            if isinstance(c, str) and c.strip()
        }
        key_col = col_by_name.get("regionalschlüssel")
        code_col = col_by_name.get("feld")
        short_col = col_by_name.get("wahlvorschlag kurzbezeichnung")
        long_col = col_by_name.get("wahlvorschlag langbezeichnung")
        cand_col = col_by_name.get("name einzelbewerberin bzw. -bewerber")
        if key_col is None or code_col is None:
            raise ElectionFileError(
                f"Companion {filename} ({sheet.name}) missing 'Regionalschlüssel' or 'Feld' column"
            )

        cur_key: str | None = None
        cur_ags: str | None = None
        for r_idx in range(1, len(sheet.rows)):
            row = sheet.rows[r_idx]
            row_no = r_idx + 1
            if not row or not any(v not in (None, "") and str(v).strip() for v in row):
                continue
            assert_row_has_no_formulas(sheet, row_no, filename=filename)

            raw_area = cell_to_clean_str(
                cell_at(row, 0),
                filename=filename,
                sheet=sheet.name,
                row_no=row_no,
                col_name="area_name",
            )
            raw_rs = cell_to_clean_str(
                cell_at(row, key_col),
                filename=filename,
                sheet=sheet.name,
                row_no=row_no,
                col_name="Regionalschlüssel",
            )
            if raw_rs:
                if scope == "county":
                    cur_key = raw_rs.zfill(5)
                    cur_ags = cur_key
                else:
                    if len(raw_rs) <= 5:
                        padded = raw_rs.zfill(5)
                    elif len(raw_rs) <= 8:
                        padded = raw_rs.zfill(8)
                    else:
                        padded = raw_rs.zfill(12)
                    area_key, ags, _assoc, _ward = normalize_portal_area_key(
                        padded, source_ref=f"{filename}:{sheet.name}:row {row_no}"
                    )
                    cur_key = area_key
                    cur_ags = ags
                if raw_area:
                    cmap.area_names[cur_key] = clean_wrapped_heading(raw_area)
                    if cur_ags:
                        cmap.area_names[cur_ags] = clean_wrapped_heading(raw_area)

            code = cell_to_clean_str(
                cell_at(row, code_col),
                filename=filename,
                sheet=sheet.name,
                row_no=row_no,
                col_name="Feld",
            )
            if not code or cur_key is None:
                continue
            short_val = (
                clean_wrapped_heading(
                    cell_to_clean_str(
                        cell_at(row, short_col),
                        filename=filename,
                        sheet=sheet.name,
                        row_no=row_no,
                        col_name="Wahlvorschlag Kurzbezeichnung",
                    )
                )
                if short_col is not None
                else ""
            )
            long_val = (
                clean_wrapped_heading(
                    cell_to_clean_str(
                        cell_at(row, long_col),
                        filename=filename,
                        sheet=sheet.name,
                        row_no=row_no,
                        col_name="Wahlvorschlag Langbezeichnung",
                    )
                )
                if long_col is not None
                else ""
            )
            cand_val = (
                clean_wrapped_heading(
                    cell_to_clean_str(
                        cell_at(row, cand_col),
                        filename=filename,
                        sheet=sheet.name,
                        row_no=row_no,
                        col_name="Name Einzelbewerberin bzw. -bewerber",
                    )
                )
                if cand_col is not None
                else ""
            )

            if cand_val:
                opt = CompanionOption(
                    printed_name=cand_val,
                    printed_short=short_val or None,
                    kind="candidate",
                )
            else:
                printed_name = long_val or short_val
                if not printed_name:
                    raise ElectionFileError(
                        f"Companion {filename} ({sheet.name}:row {row_no}) gives no name for "
                        f"code {code!r}"
                    )
                opt_kind: OptionKind = "group" if printed_name.lower() in _GROUP_NAMES else "list"
                opt = CompanionOption(
                    printed_name=printed_name,
                    printed_short=short_val or printed_name,
                    kind=opt_kind,
                )
            bucket = cmap.scoped_codes.setdefault(cur_key, {})
            if code in bucket:
                opt = _merge_repeated_option(
                    bucket[code],
                    opt,
                    code=code,
                    scope_label=cur_key,
                    filename=filename,
                    location=f"{sheet.name}:row {row_no}",
                )
            bucket[code] = opt
            if cur_ags and cur_ags != cur_key:
                cmap.scoped_codes.setdefault(cur_ags, {})[code] = opt
    return cmap


def _parse_horizontal_companion(
    sheet: SheetData,
    *,
    filename: str,
) -> CompanionMap:
    code_row_idx: int | None = None
    for idx in range(min(len(sheet.rows), 10)):
        codes_here = [
            str(c).strip()
            for c in sheet.rows[idx]
            if isinstance(c, str) and _CODE_RE.fullmatch(c.strip())
        ]
        if len(codes_here) >= 2:
            code_row_idx = idx
            break
    if code_row_idx is None:
        raise ElectionFileError(
            f"Could not locate coded column row (D1, F1, …) in companion {filename} ({sheet.name})"
        )

    assert_row_has_no_formulas(sheet, code_row_idx + 1, filename=filename)
    code_row = sheet.rows[code_row_idx]
    code_cols: list[tuple[int, str]] = []
    seen_codes: set[str] = set()
    for c_idx, raw in enumerate(code_row):
        text = str(raw).strip() if raw is not None else ""
        if _CODE_RE.fullmatch(text):
            if text in seen_codes:
                raise ElectionFileError(
                    f"Duplicate code {text!r} in companion {filename} "
                    f"({sheet.name}:row {code_row_idx + 1})"
                )
            seen_codes.add(text)
            code_cols.append((c_idx, text))
    has_f_codes = any(code.startswith("F") for _, code in code_cols)

    title_texts = [sheet.name, filename]
    for r_idx in range(code_row_idx):
        for val in sheet.rows[r_idx]:
            if isinstance(val, str) and val.strip():
                title_texts.append(clean_wrapped_heading(val))
    el_kind, mixed, year, state_prefix = _infer_meta_from_texts(title_texts)

    # Check if rows below code_row carry per-constituency mappings (BTW matrix).
    wk_col: int | None = None
    for c_idx, raw in enumerate(code_row):
        if isinstance(raw, str) and clean_wrapped_heading(raw).lower() == "wahlkreis":
            wk_col = c_idx
            break

    if wk_col is not None:
        matrix_rows: list[tuple[int, str, tuple[object, ...]]] = []
        for r_idx in range(code_row_idx + 1, len(sheet.rows)):
            row = sheet.rows[r_idx]
            wk_val = str(cell_at(row, wk_col) or "").strip()
            if wk_val and wk_val != "…":
                matrix_rows.append((r_idx + 1, clean_wrapped_heading(wk_val), row))
        if matrix_rows:
            cmap = CompanionMap(
                filename=filename,
                scope="constituency",
                election_kind=el_kind,
                mixed_kreisfreie=mixed,
                year=year,
                state_prefix=state_prefix,
            )
            seen_wks: set[str] = set()
            for row_no, wk_label, row in matrix_rows:
                assert_row_has_no_formulas(sheet, row_no, filename=filename)
                wk_num = _extract_wk_num(wk_label)
                if wk_label in seen_wks or (wk_num is not None and wk_num in seen_wks):
                    raise ElectionFileError(
                        f"Duplicate constituency {wk_label!r} in companion {filename} "
                        f"({sheet.name}:row {row_no})"
                    )
                seen_wks.add(wk_label)
                if wk_num is not None:
                    seen_wks.add(wk_num)
                for c_idx, code in code_cols:
                    val = str(cell_at(row, c_idx) or "").strip()
                    if not val or val == "…":
                        continue
                    opt = _option_from_cell(val, code=code, is_two_vote=has_f_codes)
                    cmap.scoped_codes.setdefault(wk_label, {})[code] = opt
                    if wk_num:
                        cmap.scoped_codes.setdefault(wk_num, {})[code] = opt
            return cmap

    # Otherwise global 2-row layout: names sit in the row immediately above code_row.
    if code_row_idx == 0:
        raise ElectionFileError(
            f"Companion {filename} ({sheet.name}) has no party-name row above codes"
        )
    assert_row_has_no_formulas(sheet, code_row_idx, filename=filename)
    name_row = sheet.rows[code_row_idx - 1]
    cmap = CompanionMap(
        filename=filename,
        scope="global",
        election_kind=el_kind,
        mixed_kreisfreie=mixed,
        year=year,
        state_prefix=state_prefix,
    )
    for c_idx, code in code_cols:
        val = str(cell_at(name_row, c_idx) or "").strip()
        if not val:
            continue
        cmap.global_codes[code] = _option_from_cell(val, code=code, is_two_vote=has_f_codes)

    # Parse optional per-constituency footnote overrides below code_row (e.g. "Farysei im WK 03").
    for r_idx in range(code_row_idx + 1, len(sheet.rows)):
        row = sheet.rows[r_idx]
        for c_idx, code in code_cols:
            val = str(cell_at(row, c_idx) or "").strip()
            if not val:
                continue
            match = _WK_FOOTNOTE_RE.fullmatch(val)
            if match:
                cand_name = match.group(1).strip()
                wk_num = str(int(match.group(2)))
                cmap.wk_overrides.setdefault(wk_num, {})[code] = CompanionOption(
                    printed_name=cand_name,
                    printed_short=cand_name,
                    kind="candidate",
                )
    return cmap


def _option_from_dict(raw: Mapping[str, Any]) -> CompanionOption:
    return CompanionOption(
        printed_name=str(raw["printed_name"]),
        printed_short=str(raw["printed_short"]) if raw.get("printed_short") is not None else None,
        kind=cast(OptionKind, raw["kind"]),
        shared_names=tuple(str(n) for n in raw.get("shared_names", ())),
    )


def companion_map_from_dict(data: Mapping[str, Any]) -> CompanionMap:
    """Reconstruct a :class:`CompanionMap` from plain JSON-decoded dictionary data."""
    return CompanionMap(
        filename=str(data["filename"]),
        scope=cast(CompanionScope, data["scope"]),
        election_kind=cast(ElectionKind | None, data.get("election_kind")),
        mixed_kreisfreie=bool(data.get("mixed_kreisfreie", False)),
        year=int(data["year"]) if data.get("year") is not None else None,
        state_prefix=str(data["state_prefix"]) if data.get("state_prefix") is not None else None,
        global_codes={k: _option_from_dict(v) for k, v in data.get("global_codes", {}).items()},
        scoped_codes={
            sk: {ck: _option_from_dict(cv) for ck, cv in inner.items()}
            for sk, inner in data.get("scoped_codes", {}).items()
        },
        wk_overrides={
            wk: {ck: _option_from_dict(cv) for ck, cv in inner.items()}
            for wk, inner in data.get("wk_overrides", {}).items()
        },
        area_names={str(k): str(v) for k, v in data.get("area_names", {}).items()},
        notes=[
            ReadingNote(
                code=str(n["code"]),
                message=str(n["message"]),
                source_ref=str(n["source_ref"]) if n.get("source_ref") is not None else None,
            )
            for n in data.get("notes", ())
        ],
    )


@lru_cache(maxsize=16)
def _read_companion_cached(
    resolved_path: str,
    mtime_ns: int,
    size: int,
    max_member_bytes: int,
) -> CompanionMap:
    del mtime_ns, size
    path = Path(resolved_path)
    sheets = read_workbook_sheets(path, max_member_bytes=max_member_bytes)
    if any(_is_vertical_table_sheet(s) for s in sheets):
        return _parse_vertical_companion(sheets, filename=path.name)
    return _parse_horizontal_companion(sheets[0], filename=path.name)


def read_companion_xlsx(
    path: Path,
    *,
    max_member_bytes: int = DEFAULT_MAX_SPREADSHEET_MEMBER_BYTES,
) -> CompanionMap:
    """Read a ``wahlen-sh.de`` companion XLSX and return a code-keyed ``CompanionMap``."""
    try:
        st = path.stat()
    except OSError as exc:
        raise ElectionFileError(f"Cannot read companion file {path.name}: {exc}") from exc
    return _read_companion_cached(str(path.resolve()), st.st_mtime_ns, st.st_size, max_member_bytes)
