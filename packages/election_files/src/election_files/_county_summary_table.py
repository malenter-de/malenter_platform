"""Reader for municipality-per-row county/municipal election summary workbooks.

Reads tables formatted like the statistical office's printed municipality tables
(multi-row grouped headers with ``Gemeinde Nr./Name``, ``Wahlberechtigte``,
``Wählerinnen/Wähler`` including ``Briefwahl``, ``ungültig``/``gültig``, and
``Von den gültigen Stimmen entfallen auf ...``), where dashes denote ``None``
and integers may be stored as text. Knows no municipality, year, or key.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, cast

from election_files.excel_io import (
    SheetData,
    assert_row_has_no_formulas,
    cell_at,
    cell_to_clean_str,
    extra_sheet_notes,
)
from election_files.federal_checks import RowCheckInput, validate_contest_options
from election_files.federal_columns import clean_optional_label, parse_query_key
from election_files.reading import (
    ELECTION_KINDS,
    RESULT_STATUSES,
    Contest,
    DocumentMeta,
    ElectionFileError,
    ElectionKind,
    ElectionMeta,
    Option,
    OptionKind,
    OptionVote,
    PostalMode,
    Reading,
    ReadingNote,
    ResultStatus,
    Unit,
    UnitContestResult,
    UnknownColumnError,
)
from election_files.state_keys import (
    ags_matches_query,
    build_state_areas,
    clean_wrapped_heading,
    make_turnout,
    resolve_reading_election_kind,
    unit_election_kind_for_area,
)
from election_files.zip_io import sha256_file

_OVERRIDES_PATH = Path(__file__).with_name("summary_header_overrides.json")
_DASH_TOKENS = frozenset({"-", "–", "—", "_"})
_INT_STR_RE = re.compile(r"^-?\d+$")
_GROUP_SUMMARY_NAMES = frozenset(
    {"wählergruppen", "waelergruppen", "waehlergruppen", "andere", "sonstige", "übrige"}
)


@dataclass(frozen=True)
class SummaryHeaderOverride:
    """SHA-256-pinned heading correction for a mirrored summary workbook."""

    sha256: str
    description_document: str
    election_kind: ElectionKind | None
    mixed_kreisfreie: bool
    election_date: date | None
    year: int | None
    result_status: ResultStatus
    note: str
    column_renames: Mapping[int, tuple[str, str]]


@dataclass(frozen=True)
class _SummarySpec:
    data_start_idx: int
    roles: Mapping[str, int]
    options: tuple[tuple[int, Option], ...]
    notes: tuple[ReadingNote, ...]
    election_kind: ElectionKind | None
    mixed_kreisfreie: bool
    election_date: date | None
    year: int | None
    result_status: ResultStatus


def _load_summary_overrides(path: Path = _OVERRIDES_PATH) -> dict[str, SummaryHeaderOverride]:
    if not path.is_file():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ElectionFileError(f"Invalid summary header override table in {path.name}")
    out: dict[str, SummaryHeaderOverride] = {}
    for digest, entry in raw.items():
        if not isinstance(digest, str) or len(digest) != 64:
            raise ElectionFileError(f"Invalid SHA-256 key {digest!r} in {path.name}")
        el_kind = entry.get("election_kind")
        if el_kind is not None and el_kind not in ELECTION_KINDS:
            raise ElectionFileError(f"Invalid election_kind {el_kind!r} in {path.name}")
        status = entry.get("result_status", "unstated")
        if status not in RESULT_STATUSES:
            raise ElectionFileError(f"Invalid result_status {status!r} in {path.name}")
        raw_date = entry.get("election_date")
        renames: dict[int, tuple[str, str]] = {}
        for col_s, spec in entry.get("column_renames", {}).items():
            renames[int(col_s)] = (str(spec["from"]), str(spec["to"]))
        out[digest] = SummaryHeaderOverride(
            sha256=digest,
            description_document=str(entry["description_document"]),
            election_kind=cast(ElectionKind | None, el_kind),
            mixed_kreisfreie=bool(entry.get("mixed_kreisfreie", False)),
            election_date=date.fromisoformat(raw_date) if raw_date else None,
            year=int(entry["year"]) if entry.get("year") is not None else None,
            result_status=cast(ResultStatus, status),
            note=str(entry["note"]),
            column_renames=renames,
        )
    return out


def is_municipality_summary_table(sheet: SheetData) -> bool:
    """Return True when ``sheet`` starts with a grouped municipality summary header."""
    top_texts = " ".join(
        clean_wrapped_heading(str(c)).lower()
        for row in sheet.rows[:5]
        for c in row
        if isinstance(c, str) and c.strip()
    )
    return (
        "statistische kennziffer" not in top_texts
        and "stat. kennziffer" not in top_texts
        and "wahlberechtigte" in top_texts
        and "von den gültigen stimmen entfallen auf" in top_texts
        and ("wählerinnen/wähler" in top_texts or "wähler" in top_texts)
    )


def parse_summary_int(
    value: Any, *, filename: str, sheet: str, row_no: int, col_name: str
) -> int | None:
    """Parse an integer or dash-as-None cell from a municipality summary table."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise ElectionFileError(
            f"Unexpected boolean {value!r} in {col_name!r} ({filename}:{sheet}:row {row_no})"
        )
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if value.is_integer():
            return int(value)
        raise ElectionFileError(
            f"Non-integer float {value!r} in {col_name!r} ({filename}:{sheet}:row {row_no})"
        )
    if isinstance(value, str):
        cleaned = value.strip()
        if not cleaned or cleaned in _DASH_TOKENS:
            return None
        compact = cleaned.replace(" ", "").replace("\u00a0", "")
        if _INT_STR_RE.fullmatch(compact):
            return int(compact)
        raise ElectionFileError(
            f"Malformed integer {value!r} in {col_name!r} ({filename}:{sheet}:row {row_no})"
        )
    raise ElectionFileError(
        f"Unsupported cell type {type(value).__name__} in {col_name!r} "
        f"({filename}:{sheet}:row {row_no})"
    )


