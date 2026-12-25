"""Rounding, folding, basis, anomaly-note and comparison rules for ``wahlen``.

Every rule about what may be compared with what lives here and nowhere else:
- percentages and percentage-point differences are rounded once, half up
  (``ROUND_HALF_UP``), to one decimal place;
- ``folded`` follows one uniform rule for all elections;
- comparisons are refused across different ``basis`` values, across ``unknown``
  bases, across place breaks, across election kinds, or whenever a source note
  reports a ballot box counted with another or postal votes under a joint
  district's key.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from wahlen.model import Basis, BilingualText, NoteRow, UnitRow

_ONE_DECIMAL = Decimal("0.1")
_HUNDRED = Decimal(100)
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

_COUNTED_WITH_OTHER_CODES = frozenset(
    {
        "ballot_box_counted_with_other",
        "ballot_box_counted_with_another",
        "counted_with_other",
        "counted_with_another",
        "merged_ballot_box",
        "combined_ballot_box",
        "ballot_box_merged",
    }
)
_JOINT_POSTAL_CODES = frozenset(
    {
        "joint_postal_district",
        "postal_joint_district",
        "postal_under_joint_key",
        "shared_postal_district",
        "gemeinsamer_briefwahlbezirk",
    }
)


def _normalize_zero(value: float) -> float:
    return 0.0 if value == 0.0 else value


def round_percent(numerator: int | None, denominator: int | None) -> float | None:
    """Compute ``numerator / denominator * 100`` rounded once, half up, to 1 decimal."""
    if numerator is None or denominator is None or denominator <= 0:
        return None
    raw = (Decimal(numerator) * _HUNDRED) / Decimal(denominator)
    return _normalize_zero(float(raw.quantize(_ONE_DECIMAL, rounding=ROUND_HALF_UP)))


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
    """Compute percentage-point difference rounded once, half up, to 1 decimal."""
    if curr_valid <= 0 or prev_valid <= 0:
        return None
    curr_share = (Decimal(curr_votes) * _HUNDRED) / Decimal(curr_valid)
    prev_share = (Decimal(prev_votes) * _HUNDRED) / Decimal(prev_valid)
    diff = curr_share - prev_share
    return _normalize_zero(float(diff.quantize(_ONE_DECIMAL, rounding=ROUND_HALF_UP)))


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
    # unit.kind == "total"
    if unit.postal_mode == "included":
        return "all"
    if unit.postal_mode == "excluded":
        return "without_postal"
    return "unknown"


@dataclass(frozen=True)
class ElectionAnomalies:
    """Comparability flags derived from reading notes for one election."""

    counted_with_other_refs: frozenset[str]
    counted_with_other_global: bool
    has_joint_postal: bool

    def unit_counted_with_other(self, source_ref: str) -> bool:
        """Return whether a unit with ``source_ref`` was counted with another ballot box."""
        return self.counted_with_other_global or source_ref in self.counted_with_other_refs

    def place_counted_with_other(self, units: Sequence[UnitRow]) -> bool:
        """Return whether any unit in a place was counted with another ballot box."""
        return self.counted_with_other_global or any(
            u.source_ref in self.counted_with_other_refs for u in units
        )


def _is_counted_with_other_note(note: NoteRow) -> bool:
    code = note.code.strip().lower()
    if code in _COUNTED_WITH_OTHER_CODES or "counted_with" in code:
        return True
    msg = note.message.lower()
    return (
        ("counted with" in msg and ("ballot" in msg or "district" in msg or "box" in msg))
        or "in einem anderen wahlbezirk" in msg
        or "mit einem anderen wahlbezirk" in msg
        or "zusammengezählt" in msg
        or "zusammen ausgezählt" in msg
    )


def _is_joint_postal_note(note: NoteRow) -> bool:
    code = note.code.strip().lower()
    if code in _JOINT_POSTAL_CODES or "joint_postal" in code or "shared_postal" in code:
        return True
    msg = note.message.lower()
    return (
        ("joint" in msg and "postal" in msg)
        or ("gemeinsam" in msg and "briefwahl" in msg)
        or "postal votes stand under" in msg
    )


def inspect_anomalies(notes: Sequence[NoteRow], units: Sequence[UnitRow]) -> ElectionAnomalies:
    """Classify reading notes that forbid comparisons or silent completion."""
    known_refs = {u.source_ref for u in units}
    counted_refs: set[str] = set()
    counted_global = False
    has_joint_postal = False

    for note in notes:
        if _is_counted_with_other_note(note):
            if note.source_ref is not None and note.source_ref in known_refs:
                counted_refs.add(note.source_ref)
            else:
                counted_global = True
        if _is_joint_postal_note(note):
            has_joint_postal = True

    return ElectionAnomalies(
        counted_with_other_refs=frozenset(counted_refs),
        counted_with_other_global=counted_global,
        has_joint_postal=has_joint_postal,
    )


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
    return None
