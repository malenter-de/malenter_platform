"""Declarative published-table exports and SQL statements for ``wahlen`` releases.

Every column tuple, primary key and table spec filename mirrors
``spec/tables/published.wahlen_*.yaml`` (without ``release_id``).
Knows no municipality.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

from malenter.release import ReleaseError, ReleaseTableExport, TableReference

DATASET_ID = "wahlen"
_SHARE_QUANT = Decimal("0.000001")

ELECTION_COLUMNS: tuple[str, ...] = (
    "ars",
    "slug",
    "kind",
    "election_date",
    "round",
    "title",
    "title_en",
    "coverage",
    "result_status",
    "runs_after_slug",
    "primary_source_id",
    "note_de",
    "note_en",
)
OPTION_COLUMNS: tuple[str, ...] = (
    "ars",
    "election_slug",
    "contest_kind",
    "contest_position",
    "contest_leads",
    "votes_per_voter",
    "question",
    "option_position",
    "option_kind",
    "printed_name",
    "printed_short",
    "source_column",
    "party_key",
    "party_name",
    "party_short_name",
    "party_kind",
    "party_successor_of",
)
PLACE_COLUMNS: tuple[str, ...] = ("ars", "place_slug", "area_key", "name", "position")
UNIT_COLUMNS: tuple[str, ...] = (
    "ars",
    "election_slug",
    "unit_key",
    "area_key",
    "unit_position",
    "is_printed_total",
    "kind",
    "postal_mode",
    "number",
    "printed_name",
    "place_slug",
    "place_comparable",
    "place_break_reason_de",
    "place_break_reason_en",
    "place_evidence_de",
    "place_evidence_en",
    "source_ref",
)
TURNOUT_COLUMNS: tuple[str, ...] = (
    "ars",
    "election_slug",
    "unit_key",
    "contest_kind",
    "contest_position",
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
)
VOTE_COLUMNS: tuple[str, ...] = (
    "ars",
    "election_slug",
    "unit_key",
    "contest_kind",
    "contest_position",
    "option_position",
    "votes",
    "printed_share",
    "negative_note",
)
SEAT_COLUMNS: tuple[str, ...] = (
    "ars",
    "election_slug",
    "contest_kind",
    "contest_position",
    "option_position",
    "unit_key",
    "regular_seats",
    "awarded_seats",
    "seats",
    "direct_seats",
    "women",
    "men",
)
GAP_COLUMNS: tuple[str, ...] = (
    "ars",
    "position",
    "kind",
    "from_date",
    "to_date",
    "missing",
    "note_de",
    "note_en",
)
DATE_COLUMNS: tuple[str, ...] = (
    "ars",
    "position",
    "kind",
    "title_de",
    "title_en",
    "certainty",
    "year",
    "when_de",
    "when_en",
    "from_date",
    "to_date",
    "note_de",
    "note_en",
    "source_url",
    "checked_on",
)
COUNCIL_COLUMNS: tuple[str, ...] = (
    "ars",
    "seat_position",
    "election_slug",
    "as_of",
    "group_name",
    "party_key",
    "member_name",
    "role_de",
    "role_en",
    "since",
    "since_url",
    "profile_url",
    "source_url",
)
SOURCE_COLUMNS: tuple[str, ...] = (
    "ars",
    "election_slug",
    "source_id",
    "core_source_id",
    "role",
    "publisher",
    "title",
    "official_url",
    "sha256",
    "retrieved_on",
    "licence",
    "channel",
    "result_status",
    "reader",
    "load_version",
)
CHECK_COLUMNS: tuple[str, ...] = (
    "ars",
    "election_slug",
    "source_id",
    "name",
    "passed",
    "status",
    "accepted",
    "accepted_reason",
    "note",
)


def _opt_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value)
    return text if text != "" else None


def _opt_int(value: Any) -> int | None:
    return None if value is None else int(value)


def _opt_bool(value: Any) -> bool | None:
    return None if value is None else bool(value)


def _opt_date(value: Any) -> date | None:
    if value is None:
        return None
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value))


def normalize_printed_share(value: Any) -> Decimal | None:
    """Normalise ``printed_share`` to ``numeric(9,6)`` within ``[0, 100]``."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise ReleaseError(f"printed_share must be numeric or null, got {value!r}")
    try:
        dec = value if isinstance(value, Decimal) else Decimal(str(value))
    except InvalidOperation as exc:
        raise ReleaseError(f"Invalid printed_share value: {value!r}") from exc
    if not dec.is_finite() or dec < 0 or dec > 100:
        raise ReleaseError(f"printed_share out of range [0, 100]: {value!r}")
    quantized = dec.quantize(_SHARE_QUANT)
    if quantized != dec:
        raise ReleaseError(f"printed_share {value!r} exceeds declared scale of numeric(9,6)")
    return quantized


