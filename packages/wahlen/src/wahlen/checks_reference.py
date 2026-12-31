"""Cross-check of summed reference totals against published official overall figures.

Knows no municipality, state, year, or party in code; expected official figures
are loaded from package data (``data/official_national_totals.toml``), from
official final-result reference sources attached to the election, or passed in
by tests.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from election_files import ContestKind, ElectionKind
from wahlen.model import BilingualText
from wahlen.parties import PartyRegistry, load_party_registry
from wahlen.references import (
    OfficialExpectedTotal,
    ReferenceBasisInput,
    ReferenceTotalInput,
    load_official_totals,
    resolve_reference_option_key,
)

ReferenceCheckStatus = Literal["passed", "partial", "failed", "not_compared"]
OfficialCatalogue = (
    Mapping[tuple[str, ElectionKind, int], OfficialExpectedTotal]
    | Mapping[tuple[str, ElectionKind, int, ContestKind], OfficialExpectedTotal]
)

REFERENCE_READ_ERROR_PREFIX = "Reference file could not be read completely: "
_CONTEST_ORDER: Mapping[str, int] = {"first_vote": 0, "second_vote": 1, "single": 2, "question": 3}
_CONTEST_LABELS_DE: Mapping[str, str] = {
    "first_vote": "Erststimmen",
    "second_vote": "Zweitstimmen",
    "single": "Stimmen",
    "question": "Abstimmungsfrage",
}
_CONTEST_LABELS_EN: Mapping[str, str] = {
    "first_vote": "first vote",
    "second_vote": "second vote",
    "single": "votes",
    "question": "question",
}

REASON_NO_OFFICIAL_REFERENCE = BilingualText(
    de="Kein amtliches Gesamtergebnis zum Abgleich hinterlegt.",
    en="No published official overall result on file for cross-check.",
)


@dataclass(frozen=True)
class ReferenceOfficialDiff:
    """One concrete figure difference between a summed reference and an official total."""

    source_id: str
    unit: str
    contest: str
    field: str
    primary: int | str
    second: int | str
    message: str


@dataclass(frozen=True)
class ReferenceOfficialCheckOutcome:
    """Result of cross-checking one election's reference totals against official figures."""

    passed: bool | None
    status: ReferenceCheckStatus
    note: str | None = None
    reason: BilingualText | None = None
    diffs: tuple[ReferenceOfficialDiff, ...] = ()
    has_non_diff_failure: bool = False


def _collect_unmapped_with_votes(
    ref_input: ReferenceTotalInput,
    reg: PartyRegistry,
) -> list[str]:
    seen: set[str] = set()
    for contest in ref_input.contests:
        for basis in contest.bases:
            if basis.districts == 0:
                continue
            for opt in basis.options:
                if opt.votes == 0:
                    continue
                _pkey, mapped = resolve_reference_option_key(opt, reg)
                if not mapped:
                    seen.add(opt.printed_short or opt.printed_name)
    return sorted(seen)


def _collect_duplicate_party_mappings(
    ref_input: ReferenceTotalInput,
    reg: PartyRegistry,
) -> dict[str, tuple[str, ...]]:
    duplicates: dict[str, set[str]] = {}
    for contest in ref_input.contests:
        for basis in contest.bases:
            if basis.districts == 0:
                continue
            seen_in_basis: dict[str, list[str]] = {}
            for opt in basis.options:
                if opt.votes == 0:
                    continue
                pkey, mapped = resolve_reference_option_key(opt, reg)
                if mapped and pkey is not None:
                    seen_in_basis.setdefault(pkey, []).append(opt.printed_short or opt.printed_name)
            for pkey, labels in seen_in_basis.items():
                if len(labels) >= 2:
                    duplicates.setdefault(pkey, set()).update(labels)
    return {pkey: tuple(sorted(labels)) for pkey, labels in sorted(duplicates.items())}


