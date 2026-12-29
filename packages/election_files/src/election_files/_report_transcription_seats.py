"""Seat-table validation and proven-zero direct-seat derivation for printed-report transcriptions.

Kept separate from :mod:`election_files._report_transcription_checks` so both
modules stay compact and well below the 600-line ceiling. Knows no
municipality, state, year, or party.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from election_files._report_transcription_checks import (
    HeadingSpec,
    opt_nonneg_int,
    req_mapping,
)
from election_files.reading import ElectionFileError, OptionSeat, SeatAllocation


def validate_seat_row(
    row: Mapping[str, Any],
    headings: Sequence[HeadingSpec],
    *,
    remarks: Sequence[str] = (),
    ctx: str,
) -> SeatAllocation:
    """Validate printed seat totals, direct seats, and remarks for missing direct-seat figures."""
    seats_raw = req_mapping(row.get("seats"), ctx=f"{ctx}.seats")
    heading_cols = [h.column for h in headings]
    if list(seats_raw.keys()) != heading_cols:
        raise ElectionFileError(f"{ctx}.seats: keys must match headings in exact printed order")

    direct_raw = row.get("direct_seats")
    direct_map: Mapping[str, Any] | None = None
    if direct_raw is not None:
        direct_map = req_mapping(direct_raw, ctx=f"{ctx}.direct_seats")
        if list(direct_map.keys()) != heading_cols:
            raise ElectionFileError(
                f"{ctx}.direct_seats: keys must match headings in exact printed order"
            )

    seats_total: int | None = None
    direct_total: int | None = None
    opt_seats: list[OptionSeat] = []
    opt_sum = 0
    direct_sum = 0
    opt_pos = 0

    for h in headings:
        s_val = opt_nonneg_int(seats_raw[h.column], ctx=f"{ctx}.seats[{h.column!r}]")
        d_val = (
            opt_nonneg_int(direct_map[h.column], ctx=f"{ctx}.direct_seats[{h.column!r}]")
            if direct_map is not None
            else None
        )
        if h.role == "seats_total":
            if seats_total is not None:
                raise ElectionFileError(f"{ctx}: duplicate seats_total column")
            seats_total = s_val
            direct_total = d_val
            if direct_map is not None and direct_total is None and not remarks:
                raise ElectionFileError(
                    f"{ctx}: null direct_seats total on {h.column!r} requires a non-empty remark"
                )
        elif h.role == "seats_option":
            opt_pos += 1
            if s_val is not None:
                opt_sum += s_val
                if direct_map is not None and d_val is None and not remarks:
                    raise ElectionFileError(
                        f"{ctx}: null direct_seats on {h.column!r} requires a non-empty remark"
                    )
            if d_val is not None:
                direct_sum += d_val
            if s_val is not None and d_val is not None and d_val > s_val:
                raise ElectionFileError(
                    f"{ctx}: direct_seats ({d_val}) exceeds seats ({s_val}) on {h.column!r}"
                )
            if s_val is not None or d_val is not None:
                opt_seats.append(
                    OptionSeat(option_position=opt_pos, seats=s_val, direct_seats=d_val)
                )
        else:
            raise ElectionFileError(f"{ctx}: unexpected vote role {h.role!r} in seat row")

    if seats_total is None or seats_total < 1:
        raise ElectionFileError(f"{ctx}: seats_total must be a positive integer")
    if opt_sum != seats_total:
        raise ElectionFileError(
            f"{ctx}: option seats sum to {opt_sum}, printed seats_total is {seats_total}"
        )
    if direct_total is not None and direct_sum != direct_total:
        raise ElectionFileError(
            f"{ctx}: direct seats sum to {direct_sum}, printed direct_seats total is {direct_total}"
        )
    return SeatAllocation(awarded=seats_total, regular=None, options=tuple(opt_seats))
