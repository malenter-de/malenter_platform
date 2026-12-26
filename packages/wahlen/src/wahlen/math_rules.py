"""Rounding, folding, basis, anomaly-note and comparison rules for ``wahlen``.

Every rule about what may be compared with what lives here and nowhere else:
- percentages and percentage-point differences are computed from exact integer
  ratios and rounded once, half up (``ROUND_HALF_UP``), to one decimal place;
- ``folded`` follows one uniform rule for all elections;
- comparisons are refused across different ``basis`` values, across ``unknown``
  bases, across place breaks, across election kinds, across declared gaps, or
  whenever a source note reports ``merged_ballot_box`` or ``joint_postal_district``;
- unknown reading note codes stop the run.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from fractions import Fraction

from election_files import ElectionKind
from wahlen.model import Basis, BilingualText, GapDef, NoteRow, UnitRow
from wahlen.places import canonical_unit_number

_ONE_DECIMAL = Decimal("0.1")
FOLD_THRESHOLD_PERCENT = 5.0

REASON_FIRST_ELECTION = BilingualText(
    de="Erste erfasste Wahl dieser Art.",
    en="First recorded election of this kind.",
)
REASON_MISSING_CONTEST = BilingualText(
    de="Dieser Stimmtyp fehlt in der vorherigen Wahl.",
    en="This vote type is absent in the previous election.",
)
REASON_DIFFERENT_BASIS = BilingualText(
    de="Unterschiedliche Zählgrundlage zwischen den Wahlen.",
    en="Different counting basis between elections.",
)
REASON_UNKNOWN_BASIS = BilingualText(
    de="Die Quelle gibt nicht an, ob Briefwahlstimmen enthalten sind.",
    en="The source does not state whether postal votes are included.",
)
REASON_COUNTED_WITH_OTHER = BilingualText(
    de="Urnenwahlbezirk wurde mit einem anderen Wahlbezirk zusammen ausgezählt.",
    en="Ballot box was counted together with another polling district.",
)
REASON_JOINT_POSTAL = BilingualText(
    de="Briefwahlstimmen sind unter einem gemeinsamen Briefwahlbezirk verbucht.",
    en="Postal votes are recorded under a joint postal district key.",
)
REASON_DIFFERENT_KIND = BilingualText(
    de="Unterschiedliche Wahlarten werden nicht miteinander verglichen.",
    en="Different election kinds are never compared.",
)
REASON_NO_PARTY_IDENTITY = BilingualText(
    de="Keine eindeutige Parteizuordnung für einen Vergleich.",
    en="No stable party identity for comparison.",
)
REASON_NOT_ON_BALLOT = BilingualText(
    de="Trat bei der vorherigen Wahl nicht an.",
    en="Did not stand in the previous election.",
)
REASON_MISSING_VOTES = BilingualText(
    de="Fehlende Stimmenzahl für einen Vergleich.",
    en="Missing vote count for comparison.",
)
REASON_UNIT_NOT_COMPARED = BilingualText(
    de="Wahlbezirke werden über Orte verglichen, nicht über Bezirksnummern.",
    en="Polling districts are compared via places, not district numbers.",
)
REASON_PLACE_MISSING_PREV = BilingualText(
    de="Ort war in der vorherigen Wahl nicht gesondert erfasst.",
    en="Place was not recorded separately in the previous election.",
)
REASON_MISSING_ELECTION_BETWEEN = BilingualText(
    de="Zwischen diesen beiden Zeitpunkten liegt eine Wahl ohne Eintrag.",
    en="An election without an entry lies between these two points.",
)

# Informational note codes emitted by packages/election_files that do not
# invalidate district comparability on their own.
KNOWN_INFO_NOTE_CODES: frozenset[str] = frozenset(
    {
        "adjusted_figures",
        "turnout_breakdown_deviation",
        "negative_vote_count",
        "trailing_name_overflow",
        "special_district",
        "unassigned_voters_district",
        "unexpected_district_type",
        "unpaired_contest_row",
        "duplicate_unit_number_across_kinds",
        "duplicate_unit_number",
        # A name, a key or a heading was unclear; the figures were not.
        "ambiguous_leitband_name",
        "empty_option_column",
        "key_association_changed",
        # The reading says so in its fields as well (status, basis).
        "partial_repeat_election",
        "postal_mode_unstated",
        # Two printed figures disagree; the checks compare the figures themselves.
        "paired_turnout_mismatch",
        "votes_sum_mismatch",
        # What the publisher printed beside the figures, and which layout was read.
        "source_remark",
        "companion_remark",
        "headerless_layout",
        # Parts of a workbook that hold no row of a district.
        "extra_sheet_ignored",
        "skipped_formula_total",
        "unmapped_empty_code_column",
        # The option carries every name of the shared code; a name no party answers to fails.
        "shared_option_code",
    }
)
NOTE_CODE_MERGED_BALLOT_BOX = "merged_ballot_box"
NOTE_CODE_JOINT_POSTAL_DISTRICT = "joint_postal_district"
KNOWN_NOTE_CODES: frozenset[str] = KNOWN_INFO_NOTE_CODES | frozenset(
    {NOTE_CODE_MERGED_BALLOT_BOX, NOTE_CODE_JOINT_POSTAL_DISTRICT}
)

_FEDERAL_MERGED_PARTNER_RE = re.compile(
    r"^Ballot box \S+ \(code \S+\) was counted in ([A-Za-z0-9]+) \((\d{8,14})\)$"
)
_WAHLEN_SH_MERGED_PARTNER_RE = re.compile(
    r"^Polling district \S+ \(\d{8,14}\) was counted in ([A-Za-z0-9]+)(?: / (\d{8,14}))?$"
)


def _area_key_ags(key: str) -> str:
    digits = key.strip()
    if len(digits) == 12:
        return digits[:5] + digits[9:12]
    if len(digits) == 14:
        return digits[:5] + digits[9:12]
    if len(digits) == 11:
        return digits[:5] + digits[8:11]
    return digits[:8]


class UnknownNoteCodeError(ValueError):
    """Raised when a reading carries a note code that ``wahlen`` does not recognise."""

    def __init__(self, code: str, *, source_ref: str | None = None) -> None:
        self.code = code
        self.source_ref = source_ref
        where = f" ({source_ref})" if source_ref else ""
        super().__init__(f"Unknown reading note code {code!r}{where}")


def reason_zero_or_not_on_ballot(area_name: str) -> BilingualText:
    """Reason when an option was printed in an earlier file with 0 votes in the municipality."""
    return BilingualText(
        de=f"Bei der vorherigen Wahl keine Stimmen in {area_name} oder nicht angetreten.",
        en=f"No votes in {area_name} in the previous election, or did not stand.",
    )


def _normalize_zero(value: float) -> float:
    return 0.0 if value == 0.0 else value


def _round_fraction_one_decimal(value: Fraction) -> float:
    """Round an exact rational once, half up (away from zero), to 1 decimal."""
    negative = value < 0
    scaled = abs(value) * 10
    whole_tenths, rem = divmod(scaled.numerator, scaled.denominator)
    twice = 2 * rem
    if twice == 0:
        extra = 0
    elif twice < scaled.denominator:
        extra = 1
    elif twice == scaled.denominator:
        extra = 5
    else:
        extra = 9
    dec = (Decimal(whole_tenths) / Decimal(10)) + (Decimal(extra) / Decimal(100))
    if negative:
        dec = -dec
    return _normalize_zero(float(dec.quantize(_ONE_DECIMAL, rounding=ROUND_HALF_UP)))


def round_percent(numerator: int | None, denominator: int | None) -> float | None:
    """Compute ``numerator / denominator * 100`` rounded once, half up, to 1 decimal."""
    if numerator is None or denominator is None or denominator <= 0:
        return None
    return _round_fraction_one_decimal(Fraction(numerator * 100, denominator))


def round_decimal_str(value: str | None) -> float | None:
    """Round a decimal percentage string once, half up, to 1 decimal."""
    if value is None:
        return None
    try:
        dec = Decimal(value.strip())
    except InvalidOperation:
        return None
    return _normalize_zero(float(dec.quantize(_ONE_DECIMAL, rounding=ROUND_HALF_UP)))


def round_diff_percent(
    curr_votes: int,
    curr_valid: int,
    prev_votes: int,
    prev_valid: int,
) -> float | None:
    """Compute exact percentage-point difference over the common denominator, rounded once half up."""
    if curr_valid <= 0 or prev_valid <= 0:
        return None
    exact_diff = (Fraction(curr_votes, curr_valid) - Fraction(prev_votes, prev_valid)) * 100
    return _round_fraction_one_decimal(exact_diff)


def is_option_folded(kind: str, share_percent: float | None) -> bool:
    """Return ``OptionResult.folded`` by the single contract rule."""
    if kind == "group" or share_percent is None:
        return True
    return share_percent < FOLD_THRESHOLD_PERCENT


def is_series_folded(shares: Sequence[float | None]) -> bool:
    """Return ``PartySeries.folded`` by the single contract rule."""
    return not any(share is not None and share >= FOLD_THRESHOLD_PERCENT for share in shares)


def unit_basis(unit: UnitRow) -> Basis:
    """Map a unit's ``(kind, postal_mode)`` to its OpenAPI ``Basis``."""
    if unit.kind == "postal":
        return "postal"
    if unit.kind == "ballot_box":
        if unit.postal_mode == "included":
            return "all"
        if unit.postal_mode == "separate":
            return "ballot_box"
        return "unknown"
    if unit.postal_mode == "included":
        return "all"
    if unit.postal_mode == "excluded":
        return "without_postal"
    return "unknown"