def _structural_notes_for(
    ref_input: ReferenceTotalInput,
    reg: PartyRegistry,
) -> tuple[list[str], dict[str, tuple[str, ...]]]:
    file_label = ref_input.filename or ref_input.source_key
    notes: list[str] = []
    unmapped = _collect_unmapped_with_votes(ref_input, reg)
    if unmapped:
        labels_str = ", ".join(repr(lbl) for lbl in unmapped)
        notes.append(
            f"unmapped reference option(s) {labels_str} in file {file_label!r} "
            f"for {ref_input.area.name.en} ({ref_input.area.key})"
        )
    duplicates = _collect_duplicate_party_mappings(ref_input, reg)
    if duplicates:
        dup_str = ", ".join(
            f"{pkey} ({', '.join(repr(lbl) for lbl in labels)})"
            for pkey, labels in duplicates.items()
        )
        notes.append(
            f"duplicate reference option(s) mapping to one party: {dup_str} "
            f"in file {file_label!r} for {ref_input.area.name.en} ({ref_input.area.key})"
        )
    return notes, duplicates


def _collect_basis_votes(
    all_basis: ReferenceBasisInput,
    reg: PartyRegistry,
    duplicates: Mapping[str, tuple[str, ...]],
) -> tuple[dict[str, int | None], int | None]:
    by_party: dict[str, int | None] = {}
    indep_total: int | None = 0
    for opt in all_basis.options:
        pkey, _mapped = resolve_reference_option_key(opt, reg)
        if pkey is None:
            if opt.votes is None:
                indep_total = None
            elif indep_total is not None:
                indep_total += opt.votes
            continue
        if pkey in duplicates:
            continue
        if opt.votes == 0 and pkey in by_party:
            continue
        if pkey not in by_party or by_party[pkey] == 0:
            by_party[pkey] = opt.votes
    return by_party, indep_total


def _collapse_combined_alliances(
    got_by_party: dict[str, int | None],
    want_by_party: dict[str, int | None],
    reg: PartyRegistry,
) -> None:
    """When one file reports a declared alliance column and the other splits its members, sum the split side."""
    for alliance in reg.alliances_by_key.values():
        got_has_combined = alliance.key in got_by_party and got_by_party[alliance.key] not in (
            0,
            None,
        )
        want_has_combined = alliance.key in want_by_party and want_by_party[alliance.key] not in (
            0,
            None,
        )
        if got_has_combined and not want_has_combined:
            member_vals = [want_by_party.pop(m) for m in alliance.members if m in want_by_party]
            if member_vals:
                want_by_party[alliance.key] = (
                    None
                    if any(v is None for v in member_vals)
                    else sum(v for v in member_vals if v is not None)
                )
        elif want_has_combined and not got_has_combined:
            member_vals = [got_by_party.pop(m) for m in alliance.members if m in got_by_party]
            if member_vals:
                got_by_party[alliance.key] = (
                    None
                    if any(v is None for v in member_vals)
                    else sum(v for v in member_vals if v is not None)
                )


def _format_figure_mismatch(prefix: str, label: str, got: int | None, want: int | None) -> str:
    if isinstance(got, int) and isinstance(want, int):
        return f"{prefix}{label}: got {got}, official {want} (diff {got - want:+d})"
    return f"{prefix}{label}: got {got}, official {want}"


def _diff_val(val: int | None) -> int | str:
    return "missing" if val is None else val


