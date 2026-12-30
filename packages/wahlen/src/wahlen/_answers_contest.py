"""Internal contest serialization helper for ``wahlen.answers``."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from wahlen._anomaly_texts import printed_sum_reason_for_missing_option
from wahlen._glance_rules import previous_share_percent
from wahlen.findings import compute_contest_findings, compute_folded_rest
from wahlen.math_rules import (
    REASON_MISSING_CONTEST,
    REASON_MISSING_VOTES,
    REASON_NO_PARTY_IDENTITY,
    REASON_NOT_ON_BALLOT,
    is_option_folded,
    reason_zero_or_not_on_ballot,
    round_diff_percent,
)
from wahlen.model import BilingualText
from wahlen.parties import PartyIdentity, effective_option_kind
from wahlen.prepare import AggContest, AggOption
from wahlen.references import PreparedReference
from wahlen.references_compare import build_against_for_option


def no_comparison(reason: BilingualText) -> dict[str, Any]:
    """Build an uncompared ``Comparison`` object with a bilingual reason."""
    return {
        "with": None,
        "points": None,
        "previous_share_percent": None,
        "votes": None,
        "reason": reason.to_dict(),
    }


def compare_option(
    curr_opt: AggOption,
    curr_contest: AggContest,
    *,
    area_name: str,
    prev_slug: str | None,
    prev_contest: AggContest | None,
    refusal: BilingualText | None,
    missing_prev_reason: BilingualText,
    parties_by_key: Mapping[str, PartyIdentity] | None = None,
) -> dict[str, Any]:
    """Compare one option against the previous election's matching contest."""
    if prev_slug is None:
        return no_comparison(missing_prev_reason)
    if refusal is not None:
        return no_comparison(refusal)
    if prev_contest is None:
        return no_comparison(REASON_MISSING_CONTEST)
    if curr_opt.party_key is None:
        return no_comparison(REASON_NO_PARTY_IDENTITY)
    prev_opt = prev_contest.by_party.get(curr_opt.party_key)
    if prev_opt is None:
        if curr_opt.party_key in prev_contest.declared_party_keys:
            return no_comparison(reason_zero_or_not_on_ballot(area_name))
        prev_groups = tuple(
            o.option.printed_name
            for o in prev_contest.options
            if effective_option_kind(o.option.kind, o.option.printed_name) == "group"
            and (
                (o.votes is not None and o.votes > 0)
                or (o.share_percent is not None and o.share_percent > 0)
            )
        )
        p_info = parties_by_key.get(curr_opt.party_key) if parties_by_key else None
        sum_reason = printed_sum_reason_for_missing_option(
            prev_groups,
            party_kind=None if p_info is None else p_info.kind,
            option_kind=effective_option_kind(curr_opt.option.kind, curr_opt.option.printed_name),
        )
        if sum_reason is not None:
            return no_comparison(sum_reason)
        return no_comparison(REASON_NOT_ON_BALLOT)
    if (
        curr_opt.votes is None
        or prev_opt.votes is None
        or curr_contest.valid is None
        or prev_contest.valid is None
        or curr_contest.valid <= 0
        or prev_contest.valid <= 0
    ):
        return no_comparison(REASON_MISSING_VOTES)
    pts = round_diff_percent(
        curr_opt.votes,
        curr_contest.valid,
        prev_opt.votes,
        prev_contest.valid,
    )
    prev_share = previous_share_percent(prev_opt.votes, prev_contest.valid)
    return {
        "with": prev_slug,
        "points": pts,
        "previous_share_percent": prev_share if pts is not None else None,
        "votes": curr_opt.votes - prev_opt.votes,
        "reason": None,
    }


def _agg_contest_snapshot(agg: AggContest) -> dict[str, Any]:
    return {
        "turnout": agg.turnout,
        "options": [
            {
                "printed_name": o.option.printed_name,
                "printed_short": o.option.printed_short,
                "kind": effective_option_kind(o.option.kind, o.option.printed_name),
                "party_key": o.party_key,
                "votes": o.votes,
                "share_percent": o.share_percent,
            }
            for o in agg.options
        ],
    }


def serialize_contest(
    agg: AggContest,
    *,
    area_name: str,
    prev_slug: str | None,
    prev_contest: AggContest | None,
    refusal: BilingualText | None,
    missing_prev_reason: BilingualText,
    fixed_refusal: BilingualText | None = None,
    include_against: bool = False,
    references: Sequence[PreparedReference] = (),
    municipality_ars: str | None = None,
    municipality_contest: AggContest | None = None,
    own_against_refusal: BilingualText | None = None,
    municipality_against_refusal: BilingualText | None = None,
    names_persons: bool = False,
    parties_by_key: Mapping[str, PartyIdentity] | None = None,
) -> dict[str, Any]:
    """Serialize one ``AggContest`` to OpenAPI ``ContestResult`` with optional ``against``/``findings``."""
    options_out: list[dict[str, Any]] = []
    for opt in agg.options:
        comp = (
            no_comparison(fixed_refusal)
            if fixed_refusal is not None
            else compare_option(
                opt,
                agg,
                area_name=area_name,
                prev_slug=prev_slug,
                prev_contest=prev_contest,
                refusal=refusal,
                missing_prev_reason=missing_prev_reason,
                parties_by_key=parties_by_key,
            )
        )
        eff_kind = effective_option_kind(opt.option.kind, opt.option.printed_name)
        opt_payload: dict[str, Any] = {
            "printed_name": opt.option.printed_name,
            "printed_short": opt.option.printed_short,
            "kind": eff_kind,
            "party_key": opt.party_key,
            "votes": opt.votes,
            "share_percent": opt.share_percent,
            "comparison": comp,
            "folded": is_option_folded(eff_kind, opt.share_percent),
        }
        if include_against:
            opt_payload["against"] = build_against_for_option(
                opt,
                agg,
                references=references,
                municipality_ars=municipality_ars,
                municipality_contest=municipality_contest,
                own_refusal=own_against_refusal,
                municipality_refusal=municipality_against_refusal,
            )
        options_out.append(opt_payload)
    out: dict[str, Any] = {
        "kind": agg.contest.kind,
        "leads": agg.leads,
        "question": agg.contest.question,
        "votes_per_voter": agg.contest.votes_per_voter,
        "turnout": agg.turnout,
        "options": options_out,
    }
    if include_against:
        ref_map: dict[str, Mapping[str, Any]] = {}
        if municipality_ars is not None and municipality_contest is not None:
            ref_map[municipality_ars] = _agg_contest_snapshot(municipality_contest)
        for ref in references:
            rc = ref.contest_for(agg.contest.kind, agg.basis)
            if rc is not None:
                ref_map[ref.area.key] = rc.to_dict()
        out["folded_rest"] = compute_folded_rest(out)
        change_refusal = (
            fixed_refusal
            if fixed_refusal is not None
            else missing_prev_reason
            if prev_slug is None
            else refusal
            if refusal is not None
            else REASON_MISSING_CONTEST
            if prev_contest is None
            else None
        )
        out["findings"] = compute_contest_findings(
            out,
            prev_contest=None if prev_contest is None else _agg_contest_snapshot(prev_contest),
            comparison_allowed=(
                fixed_refusal is None
                and refusal is None
                and prev_slug is not None
                and prev_contest is not None
            ),
            change_refusal=change_refusal,
            ref_contests_by_area=ref_map,
            curr_declared_party_keys=agg.declared_party_keys,
            curr_declared_printed_names=agg.declared_printed_names,
            area_name=area_name,
            names_persons=names_persons,
        )
    return out
