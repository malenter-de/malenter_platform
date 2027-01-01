"""Single-home derivation rules for glance-view answer fields in ``wahlen``.

Each rule lives in one named function here (re-exported by ``wahlen.findings``
where appropriate) and knows no municipality, state, year, or party:
- ``round_whole_percent`` / ``turnout_of_100``: whole-number turnout out of 100
- ``previous_share_percent``: previous election share beside comparison change
- ``summarize_basis``: shared counting basis across elections/places or ``mixed``
- ``resolve_change_reason``: bilingual reason when contest changes are absent
- ``latest_election_by_contest`` / ``latest_contest_availability_from_slices`` /
  ``reference_latest_contest_availability`` / ``classify_latest_presence``:
  three-state presence in the latest election of a kind (``stood``,
  ``ended_or_absent``, ``unknown``)
- ``build_code_texts``: answer-level bilingual texts for ``LineBreakCode`` and
  ``LatestPresence``
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from typing import Any, Literal

from election_files import ContestKind
from wahlen._anomaly_texts import has_matching_pooled_group
from wahlen._comparison_rules import LineBreakCode as LineBreakCode
from wahlen._references_notes import REASON_REFERENCE_UNKNOWN_BASIS
from wahlen.math_rules import REASON_NO_PARTY_IDENTITY, round_percent
from wahlen.model import Basis, BilingualText

PARTY_SERIES_CONTESTS: frozenset[ContestKind] = frozenset({"first_vote", "second_vote", "single"})

SeriesBasis = Literal["all", "ballot_box", "postal", "without_postal", "unknown", "mixed"]
LatestPresence = Literal["stood", "ended_or_absent", "unknown"]

_WHOLE = Decimal("1")

REASON_NO_COMPARABLE_OPTIONS = BilingualText(
    de="Kein Wahlvorschlag lässt sich mit der vorherigen Wahl vergleichen.",
    en="No option can be compared with the previous election.",
)
REASON_PLACES_DIFFERENT_BASIS = BilingualText(
    de=(
        "Die Orte dieser Wahl wurden auf unterschiedlichen Zählgrundlagen gezählt "
        "und können nicht nebeneinander verglichen werden."
    ),
    en=(
        "The places of this election were counted on different counting bases "
        "and cannot be compared side by side."
    ),
)
REASON_PLACES_UNKNOWN_BASIS = BilingualText(
    de=(
        "Die Quelle gibt nicht an, ob Briefwahlstimmen enthalten sind; "
        "die Orte können nicht nebeneinander verglichen werden."
    ),
    en=(
        "The source does not state whether postal votes are included; "
        "the places cannot be compared side by side."
    ),
)
REASON_PLACES_SINGLE_PLACE = BilingualText(
    de="Nur ein Ort hat vergleichbare Zahlen; ein Vergleich mit einem anderen Ort ist nicht möglich.",
    en="Only one place has comparable figures; no other place can stand beside it.",
)
REASON_PLACE_CONTEST_ABSENT = BilingualText(
    de="Dieser Stimmtyp liegt für diesen Ort nicht vor.",
    en="This vote type is not available for this place.",
)
REASON_OPTION_NOT_IN_PLACE = BilingualText(
    de="Für diesen Wahlvorschlag liegt in diesem Ort kein Ergebnis vor.",
    en="No result is reported for this option in this place.",
)
REASON_PLACE_MISSING_FIGURE = BilingualText(
    de="In diesem Ort fehlt eine Angabe zur Berechnung des Anteils.",
    en="A figure needed to calculate the share is missing in this place.",
)
REASON_MUNICIPALITY_DIFFERENT_BASIS = BilingualText(
    de="Für die Gemeinde liegt kein Ergebnis auf derselben Zählgrundlage wie für die Orte vor.",
    en="No municipality result is available on the same counting basis as the places.",
)
REASON_OPTION_NOT_IN_MUNICIPALITY = BilingualText(
    de="Für diesen Wahlvorschlag liegt im Gemeindeergebnis dieser Zählgrundlage kein Wert vor.",
    en="No figure is reported for this option in the municipality result on this basis.",
)
REASON_NO_REFERENCE_AREA = BilingualText(
    de="Für diese Wahl liegt kein übergeordnetes Vergleichsgebiet vor.",
    en="No larger-area comparison is published for this election.",
)
REASON_REFERENCE_DIFFERENT_BASIS = BilingualText(
    de="Für das Vergleichsgebiet liegt kein Ergebnis auf derselben Zählgrundlage wie für die Orte vor.",
    en="No larger-area comparison result is available on the same counting basis as the places.",
)
REASON_OPTION_NOT_IN_REFERENCE = BilingualText(
    de="Für diesen Wahlvorschlag liegt im Vergleichsgebiet dieser Zählgrundlage kein Wert vor.",
    en="No figure is reported for this option in the comparison area on this basis.",
)

CODE_TEXTS_LINE_BREAKS: Mapping[LineBreakCode, BilingualText] = {
    "different_basis": BilingualText(
        de="Unterschiedliche oder unklare Zählgrundlage zwischen den Wahlen.",
        en="Different or unstated counting basis between elections.",
    ),
    "figure_withheld": BilingualText(
        de="Mindestens eine Kennzahl wurde wegen einer Auffälligkeit in der Quelle nicht berechnet.",
        en="At least one figure was withheld because of an anomaly in the source.",
    ),
    "missing_election": BilingualText(
        de="Mindestens eine Wahl dazwischen fehlt oder liegt für dieses Gebiet nicht mit derselben Zählgrundlage vor.",
        en="At least one intervening election is missing or not available for this area on the same counting basis.",
    ),
    "no_votes_or_absent": BilingualText(
        de="In mindestens einer Wahl dazwischen keine Stimmen in diesem Gebiet oder nicht angetreten.",
        en="No votes in this area in at least one intervening election, or did not stand.",
    ),
    "omitted_to_match_area": BilingualText(
        de="Kein Eintrag im Gemeinde- oder Ortsergebnis für die Wahl dazwischen.",
        en="No entry in the municipality or place result for the election in between.",
    ),
    "party_did_not_stand": BilingualText(
        de="Trat in mindestens einer Wahl dazwischen nicht an.",
        en="Did not stand in at least one intervening election.",
    ),
    "place_break": BilingualText(
        de="Ortszuschnitt geändert oder Wahlbezirk mit einem anderen zusammen ausgezählt.",
        en="Place boundaries changed or polling district counted together with another.",
    ),
    "pooled_in_group": BilingualText(
        de="Eine Wahl dazwischen weist weitere Wahlvorschläge nur als Summe aus.",
        en="An intervening election prints other options only as a combined total.",
    ),
}

CODE_TEXTS_LATEST_PRESENCE: Mapping[LatestPresence, BilingualText] = {
    "stood": BilingualText(
        de="In der jüngsten ausgezählten Wahl dieser Art mit Stimmen in diesem Gebiet vertreten.",
        en="Recorded with votes in this area in the latest counted election of this kind.",
    ),
    "ended_or_absent": BilingualText(
        de="In der jüngsten ausgezählten Wahl dieser Art keine Stimmen in diesem Gebiet oder nicht angetreten.",
        en="No votes in this area in the latest counted election of this kind, or did not stand.",
    ),
    "unknown": BilingualText(
        de="Für die jüngste ausgezählte Wahl dieser Art liegt für diese Partei in diesem Gebiet kein einzelnes Ergebnis vor.",
        en="No separate result is available for this party in this area in the latest counted election of this kind.",
    ),
}


@dataclass(frozen=True)
class LatestContestAvailability:
    """Whether an area has a result for a contest at the kind's latest election, and with votes."""

    has_result: bool
    parties_with_votes: frozenset[str] = frozenset()
    declared_party_keys: frozenset[str] = frozenset()
    group_labels_by_basis: tuple[tuple[str, ...], ...] = ()


