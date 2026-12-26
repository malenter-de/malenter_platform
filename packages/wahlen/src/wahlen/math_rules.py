"""Rounding, folding, basis and comparison rules for ``wahlen``.

Every rule about what may be compared with what lives here (and in
``wahlen.anomalies`` for reading note classification):
- percentages and percentage-point differences are computed from exact integer
  ratios and rounded once, half up (``ROUND_HALF_UP``), to one decimal place;
- ``folded`` follows one uniform rule for all elections;
- comparisons are refused across different ``basis`` values, across ``unknown``
  bases, across place breaks, across election kinds, across declared gaps, or
  whenever a source note flags an anomaly that invalidates comparability.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from fractions import Fraction

from election_files import ElectionKind
from wahlen.anomalies import (
    KNOWN_INFO_NOTE_CODES,
    KNOWN_NOTE_CODES,
    NOTE_CODE_AREA_KEY_MISMATCH,
    NOTE_CODE_COLLECTS_OTHER_POSTAL,
    NOTE_CODE_JOINT_POSTAL_DISTRICT,
    NOTE_CODE_MERGED_BALLOT_BOX,
    NOTE_CODE_MIXED_ELECTION_KINDS,
    NOTE_CODE_POSTAL_EXCEEDS_CARDS,
    NOTE_CODE_POSTAL_IN_BALLOT_BOX,
    NOTE_CODE_UNLINKED_POSTAL,
    READER_NOTE_AREA_KEY_MISMATCH,
    READER_NOTE_COLLECTS_OTHER_POSTAL,
    READER_NOTE_MIXED_ELECTION_KINDS,
    READER_NOTE_OTHER_MUNICIPALITY_POSTAL,
    READER_NOTE_POSTAL_IN_BALLOT_BOX,
    REASON_AREA_KEY_MISMATCH,
    REASON_OTHER_MUNICIPALITY_POSTAL,
    REASON_POSTAL_IN_BALLOT_BOX,
    ElectionAnomalies,
    UnknownNoteCodeError,
    inspect_anomalies,
)
from wahlen.model import Basis, BilingualText, GapDef, UnitRow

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
    prev_extra_refusal: BilingualText | None = None,
    curr_extra_refusal: BilingualText | None = None,
    gaps: Sequence[GapDef] = (),
    prev_date: date | None = None,
    curr_date: date | None = None,
    place_level: bool = False,
) -> BilingualText | None:
    """Return a bilingual refusal reason if two figures may not be compared, else ``None``."""
    if prev_kind != curr_kind:
        return REASON_DIFFERENT_KIND
    if curr_extra_refusal is not None:
        return curr_extra_refusal
    if prev_extra_refusal is not None:
        return prev_extra_refusal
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


__all__ = [
    "FOLD_THRESHOLD_PERCENT",
    "KNOWN_INFO_NOTE_CODES",
    "KNOWN_NOTE_CODES",
    "NOTE_CODE_AREA_KEY_MISMATCH",
    "NOTE_CODE_COLLECTS_OTHER_POSTAL",
    "NOTE_CODE_JOINT_POSTAL_DISTRICT",
    "NOTE_CODE_MERGED_BALLOT_BOX",
    "NOTE_CODE_MIXED_ELECTION_KINDS",
    "NOTE_CODE_POSTAL_EXCEEDS_CARDS",
    "NOTE_CODE_POSTAL_IN_BALLOT_BOX",
    "NOTE_CODE_UNLINKED_POSTAL",
    "READER_NOTE_AREA_KEY_MISMATCH",
    "READER_NOTE_COLLECTS_OTHER_POSTAL",
    "READER_NOTE_MIXED_ELECTION_KINDS",
    "READER_NOTE_OTHER_MUNICIPALITY_POSTAL",
    "READER_NOTE_POSTAL_IN_BALLOT_BOX",
    "REASON_AREA_KEY_MISMATCH",
    "REASON_COUNTED_WITH_OTHER",
    "REASON_DIFFERENT_BASIS",
    "REASON_DIFFERENT_KIND",
    "REASON_FIRST_ELECTION",
    "REASON_JOINT_POSTAL",
    "REASON_MISSING_CONTEST",
    "REASON_MISSING_ELECTION_BETWEEN",
    "REASON_MISSING_VOTES",
    "REASON_NOT_ON_BALLOT",
    "REASON_NO_PARTY_IDENTITY",
    "REASON_OTHER_MUNICIPALITY_POSTAL",
    "REASON_PLACE_MISSING_PREV",
    "REASON_POSTAL_IN_BALLOT_BOX",
    "REASON_UNIT_NOT_COMPARED",
    "REASON_UNKNOWN_BASIS",
    "ElectionAnomalies",
    "UnknownNoteCodeError",
    "comparison_refusal_reason",
    "gap_between",
    "inspect_anomalies",
    "is_option_folded",
    "is_series_folded",
    "reason_zero_or_not_on_ballot",
    "round_decimal_str",
    "round_diff_percent",
    "round_percent",
    "unit_basis",
]