@dataclass(frozen=True)
class ElectionAnomalies:
    """Comparability flags derived from reading notes for one election."""

    counted_with_other_refs: frozenset[str]
    counted_with_other_all_ballot_boxes: bool
    counted_with_other_global: bool
    has_joint_postal: bool

    def unit_counted_with_other(self, source_ref: str) -> bool:
        """Return whether a unit with ``source_ref`` was counted with another ballot box."""
        return (
            self.counted_with_other_global
            or self.counted_with_other_all_ballot_boxes
            or source_ref in self.counted_with_other_refs
        )

    def place_counted_with_other(self, units: Sequence[UnitRow]) -> bool:
        """Return whether any unit in a place was counted with another ballot box."""
        return (
            self.counted_with_other_global
            or self.counted_with_other_all_ballot_boxes
            or any(u.source_ref in self.counted_with_other_refs for u in units)
        )


def _find_partner_ballot_box(
    message: str,
    ballot_boxes: Sequence[UnitRow],
    source_unit: UnitRow,
) -> UnitRow | None:
    text = message.strip()
    match = _FEDERAL_MERGED_PARTNER_RE.fullmatch(text) or _WAHLEN_SH_MERGED_PARTNER_RE.fullmatch(
        text
    )
    if match is None:
        return None
    partner_tok, partner_area = match.group(1), match.group(2)
    if partner_tok.lower() == "elsewhere":
        return None
    if partner_area is not None and _area_key_ags(partner_area) != _area_key_ags(
        source_unit.area_key
    ):
        return None
    token_canon = canonical_unit_number(partner_tok)
    if token_canon == canonical_unit_number(source_unit.number):
        return None
    candidates = [
        u
        for u in ballot_boxes
        if u.source_ref != source_unit.source_ref and canonical_unit_number(u.number) == token_canon
    ]
    if len(candidates) == 1:
        return candidates[0]
    return None


