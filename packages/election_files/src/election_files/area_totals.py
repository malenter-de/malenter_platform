"""Area-total datatypes and strict JSON codec for ``election_files``.

Unlike :class:`election_files.reading.Reading` (which emits every district row
without summing), :class:`AreaTotals` sums one federal archive inside the
sandbox and returns per-contest, per-basis totals only. A whole federal
archive holds ~95,000 districts (~500 MB as row-level JSON), whereas its
aggregated totals serialize to a few kilobytes while keeping the "readers add
up nothing" contract intact for :class:`Reading`.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal, cast

from election_files.reading import (
    CONTEST_KINDS,
    ELECTION_KINDS,
    OPTION_KINDS,
    RESULT_STATUSES,
    Contest,
    ContestKind,
    DocumentMeta,
    ElectionKind,
    ElectionMeta,
    Option,
    OptionKind,
    ReadingNote,
    ReadingValidationError,
    ResultStatus,
    optional_int,
    optional_str,
    require_int,
    require_literal,
    require_str,
)

AREA_TOTALS_SCHEMA_VERSION = 2
_READABLE_AREA_TOTALS_VERSIONS = frozenset({1, AREA_TOTALS_SCHEMA_VERSION})
_NOTE_REQUIRED_KEYS = frozenset({"code", "message", "source_ref"})
_NOTE_OPTIONAL_KEYS = frozenset({"partner_area", "partner_number", "amount", "contest"})
_NOTE_ALL_KEYS = _NOTE_REQUIRED_KEYS | _NOTE_OPTIONAL_KEYS

AreaTotalsBasis = Literal["all", "ballot_box", "postal", "unknown"]
AREA_TOTALS_BASES: frozenset[str] = frozenset({"all", "ballot_box", "postal", "unknown"})
AREA_TOTALS_BASIS_ORDER: tuple[AreaTotalsBasis, ...] = ("all", "ballot_box", "postal")
AREA_TOTALS_BASIS_ORDER_WITH_UNKNOWN: tuple[AreaTotalsBasis, ...] = (
    "all",
    "ballot_box",
    "postal",
    "unknown",
)

_PREFIX_RE = re.compile(r"^[0-9]{1,12}$")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@dataclass(frozen=True)
class BasisOptionTotal:
    """Aggregated votes for one option on one counting basis; ``None`` means missing."""

    option_position: int
    votes: int | None

    def __post_init__(self) -> None:
        require_int(self.option_position, "basis_option.option_position", min_value=1)
        optional_int(self.votes, "basis_option.votes")


@dataclass(frozen=True)
class BasisTotals:
    """Aggregated counts for one contest on one counting basis (``all``, ``ballot_box``, ``postal``)."""

    basis: AreaTotalsBasis
    districts: int
    entitled: int | None
    entitled_with_card: int | None
    voters: int | None
    voters_with_card: int | None
    invalid: int | None
    valid: int | None
    votes: tuple[BasisOptionTotal, ...]

    def __post_init__(self) -> None:
        require_literal(self.basis, AREA_TOTALS_BASES, "basis_totals.basis")
        require_int(self.districts, "basis_totals.districts", min_value=0)
        optional_int(self.entitled, "basis_totals.entitled", min_value=0)
        optional_int(self.entitled_with_card, "basis_totals.entitled_with_card", min_value=0)
        optional_int(self.voters, "basis_totals.voters", min_value=0)
        optional_int(self.voters_with_card, "basis_totals.voters_with_card", min_value=0)
        optional_int(self.invalid, "basis_totals.invalid", min_value=0)
        optional_int(self.valid, "basis_totals.valid", min_value=0)
        if not isinstance(self.votes, tuple) or not all(
            isinstance(v, BasisOptionTotal) for v in self.votes
        ):
            raise ReadingValidationError("basis_totals.votes must be a tuple of BasisOptionTotal")
        positions = [v.option_position for v in self.votes]
        if len(positions) != len(set(positions)):
            raise ReadingValidationError("basis_totals.votes must have unique option_position")


@dataclass(frozen=True)
class ContestTotals:
    """Per-basis totals for one contest (``all``, ``ballot_box``, ``postal``)."""

    contest_kind: ContestKind
    contest_position: int
    bases: tuple[BasisTotals, ...]

    def __post_init__(self) -> None:
        require_literal(self.contest_kind, CONTEST_KINDS, "contest_totals.contest_kind")
        require_int(self.contest_position, "contest_totals.contest_position", min_value=1)
        if not isinstance(self.bases, tuple) or not all(
            isinstance(b, BasisTotals) for b in self.bases
        ):
            raise ReadingValidationError("contest_totals.bases must be a tuple of BasisTotals")
        seen = [b.basis for b in self.bases]
        if tuple(seen) not in (AREA_TOTALS_BASIS_ORDER, AREA_TOTALS_BASIS_ORDER_WITH_UNKNOWN):
            raise ReadingValidationError(
                f"contest_totals.bases must carry {AREA_TOTALS_BASIS_ORDER!r} or "
                f"{AREA_TOTALS_BASIS_ORDER_WITH_UNKNOWN!r} in order, got {tuple(seen)!r}"
            )

    def by_basis(self, basis: AreaTotalsBasis) -> BasisTotals:
        """Return the :class:`BasisTotals` entry for ``basis``."""
        for entry in self.bases:
            if entry.basis == basis:
                return entry
        raise KeyError(basis)


@dataclass(frozen=True)
class AreaTotals:
    """Checked aggregate totals for one federal election archive (whole file or key prefix)."""

    document: DocumentMeta
    election: ElectionMeta
    result_status: ResultStatus
    area_key_prefix: str | None
    contests: tuple[Contest, ...]
    totals: tuple[ContestTotals, ...]
    notes: tuple[ReadingNote, ...] = ()
    schema_version: int = AREA_TOTALS_SCHEMA_VERSION

    def __post_init__(self) -> None:
        version = require_int(self.schema_version, "schema_version", min_value=1)
        if version != AREA_TOTALS_SCHEMA_VERSION:
            raise ReadingValidationError(
                f"Unsupported AreaTotals schema_version {version}; "
                f"expected {AREA_TOTALS_SCHEMA_VERSION}"
            )
        if not isinstance(self.document, DocumentMeta):
            raise ReadingValidationError("document must be DocumentMeta")
        if not isinstance(self.election, ElectionMeta):
            raise ReadingValidationError("election must be ElectionMeta")
        require_literal(self.result_status, RESULT_STATUSES, "result_status")
        if self.area_key_prefix is not None:
            prefix = require_str(self.area_key_prefix, "area_key_prefix", non_empty=True)
            if not _PREFIX_RE.fullmatch(prefix):
                raise ReadingValidationError(
                    f"area_key_prefix must be 1 to 12 ASCII digits, got {prefix!r}"
                )
        if not isinstance(self.contests, tuple) or not all(
            isinstance(c, Contest) for c in self.contests
        ):
            raise ReadingValidationError("contests must be a tuple of Contest")
        contest_opts: dict[tuple[ContestKind, int], frozenset[int]] = {}
        for contest in self.contests:
            ckey = (contest.kind, contest.position)
            if ckey in contest_opts:
                raise ReadingValidationError(f"Duplicate contest {ckey!r}")
            contest_opts[ckey] = frozenset(opt.position for opt in contest.options)
        if not isinstance(self.totals, tuple) or not all(
            isinstance(t, ContestTotals) for t in self.totals
        ):
            raise ReadingValidationError("totals must be a tuple of ContestTotals")
        seen_totals: set[tuple[ContestKind, int]] = set()
        for ct in self.totals:
            ckey = (ct.contest_kind, ct.contest_position)
            if ckey in seen_totals:
                raise ReadingValidationError(f"Duplicate contest totals {ckey!r}")
            seen_totals.add(ckey)
            allowed = contest_opts.get(ckey)
            if allowed is None:
                raise ReadingValidationError(f"totals references undeclared contest {ckey!r}")
            for bt in ct.bases:
                for opt_v in bt.votes:
                    if opt_v.option_position not in allowed:
                        raise ReadingValidationError(
                            f"totals ({ckey}, {bt.basis}) references unknown option_position "
                            f"{opt_v.option_position}"
                        )
        if not isinstance(self.notes, tuple) or not all(
            isinstance(n, ReadingNote) for n in self.notes
        ):
            raise ReadingValidationError("notes must be a tuple of ReadingNote")


def _req_mapping(value: object, field: str, expected_keys: frozenset[str]) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise ReadingValidationError(f"{field} must be an object, got {type(value).__name__}")
    keys = set(value.keys())
    unknown = sorted(keys - expected_keys)
    if unknown:
        raise ReadingValidationError(f"{field} has unknown key(s): {unknown}")
    missing = sorted(expected_keys - keys)
    if missing:
        raise ReadingValidationError(f"{field} is missing key(s): {missing}")
    return cast(Mapping[str, Any], value)


def _req_list(value: object, field: str) -> list[Any]:
    if not isinstance(value, list):
        raise ReadingValidationError(f"{field} must be a list, got {type(value).__name__}")
    return value


def area_totals_to_dict(area_totals: AreaTotals) -> dict[str, Any]:
    """Convert an :class:`AreaTotals` into a plain JSON-serializable dict."""
    if not isinstance(area_totals, AreaTotals):
        raise ReadingValidationError(f"Expected AreaTotals, got {type(area_totals).__name__}")
    return {
        "schema_version": area_totals.schema_version,
        "document": {
            "sha256": area_totals.document.sha256,
            "filename": area_totals.document.filename,
            "publisher_url": area_totals.document.publisher_url,
        },
        "election": {
            "kind": area_totals.election.kind,
            "election_date": (
                area_totals.election.election_date.isoformat()
                if area_totals.election.election_date is not None
                else None
            ),
            "year": area_totals.election.year,
            "round": area_totals.election.round,
        },
        "result_status": area_totals.result_status,
        "area_key_prefix": area_totals.area_key_prefix,
        "contests": [
            {
                "kind": c.kind,
                "position": c.position,
                "votes_per_voter": c.votes_per_voter,
                "question": c.question,
                "options": [
                    {
                        "position": o.position,
                        "kind": o.kind,
                        "printed_name": o.printed_name,
                        "printed_short": o.printed_short,
                        "source_column": o.source_column,
                    }
                    for o in c.options
                ],
            }
            for c in area_totals.contests
        ],
        "totals": [
            {
                "contest_kind": ct.contest_kind,
                "contest_position": ct.contest_position,
                "bases": [
                    {
                        "basis": bt.basis,
                        "districts": bt.districts,
                        "entitled": bt.entitled,
                        "entitled_with_card": bt.entitled_with_card,
                        "voters": bt.voters,
                        "voters_with_card": bt.voters_with_card,
                        "invalid": bt.invalid,
                        "valid": bt.valid,
                        "votes": [
                            {"option_position": v.option_position, "votes": v.votes}
                            for v in bt.votes
                        ],
                    }
                    for bt in ct.bases
                ],
            }
            for ct in area_totals.totals
        ],
        "notes": [
            {
                "code": n.code,
                "message": n.message,
                "source_ref": n.source_ref,
                "partner_area": n.partner_area,
                "partner_number": n.partner_number,
                "amount": n.amount,
                "contest": n.contest,
            }
            for n in area_totals.notes
        ],
    }


def area_totals_to_json(area_totals: AreaTotals, *, indent: int | None = None) -> str:
    """Serialize :class:`AreaTotals` losslessly to UTF-8 JSON."""
    return json.dumps(area_totals_to_dict(area_totals), ensure_ascii=False, indent=indent)


def area_totals_from_dict(data: object) -> AreaTotals:
    """Validate a decoded JSON object strictly and return an :class:`AreaTotals`."""
    root = _req_mapping(
        data,
        "area_totals",
        frozenset(
            {
                "schema_version",
                "document",
                "election",
                "result_status",
                "area_key_prefix",
                "contests",
                "totals",
                "notes",
            }
        ),
    )
    doc_obj = _req_mapping(
        root["document"], "document", frozenset({"sha256", "filename", "publisher_url"})
    )
    document = DocumentMeta(
        sha256=require_str(doc_obj["sha256"], "document.sha256", non_empty=True),
        filename=require_str(doc_obj["filename"], "document.filename", non_empty=True),
        publisher_url=optional_str(
            doc_obj["publisher_url"], "document.publisher_url", non_empty=True
        ),
    )
    el_obj = _req_mapping(
        root["election"], "election", frozenset({"kind", "election_date", "year", "round"})
    )
    raw_date = el_obj["election_date"]
    parsed_date: date | None = None
    if raw_date is not None:
        date_str = require_str(raw_date, "election.election_date", non_empty=True)
        if not _ISO_DATE_RE.fullmatch(date_str):
            raise ReadingValidationError(
                f"election.election_date must be ISO YYYY-MM-DD, got {date_str!r}"
            )
        try:
            parsed_date = date.fromisoformat(date_str)
        except ValueError as exc:
            raise ReadingValidationError(
                f"election.election_date must be ISO YYYY-MM-DD, got {date_str!r}"
            ) from exc
    raw_kind = el_obj["kind"]
    el_kind: ElectionKind | None = (
        None
        if raw_kind is None
        else cast(ElectionKind, require_literal(raw_kind, ELECTION_KINDS, "election.kind"))
    )
    election = ElectionMeta(
        kind=el_kind,
        election_date=parsed_date,
        year=optional_int(el_obj["year"], "election.year", min_value=1800),
        round=optional_int(el_obj["round"], "election.round", min_value=1),
    )

    contests: list[Contest] = []
    for i, citem in enumerate(_req_list(root["contests"], "contests")):
        c_obj = _req_mapping(
            citem,
            f"contests[{i}]",
            frozenset({"kind", "position", "votes_per_voter", "question", "options"}),
        )
        options = tuple(
            Option(
                position=require_int(o["position"], "option.position", min_value=1),
                kind=cast(OptionKind, require_literal(o["kind"], OPTION_KINDS, "option.kind")),
                printed_name=require_str(o["printed_name"], "option.printed_name", non_empty=True),
                printed_short=optional_str(
                    o["printed_short"], "option.printed_short", non_empty=True
                ),
                source_column=require_str(
                    o["source_column"], "option.source_column", non_empty=True
                ),
            )
            for o in (
                _req_mapping(
                    oitem,
                    f"contests[{i}].options[{j}]",
                    frozenset(
                        {"position", "kind", "printed_name", "printed_short", "source_column"}
                    ),
                )
                for j, oitem in enumerate(_req_list(c_obj["options"], f"contests[{i}].options"))
            )
        )
        contests.append(
            Contest(
                kind=cast(
                    ContestKind, require_literal(c_obj["kind"], CONTEST_KINDS, "contest.kind")
                ),
                position=require_int(c_obj["position"], "contest.position", min_value=1),
                options=options,
                votes_per_voter=optional_int(
                    c_obj["votes_per_voter"], "contest.votes_per_voter", min_value=1
                ),
                question=optional_str(c_obj["question"], "contest.question", non_empty=True),
            )
        )

    totals_list: list[ContestTotals] = []
    for i, titem in enumerate(_req_list(root["totals"], "totals")):
        t_obj = _req_mapping(
            titem,
            f"totals[{i}]",
            frozenset({"contest_kind", "contest_position", "bases"}),
        )
        bases_list: list[BasisTotals] = []
        for j, bitem in enumerate(_req_list(t_obj["bases"], f"totals[{i}].bases")):
            b_obj = _req_mapping(
                bitem,
                f"totals[{i}].bases[{j}]",
                frozenset(
                    {
                        "basis",
                        "districts",
                        "entitled",
                        "entitled_with_card",
                        "voters",
                        "voters_with_card",
                        "invalid",
                        "valid",
                        "votes",
                    }
                ),
            )
            votes = tuple(
                BasisOptionTotal(
                    option_position=require_int(
                        v["option_position"], "basis_option.option_position", min_value=1
                    ),
                    votes=optional_int(v["votes"], "basis_option.votes"),
                )
                for v in (
                    _req_mapping(
                        vitem,
                        f"totals[{i}].bases[{j}].votes[{k}]",
                        frozenset({"option_position", "votes"}),
                    )
                    for k, vitem in enumerate(
                        _req_list(b_obj["votes"], f"totals[{i}].bases[{j}].votes")
                    )
                )
            )
            bases_list.append(
                BasisTotals(
                    basis=cast(
                        AreaTotalsBasis,
                        require_literal(b_obj["basis"], AREA_TOTALS_BASES, "basis_totals.basis"),
                    ),
                    districts=require_int(
                        b_obj["districts"], "basis_totals.districts", min_value=0
                    ),
                    entitled=optional_int(b_obj["entitled"], "basis_totals.entitled", min_value=0),
                    entitled_with_card=optional_int(
                        b_obj["entitled_with_card"], "basis_totals.entitled_with_card", min_value=0
                    ),
                    voters=optional_int(b_obj["voters"], "basis_totals.voters", min_value=0),
                    voters_with_card=optional_int(
                        b_obj["voters_with_card"], "basis_totals.voters_with_card", min_value=0
                    ),
                    invalid=optional_int(b_obj["invalid"], "basis_totals.invalid", min_value=0),
                    valid=optional_int(b_obj["valid"], "basis_totals.valid", min_value=0),
                    votes=votes,
                )
            )
        totals_list.append(
            ContestTotals(
                contest_kind=cast(
                    ContestKind,
                    require_literal(
                        t_obj["contest_kind"], CONTEST_KINDS, "contest_totals.contest_kind"
                    ),
                ),
                contest_position=require_int(
                    t_obj["contest_position"], "contest_totals.contest_position", min_value=1
                ),
                bases=tuple(bases_list),
            )
        )

    notes_list: list[ReadingNote] = []
    for i, nitem in enumerate(_req_list(root["notes"], "notes")):
        if not isinstance(nitem, Mapping):
            raise ReadingValidationError(
                f"notes[{i}] must be an object, got {type(nitem).__name__}"
            )
        nkeys = set(nitem.keys())
        if unknown := sorted(nkeys - _NOTE_ALL_KEYS):
            raise ReadingValidationError(f"notes[{i}] has unknown key(s): {unknown}")
        if missing := sorted(_NOTE_REQUIRED_KEYS - nkeys):
            raise ReadingValidationError(f"notes[{i}] is missing key(s): {missing}")
        raw_c = nitem.get("contest")
        c_val: ContestKind | None = (
            None
            if raw_c is None
            else cast(ContestKind, require_literal(raw_c, CONTEST_KINDS, f"notes[{i}].contest"))
        )
        notes_list.append(
            ReadingNote(
                code=require_str(nitem["code"], f"notes[{i}].code", non_empty=True),
                message=require_str(nitem["message"], f"notes[{i}].message", non_empty=True),
                source_ref=optional_str(
                    nitem["source_ref"], f"notes[{i}].source_ref", non_empty=True
                ),
                partner_area=optional_str(
                    nitem.get("partner_area"), f"notes[{i}].partner_area", non_empty=True
                ),
                partner_number=optional_str(
                    nitem.get("partner_number"), f"notes[{i}].partner_number", non_empty=True
                ),
                amount=optional_int(nitem.get("amount"), f"notes[{i}].amount"),
                contest=c_val,
            )
        )
    notes = tuple(notes_list)
    raw_version = require_int(root["schema_version"], "schema_version", min_value=1)
    if raw_version not in _READABLE_AREA_TOTALS_VERSIONS:
        raise ReadingValidationError(
            f"Unsupported AreaTotals schema_version {raw_version}; "
            f"expected {AREA_TOTALS_SCHEMA_VERSION}"
        )
    return AreaTotals(
        schema_version=AREA_TOTALS_SCHEMA_VERSION,
        document=document,
        election=election,
        result_status=cast(
            ResultStatus, require_literal(root["result_status"], RESULT_STATUSES, "result_status")
        ),
        area_key_prefix=optional_str(root["area_key_prefix"], "area_key_prefix", non_empty=True),
        contests=tuple(contests),
        totals=tuple(totals_list),
        notes=notes,
    )


def area_totals_from_json(text: str) -> AreaTotals:
    """Parse a JSON string and validate it strictly into an :class:`AreaTotals`."""
    if not isinstance(text, str):
        raise ReadingValidationError(f"JSON input must be str, got {type(text).__name__}")
    try:
        decoded = json.loads(text)
    except (json.JSONDecodeError, ValueError, RecursionError) as exc:
        raise ReadingValidationError(f"Invalid area totals JSON: {exc}") from exc
    return area_totals_from_dict(decoded)
