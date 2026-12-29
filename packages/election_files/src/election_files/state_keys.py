"""Shared key parsing, election-kind resolution and column-driven postal-mode rules.

Used by state workbooks, municipal tables and portal CSV readers so key matching
never collides on suffixes, independent cities (kreisfreie Städte) are never
mislabeled as county elections, and ``postal_mode`` always comes strictly from
the file's own columns.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import date
from typing import Literal

from election_files.federal_columns import QueryKey
from election_files.reading import (
    AreaRef,
    ElectionFileError,
    ElectionKind,
    PostalMode,
    ReadingNote,
    ReadingValidationError,
    Turnout,
    Unit,
)

_STAT_KEY_RE = re.compile(r"^(\d{2})(\d{3})(\d{3,}(?:/[^\s/]+|[^\d/\s]\S*)?)$")
_HYPHEN_LOWER_BREAK_RE = re.compile(r"-\s*\n\s*(?=[a-zäöüß])")
_HYPHEN_UPPER_BREAK_RE = re.compile(r"-\s*\n\s*(?=[A-ZÄÖÜ])")
_WHITESPACE_RE = re.compile(r"\s+")
_WK_LABEL_RE = re.compile(r"^\s*(\d+)\s*[-–]\s*(.+?)\s*$")
_GERMAN_DATE_RE = re.compile(
    r"\b(\d{1,2})\.\s*(Januar|Februar|März|April|Mai|Juni|Juli|August|September|Oktober|November|Dezember)\s+(\d{4})\b",
    re.IGNORECASE,
)
_MONTHS_DE: dict[str, int] = {
    "januar": 1,
    "februar": 2,
    "märz": 3,
    "april": 4,
    "mai": 5,
    "juni": 6,
    "juli": 7,
    "august": 8,
    "september": 9,
    "oktober": 10,
    "november": 11,
    "dezember": 12,
}
# German states without Regierungsbezirke whose 3-digit AGS prefix (SS0) is fixed.
# Includes the official portal companion spelling "Schleswig-Holstien".
_FIXED_STATE_PREFIXES: tuple[tuple[str, str], ...] = (
    ("schleswig-holstein", "010"),
    ("schleswig-holstien", "010"),
    ("hamburg", "020"),
    ("bremen", "040"),
    ("saarland", "100"),
    ("berlin", "110"),
    ("brandenburg", "120"),
    ("mecklenburg-vorpommern", "130"),
    ("sachsen-anhalt", "150"),
    ("thüringen", "160"),
    ("thueringen", "160"),
)


def parse_german_date(text: str, *, filename: str, sheet_name: str) -> date | None:
    """Parse the first German long date (``DD. Monat YYYY``) in ``text``, refusing invalid dates."""
    dm = _GERMAN_DATE_RE.search(text)
    if not dm:
        return None
    try:
        return date(int(dm.group(3)), _MONTHS_DE[dm.group(2).lower()], int(dm.group(1)))
    except ValueError as exc:
        raise ElectionFileError(
            f"Invalid election date {dm.group(0)!r} in {filename} ({sheet_name}): {exc}"
        ) from exc


def infer_state_prefix_from_text(text: str) -> str | None:
    """Infer a fixed 3-digit German state prefix (``SS0``) from a title or header text."""
    low = text.lower()
    for name, prefix in _FIXED_STATE_PREFIXES:
        if name in low:
            return prefix
    return None


def split_constituency_ref(
    raw: str | None,
    *,
    election_kind: ElectionKind | None,
    state_code: str,
    county_key: str | None = None,
) -> tuple[str | None, str | None, str | None]:
    """Normalize a constituency field into ``(area_level, number_key, optional_name)``."""
    if not raw:
        return None, None, None
    text = raw.strip()
    if not text:
        return None, None, None
    if election_kind == "federal":
        level = "federal_constituency"
    elif election_kind == "state":
        level = "state_constituency"
    elif election_kind == "district_council":
        level = "county_constituency"
    else:
        level = "constituency"

    match = _WK_LABEL_RE.fullmatch(text)
    if match:
        num, name = match.group(1), match.group(2).strip()
        return level, num, name or None
    if text.isascii() and text.isdigit():
        if election_kind == "state" and len(text) == 4 and text.startswith(state_code):
            return level, str(int(text[2:])), None
        if (
            election_kind == "district_council"
            and county_key is not None
            and len(text) == 7
            and text.startswith(county_key)
        ):
            return level, str(int(text[5:])), None
        return level, text, None
    return level, text, None


def normalize_stat_association_key(raw: str | None, *, ags: str) -> str | None:
    """Normalize a statistical ``Ämterschlüssel`` (``AA`` or ``KKAA``) to 7-digit ``SS0KKAA``.

    Codes whose association digits are ``00`` (such as independent cities printed
    as ``0100`` / ``100``) carry no association and return ``None``.
    """
    if not raw:
        return None
    cleaned = raw.strip()
    if not cleaned.isascii() or not cleaned.isdigit() or not cleaned.strip("0"):
        return None
    if len(cleaned) <= 2:
        return f"{ags[:5]}{cleaned.zfill(2)}"
    if len(cleaned) in {3, 4}:
        padded = cleaned.zfill(4)
        if padded[2:] == "00":
            return None
        return f"{ags[:3]}{padded}"
    if len(cleaned) == 7:
        return None if cleaned.endswith("00") else cleaned
    return cleaned


@dataclass(frozen=True)
class ParsedStatKey:
    """Components extracted from an 8+ character statistical district key (``KKGGGNNN``)."""

    county: str
    municipality: str
    district_number: str
    is_postal_code: bool
    is_special_district: bool


def parse_statistical_key(raw: str, *, source_ref: str) -> ParsedStatKey:
    """Split a statistical district key such as ``77042001`` or ``77044007/2``."""
    text = raw.strip()
    if text.isascii() and text.isdigit():
        if len(text) < 7:
            raise ElectionFileError(
                f"Damaged short statistical district key {raw!r} ({source_ref})"
            )
        if len(text) == 7:
            text = text.zfill(8)
    match = _STAT_KEY_RE.fullmatch(text)
    if not match:
        raise ElectionFileError(f"Malformed statistical district key {raw!r} ({source_ref})")
    county, municipality, suffix = match.group(1), match.group(2), match.group(3)
    muni_num = int(municipality)
    is_postal = muni_num >= 900
    is_special = (not is_postal) and len(suffix) >= 1 and suffix[0] == "8"
    return ParsedStatKey(
        county=county,
        municipality=municipality,
        district_number=suffix,
        is_postal_code=is_postal,
        is_special_district=is_special,
    )


def normalize_portal_area_key(
    raw: str,
    *,
    source_ref: str,
) -> tuple[str, str, str | None, str | None]:
    """Normalize a portal key (5, 7, 8, 12, or 14 digits) without suffix collisions.

    Returns ``(area_key, ags, association_or_none, trailing_ward_or_none)``.
    - 5 digits (e.g. ``01001``): independent city -> ``area_key="01001000"``, ``ags="01001000"``.
    - 7 digits (e.g. ``0100201``): independent city + 2-digit sub-district -> ``"01002000"`` + ward ``"01"``.
    - 8 digits (e.g. ``99077042``): AGS -> ``area_key="99077042"``, ``ags="99077042"``.
    - 12 digits (e.g. ``990770042042``): ARS -> ``area_key=raw``, ``ags=raw[:5]+raw[9:12]``, ``assoc=raw[5:9]``.
    - 14 digits (e.g. ``99077004204214``): 12-digit ARS + 2-digit constituency/ward suffix.
    """
    cleaned = raw.strip()
    if not cleaned.isascii() or not cleaned.isdigit():
        raise ElectionFileError(f"Malformed official area key {raw!r} ({source_ref})")
    n = len(cleaned)
    if n == 5:
        ags = f"{cleaned}000"
        return ags, ags, None, None
    if n == 7:
        ags = f"{cleaned[:5]}000"
        return ags, ags, None, cleaned[5:7]
    if n == 8:
        return cleaned, cleaned, None, None
    if n == 12:
        ags = cleaned[:5] + cleaned[9:12]
        return cleaned, ags, cleaned[5:9], None
    if n == 14:
        ars = cleaned[:12]
        ags = ars[:5] + ars[9:12]
        return ars, ags, ars[5:9], cleaned[12:14]
    raise ElectionFileError(
        f"Unsupported official area key length ({n}) for {raw!r} ({source_ref})"
    )


def ags_matches_query(query: QueryKey, ags: str) -> bool:
    """Match strictly on the whole 8-digit AGS, never a trailing substring."""
    return len(ags) == 8 and ags == query.ags


def is_independent_city_ags(ags: str, *, association: str | None = None) -> bool:
    """Return True when an 8-digit German AGS denotes an independent city (kreisfreie Stadt).

    An association-level key (e.g. ``010545488000`` with non-zero association
    ``5488`` and municipality ``000``) is an Amt, not an independent city.
    """
    if len(ags) != 8 or ags[5:8] != "000":
        return False
    return not (association is not None and association.strip("0"))


def unit_election_kind_for_area(
    base_kind: ElectionKind | None,
    *,
    mixed_kreisfreie: bool,
    ags: str,
    association: str | None = None,
) -> ElectionKind | None:
    """Return the per-unit election kind for mixed county/independent-city files."""
    if not mixed_kreisfreie:
        return None
    if is_independent_city_ags(ags, association=association):
        return "municipal_council"
    return "district_council" if base_kind is None else base_kind


def resolve_reading_election_kind(
    base_kind: ElectionKind | None,
    *,
    mixed_kreisfreie: bool,
    units: list[Unit],
    printed_totals: list[Unit],
    notes: list[ReadingNote],
) -> ElectionKind | None:
    """Determine top-level ``election.kind`` without collapsing mixed files into one kind."""
    if not mixed_kreisfreie:
        return base_kind
    observed = {u.election_kind for u in (*units, *printed_totals) if u.election_kind is not None}
    if len(observed) == 1:
        single = next(iter(observed))
        units[:] = [
            replace(u, election_kind=None) if u.election_kind == single else u for u in units
        ]
        printed_totals[:] = [
            replace(u, election_kind=None) if u.election_kind == single else u
            for u in printed_totals
        ]
        return single
    if len(observed) > 1:
        notes.append(
            ReadingNote(
                code="mixed_election_kinds",
                message=(
                    "File combines municipal council elections in independent cities "
                    "(kreisfreie Städte) with county council elections in counties; "
                    "election.kind is left null and each unit carries its own election_kind"
                ),
            )
        )
        return None
    return None


def record_postal_district_card_note(
    *,
    postal_key: str,
    postal_voters: int,
    linked_municipalities: int,
    linked_cards: int,
    has_cards_col: bool,
    source_ref: str,
    notes: list[ReadingNote],
    assigned_to_municipality: bool = False,
) -> None:
    """Record a note when a postal district has no linked municipality or exceeds linked cards."""
    if linked_municipalities == 0:
        tail = (
            "kept under this municipality as assigned by the file"
            if assigned_to_municipality
            else "treated as a joint postal district"
        )
        notes.append(
            ReadingNote(
                code="unlinked_postal_district",
                message=(
                    f"Postal district {postal_key} records {postal_voters} postal voters "
                    f"and has no municipality linked to it in this file; {tail}"
                ),
                source_ref=source_ref,
            )
        )
        return
    if has_cards_col and postal_voters > linked_cards:
        if assigned_to_municipality:
            msg = (
                f"Postal district {postal_key} records {postal_voters} postal voters, "
                f"exceeding the {linked_cards} polling cards of {postal_key}; "
                "kept under this municipality as assigned by the file"
            )
        else:
            msg = (
                f"Postal district {postal_key} records {postal_voters} postal voters, "
                f"exceeding the {linked_cards} polling cards of linked "
                "municipalities; treated as a joint postal district"
            )
        notes.append(
            ReadingNote(
                code="postal_district_exceeds_cards",
                message=msg,
                source_ref=source_ref,
            )
        )


def make_turnout(
    *,
    filename: str,
    source_ref: str,
    entitled: int | None = None,
    entitled_without_card: int | None = None,
    entitled_with_card: int | None = None,
    entitled_added: int | None = None,
    voters: int | None = None,
    voters_without_card: int | None = None,
    voters_with_card: int | None = None,
    voters_ballot_box_with_card: int | None = None,
    voters_postal: int | None = None,
    invalid: int | None = None,
    valid: int | None = None,
) -> Turnout:
    """Build ``Turnout``, wrapping validation failures with file and row provenance."""
    try:
        return Turnout(
            entitled=entitled,
            entitled_without_card=entitled_without_card,
            entitled_with_card=entitled_with_card,
            entitled_added=entitled_added,
            voters=voters,
            voters_without_card=voters_without_card,
            voters_with_card=voters_with_card,
            voters_ballot_box_with_card=voters_ballot_box_with_card,
            voters_postal=voters_postal,
            invalid=invalid,
            valid=valid,
        )
    except ReadingValidationError as exc:
        raise ElectionFileError(f"{exc} in {filename} ({source_ref})") from exc


def check_turnout_parts(
    turnout: Turnout,
    *,
    is_postal_row: bool,
    filename: str,
    source_ref: str,
) -> None:
    """Verify printed ``entitled`` and ``voters`` totals against their printed parts.

    Postal rows whose printed parts are all empty or zero (e.g. coded CSV postal
    districts that leave ``B1``, ``B2a``, ``B2b`` at 0 while printing ``B``) pass.
    """
    if (
        turnout.entitled is not None
        and turnout.entitled_without_card is not None
        and turnout.entitled_with_card is not None
    ):
        ent_parts = (
            turnout.entitled_without_card
            + turnout.entitled_with_card
            + (turnout.entitled_added or 0)
        )
        if ent_parts != turnout.entitled:
            raise ElectionFileError(
                f"Entitled parts sum to {ent_parts}, printed entitled is {turnout.entitled} "
                f"in {filename} ({source_ref})"
            )

    if turnout.voters is not None and turnout.voters_without_card is not None:
        if turnout.voters_with_card is not None:
            vot_parts = turnout.voters_without_card + turnout.voters_with_card
            if not (is_postal_row and vot_parts == 0) and vot_parts != turnout.voters:
                raise ElectionFileError(
                    f"Voter parts sum to {vot_parts}, printed voters is {turnout.voters} "
                    f"in {filename} ({source_ref})"
                )
        elif turnout.voters_ballot_box_with_card is not None and turnout.voters_postal is not None:
            vot_parts = (
                turnout.voters_without_card
                + turnout.voters_ballot_box_with_card
                + turnout.voters_postal
            )
            if not (is_postal_row and vot_parts == 0) and vot_parts != turnout.voters:
                raise ElectionFileError(
                    f"Voter parts sum to {vot_parts}, printed voters is {turnout.voters} "
                    f"in {filename} ({source_ref})"
                )


def turnout_collects_other_postal_votes(turnout: Turnout) -> bool:
    """Return True when a ballot box's columns contradict 'with its own postal votes'."""
    postal = turnout.voters_postal
    if (
        postal is not None
        and postal > 0
        and turnout.entitled_with_card is not None
        and postal > turnout.entitled_with_card + (turnout.entitled_added or 0)
    ):
        return True
    return (
        turnout.entitled is not None
        and turnout.voters is not None
        and turnout.voters > turnout.entitled
    )


