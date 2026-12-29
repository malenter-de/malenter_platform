"""Shared basis accumulators, prefix filters and contest finalizers for ``AreaTotals``.

Used by both :mod:`election_files.federal_totals` and
:mod:`election_files.state_totals` so missing-cell handling, row-sum checks,
basis splitting and ``all == ballot_box + postal`` verification exist in one
place only. Knows no municipality, state, year, or party.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from election_files.area_totals import (
    AreaTotalsBasis,
    BasisOptionTotal,
    BasisTotals,
    ContestTotals,
)
from election_files.reading import Contest, ContestKind, ElectionFileError, Option, ReadingNote

# Maximum per-row and per-basis (ballot_box / postal) option-sum drift allowed
# when paired misprints cancel exactly to 0 in the aggregate ``all`` total.
MAX_COMPENSATING_BASIS_DRIFT = 1

_PREFIX_RE = re.compile(r"^[0-9]{1,12}$")


def validate_prefix(area_key_prefix: str | None) -> str | None:
    """Validate an optional 1–12 digit ``area_key_prefix``."""
    if area_key_prefix is None:
        return None
    cleaned = area_key_prefix.strip()
    if not _PREFIX_RE.fullmatch(cleaned):
        raise ElectionFileError(
            f"area_key_prefix must be 1 to 12 ASCII digits, got {area_key_prefix!r}"
        )
    return cleaned


def row_matches_prefix(ags: str, area_key: str, prefix: str | None) -> bool:
    """Return whether ``(ags, area_key)`` matches ``prefix`` without suffix collisions."""
    if prefix is None:
        return True
    if len(prefix) <= 5:
        return ags.startswith(prefix)
    if len(prefix) == 8:
        return ags == prefix
    if len(prefix) < 8:
        return ags.startswith(prefix)
    return area_key.startswith(prefix)


@dataclass
class TurnoutFieldAcc:
    """Mutable accumulator for one turnout field across one basis bucket."""

    present_in_header: bool
    total: int = 0
    missing_count: int = 0
    first_missing_ref: str | None = None

    def add(self, value: int | None, source_ref: str) -> None:
        if not self.present_in_header:
            return
        if value is None:
            self.missing_count += 1
            if self.first_missing_ref is None:
                self.first_missing_ref = source_ref
        else:
            self.total += value

    def result(self, *, matched_any: bool) -> int | None:
        if not self.present_in_header or not matched_any or self.missing_count > 0:
            return None
        return self.total


@dataclass
class OptionAcc:
    """Mutable accumulator for one option column across one basis bucket."""

    total: int = 0
    seen_non_null: bool = False
    missing_count: int = 0
    first_missing_ref: str | None = None
    verified_zero_count: int = 0
    first_verified_zero_ref: str | None = None

    def add_present(self, value: int) -> None:
        self.seen_non_null = True
        self.total += value

    def add_verified_zero(self, source_ref: str) -> None:
        self.verified_zero_count += 1
        if self.first_verified_zero_ref is None:
            self.first_verified_zero_ref = source_ref

    def add_missing(self, source_ref: str) -> None:
        self.missing_count += 1
        if self.first_missing_ref is None:
            self.first_missing_ref = source_ref


@dataclass
class ContestBucketAcc:
    """Mutable accumulator for one contest inside one basis (``all``, ``ballot_box``, ``postal``)."""

    districts: int
    entitled: TurnoutFieldAcc
    entitled_with_card: TurnoutFieldAcc
    voters: TurnoutFieldAcc
    voters_with_card: TurnoutFieldAcc
    invalid: TurnoutFieldAcc
    valid: TurnoutFieldAcc
    options: list[OptionAcc] = field(default_factory=list)
    complete_row_sum_diff: int = 0


def make_bucket(
    *,
    has_entitled_with_card: bool,
    has_voters_with_card: bool,
    has_invalid: bool,
    option_count: int,
) -> ContestBucketAcc:
    """Create a zeroed :class:`ContestBucketAcc` for one contest and basis."""
    return ContestBucketAcc(
        districts=0,
        entitled=TurnoutFieldAcc(True),
        entitled_with_card=TurnoutFieldAcc(has_entitled_with_card),
        voters=TurnoutFieldAcc(True),
        voters_with_card=TurnoutFieldAcc(has_voters_with_card),
        invalid=TurnoutFieldAcc(has_invalid),
        valid=TurnoutFieldAcc(True),
        options=[OptionAcc() for _ in range(option_count)],
    )


def accumulate_contest_row(
    *,
    buckets: Sequence[ContestBucketAcc],
    contest_kind: ContestKind,
    entitled: int | None,
    entitled_with_card: int | None,
    voters: int | None,
    voters_with_card: int | None,
    invalid: int | None,
    valid: int | None,
    option_values: Sequence[int | None],
    option_columns: Sequence[str],
    source_ref: str,
    notes: list[ReadingNote],
) -> None:
    """Accumulate one parsed district row into ``buckets`` with strict missing/sum checks."""
    if (
        voters is not None
        and invalid is not None
        and valid is not None
        and invalid + valid != voters
    ):
        b_diff = (invalid + valid) - voters
        notes.append(
            ReadingNote(
                code="ballots_voters_mismatch",
                message=(
                    f"Invalid ({invalid}) + valid ({valid}) = {invalid + valid} "
                    f"differs from voters ({voters}) by {b_diff:+d} ({contest_kind})"
                ),
                source_ref=source_ref,
            )
        )

    for acc in buckets:
        acc.districts += 1
        acc.entitled.add(entitled, source_ref)
        acc.entitled_with_card.add(entitled_with_card, source_ref)
        acc.voters.add(voters, source_ref)
        acc.voters_with_card.add(voters_with_card, source_ref)
        acc.invalid.add(invalid, source_ref)
        acc.valid.add(valid, source_ref)

    present_sum = 0
    has_negative = False
    empty_opt_indices: list[int] = []
    for o_idx, parsed in enumerate(option_values):
        if parsed is None:
            empty_opt_indices.append(o_idx)
        else:
            if parsed < 0:
                has_negative = True
                notes.append(
                    ReadingNote(
                        code="negative_vote_count",
                        message=(
                            f"Source printed negative vote count {parsed} in column "
                            f"{option_columns[o_idx]!r}"
                        ),
                        source_ref=source_ref,
                    )
                )
            present_sum += parsed
            for acc in buckets:
                acc.options[o_idx].add_present(parsed)

    if valid is not None:
        if not empty_opt_indices:
            diff = present_sum - valid
            if diff != 0:
                if abs(diff) > MAX_COMPENSATING_BASIS_DRIFT:
                    raise ElectionFileError(
                        f"Option votes sum to {present_sum}, printed valid is {valid} "
                        f"({contest_kind}, {source_ref})"
                    )
                for acc in buckets:
                    acc.complete_row_sum_diff += diff
                notes.append(
                    ReadingNote(
                        code="votes_sum_mismatch",
                        message=(
                            f"Option votes sum to {present_sum}, printed valid is {valid} "
                            f"({contest_kind})"
                        ),
                        source_ref=source_ref,
                    )
                )
        elif not has_negative and present_sum == valid:
            for o_idx in empty_opt_indices:
                for acc in buckets:
                    acc.options[o_idx].add_verified_zero(source_ref)
        elif not has_negative and present_sum > valid:
            raise ElectionFileError(
                f"Present option votes sum to {present_sum}, exceeding printed valid "
                f"{valid} ({contest_kind}, {source_ref})"
            )
        else:
            for o_idx in empty_opt_indices:
                for acc in buckets:
                    acc.options[o_idx].add_missing(source_ref)
    else:
        for o_idx in empty_opt_indices:
            for acc in buckets:
                acc.options[o_idx].add_missing(source_ref)


def combine_optional_int(
    first: int | None,
    second: int | None,
    *,
    first_districts: int,
    second_districts: int,
) -> int | None:
    """Combine ballot-box and postal counts into ``all``; any missing figure stays ``None``."""
    if first_districts == 0 and second_districts == 0:
        return None
    if first_districts == 0:
        return second
    if second_districts == 0:
        return first
    if first is None or second is None:
        return None
    return first + second


def check_all_equals_parts(
    contest_kind: ContestKind,
    all_totals: BasisTotals,
    bb_totals: BasisTotals,
    po_totals: BasisTotals,
) -> None:
    """Verify ``all == ballot_box + postal`` on every field before returning."""
    if all_totals.districts != bb_totals.districts + po_totals.districts:
        raise ElectionFileError(
            f"{contest_kind}: district count mismatch "
            f"(all={all_totals.districts} != ballot_box={bb_totals.districts} + postal={po_totals.districts})"
        )
    for field_name in (
        "entitled",
        "entitled_with_card",
        "voters",
        "voters_with_card",
        "invalid",
        "valid",
    ):
        a_val = getattr(all_totals, field_name)
        b_val = getattr(bb_totals, field_name)
        p_val = getattr(po_totals, field_name)
        expected = combine_optional_int(
            b_val,
            p_val,
            first_districts=bb_totals.districts,
            second_districts=po_totals.districts,
        )
        if a_val != expected:
            raise ElectionFileError(
                f"{contest_kind}.{field_name}: all={a_val} does not equal "
                f"ballot_box ({b_val}) + postal ({p_val})"
            )
    bb_map = {v.option_position: v.votes for v in bb_totals.votes}
    po_map = {v.option_position: v.votes for v in po_totals.votes}
    for v_all in all_totals.votes:
        pos = v_all.option_position
        expected = combine_optional_int(
            bb_map.get(pos),
            po_map.get(pos),
            first_districts=bb_totals.districts,
            second_districts=po_totals.districts,
        )
        if v_all.votes != expected:
            raise ElectionFileError(
                f"{contest_kind}.option[{pos}]: all={v_all.votes} does not equal "
                f"ballot_box ({bb_map.get(pos)}) + postal ({po_map.get(pos)})"
            )


def drop_basis_split(ct: ContestTotals) -> ContestTotals:
    """Keep ``all`` totals while omitting ``ballot_box`` and ``postal`` splits."""
    all_b = ct.by_basis("all")
    empty_votes = tuple(
        BasisOptionTotal(option_position=v.option_position, votes=None) for v in all_b.votes
    )
    return ContestTotals(
        contest_kind=ct.contest_kind,
        contest_position=ct.contest_position,
        bases=(
            all_b,
            BasisTotals(
                basis="ballot_box",
                districts=0,
                entitled=None,
                entitled_with_card=None,
                voters=None,
                voters_with_card=None,
                invalid=None,
                valid=None,
                votes=empty_votes,
            ),
            BasisTotals(
                basis="postal",
                districts=0,
                entitled=None,
                entitled_with_card=None,
                voters=None,
                voters_with_card=None,
                invalid=None,
                valid=None,
                votes=empty_votes,
            ),
        ),
    )


def finalize_contest_totals(
    *,
    kind: ContestKind,
    position: int,
    options: Sequence[Option],
    all_acc: ContestBucketAcc,
    bb: ContestBucketAcc,
    po: ContestBucketAcc,
    member_name: str,
    notes: list[ReadingNote],
    split_by_basis: bool = True,
) -> tuple[Contest, ContestTotals]:
    """Emit remapped ``Contest``, verified ``ContestTotals`` and diagnostic notes."""
    matched_any = all_acc.districts > 0
    kept_options: list[Option] = []
    kept_indices: list[int] = []

    for idx, opt in enumerate(options):
        all_opt = all_acc.options[idx]
        seen = all_opt.seen_non_null
        missing = all_opt.missing_count > 0
        if matched_any and not seen and not missing:
            notes.append(
                ReadingNote(
                    code="empty_option_column",
                    message=(
                        f"Heading {opt.source_column!r} is empty in every matched row "
                        "and omitted from options"
                    ),
                    source_ref=member_name,
                )
            )
            continue
        new_pos = len(kept_options) + 1
        kept_indices.append(idx)
        kept_options.append(
            Option(
                position=new_pos,
                kind=opt.kind,
                printed_name=opt.printed_name,
                printed_short=opt.printed_short,
                source_column=opt.source_column,
            )
        )
        if all_opt.verified_zero_count > 0:
            notes.append(
                ReadingNote(
                    code="empty_option_cell_verified_zero",
                    message=(
                        f"{kind} option {opt.source_column!r} was left blank in "
                        f"{all_opt.verified_zero_count} row(s) where remaining non-negative "
                        "options summed to valid (counted as 0)"
                    ),
                    source_ref=all_opt.first_verified_zero_ref,
                )
            )
        if all_opt.missing_count > 0:
            notes.append(
                ReadingNote(
                    code="missing_option_votes",
                    message=(
                        f"{kind} option {opt.source_column!r} was omitted in "
                        f"{all_opt.missing_count} row(s) without options summing to valid; "
                        "total is null"
                    ),
                    source_ref=all_opt.first_missing_ref,
                )
            )

    for fname in (
        "entitled",
        "entitled_with_card",
        "voters",
        "voters_with_card",
        "invalid",
        "valid",
    ):
        all_field: TurnoutFieldAcc = getattr(all_acc, fname)
        if all_field.missing_count > 0:
            notes.append(
                ReadingNote(
                    code="missing_turnout_figure",
                    message=(
                        f"{kind} turnout field {fname!r} was omitted in "
                        f"{all_field.missing_count} row(s); affected totals are null"
                    ),
                    source_ref=all_field.first_missing_ref,
                )
            )

    def _build_single_basis(basis: AreaTotalsBasis, acc: ContestBucketAcc) -> BasisTotals:
        has_rows = acc.districts > 0
        votes = tuple(
            BasisOptionTotal(
                option_position=new_pos,
                votes=(
                    None
                    if (not has_rows or acc.options[orig_idx].missing_count > 0)
                    else acc.options[orig_idx].total
                ),
            )
            for new_pos, orig_idx in enumerate(kept_indices, start=1)
        )
        return BasisTotals(
            basis=basis,
            districts=acc.districts,
            entitled=acc.entitled.result(matched_any=has_rows),
            entitled_with_card=acc.entitled_with_card.result(matched_any=has_rows),
            voters=acc.voters.result(matched_any=has_rows),
            voters_with_card=acc.voters_with_card.result(matched_any=has_rows),
            invalid=acc.invalid.result(matched_any=has_rows),
            valid=acc.valid.result(matched_any=has_rows),
            votes=votes,
        )

    all_totals = _build_single_basis("all", all_acc)
    bb_totals = _build_single_basis("ballot_box", bb)
    po_totals = _build_single_basis("postal", po)
    if split_by_basis:
        check_all_equals_parts(kind, all_totals, bb_totals, po_totals)
    if all_acc.complete_row_sum_diff != 0:
        raise ElectionFileError(
            f"Option votes sum differs from printed valid by {all_acc.complete_row_sum_diff:+d} "
            f"({kind}, {member_name})"
        )
    if split_by_basis:
        for basis_name, b_acc in (("ballot_box", bb), ("postal", po)):
            if abs(b_acc.complete_row_sum_diff) > MAX_COMPENSATING_BASIS_DRIFT:
                raise ElectionFileError(
                    f"Option votes sum in {basis_name} differs from printed valid by "
                    f"{b_acc.complete_row_sum_diff:+d} ({kind}, {member_name})"
                )
    if (
        all_totals.districts > 0
        and all_totals.valid is not None
        and all(v.votes is not None for v in all_totals.votes)
    ):
        opt_sum = sum(v.votes for v in all_totals.votes if v.votes is not None)
        if opt_sum != all_totals.valid:
            raise ElectionFileError(
                f"Option votes sum to {opt_sum}, printed valid is {all_totals.valid} "
                f"({kind}, {member_name})"
            )

    contest = Contest(kind=kind, position=position, options=tuple(kept_options))
    ct = ContestTotals(
        contest_kind=kind,
        contest_position=position,
        bases=(all_totals, bb_totals, po_totals),
    )
    if not split_by_basis:
        ct = drop_basis_split(ct)
    return contest, ct


def sub_state_coverage_note(
    *,
    matched_rows: int,
    prefix: str | None,
    distinct_counties: set[str],
    distinct_municipalities: set[str],
    source_ref: str,
) -> ReadingNote | None:
    """Return a ``sub_state_coverage_only`` note when a state-reader file covers one area only."""
    if matched_rows == 0 or (prefix is not None and len(prefix) > 2):
        return None
    if len(distinct_municipalities) == 1:
        only_muni = next(iter(distinct_municipalities))
        return ReadingNote(
            code="sub_state_coverage_only",
            message=(
                f"File covers one municipality only ({only_muni}); statewide area totals omitted"
            ),
            source_ref=source_ref,
        )
    if len(distinct_counties) == 1:
        only_county = next(iter(distinct_counties))
        return ReadingNote(
            code="sub_state_coverage_only",
            message=(f"File covers one county only ({only_county}); statewide area totals omitted"),
            source_ref=source_ref,
        )
    return None


def basis_split_note(
    *,
    saw_postal_row: bool,
    saw_included_bb: bool,
    source_ref: str,
) -> ReadingNote:
    """Return a diagnostic note explaining why ballot_box and postal totals were omitted."""
    if saw_postal_row:
        return ReadingNote(
            code="mixed_postal_basis",
            message=(
                "File mixes polling districts with included or unstated postal votes and "
                "separate postal districts; ballot_box and postal totals omitted"
            ),
            source_ref=source_ref,
        )
    if saw_included_bb:
        return ReadingNote(
            code="postal_included_in_ballot_boxes",
            message=(
                "File counts postal votes inside polling districts without separate postal "
                "districts; ballot_box and postal totals omitted"
            ),
            source_ref=source_ref,
        )
    return ReadingNote(
        code="unsplit_postal_basis",
        message=(
            "File does not state separate ballot-box and postal counting bases; "
            "ballot_box and postal totals omitted"
        ),
        source_ref=source_ref,
    )


def classify_ballot_box_split(
    *,
    has_separate_postal_unit: bool,
    has_postal_col: bool,
    voters_postal: int | None,
    entitled_with_card: int | None,
) -> str:
    """Return ``'separate'``, ``'included'``, or ``'unstated'`` for one non-postal row."""
    if has_separate_postal_unit:
        return "included" if (voters_postal or 0) > 0 else "separate"
    if has_postal_col and (
        (voters_postal or 0) > 0 or (voters_postal == 0 and entitled_with_card == 0)
    ):
        return "included"
    return "unstated"