def _norm_election(r: Sequence[Any]) -> tuple[Any, ...]:
    return (
        str(r[0]).strip(),
        str(r[1]),
        str(r[2]),
        _opt_date(r[3]),
        int(r[4]),
        str(r[5]),
        str(r[6]),
        str(r[7]),
        str(r[8]),
        _opt_str(r[9]),
        str(r[10]),
        _opt_str(r[11]),
        _opt_str(r[12]),
    )


def _norm_option(r: Sequence[Any]) -> tuple[Any, ...]:
    return (
        str(r[0]).strip(),
        str(r[1]),
        str(r[2]),
        int(r[3]),
        bool(r[4]),
        _opt_int(r[5]),
        _opt_str(r[6]),
        int(r[7]),
        str(r[8]),
        str(r[9]),
        _opt_str(r[10]),
        str(r[11]),
        _opt_str(r[12]),
        _opt_str(r[13]),
        _opt_str(r[14]),
        _opt_str(r[15]),
        _opt_str(r[16]),
    )


def _norm_place(r: Sequence[Any]) -> tuple[Any, ...]:
    return (str(r[0]).strip(), str(r[1]), str(r[2]), str(r[3]), int(r[4]))


def _norm_unit(r: Sequence[Any]) -> tuple[Any, ...]:
    return (
        str(r[0]).strip(),
        str(r[1]),
        str(r[2]),
        str(r[3]),
        int(r[4]),
        bool(r[5]),
        str(r[6]),
        _opt_str(r[7]),
        _opt_str(r[8]),
        _opt_str(r[9]),
        _opt_str(r[10]),
        _opt_bool(r[11]),
        _opt_str(r[12]),
        _opt_str(r[13]),
        _opt_str(r[14]),
        _opt_str(r[15]),
        str(r[16]),
    )


def _norm_turnout(r: Sequence[Any]) -> tuple[Any, ...]:
    return (
        str(r[0]).strip(),
        str(r[1]),
        str(r[2]),
        str(r[3]),
        int(r[4]),
        *(_opt_int(v) for v in r[5:16]),
    )


def _norm_vote(r: Sequence[Any]) -> tuple[Any, ...]:
    return (
        str(r[0]).strip(),
        str(r[1]),
        str(r[2]),
        str(r[3]),
        int(r[4]),
        int(r[5]),
        _opt_int(r[6]),
        normalize_printed_share(r[7]),
        _opt_str(r[8]),
    )


def _norm_seat(r: Sequence[Any]) -> tuple[Any, ...]:
    return (
        str(r[0]).strip(),
        str(r[1]),
        str(r[2]),
        int(r[3]),
        int(r[4]),
        _opt_str(r[5]),
        *(_opt_int(v) for v in r[6:12]),
    )


def _norm_gap(r: Sequence[Any]) -> tuple[Any, ...]:
    return (
        str(r[0]).strip(),
        int(r[1]),
        str(r[2]),
        _opt_date(r[3]),
        _opt_date(r[4]),
        str(r[5]),
        str(r[6]),
        str(r[7]),
    )


def _norm_date(r: Sequence[Any]) -> tuple[Any, ...]:
    return (
        str(r[0]).strip(),
        int(r[1]),
        str(r[2]),
        str(r[3]),
        str(r[4]),
        str(r[5]),
        int(r[6]),
        str(r[7]),
        str(r[8]),
        _opt_date(r[9]),
        _opt_date(r[10]),
        _opt_str(r[11]),
        _opt_str(r[12]),
        str(r[13]),
        _opt_date(r[14]),
    )


