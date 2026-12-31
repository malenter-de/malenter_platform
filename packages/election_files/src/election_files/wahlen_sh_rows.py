"""Header parsing, key resolution and coded-column resolution for ``wahlen-sh.de`` CSVs."""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass

from election_files.federal_columns import clean_optional_label, parse_optional_int
from election_files.reading import (
    ContestKind,
    ElectionFileError,
    ElectionKind,
    Option,
    OptionVote,
    ReadingNote,
    UnknownColumnError,
)
from election_files.state_keys import (
    is_independent_city_ags,
    normalize_portal_area_key,
    parse_statistical_key,
)
from election_files.wahlen_sh_companion import CompanionMap, CompanionOption

_CODE_D_RE = re.compile(r"^D(\d+)$")
_CODE_F_RE = re.compile(r"^F(\d+)$")

_STRUCTURAL_HEADINGS: dict[str, str] = {
    "wahlbezirk": "unit_key",
    "wahlbezirk nr.": "unit_key",
    "erfassungsgebietsnummer": "unit_key",
    "wahlbezirksart": "unit_kind",
    "erfassungsgebietsart": "unit_kind",
    "ortsteil": "locality_name",
    "gemeinde": "municipality_col",
    "gemeinde/amt nr.": "area_code",
    "amt": "association_name",
    "verwaltungsgemeinschaft": "admin_union_name",
    "landkreis": "district_name",
    "wahlkreis": "constituency",
    "wahlkreisnummer": "constituency_code",
    "ausgezaehlt abweichend gebiet": "merged_target_unit",
    "ausgezaehlt abweichend ags": "merged_target_ags",
    "ausbleibend": "omitted_flag",
    "wahlberechtigte gesamt (a)": "entitled",
    "wahlberechtigte ohne wahlschein (a1)": "entitled_without_card",
    "wahlberechtigte mit wahlschein (a2)": "entitled_with_card",
    "wahlberechtigte nicht im wvz (a3)": "entitled_added",
    "wahlberechtigte nicht im waehlerverzeichnis (a3)": "entitled_added",
    "waehler gesamt (b)": "voters",
    "waehlende gesamt (b)": "voters",
    "waehler ohne wahlschein": "voters_without_card",
    "waehlende ohne wahlschein": "voters_without_card",
    "urnenwaehlende laut stimmabgabevermerk im waehlerverzeichnis (b1)": "voters_without_card",
    "waehler mit wahlschein": "voters_with_card",
    "waehlende mit wahlschein": "voters_with_card",
    "urnenwaehler mit wahlschein in urnenwahllokal": "voters_ballot_box_with_card",
    "urnenwaehlende mit wahlschein in urnenwahllokal": "voters_ballot_box_with_card",
    "urnenwaehlende mit wahlschein (b2a)": "voters_ballot_box_with_card",
    "briefwaehler mit wahlschein in urnenwahllokal": "voters_postal",
    "briefwaehlende mit wahlschein in urnenwahllokal": "voters_postal",
    "briefwaehlende (b2b)": "voters_postal",
    "direktstimmen ungueltige (c)": "first_invalid",
    "direktstimmen gueltige (d)": "first_valid",
    "stimmen ungueltige (c)": "single_invalid",
    "stimmen gueltige (d)": "single_valid",
    "listenstimmen ungueltige (e)": "second_invalid",
    "listenstimmen gueltige (f)": "second_valid",
}


@dataclass(frozen=True)
class ParsedCsvHeader:
    """Located structural and coded column indices of one ``wahlen-sh.de`` CSV."""

    roles: dict[str, int]
    d_cols: tuple[tuple[int, str], ...]
    f_cols: tuple[tuple[int, str], ...]
    trailing_empty: tuple[int, ...]
    expected_width: int
    headings: tuple[str, ...]


@dataclass(frozen=True)
class RowIdentity:
    """Administrative and electoral identity extracted from one portal CSV row."""

    area_key: str
    ags: str
    association: str | None
    ward: str | None
    district_number: str
    is_postal: bool
    constituency: str | None
    county_key: str
    municipality_name: str | None
    district_name: str | None
    association_name: str | None
    admin_union_name: str | None = None
    association_prefix: str | None = None
    key_mismatch_note: ReadingNote | None = None


