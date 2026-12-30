"""Reference-area time-series builder for ``wahlen.references_compare``."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

from election_files import ContestKind
from wahlen._answers_series_cmp import reconcile_reference_breaks
from wahlen._glance_rules import LineBreakCode
from wahlen.answers_series import SeriesElectionSlice, SeriesOptionEntry, build_party_series
from wahlen.findings import compute_series_findings
from wahlen.model import Basis, BilingualText, GapDef
from wahlen.parties import PartyRegistry, effective_option_kind
from wahlen.references import PreparedReference, ReferenceAreaDef

REASON_REFERENCE_OMITTED_TO_MATCH_AREA = BilingualText(
    de="Kein Eintrag im Gemeinde- oder Ortsergebnis für die Wahl dazwischen.",
    en="No entry in the municipality or place result for the election in between.",
)


def build_reference_series(
    area_entries: Sequence[
        tuple[str, Any, Any, Sequence[tuple[ContestKind, Basis]], PreparedReference | None]
    ],
    *,
    area: ReferenceAreaDef,
    party_registry: PartyRegistry,
    all_dates_of_kind: Sequence[Any],
    allowed_party_contests: frozenset[tuple[str, ContestKind]],
    allowed_points: frozenset[tuple[str, ContestKind, str]] | None = None,
    own_break_reasons: Mapping[tuple[str, ContestKind, str], dict[str, str] | None] | None = None,
    own_break_codes: Mapping[tuple[str, ContestKind, str], LineBreakCode | None] | None = None,
    own_break_texts: Mapping[tuple[str, ContestKind, str], dict[str, str] | None] | None = None,
    latest_election_by_contest: Mapping[ContestKind, str] | None = None,
    standing_in_latest_by_contest: Mapping[ContestKind, frozenset[str]] | None = None,
    gaps: Sequence[GapDef] = (),
    unresolved_dates: Sequence[tuple[Any, BilingualText]] = (),
    place_level: bool = False,
    contest_map: Mapping[ContestKind, ContestKind] | None = None,
) -> dict[str, Any]:
    """Build one ``ReferenceSeries`` entry for ``area`` matching ``allowed_party_contests``."""
    ref_slices: list[SeriesElectionSlice] = []
    uncut_contest_entries: list[dict[str, Any]] = []
    available_dates: dict[tuple[str, ContestKind], set[date]] = {}
    ref_standing_latest: dict[ContestKind, set[str]] = {
        ck: set(keys) for ck, keys in (standing_in_latest_by_contest or {}).items()
    }
    for slug, kind, election_date, target_contests, ref in area_entries:
        if ref is None:
            continue
        options_by_contest: dict[ContestKind, dict[str, SeriesOptionEntry]] = {}
        basis_by_contest: dict[ContestKind, Basis] = {}
        turnout_by_contest: dict[ContestKind, dict[str, Any]] = {}
        declared_by_contest: dict[ContestKind, frozenset[str]] = {}
        groups_by_contest: dict[ContestKind, tuple[str, ...]] = {}
        src_by_contest: dict[ContestKind, ContestKind] = {}
        first_basis: Basis | None = None
        iso_date = election_date.isoformat()
        raw_kinds_here = {ck for ck, _ in target_contests}
        for raw_c_kind, target_basis in target_contests:
            rc = ref.contest_for(raw_c_kind, target_basis)
            if rc is None:
                continue
            mapped = contest_map.get(raw_c_kind) if contest_map else None
            c_kind = mapped if mapped is not None and mapped not in raw_kinds_here else raw_c_kind
            if c_kind != raw_c_kind:
                src_by_contest[c_kind] = raw_c_kind
            uncut_opts: list[dict[str, Any]] = []
            for ropt in rc.options:
                if effective_option_kind(ropt.option_kind, ropt.printed_short) == "group":
                    continue
                if ropt.party_key is not None:
                    pa = party_registry.parties_by_key.get(ropt.party_key)
                    pname: str | None = (
                        None
                        if pa is not None and ropt.printed_short in (pa.short_name, pa.name)
                        else ropt.printed_short
                    )
                elif ropt.alliance_key is not None and ropt.member_party_keys:
                    rep_key = next(
                        (
                            mk
                            for mk in ropt.member_party_keys
                            if (mk, c_kind) in allowed_party_contests
                        ),
                        ropt.member_party_keys[0],
                    )
                    pa = party_registry.parties_by_key.get(rep_key)
                    pname = ropt.printed_short
                else:
                    pa = None
                    pname = ropt.printed_short
                uncut_opts.append(
                    {
                        "party": None if pa is None else pa.to_dict(),
                        "printed_name": pname,
                        "votes": ropt.votes,
                        "share_percent": ropt.share_percent,
                    }
                )
            if uncut_opts:
                uncut_contest_entries.append(
                    {
                        "contest": c_kind,
                        "election": slug,
                        "date": iso_date,
                        "basis": rc.basis,
                        "options": uncut_opts,
                    }
                )
            for pkey in rc.by_lookup_party:
                if (pkey, c_kind) in allowed_party_contests:
                    available_dates.setdefault((pkey, c_kind), set()).add(election_date)
            if latest_election_by_contest is not None and (
                latest_election_by_contest.get(c_kind) == slug
            ):
                dest = ref_standing_latest.setdefault(c_kind, set())
                dest.update(rc.by_lookup_party.keys())
                dest.update(rc.declared_party_keys)
            if first_basis is None:
                first_basis = rc.basis
            basis_by_contest[c_kind] = rc.basis
            turnout_by_contest[c_kind] = rc.turnout
            declared_by_contest[c_kind] = rc.declared_party_keys
            groups_by_contest[c_kind] = rc.group_labels
            options_by_contest[c_kind] = {
                pkey: SeriesOptionEntry(
                    party_key=pkey,
                    votes=ropt.votes,
                    share_percent=ropt.share_percent,
                    printed_name=ropt.printed_short,
                )
                for pkey, ropt in rc.by_lookup_party.items()
                if (pkey, c_kind) in allowed_party_contests
                and (allowed_points is None or (pkey, c_kind, slug) in allowed_points)
            }
        if not options_by_contest or first_basis is None:
            continue
        ref_slices.append(
            SeriesElectionSlice(
                slug=slug,
                kind=kind,
                election_date=election_date,
                basis=first_basis,
                leading_contest=None,
                turnout_by_contest=turnout_by_contest,
                options_by_contest=options_by_contest,
                basis_by_contest=basis_by_contest,
                declared_party_keys_by_contest=declared_by_contest,
                group_options_by_contest=groups_by_contest,
                source_contest_by_contest=src_by_contest,
            )
        )
    frozen_standing: dict[ContestKind, frozenset[str]] | None = (
        {ck: frozenset(keys) for ck, keys in ref_standing_latest.items()}
        if ref_standing_latest
        else None
    )
    series = build_party_series(
        ref_slices,
        parties_by_key=party_registry.parties_by_key,
        all_dates_of_kind=all_dates_of_kind,
        gaps=gaps,
        unresolved_dates=unresolved_dates,
        allowed_party_contests=allowed_party_contests,
        place_level=place_level,
        omit_null_printed_name=True,
        latest_election_by_contest=latest_election_by_contest,
        standing_in_latest_by_contest=frozen_standing,
    )
    reconcile_reference_breaks(
        series,
        available_dates=available_dates,
        own_break_reasons=own_break_reasons,
        own_break_codes=own_break_codes,
        own_break_texts=own_break_texts,
        fallback_reason=REASON_REFERENCE_OMITTED_TO_MATCH_AREA,
    )
    return {
        "area": area.to_dict(),
        "series": series,
        "findings": compute_series_findings(series, contest_entries=uncut_contest_entries),
    }


__all__ = ["REASON_REFERENCE_OMITTED_TO_MATCH_AREA", "build_reference_series"]