def _normalize_summary_key(
    raw_key: str,
    *,
    state_prefix: str | None,
    filename: str,
    sheet_name: str,
    row_no: int,
) -> str:
    digits = re.sub(r"\s+", "", raw_key.strip())
    if not digits.isascii() or not digits.isdigit():
        raise ElectionFileError(
            f"Malformed municipality key {raw_key!r} in {filename} ({sheet_name}:row {row_no})"
        )
    if len(digits) == 8:
        return digits
    if len(digits) == 5:
        if state_prefix is None or len(state_prefix) != 3 or not state_prefix.isdigit():
            raise ElectionFileError(
                f"5-digit municipality key {raw_key!r} requires a 3-digit state_prefix "
                f"in {filename} ({sheet_name}:row {row_no})"
            )
        return f"{state_prefix}{digits}"
    raise ElectionFileError(
        f"Unsupported municipality key {raw_key!r} in {filename} ({sheet_name}:row {row_no})"
    )


def _detect_header_end(sheet: SheetData) -> int:
    """Return the 0-based index of the first data row below the multi-row header."""
    for idx in range(1, min(len(sheet.rows), 10)):
        raw0 = cell_at(sheet.rows[idx], 0)
        if raw0 is None:
            continue
        s0 = re.sub(r"\s+", "", str(raw0).strip())
        if s0.isascii() and s0.isdigit() and len(s0) in {5, 8}:
            return idx
    raise ElectionFileError(f"Could not locate first data row in summary table ({sheet.name})")


