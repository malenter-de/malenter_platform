"""Seat-allocation total builder for PC-Wahl JavaScript and HTML result files."""

from __future__ import annotations

from election_files.local_common import refusal
from election_files.pcwahl_extract import opt_bool_var, req_int_array
from election_files.pcwahl_tokenizer import ParsedAssignment
from election_files.reading import (
    ContestKind,
    OptionSeat,
    ReadingNote,
    SeatAllocation,
    Turnout,
    Unit,
    UnitContestResult,
)


def build_pcwahl_seat_totals(
    assigns: dict[str, ParsedAssignment],
    *,
    filename: str,
    panz: int,
    first_kind: ContestKind,
    supplied_key: str,
    gemeinde: str | None,
    is_multi_area: bool,
    area_name: str | None,
    notes: list[ReadingNote],
) -> tuple[Unit, ...]:
    """Return whole-election seat totals from ``sitze`` when present and applicable."""
    mitsitz = opt_bool_var(assigns, "mitsitz", filename=filename)
    if not ((not is_multi_area or area_name is None) and mitsitz and "sitze" in assigns):
        return ()
    sitze, sitze_line = req_int_array(assigns, "sitze", filename=filename)
    if len(sitze) < panz:
        raise refusal(
            "array_length_mismatch",
            f"{filename}:line {sitze_line}",
            f"sitze has {len(sitze)} entries, expected at least panz={panz}",
        )
    if any(sitze[j] < 0 for j in range(panz)):
        raise refusal(
            "negative_seat_count",
            f"{filename}:line {sitze_line}",
            "seat allocation counts must be >= 0",
        )
    seat_opts = tuple(OptionSeat(option_position=j + 1, seats=sitze[j]) for j in range(panz))
    seat_ref = f"{filename}:line {sitze_line}"
    notes.append(
        ReadingNote(
            code="postal_mode_unstated",
            message="Whole-election seat allocation carries no postal-vote coverage flag",
            source_ref=seat_ref,
        )
    )
    return (
        Unit(
            area_key=supplied_key,
            number="",
            printed_name=gemeinde,
            kind="total",
            postal_mode=None,
            source_ref=seat_ref,
            areas=(),
            contests=(
                UnitContestResult(
                    contest_kind=first_kind,
                    contest_position=1,
                    turnout=Turnout(),
                    votes=(),
                    seats=SeatAllocation(regular=None, awarded=None, options=seat_opts),
                ),
            ),
            area_key_source="supplied",
        ),
    )
