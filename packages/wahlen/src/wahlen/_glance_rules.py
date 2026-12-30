"""Single-home derivation rules for glance-view answer fields in ``wahlen``.

Each rule lives in one named function here (re-exported by ``wahlen.findings``
where appropriate) and knows no municipality, state, year, or party:
- ``round_whole_percent`` / ``turnout_of_100``: whole-number turnout out of 100
- ``previous_share_percent``: previous election share beside comparison change
- ``summarize_basis``: shared counting basis across elections/places or ``mixed``
- ``resolve_change_reason``: bilingual reason when contest changes are absent
- ``party_stood_in_latest``: whether a party series stands in the latest election
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from typing import Any, Literal

from election_files import ContestKind
from wahlen._comparison_rules import LineBreakCode as LineBreakCode
from wahlen.math_rules import round_percent
from wahlen.model import Basis, BilingualText

PARTY_SERIES_CONTESTS: frozenset[ContestKind] = frozenset({"first_vote", "second_vote", "single"})

SeriesBasis = Literal["all", "ballot_box", "postal", "without_postal", "unknown", "mixed"]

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
REASON_PARTY_DID_NOT_STAND_BETWEEN = BilingualText(
    de="Trat in mindestens einer Wahl dazwischen nicht an.",
    en="Did not stand in at least one intervening election.",
)
REASON_NO_VOTES_OR_ABSENT_BETWEEN = BilingualText(
    de="In mindestens einer Wahl dazwischen keine Stimmen hier oder nicht angetreten.",
    en="No votes here in an intervening election, or did not stand.",
)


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


def standing_parties_in_latest(
    slices: Sequence[Any],
    latest_by_contest: Mapping[ContestKind, str],
) -> dict[ContestKind, frozenset[str]]:
    """Return party keys with a counted result or declared ballot entry at each contest's latest."""
    by_slug = {sl.slug: sl for sl in slices}
    out: dict[ContestKind, frozenset[str]] = {}
    for c_kind, slug in latest_by_contest.items():
        sl = by_slug.get(slug)
        if sl is None:
            continue
        opt_map = sl.options_by_contest.get(c_kind, {})
        counted = {
            pk
            for pk, entry in opt_map.items()
            if entry.votes is not None or entry.share_percent is not None
        }
        declared = sl.declared_party_keys_by_contest.get(c_kind, frozenset())
        out[c_kind] = frozenset(counted | declared)
    return out


def party_stood_in_latest(
    points: Sequence[Mapping[str, Any]],
    latest_election: str | None,
    *,
    party_key: str | None = None,
    standing_in_latest: frozenset[str] | None = None,
) -> bool:
    """Return whether a party stood at ``latest_election``."""
    if latest_election is None:
        return False
    if party_key is not None and standing_in_latest is not None and party_key in standing_in_latest:
        return True
    if not points:
        return False
    return any(
        pt.get("election") == latest_election
        and (pt.get("votes") is not None or pt.get("share_percent") is not None)
        for pt in points
    )


__all__ = [
    "PARTY_SERIES_CONTESTS",
    "REASON_MUNICIPALITY_DIFFERENT_BASIS",
    "REASON_NO_COMPARABLE_OPTIONS",
    "REASON_NO_VOTES_OR_ABSENT_BETWEEN",
    "REASON_OPTION_NOT_IN_MUNICIPALITY",
    "REASON_OPTION_NOT_IN_PLACE",
    "REASON_PARTY_DID_NOT_STAND_BETWEEN",
    "REASON_PLACES_DIFFERENT_BASIS",
    "REASON_PLACES_SINGLE_PLACE",
    "REASON_PLACES_UNKNOWN_BASIS",
    "REASON_PLACE_CONTEST_ABSENT",
    "REASON_PLACE_MISSING_FIGURE",
    "LineBreakCode",
    "SeriesBasis",
    "latest_election_by_contest",
    "party_stood_in_latest",
    "previous_share_percent",
    "resolve_change_reason",
    "round_whole_percent",
    "standing_parties_in_latest",
    "summarize_basis",
    "turnout_of_100",
]