def _parse_summary_spec(
    sheet: SheetData,
    *,
    filename: str,
    override: SummaryHeaderOverride | None,
) -> _SummarySpec:
    data_start = _detect_header_end(sheet)
    width = max(len(sheet.rows[r]) for r in range(data_start))
    rows_txt = [
        [clean_wrapped_heading(str(cell_at(sheet.rows[r], c) or "")) for c in range(width)]
        for r in range(data_start)
    ]

    # Carry top-row group banners rightward until the next non-empty top-row heading.
    group_banner: list[str] = [""] * width
    cur_group = ""
    for c in range(width):
        top = rows_txt[0][c]
        if top:
            cur_group = top
        group_banner[c] = cur_group

    roles: dict[str, int] = {}
    options: list[tuple[int, Option]] = []
    seen_opt_names: set[str] = set()
    notes: list[ReadingNote] = []

    if override is not None:
        notes.append(ReadingNote(code="source_remark", message=override.note))

    for c in range(width):
        grp = group_banner[c].lower()
        sub_parts = [rows_txt[r][c] for r in range(1, data_start) if rows_txt[r][c]]
        sub_joined = " ".join(sub_parts)
        sub_low = sub_joined.lower()

        if grp.startswith("gem") and ("nr" in grp or sub_low in {"nr", "nr."}):
            if "municipality_key" not in roles:
                roles["municipality_key"] = c
            else:
                roles["repeated_municipality_key"] = c
            continue
        if grp.startswith("gemeinde") and sub_low == "name":
            roles["municipality_name"] = c
            continue
        if grp.startswith("wahlberechtigte"):
            if "insgesamt" in sub_low:
                roles["entitled"] = c
            elif "ohne" in sub_low:
                roles["entitled_without_card"] = c
            elif "mit" in sub_low:
                roles["entitled_with_card"] = c
            elif "18.3" in sub_low or "gkwo" in sub_low or "§" in sub_low:
                roles["entitled_added"] = c
            else:
                raise UnknownColumnError(f"{group_banner[c]} / {sub_joined}", member=filename)
            continue
        if grp.startswith(("wähler", "waehler")):
            if "insgesamt" in sub_low:
                roles["voters"] = c
            elif "briefwahl" in sub_low:
                roles["voters_postal"] = c
            elif "ohne" in sub_low:
                roles["voters_without_card"] = c
            elif "mit" in sub_low:
                roles["voters_ballot_box_with_card"] = c
            else:
                raise UnknownColumnError(f"{group_banner[c]} / {sub_joined}", member=filename)
            continue
        if grp in {"gültige stimmen", "gueltige stimmen"}:
            roles["valid"] = c
            continue
        if "ungüeltig" in grp or "ungültig" in grp or "ungültig" in sub_low:
            if sub_low in {"nr", "nr."}:
                roles["repeated_municipality_key"] = c
            elif "gültig" in sub_low and "ungültig" not in sub_low:
                roles["valid"] = c
            else:
                roles["invalid"] = c
            continue
        if grp == "stimmen":
            if "ungültig" in sub_low:
                roles["invalid"] = c
            elif "gültig" in sub_low:
                roles["valid"] = c
            else:
                raise UnknownColumnError(f"{group_banner[c]} / {sub_joined}", member=filename)
            continue
        if "von den gültigen stimmen" in grp:
            if sub_low in {"nr", "nr."}:
                roles["repeated_municipality_key"] = c
                continue
            if sub_low in {"gültig", "gueltig", "gueltigestimmen", "gültige stimmen"}:
                roles["valid"] = c
                continue
            if not sub_joined:
                raise ElectionFileError(
                    f"Empty option heading at column {c + 1} in {filename} ({sheet.name})"
                )
            opt_name = sub_joined
            if override is not None and c in override.column_renames:
                exp_from, new_to = override.column_renames[c]
                if opt_name != exp_from:
                    raise ElectionFileError(
                        f"Header override mismatch at column {c + 1} of {filename}: "
                        f"expected {exp_from!r}, got {opt_name!r}"
                    )
                opt_name = new_to
            norm = opt_name.casefold()
            if norm in seen_opt_names:
                raise ElectionFileError(
                    f"Duplicate option heading {opt_name!r} in {filename} ({sheet.name})"
                )
            seen_opt_names.add(norm)
            opt_kind: OptionKind = "group" if norm in _GROUP_SUMMARY_NAMES else "list"
            opt = Option(len(options) + 1, opt_kind, opt_name, opt_name, opt_name)
            options.append((c, opt))
            continue
        raise UnknownColumnError(f"{group_banner[c]} / {sub_joined}", member=filename)

    for req in ("municipality_key", "entitled", "voters", "valid"):
        if req not in roles:
            raise ElectionFileError(
                f"Missing required column {req!r} in summary table {filename} ({sheet.name})"
            )
    if not options:
        raise ElectionFileError(f"No option columns found in {filename} ({sheet.name})")

    return _SummarySpec(
        data_start_idx=data_start,
        roles=roles,
        options=tuple(options),
        notes=tuple(notes),
        election_kind=override.election_kind if override else None,
        mixed_kreisfreie=override.mixed_kreisfreie if override else True,
        election_date=override.election_date if override else None,
        year=override.year if override else None,
        result_status=override.result_status if override else "unstated",
    )


