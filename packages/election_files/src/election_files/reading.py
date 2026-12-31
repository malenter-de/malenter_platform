"""Neutral election-file reading datatypes with strict runtime validation.

Implements the contract declared in ``spec/readings/election_files.md``. Every
record is a frozen dataclass; JSON encoding and strict decoding live in
``election_files.codec``.
"""

from __future__ import annotations

import ast
import functools
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Literal, ParamSpec, TypeVar

SCHEMA_VERSION = 4

AreaKeySource = Literal["read", "supplied"]
ElectionKind = Literal[
    "federal",
    "european",
    "state",
    "district_council",
    "municipal_council",
    "mayor",
    "district_administrator",
    "state_referendum",
    "municipal_referendum",
]
ResultStatus = Literal["preliminary", "final", "corrected", "unstated"]
ContestKind = Literal["first_vote", "second_vote", "single", "question"]
OptionKind = Literal["list", "candidate", "answer", "group"]
UnitKind = Literal["ballot_box", "postal", "municipality_part", "total"]
PostalMode = Literal["included", "separate", "excluded"]

AREA_KEY_SOURCES: frozenset[str] = frozenset({"read", "supplied"})
ELECTION_KINDS: frozenset[str] = frozenset(
    {
        "federal",
        "european",
        "state",
        "district_council",
        "municipal_council",
        "mayor",
        "district_administrator",
        "state_referendum",
        "municipal_referendum",
    }
)
RESULT_STATUSES: frozenset[str] = frozenset({"preliminary", "final", "corrected", "unstated"})
CONTEST_KINDS: frozenset[str] = frozenset({"first_vote", "second_vote", "single", "question"})
OPTION_KINDS: frozenset[str] = frozenset({"list", "candidate", "answer", "group"})
UNIT_KINDS: frozenset[str] = frozenset({"ballot_box", "postal", "municipality_part", "total"})
POSTAL_MODES: frozenset[str] = frozenset({"included", "separate", "excluded"})

_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_SHARE_RE = re.compile(r"^\d+(?:\.\d+)?$")
_UNKNOWN_COLUMN_MSG_RE = re.compile(
    r"^Unknown column heading (?P<heading>(?:'(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\"))"
    r"(?: in (?P<member>.+))?$"
)


class ElectionFileError(ValueError):
    """Base error raised when an election file cannot be read cleanly."""


class ReadingValidationError(ElectionFileError):
    """Raised when a reading dataclass or JSON payload violates the contract."""


class UnknownColumnError(ElectionFileError):
    """Raised when a file carries an unrecognised structural column heading."""

    def __init__(self, heading: str, *, member: str | None = None) -> None:
        if member is None and (match := _UNKNOWN_COLUMN_MSG_RE.fullmatch(heading)):
            try:
                parsed_heading = ast.literal_eval(match.group("heading"))
            except SyntaxError, ValueError:
                parsed_heading = None
            if isinstance(parsed_heading, str):
                self.heading = parsed_heading
                self.member = match.group("member")
                super().__init__(heading)
                return
        self.heading = heading
        self.member = member
        where = f" in {member}" if member else ""
        super().__init__(f"Unknown column heading {heading!r}{where}")


class ZipLimitError(ElectionFileError):
    """Raised when a ZIP archive member exceeds the caller's byte limit."""


_P = ParamSpec("_P")
_R = TypeVar("_R")


def ensure_format_in_error(
    exc: ElectionFileError,
    *,
    format_name: str,
    filename: str,
) -> ElectionFileError:
    """Return ``exc`` wrapped with ``format_name`` and ``filename`` when plain and missing either."""
    if type(exc) is not ElectionFileError:
        return exc
    msg = str(exc)
    if format_name in msg and (not filename or filename in msg):
        return exc
    prefix = (
        f"File {filename!r} does not fit format {format_name!r}"
        if filename
        else f"File does not fit format {format_name!r}"
    )
    return ElectionFileError(f"{prefix}: {msg}")