def build_code_texts() -> dict[str, dict[str, dict[str, str]]]:
    """Return the answer-level bilingual text maps for ``LineBreakCode`` and ``LatestPresence``."""
    return {
        "line_breaks": {code: txt.to_dict() for code, txt in CODE_TEXTS_LINE_BREAKS.items()},
        "latest_presence": {
            state: txt.to_dict() for state, txt in CODE_TEXTS_LATEST_PRESENCE.items()
        },
    }


def round_whole_percent(numerator: int | None, denominator: int | None) -> int | None:
    """Compute ``numerator / denominator * 100`` rounded once, half up, to an integer."""
    if numerator is None or denominator is None or denominator <= 0:
        return None
    val = Fraction(numerator * 100, denominator)
    whole, rem = divmod(val.numerator, val.denominator)
    return whole + 1 if 2 * rem >= val.denominator else whole


def turnout_of_100(turnout: Mapping[str, Any]) -> int | None:
    """Return whole-number turnout out of 100 (half up), or ``None`` without full postal basis."""
    if turnout.get("basis") != "all" or turnout.get("turnout_percent") is None:
        return None
    voters, entitled = turnout.get("voters"), turnout.get("entitled")
    if isinstance(voters, int) and isinstance(entitled, int) and entitled > 0:
        return round_whole_percent(voters, entitled)
    return int(Decimal(str(turnout["turnout_percent"])).quantize(_WHOLE, rounding=ROUND_HALF_UP))