BallotBoxPostalClassification = Literal[
    "separate",
    "separate_with_postal_voters",
    "included",
    "collects_other",
    "unstated",
]


def classify_ballot_box_postal_mode(
    turnout: Turnout,
    *,
    has_postal_column: bool,
    has_separate_postal_unit: bool,
) -> BallotBoxPostalClassification:
    """Classify one ballot-box row's postal-vote basis strictly from its columns.

    Shared by both district readers (:func:`resolve_ballot_box_postal_mode`) and
    area-totals readers so municipality readings and state totals always apply
    the exact same rule.
    """
    if has_separate_postal_unit:
        if (turnout.voters_postal or 0) > 0:
            return "separate_with_postal_voters"
        return "separate"

    if has_postal_column:
        if turnout_collects_other_postal_votes(turnout):
            return "collects_other"
        if (turnout.voters_postal or 0) > 0:
            return "included"
        if turnout.voters_postal == 0 and turnout.entitled_with_card == 0:
            return "included"

    return "unstated"


def resolve_ballot_box_postal_mode(
    turnout: Turnout,
    *,
    has_postal_column: bool,
    has_separate_postal_unit: bool,
    area_key: str,
    source_ref: str,
    notes: list[ReadingNote],
    sole_collecting_district: str | None = None,
    file_has_postal_units: bool = False,
) -> PostalMode | None:
    """Derive ``postal_mode`` for a polling district strictly from the file's columns.

    Never inspects the year. Delegates classification to
    :func:`classify_ballot_box_postal_mode` and records diagnostic notes for
    ambiguous or contradictory rows.
    """
    classification = classify_ballot_box_postal_mode(
        turnout,
        has_postal_column=has_postal_column,
        has_separate_postal_unit=has_separate_postal_unit,
    )
    if classification == "separate":
        return "separate"
    if classification == "separate_with_postal_voters":
        notes.append(
            ReadingNote(
                code="postal_voters_in_ballot_box_with_separate_postal",
                message=(
                    f"Polling district in {area_key} records {turnout.voters_postal} postal "
                    "voters even though separate postal district(s) exist for this area"
                ),
                source_ref=source_ref,
            )
        )
        return "separate"
    if classification == "included":
        return "included"
    if classification == "collects_other":
        cards = (
            (turnout.entitled_with_card or 0) + (turnout.entitled_added or 0)
            if turnout.entitled_with_card is not None
            else None
        )
        notes.append(
            ReadingNote(
                code="collects_other_postal_votes",
                message=(
                    f"Polling district in {area_key} holds postal votes beyond its own "
                    f"polling cards/entitled (entitled={turnout.entitled}, "
                    f"cards={cards}, voters={turnout.voters}, "
                    f"voters_postal={turnout.voters_postal})"
                ),
                source_ref=source_ref,
            )
        )
        return None

    collector_hint = (
        f"; polling district {sole_collecting_district} collects additional postal votes "
        f"in {area_key}"
        if sole_collecting_district is not None
        else ""
    )
    postal_context = (
        "the file does not name the postal district"
        if file_has_postal_units
        else "no separate postal unit in file"
    )
    notes.append(
        ReadingNote(
            code="postal_mode_unstated",
            message=(
                f"File columns do not decide whether postal votes are included in polling "
                f"district for {area_key} (voters_postal={turnout.voters_postal}, "
                f"entitled_with_card={turnout.entitled_with_card}, {postal_context})"
                f"{collector_hint}"
            ),
            source_ref=source_ref,
        )
    )
    return None


