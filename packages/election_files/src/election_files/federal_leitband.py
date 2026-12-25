"""Heading-driven reader for the federal ``Leitband`` name companion CSV.

Attaches official names for administrative and electoral areas above a unit,
and district-level names whenever a ``Leitband`` carries a ``Wahlbezirk`` column.
A less exact fallback key is used only when it is the sole candidate (M4).
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field

from election_files.federal_columns import RowKey, clean_optional_label
from election_files.reading import AreaRef, ElectionFileError, ReadingNote, UnknownColumnError
from election_files.zip_io import detect_delimiter, split_preamble_and_header

LEITBAND_HEADINGS: dict[str, str] = {
    "Satzart": "record_type",
    "Wahlkreis": "constituency",
    "Land": "state",
    "Regierungsbezirk": "region",
    "Reg.-Bezirk": "region",
    "Kreis": "district",
    "Verbandsgemeinde": "association",
    "Verbandsgemeinde und Gemeinde": "association_and_municipality",
    "Gemeinde": "municipality",
    "Wahlbezirk": "unit_number",
    "Bezirksart": "unit_kind_code",
    "Gemeindegröße": "municipality_size_class",
    "Größenklasse": "municipality_size_class",
    "evangelische Bevölkerung": "structural_share_protestant",
    "Anteil Selbstständige und Mithelfende": "structural_share_self_employed",
    "Anteil Beamte und Angestellte": "structural_share_salaried",
    "Kennziffer Briefwahlzugehörigkeit": "postal_group_code",
    "Name": "name",
    "Gemeinde Name": "name",
    "Gemeindename": "name",
    "Gemeinde-/Verbands-/Kreis-/Regierungsbezirks-/Land-/Wahlkreistext": "name",
    "Textkennzeichen": "text_code",
    "Bemerkungen": "remarks",
}


@dataclass
class LeitbandIndex:
    """Lookup tables of official area and district names read from ``Leitband``."""

    preamble: tuple[str, ...] = ()
    states: dict[str, str] = field(default_factory=dict)
    regions: dict[tuple[str, str], str] = field(default_factory=dict)
    districts: dict[tuple[str, str, str], str] = field(default_factory=dict)
    associations: dict[tuple[str, str, str, str], str] = field(default_factory=dict)
    municipalities: dict[tuple[str, str, str, str, str], str] = field(default_factory=dict)
    municipalities_by_ags: dict[str, set[tuple[str, str]]] = field(default_factory=dict)
    constituencies: dict[str, str] = field(default_factory=dict)
    units_by_kind: dict[tuple[str, str, str], str] = field(default_factory=dict)
    units_by_number: dict[tuple[str, str], str] = field(default_factory=dict)

    def lookup_unit_name(
        self,
        ags: str,
        number: str,
        unit_kind_code: str,
    ) -> str | None:
        """Return the polling/postal district name from Leitband, if any."""
        if not number:
            return None
        by_kind = self.units_by_kind.get((ags, number, unit_kind_code))
        if by_kind is not None:
            return by_kind
        return self.units_by_number.get((ags, number))

    def build_areas(
        self,
        row_key: RowKey,
        *,
        fallback_municipality_name: str | None = None,
        source_ref: str | None = None,
    ) -> tuple[tuple[AreaRef, ...], ReadingNote | None]:
        """Build areas above/at a unit with Leitband names; note ambiguous fallbacks (M4)."""
        areas: list[AreaRef] = [
            AreaRef(
                level="state",
                key=row_key.state,
                name=self.states.get(row_key.state),
            )
        ]
        if row_key.region != "0":
            areas.append(
                AreaRef(
                    level="region",
                    key=f"{row_key.state}{row_key.region}",
                    name=self.regions.get((row_key.state, row_key.region)),
                )
            )
        if row_key.district != "00":
            areas.append(
                AreaRef(
                    level="district",
                    key=f"{row_key.state}{row_key.region}{row_key.district}",
                    name=self.districts.get((row_key.state, row_key.region, row_key.district)),
                )
            )
        if row_key.association is not None and row_key.association.strip("0"):
            assoc_norm = row_key.association.lstrip("0")
            areas.append(
                AreaRef(
                    level="association",
                    key=f"{row_key.state}{row_key.region}{row_key.district}{row_key.association}",
                    name=self.associations.get(
                        (row_key.state, row_key.region, row_key.district, assoc_norm)
                    ),
                )
            )
        muni_name, ambig_note = self._lookup_municipality_name(row_key, source_ref=source_ref)
        if muni_name is None:
            muni_name = fallback_municipality_name
            if muni_name is not None:
                ambig_note = None
        areas.append(AreaRef(level="municipality", key=row_key.area_key, name=muni_name))
        if row_key.constituency is not None and row_key.constituency != "000":
            areas.append(
                AreaRef(
                    level="constituency",
                    key=row_key.constituency,
                    name=self.constituencies.get(row_key.constituency),
                )
            )
        return tuple(areas), ambig_note

    def _lookup_municipality_name(
        self,
        row_key: RowKey,
        *,
        source_ref: str | None = None,
    ) -> tuple[str | None, ReadingNote | None]:
        assoc_norm = (row_key.association or "").lstrip("0")
        exact = self.municipalities.get(
            (row_key.state, row_key.region, row_key.district, assoc_norm, row_key.municipality)
        )
        if exact is not None:
            return exact, None
        candidates = self.municipalities_by_ags.get(row_key.ags)
        if not candidates:
            return None, None
        if len(candidates) == 1:
            return next(iter(candidates))[1], None
        return (
            None,
            ReadingNote(
                code="ambiguous_leitband_name",
                message=(
                    f"Leitband has {len(candidates)} municipality name candidates for "
                    f"{row_key.area_key}; no name attached"
                ),
                source_ref=source_ref,
            ),
        )


def _cell(row: list[str], roles: dict[str, int], role: str) -> str:
    idx = roles.get(role)
    if idx is None or idx >= len(row):
        return ""
    return row[idx].strip()


def _record_municipality(
    index: LeitbandIndex,
    land: str,
    rb: str,
    kr: str,
    vg_norm: str,
    gem: str,
    name: str,
) -> None:
    ags = f"{land}{rb}{kr}{gem}"
    index.municipalities[(land, rb, kr, vg_norm, gem)] = name
    index.municipalities_by_ags.setdefault(ags, set()).add((vg_norm, name))


def parse_leitband(text: str, *, member_name: str) -> LeitbandIndex:
    """Parse a federal ``Leitband`` CSV by its printed headings."""
    lines = text.splitlines()
    delimiter = detect_delimiter(lines)
    preamble, hdr_line, header_cells = split_preamble_and_header(
        lines, delimiter, member_name=member_name
    )

    end = len(header_cells)
    while end > 0 and not header_cells[end - 1].strip():
        end -= 1
    roles: dict[str, int] = {}
    for idx, raw_heading in enumerate(header_cells[:end]):
        heading = raw_heading.strip()
        role = LEITBAND_HEADINGS.get(heading)
        if role is None:
            raise UnknownColumnError(heading, member=member_name)
        if role in roles:
            raise ElectionFileError(f"Duplicate Leitband column {heading!r} in {member_name!r}")
        roles[role] = idx

    for req in ("state", "district", "name"):
        if req not in roles:
            raise ElectionFileError(f"Leitband {member_name!r} missing required column {req!r}")
    if "municipality" not in roles and "association_and_municipality" not in roles:
        raise ElectionFileError(f"Leitband {member_name!r} missing municipality column")

    expected_width = len(header_cells)
    index = LeitbandIndex(preamble=tuple(preamble))
    try:
        parsed_csv_rows = list(csv.reader(lines[hdr_line:], delimiter=delimiter))
    except csv.Error as exc:
        raise ElectionFileError(f"Malformed CSV in {member_name!r}: {exc}") from exc
    for lineno, row in enumerate(parsed_csv_rows, hdr_line + 1):
        if not row or not any(c.strip() for c in row):
            continue
        if len(row) != expected_width:
            raise ElectionFileError(
                f"Row has {len(row)} columns, expected {expected_width} "
                f"({member_name}:line {lineno})"
            )
        name = clean_optional_label(_cell(row, roles, "name"))
        if name is None:
            continue
        land = _cell(row, roles, "state").zfill(2)
        rb = _cell(row, roles, "region") or "0"
        kr = _cell(row, roles, "district").zfill(2)
        wk = _cell(row, roles, "constituency").zfill(3) if "constituency" in roles else "000"
        if "association_and_municipality" in roles:
            combined = _cell(row, roles, "association_and_municipality").zfill(6)
            vg_norm = combined[:-3].lstrip("0")
            gem = combined[-3:].zfill(3)
        else:
            vg_norm = _cell(row, roles, "association").lstrip("0")
            gem = _cell(row, roles, "municipality").zfill(3)

        wbz = _cell(row, roles, "unit_number")
        if wbz:
            ags = f"{land}{rb}{kr}{gem}"
            bez = _cell(row, roles, "unit_kind_code")
            if bez:
                index.units_by_kind[(ags, wbz, bez)] = name
            else:
                index.units_by_number.setdefault((ags, wbz), name)
            continue

        satz = _cell(row, roles, "record_type")
        if satz == "10":
            index.states[land] = name
        elif satz == "20":
            index.regions[(land, rb)] = name
        elif satz in {"30", "8"}:
            if wk != "000":
                index.constituencies[wk] = name
        elif satz in {"40", "7"}:
            index.districts[(land, rb, kr)] = name
        elif satz == "9":
            index.districts.setdefault((land, rb, kr), name)
        elif satz == "50":
            if vg_norm:
                index.associations[(land, rb, kr, vg_norm)] = name
        elif satz in {"60", "1"}:
            _record_municipality(index, land, rb, kr, vg_norm, gem, name)
        else:
            _index_untyped_row(index, land, rb, kr, vg_norm, gem, wk, name)

    return index


def _index_untyped_row(
    index: LeitbandIndex,
    land: str,
    rb: str,
    kr: str,
    vg_norm: str,
    gem: str,
    wk: str,
    name: str,
) -> None:
    if gem != "000":
        _record_municipality(index, land, rb, kr, vg_norm, gem, name)
        return
    if wk != "000" and kr == "00":
        index.constituencies[wk] = name
        return
    if wk != "000" and kr != "00":
        _record_municipality(index, land, rb, kr, vg_norm, gem, name)
        index.districts.setdefault((land, rb, kr), name)
        return
    if vg_norm:
        index.associations[(land, rb, kr, vg_norm)] = name
    elif kr != "00":
        index.districts[(land, rb, kr)] = name
    elif rb != "0":
        index.regions[(land, rb)] = name
    else:
        index.states[land] = name
