"""Turnout-part verification and ballot-box postal classification for state readers."""

from __future__ import annotations

from typing import Literal

from election_files.reading import ElectionFileError, PostalMode, ReadingNote, Turnout

BallotBoxPostalClassification = Literal[
    "separate",
    "separate_with_postal_voters",
    "included",
    "collects_other",
    "unstated",
]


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

    if (
        turnout.voters_with_card is not None
        and turnout.voters_ballot_box_with_card is not None
        and turnout.voters_postal is not None
    ):
        card_parts = turnout.voters_ballot_box_with_card + turnout.voters_postal
        if not (is_postal_row and card_parts == 0) and card_parts != turnout.voters_with_card:
            raise ElectionFileError(
                f"Voter-with-card parts sum to {card_parts}, printed voters_with_card is "
                f"{turnout.voters_with_card} in {filename} ({source_ref})"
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
