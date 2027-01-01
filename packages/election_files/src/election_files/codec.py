"""Lossless, strictly validated JSON serialization for ``Reading``."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from datetime import date
from typing import Any, cast

from election_files.reading import (
    AREA_KEY_SOURCES,
    CONTEST_KINDS,
    ELECTION_KINDS,
    OPTION_KINDS,
    POSTAL_MODES,
    RESULT_STATUSES,
    SCHEMA_VERSION,
    UNIT_KINDS,
    AreaKeySource,
    AreaRef,
    Contest,
    ContestKind,
    DocumentMeta,
    ElectionKind,
    ElectionMeta,
    Option,
    OptionKind,
    OptionSeat,
    OptionVote,
    PostalMode,
    Reading,
    ReadingNote,
    ReadingValidationError,
    ResultStatus,
    SeatAllocation,
    Turnout,
    Unit,
    UnitContestResult,
    UnitKind,
    optional_int,
    optional_str,
    require_int,
    require_literal,
    require_str,
)

_ISO_EXTENDED_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_NOTE_REQUIRED_KEYS = frozenset({"code", "message", "source_ref"})
_NOTE_OPTIONAL_KEYS = frozenset({"partner_area", "partner_number", "amount", "contest"})
_NOTE_ALL_KEYS = _NOTE_REQUIRED_KEYS | _NOTE_OPTIONAL_KEYS
_READABLE_SCHEMA_VERSIONS = frozenset({3, SCHEMA_VERSION})


def _note_from_dict(raw: object, field: str) -> ReadingNote:
    if not isinstance(raw, Mapping):
        raise ReadingValidationError(f"{field} must be an object, got {type(raw).__name__}")
    keys = set(raw.keys())
    unknown = sorted(keys - _NOTE_ALL_KEYS)
    if unknown:
        raise ReadingValidationError(f"{field} has unknown key(s): {unknown}")
    missing = sorted(_NOTE_REQUIRED_KEYS - keys)
    if missing:
        raise ReadingValidationError(f"{field} is missing key(s): {missing}")
    raw_contest = raw.get("contest")
    contest: ContestKind | None = (
        None
        if raw_contest is None
        else cast(ContestKind, require_literal(raw_contest, CONTEST_KINDS, f"{field}.contest"))
    )
    return ReadingNote(
        code=require_str(raw["code"], f"{field}.code", non_empty=True),
        message=require_str(raw["message"], f"{field}.message", non_empty=True),
        source_ref=optional_str(raw["source_ref"], f"{field}.source_ref", non_empty=True),
        partner_area=optional_str(raw.get("partner_area"), f"{field}.partner_area", non_empty=True),
        partner_number=optional_str(
            raw.get("partner_number"), f"{field}.partner_number", non_empty=True
        ),
        amount=optional_int(raw.get("amount"), f"{field}.amount"),
        contest=contest,
    )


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


def _seats_to_dict(seats: SeatAllocation | None) -> dict[str, Any] | None:
    if seats is None:
        return None
    return {
        "regular": seats.regular,
        "awarded": seats.awarded,
        "options": [
            {
                "option_position": s.option_position,
                "seats": s.seats,
                "direct_seats": s.direct_seats,
                "women": s.women,
                "men": s.men,
            }
            for s in seats.options
        ],
    }


def _unit_to_dict(unit: Unit) -> dict[str, Any]:
    return {
        "area_key": unit.area_key,
        "area_key_source": unit.area_key_source,
        "number": unit.number,
        "printed_name": unit.printed_name,
        "kind": unit.kind,
        "postal_mode": unit.postal_mode,
        "election_kind": unit.election_kind,
        "source_ref": unit.source_ref,
        "areas": [{"level": a.level, "key": a.key, "name": a.name} for a in unit.areas],
        "contests": [
            {
                "contest_kind": uc.contest_kind,
                "contest_position": uc.contest_position,
                "turnout": {
                    "entitled": uc.turnout.entitled,
                    "entitled_without_card": uc.turnout.entitled_without_card,
                    "entitled_with_card": uc.turnout.entitled_with_card,
                    "entitled_added": uc.turnout.entitled_added,
                    "voters": uc.turnout.voters,
                    "voters_without_card": uc.turnout.voters_without_card,
                    "voters_with_card": uc.turnout.voters_with_card,
                    "voters_ballot_box_with_card": uc.turnout.voters_ballot_box_with_card,
                    "voters_postal": uc.turnout.voters_postal,
                    "invalid": uc.turnout.invalid,
                    "valid": uc.turnout.valid,
                },
                "votes": [
                    {
                        "option_position": v.option_position,
                        "votes": v.votes,
                        "printed_share": v.printed_share,
                    }
                    for v in uc.votes
                ],
                "seats": _seats_to_dict(uc.seats),
            }
            for uc in unit.contests
        ],
    }


def reading_to_dict(reading: Reading) -> dict[str, Any]:
    """Convert a ``Reading`` into a plain JSON-serialisable dict."""
    if not isinstance(reading, Reading):
        raise ReadingValidationError(f"Expected Reading, got {type(reading).__name__}")
    return {
        "schema_version": reading.schema_version,
        "document": {
            "sha256": reading.document.sha256,
            "filename": reading.document.filename,
            "publisher_url": reading.document.publisher_url,
        },
        "election": {
            "kind": reading.election.kind,
            "election_date": (
                reading.election.election_date.isoformat()
                if reading.election.election_date is not None
                else None
            ),
            "year": reading.election.year,
            "round": reading.election.round,
        },
        "result_status": reading.result_status,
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
            for c in reading.contests
        ],
        "units": [_unit_to_dict(u) for u in reading.units],
        "printed_totals": [_unit_to_dict(u) for u in reading.printed_totals],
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
            for n in reading.notes
        ],
    }


def reading_to_json(reading: Reading, *, indent: int | None = None) -> str:
    """Serialize a ``Reading`` losslessly to a UTF-8 JSON string."""
    return json.dumps(reading_to_dict(reading), ensure_ascii=False, indent=indent)


def _seats_from_dict(raw: object, field: str) -> SeatAllocation | None:
    if raw is None:
        return None
    s_obj = _req_mapping(raw, field, frozenset({"regular", "awarded", "options"}))
    opts = tuple(
        OptionSeat(
            option_position=require_int(o["option_position"], "seat.option_position", min_value=1),
            seats=optional_int(o["seats"], "seat.seats", min_value=0),
            direct_seats=optional_int(o["direct_seats"], "seat.direct_seats", min_value=0),
            women=optional_int(o["women"], "seat.women", min_value=0),
            men=optional_int(o["men"], "seat.men", min_value=0),
        )
        for o in (
            _req_mapping(
                item,
                f"{field}.options[{idx}]",
                frozenset({"option_position", "seats", "direct_seats", "women", "men"}),
            )
            for idx, item in enumerate(_req_list(s_obj["options"], f"{field}.options"))
        )
    )
    return SeatAllocation(
        regular=optional_int(s_obj["regular"], f"{field}.regular", min_value=0),
        awarded=optional_int(s_obj["awarded"], f"{field}.awarded", min_value=0),
        options=opts,
    )


def _unit_from_dict(raw: object, field: str) -> Unit:
    obj = _req_mapping(
        raw,
        field,
        frozenset(
            {
                "area_key",
                "area_key_source",
                "number",
                "printed_name",
                "kind",
                "postal_mode",
                "election_kind",
                "source_ref",
                "areas",
                "contests",
            }
        ),
    )
    areas = tuple(
        AreaRef(
            level=require_str(a["level"], f"{field}.areas[{i}].level", non_empty=True),
            key=require_str(a["key"], f"{field}.areas[{i}].key", non_empty=True),
            name=optional_str(a["name"], f"{field}.areas[{i}].name", non_empty=True),
        )
        for i, a in enumerate(
            _req_mapping(item, f"{field}.areas[{idx}]", frozenset({"level", "key", "name"}))
            for idx, item in enumerate(_req_list(obj["areas"], f"{field}.areas"))
        )
    )
    unit_contests: list[UnitContestResult] = []
    for i, item in enumerate(_req_list(obj["contests"], f"{field}.contests")):
        uc_obj = _req_mapping(
            item,
            f"{field}.contests[{i}]",
            frozenset({"contest_kind", "contest_position", "turnout", "votes", "seats"}),
        )
        t_obj = _req_mapping(
            uc_obj["turnout"],
            f"{field}.contests[{i}].turnout",
            frozenset(
                {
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
                }
            ),
        )
        turnout = Turnout(
            entitled=optional_int(t_obj["entitled"], "turnout.entitled", min_value=0),
            entitled_without_card=optional_int(
                t_obj["entitled_without_card"], "turnout.entitled_without_card", min_value=0
            ),
            entitled_with_card=optional_int(
                t_obj["entitled_with_card"], "turnout.entitled_with_card", min_value=0
            ),
            entitled_added=optional_int(
                t_obj["entitled_added"], "turnout.entitled_added", min_value=0
            ),
            voters=optional_int(t_obj["voters"], "turnout.voters", min_value=0),
            voters_without_card=optional_int(
                t_obj["voters_without_card"], "turnout.voters_without_card", min_value=0
            ),
            voters_with_card=optional_int(
                t_obj["voters_with_card"], "turnout.voters_with_card", min_value=0
            ),
            voters_ballot_box_with_card=optional_int(
                t_obj["voters_ballot_box_with_card"],
                "turnout.voters_ballot_box_with_card",
                min_value=0,
            ),
            voters_postal=optional_int(
                t_obj["voters_postal"], "turnout.voters_postal", min_value=0
            ),
            invalid=optional_int(t_obj["invalid"], "turnout.invalid", min_value=0),
            valid=optional_int(t_obj["valid"], "turnout.valid", min_value=0),
        )
        votes = tuple(
            OptionVote(
                option_position=require_int(
                    v["option_position"], "vote.option_position", min_value=1
                ),
                votes=optional_int(v["votes"], "vote.votes"),
                printed_share=optional_str(
                    v["printed_share"], "vote.printed_share", non_empty=True
                ),
            )
            for v in (
                _req_mapping(
                    vitem,
                    f"{field}.contests[{i}].votes[{j}]",
                    frozenset({"option_position", "votes", "printed_share"}),
                )
                for j, vitem in enumerate(
                    _req_list(uc_obj["votes"], f"{field}.contests[{i}].votes")
                )
            )
        )
        seats = _seats_from_dict(uc_obj["seats"], f"{field}.contests[{i}].seats")
        unit_contests.append(
            UnitContestResult(
                contest_kind=cast(
                    ContestKind,
                    require_literal(uc_obj["contest_kind"], CONTEST_KINDS, "contest_kind"),
                ),
                contest_position=require_int(
                    uc_obj["contest_position"], "contest_position", min_value=1
                ),
                turnout=turnout,
                votes=votes,
                seats=seats,
            )
        )
    postal_raw = obj["postal_mode"]
    postal_mode: PostalMode | None = (
        None
        if postal_raw is None
        else cast(PostalMode, require_literal(postal_raw, POSTAL_MODES, f"{field}.postal_mode"))
    )
    el_kind_raw = obj["election_kind"]
    el_kind: ElectionKind | None = (
        None
        if el_kind_raw is None
        else cast(
            ElectionKind, require_literal(el_kind_raw, ELECTION_KINDS, f"{field}.election_kind")
        )
    )
    return Unit(
        area_key=require_str(obj["area_key"], f"{field}.area_key", non_empty=True),
        number=require_str(obj["number"], f"{field}.number", non_empty=False),
        printed_name=optional_str(obj["printed_name"], f"{field}.printed_name", non_empty=True),
        kind=cast(UnitKind, require_literal(obj["kind"], UNIT_KINDS, f"{field}.kind")),
        postal_mode=postal_mode,
        source_ref=require_str(obj["source_ref"], f"{field}.source_ref", non_empty=True),
        areas=areas,
        contests=tuple(unit_contests),
        election_kind=el_kind,
        area_key_source=cast(
            AreaKeySource,
            require_literal(obj["area_key_source"], AREA_KEY_SOURCES, f"{field}.area_key_source"),
        ),
    )


def reading_from_dict(data: object) -> Reading:
    """Validate a decoded JSON object strictly and return a ``Reading``."""
    root = _req_mapping(
        data,
        "reading",
        frozenset(
            {
                "schema_version",
                "document",
                "election",
                "result_status",
                "contests",
                "units",
                "printed_totals",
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
        if not _ISO_EXTENDED_DATE_RE.fullmatch(date_str):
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
    units = tuple(
        _unit_from_dict(item, f"units[{i}]")
        for i, item in enumerate(_req_list(root["units"], "units"))
    )
    printed_totals = tuple(
        _unit_from_dict(item, f"printed_totals[{i}]")
        for i, item in enumerate(_req_list(root["printed_totals"], "printed_totals"))
    )
    notes = tuple(
        _note_from_dict(nitem, f"notes[{i}]")
        for i, nitem in enumerate(_req_list(root["notes"], "notes"))
    )
    raw_version = require_int(root["schema_version"], "schema_version", min_value=1)
    if raw_version not in _READABLE_SCHEMA_VERSIONS:
        raise ReadingValidationError(
            f"Unsupported schema_version {raw_version}; expected {SCHEMA_VERSION}"
        )
    return Reading(
        schema_version=SCHEMA_VERSION,
        document=document,
        election=election,
        result_status=cast(
            ResultStatus, require_literal(root["result_status"], RESULT_STATUSES, "result_status")
        ),
        contests=tuple(contests),
        units=units,
        printed_totals=printed_totals,
        notes=notes,
    )


def reading_from_json(text: str) -> Reading:
    """Parse a JSON string and validate it strictly into a ``Reading``."""
    if not isinstance(text, str):
        raise ReadingValidationError(f"JSON input must be str, got {type(text).__name__}")
    try:
        decoded = json.loads(text)
    except (json.JSONDecodeError, ValueError, RecursionError) as exc:
        raise ReadingValidationError(f"Invalid reading JSON: {exc}") from exc
    return reading_from_dict(decoded)
