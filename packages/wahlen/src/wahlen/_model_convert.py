"""Conversion from ``election_files.Reading`` into plain ``wahlen.model`` rows."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Protocol

from election_files import (
    ContestKind,
    ElectionKind,
    OptionKind,
    PostalMode,
    ResultStatus,
    UnitKind,
)
from wahlen.model import (
    BilingualText,
    ContestRow,
    ElectionInput,
    ElectionNote,
    NoteRow,
    OptionRow,
    OptionSeatRow,
    SeatAllocationRow,
    SourceMeta,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)


class _ReadingOptionProto(Protocol):
    @property
    def position(self) -> int: ...
    @property
    def kind(self) -> OptionKind: ...
    @property
    def printed_name(self) -> str: ...
    @property
    def printed_short(self) -> str | None: ...
    @property
    def source_column(self) -> str: ...


class _ReadingContestProto(Protocol):
    @property
    def kind(self) -> ContestKind: ...
    @property
    def position(self) -> int: ...
    @property
    def options(self) -> Sequence[_ReadingOptionProto]: ...
    @property
    def votes_per_voter(self) -> int | None: ...
    @property
    def question(self) -> str | None: ...


class _ReadingTurnoutProto(Protocol):
    @property
    def entitled(self) -> int | None: ...
    @property
    def entitled_without_card(self) -> int | None: ...
    @property
    def entitled_with_card(self) -> int | None: ...
    @property
    def entitled_added(self) -> int | None: ...
    @property
    def voters(self) -> int | None: ...
    @property
    def voters_without_card(self) -> int | None: ...
    @property
    def voters_with_card(self) -> int | None: ...
    @property
    def voters_ballot_box_with_card(self) -> int | None: ...
    @property
    def voters_postal(self) -> int | None: ...
    @property
    def invalid(self) -> int | None: ...
    @property
    def valid(self) -> int | None: ...


class _ReadingVoteProto(Protocol):
    @property
    def option_position(self) -> int: ...
    @property
    def votes(self) -> int | None: ...
    @property
    def printed_share(self) -> str | None: ...


class _ReadingUnitContestProto(Protocol):
    @property
    def contest_kind(self) -> ContestKind: ...
    @property
    def contest_position(self) -> int: ...
    @property
    def turnout(self) -> _ReadingTurnoutProto: ...
    @property
    def votes(self) -> Sequence[_ReadingVoteProto]: ...


class _ReadingUnitProto(Protocol):
    @property
    def area_key(self) -> str: ...
    @property
    def number(self) -> str: ...
    @property
    def printed_name(self) -> str | None: ...
    @property
    def kind(self) -> UnitKind: ...
    @property
    def postal_mode(self) -> PostalMode | None: ...
    @property
    def source_ref(self) -> str: ...
    @property
    def contests(self) -> Sequence[_ReadingUnitContestProto]: ...


class _ReadingNoteProto(Protocol):
    @property
    def code(self) -> str: ...
    @property
    def message(self) -> str: ...
    @property
    def source_ref(self) -> str | None: ...


class _ReadingElectionProto(Protocol):
    @property
    def kind(self) -> ElectionKind | None: ...
    @property
    def election_date(self) -> date | None: ...
    @property
    def year(self) -> int | None: ...
    @property
    def round(self) -> int | None: ...


class ReadingLike(Protocol):
    """Structural protocol satisfied by ``election_files.Reading`` and follow-ups."""

    @property
    def election(self) -> _ReadingElectionProto: ...
    @property
    def result_status(self) -> ResultStatus: ...
    @property
    def contests(self) -> Sequence[_ReadingContestProto]: ...
    @property
    def units(self) -> Sequence[_ReadingUnitProto]: ...
    @property
    def printed_totals(self) -> Sequence[_ReadingUnitProto]: ...
    @property
    def notes(self) -> Sequence[_ReadingNoteProto]: ...


class ReadingContradictionError(ValueError):
    """Raised when a reading contradicts its declared election metadata."""


def _convert_seats(raw_seats: object) -> SeatAllocationRow | None:
    if raw_seats is None:
        return None
    raw_opts = getattr(raw_seats, "options", ())
    return SeatAllocationRow(
        regular=getattr(raw_seats, "regular", None),
        awarded=getattr(raw_seats, "awarded", None),
        options=tuple(
            OptionSeatRow(
                option_position=o.option_position,
                seats=o.seats,
                direct_seats=o.direct_seats,
                women=o.women,
                men=o.men,
            )
            for o in raw_opts
        ),
    )


def _convert_note(note: _ReadingNoteProto) -> NoteRow:
    return NoteRow(
        code=note.code,
        message=note.message,
        source_ref=note.source_ref,
        partner_area=getattr(note, "partner_area", None),
        partner_number=getattr(note, "partner_number", None),
        amount=getattr(note, "amount", None),
        contest=getattr(note, "contest", None),
    )


def _convert_unit(unit: _ReadingUnitProto) -> UnitRow:
    return UnitRow(
        area_key=unit.area_key,
        number=unit.number,
        printed_name=unit.printed_name,
        kind=unit.kind,
        postal_mode=unit.postal_mode,
        source_ref=unit.source_ref,
        election_kind=getattr(unit, "election_kind", None),
        contests=tuple(
            UnitContestRow(
                contest_kind=uc.contest_kind,
                contest_position=uc.contest_position,
                turnout=TurnoutRow(
                    entitled=uc.turnout.entitled,
                    entitled_without_card=uc.turnout.entitled_without_card,
                    entitled_with_card=uc.turnout.entitled_with_card,
                    entitled_added=uc.turnout.entitled_added,
                    voters=uc.turnout.voters,
                    voters_without_card=uc.turnout.voters_without_card,
                    voters_with_card=uc.turnout.voters_with_card,
                    voters_ballot_box_with_card=uc.turnout.voters_ballot_box_with_card,
                    voters_postal=uc.turnout.voters_postal,
                    invalid=uc.turnout.invalid,
                    valid=uc.turnout.valid,
                ),
                votes=tuple(
                    VoteRow(
                        option_position=v.option_position,
                        votes=v.votes,
                        printed_share=v.printed_share,
                    )
                    for v in uc.votes
                ),
                seats=_convert_seats(getattr(uc, "seats", None)),
            )
            for uc in unit.contests
        ),
    )


def reading_to_election_input(
    reading: ReadingLike,
    *,
    slug: str,
    kind: ElectionKind,
    election_date: date,
    round_no: int,
    title: BilingualText,
    sources: tuple[SourceMeta, ...],
    second_sources: tuple[ElectionInput, ...] = (),
    votes_per_voter: int | None = None,
    reader_notes: tuple[ElectionNote, ...] = (),
) -> ElectionInput:
    """Convert an ``election_files.Reading`` (or compatible object) into ``ElectionInput``.

    Checks that the reading's self-reported ``kind``, ``election_date``,
    ``year``, ``round`` and ``votes_per_voter`` do not contradict the source
    declaration. For ``mixed_election_kinds`` readings, retains only units
    belonging to ``kind``.
    """
    meta = reading.election
    if meta.kind is not None and meta.kind != kind:
        raise ReadingContradictionError(
            f"{slug}: file reports election kind {meta.kind!r}, declared {kind!r}"
        )
    if meta.election_date is not None and meta.election_date != election_date:
        raise ReadingContradictionError(
            f"{slug}: file reports date {meta.election_date.isoformat()}, "
            f"declared {election_date.isoformat()}"
        )
    if meta.year is not None and meta.year != election_date.year:
        raise ReadingContradictionError(
            f"{slug}: file reports year {meta.year}, declared date {election_date.isoformat()}"
        )
    if meta.round is not None and meta.round != round_no:
        raise ReadingContradictionError(
            f"{slug}: file reports round {meta.round}, declared {round_no}"
        )

    contests_list: list[ContestRow] = []
    for c in reading.contests:
        eff_vpv = c.votes_per_voter
        if votes_per_voter is not None:
            if eff_vpv is not None and eff_vpv != votes_per_voter:
                raise ReadingContradictionError(
                    f"{slug}: file reports votes_per_voter={eff_vpv}, declared {votes_per_voter}"
                )
            if eff_vpv is None:
                eff_vpv = votes_per_voter
        contests_list.append(
            ContestRow(
                kind=c.kind,
                position=c.position,
                votes_per_voter=eff_vpv,
                question=c.question,
                options=tuple(
                    OptionRow(
                        position=o.position,
                        kind=o.kind,
                        printed_name=o.printed_name,
                        printed_short=o.printed_short,
                        source_column=o.source_column,
                    )
                    for o in c.options
                ),
            )
        )

    all_units = tuple(_convert_unit(u) for u in reading.units)
    all_totals = tuple(_convert_unit(u) for u in reading.printed_totals)
    has_mixed_note = any(n.code == "mixed_election_kinds" for n in reading.notes)
    is_mixed = has_mixed_note or (
        meta.kind is None and any(u.election_kind is not None for u in (*all_units, *all_totals))
    )
    if is_mixed:
        unlabelled = [u for u in (*all_units, *all_totals) if u.election_kind is None]
        if unlabelled:
            sample = unlabelled[0]
            raise ReadingContradictionError(
                f"{slug}: mixed_election_kinds reading has unlabelled unit "
                f"{sample.number or 'total'} ({sample.source_ref}) with missing election_kind"
            )
        kept_units = tuple(u for u in all_units if u.election_kind == kind)
        kept_totals = tuple(u for u in all_totals if u.election_kind == kind)
        kept_refs = {u.source_ref for u in (*kept_units, *kept_totals)}
        dropped_refs = {u.source_ref for u in (*all_units, *all_totals)} - kept_refs
        kept_notes = tuple(
            _convert_note(n)
            for n in reading.notes
            if n.source_ref is None or n.source_ref not in dropped_refs
        )
    else:
        kept_units, kept_totals = all_units, all_totals
        kept_notes = tuple(_convert_note(n) for n in reading.notes)
    return ElectionInput(
        slug=slug,
        kind=kind,
        election_date=election_date,
        round=round_no,
        title=title,
        result_status=reading.result_status,
        contests=tuple(contests_list),
        units=kept_units,
        printed_totals=kept_totals,
        notes=kept_notes,
        sources=sources,
        second_sources=second_sources,
        reader_notes=reader_notes,
    )
