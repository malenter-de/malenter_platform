"""Plain frozen row types and reading adapter for ``wahlen``.

All core rules in ``places``, ``parties``, ``checks`` and ``answers`` operate
on these plain frozen dataclasses so that later database loaders and release
pipelines can supply the exact same row shapes without changing any rule.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Literal, Protocol

from election_files import (
    ContestKind,
    ElectionKind,
    OptionKind,
    PostalMode,
    ResultStatus,
    UnitKind,
)

if TYPE_CHECKING:
    from wahlen.references import ReferenceTotalInput

Basis = Literal["all", "ballot_box", "postal", "without_postal", "unknown"]
SourceChannel = Literal["official", "archived", "mirror", "transcribed"]
SourceRole = Literal["primary", "second_source"]
GapMissing = Literal["everything", "votes", "districts", "places"]
PartyKind = Literal["party", "voter_group"]


@dataclass(frozen=True)
class BilingualText:
    """Reader-facing sentence in both portal languages."""

    de: str
    en: str

    def to_dict(self) -> dict[str, str]:
        """Serialise to the OpenAPI ``Text`` schema."""
        return {"de": self.de, "en": self.en}


@dataclass(frozen=True)
class ReleaseMeta:
    """Release envelope attached to every frozen answer."""

    label: str
    released_at: str
    licence: str

    def to_dict(self) -> dict[str, str]:
        """Serialise to the OpenAPI ``Release`` schema."""
        return {
            "label": self.label,
            "released_at": self.released_at,
            "licence": self.licence,
        }


@dataclass(frozen=True)
class SourceMeta:
    """Provenance metadata for one official file read."""

    id: str
    publisher: str
    title: str
    official_url: str
    sha256: str
    retrieved_on: date
    licence: str | None
    channel: SourceChannel
    role: SourceRole

    def to_dict(self) -> dict[str, str | None]:
        """Serialise to the OpenAPI ``Source`` schema."""
        return {
            "id": self.id,
            "publisher": self.publisher,
            "title": self.title,
            "official_url": self.official_url,
            "sha256": self.sha256,
            "retrieved_on": self.retrieved_on.isoformat(),
            "licence": self.licence,
            "channel": self.channel,
            "role": self.role,
        }


@dataclass(frozen=True)
class GapDef:
    """One documented data gap declared in ``gaps.toml``."""

    kind: ElectionKind
    from_date: date
    to_date: date
    missing: GapMissing
    note: BilingualText

    def to_dict(self) -> dict[str, object]:
        """Serialise to the OpenAPI ``Gap`` schema."""
        return {
            "kind": self.kind,
            "from": self.from_date.isoformat(),
            "to": self.to_date.isoformat(),
            "missing": self.missing,
            "note": self.note.to_dict(),
        }


@dataclass(frozen=True)
class OptionRow:
    """One selectable option of a contest as printed by the source."""

    position: int
    kind: OptionKind
    printed_name: str
    printed_short: str | None
    source_column: str


@dataclass(frozen=True)
class ContestRow:
    """One ballot contest declared by a reading."""

    kind: ContestKind
    position: int
    options: tuple[OptionRow, ...]
    votes_per_voter: int | None = None
    question: str | None = None


@dataclass(frozen=True)
class TurnoutRow:
    """Turnout counts for one unit and contest; ``None`` means unstated, never 0."""

    entitled: int | None = None
    entitled_without_card: int | None = None
    entitled_with_card: int | None = None
    entitled_added: int | None = None
    voters: int | None = None
    voters_without_card: int | None = None
    voters_with_card: int | None = None
    voters_ballot_box_with_card: int | None = None
    voters_postal: int | None = None
    invalid: int | None = None
    valid: int | None = None


@dataclass(frozen=True)
class VoteRow:
    """Votes or printed share for one option inside one unit and contest."""

    option_position: int
    votes: int | None = None
    printed_share: str | None = None


@dataclass(frozen=True)
class OptionSeatRow:
    """Printed seat counts for one option inside an official seat table."""

    option_position: int
    seats: int | None = None
    direct_seats: int | None = None
    women: int | None = None
    men: int | None = None


@dataclass(frozen=True)
class SeatAllocationRow:
    """Printed seat allocation table attached to a unit contest."""

    regular: int | None = None
    awarded: int | None = None
    options: tuple[OptionSeatRow, ...] = ()


@dataclass(frozen=True)
class UnitContestRow:
    """Turnout, per-option votes and optional official seats for one contest on one unit."""

    contest_kind: ContestKind
    contest_position: int
    turnout: TurnoutRow
    votes: tuple[VoteRow, ...]
    seats: SeatAllocationRow | None = None


@dataclass(frozen=True)
class UnitRow:
    """One counted unit: polling district, postal district, or printed total.

    Unlike the initial ``election_files`` validator, ``postal_mode`` may be
    ``None`` on a ``total`` unit to handle the follow-up reading contract where
    a source prints a municipality total without stating whether postal votes
    are included.
    """

    area_key: str
    number: str
    printed_name: str | None
    kind: UnitKind
    postal_mode: PostalMode | None
    source_ref: str
    contests: tuple[UnitContestRow, ...]
    election_kind: ElectionKind | None = None


@dataclass(frozen=True)
class NoteRow:
    """Remark recorded during reading."""

    code: str
    message: str
    source_ref: str | None = None


@dataclass(frozen=True)
class SeatGroupRow:
    """One political group's seat count in a council or election result."""

    name: str
    party_key: str | None
    seats: int
    direct_seats: int | None = None
    women: int | None = None
    men: int | None = None

    def to_dict(self) -> dict[str, str | int | None]:
        """Serialise to the OpenAPI ``Seats.groups[]`` element."""
        out: dict[str, str | int | None] = {
            "name": self.name,
            "party_key": self.party_key,
            "seats": self.seats,
            "direct_seats": self.direct_seats,
        }
        if self.women is not None or self.men is not None:
            out["women"] = self.women
            out["men"] = self.men
        return out


