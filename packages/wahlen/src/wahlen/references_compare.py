"""Alliance resolution, official cross-check and ``OptionResult.against[]`` builders.

Knows no municipality, state, year, or party in code; all areas, alliances and
expected official totals come from data registries.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Any

from election_files import ElectionKind
from wahlen._references_notes import (
    REASON_NOT_IN_REFERENCE,
    REASON_REFERENCE_AMBIGUOUS_PARTY,
    REASON_REFERENCE_CONTEST_ABSENT,
    REASON_REFERENCE_MISSING_FIGURE,
    REASON_REFERENCE_MIXED_POSTAL,
    REASON_REFERENCE_UNKNOWN_BASIS,
    REASON_REFERENCE_UNKNOWN_BASIS_NOTE,
    ballots_voters_mismatch_reason,
    different_area_basis_reason,
    mixed_postal_contests,
    mixed_postal_reference_note,
)
from wahlen._references_series import (
    build_reference_series as build_reference_series,
)
from wahlen.aggregate import AggContest, AggOption, _build_turnout_dict
from wahlen.math_rules import (
    REASON_CURR_UNKNOWN_BASIS,
    REASON_MISSING_VOTES,
    REASON_NO_PARTY_IDENTITY,
    round_diff_percent,
    round_percent,
)
from wahlen.model import BilingualText
from wahlen.parties import PartyAlliance, PartyRegistry, effective_option_kind
from wahlen.references import (
    PreparedReference,
    ReferenceAreaDef,
    ReferenceAreaLevel,
    ReferenceBasisInput,
    ReferenceContestInput,
    ReferenceOptionInput,
    ReferenceTotalInput,
    ResolvedReferenceContest,
    ResolvedReferenceOption,
    resolve_reference_option_key,
)


def resolve_reference_contest(
    contest: ReferenceContestInput,
    basis_input: ReferenceBasisInput,
    party_registry: PartyRegistry,
    *,
    election_kind: ElectionKind | None = None,
    state_prefix: str | None = None,
    election_date: date | None = None,
    area_level: ReferenceAreaLevel | None = None,
) -> ResolvedReferenceContest:
    """Resolve one reference contest basis, summing active alliances once."""
    reg = (
        party_registry.for_election(
            election_kind,
            state_prefix=state_prefix,
            election_date=election_date,
        )
        if election_kind is not None
        else party_registry
    )
    resolved_keys: list[tuple[ReferenceOptionInput, str | None]] = [
        (opt, resolve_reference_option_key(opt, reg)[0]) for opt in basis_input.options
    ]
    active_party_counts: dict[str, int] = {}
    for opt, pkey in resolved_keys:
        if pkey is None:
            continue
        if opt.votes == 0 and basis_input.districts > 0:
            continue
        active_party_counts[pkey] = active_party_counts.get(pkey, 0) + 1
    ambiguous_pkeys = frozenset(pk for pk, cnt in active_party_counts.items() if cnt >= 2)

    standing_by_alliance: dict[str, list[tuple[ReferenceOptionInput, str]]] = {}
    for opt, pkey in resolved_keys:
        if pkey is None or pkey in ambiguous_pkeys:
            continue
        alliance = reg.alliance_for_party(pkey)
        if alliance is None or not alliance.applies_to_level(area_level):
            continue
        if opt.votes is None or opt.votes > 0:
            standing_by_alliance.setdefault(alliance.key, []).append((opt, pkey))

    active_alliances: dict[str, PartyAlliance] = {
        a_key: reg.alliances_by_key[a_key]
        for a_key, members in standing_by_alliance.items()
        if len({pk for _m, pk in members}) >= 2
    }

    resolved_opts: list[ResolvedReferenceOption] = []
    by_lookup: dict[str, ResolvedReferenceOption] = {}
    emitted_alliances: set[str] = set()
    applied_alliances_list: list[PartyAlliance] = list(active_alliances.values())
    declared_pkeys: set[str] = set()
    group_labels: list[str] = []

    for opt, pkey in resolved_keys:
        if pkey is not None and pkey not in ambiguous_pkeys:
            declared_pkeys.add(pkey)
            direct_al = reg.alliances_by_key.get(pkey)
            if direct_al is not None and direct_al.applies_to_level(area_level):
                declared_pkeys.update(direct_al.members)
        eff_kind = effective_option_kind(opt.option_kind, opt.printed_name)
        if eff_kind == "group" and (opt.votes is None or opt.votes > 0):
            group_labels.append(opt.printed_name)
        if pkey is not None and pkey not in ambiguous_pkeys:
            alliance = reg.alliance_for_party(pkey)
            if alliance is not None and alliance.key in active_alliances:
                if alliance.key in emitted_alliances:
                    continue
                emitted_alliances.add(alliance.key)
                members = standing_by_alliance[alliance.key]
                if any(m.votes is None for m, _pk in members):
                    a_votes: int | None = None
                else:
                    a_votes = sum(m.votes for m, _pk in members if m.votes is not None)
                a_share = round_percent(a_votes, basis_input.valid)
                member_keys = tuple(dict.fromkeys(pk for _m, pk in members))
                r_opt = ResolvedReferenceOption(
                    party_key=None,
                    alliance_key=alliance.key,
                    printed_short=alliance.printed_short,
                    votes=a_votes,
                    share_percent=a_share,
                    alliance_reason=alliance.reason,
                    member_party_keys=member_keys,
                    option_kind="list",
                )
                resolved_opts.append(r_opt)
                for mk in member_keys:
                    by_lookup[mk] = r_opt
                continue
            direct_alliance = reg.alliances_by_key.get(pkey)
            if (
                direct_alliance is not None
                and direct_alliance.applies_to_level(area_level)
                and direct_alliance.key not in active_alliances
            ):
                if opt.votes == 0 and basis_input.districts > 0:
                    continue
                if direct_alliance.key in emitted_alliances:
                    continue
                emitted_alliances.add(direct_alliance.key)
                if direct_alliance not in applied_alliances_list:
                    applied_alliances_list.append(direct_alliance)
                r_opt = ResolvedReferenceOption(
                    party_key=None,
                    alliance_key=direct_alliance.key,
                    printed_short=direct_alliance.printed_short,
                    votes=opt.votes,
                    share_percent=round_percent(opt.votes, basis_input.valid),
                    alliance_reason=direct_alliance.reason,
                    member_party_keys=direct_alliance.members,
                    option_kind="list",
                )
                resolved_opts.append(r_opt)
                for mk in direct_alliance.members:
                    by_lookup[mk] = r_opt
                by_lookup[direct_alliance.key] = r_opt
                continue

        if opt.votes == 0 and basis_input.districts > 0:
            continue
        short = opt.printed_short or opt.printed_name
        eff_pkey = None if pkey in ambiguous_pkeys else pkey
        r_opt = ResolvedReferenceOption(
            party_key=eff_pkey,
            alliance_key=None,
            printed_short=short,
            votes=opt.votes,
            share_percent=round_percent(opt.votes, basis_input.valid),
            option_kind=effective_option_kind(opt.option_kind, opt.printed_name),
        )
        resolved_opts.append(r_opt)
        if eff_pkey is not None:
            by_lookup[eff_pkey] = r_opt

    resolved_opts.sort(
        key=lambda o: (
            -(o.votes if o.votes is not None else -1),
            o.printed_short.casefold(),
            o.printed_short,
        )
    )
    turnout_dict = _build_turnout_dict(
        basis=basis_input.basis,
        entitled=basis_input.entitled,
        with_card=basis_input.entitled_with_card,
        voters=basis_input.voters,
        invalid=basis_input.invalid,
        valid=basis_input.valid,
    )
    return ResolvedReferenceContest(
        kind=contest.contest_kind,
        position=contest.contest_position,
        basis=basis_input.basis,
        districts=basis_input.districts,
        turnout=turnout_dict,
        valid=basis_input.valid,
        options=tuple(resolved_opts),
        by_lookup_party=by_lookup,
        applied_alliances=tuple(applied_alliances_list),
        voters_with_card=basis_input.voters_with_card,
        ambiguous_party_keys=ambiguous_pkeys,
        declared_party_keys=frozenset(declared_pkeys),
        group_labels=tuple(group_labels),
    )


def prepare_reference(
    ref_input: ReferenceTotalInput,
    party_registry: PartyRegistry,
    *,
    source_id: str | None = None,
    scope_notes: Sequence[BilingualText] = (),
) -> PreparedReference:
    """Resolve all contests and bases of ``ref_input`` into a :class:`PreparedReference`."""
    contest_sort = {"second_vote": 0, "single": 1, "question": 2, "first_vote": 3}
    sorted_contests = sorted(
        ref_input.contests,
        key=lambda c: (contest_sort.get(c.contest_kind, 99), c.contest_position),
    )
    all_list: list[ResolvedReferenceContest] = []
    bb_list: list[ResolvedReferenceContest] = []
    po_list: list[ResolvedReferenceContest] = []
    applied_alliances: list[PartyAlliance] = []

    for contest in sorted_contests:
        for basis_name, target in (
            ("all", all_list),
            ("unknown", all_list),
            ("ballot_box", bb_list),
            ("postal", po_list),
        ):
            b_in = contest.by_basis(basis_name)
            if b_in is None or b_in.districts == 0:
                continue
            resolved = resolve_reference_contest(
                contest,
                b_in,
                party_registry,
                election_kind=ref_input.election_kind,
                state_prefix=ref_input.area.prefix,
                election_date=ref_input.election_date,
                area_level=ref_input.area.level,
            )
            target.append(resolved)
            for al in resolved.applied_alliances:
                if al not in applied_alliances:
                    applied_alliances.append(al)

    mixed_contests = mixed_postal_contests(
        ref_input.notes,
        all_contests=tuple(c.contest_kind for c in sorted_contests),
    )
    reason_parts: list[BilingualText] = list(dict.fromkeys(scope_notes))
    for al in applied_alliances:
        if al.reason not in reason_parts:
            reason_parts.append(al.reason)
    if (ballots_note := ballots_voters_mismatch_reason(ref_input.notes)) is not None:
        reason_parts.append(ballots_note)
    if (mixed_note := mixed_postal_reference_note(mixed_contests)) is not None:
        reason_parts.append(mixed_note)
    if any(c.basis == "unknown" for c in all_list):
        reason_parts.append(REASON_REFERENCE_UNKNOWN_BASIS_NOTE)
    reason: BilingualText | None = None
    if reason_parts:
        reason = BilingualText(
            de=" ".join(r.de for r in reason_parts),
            en=" ".join(r.en for r in reason_parts),
        )
    return PreparedReference(
        area=ref_input.area,
        source_id=source_id if source_id is not None else ref_input.source_key,
        sha256=ref_input.sha256,
        result_contests=tuple(all_list),
        ballot_box_contests=tuple(bb_list),
        postal_contests=tuple(po_list),
        reason=reason,
        mixed_postal_contests=mixed_contests,
    )


def _against_entry(
    area_key: str,
    name: str | None,
    share: float | None,
    pts: float | None,
    reason: BilingualText | None,
) -> dict[str, Any]:
    return {
        "area_key": area_key,
        "name": name,
        "share_percent": share,
        "points": pts,
        "reason": None if reason is None else reason.to_dict(),
    }


def _compare_against_municipality(
    own_opt: AggOption,
    own_contest: AggContest,
    *,
    municipality_ars: str,
    muni_contest: AggContest | None,
    own_refusal: BilingualText | None,
    municipality_refusal: BilingualText | None = None,
) -> dict[str, Any]:
    if own_refusal is not None:
        return _against_entry(municipality_ars, None, None, None, own_refusal)
    if municipality_refusal is not None:
        return _against_entry(municipality_ars, None, None, None, municipality_refusal)
    if own_contest.basis == "unknown":
        return _against_entry(municipality_ars, None, None, None, REASON_CURR_UNKNOWN_BASIS)
    if muni_contest is None or muni_contest.basis != own_contest.basis:
        other_basis = None if muni_contest is None else muni_contest.basis
        return _against_entry(
            municipality_ars,
            None,
            None,
            None,
            different_area_basis_reason(own_contest.basis, other_basis),
        )
    if own_opt.party_key is None:
        return _against_entry(municipality_ars, None, None, None, REASON_NO_PARTY_IDENTITY)
    muni_opt = muni_contest.by_party.get(own_opt.party_key)
    if muni_opt is None:
        return _against_entry(municipality_ars, None, None, None, REASON_NOT_IN_REFERENCE)
    muni_name = muni_opt.option.printed_short or muni_opt.option.printed_name
    if (
        own_opt.votes is None
        or own_contest.valid is None
        or own_contest.valid <= 0
        or muni_opt.votes is None
        or muni_contest.valid is None
        or muni_contest.valid <= 0
    ):
        return _against_entry(
            municipality_ars, muni_name, muni_opt.share_percent, None, REASON_MISSING_VOTES
        )
    pts = round_diff_percent(own_opt.votes, own_contest.valid, muni_opt.votes, muni_contest.valid)
    return _against_entry(municipality_ars, muni_name, muni_opt.share_percent, pts, None)


def _combine_reasons(first: BilingualText, second: BilingualText | None) -> BilingualText:
    if second is None:
        return first
    return BilingualText(de=f"{first.de} {second.de}", en=f"{first.en} {second.en}")


def _compare_against_reference(
    own_opt: AggOption,
    own_contest: AggContest,
    *,
    ref: PreparedReference,
    own_refusal: BilingualText | None,
) -> dict[str, Any]:
    area_key = ref.area.key
    if own_refusal is not None:
        return _against_entry(area_key, None, None, None, own_refusal)
    if own_contest.basis == "unknown":
        return _against_entry(area_key, None, None, None, REASON_CURR_UNKNOWN_BASIS)
    different_basis = own_contest.basis == "without_postal"
    if different_basis:
        ref_contest = ref.contest_for(own_contest.contest.kind, "all")
    elif own_contest.basis in ("all", "ballot_box", "postal"):
        ref_contest = ref.contest_for(own_contest.contest.kind, own_contest.basis)
    else:
        return _against_entry(
            area_key, None, None, None, different_area_basis_reason(own_contest.basis, None)
        )
    if ref_contest is None:
        if any(
            c.kind == own_contest.contest.kind and c.basis == "unknown" for c in ref.result_contests
        ):
            return _against_entry(area_key, None, None, None, REASON_REFERENCE_UNKNOWN_BASIS)
        if (
            own_contest.basis in ("ballot_box", "postal")
            and own_contest.contest.kind in ref.mixed_postal_contests
        ):
            return _against_entry(area_key, None, None, None, REASON_REFERENCE_MIXED_POSTAL)
        other_contests = [
            c
            for c in (*ref.result_contests, *ref.ballot_box_contests, *ref.postal_contests)
            if c.kind == own_contest.contest.kind
        ]
        reason = (
            different_area_basis_reason(own_contest.basis, other_contests[0].basis)
            if other_contests
            else REASON_REFERENCE_CONTEST_ABSENT
        )
        return _against_entry(area_key, None, None, None, reason)
    if own_opt.party_key is None:
        return _against_entry(area_key, None, None, None, REASON_NO_PARTY_IDENTITY)
    if own_opt.party_key in ref_contest.ambiguous_party_keys:
        return _against_entry(area_key, None, None, None, REASON_REFERENCE_AMBIGUOUS_PARTY)
    ref_opt = ref_contest.by_lookup_party.get(own_opt.party_key)
    if ref_opt is None:
        return _against_entry(area_key, None, None, None, REASON_NOT_IN_REFERENCE)
    if ref_opt.votes is None or ref_contest.valid is None or ref_contest.valid <= 0:
        return _against_entry(
            area_key,
            ref_opt.printed_short,
            ref_opt.share_percent,
            None,
            REASON_REFERENCE_MISSING_FIGURE,
        )
    if different_basis:
        return _against_entry(
            area_key,
            ref_opt.printed_short,
            ref_opt.share_percent,
            None,
            _combine_reasons(
                different_area_basis_reason(own_contest.basis, ref_contest.basis),
                ref_opt.alliance_reason,
            ),
        )
    if own_opt.votes is None or own_contest.valid is None or own_contest.valid <= 0:
        return _against_entry(
            area_key,
            ref_opt.printed_short,
            ref_opt.share_percent,
            None,
            REASON_MISSING_VOTES,
        )
    pts = round_diff_percent(own_opt.votes, own_contest.valid, ref_opt.votes, ref_contest.valid)
    return _against_entry(
        area_key,
        ref_opt.printed_short,
        ref_opt.share_percent,
        pts,
        ref_opt.alliance_reason,
    )


def build_against_for_option(
    own_opt: AggOption,
    own_contest: AggContest,
    *,
    references: Sequence[PreparedReference],
    municipality_ars: str | None = None,
    municipality_contest: AggContest | None = None,
    own_refusal: BilingualText | None = None,
    municipality_refusal: BilingualText | None = None,
) -> list[dict[str, Any]]:
    """Build ``OptionResult.against[]`` against municipality (for places) and reference areas."""
    entries: list[dict[str, Any]] = []
    if municipality_ars is not None:
        entries.append(
            _compare_against_municipality(
                own_opt,
                own_contest,
                municipality_ars=municipality_ars,
                muni_contest=municipality_contest,
                own_refusal=own_refusal,
                municipality_refusal=municipality_refusal,
            )
        )
    for ref in references:
        entries.append(
            _compare_against_reference(
                own_opt,
                own_contest,
                ref=ref,
                own_refusal=own_refusal,
            )
        )
    return entries


def collect_reference_areas(
    references_lists: Sequence[Sequence[PreparedReference]],
) -> tuple[ReferenceAreaDef, ...]:
    """Return distinct reference areas in deterministic order (country first, then key)."""
    by_key: dict[str, ReferenceAreaDef] = {}
    for refs in references_lists:
        for ref in refs:
            by_key[ref.area.key] = ref.area
    return tuple(sorted(by_key.values(), key=lambda a: (0 if a.level == "country" else 1, a.key)))
