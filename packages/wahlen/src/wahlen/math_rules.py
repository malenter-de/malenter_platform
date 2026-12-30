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
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from fractions import Fraction

from wahlen._comparison_rules import (
    REASON_COUNTED_WITH_OTHER as REASON_COUNTED_WITH_OTHER,
)
from wahlen._comparison_rules import (
    REASON_CURR_UNKNOWN_BASIS as REASON_CURR_UNKNOWN_BASIS,
)
from wahlen._comparison_rules import (
    REASON_DIFFERENT_BASIS as REASON_DIFFERENT_BASIS,
)
from wahlen._comparison_rules import (
    REASON_DIFFERENT_KIND as REASON_DIFFERENT_KIND,
)
from wahlen._comparison_rules import (
    REASON_JOINT_POSTAL as REASON_JOINT_POSTAL,
)
from wahlen._comparison_rules import (
    REASON_PREV_UNKNOWN_BASIS as REASON_PREV_UNKNOWN_BASIS,
)
from wahlen._comparison_rules import (
    REASON_UNKNOWN_BASIS as REASON_UNKNOWN_BASIS,
)
from wahlen._comparison_rules import (
    comparison_refusal_reason as comparison_refusal_reason,
)
from wahlen._comparison_rules import (
    comparison_refusal_with_code as comparison_refusal_with_code,
)
from wahlen._comparison_rules import (
    gap_between as gap_between,
)
from wahlen._comparison_rules import (
    gap_covering as gap_covering,
)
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
    READER_NOTE_INCLUDED_WITH_POSTAL,
    READER_NOTE_INTRA_MUNICIPALITY_POSTAL_OVERFLOW,
    READER_NOTE_MIXED_ELECTION_KINDS,
    READER_NOTE_MIXED_POSTAL_WITHOUT_POSTAL,
    READER_NOTE_OTHER_MUNICIPALITY_POSTAL,
    READER_NOTE_POSTAL_IN_BALLOT_BOX,
    READER_NOTE_UNSTATED_POSTAL_MODE,
    REASON_AREA_KEY_MISMATCH,
    REASON_INCLUDED_WITH_POSTAL,
    REASON_INTRA_MUNICIPALITY_POSTAL_OVERFLOW,
    REASON_MIXED_POSTAL_WITHOUT_POSTAL,
    REASON_OTHER_MUNICIPALITY_POSTAL,
    REASON_POSTAL_IN_BALLOT_BOX,
    ElectionAnomalies,
    UnknownNoteCodeError,
    inspect_anomalies,
)
from wahlen.model import Basis, BilingualText, UnitRow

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


