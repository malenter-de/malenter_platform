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
    """Mutable accumulator for one contest inside one basis (``ballot_box`` or ``postal``)."""

    districts: int
    entitled: TurnoutFieldAcc
    entitled_with_card: TurnoutFieldAcc
    voters: TurnoutFieldAcc
    voters_with_card: TurnoutFieldAcc
    invalid: TurnoutFieldAcc
    valid: TurnoutFieldAcc
    options: list[OptionAcc] = field(default_factory=list)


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
    bb: ContestBucketAcc,
    po: ContestBucketAcc,
    *,
    member_name: str,
    notes: list[ReadingNote],
) -> tuple[Contest, ContestTotals]:
    """Emit remapped ``Contest``, verified ``ContestTotals`` and diagnostic notes."""
    matched_any = (bb.districts + po.districts) > 0
    kept_options: list[Option] = []
    kept_indices: list[int] = []

    for idx, ocol in enumerate(ccols.options):
        bb_opt, po_opt = bb.options[idx], po.options[idx]
        seen = bb_opt.seen_non_null or po_opt.seen_non_null
        missing = bb_opt.missing_count > 0 or po_opt.missing_count > 0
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
        vz_total = bb_opt.verified_zero_count + po_opt.verified_zero_count
        if vz_total > 0:
            notes.append(
                ReadingNote(
                    code="empty_option_cell_verified_zero",
                    message=(
                        f"{ccols.kind} option {ocol.option.source_column!r} was left blank in "
                        f"{vz_total} row(s) where remaining non-negative options summed to valid "
                        "(counted as 0)"
                    ),
                    source_ref=bb_opt.first_verified_zero_ref or po_opt.first_verified_zero_ref,
                )
            )
        miss_total = bb_opt.missing_count + po_opt.missing_count
        if miss_total > 0:
            notes.append(
                ReadingNote(
                    code="missing_option_votes",
                    message=(
                        f"{ccols.kind} option {ocol.option.source_column!r} was omitted in "
                        f"{miss_total} row(s) without options summing to valid; total is null"
                    ),
                    source_ref=bb_opt.first_missing_ref or po_opt.first_missing_ref,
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
        bb_acc: TurnoutFieldAcc = getattr(bb, fname)
        po_acc: TurnoutFieldAcc = getattr(po, fname)
        miss = bb_acc.missing_count + po_acc.missing_count
        if miss > 0:
            notes.append(
                ReadingNote(
                    code="missing_turnout_figure",
                    message=(
                        f"{ccols.kind} turnout field {fname!r} was omitted in {miss} row(s); "
                        "affected totals are null"
                    ),
                    source_ref=bb_acc.first_missing_ref or po_acc.first_missing_ref,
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

    bb_totals = _build_single_basis("ballot_box", bb)
    po_totals = _build_single_basis("postal", po)
    all_totals = BasisTotals(
        basis="all",
        districts=bb_totals.districts + po_totals.districts,
        entitled=combine_optional_int(
            bb_totals.entitled,
            po_totals.entitled,
            first_districts=bb_totals.districts,
            second_districts=po_totals.districts,
        ),
        entitled_with_card=combine_optional_int(
            bb_totals.entitled_with_card,
            po_totals.entitled_with_card,
            first_districts=bb_totals.districts,
            second_districts=po_totals.districts,
        ),
        voters=combine_optional_int(
            bb_totals.voters,
            po_totals.voters,
            first_districts=bb_totals.districts,
            second_districts=po_totals.districts,
        ),
        voters_with_card=combine_optional_int(
            bb_totals.voters_with_card,
            po_totals.voters_with_card,
            first_districts=bb_totals.districts,
            second_districts=po_totals.districts,
        ),
        invalid=combine_optional_int(
            bb_totals.invalid,
            po_totals.invalid,
            first_districts=bb_totals.districts,
            second_districts=po_totals.districts,
        ),
        valid=combine_optional_int(
            bb_totals.valid,
            po_totals.valid,
            first_districts=bb_totals.districts,
            second_districts=po_totals.districts,
        ),
        votes=tuple(
            BasisOptionTotal(
                option_position=new_pos,
                votes=combine_optional_int(
                    bb_totals.votes[new_pos - 1].votes,
                    po_totals.votes[new_pos - 1].votes,
                    first_districts=bb_totals.districts,
                    second_districts=po_totals.districts,
                ),
            )
            for new_pos in range(1, len(kept_indices) + 1)
        ),
    )
    check_all_equals_parts(ccols.kind, all_totals, bb_totals, po_totals)

    contest = Contest(kind=ccols.kind, position=ccols.position, options=tuple(kept_options))
    return contest, ContestTotals(
        contest_kind=ccols.kind,
        contest_position=ccols.position,
        bases=(all_totals, bb_totals, po_totals),
    )
