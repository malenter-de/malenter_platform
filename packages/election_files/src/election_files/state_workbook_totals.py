"""Aggregate area totals for statistical-office polling-district workbooks.

Reuses the exact header, key and postal-district indexing rules of
:mod:`election_files.state_workbook` together with the shared accumulators in
:mod:`election_files._totals_acc`. Knows no municipality, state, year, or party.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from election_files._totals_acc import (
    accumulate_contest_row,
    basis_split_note,
    classify_ballot_box_split,
    finalize_contest_totals,
    make_bucket,
    row_matches_prefix,
    sub_state_coverage_note,
    validate_prefix,
)
from election_files.area_totals import AreaTotals, ContestTotals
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
from election_files.headerless import HeaderlessLayout, lookup_headerless_layout
from election_files.reading import (
    Contest,
    DocumentMeta,
    ElectionFileError,
    ElectionKind,
    ElectionMeta,
    ReadingNote,
)
from election_files.state_keys import (
    make_turnout,
    parse_statistical_key,
    unit_election_kind_for_area,
)
from election_files.state_workbook import _verify_expected_totals
from election_files.state_workbook_headers import (
    find_code_row,
    parse_headed_spec,
    spec_from_headerless,
)
from election_files.state_workbook_postal import index_workbook_postal_rows
from election_files.zip_io import sha256_file


def total_state_workbook(
    path: Path,
    *,
    area_key_prefix: str | None = None,
    publisher_url: str | None = None,
    max_member_bytes: int = DEFAULT_MAX_SPREADSHEET_MEMBER_BYTES,
    state_prefix: str | None = None,
    extra_headerless_layouts: Mapping[str, HeaderlessLayout] | None = None,
    _sheets: tuple[SheetData, ...] | None = None,
) -> AreaTotals:
    """Sum one statistical-office polling-district workbook into :class:`AreaTotals`."""
    prefix = validate_prefix(area_key_prefix)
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
    has_ent_card = "entitled_with_card" in roles
    has_vot_card = "voters_with_card" in roles

    all_accs = [
        make_bucket(
            has_entitled_with_card=has_ent_card,
            has_voters_with_card=has_vot_card,
            has_invalid=cspec.invalid_col is not None,
            option_count=len(cspec.options),
        )
        for cspec in spec.contests
    ]
    bb_accs = [
        make_bucket(
            has_entitled_with_card=has_ent_card,
            has_voters_with_card=has_vot_card,
            has_invalid=cspec.invalid_col is not None,
            option_count=len(cspec.options),
        )
        for cspec in spec.contests
    ]
    po_accs = [
        make_bucket(
            has_entitled_with_card=has_ent_card,
            has_voters_with_card=has_vot_card,
            has_invalid=cspec.invalid_col is not None,
            option_count=len(cspec.options),
        )
        for cspec in spec.contests
    ]

    matched_rows = 0
    saw_postal_row = False
    saw_included_bb = False
    saw_unstated_bb = False
    distinct_counties: set[str] = set()
    distinct_munis: set[str] = set()
    distinct_all_ags: set[str] = set()
    observed_kinds: set[ElectionKind] = set()

    for row_no, row in pidx.raw_data_rows:
        source_ref = f"{sheet.name}:row {row_no}"
        raw_key = cell_to_clean_str(
            cell_at(row, key_col),
            filename=path.name,
            sheet=sheet.name,
            row_no=row_no,
            col_name="Statistische Kennziffer",
        )
        row_state_prefix = (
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
                not amt_norm and (row_state_prefix, sk.county) in pidx.independent_city_counties
            ):
                ags = f"{row_state_prefix}{sk.county}000"
            else:
                postal_amt = amt_norm or str(int(sk.municipality) - 900)
                ags = pidx.single_muni_by_county_amt.get(
                    (sk.county, postal_amt), f"{row_state_prefix}{sk.county}{sk.municipality}"
                )
        else:
            ags = f"{row_state_prefix}{sk.county}{sk.municipality}"

        if not row_matches_prefix(ags, ags, prefix):
            continue

        assert_row_has_no_formulas(sheet, row_no, filename=path.name)
        matched_rows += 1
        distinct_counties.add(ags[:5])
        distinct_all_ags.add(ags)
        is_postal_row = sk.is_postal_code or (row_no in pidx.turnout_postal_rows)
        if not is_postal_row:
            distinct_munis.add(ags)
        u_kind_el = unit_election_kind_for_area(
            spec.election_kind, mixed_kreisfreie=spec.mixed_kreisfreie, ags=ags
        )
        if u_kind_el is not None:
            observed_kinds.add(u_kind_el)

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
        ent_card = _int_role("entitled_with_card")
        voters = _int_role("voters")
        vot_card = _int_role("voters_with_card")
        vot_postal = _int_role("voters_postal")

        if is_postal_row:
            saw_postal_row = True
            target_accs = po_accs
        else:
            target_accs = bb_accs
            has_own_postal = ags in pidx.postal_by_ags
            pooled_targets = (
                pidx.postal_by_county_amt.get((sk.county, amt_norm), [])
                if (amt_norm and not has_own_postal)
                else []
            )
            bb_cls = classify_ballot_box_split(
                has_separate_postal_unit=has_own_postal or bool(pooled_targets),
                has_postal_col=has_postal_col,
                voters_postal=vot_postal,
                entitled_with_card=ent_card,
            )
            if bb_cls == "included":
                saw_included_bb = True
            elif bb_cls == "unstated":
                saw_unstated_bb = True

        for c_idx, cspec in enumerate(spec.contests):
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
            make_turnout(
                filename=path.name,
                source_ref=source_ref,
                entitled=entitled,
                entitled_without_card=_int_role("entitled_without_card"),
                entitled_with_card=ent_card,
                entitled_added=_int_role("entitled_added"),
                voters=voters,
                voters_without_card=_int_role("voters_without_card"),
                voters_with_card=vot_card,
                voters_ballot_box_with_card=_int_role("voters_ballot_box_with_card"),
                voters_postal=vot_postal,
                invalid=inv,
                valid=val,
            )
            opt_vals = [
                parse_excel_int(
                    cell_at(row, ocol.col_idx),
                    filename=path.name,
                    sheet=sheet.name,
                    row_no=row_no,
                    col_name=ocol.option.source_column,
                )
                for ocol in cspec.options
            ]
            accumulate_contest_row(
                buckets=(all_accs[c_idx], target_accs[c_idx]),
                contest_kind=cspec.kind,
                entitled=entitled,
                entitled_with_card=ent_card,
                voters=voters,
                voters_with_card=vot_card,
                invalid=inv,
                valid=val,
                option_values=opt_vals,
                option_columns=[ocol.option.source_column for ocol in cspec.options],
                source_ref=source_ref,
                notes=notes,
            )

    el_kind = spec.election_kind
    if spec.mixed_kreisfreie:
        if len(observed_kinds) == 1:
            el_kind = next(iter(observed_kinds))
        elif len(observed_kinds) > 1:
            el_kind = None

    cov_note = sub_state_coverage_note(
        matched_rows=matched_rows,
        prefix=prefix,
        distinct_counties=distinct_counties,
        distinct_municipalities=distinct_munis or distinct_all_ags,
        source_ref=f"{path.name}:{sheet.name}",
    )
    if cov_note is not None:
        notes.append(cov_note)
        return AreaTotals(
            document=DocumentMeta(sha256=digest, filename=path.name, publisher_url=publisher_url),
            election=ElectionMeta(
                kind=el_kind,
                election_date=spec.election_date,
                year=spec.year,
                round=None,
            ),
            result_status=spec.result_status,
            area_key_prefix=prefix,
            contests=tuple(c.to_contest() for c in spec.contests),
            totals=(),
            notes=tuple(notes),
        )

    can_split = not saw_included_bb and not saw_unstated_bb
    if matched_rows > 0 and not can_split:
        notes.append(
            basis_split_note(
                saw_postal_row=saw_postal_row,
                saw_included_bb=saw_included_bb,
                source_ref=f"{path.name}:{sheet.name}",
            )
        )

    contests_out: list[Contest] = []
    totals_out: list[ContestTotals] = []
    for c_idx, cspec in enumerate(spec.contests):
        contest, c_totals = finalize_contest_totals(
            kind=cspec.kind,
            position=cspec.position,
            options=tuple(ocol.option for ocol in cspec.options),
            all_acc=all_accs[c_idx],
            bb=bb_accs[c_idx],
            po=po_accs[c_idx],
            member_name=f"{path.name}:{sheet.name}",
            notes=notes,
            split_by_basis=can_split,
        )
        contests_out.append(contest)
        totals_out.append(c_totals)

    if prefix is not None and matched_rows == 0:
        notes.append(
            ReadingNote(
                code="key_not_found",
                message=f"Area key prefix {prefix!r} matched no rows in {path.name}",
            )
        )

    return AreaTotals(
        document=DocumentMeta(sha256=digest, filename=path.name, publisher_url=publisher_url),
        election=ElectionMeta(
            kind=el_kind,
            election_date=spec.election_date,
            year=spec.year,
            round=None,
        ),
        result_status=spec.result_status,
        area_key_prefix=prefix,
        contests=tuple(contests_out),
        totals=tuple(totals_out),
        notes=tuple(notes),
    )


__all__ = ["total_state_workbook"]