def reason_zero_or_not_on_ballot_current(area_name: str | None = None) -> BilingualText:
    """Reason when a previously standing party has a zero-vote column in this election's file."""
    if area_name:
        return BilingualText(
            de=f"Bei dieser Wahl keine Stimmen in {area_name} oder nicht angetreten.",
            en=f"No votes in {area_name} in this election, or did not stand.",
        )
    return BilingualText(
        de="Keine Stimmen hier oder nicht angetreten.",
        en="No votes here, or did not stand.",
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


@dataclass(frozen=True)
class PostalBasisResolution:
    """Resolved counting basis and unit selection for any set of districts."""

    basis: Basis
    units: tuple[UnitRow, ...]
    ballot_box_units: tuple[UnitRow, ...] = ()
    suppress_percentages: bool = False
    suppress_turnout_percentages: bool = False


def resolve_postal_basis(
    units: Sequence[UnitRow],
    anomalies: ElectionAnomalies | None = None,
    *,
    municipality: bool = False,
) -> PostalBasisResolution:
    """Resolve the counting ``Basis`` and unit subset for any set of districts.

    Used uniformly for municipality totals, places, individual units and
    ``second_source`` comparisons. Any ballot-box district whose ``postal_mode``
    is unstated (``None``) resolves to ``basis="unknown"`` with no ballot-box
    result. The ``collects_other_postal_votes`` exception resolves to
    ``basis="unknown"`` with percentages suppressed.
    """
    bb_units = tuple(u for u in units if u.kind == "ballot_box")
    part_units = tuple(u for u in units if u.kind == "municipality_part")
    postal_units = tuple(u for u in units if u.kind == "postal")
    total_units = tuple(u for u in units if u.kind == "total")

    if (
        not municipality
        and anomalies is not None
        and anomalies.has_intra_municipality_postal_overflow
        and anomalies.place_collects_other_postal(units)
        and bb_units
        and not (postal_units or total_units or part_units)
    ):
        return PostalBasisResolution("all", bb_units, suppress_turnout_percentages=True)

    collects_other = anomalies is not None and (
        anomalies.has_collects_other_postal
        if municipality
        else anomalies.place_collects_other_postal(units)
    )
    if collects_other:
        src = bb_units or part_units or (total_units[:1] if total_units else postal_units)
        return PostalBasisResolution(
            basis="unknown",
            units=src,
            ballot_box_units=(),
            suppress_percentages=True,
        )

    other_muni_postal = bool(
        municipality and anomalies is not None and anomalies.has_other_municipality_postal
    )
    joint_postal = bool(municipality and anomalies is not None and anomalies.has_joint_postal)

    if bb_units:
        modes = {u.postal_mode for u in bb_units}
        if (
            municipality
            and anomalies is not None
            and anomalies.has_intra_municipality_postal_overflow
            and not postal_units
            and not joint_postal
            and not other_muni_postal
        ):
            return PostalBasisResolution(basis="all", units=bb_units)
        if not municipality:
            if postal_units or total_units or part_units:
                return PostalBasisResolution(basis="unknown", units=tuple(units))
            if modes == {"included"}:
                return PostalBasisResolution(basis="all", units=bb_units)
            if modes == {"separate"}:
                return PostalBasisResolution(
                    basis="ballot_box",
                    units=bb_units,
                    ballot_box_units=bb_units,
                )
            return PostalBasisResolution(basis="unknown", units=bb_units)

        keep_postal = bool(postal_units and not joint_postal and not other_muni_postal)
        if None in modes:
            return PostalBasisResolution(
                basis="unknown",
                units=(*bb_units, *postal_units) if keep_postal else bb_units,
                ballot_box_units=(),
                suppress_percentages=other_muni_postal,
            )
        if other_muni_postal:
            if modes == {"separate"}:
                return PostalBasisResolution(
                    basis="without_postal",
                    units=bb_units,
                    ballot_box_units=bb_units,
                    suppress_percentages=True,
                )
            return PostalBasisResolution(
                basis="unknown",
                units=bb_units,
                ballot_box_units=(),
                suppress_percentages=True,
            )
        if modes == {"included"}:
            if not postal_units and not joint_postal:
                return PostalBasisResolution(basis="all", units=bb_units)
            return PostalBasisResolution(
                basis="unknown",
                units=(*bb_units, *postal_units) if keep_postal else bb_units,
            )
        if modes == {"separate"}:
            if postal_units and not joint_postal:
                return PostalBasisResolution(
                    basis="all",
                    units=(*bb_units, *postal_units),
                    ballot_box_units=bb_units,
                )
            return PostalBasisResolution(
                basis="without_postal",
                units=bb_units,
                ballot_box_units=bb_units,
            )
        if modes == {"included", "separate"} and postal_units and not joint_postal:
            return PostalBasisResolution(
                basis="all",
                units=(*bb_units, *postal_units),
                ballot_box_units=(),
            )
        return PostalBasisResolution(basis="unknown", units=bb_units)

    if part_units:
        modes = {u.postal_mode for u in part_units}
        if not municipality:
            if postal_units or total_units:
                return PostalBasisResolution(basis="unknown", units=tuple(units))
            if modes == {"included"}:
                return PostalBasisResolution(basis="all", units=part_units)
            if modes == {"separate"}:
                return PostalBasisResolution(basis="ballot_box", units=part_units)
            if modes == {"excluded"}:
                return PostalBasisResolution(basis="without_postal", units=part_units)
            return PostalBasisResolution(basis="unknown", units=part_units)

        keep_postal = bool(postal_units and not joint_postal and not other_muni_postal)
        if None in modes:
            return PostalBasisResolution(
                basis="unknown",
                units=(*part_units, *postal_units) if keep_postal else part_units,
                suppress_percentages=other_muni_postal,
            )
        if other_muni_postal:
            if modes in ({"separate"}, {"excluded"}):
                return PostalBasisResolution(
                    basis="without_postal",
                    units=part_units,
                    suppress_percentages=True,
                )
            return PostalBasisResolution(
                basis="unknown",
                units=part_units,
                suppress_percentages=True,
            )
        if modes == {"included"}:
            if not postal_units and not joint_postal:
                return PostalBasisResolution(basis="all", units=part_units)
            return PostalBasisResolution(
                basis="unknown",
                units=(*part_units, *postal_units) if keep_postal else part_units,
            )
        if modes in ({"separate"}, {"excluded"}):
            if postal_units and not joint_postal:
                return PostalBasisResolution(basis="all", units=(*part_units, *postal_units))
            return PostalBasisResolution(basis="without_postal", units=part_units)
        if modes == {"included", "separate"} and postal_units and not joint_postal:
            return PostalBasisResolution(basis="all", units=(*part_units, *postal_units))
        return PostalBasisResolution(basis="unknown", units=part_units)

    if total_units:
        primary_total = total_units[0]
        if other_muni_postal:
            return PostalBasisResolution(
                basis="unknown",
                units=(primary_total,),
                suppress_percentages=True,
            )
        if (
            municipality
            and primary_total.postal_mode == "excluded"
            and postal_units
            and not joint_postal
        ):
            return PostalBasisResolution(
                basis="all",
                units=(primary_total, *postal_units),
                ballot_box_units=(primary_total,),
            )
        t_basis: Basis = (
            "all"
            if primary_total.postal_mode == "included"
            else "without_postal"
            if primary_total.postal_mode == "excluded"
            else "unknown"
        )
        return PostalBasisResolution(basis=t_basis, units=(primary_total,))

    if postal_units:
        if other_muni_postal:
            return PostalBasisResolution(
                basis="unknown",
                units=postal_units,
                suppress_percentages=True,
            )
        return PostalBasisResolution(basis="postal", units=postal_units)

    return PostalBasisResolution(basis="unknown", units=())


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
    "READER_NOTE_INCLUDED_WITH_POSTAL",
    "READER_NOTE_INTRA_MUNICIPALITY_POSTAL_OVERFLOW",
    "READER_NOTE_MIXED_ELECTION_KINDS",
    "READER_NOTE_MIXED_POSTAL_WITHOUT_POSTAL",
    "READER_NOTE_OTHER_MUNICIPALITY_POSTAL",
    "READER_NOTE_POSTAL_IN_BALLOT_BOX",
    "READER_NOTE_UNSTATED_POSTAL_MODE",
    "REASON_AREA_KEY_MISMATCH",
    "REASON_COUNTED_WITH_OTHER",
    "REASON_CURR_UNKNOWN_BASIS",
    "REASON_DIFFERENT_BASIS",
    "REASON_DIFFERENT_KIND",
    "REASON_FIRST_ELECTION",
    "REASON_INCLUDED_WITH_POSTAL",
    "REASON_INTRA_MUNICIPALITY_POSTAL_OVERFLOW",
    "REASON_JOINT_POSTAL",
    "REASON_MISSING_CONTEST",
    "REASON_MISSING_ELECTION_BETWEEN",
    "REASON_MISSING_VOTES",
    "REASON_MIXED_POSTAL_WITHOUT_POSTAL",
    "REASON_NOT_ON_BALLOT",
    "REASON_NO_PARTY_IDENTITY",
    "REASON_OTHER_MUNICIPALITY_POSTAL",
    "REASON_PLACE_MISSING_PREV",
    "REASON_POSTAL_IN_BALLOT_BOX",
    "REASON_PREV_UNKNOWN_BASIS",
    "REASON_UNIT_NOT_COMPARED",
    "REASON_UNKNOWN_BASIS",
    "ElectionAnomalies",
    "PostalBasisResolution",
    "UnknownNoteCodeError",
    "comparison_refusal_reason",
    "comparison_refusal_with_code",
    "gap_between",
    "gap_covering",
    "inspect_anomalies",
    "is_option_folded",
    "is_series_folded",
    "reason_zero_or_not_on_ballot",
    "reason_zero_or_not_on_ballot_current",
    "resolve_postal_basis",
    "round_decimal_str",
    "round_diff_percent",
    "round_percent",
]