def csv_cell(row: list[str], roles: dict[str, int], role: str) -> str:
    """Return the trimmed cell string for ``role``, or ``""`` when absent."""
    idx = roles.get(role)
    if idx is None or idx >= len(row):
        return ""
    return row[idx].strip()


def parse_csv_header(header_cells: list[str], *, filename: str) -> ParsedCsvHeader:
    """Parse a ``wahlen-sh.de`` CSV header strictly by printed heading and code."""
    end = len(header_cells)
    while end > 0 and not header_cells[end - 1].strip():
        end -= 1
    trailing_empty = tuple(range(end, len(header_cells)))

    roles: dict[str, int] = {}
    d_cols: list[tuple[int, str]] = []
    f_cols: list[tuple[int, str]] = []
    seen_codes: set[str] = set()
    unknown_headings: list[str] = []

    for idx in range(end):
        raw = header_cells[idx].strip()
        if not raw:
            unknown_headings.append("")
            continue
        if _CODE_D_RE.fullmatch(raw):
            if raw in seen_codes:
                raise ElectionFileError(f"Duplicate coded column {raw!r} in {filename}")
            seen_codes.add(raw)
            d_cols.append((idx, raw))
            continue
        if _CODE_F_RE.fullmatch(raw):
            if raw in seen_codes:
                raise ElectionFileError(f"Duplicate coded column {raw!r} in {filename}")
            seen_codes.add(raw)
            f_cols.append((idx, raw))
            continue
        role = _STRUCTURAL_HEADINGS.get(raw.lower())
        if role is None:
            unknown_headings.append(raw)
            continue
        if role in roles:
            raise ElectionFileError(f"Duplicate column {raw!r} in {filename}")
        roles[role] = idx

    for req in ("unit_key", "unit_kind", "entitled", "voters"):
        if req not in roles:
            raise ElectionFileError(
                f"File {filename!r} does not fit format 'wahlen_sh_csv': "
                f"Missing required column role {req!r} in {filename}"
            )
    if not d_cols:
        raise ElectionFileError(
            f"File {filename!r} does not fit format 'wahlen_sh_csv': "
            f"No coded option columns (D1, …) found in {filename}"
        )
    if "single_valid" not in roles and "first_valid" not in roles:
        raise ElectionFileError(
            f"File {filename!r} does not fit format 'wahlen_sh_csv': "
            f"Missing valid-votes column (D) in {filename}"
        )
    if f_cols and "second_valid" not in roles:
        raise ElectionFileError(
            f"File {filename!r} does not fit format 'wahlen_sh_csv': "
            f"Missing second-vote valid column (F) in {filename}"
        )
    if unknown_headings:
        raise UnknownColumnError(unknown_headings[0], member=filename)

    return ParsedCsvHeader(
        roles=roles,
        d_cols=tuple(d_cols),
        f_cols=tuple(f_cols),
        trailing_empty=trailing_empty,
        expected_width=len(header_cells),
        headings=tuple(c.strip() for c in header_cells),
    )


def _detect_municipality_col_is_numeric(
    rows: list[tuple[int, list[str]]], roles: dict[str, int]
) -> bool:
    idx = roles.get("municipality_col")
    if idx is None:
        return False
    for _, row in rows:
        if idx < len(row):
            val = row[idx].strip()
            if val:
                return val.isascii() and val.isdigit()
    return False


def _infer_constituency_and_ward(
    row: list[str],
    roles: dict[str, int],
    *,
    area_ward: str | None,
    ags: str,
    association: str | None,
) -> tuple[str | None, str | None]:
    wk = clean_optional_label(csv_cell(row, roles, "constituency"))
    wk_code = clean_optional_label(csv_cell(row, roles, "constituency_code"))
    if wk_code is not None:
        if len(wk_code) == 14 and wk_code.isdigit():
            return None, wk_code[12:14]
        if (
            len(wk_code) == 7
            and wk_code.isdigit()
            and is_independent_city_ags(ags, association=association)
            and wk_code[:5] == ags[:5]
        ):
            return None, wk_code[5:7]
        ward = None if (area_ward is not None and wk_code.endswith(area_ward)) else area_ward
        return wk_code, ward
    if wk is not None:
        ward = (
            None
            if (area_ward is not None and wk.isdigit() and wk.endswith(area_ward))
            else area_ward
        )
        return wk, ward
    return None, area_ward


