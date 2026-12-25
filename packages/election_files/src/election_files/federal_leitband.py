"""Heading-driven reader for the federal ``Leitband`` name companion CSV.

Attaches official names for administrative and electoral areas above a unit,
and district-level names whenever a ``Leitband`` carries a ``Wahlbezirk`` column.
Municipality rows are indexed with constituency and postal group as well as
administrative key; falling back to a shorter key attaches a name only when
exactly one distinct name remains, otherwise ``None`` with an
``ambiguous_leitband_name`` note.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from election_files.federal_columns import RowKey, clean_optional_label
from election_files.reading import AreaRef, ElectionFileError, ReadingNote, UnknownColumnError
from election_files.zip_io import detect_delimiter, parse_csv_with_line_numbers

_CONSTITUENCY_RANGE_RE = re.compile(r"\(\d+(?:[-,]\d+)*\)\s*$")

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
    state_candidates: dict[str, set[str]] = field(default_factory=dict)
    regions: dict[tuple[str, str], str] = field(default_factory=dict)
    districts: dict[tuple[str, str, str], str] = field(default_factory=dict)
    associations: dict[tuple[str, str, str, str], str] = field(default_factory=dict)
    constituency_candidates: dict[str, set[str]] = field(default_factory=dict)
    municipalities_full: dict[tuple[str, str, str, str, str, str, str], set[str]] = field(
        default_factory=dict
    )
    municipalities_by_wk: dict[tuple[str, str, str, str, str, str], set[str]] = field(
        default_factory=dict
    )
    municipalities_by_pg: dict[tuple[str, str, str, str, str, str], set[str]] = field(
        default_factory=dict
    )
    municipalities_by_key: dict[tuple[str, str, str, str, str], set[str]] = field(
        default_factory=dict
    )
    municipalities_by_ags: dict[str, set[str]] = field(default_factory=dict)
    units_by_kind: dict[tuple[str, str, str], str] = field(default_factory=dict)
    units_by_number: dict[tuple[str, str], str] = field(default_factory=dict)

    @property
    def states(self) -> dict[str, str]:
        """Unambiguous state names keyed by 2-digit state code."""
        return {k: next(iter(v)) for k, v in self.state_candidates.items() if len(v) == 1}

    @property
    def constituencies(self) -> dict[str, str]:
        """Unambiguous constituency names keyed by 3-digit constituency number."""
        return {k: next(iter(v)) for k, v in self.constituency_candidates.items() if len(v) == 1}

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

    def _resolve_candidates(
        self,
        candidates: set[str] | None,
        *,
        level_label: str,
        key_label: str,
        source_ref: str | None,
    ) -> tuple[str | None, ReadingNote | None]:
        if not candidates:
            return None, None
        if len(candidates) == 1:
            return next(iter(candidates)), None
        return (
            None,
            ReadingNote(
                code="ambiguous_leitband_name",
                message=(
                    f"Leitband has {len(candidates)} {level_label} name candidates for "
                    f"{key_label}; no name attached"
                ),
                source_ref=source_ref,
            ),
        )

    def build_areas(
        self,
        row_key: RowKey,
        *,
        fallback_municipality_name: str | None = None,
        source_ref: str | None = None,
    ) -> tuple[tuple[AreaRef, ...], list[ReadingNote]]:
        """Build areas above/at a unit with Leitband names; note ambiguous matches."""
        notes: list[ReadingNote] = []
        state_name, state_note = self._resolve_candidates(
            self.state_candidates.get(row_key.state),
            level_label="state",
            key_label=row_key.state,
            source_ref=source_ref,
        )
        if state_note is not None:
            notes.append(state_note)
        areas: list[AreaRef] = [
            AreaRef(level="state", key=row_key.state, name=state_name),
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
        muni_name, muni_note = self._lookup_municipality_name(row_key, source_ref=source_ref)
        if muni_name is None and fallback_municipality_name is not None:
            muni_name = fallback_municipality_name
            muni_note = None
        if muni_note is not None:
            notes.append(muni_note)
        areas.append(AreaRef(level="municipality", key=row_key.area_key, name=muni_name))
        if row_key.constituency is not None and row_key.constituency != "000":
            wk_name, wk_note = self._resolve_candidates(
                self.constituency_candidates.get(row_key.constituency),
                level_label="constituency",
                key_label=row_key.constituency,
                source_ref=source_ref,
            )
            if wk_note is not None:
                notes.append(wk_note)
            areas.append(
                AreaRef(level="federal_constituency", key=row_key.constituency, name=wk_name),
            )
        return tuple(areas), notes

    def _lookup_municipality_name(
        self,
        row_key: RowKey,
        *,
        source_ref: str | None = None,
    ) -> tuple[str | None, ReadingNote | None]:
        wk = row_key.constituency or "000"
        pg = row_key.postal_group or "00"
        vg_norm = (row_key.association or "").lstrip("0")
        land, rb, kr, gem = row_key.state, row_key.region, row_key.district, row_key.municipality

        buckets: list[set[str] | None] = [
            self.municipalities_full.get((wk, land, rb, kr, vg_norm, gem, pg)),
        ]
        if wk != "000":
            buckets.append(self.municipalities_by_wk.get((wk, land, rb, kr, vg_norm, gem)))
        if pg != "00":
            buckets.append(self.municipalities_by_pg.get((land, rb, kr, vg_norm, gem, pg)))
        buckets.append(self.municipalities_by_key.get((land, rb, kr, vg_norm, gem)))
        buckets.append(self.municipalities_by_ags.get(row_key.ags))

        for bucket in buckets:
            if bucket:
                return self._resolve_candidates(
                    bucket,
                    level_label="municipality",
                    key_label=row_key.area_key,
                    source_ref=source_ref,
                )
        return None, None


def _cell(row: list[str], roles: dict[str, int], role: str) -> str:
    idx = roles.get(role)
    if idx is None or idx >= len(row):
        return ""
    return row[idx].strip()


def _record_municipality(
    index: LeitbandIndex,
    wk: str,
    land: str,
    rb: str,
    kr: str,
    vg_norm: str,
    gem: str,
    pg: str,
    name: str,
) -> None:
    ags = f"{land}{rb}{kr}{gem}"
    index.municipalities_full.setdefault((wk, land, rb, kr, vg_norm, gem, pg), set()).add(name)
    index.municipalities_by_wk.setdefault((wk, land, rb, kr, vg_norm, gem), set()).add(name)
    index.municipalities_by_pg.setdefault((land, rb, kr, vg_norm, gem, pg), set()).add(name)
    index.municipalities_by_key.setdefault((land, rb, kr, vg_norm, gem), set()).add(name)
    index.municipalities_by_ags.setdefault(ags, set()).add(name)


def parse_leitband(text: str, *, member_name: str) -> LeitbandIndex:
    """Parse a federal ``Leitband`` CSV by its printed headings."""
    delimiter = detect_delimiter(text.splitlines())
    preamble, _hdr_line, header_cells, numbered_rows = parse_csv_with_line_numbers(
        text, delimiter, member_name=member_name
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
    for lineno, row in numbered_rows:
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
        pg = (
            (_cell(row, roles, "postal_group_code") or "0").zfill(2)
            if "postal_group_code" in roles
            else "00"
        )
        size_class = _cell(row, roles, "municipality_size_class")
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
            index.state_candidates.setdefault(land, set()).add(name)
        elif satz == "20":
            index.regions[(land, rb)] = name
        elif satz in {"30", "8"}:
            if wk != "000":
                index.constituency_candidates.setdefault(wk, set()).add(name)
        elif satz in {"40", "7"}:
            index.districts[(land, rb, kr)] = name
        elif satz == "9":
            index.districts.setdefault((land, rb, kr), name)
        elif satz == "50":
            if vg_norm:
                index.associations[(land, rb, kr, vg_norm)] = name
        elif satz in {"60", "1"}:
            _record_municipality(index, wk, land, rb, kr, vg_norm, gem, pg, name)
        else:
            _index_untyped_row(index, wk, land, rb, kr, vg_norm, gem, pg, size_class, name)

    return index


def _index_untyped_row(
    index: LeitbandIndex,
    wk: str,
    land: str,
    rb: str,
    kr: str,
    vg_norm: str,
    gem: str,
    pg: str,
    size_class: str,
    name: str,
) -> None:
    if gem != "000" or (size_class and size_class.strip("0")):
        _record_municipality(index, wk, land, rb, kr, vg_norm, gem, pg, name)
        return
    if wk != "000" and kr == "00":
        if not name.lower().endswith("(teil)") and not _CONSTITUENCY_RANGE_RE.search(name):
            index.constituency_candidates.setdefault(wk, set()).add(name)
        return
    if wk != "000" and kr != "00":
        index.districts.setdefault((land, rb, kr), name)
        return
    if vg_norm:
        index.associations[(land, rb, kr, vg_norm)] = name
    elif kr != "00":
        index.districts[(land, rb, kr)] = name
    elif rb != "0":
        index.regions[(land, rb)] = name
    elif not _CONSTITUENCY_RANGE_RE.search(name):
        index.state_candidates.setdefault(land, set()).add(name)