def _norm_council(r: Sequence[Any]) -> tuple[Any, ...]:
    return (
        str(r[0]).strip(),
        int(r[1]),
        str(r[2]),
        _opt_date(r[3]),
        str(r[4]),
        _opt_str(r[5]),
        str(r[6]),
        _opt_str(r[7]),
        _opt_str(r[8]),
        _opt_date(r[9]),
        _opt_str(r[10]),
        _opt_str(r[11]),
        str(r[12]),
    )


def _norm_source(r: Sequence[Any]) -> tuple[Any, ...]:
    return (
        str(r[0]).strip(),
        str(r[1]),
        str(r[2]),
        str(r[3]),
        str(r[4]),
        str(r[5]),
        str(r[6]),
        str(r[7]),
        str(r[8]).strip(),
        _opt_date(r[9]),
        _opt_str(r[10]),
        str(r[11]),
        str(r[12]),
        str(r[13]),
        int(r[14]),
    )


def _norm_check(r: Sequence[Any]) -> tuple[Any, ...]:
    return (
        str(r[0]).strip(),
        str(r[1]),
        str(r[2]),
        str(r[3]),
        _opt_bool(r[4]),
        str(r[5]),
        bool(r[6]),
        _opt_str(r[7]),
        _opt_str(r[8]),
    )


