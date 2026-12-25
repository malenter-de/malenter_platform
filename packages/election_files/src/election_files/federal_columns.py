"""Heading-driven column parsing and key matching for federal election CSV files.

Every column is located strictly by its printed heading, never by position. Any
unrecognised structural heading stops parsing and names the heading.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from election_files.reading import (
    Contest,
    ContestKind,
    ElectionFileError,
    Option,
    OptionKind,
    UnknownColumnError,
)

# Exact trimmed headings mapped to structural semantic roles.
RESULT_STRUCTURAL_HEADINGS: dict[str, str] = {
    "Satzart": "record_type",
    "Wahlkreis": "constituency",
    "Land": "state",
    "Regierungsbezirk": "region",
    "Reg.-Bezirk": "region",
    "Kreis": "district",
    "Verbandsgemeinde": "association",
    "Gemeinde": "municipality",
    "Verbandsgemeinde und Gemeinde": "association_and_municipality",
    "Gemeindegröße": "municipality_size_class",
    "evangelische Bevölkerung": "structural_share_protestant",
    "Anteil Selbstständige und Mithelfende": "structural_share_self_employed",
    "Anteil Beamte und Angestellte": "structural_share_salaried",
    "Kennziffer Briefwahlzugehörigkeit": "postal_group_code",
    "Kennziffer Urnenwahlbezirke nach § 68 BWO": "merged_ballot_box_code",
    "Kennziffer zusammen-gelegte Urnenwahlbezirke n. § 61 EuWO": "merged_ballot_box_code",
    "Gemeinde Name": "municipality_name",
    "Gemeindename": "municipality_name",
    "Wahlbezirk": "unit_number",
    "Bezirksart": "unit_kind_code",
    "Wahlberechtigte (A)": "entitled",
    'Wahlberechtigte (A)"': "entitled",
    "Wahlberechtigte": "entitled",
    "Wahlberechtigte ohne Sperrvermerk (A1)": "entitled_without_card",
    "Wahlberechtigte mit Sperrvermerk (A2)": "entitled_with_card",
    "Wahlberechtigte nach § 25 Abs. 2 BWO (A3)": "entitled_added",
    "Wahlberechtigte nach § 24 Abs. 2 EuWO (A3)": "entitled_added",
    "Wahlberechtigte n. § 24 (2) EuWO (A3)": "entitled_added",
    "Wähler (B)": "voters",
    "Wählende (B)": "voters",
    "Wählende": "voters",
    "Wähler mit Wahlschein (B1)": "voters_with_card",
    "Wählende mit Wahlschein (B1)": "voters_with_card",
    "dar. Wählende mit Wahlschein": "voters_with_card",
}

TRAILING_NAME_HEADINGS: dict[str, str] = {
    "Ungekürzte Wahlbezirksbezeichnung": "unshortened_district_name",
    # Official typo printed in European election CSV headers.
    "Optional: Ungekürzte Wahlbezirksbezecihnung": "unshortened_district_name",
    "Bezeichnung des Wahlbezirkes gemäß Anlage 30 zur BWO": "district_name_anlage30",
}

SINGLE_INVALID_HEADINGS: frozenset[str] = frozenset({"Ungültige", "Ungültig", "ungültig"})
SINGLE_VALID_HEADINGS: frozenset[str] = frozenset({"Gültige", "Gültig", "gültig"})

_PREFIX_FIRST_INVALID = "E_Ungültige"
_PREFIX_FIRST_VALID = "E_Gültige"
_PREFIX_SECOND_INVALID = "Z_Ungültige"
_PREFIX_SECOND_VALID = "Z_Gültige"

_SUFFIX_FIRST_INVALID = "Ungültige - Erststimmen"
_SUFFIX_FIRST_VALID = "Gültige - Erststimmen"
_SUFFIX_SECOND_INVALID = "Ungültige - Zweitstimmen"
_SUFFIX_SECOND_VALID = "Gültige - Zweitstimmen"
_SUFFIX_FIRST = " - Erststimmen"
_SUFFIX_SECOND = " - Zweitstimmen"

_GROUP_OPTION_NAMES: frozenset[str] = frozenset({"übrige", "sonstige", "wgr/eb"})
_PLAIN_INT_RE = re.compile(r"^-?\d+$")
_GROUPED_INT_RE = re.compile(r"^-?\d{1,3}(?:\.\d{3})+$")
_DASH_MARKERS: frozenset[str] = frozenset({"-", "–", "—"})


@dataclass(frozen=True)
class OptionColumn:
    """One option column located in a result CSV header."""

    column_index: int
    option: Option


@dataclass(frozen=True)
class ContestColumns:
    """Column indices for one contest inside a result CSV."""

    kind: ContestKind
    position: int
    invalid_index: int | None
    valid_index: int
    options: tuple[OptionColumn, ...]

    def to_contest(self) -> Contest:
        return Contest(
            kind=self.kind,
            position=self.position,
            options=tuple(col.option for col in self.options),
        )


@dataclass(frozen=True)
class ResultHeader:
    """Parsed column map of one federal election result CSV."""

    roles: dict[str, int]
    contests: tuple[ContestColumns, ...]
    trailing_empty_indices: tuple[int, ...]


@dataclass(frozen=True)
class QueryKey:
    """Caller-supplied official municipality key (8-digit AGS, 11-digit, or 12-digit ARS)."""

    raw: str
    ags: str
    association: str | None


@dataclass(frozen=True)
class RowKey:
    """Administrative and electoral key components extracted from one CSV row."""

    state: str
    region: str
    district: str
    association: str | None
    municipality: str
    constituency: str | None
    postal_group: str | None
    ags: str
    area_key: str

    @property
    def pairing_key(self) -> tuple[str, ...]:
        """Stable tuple for pairing rows across first- and second-vote files."""
        return (
            self.constituency or "",
            self.state,
            self.region,
            self.district,
            self.association or "",
            self.municipality,
            self.postal_group or "",
        )


def _classify_option_kind(printed_name: str, contest_kind: ContestKind) -> OptionKind:
    if printed_name.strip().lower() in _GROUP_OPTION_NAMES:
        return "group"
    if contest_kind == "first_vote":
        return "candidate"
    return "list"


def _make_option(
    position: int,
    printed_name: str,
    source_column: str,
    contest_kind: ContestKind,
) -> Option:
    clean = printed_name.strip()
    if not clean:
        raise UnknownColumnError(source_column)
    return Option(
        position=position,
        kind=_classify_option_kind(clean, contest_kind),
        printed_name=clean,
        printed_short=clean,
        source_column=source_column,
    )


def _trim_trailing_empty(header_cells: list[str]) -> tuple[list[str], tuple[int, ...]]:
    end = len(header_cells)
    while end > 0 and not header_cells[end - 1].strip():
        end -= 1
    return [c.strip() for c in header_cells[:end]], tuple(range(end, len(header_cells)))


def _parse_combined_prefix(
    headings: list[str],
    start_idx: int,
    roles: dict[str, int],
    *,
    member_name: str,
) -> tuple[tuple[ContestColumns, ...], int]:
    first_inv: int | None = None
    first_val: int | None = None
    second_inv: int | None = None
    second_val: int | None = None
    first_opts: list[OptionColumn] = []
    second_opts: list[OptionColumn] = []
    phase = "first_meta"
    idx = start_idx

    while idx < len(headings):
        heading = headings[idx]
        if heading in TRAILING_NAME_HEADINGS:
            break
        if phase == "first_meta":
            if heading == _PREFIX_FIRST_INVALID:
                first_inv = idx
            elif heading == _PREFIX_FIRST_VALID:
                first_val = idx
                phase = "first_opts"
            else:
                raise UnknownColumnError(heading, member=member_name)
        elif phase == "first_opts":
            if heading == _PREFIX_SECOND_INVALID:
                second_inv = idx
                phase = "second_meta"
            elif heading == _PREFIX_SECOND_VALID:
                second_val = idx
                phase = "second_opts"
            elif heading.startswith("E_"):
                opt = _make_option(len(first_opts) + 1, heading[2:], heading, "first_vote")
                first_opts.append(OptionColumn(idx, opt))
            else:
                raise UnknownColumnError(heading, member=member_name)
        elif phase == "second_meta":
            if heading == _PREFIX_SECOND_VALID:
                second_val = idx
                phase = "second_opts"
            else:
                raise UnknownColumnError(heading, member=member_name)
        else:
            if heading.startswith("Z_"):
                opt = _make_option(len(second_opts) + 1, heading[2:], heading, "second_vote")
                second_opts.append(OptionColumn(idx, opt))
            else:
                raise UnknownColumnError(heading, member=member_name)
        idx += 1

    if first_val is None or second_val is None:
        raise ElectionFileError(f"Combined prefix header incomplete in {member_name!r}")
    contests = (
        ContestColumns("first_vote", 1, first_inv, first_val, tuple(first_opts)),
        ContestColumns("second_vote", 2, second_inv, second_val, tuple(second_opts)),
    )
    return contests, idx


def _parse_combined_suffix(
    headings: list[str],
    start_idx: int,
    roles: dict[str, int],
    *,
    member_name: str,
) -> tuple[tuple[ContestColumns, ...], int]:
    first_inv: int | None = None
    first_val: int | None = None
    second_inv: int | None = None
    second_val: int | None = None
    first_opts: list[OptionColumn] = []
    second_opts: list[OptionColumn] = []
    phase = "first_meta"
    idx = start_idx

    while idx < len(headings):
        heading = headings[idx]
        if heading in TRAILING_NAME_HEADINGS:
            break
        if phase == "first_meta":
            if heading == _SUFFIX_FIRST_INVALID:
                first_inv = idx
            elif heading == _SUFFIX_FIRST_VALID:
                first_val = idx
                phase = "first_opts"
            else:
                raise UnknownColumnError(heading, member=member_name)
        elif phase == "first_opts":
            if heading == _SUFFIX_SECOND_INVALID:
                second_inv = idx
                phase = "second_meta"
            elif heading == _SUFFIX_SECOND_VALID:
                second_val = idx
                phase = "second_opts"
            elif heading.endswith(_SUFFIX_FIRST):
                name = heading.removesuffix(_SUFFIX_FIRST)
                opt = _make_option(len(first_opts) + 1, name, heading, "first_vote")
                first_opts.append(OptionColumn(idx, opt))
            else:
                raise UnknownColumnError(heading, member=member_name)
        elif phase == "second_meta":
            if heading == _SUFFIX_SECOND_VALID:
                second_val = idx
                phase = "second_opts"
            else:
                raise UnknownColumnError(heading, member=member_name)
        else:
            if heading.endswith(_SUFFIX_SECOND):
                name = heading.removesuffix(_SUFFIX_SECOND)
                opt = _make_option(len(second_opts) + 1, name, heading, "second_vote")
                second_opts.append(OptionColumn(idx, opt))
            else:
                raise UnknownColumnError(heading, member=member_name)
        idx += 1

    if first_val is None or second_val is None:
        raise ElectionFileError(f"Combined suffix header incomplete in {member_name!r}")
    contests = (
        ContestColumns("first_vote", 1, first_inv, first_val, tuple(first_opts)),
        ContestColumns("second_vote", 2, second_inv, second_val, tuple(second_opts)),
    )
    return contests, idx


def parse_result_header(
    header_cells: list[str],
    *,
    member_name: str,
    default_contest_kind: ContestKind,
    contest_position: int = 1,
) -> ResultHeader:
    """Locate every column in a federal result CSV by its printed heading."""
    headings, trailing_empty = _trim_trailing_empty(header_cells)
    roles: dict[str, int] = {}
    idx = 0

    # Phase 1: structural / administrative / turnout columns before contest block.
    contest_markers = (
        SINGLE_INVALID_HEADINGS
        | SINGLE_VALID_HEADINGS
        | {_PREFIX_FIRST_INVALID, _PREFIX_FIRST_VALID, _SUFFIX_FIRST_INVALID, _SUFFIX_FIRST_VALID}
    )
    while idx < len(headings) and headings[idx] not in contest_markers:
        heading = headings[idx]
        if not heading:
            raise UnknownColumnError("", member=member_name)
        role = RESULT_STRUCTURAL_HEADINGS.get(heading)
        if role is None:
            raise UnknownColumnError(heading, member=member_name)
        if role in roles:
            raise ElectionFileError(
                f"Duplicate structural column {heading!r} (role {role}) in {member_name!r}"
            )
        roles[role] = idx
        idx += 1

    if idx >= len(headings):
        raise ElectionFileError(f"No valid/invalid vote columns found in {member_name!r}")

    # Phase 2: contest vote columns.
    first_marker = headings[idx]
    if first_marker in {_PREFIX_FIRST_INVALID, _PREFIX_FIRST_VALID}:
        contests, idx = _parse_combined_prefix(headings, idx, roles, member_name=member_name)
    elif first_marker in {_SUFFIX_FIRST_INVALID, _SUFFIX_FIRST_VALID}:
        contests, idx = _parse_combined_suffix(headings, idx, roles, member_name=member_name)
    else:
        inv_idx: int | None = None
        val_idx: int | None = None
        if headings[idx] in SINGLE_INVALID_HEADINGS:
            inv_idx = idx
            idx += 1
        if idx < len(headings) and headings[idx] in SINGLE_VALID_HEADINGS:
            val_idx = idx
            idx += 1
        if val_idx is None:
            raise ElectionFileError(f"Missing valid-votes column in {member_name!r}")
        opts: list[OptionColumn] = []
        while idx < len(headings):
            heading = headings[idx]
            if heading in TRAILING_NAME_HEADINGS:
                break
            if not heading or heading in RESULT_STRUCTURAL_HEADINGS or heading in contest_markers:
                raise UnknownColumnError(heading, member=member_name)
            opt = _make_option(len(opts) + 1, heading, heading, default_contest_kind)
            opts.append(OptionColumn(idx, opt))
            idx += 1
        contests = (
            ContestColumns(default_contest_kind, contest_position, inv_idx, val_idx, tuple(opts)),
        )

    # Phase 3: trailing district-name columns only.
    while idx < len(headings):
        heading = headings[idx]
        role = TRAILING_NAME_HEADINGS.get(heading)
        if role is None:
            raise UnknownColumnError(heading, member=member_name)
        if role in roles:
            raise ElectionFileError(f"Duplicate trailing column {heading!r} in {member_name!r}")
        roles[role] = idx
        idx += 1

    # Verify required structural columns are present.
    for req in ("state", "district", "unit_kind_code", "entitled", "voters"):
        if req not in roles:
            raise ElectionFileError(f"Missing required column role {req!r} in {member_name!r}")
    if "municipality" not in roles and "association_and_municipality" not in roles:
        raise ElectionFileError(
            f"Missing municipality key column in {member_name!r} "
            "(expected 'Gemeinde' or 'Verbandsgemeinde und Gemeinde')"
        )

    return ResultHeader(roles=roles, contests=contests, trailing_empty_indices=trailing_empty)


def parse_query_key(key: str) -> QueryKey:
    """Validate and parse an official municipality key (8, 11 or 12 digits)."""
    cleaned = key.strip()
    if not cleaned.isascii() or not cleaned.isdigit() or len(cleaned) not in {8, 11, 12}:
        raise ElectionFileError(
            f"Official municipality key must be 8 (AGS), 11 or 12 (ARS) ASCII digits, got {key!r}"
        )
    if len(cleaned) == 8:
        return QueryKey(raw=cleaned, ags=cleaned, association=None)
    if len(cleaned) == 11:
        return QueryKey(raw=cleaned, ags=cleaned[:5] + cleaned[8:], association=cleaned[5:8])
    return QueryKey(raw=cleaned, ags=cleaned[:5] + cleaned[9:], association=cleaned[5:9])


def infer_association_width(rows: list[list[str]], roles: dict[str, int]) -> int:
    """Determine structurally whether Verbandsgemeinde has width 0, 3 or 4."""
    if "association_and_municipality" in roles:
        return 3
    assoc_idx = roles.get("association")
    if assoc_idx is None:
        return 0
    saw_four = False
    saw_unpadded = False
    for row in rows:
        if assoc_idx >= len(row):
            continue
        val = row[assoc_idx].strip()
        if not val:
            continue
        if len(val) >= 4:
            saw_four = True
            break
        if len(val) < 3:
            saw_unpadded = True
    if saw_four or saw_unpadded:
        return 4
    return 3


def extract_row_key(row: list[str], roles: dict[str, int], *, vg_width: int) -> RowKey:
    """Extract normalized key components from one parsed CSV row."""
    state = row[roles["state"]].strip().zfill(2)
    region = row[roles["region"]].strip() if "region" in roles else "0"
    if not region:
        region = "0"
    district = row[roles["district"]].strip().zfill(2)

    if "association_and_municipality" in roles:
        combined = row[roles["association_and_municipality"]].strip().zfill(6)
        association: str | None = combined[:-3].zfill(3)
        municipality = combined[-3:].zfill(3)
    else:
        municipality = row[roles["municipality"]].strip().zfill(3)
        if vg_width > 0 and "association" in roles:
            association = row[roles["association"]].strip().zfill(vg_width)
        else:
            association = None

    constituency = (
        row[roles["constituency"]].strip().zfill(3)
        if "constituency" in roles and row[roles["constituency"]].strip()
        else None
    )
    postal_group = (
        row[roles["postal_group_code"]].strip().zfill(2)
        if "postal_group_code" in roles and row[roles["postal_group_code"]].strip()
        else None
    )
    ags = f"{state}{region}{district}{municipality}"
    if association is not None:
        area_key = f"{state}{region}{district}{association}{municipality}"
    else:
        area_key = ags
    return RowKey(
        state=state,
        region=region,
        district=district,
        association=association,
        municipality=municipality,
        constituency=constituency,
        postal_group=postal_group,
        ags=ags,
        area_key=area_key,
    )


def key_matches(query: QueryKey, row_key: RowKey) -> bool:
    """Return True when ``row_key`` belongs to the municipality identified by ``query``.

    Matches on the 8-digit municipality key (AGS) so a municipality whose
    association code was renumbered since the election is still found.
    """
    return row_key.ags == query.ags


def association_differs(query: QueryKey, row_key: RowKey) -> bool:
    """Return True when query and row both carry non-zero association codes that differ."""
    if query.association is None or row_key.association is None:
        return False
    q_nonzero = query.association.lstrip("0")
    r_nonzero = row_key.association.lstrip("0")
    return bool(q_nonzero and r_nonzero and q_nonzero != r_nonzero)


def parse_optional_int(
    raw: str,
    *,
    column: str,
    source_ref: str,
    is_option_column: bool = False,
) -> int | None:
    """Parse an integer cell (including German thousands dots); empty returns None."""
    text = raw.strip()
    if not text:
        return None
    if _PLAIN_INT_RE.fullmatch(text):
        try:
            return int(text)
        except ValueError as exc:
            raise ElectionFileError(
                f"Integer out of range in column {column!r} ({source_ref}): {exc}"
            ) from exc
    if _GROUPED_INT_RE.fullmatch(text):
        try:
            return int(text.replace(".", ""))
        except ValueError as exc:
            raise ElectionFileError(
                f"Integer out of range in column {column!r} ({source_ref}): {exc}"
            ) from exc
    if is_option_column:
        raise UnknownColumnError(column, member=source_ref)
    raise ElectionFileError(f"Non-integer value {text!r} in column {column!r} ({source_ref})")


def clean_optional_label(raw: str) -> str | None:
    """Trim a text label, turning empty strings and publisher dash placeholders into None."""
    text = raw.strip()
    if not text or text in _DASH_MARKERS:
        return None
    return text