def inspect_anomalies(notes: Sequence[NoteRow], units: Sequence[UnitRow]) -> ElectionAnomalies:
    """Validate note codes and classify ``merged_ballot_box`` and ``joint_postal_district``.

    Raises:
        UnknownNoteCodeError: If any note carries a code not in ``KNOWN_NOTE_CODES``.
    """
    ballot_boxes = [u for u in units if u.kind == "ballot_box"]
    bb_by_ref = {u.source_ref: u for u in ballot_boxes}
    counted_refs: set[str] = set()
    counted_all_bb = False
    counted_global = False
    has_joint_postal = False

    for note in notes:
        code = note.code.strip()
        if code not in KNOWN_NOTE_CODES:
            raise UnknownNoteCodeError(code, source_ref=note.source_ref)
        if code == NOTE_CODE_MERGED_BALLOT_BOX:
            src_unit = bb_by_ref.get(note.source_ref) if note.source_ref is not None else None
            if src_unit is not None:
                partner = _find_partner_ballot_box(note.message, ballot_boxes, src_unit)
                if partner is not None:
                    counted_refs.add(src_unit.source_ref)
                    counted_refs.add(partner.source_ref)
                else:
                    counted_all_bb = True
            else:
                counted_all_bb = True
                counted_global = True
        elif code == NOTE_CODE_JOINT_POSTAL_DISTRICT:
            has_joint_postal = True

    return ElectionAnomalies(
        counted_with_other_refs=frozenset(counted_refs),
        counted_with_other_all_ballot_boxes=counted_all_bb,
        counted_with_other_global=counted_global,
        has_joint_postal=has_joint_postal,
    )


def gap_between(
    gaps: Sequence[GapDef],
    kind: ElectionKind,
    prev_date: date,
    curr_date: date,
    *,
    place_level: bool = False,
) -> GapDef | None:
    """Return the first declared gap of ``kind`` strictly between ``prev_date`` and ``curr_date``."""
    for gap in gaps:
        if gap.kind != kind:
            continue
        if not place_level and gap.missing not in ("everything", "votes"):
            continue
        if prev_date < gap.from_date < curr_date or prev_date < gap.to_date < curr_date:
            return gap
    return None


def comparison_refusal_reason(
    *,
    prev_kind: str,
    curr_kind: str,
    prev_basis: Basis,
    curr_basis: Basis,
    place_break: BilingualText | None = None,
    prev_counted_with_other: bool = False,
    curr_counted_with_other: bool = False,
    prev_joint_postal: bool = False,
    curr_joint_postal: bool = False,
    gaps: Sequence[GapDef] = (),
    prev_date: date | None = None,
    curr_date: date | None = None,
    place_level: bool = False,
) -> BilingualText | None:
    """Return a bilingual refusal reason if two figures may not be compared, else ``None``."""
    if prev_kind != curr_kind:
        return REASON_DIFFERENT_KIND
    if curr_basis == "unknown" or prev_basis == "unknown":
        return REASON_UNKNOWN_BASIS
    if curr_joint_postal or prev_joint_postal:
        return REASON_JOINT_POSTAL
    if curr_counted_with_other or prev_counted_with_other:
        return REASON_COUNTED_WITH_OTHER
    if prev_basis != curr_basis:
        return REASON_DIFFERENT_BASIS
    if place_break is not None:
        return place_break
    if prev_date is not None and curr_date is not None and gaps:
        gap = gap_between(
            gaps,
            curr_kind,  # ty: ignore[invalid-argument-type]
            prev_date,
            curr_date,
            place_level=place_level,
        )
        if gap is not None:
            return gap.note
    return None