def _check_against_official_reference(
    ref_input: ReferenceTotalInput,
    official_ref: ReferenceTotalInput,
    reg: PartyRegistry,
    *,
    structural_notes: Sequence[str],
    ref_duplicates: Mapping[str, tuple[str, ...]],
) -> ReferenceOfficialCheckOutcome:
    off_notes, off_duplicates = _structural_notes_for(official_ref, reg)
    mismatches: list[str] = [*structural_notes, *off_notes]
    has_non_diff_failure = bool(mismatches)
    diffs: list[ReferenceOfficialDiff] = []
    off_label = official_ref.filename or official_ref.source_key

    ordered_contests = sorted(
        ref_input.contests,
        key=lambda c: (_CONTEST_ORDER.get(c.contest_kind, 99), c.contest_kind),
    )
    comparable_contests = [
        (c, b) for c in ordered_contests if (b := c.by_basis("all")) is not None and b.districts > 0
    ]
    if not comparable_contests:
        has_non_diff_failure = True
        mismatches.append(
            f"Reference total for {ref_input.area.key} has no 'all' basis to compare against "
            f"{off_label!r}"
        )
    multi = len(comparable_contests) > 1
    for contest, all_basis in comparable_contests:
        ck_prefix = f"{contest.contest_kind}: " if multi else ""
        off_contest = next(
            (c for c in official_ref.contests if c.contest_kind == contest.contest_kind), None
        )
        if off_contest is None:
            has_non_diff_failure = True
            mismatches.append(
                f"Official reference {off_label!r} missing contest {contest.contest_kind!r}"
            )
            continue
        off_basis = off_contest.by_basis("all")
        if off_basis is None or off_basis.districts == 0:
            has_non_diff_failure = True
            mismatches.append(
                f"Official reference {off_label!r} missing 'all' basis for {contest.contest_kind!r}"
            )
            continue

        for fname in ("entitled", "voters", "invalid", "valid"):
            got = getattr(all_basis, fname)
            want = getattr(off_basis, fname)
            if got != want:
                msg = _format_figure_mismatch(ck_prefix, fname, got, want)
                mismatches.append(msg)
                diffs.append(
                    ReferenceOfficialDiff(
                        source_id=official_ref.source_key,
                        unit=ref_input.area.key,
                        contest=contest.contest_kind,
                        field=fname,
                        primary=_diff_val(got),
                        second=_diff_val(want),
                        message=msg,
                    )
                )

        got_by_party, indep_got = _collect_basis_votes(all_basis, reg, ref_duplicates)
        want_by_party, indep_want = _collect_basis_votes(off_basis, reg, off_duplicates)
        _collapse_combined_alliances(got_by_party, want_by_party, reg)

        got_nz = {k: v for k, v in got_by_party.items() if v != 0}
        want_nz = {k: v for k, v in want_by_party.items() if v != 0}
        for pkey in sorted(set(got_nz) | set(want_nz)):
            got_v = got_nz.get(pkey)
            want_v = want_nz.get(pkey)
            if got_v != want_v:
                msg = _format_figure_mismatch(ck_prefix, f"party {pkey}", got_v, want_v)
                mismatches.append(msg)
                diffs.append(
                    ReferenceOfficialDiff(
                        source_id=official_ref.source_key,
                        unit=ref_input.area.key,
                        contest=contest.contest_kind,
                        field=pkey,
                        primary=_diff_val(got_v),
                        second=_diff_val(want_v),
                        message=msg,
                    )
                )

        if indep_got != indep_want:
            msg = _format_figure_mismatch(ck_prefix, "independent", indep_got, indep_want)
            mismatches.append(msg)
            diffs.append(
                ReferenceOfficialDiff(
                    source_id=official_ref.source_key,
                    unit=ref_input.area.key,
                    contest=contest.contest_kind,
                    field="independent",
                    primary=_diff_val(indep_got),
                    second=_diff_val(indep_want),
                    message=msg,
                )
            )

    compared_kinds = {c.contest_kind for c, _ in comparable_contests}
    uncompared_official = sorted(
        (
            c.contest_kind
            for c in official_ref.contests
            if (b := c.by_basis("all")) is not None
            and b.districts > 0
            and c.contest_kind not in compared_kinds
        ),
        key=lambda ck: (_CONTEST_ORDER.get(ck, 99), ck),
    )
    uncompared_note: str | None = None
    uncompared_reason: BilingualText | None = None
    if uncompared_official:
        ck_list = ", ".join(uncompared_official)
        uncompared_note = (
            f"uncompared official contest(s) {ck_list} not present in summed reference total"
        )
        de_labels = ", ".join(_CONTEST_LABELS_DE.get(ck, ck) for ck in uncompared_official)
        en_labels = ", ".join(_CONTEST_LABELS_EN.get(ck, ck) for ck in uncompared_official)
        uncompared_reason = BilingualText(
            de=(
                f"Nur vorhandene Stimmenarten abgeglichen; das amtliche Gesamtergebnis enthält "
                f"zusätzlich {de_labels}, die in der summierten Datei fehlen."
            ),
            en=(
                f"Compared only contests present in the summed file; the official final table "
                f"also contains {en_labels}, which are absent from the summed file."
            ),
        )

    if mismatches:
        parts = [*mismatches]
        if uncompared_note is not None:
            parts.append(uncompared_note)
        return ReferenceOfficialCheckOutcome(
            passed=False,
            status="failed",
            note="; ".join(parts) + f" (official source: {off_label})",
            reason=uncompared_reason,
            diffs=tuple(diffs),
            has_non_diff_failure=has_non_diff_failure,
        )
    if uncompared_note is not None:
        return ReferenceOfficialCheckOutcome(
            passed=True,
            status="partial",
            note=f"{uncompared_note} (official source: {off_label})",
            reason=uncompared_reason,
        )
    return ReferenceOfficialCheckOutcome(passed=True, status="passed", note=None, reason=None)


