"""Cross-check of summed reference totals against published official overall figures.

Knows no municipality, state, year, or party in code; expected official figures
are loaded from package data (``data/official_national_totals.toml``) or passed
in by tests.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from election_files import ElectionKind
from wahlen.model import BilingualText
from wahlen.parties import PartyRegistry, load_party_registry
from wahlen.references import (
    OfficialExpectedTotal,
    ReferenceTotalInput,
    load_official_national_totals,
    resolve_reference_option_key,
)

ReferenceCheckStatus = Literal["passed", "partial", "failed", "not_compared"]

REFERENCE_READ_ERROR_PREFIX = "Reference file could not be read completely: "

REASON_NO_OFFICIAL_REFERENCE = BilingualText(
    de="Kein amtliches Gesamtergebnis zum Abgleich hinterlegt.",
    en="No published official overall result on file for cross-check.",
)


@dataclass(frozen=True)
class ReferenceOfficialCheckOutcome:
    """Result of cross-checking one election's reference totals against official figures."""

    passed: bool | None
    status: ReferenceCheckStatus
    note: str | None = None
    reason: BilingualText | None = None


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


def _check_one_reference(
    ref_input: ReferenceTotalInput,
    catalogue: Mapping[tuple[str, ElectionKind, int], OfficialExpectedTotal],
    party_registry: PartyRegistry,
) -> ReferenceOfficialCheckOutcome:
    reg = party_registry.for_election(
        ref_input.election_kind,
        state_prefix=ref_input.area.prefix,
        election_date=ref_input.election_date,
    )
    file_label = ref_input.filename or ref_input.source_key
    structural_notes: list[str] = []

    unmapped = _collect_unmapped_with_votes(ref_input, reg)
    if unmapped:
        labels_str = ", ".join(repr(lbl) for lbl in unmapped)
        structural_notes.append(
            f"unmapped reference option(s) {labels_str} in file {file_label!r} "
            f"for {ref_input.area.name.en} ({ref_input.area.key})"
        )

    duplicates = _collect_duplicate_party_mappings(ref_input, reg)
    if duplicates:
        dup_str = ", ".join(
            f"{pkey} ({', '.join(repr(lbl) for lbl in labels)})"
            for pkey, labels in duplicates.items()
        )
        structural_notes.append(
            f"duplicate reference option(s) mapping to one party: {dup_str} "
            f"in file {file_label!r} for {ref_input.area.name.en} ({ref_input.area.key})"
        )

    structural_note: str | None = "; ".join(structural_notes) if structural_notes else None

    expected = catalogue.get(
        (ref_input.area.key, ref_input.election_kind, ref_input.election_date.year)
    )
    if expected is None:
        if structural_note is not None:
            return ReferenceOfficialCheckOutcome(
                passed=False,
                status="failed",
                note=structural_note,
            )
        return ReferenceOfficialCheckOutcome(
            passed=None,
            status="not_compared",
            note=(
                f"No published official overall result on file for {ref_input.election_kind} "
                f"{ref_input.election_date.year} in {ref_input.area.key}"
            ),
            reason=REASON_NO_OFFICIAL_REFERENCE,
        )

    contest = next((c for c in ref_input.contests if c.contest_kind == expected.contest_kind), None)
    if contest is None:
        msg = (
            f"Reference total for {ref_input.area.key} missing contest "
            f"{expected.contest_kind!r} (official source: {expected.official_url})"
        )
        if structural_note is not None:
            msg = f"{structural_note}; {msg}"
        return ReferenceOfficialCheckOutcome(passed=False, status="failed", note=msg)
    all_basis = contest.by_basis("all")
    if all_basis is None:
        msg = (
            f"Reference total for {ref_input.area.key} missing 'all' basis for "
            f"{expected.contest_kind!r} (official source: {expected.official_url})"
        )
        if structural_note is not None:
            msg = f"{structural_note}; {msg}"
        return ReferenceOfficialCheckOutcome(passed=False, status="failed", note=msg)

    mismatches: list[str] = list(structural_notes)
    for fname in ("entitled", "voters", "invalid", "valid"):
        got = getattr(all_basis, fname)
        want = getattr(expected, fname)
        if got != want:
            mismatches.append(f"{fname}: got {got}, official {want}")

    got_by_party: dict[str, int | None] = {}
    for opt in all_basis.options:
        pkey, _mapped = resolve_reference_option_key(opt, reg)
        if pkey is None or pkey in duplicates:
            continue
        if opt.votes == 0 and pkey in got_by_party:
            continue
        if pkey not in got_by_party or got_by_party[pkey] == 0:
            got_by_party[pkey] = opt.votes

    all_party_keys = sorted(
        set(expected.votes_by_party) | {k for k, v in got_by_party.items() if v != 0}
    )
    for pkey in all_party_keys:
        want_v = expected.votes_by_party.get(pkey)
        got_v = got_by_party.get(pkey)
        if got_v != want_v:
            mismatches.append(f"party {pkey}: got {got_v}, official {want_v}")

    if mismatches:
        return ReferenceOfficialCheckOutcome(
            passed=False,
            status="failed",
            note="; ".join(mismatches) + f" (official source: {expected.official_url})",
        )
    return ReferenceOfficialCheckOutcome(passed=True, status="passed", note=None, reason=None)


def evaluate_reference_official_totals(
    references: Sequence[ReferenceTotalInput],
    *,
    party_registry: PartyRegistry | None = None,
    official_totals: Mapping[tuple[str, ElectionKind, int], OfficialExpectedTotal] | None = None,
) -> ReferenceOfficialCheckOutcome | None:
    """Evaluate all reference totals attached to one election as one check outcome."""
    if not references:
        return None
    catalogue = load_official_national_totals() if official_totals is None else official_totals
    reg = load_party_registry() if party_registry is None else party_registry
    outcomes = [_check_one_reference(ref, catalogue, reg) for ref in references]
    if len(outcomes) == 1:
        return outcomes[0]

    failed = [o for o in outcomes if o.status == "failed"]
    if failed:
        return ReferenceOfficialCheckOutcome(
            passed=False,
            status="failed",
            note="; ".join(o.note for o in failed if o.note),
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
    return ReferenceOfficialCheckOutcome(passed=True, status="passed", note=None, reason=None)


__all__ = [
    "REASON_NO_OFFICIAL_REFERENCE",
    "REFERENCE_READ_ERROR_PREFIX",
    "ReferenceCheckStatus",
    "ReferenceOfficialCheckOutcome",
    "evaluate_reference_official_totals",
]