def exact_option_share(votes: int | None, valid: int | None, share_percent: float) -> Fraction:
    """Return exact rational share ``votes / valid`` when available, else ``Fraction(str(share_percent))``."""
    if isinstance(votes, int) and isinstance(valid, int) and valid > 0:
        return Fraction(votes, valid)
    return Fraction(str(share_percent))


def canonical_contest_kind(
    raw_kind: ContestKind,
    raw_kinds_present: AbstractSet[ContestKind],
    contest_map: Mapping[ContestKind, ContestKind] | None,
) -> ContestKind:
    """Map a historical contest kind onto its continuation line when the target is absent here."""
    if not contest_map:
        return raw_kind
    mapped = contest_map.get(raw_kind)
    if mapped is not None and mapped not in raw_kinds_present:
        return mapped
    return raw_kind


def previous_share_percent(prev_votes: int | None, prev_valid: int | None) -> float | None:
    """Compute the compared previous election's share, rounded once half up to 1 decimal."""
    return round_percent(prev_votes, prev_valid)


def summarize_basis(bases: Sequence[Basis]) -> SeriesBasis:
    """Return the shared counting basis, ``"mixed"`` when bases differ, or ``"unknown"`` if empty."""
    distinct = set(bases)
    if not distinct:
        return "unknown"
    if len(distinct) == 1:
        return next(iter(distinct))
    return "mixed"


def resolve_change_reason(
    options: Sequence[Mapping[str, Any]],
    *,
    contest_refusal: BilingualText | None = None,
) -> dict[str, str]:
    """Return the bilingual reason why no option could be compared for a contest."""
    if contest_refusal is not None:
        return contest_refusal.to_dict()
    unique: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for opt in options:
        if opt.get("kind") == "group":
            continue
        reason = opt.get("comparison", {}).get("reason")
        if isinstance(reason, Mapping) and "de" in reason and "en" in reason:
            pair = (str(reason["de"]), str(reason["en"]))
            if pair not in seen:
                seen.add(pair)
                unique.append({"de": pair[0], "en": pair[1]})
    if len(unique) == 1:
        return unique[0]
    return REASON_NO_COMPARABLE_OPTIONS.to_dict()