def _expected_for_reference(
    ref_input: ReferenceTotalInput,
    catalogue: OfficialCatalogue,
) -> list[OfficialExpectedTotal]:
    """Collect all official expected entries matching ``(area_key, election_kind, year)``."""
    target = (ref_input.area.key, ref_input.election_kind, ref_input.election_date.year)
    found: list[OfficialExpectedTotal] = []
    for key, exp in catalogue.items():
        if key[:3] == target:
            found.append(exp)
    found.sort(key=lambda e: (_CONTEST_ORDER.get(e.contest_kind, 99), e.contest_kind))
    return found


def _combine_outcomes(
    outcomes: Sequence[ReferenceOfficialCheckOutcome],
) -> ReferenceOfficialCheckOutcome:
    if len(outcomes) == 1:
        return outcomes[0]
    failed = [o for o in outcomes if o.status == "failed"]
    if failed:
        return ReferenceOfficialCheckOutcome(
            passed=False,
            status="failed",
            note="; ".join(o.note for o in failed if o.note),
            diffs=tuple(d for o in failed for d in o.diffs),
            has_non_diff_failure=any(o.has_non_diff_failure for o in failed),
        )
    not_compared = [o for o in outcomes if o.status == "not_compared"]
    if len(not_compared) == len(outcomes):
        return ReferenceOfficialCheckOutcome(
            passed=None,
            status="not_compared",
            note="; ".join(o.note for o in not_compared if o.note),
            reason=REASON_NO_OFFICIAL_REFERENCE,
        )
    if not_compared:
        return ReferenceOfficialCheckOutcome(
            passed=True,
            status="partial",
            note="; ".join(o.note for o in not_compared if o.note),
            reason=REASON_NO_OFFICIAL_REFERENCE,
        )
    partial = [o for o in outcomes if o.status == "partial"]
    if partial:
        partial_reasons = tuple(dict.fromkeys(o.reason for o in partial if o.reason is not None))
        combined_reason = (
            BilingualText(
                de=" ".join(r.de for r in partial_reasons),
                en=" ".join(r.en for r in partial_reasons),
            )
            if partial_reasons
            else None
        )
        return ReferenceOfficialCheckOutcome(
            passed=True,
            status="partial",
            note="; ".join(o.note for o in partial if o.note),
            reason=combined_reason,
        )
    return ReferenceOfficialCheckOutcome(passed=True, status="passed", note=None, reason=None)


