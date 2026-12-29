"""First-pass postal-district and polling-card indexing for statistical-office workbooks."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from election_files.excel_io import SheetData, cell_at, cell_to_clean_str, parse_excel_int
from election_files.reading import ReadingNote
from election_files.state_keys import (
    ParsedStatKey,
    parse_statistical_key,
    record_postal_district_card_note,
)


@dataclass(frozen=True)
class WorkbookPostalIndex:
    """Postal-district membership and card/voter totals indexed from one workbook sheet."""

    raw_data_rows: tuple[tuple[int, tuple[Any, ...]], ...]
    amt_to_munis: dict[tuple[str, str], set[str]]
    independent_city_counties: set[tuple[str, str]]
    postal_by_county_amt: dict[tuple[str, str], list[str]]
    postal_by_ags: set[str]
    turnout_postal_rows: set[int]
    single_muni_by_county_amt: dict[tuple[str, str], str]
    non_postal_ags: set[str]
    cards_by_ags: dict[str, int]
    postal_voters_by_county_amt: dict[tuple[str, str], int]
    postal_voters_by_ags: dict[str, int]
    has_cards_col: bool
    file_has_postal_units: bool

    def resolve_row_ags(
        self,
        *,
        sk: ParsedStatKey,
        state_prefix: str,
        amt_norm: str,
    ) -> str:
        """Resolve the 8-digit AGS owning one workbook row (ballot box or postal district)."""
        if sk.is_postal_code:
            if sk.municipality == "900" or (
                not amt_norm and (state_prefix, sk.county) in self.independent_city_counties
            ):
                return f"{state_prefix}{sk.county}000"
            postal_amt = amt_norm or str(int(sk.municipality) - 900)
            return self.single_muni_by_county_amt.get(
                (sk.county, postal_amt), f"{state_prefix}{sk.county}{sk.municipality}"
            )
        return f"{state_prefix}{sk.county}{sk.municipality}"

    def check_postal_exceeds_cards(
        self,
        *,
        ags: str,
        county: str,
        amt_norm: str | None,
        source_ref: str,
        notes: list[ReadingNote],
    ) -> None:
        """Record unlinked or card-exceeding postal district notes via shared rule."""
        assigned_to_municipality = ags[5:8] < "900"
        if not assigned_to_municipality:
            key_amt = amt_norm or str(int(ags[5:8]) - 900)
            linked_munis = self.amt_to_munis.get((county, key_amt), set())
            group_pv = self.postal_voters_by_county_amt.get((county, key_amt), 0)
            linked_cards = sum(self.cards_by_ags.get(m, 0) for m in linked_munis)
        else:
            linked_munis = {ags} if ags in self.non_postal_ags else set()
            group_pv = self.postal_voters_by_ags.get(ags, 0)
            linked_cards = self.cards_by_ags.get(ags, 0)
        record_postal_district_card_note(
            postal_key=ags,
            postal_voters=group_pv,
            linked_municipalities=len(linked_munis),
            linked_cards=linked_cards,
            has_cards_col=self.has_cards_col,
            source_ref=source_ref,
            notes=notes,
            assigned_to_municipality=assigned_to_municipality,
        )


def _is_ignorable_row(row: tuple[Any, ...]) -> bool:
    if not row:
        return True
    first = str(row[0]).strip() if row[0] is not None else ""
    if not any(v not in (None, "") and str(v).strip() for v in row):
        return True
    if first == "\x1a" and all(v in (None, "") or not str(v).strip() for v in row[1:]):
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


def index_workbook_postal_rows(
    sheet: SheetData,
    *,
    data_start_idx: int,
    roles: Mapping[str, int],
    resolved_prefix: str | None,
    filename: str,
) -> WorkbookPostalIndex:
    """Scan all data rows once to index postal districts, association links and polling cards."""
    key_col = roles["statistical_key"]
    amt_col = roles.get("association_code")
    a2_col = roles.get("entitled_with_card")
    a3_col = roles.get("entitled_added")
    b_col = roles.get("voters")
    b2b_col = roles.get("voters_postal")
    has_cards_col = a2_col is not None

    raw_data_rows: list[tuple[int, tuple[Any, ...]]] = []
    amt_to_munis: dict[tuple[str, str], set[str]] = defaultdict(set)
    county_non_postal_munis: dict[tuple[str, str], set[str]] = defaultdict(set)
    postal_no_amt_counties: set[tuple[str, str]] = set()
    postal_by_county_amt: dict[tuple[str, str], list[str]] = defaultdict(list)
    postal_by_ags: set[str] = set()
    turnout_postal_rows: set[int] = set()
    non_postal_ags: set[str] = set()
    cards_by_ags: dict[str, int] = defaultdict(int)
    postal_voters_by_county_amt: dict[tuple[str, str], int] = defaultdict(int)
    postal_voters_by_ags: dict[str, int] = defaultdict(int)

    for r_idx in range(data_start_idx, len(sheet.rows)):
        row = sheet.rows[r_idx]
        row_no = r_idx + 1
        if _is_ignorable_row(row):
            continue
        raw_data_rows.append((row_no, row))
        raw_key = cell_to_clean_str(
            cell_at(row, key_col),
            filename=filename,
            sheet=sheet.name,
            row_no=row_no,
            col_name="Statistische Kennziffer",
        )
        prefix = (
            cell_to_clean_str(
                cell_at(row, roles["state_prefix_col"]),
                filename=filename,
                sheet=sheet.name,
                row_no=row_no,
                col_name="Landesschlüssel",
            ).zfill(3)
            if "state_prefix_col" in roles
            else (resolved_prefix or "")
        )
        sk = parse_statistical_key(raw_key, source_ref=f"{filename}:{sheet.name}:row {row_no}")
        amt_raw = (
            cell_to_clean_str(
                cell_at(row, amt_col),
                filename=filename,
                sheet=sheet.name,
                row_no=row_no,
                col_name="Ämterschlüssel",
            )
            if amt_col is not None
            else ""
        )
        amt_norm = amt_raw.lstrip("0") if amt_raw and amt_raw.isdigit() else ""
        if sk.is_postal_code:
            pv_col = b2b_col if b2b_col is not None else b_col
            pv = (
                parse_excel_int(
                    cell_at(row, pv_col),
                    filename=filename,
                    sheet=sheet.name,
                    row_no=row_no,
                    col_name="voters_postal",
                )
                or 0
                if pv_col is not None
                else 0
            )
            if sk.municipality == "900":
                city_ags = f"{prefix}{sk.county}000"
                postal_by_ags.add(city_ags)
                postal_voters_by_ags[city_ags] += pv
            else:
                if not amt_norm:
                    postal_no_amt_counties.add((prefix, sk.county))
                postal_amt = str(int(sk.municipality) - 900)
                postal_key = f"{prefix}{sk.county}{sk.municipality}"
                if postal_key not in postal_by_county_amt[(sk.county, postal_amt)]:
                    postal_by_county_amt[(sk.county, postal_amt)].append(postal_key)
                postal_voters_by_county_amt[(sk.county, postal_amt)] += pv
                if amt_norm and amt_norm != postal_amt:
                    if postal_key not in postal_by_county_amt[(sk.county, amt_norm)]:
                        postal_by_county_amt[(sk.county, amt_norm)].append(postal_key)
                    postal_voters_by_county_amt[(sk.county, amt_norm)] += pv
        else:
            ags = f"{prefix}{sk.county}{sk.municipality}"
            if _row_is_postal_by_turnout(
                row, roles, filename=filename, sheet_name=sheet.name, row_no=row_no
            ):
                turnout_postal_rows.add(row_no)
                postal_by_ags.add(ags)
                if b_col is not None:
                    postal_voters_by_ags[ags] += (
                        parse_excel_int(
                            cell_at(row, b_col),
                            filename=filename,
                            sheet=sheet.name,
                            row_no=row_no,
                            col_name="B",
                        )
                        or 0
                    )
            else:
                non_postal_ags.add(ags)
                county_non_postal_munis[(prefix, sk.county)].add(ags)
                if amt_norm:
                    amt_to_munis[(sk.county, amt_norm)].add(ags)
                if a2_col is not None:
                    a2_v = (
                        parse_excel_int(
                            cell_at(row, a2_col),
                            filename=filename,
                            sheet=sheet.name,
                            row_no=row_no,
                            col_name="A2",
                        )
                        or 0
                    )
                    a3_v = (
                        parse_excel_int(
                            cell_at(row, a3_col),
                            filename=filename,
                            sheet=sheet.name,
                            row_no=row_no,
                            col_name="A3",
                        )
                        or 0
                        if a3_col is not None
                        else 0
                    )
                    cards_by_ags[ags] += a2_v + a3_v

    independent_city_counties: set[tuple[str, str]] = {
        (p, c) for (p, c), munis in county_non_postal_munis.items() if munis == {f"{p}{c}000"}
    }
    for p, c in postal_no_amt_counties:
        if (p, c) in independent_city_counties:
            postal_by_ags.add(f"{p}{c}000")

    single_muni_by_county_amt: dict[tuple[str, str], str] = {}
    for (county, amt_norm), munis in amt_to_munis.items():
        if len(munis) != 1:
            continue
        muni_ags = next(iter(munis))
        group_pv = postal_voters_by_county_amt.get((county, amt_norm), 0)
        if has_cards_col and group_pv > cards_by_ags.get(muni_ags, 0):
            continue
        single_muni_by_county_amt[(county, amt_norm)] = muni_ags
    for (county, amt_norm), muni_ags in single_muni_by_county_amt.items():
        if (county, amt_norm) in postal_by_county_amt:
            postal_by_ags.add(muni_ags)

    return WorkbookPostalIndex(
        raw_data_rows=tuple(raw_data_rows),
        amt_to_munis=amt_to_munis,
        independent_city_counties=independent_city_counties,
        postal_by_county_amt=postal_by_county_amt,
        postal_by_ags=postal_by_ags,
        turnout_postal_rows=turnout_postal_rows,
        single_muni_by_county_amt=single_muni_by_county_amt,
        non_postal_ags=non_postal_ags,
        cards_by_ags=cards_by_ags,
        postal_voters_by_county_amt=postal_voters_by_county_amt,
        postal_voters_by_ags=postal_voters_by_ags,
        has_cards_col=has_cards_col,
        file_has_postal_units=bool(postal_by_ags or postal_by_county_amt or turnout_postal_rows),
    )
