"""Reader for statistical-office polling-district workbooks (``.xls`` / ``.xlsx``).

Handles both headed workbooks with letter-code rows (``A1, B2a, D1, …``) and
historical headerless workbooks registered by SHA-256 in
``headerless_layouts.json``.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from pathlib import Path
from typing import Any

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
from election_files.federal_assemble import record_duplicate_unit_notes
from election_files.federal_checks import RowCheckInput, validate_contest_options
from election_files.federal_columns import clean_optional_label, parse_query_key
from election_files.headerless import HeaderlessLayout, lookup_headerless_layout
from election_files.reading import (
    DocumentMeta,
    ElectionFileError,
    ElectionMeta,
    OptionVote,
    Reading,
    ReadingNote,
    Turnout,
    Unit,
    UnitContestResult,
    UnitKind,
)
from election_files.state_keys import (
    ags_matches_query,
    build_state_areas,
    normalize_stat_association_key,
    parse_statistical_key,
    resolve_ballot_box_postal_mode,
    resolve_reading_election_kind,
    turnout_collects_other_postal_votes,
    unit_election_kind_for_area,
)
from election_files.state_workbook_headers import (
    find_code_row,
    parse_headed_spec,
    spec_from_headerless,
)
from election_files.zip_io import sha256_file


def _is_ignorable_row(row: tuple[Any, ...]) -> bool:
    if not row:
        return True
    first = str(row[0]).strip() if row[0] is not None else ""
    if not any(v not in (None, "") and str(v).strip() for v in row):
        return True
    if first == "\x1a" and len(row) == 1:
        return True
    return bool(first.startswith("©") and sum(1 for v in row if v not in (None, "")) == 1)


def _row_is_postal_by_turnout(
    row: tuple[Any, ...],
    roles: Mapping[str, int],
    *,
    filename: str,
    sheet_name: str,
    row_no: int,
) -> bool:
    """Return True when turnout columns alone identify a postal district (A=0, B>0, all postal)."""
    ent_idx = roles.get("entitled")
    vot_idx = roles.get("voters")
    if ent_idx is None or vot_idx is None:
        return False
    ent = parse_excel_int(
        cell_at(row, ent_idx), filename=filename, sheet=sheet_name, row_no=row_no, col_name="A"
    )
    if ent != 0:
        return False
    vot = parse_excel_int(
        cell_at(row, vot_idx), filename=filename, sheet=sheet_name, row_no=row_no, col_name="B"
    )
    if vot is None or vot <= 0:
        return False
    b1_idx = roles.get("voters_without_card")
    if b1_idx is not None:
        b1 = parse_excel_int(
            cell_at(row, b1_idx),
            filename=filename,
            sheet=sheet_name,
            row_no=row_no,
            col_name="B1",
        )
        if b1 not in (None, 0):
            return False
    b2b_idx = roles.get("voters_postal")
    if b2b_idx is not None:
        b2b = parse_excel_int(
            cell_at(row, b2b_idx),
            filename=filename,
            sheet=sheet_name,
            row_no=row_no,
            col_name="B2b",
        )
        return b2b == vot
    return True


def read_state_workbook(
    path: Path,
    *,
    key: str | None = None,
    publisher_url: str | None = None,
    max_member_bytes: int = DEFAULT_MAX_SPREADSHEET_MEMBER_BYTES,
    state_prefix: str | None = None,
    extra_headerless_layouts: Mapping[str, HeaderlessLayout] | None = None,
    _sheets: tuple[SheetData, ...] | None = None,
) -> Reading:
    """Read a statistical-office polling-district workbook (``.xls`` or ``.xlsx``)."""
    query_key = parse_query_key(key) if key is not None else None
    digest = sha256_file(path)
    sheets = (
        _sheets
        if _sheets is not None
        else read_workbook_sheets(path, max_member_bytes=max_member_bytes)
    )
    sheet = sheets[0]

    code_row_idx = find_code_row(sheet)
    if code_row_idx is not None:
        spec = parse_headed_spec(sheet, code_row_idx, filename=path.name)
    else:
        layout = lookup_headerless_layout(digest, extra_layouts=extra_headerless_layouts)
        if layout is None:
            raise ElectionFileError(
                f"Headerless workbook {path.name} (sha256={digest}) has no declared column layout"
            )
        spec = spec_from_headerless(layout, filename=path.name)

    resolved_prefix = state_prefix or spec.state_prefix
    if resolved_prefix is None and "state_prefix_col" not in spec.roles:
        raise ElectionFileError(
            f"Cannot determine 3-digit state/region prefix for {path.name} ({sheet.name})"
        )

    roles = spec.roles
    key_col = roles["statistical_key"]
    amt_col = roles.get("association_code")

    raw_data_rows: list[tuple[int, tuple[Any, ...]]] = []
    amt_to_munis: dict[tuple[str, str], set[str]] = defaultdict(set)
    county_non_postal_munis: dict[tuple[str, str], set[str]] = defaultdict(set)
    postal_no_amt_counties: set[tuple[str, str]] = set()
    postal_by_county_amt: dict[tuple[str, str], list[str]] = defaultdict(list)
    postal_by_ags: set[str] = set()
    turnout_postal_rows: set[int] = set()

    for r_idx in range(spec.data_start_idx, len(sheet.rows)):
        row = sheet.rows[r_idx]
        row_no = r_idx + 1
        if _is_ignorable_row(row):
            continue
        raw_data_rows.append((row_no, row))
        raw_key = cell_to_clean_str(
            cell_at(row, key_col),
            filename=path.name,
            sheet=sheet.name,
            row_no=row_no,
            col_name="Statistische Kennziffer",
        )
        prefix = (
            cell_to_clean_str(
                cell_at(row, roles["state_prefix_col"]),
                filename=path.name,
                sheet=sheet.name,
                row_no=row_no,
                col_name="Landesschlüssel",
            ).zfill(3)
            if "state_prefix_col" in roles
            else (resolved_prefix or "")
        )
        sk = parse_statistical_key(raw_key, source_ref=f"{sheet.name}:row {row_no}")
        amt_raw = (
            cell_to_clean_str(
                cell_at(row, amt_col),
                filename=path.name,
                sheet=sheet.name,
                row_no=row_no,
                col_name="Ämterschlüssel",
            )
            if amt_col is not None
            else ""
        )
        amt_norm = amt_raw.lstrip("0") if amt_raw and amt_raw.isdigit() else ""
        if sk.is_postal_code:
            if sk.municipality == "900":
                postal_by_ags.add(f"{prefix}{sk.county}000")
            else:
                if not amt_norm:
                    postal_no_amt_counties.add((prefix, sk.county))
                postal_amt = str(int(sk.municipality) - 900)
                postal_key = f"{prefix}{sk.county}{sk.municipality}"
                if postal_key not in postal_by_county_amt[(sk.county, postal_amt)]:
                    postal_by_county_amt[(sk.county, postal_amt)].append(postal_key)
                if amt_norm and postal_key not in postal_by_county_amt[(sk.county, amt_norm)]:
                    postal_by_county_amt[(sk.county, amt_norm)].append(postal_key)
        else:
            ags = f"{prefix}{sk.county}{sk.municipality}"
            if _row_is_postal_by_turnout(
                row, roles, filename=path.name, sheet_name=sheet.name, row_no=row_no
            ):
                turnout_postal_rows.add(row_no)
                postal_by_ags.add(ags)
            else:
                county_non_postal_munis[(prefix, sk.county)].add(ags)
                if amt_norm:
                    amt_to_munis[(sk.county, amt_norm)].add(ags)

    independent_city_counties: set[tuple[str, str]] = {
        (p, c) for (p, c), munis in county_non_postal_munis.items() if munis == {f"{p}{c}000"}
    }
    for p, c in postal_no_amt_counties:
        if (p, c) in independent_city_counties:
            postal_by_ags.add(f"{p}{c}000")

    single_muni_by_county_amt: dict[tuple[str, str], str] = {
        k: next(iter(v)) for k, v in amt_to_munis.items() if len(v) == 1
    }
    for (county, amt_norm), muni_ags in single_muni_by_county_amt.items():
        if (county, amt_norm) in postal_by_county_amt:
            postal_by_ags.add(muni_ags)

    notes: list[ReadingNote] = [*spec.notes, *extra_sheet_notes(sheets)]
    has_postal_col = "voters_postal" in roles
    parsed_meta: list[
        tuple[str, str, str, str | None, bool, bool, str | None, tuple[Any, ...], int, str]
    ] = []
    check_inputs: list[RowCheckInput] = []
    joint_noted_ags: set[str] = set()

    for row_no, row in raw_data_rows:
        source_ref = f"{sheet.name}:row {row_no}"
        raw_key = cell_to_clean_str(
            cell_at(row, key_col),
            filename=path.name,
            sheet=sheet.name,
            row_no=row_no,
            col_name="Statistische Kennziffer",
        )
        prefix = (
            cell_to_clean_str(
                cell_at(row, roles["state_prefix_col"]),
                filename=path.name,
                sheet=sheet.name,
                row_no=row_no,
                col_name="Landesschlüssel",
            ).zfill(3)
            if "state_prefix_col" in roles
            else (resolved_prefix or "")
        )
        sk = parse_statistical_key(raw_key, source_ref=source_ref)
        amt_raw = (
            cell_to_clean_str(
                cell_at(row, amt_col),
                filename=path.name,
                sheet=sheet.name,
                row_no=row_no,
                col_name="Ämterschlüssel",
            )
            if amt_col is not None
            else ""
        )
        amt_norm = amt_raw.lstrip("0") if amt_raw and amt_raw.isdigit() else ""

        if sk.is_postal_code:
            if sk.municipality == "900" or (
                not amt_norm and (prefix, sk.county) in independent_city_counties
            ):
                ags = f"{prefix}{sk.county}000"
            else:
                postal_amt = amt_norm or str(int(sk.municipality) - 900)
                ags = single_muni_by_county_amt.get(
                    (sk.county, postal_amt), f"{prefix}{sk.county}{sk.municipality}"
                )
        else:
            ags = f"{prefix}{sk.county}{sk.municipality}"

        if query_key is not None and not ags_matches_query(query_key, ags):
            continue

        assert_row_has_no_formulas(sheet, row_no, filename=path.name)

        def _int_role(
            role_name: str, _row: tuple[Any, ...] = row, _rno: int = row_no
        ) -> int | None:
            idx = roles.get(role_name)
            if idx is None:
                return None
            return parse_excel_int(
                cell_at(_row, idx),
                filename=path.name,
                sheet=sheet.name,
                row_no=_rno,
                col_name=role_name,
            )

        entitled = _int_role("entitled")
        contest_results: list[UnitContestResult] = []
        for cspec in spec.contests:
            inv = (
                parse_excel_int(
                    cell_at(row, cspec.invalid_col),
                    filename=path.name,
                    sheet=sheet.name,
                    row_no=row_no,
                    col_name="invalid",
                )
                if cspec.invalid_col is not None
                else None
            )
            val = parse_excel_int(
                cell_at(row, cspec.valid_col),
                filename=path.name,
                sheet=sheet.name,
                row_no=row_no,
                col_name="valid",
            )
            turnout = Turnout(
                entitled=entitled,
                entitled_without_card=_int_role("entitled_without_card"),
                entitled_with_card=_int_role("entitled_with_card"),
                entitled_added=_int_role("entitled_added"),
                voters=_int_role("voters"),
                voters_without_card=_int_role("voters_without_card"),
                voters_ballot_box_with_card=_int_role("voters_ballot_box_with_card"),
                voters_postal=_int_role("voters_postal"),
                invalid=inv,
                valid=val,
            )
            votes: list[OptionVote] = []
            for ocol in cspec.options:
                v_int = parse_excel_int(
                    cell_at(row, ocol.col_idx),
                    filename=path.name,
                    sheet=sheet.name,
                    row_no=row_no,
                    col_name=ocol.option.source_column,
                )
                if v_int is not None:
                    if v_int < 0:
                        notes.append(
                            ReadingNote(
                                code="negative_vote_count",
                                message=(
                                    f"Source printed negative vote count {v_int} in column "
                                    f"{ocol.option.source_column!r}"
                                ),
                                source_ref=source_ref,
                            )
                        )
                    votes.append(OptionVote(option_position=ocol.option.position, votes=v_int))
            contest_results.append(
                UnitContestResult(
                    contest_kind=cspec.kind,
                    contest_position=cspec.position,
                    turnout=turnout,
                    votes=tuple(votes),
                )
            )

        unit_name = (
            clean_optional_label(
                cell_to_clean_str(
                    cell_at(row, roles["unit_name"]),
                    filename=path.name,
                    sheet=sheet.name,
                    row_no=row_no,
                    col_name="unit_name",
                )
            )
            if "unit_name" in roles
            else None
        )
        is_postal_row = sk.is_postal_code or (row_no in turnout_postal_rows)
        parsed_meta.append(
            (
                ags,
                sk.district_number,
                source_ref,
                unit_name,
                is_postal_row,
                sk.is_special_district and not is_postal_row,
                amt_norm or None,
                row,
                row_no,
                sk.county,
            )
        )
        check_inputs.append(
            RowCheckInput(source_ref=source_ref, contest_results=tuple(contest_results))
        )

    raw_contests = tuple(c.to_contest() for c in spec.contests)
    checked_contests, checked_ucs, val_notes = validate_contest_options(
        raw_contests, check_inputs, member_name=f"{path.name}:{sheet.name}"
    )
    notes.extend(val_notes)

    collectors_by_ags: dict[str, list[str]] = defaultdict(list)
    if has_postal_col:
        for meta, ucs in zip(parsed_meta, checked_ucs, strict=True):
            c_ags, c_num, _, _, c_postal, _, c_amt, _, _, c_county = meta
            if c_postal:
                continue
            has_sep = c_ags in postal_by_ags or bool(
                c_amt and postal_by_county_amt.get((c_county, c_amt))
            )
            if not has_sep and turnout_collects_other_postal_votes(ucs[0].turnout):
                collectors_by_ags[c_ags].append(c_num)

    units: list[Unit] = []
    for meta, ucs in zip(parsed_meta, checked_ucs, strict=True):
        ags, number, source_ref, unit_name, is_postal, is_special, amt_norm, row, row_no, county = (
            meta
        )
        if is_special:
            notes.append(
                ReadingNote(
                    code="special_district",
                    message=f"Special polling district {number} in {ags}",
                    source_ref=source_ref,
                )
            )

        has_own_postal = ags in postal_by_ags
        pooled_targets = (
            postal_by_county_amt.get((county, amt_norm), [])
            if (amt_norm and not has_own_postal)
            else []
        )
        if not is_postal and pooled_targets and ags not in joint_noted_ags:
            joint_noted_ags.add(ags)
            notes.append(
                ReadingNote(
                    code="joint_postal_district",
                    message=(
                        f"Postal votes for {ags} are counted in association postal district "
                        f"{', '.join(pooled_targets)}"
                    ),
                    source_ref=source_ref,
                )
            )

        u_kind: UnitKind = "postal" if is_postal else "ballot_box"
        colls = collectors_by_ags.get(ags, [])
        p_mode = (
            None
            if is_postal
            else resolve_ballot_box_postal_mode(
                ucs[0].turnout,
                has_postal_column=has_postal_col,
                has_separate_postal_unit=(has_own_postal or bool(pooled_targets)),
                area_key=ags,
                source_ref=source_ref,
                notes=notes,
                sole_collecting_district=colls[0] if len(colls) == 1 else None,
            )
        )

        def _str_role(
            role_name: str, _row: tuple[Any, ...] = row, _rno: int = row_no
        ) -> str | None:
            idx = roles.get(role_name)
            if idx is None:
                return None
            return clean_optional_label(
                cell_to_clean_str(
                    cell_at(_row, idx),
                    filename=path.name,
                    sheet=sheet.name,
                    row_no=_rno,
                    col_name=role_name,
                )
            )

        areas = build_state_areas(
            ags=ags,
            area_key=ags,
            district_name=_str_role("district_name"),
            association_key=normalize_stat_association_key(amt_norm, ags=ags),
            association_name=_str_role("association_name"),
            municipality_name=_str_role("municipality_name"),
            state_constituency_key=_str_role("state_constituency_no"),
            state_constituency_name=_str_role("state_constituency_name"),
            federal_constituency_key=_str_role("federal_constituency_no"),
            federal_constituency_name=_str_role("federal_constituency_name"),
        )
        u_el_kind = unit_election_kind_for_area(
            spec.election_kind, mixed_kreisfreie=spec.mixed_kreisfreie, ags=ags
        )
        units.append(
            Unit(
                area_key=ags,
                number=number,
                printed_name=unit_name,
                kind=u_kind,
                postal_mode=p_mode,
                source_ref=source_ref,
                areas=areas,
                contests=ucs,
                election_kind=u_el_kind,
            )
        )

    record_duplicate_unit_notes(units, notes)
    if query_key is not None and not units:
        notes.append(
            ReadingNote(
                code="key_not_found",
                message=f"Official key {query_key.raw!r} matched no rows in {path.name}",
            )
        )

    reading_el_kind = resolve_reading_election_kind(
        spec.election_kind,
        mixed_kreisfreie=spec.mixed_kreisfreie,
        units=units,
        printed_totals=[],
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
        units=tuple(units),
        printed_totals=(),
        notes=tuple(notes),
    )