RELEASE_EXPORTS: tuple[ReleaseTableExport, ...] = (
    ReleaseTableExport(
        name="elections",
        table_spec_file="published.wahlen_election.yaml",
        file="elections.csv",
        columns=ELECTION_COLUMNS,
        key=("ars", "slug"),
        normalize_row=_norm_election,
        sort_key=lambda r: (str(r[0]), r[3], int(r[4]), str(r[1])),
        allow_empty=True,
        references=(
            TableReference(
                ("ars", "slug", "primary_source_id"),
                "sources",
                ("ars", "election_slug", "source_id"),
            ),
            TableReference(("ars", "runs_after_slug"), "elections", ("ars", "slug")),
        ),
    ),
    ReleaseTableExport(
        name="options",
        table_spec_file="published.wahlen_option.yaml",
        file="options.csv",
        columns=OPTION_COLUMNS,
        key=("ars", "election_slug", "contest_kind", "contest_position", "option_position"),
        normalize_row=_norm_option,
        sort_key=lambda r: (str(r[0]), str(r[1]), str(r[2]), int(r[3]), int(r[7])),
        allow_empty=True,
        references=(TableReference(("ars", "election_slug"), "elections", ("ars", "slug")),),
    ),
    ReleaseTableExport(
        name="places",
        table_spec_file="published.wahlen_place.yaml",
        file="places.csv",
        columns=PLACE_COLUMNS,
        key=("ars", "place_slug"),
        normalize_row=_norm_place,
        sort_key=lambda r: (str(r[0]), int(r[4]), str(r[1])),
    ),
    ReleaseTableExport(
        name="units",
        table_spec_file="published.wahlen_unit.yaml",
        file="units.csv",
        columns=UNIT_COLUMNS,
        key=("ars", "election_slug", "unit_key"),
        normalize_row=_norm_unit,
        sort_key=lambda r: (str(r[0]), str(r[1]), int(r[4]), str(r[2])),
        allow_empty=True,
        references=(
            TableReference(("ars", "election_slug"), "elections", ("ars", "slug")),
            TableReference(("ars", "place_slug"), "places", ("ars", "place_slug")),
        ),
    ),
    ReleaseTableExport(
        name="turnout",
        table_spec_file="published.wahlen_turnout.yaml",
        file="turnout.csv",
        columns=TURNOUT_COLUMNS,
        key=("ars", "election_slug", "unit_key", "contest_kind", "contest_position"),
        normalize_row=_norm_turnout,
        sort_key=lambda r: (str(r[0]), str(r[1]), str(r[2]), str(r[3]), int(r[4])),
        parquet=True,
        allow_empty=True,
        references=(
            TableReference(("ars", "election_slug"), "elections", ("ars", "slug")),
            TableReference(
                ("ars", "election_slug", "unit_key"), "units", ("ars", "election_slug", "unit_key")
            ),
        ),
    ),
    ReleaseTableExport(
        name="votes",
        table_spec_file="published.wahlen_vote.yaml",
        file="votes.csv",
        columns=VOTE_COLUMNS,
        key=(
            "ars",
            "election_slug",
            "unit_key",
            "contest_kind",
            "contest_position",
            "option_position",
        ),
        normalize_row=_norm_vote,
        sort_key=lambda r: (str(r[0]), str(r[1]), str(r[2]), str(r[3]), int(r[4]), int(r[5])),
        parquet=True,
        allow_empty=True,
        references=(
            TableReference(("ars", "election_slug"), "elections", ("ars", "slug")),
            TableReference(
                ("ars", "election_slug", "unit_key"), "units", ("ars", "election_slug", "unit_key")
            ),
            TableReference(
                ("ars", "election_slug", "unit_key", "contest_kind", "contest_position"),
                "turnout",
                ("ars", "election_slug", "unit_key", "contest_kind", "contest_position"),
            ),
            TableReference(
                ("ars", "election_slug", "contest_kind", "contest_position", "option_position"),
                "options",
                ("ars", "election_slug", "contest_kind", "contest_position", "option_position"),
            ),
        ),
    ),
    ReleaseTableExport(
        name="seats",
        table_spec_file="published.wahlen_seat.yaml",
        file="seats.csv",
        columns=SEAT_COLUMNS,
        key=("ars", "election_slug", "contest_kind", "contest_position", "option_position"),
        normalize_row=_norm_seat,
        sort_key=lambda r: (str(r[0]), str(r[1]), str(r[2]), int(r[3]), int(r[4])),
        allow_empty=True,
        references=(
            TableReference(("ars", "election_slug"), "elections", ("ars", "slug")),
            TableReference(
                ("ars", "election_slug", "contest_kind", "contest_position", "option_position"),
                "options",
                ("ars", "election_slug", "contest_kind", "contest_position", "option_position"),
            ),
            TableReference(
                ("ars", "election_slug", "unit_key"), "units", ("ars", "election_slug", "unit_key")
            ),
        ),
    ),
    ReleaseTableExport(
        name="gaps",
        table_spec_file="published.wahlen_gap.yaml",
        file="gaps.csv",
        columns=GAP_COLUMNS,
        key=("ars", "position"),
        normalize_row=_norm_gap,
        sort_key=lambda r: (str(r[0]), int(r[1])),
        allow_empty=True,
    ),
    ReleaseTableExport(
        name="dates",
        table_spec_file="published.wahlen_date.yaml",
        file="dates.csv",
        columns=DATE_COLUMNS,
        key=("ars", "position"),
        normalize_row=_norm_date,
        sort_key=lambda r: (str(r[0]), int(r[1])),
        allow_empty=True,
    ),
    ReleaseTableExport(
        name="council",
        table_spec_file="published.wahlen_council.yaml",
        file="council.csv",
        columns=COUNCIL_COLUMNS,
        key=("ars", "seat_position"),
        normalize_row=_norm_council,
        sort_key=lambda r: (str(r[0]), int(r[1])),
        allow_empty=True,
    ),
    ReleaseTableExport(
        name="sources",
        table_spec_file="published.wahlen_source.yaml",
        file="sources.csv",
        columns=SOURCE_COLUMNS,
        key=("ars", "election_slug", "source_id"),
        normalize_row=_norm_source,
        sort_key=lambda r: (str(r[0]), str(r[1]), 0 if str(r[4]) == "primary" else 1, str(r[2])),
        references=(TableReference(("ars", "election_slug"), "elections", ("ars", "slug")),),
    ),
    ReleaseTableExport(
        name="checks",
        table_spec_file="published.wahlen_check.yaml",
        file="checks.csv",
        columns=CHECK_COLUMNS,
        key=("ars", "election_slug", "source_id", "name"),
        normalize_row=_norm_check,
        sort_key=lambda r: (str(r[0]), str(r[1]), str(r[2]), str(r[3])),
        references=(
            TableReference(
                ("ars", "election_slug", "source_id"),
                "sources",
                ("ars", "election_slug", "source_id"),
            ),
        ),
    ),
)