def format_reader(format_name: str) -> Callable[[Callable[_P, _R]], Callable[_P, _R]]:
    """Decorate a format reader so plain ``ElectionFileError`` refusals name format and file."""

    def _decorator(fn: Callable[_P, _R]) -> Callable[_P, _R]:
        @functools.wraps(fn)
        def _wrapped(*args: _P.args, **kwargs: _P.kwargs) -> _R:
            path = args[0] if args else kwargs.get("path")
            filename = path.name if isinstance(path, Path) else ""
            try:
                return fn(*args, **kwargs)
            except ElectionFileError as exc:
                wrapped = ensure_format_in_error(exc, format_name=format_name, filename=filename)
                if wrapped is exc:
                    raise
                raise wrapped from exc

        return _wrapped

    return _decorator


def require_str(value: object, field: str, *, non_empty: bool = False) -> str:
    """Validate that ``value`` is a ``str`` (and non-blank if requested)."""
    if not isinstance(value, str):
        raise ReadingValidationError(f"{field} must be str, got {type(value).__name__}")
    if non_empty and not value.strip():
        raise ReadingValidationError(f"{field} must be non-empty")
    return value


def optional_str(value: object, field: str, *, non_empty: bool = False) -> str | None:
    """Validate an optional ``str`` field."""
    if value is None:
        return None
    return require_str(value, field, non_empty=non_empty)