def has_positive_votes(votes: int | None, share_percent: float | None) -> bool:
    """Return whether a result entry shows positive votes (or positive share when votes are unstated)."""
    if isinstance(votes, int):
        return votes > 0
    return share_percent is not None and share_percent > 0


def latest_election_by_contest(slices: Sequence[Any]) -> dict[ContestKind, str]:
    """Return the latest counted election slug per party-series contest across ``slices``."""
    ordered = sorted(slices, key=lambda s: (s.election_date, s.slug))
    latest: dict[ContestKind, str] = {}
    for sl in ordered:
        for c_kind, opt_map in sl.options_by_contest.items():
            if c_kind not in PARTY_SERIES_CONTESTS:
                continue
            if opt_map or sl.all_options_by_contest.get(c_kind):
                latest[c_kind] = sl.slug
    return latest


def latest_contest_availability_from_slices(
    slices: Sequence[Any],
    latest_by_contest: Mapping[ContestKind, str],
) -> dict[ContestKind, LatestContestAvailability]:
    """Derive latest-election availability and positive-vote parties from own-area slices."""
    by_slug = {sl.slug: sl for sl in slices}
    out: dict[ContestKind, LatestContestAvailability] = {}
    for c_kind, slug in latest_by_contest.items():
        sl = by_slug.get(slug)
        if sl is None:
            out[c_kind] = LatestContestAvailability(has_result=False)
            continue
        opt_map = sl.options_by_contest.get(c_kind)
        has_any = bool(opt_map or sl.all_options_by_contest.get(c_kind))
        if not has_any:
            out[c_kind] = LatestContestAvailability(has_result=False)
            continue
        with_votes = frozenset(
            pk
            for pk, entry in (opt_map or {}).items()
            if has_positive_votes(entry.votes, entry.share_percent)
        )
        out[c_kind] = LatestContestAvailability(
            has_result=True,
            parties_with_votes=with_votes,
            declared_party_keys=sl.declared_party_keys_by_contest.get(c_kind, frozenset()),
            group_labels_by_basis=(sl.group_options_by_contest.get(c_kind, ()),),
        )
    return out


def reference_latest_contest_availability(
    ref_by_slug: Mapping[str, Any],
    latest_by_contest: Mapping[ContestKind, str],
    *,
    contest_map: Mapping[ContestKind, ContestKind] | None = None,
    contest_map_by_slug: Mapping[str, Mapping[ContestKind, ContestKind]] | None = None,
) -> dict[ContestKind, LatestContestAvailability]:
    """Single home deriving latest-election availability and positive-vote parties for a reference area."""
    out: dict[ContestKind, LatestContestAvailability] = {}
    for c_kind, slug in latest_by_contest.items():
        ref = ref_by_slug.get(slug)
        if ref is None:
            out[c_kind] = LatestContestAvailability(has_result=False)
            continue
        all_rcs = (*ref.result_contests, *ref.ballot_box_contests, *ref.postal_contests)
        raw_kinds = {rc.kind for rc in all_rcs}
        eff_map = contest_map_by_slug.get(slug, contest_map) if contest_map_by_slug else contest_map
        matching = [
            rc for rc in all_rcs if canonical_contest_kind(rc.kind, raw_kinds, eff_map) == c_kind
        ]
        if not matching:
            out[c_kind] = LatestContestAvailability(has_result=False)
            continue
        with_votes = frozenset(
            pk
            for rc in matching
            for pk, ropt in rc.by_lookup_party.items()
            if has_positive_votes(ropt.votes, ropt.share_percent)
        )
        declared = frozenset().union(*(rc.declared_party_keys for rc in matching))
        groups = tuple(rc.group_labels for rc in matching)
        out[c_kind] = LatestContestAvailability(
            has_result=True,
            parties_with_votes=with_votes,
            declared_party_keys=declared,
            group_labels_by_basis=groups,
        )
    return out


