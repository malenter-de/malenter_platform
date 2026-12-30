"""Single-home comparison refusal reason and line-break code classification."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Literal

from election_files import ContestKind, ElectionKind
from wahlen._anomaly_texts import (
    REASON_INCLUDED_WITH_POSTAL,
    REASON_MIXED_POSTAL_WITHOUT_POSTAL,
    REASON_POSTAL_IN_BALLOT_BOX,
    previous_election_refusal_reason,
)
from wahlen.model import Basis, BilingualText, GapDef

LineBreakCode = Literal[
    "different_basis",
    "figure_withheld",
    "missing_election",
    "no_votes_or_absent",
    "omitted_to_match_area",
    "party_did_not_stand",
    "place_break",
    "pooled_in_group",
]

REASON_DIFFERENT_BASIS = BilingualText(
    de="Unterschiedliche Zählgrundlage zwischen den Wahlen.",
    en="Different counting basis between elections.",
)
REASON_UNKNOWN_BASIS = BilingualText(
    de="Die Quellen beider Wahlen geben nicht an, ob Briefwahlstimmen enthalten sind.",
    en="Neither election's source states whether postal votes are included.",
)
REASON_CURR_UNKNOWN_BASIS = BilingualText(
    de="Die Quelle dieser Wahl gibt nicht an, ob Briefwahlstimmen enthalten sind.",
    en="This election's source does not state whether postal votes are included.",
)
REASON_PREV_UNKNOWN_BASIS = BilingualText(
    de="Die Quelle der vorherigen Wahl gibt nicht an, ob Briefwahlstimmen enthalten sind.",
    en="The previous election's source does not state whether postal votes are included.",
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

_BASIS_ANOMALY_REFUSALS = frozenset(
    {
        REASON_INCLUDED_WITH_POSTAL,
        REASON_MIXED_POSTAL_WITHOUT_POSTAL,
        REASON_POSTAL_IN_BALLOT_BOX,
    }
)


def _extra_refusal_code(reason: BilingualText) -> LineBreakCode:
    if reason in _BASIS_ANOMALY_REFUSALS:
        return "different_basis"
    return "figure_withheld"


def gap_between(
    gaps: Sequence[GapDef],
    kind: ElectionKind,
    prev_date: date,
    curr_date: date,
    *,
    place_level: bool = False,
    contest: ContestKind | None = None,
) -> GapDef | None:
    """Return the first declared gap of ``kind`` strictly between ``prev_date`` and ``curr_date``."""
    place_match: GapDef | None = None
    for gap in gaps:
        if gap.kind != kind:
            continue
        if gap.contest is not None and gap.contest != contest:
            continue
        if not (prev_date < gap.from_date < curr_date or prev_date < gap.to_date < curr_date):
            continue
        if gap.missing in ("everything", "votes"):
            return gap
        if place_level and place_match is None:
            place_match = gap
    return place_match


def gap_covering(
    gaps: Sequence[GapDef],
    kind: ElectionKind,
    on_date: date,
    *,
    place_level: bool = False,
    contest: ContestKind | None = None,
) -> GapDef | None:
    """Return the first declared gap of ``kind`` covering ``on_date``."""
    place_match: GapDef | None = None
    for gap in gaps:
        if gap.kind != kind:
            continue
        if gap.contest is not None and gap.contest != contest:
            continue
        if not (gap.from_date <= on_date <= gap.to_date):
            continue
        if gap.missing in ("everything", "votes"):
            return gap
        if place_level and place_match is None:
            place_match = gap
    return place_match


def comparison_refusal_with_code(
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
    contest: ContestKind | None = None,
) -> tuple[BilingualText, LineBreakCode] | None:
    """Return ``(reason, break_code)`` when two figures may not be compared, else ``None``."""
    if prev_kind != curr_kind:
        return REASON_DIFFERENT_KIND, "different_basis"
    if curr_extra_refusal is not None:
        return curr_extra_refusal, _extra_refusal_code(curr_extra_refusal)
    if prev_extra_refusal is not None:
        return (
            previous_election_refusal_reason(prev_extra_refusal),
            _extra_refusal_code(prev_extra_refusal),
        )
    gap = (
        gap_between(
            gaps,
            curr_kind,  # ty: ignore[invalid-argument-type]
            prev_date,
            curr_date,
            place_level=place_level,
            contest=contest,
        )
        if prev_date is not None and curr_date is not None and gaps
        else None
    )
    # An election missing between the two is named first: "the previous
    # election" would otherwise mean the wrong one.
    if gap is not None and "unknown" in (curr_basis, prev_basis):
        return gap.note, "missing_election"
    if curr_basis == "unknown" and prev_basis == "unknown":
        return REASON_UNKNOWN_BASIS, "different_basis"
    if curr_basis == "unknown":
        return REASON_CURR_UNKNOWN_BASIS, "different_basis"
    if prev_basis == "unknown":
        return REASON_PREV_UNKNOWN_BASIS, "different_basis"
    if curr_joint_postal or prev_joint_postal:
        return REASON_JOINT_POSTAL, "different_basis"
    if curr_counted_with_other or prev_counted_with_other:
        return REASON_COUNTED_WITH_OTHER, "place_break"
    if prev_basis != curr_basis:
        return REASON_DIFFERENT_BASIS, "different_basis"
    if place_break is not None:
        return place_break, "place_break"
    if gap is not None:
        return gap.note, "missing_election"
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
    contest: ContestKind | None = None,
) -> BilingualText | None:
    """Return a bilingual refusal reason if two figures may not be compared, else ``None``."""
    res = comparison_refusal_with_code(
        prev_kind=prev_kind,
        curr_kind=curr_kind,
        prev_basis=prev_basis,
        curr_basis=curr_basis,
        place_break=place_break,
        prev_counted_with_other=prev_counted_with_other,
        curr_counted_with_other=curr_counted_with_other,
        prev_joint_postal=prev_joint_postal,
        curr_joint_postal=curr_joint_postal,
        prev_extra_refusal=prev_extra_refusal,
        curr_extra_refusal=curr_extra_refusal,
        gaps=gaps,
        prev_date=prev_date,
        curr_date=curr_date,
        place_level=place_level,
        contest=contest,
    )
    return None if res is None else res[0]