def require_int(value: object, field: str, *, min_value: int | None = None) -> int:
    """Validate that ``value`` is an ``int`` (explicitly rejecting ``bool``)."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ReadingValidationError(f"{field} must be int, got {type(value).__name__}")
    if min_value is not None and value < min_value:
        raise ReadingValidationError(f"{field} must be >= {min_value}, got {value}")
    return value


def optional_int(value: object, field: str, *, min_value: int | None = None) -> int | None:
    """Validate an optional ``int`` field."""
    if value is None:
        return None
    return require_int(value, field, min_value=min_value)


def require_literal(value: object, allowed: frozenset[str], field: str) -> str:
    """Validate that ``value`` is one of the allowed code strings."""
    text = require_str(value, field, non_empty=True)
    if text not in allowed:
        raise ReadingValidationError(f"{field} must be one of {sorted(allowed)}, got {text!r}")
    return text


@dataclass(frozen=True)
class DocumentMeta:
    """Provenance metadata for the input file read."""

    sha256: str
    filename: str
    publisher_url: str | None = None

    def __post_init__(self) -> None:
        digest = require_str(self.sha256, "document.sha256", non_empty=True)
        if not _SHA256_RE.fullmatch(digest):
            raise ReadingValidationError(
                f"document.sha256 must be 64 lowercase hex digits, got {digest!r}"
            )
        require_str(self.filename, "document.filename", non_empty=True)
        optional_str(self.publisher_url, "document.publisher_url", non_empty=True)


@dataclass(frozen=True)
class ElectionMeta:
    """Election identity as stated by the file itself."""

    kind: ElectionKind | None = None
    election_date: date | None = None
    year: int | None = None
    round: int | None = None

    def __post_init__(self) -> None:
        if self.kind is not None:
            require_literal(self.kind, ELECTION_KINDS, "election.kind")
        if self.election_date is not None and (
            not isinstance(self.election_date, date) or isinstance(self.election_date, datetime)
        ):
            raise ReadingValidationError(
                f"election.election_date must be date or None, got {type(self.election_date).__name__}"
            )
        if self.year is not None:
            year = require_int(self.year, "election.year", min_value=1800)
            if year > 9999:
                raise ReadingValidationError(f"election.year must be <= 9999, got {year}")
        optional_int(self.round, "election.round", min_value=1)


@dataclass(frozen=True)
class Option:
    """One selectable option (list, candidate, answer or printed residual group) of a contest."""

    position: int
    kind: OptionKind
    printed_name: str
    printed_short: str | None
    source_column: str

    def __post_init__(self) -> None:
        require_int(self.position, "option.position", min_value=1)
        require_literal(self.kind, OPTION_KINDS, "option.kind")
        require_str(self.printed_name, "option.printed_name", non_empty=True)
        optional_str(self.printed_short, "option.printed_short", non_empty=True)
        require_str(self.source_column, "option.source_column", non_empty=True)


@dataclass(frozen=True)
class Contest:
    """One ballot contest declared by the file."""

    kind: ContestKind
    position: int
    options: tuple[Option, ...]
    votes_per_voter: int | None = None
    question: str | None = None

    def __post_init__(self) -> None:
        require_literal(self.kind, CONTEST_KINDS, "contest.kind")
        require_int(self.position, "contest.position", min_value=1)
        if not isinstance(self.options, tuple) or not all(
            isinstance(opt, Option) for opt in self.options
        ):
            raise ReadingValidationError("contest.options must be a tuple of Option")
        positions = [opt.position for opt in self.options]
        if len(positions) != len(set(positions)):
            raise ReadingValidationError("contest.options must have unique positions")
        optional_int(self.votes_per_voter, "contest.votes_per_voter", min_value=1)
        optional_str(self.question, "contest.question", non_empty=True)


@dataclass(frozen=True)
class AreaRef:
    """One administrative or electoral area named by the file for a unit."""

    level: str
    key: str
    name: str | None = None

    def __post_init__(self) -> None:
        require_str(self.level, "area.level", non_empty=True)
        require_str(self.key, "area.key", non_empty=True)
        optional_str(self.name, "area.name", non_empty=True)


@dataclass(frozen=True)
class Turnout:
    """Turnout counts as printed; absent columns stay None, never 0."""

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

    def __post_init__(self) -> None:
        for field in (
            "entitled",
            "entitled_without_card",
            "entitled_with_card",
            "entitled_added",
            "voters",
            "voters_without_card",
            "voters_with_card",
            "voters_ballot_box_with_card",
            "voters_postal",
            "invalid",
            "valid",
        ):
            optional_int(getattr(self, field), f"turnout.{field}", min_value=0)


@dataclass(frozen=True)
class OptionSeat:
    """Seat count(s) as printed for one option inside one unit and contest."""

    option_position: int
    seats: int | None = None
    direct_seats: int | None = None
    women: int | None = None
    men: int | None = None

    def __post_init__(self) -> None:
        require_int(self.option_position, "seat.option_position", min_value=1)
        optional_int(self.seats, "seat.seats", min_value=0)
        optional_int(self.direct_seats, "seat.direct_seats", min_value=0)
        optional_int(self.women, "seat.women", min_value=0)
        optional_int(self.men, "seat.men", min_value=0)
        if (
            self.seats is None
            and self.direct_seats is None
            and self.women is None
            and self.men is None
        ):
            raise ReadingValidationError(
                "seat must carry at least one of seats, direct_seats, women, or men"
            )


@dataclass(frozen=True)
class SeatAllocation:
    """Printed seat totals and per-option seat allocations for one unit and contest."""

    regular: int | None = None
    awarded: int | None = None
    options: tuple[OptionSeat, ...] = ()

    def __post_init__(self) -> None:
        optional_int(self.regular, "seats.regular", min_value=0)
        optional_int(self.awarded, "seats.awarded", min_value=0)
        if not isinstance(self.options, tuple) or not all(
            isinstance(opt, OptionSeat) for opt in self.options
        ):
            raise ReadingValidationError("seats.options must be a tuple of OptionSeat")
        positions = [opt.option_position for opt in self.options]
        if len(positions) != len(set(positions)):
            raise ReadingValidationError("seats.options must have unique option_position")


@dataclass(frozen=True)
class OptionVote:
    """Votes or printed share for one option inside one unit and contest."""

    option_position: int
    votes: int | None = None
    printed_share: str | None = None

    def __post_init__(self) -> None:
        require_int(self.option_position, "vote.option_position", min_value=1)
        optional_int(self.votes, "vote.votes")
        share = optional_str(self.printed_share, "vote.printed_share", non_empty=True)
        if share is not None and not _SHARE_RE.fullmatch(share):
            raise ReadingValidationError(
                f"vote.printed_share must be a non-negative decimal string, got {share!r}"
            )
        if self.votes is None and self.printed_share is None:
            raise ReadingValidationError("vote must carry either votes or printed_share")


@dataclass(frozen=True)
class UnitContestResult:
    """Turnout, per-option votes and optional seats for one contest on one unit."""

    contest_kind: ContestKind
    contest_position: int
    turnout: Turnout
    votes: tuple[OptionVote, ...]
    seats: SeatAllocation | None = None

    def __post_init__(self) -> None:
        require_literal(self.contest_kind, CONTEST_KINDS, "unit_contest.contest_kind")
        require_int(self.contest_position, "unit_contest.contest_position", min_value=1)
        if not isinstance(self.turnout, Turnout):
            raise ReadingValidationError("unit_contest.turnout must be Turnout")
        if not isinstance(self.votes, tuple) or not all(
            isinstance(v, OptionVote) for v in self.votes
        ):
            raise ReadingValidationError("unit_contest.votes must be a tuple of OptionVote")
        positions = [v.option_position for v in self.votes]
        if len(positions) != len(set(positions)):
            raise ReadingValidationError("unit_contest.votes must have unique option_position")
        if self.seats is not None and not isinstance(self.seats, SeatAllocation):
            raise ReadingValidationError("unit_contest.seats must be SeatAllocation or None")


@dataclass(frozen=True)
class Unit:
    """One counted unit: polling district, postal district, municipality part, or printed total."""

    area_key: str
    number: str
    printed_name: str | None
    kind: UnitKind
    postal_mode: PostalMode | None
    source_ref: str
    areas: tuple[AreaRef, ...]
    contests: tuple[UnitContestResult, ...]
    election_kind: ElectionKind | None = None
    area_key_source: AreaKeySource = "read"

    def __post_init__(self) -> None:
        require_str(self.area_key, "unit.area_key", non_empty=True)
        require_literal(self.area_key_source, AREA_KEY_SOURCES, "unit.area_key_source")
        require_str(self.number, "unit.number", non_empty=False)
        optional_str(self.printed_name, "unit.printed_name", non_empty=True)
        require_literal(self.kind, UNIT_KINDS, "unit.kind")
        if self.kind == "postal":
            if self.postal_mode is not None:
                raise ReadingValidationError(
                    f"postal unit must have postal_mode=None, got {self.postal_mode!r}"
                )
        elif self.kind == "ballot_box":
            if self.postal_mode not in {"included", "separate", None}:
                raise ReadingValidationError(
                    "ballot_box unit requires postal_mode in ('included', 'separate', None), "
                    f"got {self.postal_mode!r}"
                )
        elif self.kind == "municipality_part":
            if self.postal_mode not in {"included", "separate", "excluded", None}:
                raise ReadingValidationError(
                    "municipality_part unit requires postal_mode in "
                    "('included', 'separate', 'excluded', None), "
                    f"got {self.postal_mode!r}"
                )
        elif self.kind == "total" and self.postal_mode not in {"included", "excluded", None}:
            raise ReadingValidationError(
                f"total unit requires postal_mode in ('included', 'excluded', None), got {self.postal_mode!r}"
            )
        if self.election_kind is not None:
            require_literal(self.election_kind, ELECTION_KINDS, "unit.election_kind")
        require_str(self.source_ref, "unit.source_ref", non_empty=True)
        if not isinstance(self.areas, tuple) or not all(isinstance(a, AreaRef) for a in self.areas):
            raise ReadingValidationError("unit.areas must be a tuple of AreaRef")
        if not isinstance(self.contests, tuple) or not all(
            isinstance(c, UnitContestResult) for c in self.contests
        ):
            raise ReadingValidationError("unit.contests must be a tuple of UnitContestResult")
        keys = [(c.contest_kind, c.contest_position) for c in self.contests]
        if len(keys) != len(set(keys)):
            raise ReadingValidationError(
                "unit.contests must have unique (contest_kind, contest_position)"
            )


@dataclass(frozen=True)
class ReadingNote:
    """Remark from the data description or observation recorded during reading."""

    code: str
    message: str
    source_ref: str | None = None
    partner_area: str | None = None
    partner_number: str | None = None
    amount: int | None = None
    contest: ContestKind | None = None

    def __post_init__(self) -> None:
        require_str(self.code, "note.code", non_empty=True)
        require_str(self.message, "note.message", non_empty=True)
        optional_str(self.source_ref, "note.source_ref", non_empty=True)
        optional_str(self.partner_area, "note.partner_area", non_empty=True)
        optional_str(self.partner_number, "note.partner_number", non_empty=True)
        optional_int(self.amount, "note.amount")
        if self.contest is not None:
            require_literal(self.contest, CONTEST_KINDS, "note.contest")


@dataclass(frozen=True)
class Reading:
    """Complete neutral reading of one official election file."""

    document: DocumentMeta
    election: ElectionMeta
    result_status: ResultStatus
    contests: tuple[Contest, ...]
    units: tuple[Unit, ...]
    printed_totals: tuple[Unit, ...] = ()
    notes: tuple[ReadingNote, ...] = ()
    schema_version: int = SCHEMA_VERSION

    def __post_init__(self) -> None:
        version = require_int(self.schema_version, "schema_version", min_value=1)
        if version != SCHEMA_VERSION:
            raise ReadingValidationError(
                f"Unsupported schema_version {version}; expected {SCHEMA_VERSION}"
            )
        if not isinstance(self.document, DocumentMeta):
            raise ReadingValidationError("document must be DocumentMeta")
        if not isinstance(self.election, ElectionMeta):
            raise ReadingValidationError("election must be ElectionMeta")
        require_literal(self.result_status, RESULT_STATUSES, "result_status")
        if not isinstance(self.contests, tuple) or not all(
            isinstance(c, Contest) for c in self.contests
        ):
            raise ReadingValidationError("contests must be a tuple of Contest")
        contest_options: dict[tuple[ContestKind, int], frozenset[int]] = {}
        for contest in self.contests:
            key = (contest.kind, contest.position)
            if key in contest_options:
                raise ReadingValidationError(f"Duplicate contest {key!r}")
            contest_options[key] = frozenset(opt.position for opt in contest.options)
        for label, group in (("units", self.units), ("printed_totals", self.printed_totals)):
            if not isinstance(group, tuple) or not all(isinstance(u, Unit) for u in group):
                raise ReadingValidationError(f"{label} must be a tuple of Unit")
            for unit in group:
                if (
                    self.election.kind is not None
                    and unit.election_kind is not None
                    and unit.election_kind != self.election.kind
                ):
                    raise ReadingValidationError(
                        f"{label} unit election_kind {unit.election_kind!r} contradicts "
                        f"reading election.kind {self.election.kind!r} ({unit.source_ref})"
                    )
                for uc in unit.contests:
                    ckey = (uc.contest_kind, uc.contest_position)
                    allowed_opts = contest_options.get(ckey)
                    if allowed_opts is None:
                        raise ReadingValidationError(
                            f"{label} references undeclared contest {ckey!r} ({unit.source_ref})"
                        )
                    for vote in uc.votes:
                        if vote.option_position not in allowed_opts:
                            raise ReadingValidationError(
                                f"{label} references unknown option_position {vote.option_position} "
                                f"in contest {ckey!r} ({unit.source_ref})"
                            )
                    if uc.seats is not None:
                        for opt_seat in uc.seats.options:
                            if opt_seat.option_position not in allowed_opts:
                                raise ReadingValidationError(
                                    f"{label} seats references unknown option_position "
                                    f"{opt_seat.option_position} in contest {ckey!r} "
                                    f"({unit.source_ref})"
                                )
        if not isinstance(self.notes, tuple) or not all(
            isinstance(n, ReadingNote) for n in self.notes
        ):
            raise ReadingValidationError("notes must be a tuple of ReadingNote")
        postal_null_refs = {
            n.source_ref
            for n in self.notes
            if n.code in ("postal_mode_unstated", "collects_other_postal_votes")
            and n.source_ref is not None
        }
        has_supplied_note = any(
            n.code == "source_remark" and "area key" in n.message.lower() for n in self.notes
        )
        for label, group in (("units", self.units), ("printed_totals", self.printed_totals)):
            for unit in group:
                if (
                    unit.kind in ("ballot_box", "municipality_part", "total")
                    and unit.postal_mode is None
                    and unit.source_ref not in postal_null_refs
                ):
                    raise ReadingValidationError(
                        f"{label} {unit.kind} with postal_mode=None requires a "
                        f"'postal_mode_unstated' or 'collects_other_postal_votes' note "
                        f"matching source_ref ({unit.source_ref})"
                    )
                if unit.area_key_source == "supplied" and not has_supplied_note:
                    raise ReadingValidationError(
                        f"{label} unit with area_key_source='supplied' requires a "
                        f"supplied area key source_remark note ({unit.source_ref})"
                    )