def classify_latest_presence(
    party_key: str,
    availability: LatestContestAvailability | None,
    *,
    party_kind: str | None = None,
    option_kind: str | None = "list",
) -> LatestPresence:
    """Classify a party's presence in an area's result of the kind's latest election."""
    if availability is None or not availability.has_result:
        return "unknown"
    if party_key in availability.parties_with_votes:
        return "stood"
    if party_key in availability.declared_party_keys:
        return "ended_or_absent"
    if availability.group_labels_by_basis and all(
        has_matching_pooled_group(labels, party_kind=party_kind, option_kind=option_kind)
        for labels in availability.group_labels_by_basis
    ):
        return "unknown"
    return "ended_or_absent"


def ranking_references_reason(
    opt: Mapping[str, Any],
    c_kind: str,
    ranking_basis: Basis | None,
    references: Sequence[Mapping[str, Any]],
    references_reason: Mapping[str, str] | None,
    comparison_reason: Mapping[str, str] | None,
    ranking_refs_out: Sequence[Mapping[str, Any]],
) -> dict[str, str] | None:
    """Say why no comparison area stands beside a party's ranking of places."""
    if ranking_refs_out:
        return None
    if ranking_basis is None:
        return (
            dict(comparison_reason)
            if comparison_reason is not None
            else REASON_REFERENCE_DIFFERENT_BASIS.to_dict()
        )
    if not references:
        return (
            {"de": str(references_reason["de"]), "en": str(references_reason["en"])}
            if isinstance(references_reason, Mapping)
            and "de" in references_reason
            and "en" in references_reason
            else REASON_NO_REFERENCE_AREA.to_dict()
        )
    if opt.get("party_key") is None:
        return REASON_NO_PARTY_IDENTITY.to_dict()
    if ranking_basis not in ("all", "ballot_box"):
        return REASON_REFERENCE_DIFFERENT_BASIS.to_dict()
    rfield = "result" if ranking_basis == "all" else "ballot_box_result"
    ref_bases = {
        c["turnout"]["basis"]
        for ref in references
        for c in ref.get(rfield, ())
        if c["kind"] == c_kind
    }
    if ranking_basis not in ref_bases:
        return (
            REASON_REFERENCE_UNKNOWN_BASIS.to_dict()
            if "unknown" in ref_bases
            else REASON_REFERENCE_DIFFERENT_BASIS.to_dict()
        )
    return REASON_OPTION_NOT_IN_REFERENCE.to_dict()


__all__ = [
    "CODE_TEXTS_LATEST_PRESENCE",
    "CODE_TEXTS_LINE_BREAKS",
    "PARTY_SERIES_CONTESTS",
    "REASON_MUNICIPALITY_DIFFERENT_BASIS",
    "REASON_NO_COMPARABLE_OPTIONS",
    "REASON_NO_REFERENCE_AREA",
    "REASON_OPTION_NOT_IN_MUNICIPALITY",
    "REASON_OPTION_NOT_IN_PLACE",
    "REASON_OPTION_NOT_IN_REFERENCE",
    "REASON_PLACES_DIFFERENT_BASIS",
    "REASON_PLACES_SINGLE_PLACE",
    "REASON_PLACES_UNKNOWN_BASIS",
    "REASON_PLACE_CONTEST_ABSENT",
    "REASON_PLACE_MISSING_FIGURE",
    "REASON_REFERENCE_DIFFERENT_BASIS",
    "LatestContestAvailability",
    "LatestPresence",
    "LineBreakCode",
    "SeriesBasis",
    "build_code_texts",
    "canonical_contest_kind",
    "classify_latest_presence",
    "exact_option_share",
    "has_positive_votes",
    "latest_contest_availability_from_slices",
    "latest_election_by_contest",
    "previous_share_percent",
    "ranking_references_reason",
    "reference_latest_contest_availability",
    "resolve_change_reason",
    "round_whole_percent",
    "summarize_basis",
    "turnout_of_100",
]
