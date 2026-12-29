"""Compatibility wrapper re-exporting shared totals accumulators for ``federal_totals``."""

from __future__ import annotations

from election_files._totals_acc import (
    MAX_COMPENSATING_BASIS_DRIFT,
    ContestBucketAcc,
    OptionAcc,
    TurnoutFieldAcc,
    check_all_equals_parts,
    combine_optional_int,
    finalize_contest_totals,
    make_bucket,
)
from election_files.area_totals import ContestTotals
from election_files.federal_columns import ContestColumns
from election_files.reading import Contest, ReadingNote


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
    return finalize_contest_totals(
        kind=ccols.kind,
        position=ccols.position,
        options=tuple(ocol.option for ocol in ccols.options),
        all_acc=all_acc,
        bb=bb,
        po=po,
        member_name=member_name,
        notes=notes,
    )


__all__ = [
    "MAX_COMPENSATING_BASIS_DRIFT",
    "ContestBucketAcc",
    "OptionAcc",
    "TurnoutFieldAcc",
    "check_all_equals_parts",
    "combine_optional_int",
    "finalize_contest",
    "finalize_contest_totals",
    "make_bucket",
]
