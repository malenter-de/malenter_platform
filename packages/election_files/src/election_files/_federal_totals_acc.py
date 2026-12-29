"""Mutable basis accumulators and finalization helpers for ``federal_totals``."""

from __future__ import annotations

from dataclasses import dataclass, field

from election_files.area_totals import (
    AreaTotalsBasis,
    BasisOptionTotal,
    BasisTotals,
    ContestTotals,
)
from election_files.federal_columns import ContestColumns
from election_files.reading import Contest, ContestKind, ElectionFileError, Option, ReadingNote

# Maximum per-row and per-basis (ballot_box / postal) option-sum drift allowed
# when paired misprints cancel exactly to 0 in the aggregate ``all`` total.
MAX_COMPENSATING_BASIS_DRIFT = 1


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


def finalize_contest(
    ccols: ContestColumns,
    all_acc: ContestBucketAcc,
    bb: ContestBucketAcc,
    po: ContestBucketAcc,
    *,
    member_name: str,
    notes: list[ReadingNote],
) -> tuple[Contest, ContestTotals]:
    """Emit remapped ``Contest``, verified ``ContestTotals`` and diagnostic notes."""
    matched_any = all_acc.districts > 0
    kept_options: list[Option] = []
    kept_indices: list[int] = []

    for idx, ocol in enumerate(ccols.options):
        all_opt = all_acc.options[idx]
        seen = all_opt.seen_non_null
        missing = all_opt.missing_count > 0
        if matched_any and not seen and not missing:
            notes.append(
                ReadingNote(
                    code="empty_option_column",
                    message=(
                        f"Heading {ocol.option.source_column!r} is empty in every matched row "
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
                kind=ocol.option.kind,
                printed_name=ocol.option.printed_name,
                printed_short=ocol.option.printed_short,
                source_column=ocol.option.source_column,
            )
        )
        if all_opt.verified_zero_count > 0:
            notes.append(
                ReadingNote(
                    code="empty_option_cell_verified_zero",
                    message=(
                        f"{ccols.kind} option {ocol.option.source_column!r} was left blank in "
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
                        f"{ccols.kind} option {ocol.option.source_column!r} was omitted in "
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
                        f"{ccols.kind} turnout field {fname!r} was omitted in "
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
    check_all_equals_parts(ccols.kind, all_totals, bb_totals, po_totals)
    if all_acc.complete_row_sum_diff != 0:
        raise ElectionFileError(
            f"Option votes sum differs from printed valid by {all_acc.complete_row_sum_diff:+d} "
            f"({ccols.kind}, {member_name})"
        )
    for basis_name, b_acc in (("ballot_box", bb), ("postal", po)):
        if abs(b_acc.complete_row_sum_diff) > MAX_COMPENSATING_BASIS_DRIFT:
            raise ElectionFileError(
                f"Option votes sum in {basis_name} differs from printed valid by "
                f"{b_acc.complete_row_sum_diff:+d} ({ccols.kind}, {member_name})"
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
                f"({ccols.kind}, {member_name})"
            )

    contest = Contest(kind=ccols.kind, position=ccols.position, options=tuple(kept_options))
    return contest, ContestTotals(
        contest_kind=ccols.kind,
        contest_position=ccols.position,
        bases=(all_totals, bb_totals, po_totals),
    )