def compute_majority(total: int) -> int:
    """Compute absolute seat majority as ``total // 2 + 1``."""
    if total < 1:
        msg = f"Seat total must be at least 1, got {total}"
        raise ValueError(msg)
    return total // 2 + 1


@dataclass(frozen=True)
class SeatsRow:
    """Seat allocation for an election or council matching OpenAPI ``Seats``."""

    total: int
    majority: int
    groups: tuple[SeatGroupRow, ...]
    regular: int | None = None
    source_url: str | None = None

    def to_dict(self) -> dict[str, object]:
        """Serialise to the OpenAPI ``Seats`` schema."""
        out: dict[str, object] = {
            "total": self.total,
            "majority": self.majority,
            "groups": [group.to_dict() for group in self.groups],
        }
        if self.regular is not None:
            out["regular"] = self.regular
        if self.source_url is not None:
            out["source_url"] = self.source_url
        return out


@dataclass(frozen=True)
class ElectionInput:
    """Plain-row representation of one election ready for checking and answering."""

    slug: str
    kind: ElectionKind
    election_date: date
    round: int
    title: BilingualText
    result_status: ResultStatus
    contests: tuple[ContestRow, ...]
    units: tuple[UnitRow, ...]
    printed_totals: tuple[UnitRow, ...]
    notes: tuple[NoteRow, ...]
    sources: tuple[SourceMeta, ...]
    second_sources: tuple[ElectionInput, ...] = ()
    seats: SeatsRow | None = None
    reader_notes: tuple[BilingualText, ...] = ()
    references: tuple[ReferenceTotalInput, ...] = ()
    reference_error: str | None = None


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
    reader_notes: tuple[BilingualText, ...] = (),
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
            NoteRow(code=n.code, message=n.message, source_ref=n.source_ref)
            for n in reading.notes
            if n.source_ref is None or n.source_ref not in dropped_refs
        )
    else:
        kept_units, kept_totals = all_units, all_totals
        kept_notes = tuple(
            NoteRow(code=n.code, message=n.message, source_ref=n.source_ref) for n in reading.notes
        )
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
