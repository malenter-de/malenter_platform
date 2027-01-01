"""Plain frozen row types and reading adapter for ``wahlen``.

Core rules in ``places``, ``parties``, ``checks`` and ``answers`` operate on these
plain frozen dataclasses so loaders and release pipelines share the exact same shapes.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import TYPE_CHECKING, Any, Literal

from election_files import (
    ContestKind,
    ElectionKind,
    OptionKind,
    PostalMode,
    ResultStatus,
    UnitKind,
)
from malenter.load import LoadError

if TYPE_CHECKING:
    from wahlen.references import ReferenceTotalInput

Basis = Literal["all", "ballot_box", "postal", "without_postal", "unknown"]
SourceChannel = Literal["official", "archived", "mirror", "transcribed"]
SourceRole = Literal["primary", "second_source", "reference"]
GapMissing = Literal["everything", "votes", "districts", "places"]
PartyKind = Literal["party", "voter_group"]
ElectionNoteKind = Literal["reading", "valid_votes_summed", "provenance"]
ELECTION_NOTE_KINDS: tuple[ElectionNoteKind, ...] = (
    "reading",
    "valid_votes_summed",
    "provenance",
)


@dataclass(frozen=True)
class BilingualText:
    """Reader-facing sentence in both portal languages."""

    de: str
    en: str

    def to_dict(self) -> dict[str, str]:
        """Serialise to the OpenAPI ``Text`` schema."""
        return {"de": self.de, "en": self.en}


@dataclass(frozen=True)
class ElectionNote:
    """One reader-facing bilingual note with its machine-readable ``kind``."""

    de: str
    en: str
    kind: ElectionNoteKind = "reading"

    def to_dict(self) -> dict[str, str]:
        """Serialise to the OpenAPI ``ElectionNote`` schema."""
        return {"kind": self.kind, "de": self.de, "en": self.en}

    def as_text(self) -> BilingualText:
        """Return plain bilingual text without ``kind``."""
        return BilingualText(de=self.de, en=self.en)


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
    note: ElectionNote | BilingualText | None = None

    def to_dict(self) -> dict[str, object]:
        """Serialise to the OpenAPI ``Source`` schema."""
        out: dict[str, object] = {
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
        if self.note is not None:
            out["note"] = {"de": self.note.de, "en": self.note.en}
        return out


@dataclass(frozen=True)
class GapDef:
    """One documented data gap declared in ``gaps.toml``."""

    kind: ElectionKind
    from_date: date
    to_date: date
    missing: GapMissing
    note: BilingualText
    contest: ContestKind | None = None

    def to_dict(self) -> dict[str, object]:
        """Serialise to the OpenAPI ``Gap`` schema."""
        return {
            "kind": self.kind,
            "from": self.from_date.isoformat(),
            "to": self.to_date.isoformat(),
            "missing": self.missing,
            "contest": self.contest,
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
    """One counted unit: polling district, postal district, or printed total."""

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
    partner_area: str | None = None
    partner_number: str | None = None
    amount: int | None = None
    contest: ContestKind | None = None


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
    reader_notes: tuple[ElectionNote, ...] = ()
    references: tuple[ReferenceTotalInput, ...] = ()
    official_reference_checks: tuple[ReferenceTotalInput, ...] = ()
    reference_error: str | None = None


class AreaKeyNotFoundError(LoadError):
    """Raised when an election file holds no rows for the key valid on election day."""

    def __init__(
        self,
        *,
        election: str,
        election_date: date,
        key: str | None = None,
        filename: str | None = None,
        source_id: str | None = None,
        format_name: str | None = None,
        reader_message: str | None = None,
    ) -> None:
        self.election = election
        self.election_date = election_date
        self.key = key
        self.filename = filename
        self.source_id = source_id
        self.format_name = format_name
        prefix_parts: list[str] = []
        if source_id is not None:
            prefix_parts.append(f"Source {source_id!r}")
        if format_name is not None:
            prefix_parts.append(f"format {format_name!r}")
        if filename is not None:
            prefix_parts.append(f"file {filename!r}")
        prefix = f"{', '.join(prefix_parts)}: " if prefix_parts else ""
        detail = "official key matched no rows"
        if key is not None:
            detail = f"official key {key!r} matched no rows"
        if reader_message:
            detail = f"{detail} (the reader says: {reader_message})"
        msg = (
            f"{prefix}{detail} for election {election!r} on {election_date.isoformat()}. "
            "If the municipality carried another regional key on that date, declare it "
            "under [[area.former_keys]] in instance.toml; a format that selects by name "
            "needs area_name on the source in elections/sources.toml."
        )
        super().__init__(msg)


def raise_if_key_not_found(
    notes: Sequence[Any],
    *,
    election: str,
    election_date: date,
    key: str | None = None,
    filename: str | None = None,
    source_id: str | None = None,
    format_name: str | None = None,
) -> None:
    """Raise :class:`AreaKeyNotFoundError` when ``notes`` carries ``key_not_found``."""
    for note in notes:
        if str(note.code).strip() == "key_not_found":
            raise AreaKeyNotFoundError(
                election=election,
                election_date=election_date,
                key=key,
                filename=filename,
                source_id=source_id,
                format_name=format_name,
                reader_message=str(note.message),
            )


def raise_if_election_key_not_found(
    election: ElectionInput,
    *,
    key: str | None = None,
    filename: str | None = None,
) -> None:
    """Raise :class:`AreaKeyNotFoundError` if ``election`` or a second source has ``key_not_found``."""
    raise_if_key_not_found(
        election.notes,
        election=election.slug,
        election_date=election.election_date,
        key=key,
        filename=filename,
    )
    for sec in election.second_sources:
        raise_if_key_not_found(
            sec.notes,
            election=election.slug,
            election_date=election.election_date,
            key=key,
            source_id=sec.sources[0].id if sec.sources else None,
        )


from wahlen._model_convert import (  # noqa: E402
    ReadingContradictionError as ReadingContradictionError,
)
from wahlen._model_convert import (  # noqa: E402
    ReadingLike as ReadingLike,
)
from wahlen._model_convert import (  # noqa: E402
    _convert_unit as _convert_unit,
)
from wahlen._model_convert import (  # noqa: E402
    reading_to_election_input as reading_to_election_input,
)