def resolve_row_identities(
    numbered_rows: list[tuple[int, list[str]]],
    header: ParsedCsvHeader,
    *,
    filename: str,
    state_prefix: str | None,
    companion: CompanionMap,
) -> tuple[
    list[tuple[int, list[str], RowIdentity]],
    set[str],
    dict[str, list[str]],
    dict[tuple[str, str], list[str]],
    dict[tuple[str, str], list[str]],
]:
    """Validate row widths and resolve official area keys and postal indices across all rows."""
    roles = header.roles
    muni_is_numeric = _detect_municipality_col_is_numeric(numbered_rows, roles)

    name_to_ags: dict[tuple[str, str], set[str]] = defaultdict(set)
    amt_name_postal: dict[tuple[str, str], list[str]] = defaultdict(list)
    vg_name_postal: dict[tuple[str, str], list[str]] = defaultdict(list)

    if not muni_is_numeric and "area_code" not in roles:
        if not state_prefix:
            raise ElectionFileError(
                f"Cannot determine 3-digit state/region prefix for {filename} "
                f"(companion {companion.filename})"
            )
        for line_no, row in numbered_rows:
            if not row or not any(c.strip() for c in row):
                continue
            source_ref = f"{filename}:line {line_no}"
            art = csv_cell(row, roles, "unit_kind").upper()
            sk = parse_statistical_key(csv_cell(row, roles, "unit_key"), source_ref=source_ref)
            dist = csv_cell(row, roles, "district_name")
            muni = csv_cell(row, roles, "municipality_col")
            amt = csv_cell(row, roles, "association_name")
            vg = csv_cell(row, roles, "admin_union_name")
            if art != "BRIEFWAHLBEZIRK":
                ags = f"{state_prefix}{sk.county}{sk.municipality}"
                if muni:
                    name_to_ags[(dist, muni)].add(ags)
            elif not muni:
                pkey = f"{state_prefix}{sk.county}{sk.municipality}"
                if amt and pkey not in amt_name_postal[(dist, amt)]:
                    amt_name_postal[(dist, amt)].append(pkey)
                if vg and pkey not in vg_name_postal[(dist, vg)]:
                    vg_name_postal[(dist, vg)].append(pkey)

    unique_name_ags: dict[tuple[str, str], str] = {
        k: next(iter(v)) for k, v in name_to_ags.items() if len(v) == 1
    }

    identities: list[tuple[int, list[str], RowIdentity]] = []
    postal_by_ags: set[str] = set()
    postal_by_amt_prefix: dict[str, list[str]] = defaultdict(list)

    for line_no, row in numbered_rows:
        if not row or not any(c.strip() for c in row):
            continue
        source_ref = f"{filename}:line {line_no}"
        if len(row) != header.expected_width:
            raise ElectionFileError(
                f"Row has {len(row)} columns, expected {header.expected_width} ({source_ref})"
            )
        for empty_idx in header.trailing_empty:
            if row[empty_idx].strip():
                raise ElectionFileError(
                    f"Unexpected data {row[empty_idx]!r} in trailing empty column "
                    f"{empty_idx + 1} ({source_ref})"
                )

        art = csv_cell(row, roles, "unit_kind").upper()
        if art not in {"STIMMBEZIRK", "BRIEFWAHLBEZIRK"}:
            raise ElectionFileError(f"Unknown unit kind {art!r} ({source_ref})")
        is_postal = art == "BRIEFWAHLBEZIRK"

        raw_unit_key = csv_cell(row, roles, "unit_key")
        sk = parse_statistical_key(raw_unit_key, source_ref=source_ref)
        area_ward: str | None = None
        association: str | None = None
        muni_name: str | None = None
        has_numeric_area = "area_code" in roles or muni_is_numeric

        if "area_code" in roles:
            area_key, ags, association, area_ward = normalize_portal_area_key(
                csv_cell(row, roles, "area_code"), source_ref=source_ref
            )
        elif muni_is_numeric:
            area_key, ags, association, area_ward = normalize_portal_area_key(
                csv_cell(row, roles, "municipality_col"), source_ref=source_ref
            )
        else:
            dist = csv_cell(row, roles, "district_name")
            muni = csv_cell(row, roles, "municipality_col")
            muni_name = clean_optional_label(muni)
            if is_postal and muni and (dist, muni) in unique_name_ags:
                ags = unique_name_ags[(dist, muni)]
            elif is_postal and sk.municipality == "900":
                ags = f"{state_prefix}{sk.county}000"
            else:
                ags = f"{state_prefix}{sk.county}{sk.municipality}"
            area_key = ags

        association_prefix = (
            area_key[:9]
            if len(area_key) == 12 and association is not None and association.strip("0")
            else None
        )
        key_mismatch_note: ReadingNote | None = None

        if has_numeric_area and not is_postal:
            raw_area_key = area_key
            # Some exports put an association-level key (…000) in Gemeinde on STIMMBEZIRK rows
            # while Erfassungsgebietsnummer carries the true municipality code (KKGGGNNN).
            if (
                len(area_key) == 12
                and area_key.endswith("000")
                and association is not None
                and association.strip("0")
                and not sk.is_postal_code
                and sk.municipality != "000"
                and area_key[3:5] == sk.county
            ):
                area_key = area_key[:9] + sk.municipality
                ags = area_key[:5] + sk.municipality
            elif ags[3:5] != sk.county:
                # Municipality administered by an association in another county: use the
                # district number's county for the municipality key so votes are never filed
                # under the administering county's municipality, while keeping association_prefix.
                muni_part = sk.municipality if ags[5:8] == "000" else ags[5:8]
                ags = f"{ags[:3]}{sk.county}{muni_part}"
                area_key = ags
                key_mismatch_note = ReadingNote(
                    code="area_key_district_mismatch",
                    message=(
                        f"Area key {raw_area_key!r} (county {raw_area_key[3:5]}) disagrees "
                        f"with district number {raw_unit_key!r} (county {sk.county}); "
                        f"filed under {ags!r} while keeping administering association "
                        f"{association_prefix or association or 'none'}"
                    ),
                    source_ref=source_ref,
                )
            elif not sk.is_postal_code and ags[5:8] != sk.municipality:
                key_mismatch_note = ReadingNote(
                    code="area_key_district_mismatch",
                    message=(
                        f"Area key {raw_area_key!r} (municipality {ags[5:8]}) disagrees with "
                        f"district number {raw_unit_key!r} (municipality {sk.municipality}); "
                        "area key kept"
                    ),
                    source_ref=source_ref,
                )

        if muni_name is None:
            muni_name = companion.area_names.get(area_key) or companion.area_names.get(ags)
        dist_name = clean_optional_label(csv_cell(row, roles, "district_name"))
        assoc_name = clean_optional_label(csv_cell(row, roles, "association_name"))
        vg_name = clean_optional_label(csv_cell(row, roles, "admin_union_name"))
        constituency, ward = _infer_constituency_and_ward(
            row, roles, area_ward=area_ward, ags=ags, association=association
        )

        if is_postal:
            if association_prefix and area_key.endswith("000"):
                if area_key not in postal_by_amt_prefix[association_prefix]:
                    postal_by_amt_prefix[association_prefix].append(area_key)
            elif not is_independent_city_ags(ags, association=association) and ags[5:8] >= "900":
                pass
            else:
                postal_by_ags.add(ags)

        ident = RowIdentity(
            area_key=area_key,
            ags=ags,
            association=association,
            ward=ward,
            district_number=sk.district_number,
            is_postal=is_postal,
            constituency=constituency,
            county_key=ags[:5],
            municipality_name=muni_name,
            district_name=dist_name,
            association_name=assoc_name,
            admin_union_name=vg_name,
            association_prefix=association_prefix,
            key_mismatch_note=key_mismatch_note,
        )
        identities.append((line_no, row, ident))

    return identities, postal_by_ags, postal_by_amt_prefix, amt_name_postal, vg_name_postal