def read_municipality_summary_table(
    path: Path,
    sheets: tuple[SheetData, ...],
    *,
    key: str | None = None,
    publisher_url: str | None = None,
    state_prefix: str | None = None,
    extra_overrides: Mapping[str, SummaryHeaderOverride] | None = None,
) -> Reading:
    """Read one municipality-per-row county/municipal election summary workbook."""
    query_key = parse_query_key(key) if key is not None else None
    digest = sha256_file(path)
    sheet = sheets[0]

    override: SummaryHeaderOverride | None = (
        extra_overrides.get(digest)
        if extra_overrides and digest in extra_overrides
        else _load_summary_overrides().get(digest)
    )
    spec = _parse_summary_spec(sheet, filename=path.name, override=override)
    roles = spec.roles
    key_col = roles["municipality_key"]
    rep_key_col = roles.get("repeated_municipality_key")
    has_postal_col = "voters_postal" in roles

    notes: list[ReadingNote] = [*spec.notes, *extra_sheet_notes(sheets)]
    matched_rows: list[tuple[str, str, tuple[Any, ...], int]] = []
    check_inputs: list[RowCheckInput] = []
    has_any_data_row = False

    for r_idx in range(spec.data_start_idx, len(sheet.rows)):
        row = sheet.rows[r_idx]
        row_no = r_idx + 1
        if not row or not any(v not in (None, "") and str(v).strip() for v in row):
            continue
        raw_key = cell_to_clean_str(
            cell_at(row, key_col),
            filename=path.name,
            sheet=sheet.name,
            row_no=row_no,
            col_name="Gemeinde Nr.",
        )
        if not raw_key:
            continue
        has_any_data_row = True
        ags = _normalize_summary_key(
            raw_key,
            state_prefix=state_prefix,
            filename=path.name,
            sheet_name=sheet.name,
            row_no=row_no,
        )
        if query_key is not None and not ags_matches_query(query_key, ags):
            continue

        assert_row_has_no_formulas(sheet, row_no, filename=path.name)
        if rep_key_col is not None:
            rep_raw = cell_to_clean_str(
                cell_at(row, rep_key_col),
                filename=path.name,
                sheet=sheet.name,
                row_no=row_no,
                col_name="Gem. Nr.",
            )
            if rep_raw:
                rep_ags = _normalize_summary_key(
                    rep_raw,
                    state_prefix=state_prefix,
                    filename=path.name,
                    sheet_name=sheet.name,
                    row_no=row_no,
                )
                if rep_ags != ags:
                    raise ElectionFileError(
                        f"Municipality key mismatch ({raw_key!r} vs {rep_raw!r}) in "
                        f"{path.name} ({sheet.name}:row {row_no})"
                    )

        source_ref = f"{sheet.name}:row {row_no}"

        def _int_role(
            role_name: str, _row: tuple[Any, ...] = row, _rno: int = row_no
        ) -> int | None:
            idx = roles.get(role_name)
            if idx is None:
                return None
            return parse_summary_int(
                cell_at(_row, idx),
                filename=path.name,
                sheet=sheet.name,
                row_no=_rno,
                col_name=role_name,
            )

        turnout = make_turnout(
            filename=path.name,
            source_ref=source_ref,
            entitled=_int_role("entitled"),
            entitled_without_card=_int_role("entitled_without_card"),
            entitled_with_card=_int_role("entitled_with_card"),
            entitled_added=_int_role("entitled_added"),
            voters=_int_role("voters"),
            voters_without_card=_int_role("voters_without_card"),
            voters_ballot_box_with_card=_int_role("voters_ballot_box_with_card"),
            voters_postal=_int_role("voters_postal"),
            invalid=_int_role("invalid"),
            valid=_int_role("valid"),
        )
        votes: list[OptionVote] = []
        for col_idx, opt in spec.options:
            v_int = parse_summary_int(
                cell_at(row, col_idx),
                filename=path.name,
                sheet=sheet.name,
                row_no=row_no,
                col_name=opt.source_column,
            )
            if v_int is not None:
                votes.append(OptionVote(option_position=opt.position, votes=v_int))

        uc = UnitContestResult(
            contest_kind="single",
            contest_position=1,
            turnout=turnout,
            votes=tuple(votes),
        )
        matched_rows.append((ags, source_ref, row, row_no))
        check_inputs.append(RowCheckInput(source_ref=source_ref, contest_results=(uc,)))

    if not has_any_data_row:
        raise ElectionFileError(
            f"Summary table {path.name} ({sheet.name}) contains headings but no data rows"
        )

    initial_contest = Contest(
        kind="single",
        position=1,
        options=tuple(opt for _, opt in spec.options),
        votes_per_voter=None,
    )
    checked_contests, checked_ucs, val_notes = validate_contest_options(
        (initial_contest,),
        check_inputs,
        member_name=f"{path.name}:{sheet.name}",
    )
    notes.extend(val_notes)

    printed_totals: list[Unit] = []
    for (ags, source_ref, row, row_no), ucs in zip(matched_rows, checked_ucs, strict=True):
        uc = ucs[0]
        t = uc.turnout
        postal_mode: PostalMode | None = (
            "included"
            if has_postal_col
            and (
                t.voters_postal is not None
                or (
                    t.voters is not None
                    and t.voters_without_card is not None
                    and t.voters_without_card + (t.voters_ballot_box_with_card or 0) == t.voters
                )
            )
            else None
        )
        if postal_mode is None:
            notes.append(
                ReadingNote(
                    code="postal_mode_unstated",
                    message=f"File does not state postal-vote coverage for municipality total {ags}",
                    source_ref=source_ref,
                )
            )
        muni_name = (
            clean_optional_label(
                cell_to_clean_str(
                    cell_at(row, roles["municipality_name"]),
                    filename=path.name,
                    sheet=sheet.name,
                    row_no=row_no,
                    col_name="Gemeinde Name",
                )
            )
            if "municipality_name" in roles
            else None
        )
        areas = build_state_areas(ags=ags, area_key=ags, municipality_name=muni_name)
        u_el_kind = unit_election_kind_for_area(
            spec.election_kind, mixed_kreisfreie=spec.mixed_kreisfreie, ags=ags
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
                contests=(uc,),
                election_kind=u_el_kind,
            )
        )

    if query_key is not None and not printed_totals:
        notes.append(
            ReadingNote(
                code="key_not_found",
                message=f"Official key {query_key.raw!r} matched no rows in {path.name}",
            )
        )

    reading_el_kind = resolve_reading_election_kind(
        spec.election_kind,
        mixed_kreisfreie=spec.mixed_kreisfreie,
        units=[],
        printed_totals=printed_totals,
        notes=notes,
    )
    return Reading(
        document=DocumentMeta(sha256=digest, filename=path.name, publisher_url=publisher_url),
        election=ElectionMeta(
            kind=reading_el_kind,
            election_date=spec.election_date,
            year=spec.year,
            round=None,
        ),
        result_status=spec.result_status,
        contests=checked_contests,
        units=(),
        printed_totals=tuple(printed_totals),
        notes=tuple(notes),
    )


__all__ = [
    "SummaryHeaderOverride",
    "is_municipality_summary_table",
    "parse_summary_int",
    "read_municipality_summary_table",
]