def _check_one_reference(
    ref_input: ReferenceTotalInput,
    catalogue: OfficialCatalogue,
    party_registry: PartyRegistry,
    official_files: Sequence[ReferenceTotalInput] = (),
) -> ReferenceOfficialCheckOutcome | None:
    reg = party_registry.for_election(
        ref_input.election_kind,
        state_prefix=ref_input.area.prefix,
        election_date=ref_input.election_date,
    )
    structural_notes, duplicates = _structural_notes_for(ref_input, reg)
    structural_note: str | None = "; ".join(structural_notes) if structural_notes else None

    if official_files:
        file_outcomes = [
            _check_against_official_reference(
                ref_input,
                off_ref,
                reg,
                structural_notes=structural_notes,
                ref_duplicates=duplicates,
            )
            for off_ref in official_files
        ]
        return _combine_outcomes(file_outcomes)

    expected_list = _expected_for_reference(ref_input, catalogue)
    if not expected_list:
        if structural_note is not None:
            return ReferenceOfficialCheckOutcome(
                passed=False,
                status="failed",
                note=structural_note,
                has_non_diff_failure=True,
            )
        if ref_input.is_official_total:
            return None
        return ReferenceOfficialCheckOutcome(
            passed=None,
            status="not_compared",
            note=(
                f"No published official overall result on file for {ref_input.election_kind} "
                f"{ref_input.election_date.year} in {ref_input.area.key}"
            ),
            reason=REASON_NO_OFFICIAL_REFERENCE,
        )

    mismatches: list[str] = list(structural_notes)
    sources_used: list[str] = []
    multi = len(expected_list) > 1
    for expected in expected_list:
        src_lbl = expected.source_label()
        if src_lbl not in sources_used:
            sources_used.append(src_lbl)
        ck_prefix = f"{expected.contest_kind}: " if multi else ""
        contest = next(
            (c for c in ref_input.contests if c.contest_kind == expected.contest_kind), None
        )
        if contest is None:
            mismatches.append(
                f"Reference total for {ref_input.area.key} missing contest "
                f"{expected.contest_kind!r}"
            )
            continue
        all_basis = contest.by_basis("all")
        if all_basis is None or all_basis.districts == 0:
            mismatches.append(
                f"Reference total for {ref_input.area.key} missing 'all' basis for "
                f"{expected.contest_kind!r}"
            )
            continue

        for fname in ("entitled", "voters", "invalid", "valid"):
            got = getattr(all_basis, fname)
            want = getattr(expected, fname)
            if got != want:
                mismatches.append(f"{ck_prefix}{fname}: got {got}, official {want}")

        got_by_party, indep_total = _collect_basis_votes(all_basis, reg, duplicates)

        all_party_keys = sorted(
            set(expected.votes_by_party) | {k for k, v in got_by_party.items() if v != 0}
        )
        for pkey in all_party_keys:
            want_v = expected.votes_by_party.get(pkey)
            got_v = got_by_party.get(pkey)
            if got_v != want_v:
                mismatches.append(f"{ck_prefix}party {pkey}: got {got_v}, official {want_v}")

        if expected.independent_votes is not None and indep_total != expected.independent_votes:
            mismatches.append(
                f"{ck_prefix}independent: got {indep_total}, official {expected.independent_votes}"
            )

    if mismatches:
        src_summary = "; ".join(sources_used)
        return ReferenceOfficialCheckOutcome(
            passed=False,
            status="failed",
            note="; ".join(mismatches) + f" (official source: {src_summary})",
        )
    return ReferenceOfficialCheckOutcome(passed=True, status="passed", note=None, reason=None)


def evaluate_reference_official_totals(
    references: Sequence[ReferenceTotalInput],
    *,
    party_registry: PartyRegistry | None = None,
    official_totals: OfficialCatalogue | None = None,
    official_references: Sequence[ReferenceTotalInput] = (),
) -> ReferenceOfficialCheckOutcome | None:
    """Evaluate all reference totals attached to one election as one check outcome."""
    if not references:
        return None
    catalogue: OfficialCatalogue = (
        load_official_totals() if official_totals is None else official_totals
    )
    reg = load_party_registry() if party_registry is None else party_registry
    official_by_area: dict[str, list[ReferenceTotalInput]] = {}
    for off_ref in official_references:
        official_by_area.setdefault(off_ref.area.key, []).append(off_ref)
    outcomes = [
        outcome
        for ref in references
        if (
            outcome := _check_one_reference(
                ref,
                catalogue,
                reg,
                official_files=official_by_area.get(ref.area.key, ()),
            )
        )
        is not None
    ]
    if not outcomes:
        return None
    return _combine_outcomes(outcomes)


__all__ = [
    "REASON_NO_OFFICIAL_REFERENCE",
    "REFERENCE_READ_ERROR_PREFIX",
    "ReferenceCheckStatus",
    "ReferenceOfficialCheckOutcome",
    "ReferenceOfficialDiff",
    "evaluate_reference_official_totals",
]
