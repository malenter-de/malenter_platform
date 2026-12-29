"""Reader for statistical-office polling-district workbooks (``.xls`` / ``.xlsx``).

Handles both headed workbooks with letter-code rows (``A1, B2a, D1, …``) and
historical headerless workbooks registered by SHA-256 in
``headerless_layouts.json``.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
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
from election_files.headerless import (
    HeaderlessLayout,
    lookup_headerless_layout,
    repair_text_encoding,
)
from election_files.reading import (
    DocumentMeta,
    ElectionFileError,
    ElectionMeta,
    Option,
    OptionVote,
    Reading,
    ReadingNote,
    Unit,
    UnitContestResult,
    UnitKind,
)
from election_files.state_keys import (
    ags_matches_query,
    build_state_areas,
    make_turnout,
    normalize_stat_association_key,
    parse_statistical_key,
    resolve_ballot_box_postal_mode,
    resolve_reading_election_kind,
    turnout_collects_other_postal_votes,
    unit_election_kind_for_area,
)
from election_files.state_workbook_headers import (
    ContestSpec,
    find_code_row,
    parse_headed_spec,
    spec_from_headerless,
)
from election_files.state_workbook_postal import index_workbook_postal_rows
from election_files.zip_io import sha256_file


def _verify_expected_totals(
    raw_rows: Sequence[tuple[int, tuple[Any, ...]]],
    expected_totals: Sequence[tuple[int, str, str, int]],
    *,
    filename: str,
    sheet_name: str,
) -> None:
    """Verify full-file column sums against declared printed totals before accepting a layout."""
    if not expected_totals:
        return
    sums = [0] * len(expected_totals)
    for row_no, row in raw_rows:
        for i, (col_idx, code, _heading, _expected) in enumerate(expected_totals):
            val = parse_excel_int(
                cell_at(row, col_idx),
                filename=filename,
                sheet=sheet_name,
                row_no=row_no,
                col_name=code,
            )
            if val is not None:
                sums[i] += val
    for (col_idx, code, heading, expected), actual in zip(expected_totals, sums, strict=True):
        if actual != expected:
            raise ElectionFileError(
                f"Headerless layout total mismatch in {filename} ({sheet_name}) for column "
                f"{code} ({heading}, col {col_idx + 1}): summed {actual}, expected {expected}"
            )


def _check_workbook_offenders_on_full_file(
    raw_rows: Sequence[tuple[int, tuple[Any, ...]]],
    cspec: ContestSpec,
    *,
    filename: str,
    sheet_name: str,
    candidates: Sequence[Option],
) -> tuple[list[Option], bool]:
    """Judge candidate non-option columns and valid-row presence across the whole sheet."""
    col_by_heading = {oc.option.source_column: oc.col_idx for oc in cspec.options}
    remaining = list(candidates)
    has_valid_row = False
    for row_no, row in raw_rows:
        if not remaining and has_valid_row:
            break
        valid_val = parse_excel_int(
            cell_at(row, cspec.valid_col),
            filename=filename,
            sheet=sheet_name,
            row_no=row_no,
            col_name="valid",
        )
        if valid_val is None:
            continue
        row_sum = 0
        vals_by_col: dict[int, int] = {}
        for oc in cspec.options:
            val = parse_excel_int(
                cell_at(row, oc.col_idx),
                filename=filename,
                sheet=sheet_name,
                row_no=row_no,
                col_name=oc.option.source_column,
            )
            if val is not None:
                row_sum += val
                vals_by_col[oc.col_idx] = val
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
    pidx = index_workbook_postal_rows(
        sheet,
        data_start_idx=spec.data_start_idx,
        roles=roles,
        resolved_prefix=resolved_prefix,
        filename=path.name,
    )
    if not pidx.raw_data_rows:
        raise ElectionFileError(
            f"Workbook {path.name} ({sheet.name}) contains headings but no data rows"
        )
    _verify_expected_totals(
        pidx.raw_data_rows,
        spec.expected_totals,
        filename=path.name,
        sheet_name=sheet.name,
    )

    notes: list[ReadingNote] = [*spec.notes, *extra_sheet_notes(sheets)]
    has_postal_col = "voters_postal" in roles
    parsed_meta: list[
        tuple[str, str, str, str | None, bool, bool, str | None, tuple[Any, ...], int, str]
    ] = []
    check_inputs: list[RowCheckInput] = []
    joint_noted_ags: set[str] = set()

    for row_no, row in pidx.raw_data_rows:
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
        sk = parse_statistical_key(raw_key, source_ref=f"{path.name}:{source_ref}")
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
                not amt_norm and (prefix, sk.county) in pidx.independent_city_counties
            ):
                ags = f"{prefix}{sk.county}000"
            else:
                postal_amt = amt_norm or str(int(sk.municipality) - 900)
                ags = pidx.single_muni_by_county_amt.get(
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
            turnout = make_turnout(
                filename=path.name,
                source_ref=source_ref,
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
                repair_text_encoding(
                    cell_to_clean_str(
                        cell_at(row, roles["unit_name"]),
                        filename=path.name,
                        sheet=sheet.name,
                        row_no=row_no,
                        col_name="unit_name",
                    ),
                    spec.text_encoding_repair,
                )
                or ""
            )
            if "unit_name" in roles
            else None
        )
        is_postal_row = sk.is_postal_code or (row_no in pidx.turnout_postal_rows)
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
        raw_contests,
        check_inputs,
        member_name=f"{path.name}:{sheet.name}",
        full_file_check=(
            None
            if query_key is None
            else (
                lambda c_idx, cands: _check_workbook_offenders_on_full_file(
                    pidx.raw_data_rows,
                    spec.contests[c_idx],
                    filename=path.name,
                    sheet_name=sheet.name,
                    candidates=cands,
                )
            )
        ),
    )
    notes.extend(val_notes)

    collectors_by_ags: dict[str, list[str]] = defaultdict(list)
    if has_postal_col:
        for meta, ucs in zip(parsed_meta, checked_ucs, strict=True):
            c_ags, c_num, _, _, c_postal, _, c_amt, _, _, c_county = meta
            if c_postal:
                continue
            has_sep = c_ags in pidx.postal_by_ags or bool(
                c_amt and pidx.postal_by_county_amt.get((c_county, c_amt))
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

        has_own_postal = ags in pidx.postal_by_ags
        pooled_targets = (
            pidx.postal_by_county_amt.get((county, amt_norm), [])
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

        if is_postal:
            pidx.check_postal_exceeds_cards(
                ags=ags, county=county, amt_norm=amt_norm, source_ref=source_ref, notes=notes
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
                file_has_postal_units=pidx.file_has_postal_units,
            )
        )

        def _str_role(
            role_name: str, _row: tuple[Any, ...] = row, _rno: int = row_no
        ) -> str | None:
            idx = roles.get(role_name)
            if idx is None:
                return None
            return clean_optional_label(
                repair_text_encoding(
                    cell_to_clean_str(
                        cell_at(_row, idx),
                        filename=path.name,
                        sheet=sheet.name,
                        row_no=_rno,
                        col_name=role_name,
                    ),
                    spec.text_encoding_repair,
                )
                or ""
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