def clean_wrapped_heading(raw: str) -> str:
    """Normalize line-wrapped spreadsheet headings, preserving real hyphens."""
    step1 = _HYPHEN_LOWER_BREAK_RE.sub("", raw)
    step2 = _HYPHEN_UPPER_BREAK_RE.sub("-", step1)
    return _WHITESPACE_RE.sub(" ", step2).strip()


def build_state_areas(
    *,
    ags: str,
    area_key: str,
    association: str | None = None,
    district_name: str | None = None,
    association_key: str | None = None,
    association_name: str | None = None,
    municipality_name: str | None = None,
    state_constituency_key: str | None = None,
    state_constituency_name: str | None = None,
    federal_constituency_key: str | None = None,
    federal_constituency_name: str | None = None,
    county_constituency_key: str | None = None,
    county_constituency_name: str | None = None,
    ward_key: str | None = None,
) -> tuple[AreaRef, ...]:
    """Build ordered administrative and electoral ``AreaRef`` entries for one unit."""
    areas: list[AreaRef] = [AreaRef(level="state", key=ags[:2], name=None)]
    if ags[2] != "0":
        areas.append(AreaRef(level="region", key=ags[:3], name=None))
    if not is_independent_city_ags(ags, association=association):
        areas.append(AreaRef(level="district", key=ags[:5], name=district_name))
    if association_key:
        areas.append(AreaRef(level="association", key=association_key, name=association_name))
    areas.append(AreaRef(level="municipality", key=area_key, name=municipality_name))
    if federal_constituency_key:
        areas.append(
            AreaRef(
                level="federal_constituency",
                key=federal_constituency_key,
                name=federal_constituency_name,
            )
        )
    if state_constituency_key:
        areas.append(
            AreaRef(
                level="state_constituency",
                key=state_constituency_key,
                name=state_constituency_name,
            )
        )
    if county_constituency_key:
        areas.append(
            AreaRef(
                level="county_constituency",
                key=county_constituency_key,
                name=county_constituency_name,
            )
        )
    if ward_key:
        areas.append(AreaRef(level="ward", key=ward_key, name=None))
    return tuple(areas)