def resolve_contest_options_and_votes(
    matched: list[tuple[int, list[str], RowIdentity]],
    code_cols: tuple[tuple[int, str], ...],
    *,
    contest_kind: ContestKind,
    companion: CompanionMap,
    filename: str,
    notes: list[ReadingNote],
) -> tuple[tuple[Option, ...], list[tuple[OptionVote, ...]]]:
    """Resolve coded columns strictly by code and scope, keeping empty != 0."""
    opt_positions: dict[tuple[str, str, str | None, str], int] = {}
    options: list[Option] = []
    per_row_votes: list[list[OptionVote]] = [[] for _ in matched]
    saw_value_for_code: set[str] = set()
    saw_name_for_code: set[str] = set()

    for r_idx, (line_no, row, ident) in enumerate(matched):
        source_ref = f"{filename}:line {line_no}"
        for col_idx, code in code_cols:
            raw_val = row[col_idx].strip()
            resolved: CompanionOption | None = companion.resolve(
                code,
                constituency=ident.constituency,
                county_key=ident.county_key,
                area_key=ident.area_key,
                ags=ident.ags,
            )
            if resolved is not None:
                saw_name_for_code.add(code)
            if not raw_val:
                continue
            val = parse_optional_int(raw_val, column=code, source_ref=source_ref)
            if val is None:
                continue
            if resolved is None:
                city_hint = (
                    " (independent cities in county CSV exports require the municipal companion "
                    "file)"
                    if companion.scope == "county"
                    and is_independent_city_ags(ident.ags, association=ident.association)
                    else ""
                )
                raise ElectionFileError(
                    f"Coded column {code!r} has {val} votes in {ident.area_key} "
                    f"({source_ref}) but has no name in companion {companion.filename}{city_hint}"
                )
            saw_value_for_code.add(code)
            sig = (code, resolved.printed_name, resolved.printed_short, resolved.kind)
            pos = opt_positions.get(sig)
            if pos is None:
                pos = len(options) + 1
                opt_positions[sig] = pos
                options.append(
                    Option(
                        position=pos,
                        kind=resolved.kind,
                        printed_name=resolved.printed_name,
                        printed_short=resolved.printed_short,
                        source_column=code,
                    )
                )
                if resolved.shared_names:
                    notes.append(
                        ReadingNote(
                            code="shared_option_code",
                            message=(
                                f"Code {code!r} is shared by {len(resolved.shared_names)} "
                                f"independent candidates in {companion.filename}: "
                                f"{resolved.printed_name}"
                            ),
                            source_ref=filename,
                        )
                    )
            if val < 0:
                notes.append(
                    ReadingNote(
                        code="negative_vote_count",
                        message=f"Source printed negative vote count {val} in column {code!r}",
                        source_ref=source_ref,
                        amount=val,
                        contest=contest_kind,
                    )
                )
            per_row_votes[r_idx].append(OptionVote(option_position=pos, votes=val))

    if matched:
        for _col_idx, code in code_cols:
            if code in saw_value_for_code:
                continue
            if code in saw_name_for_code:
                notes.append(
                    ReadingNote(
                        code="empty_option_column",
                        message=(
                            f"Named code column {code!r} is empty in every read row; "
                            f"omitted from options ({contest_kind})"
                        ),
                        source_ref=filename,
                        contest=contest_kind,
                    )
                )
            else:
                notes.append(
                    ReadingNote(
                        code="unmapped_empty_code_column",
                        message=(
                            f"Code column {code!r} has no name in companion {companion.filename} "
                            f"and no votes in any read row; omitted ({contest_kind})"
                        ),
                        source_ref=filename,
                        contest=contest_kind,
                    )
                )

    return tuple(options), [tuple(v) for v in per_row_votes]


def infer_csv_kind(
    companion: CompanionMap,
    *,
    filename: str,
) -> tuple[ElectionKind | None, bool, int | None]:
    """Infer election kind, mixed-city flag and year from companion metadata and filename."""
    el_kind = companion.election_kind
    mixed = companion.mixed_kreisfreie
    year = companion.year
    low = filename.lower()
    if el_kind is None:
        if "bundestag" in low:
            el_kind = "federal"
        elif "europa" in low:
            el_kind = "european"
        elif "landtag" in low:
            el_kind = "state"
        elif "kreiswahl" in low:
            el_kind = "district_council"
            mixed = True
        elif "gemeindewahl" in low:
            el_kind = "municipal_council"
    if year is None:
        ym = re.search(r"\b(19\d{2}|20\d{2})\b", filename)
        if ym:
            year = int(ym.group(1))
    if el_kind == "district_council":
        mixed = True
    return el_kind, mixed, year
