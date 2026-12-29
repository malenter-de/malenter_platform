"""Reading anomaly-note classification and reader-facing messages for ``wahlen``.

Every note code emitted by ``election_files`` must be explicitly judged here:
informational notes, ballot-box merges, joint/cross-municipality postal
districts, mixed election kinds, postal voters inside ballot-box districts,
and area-key/district mismatches. Any unknown code stops the run.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from wahlen._anomaly_texts import (
    READER_NOTE_AREA_KEY_MISMATCH,
    READER_NOTE_COLLECTS_OTHER_POSTAL,
    READER_NOTE_INCLUDED_WITH_POSTAL,
    READER_NOTE_INTRA_MUNICIPALITY_POSTAL_OVERFLOW,
    READER_NOTE_MIXED_ELECTION_KINDS,
    READER_NOTE_MIXED_POSTAL_WITHOUT_POSTAL,
    READER_NOTE_OTHER_MUNICIPALITY_POSTAL,
    READER_NOTE_POSTAL_EXCEEDS_CARDS,
    READER_NOTE_POSTAL_IN_BALLOT_BOX,
    READER_NOTE_UNLINKED_POSTAL,
    READER_NOTE_UNSTATED_POSTAL_MODE,
    REASON_AREA_KEY_MISMATCH,
    REASON_INCLUDED_WITH_POSTAL,
    REASON_INTRA_MUNICIPALITY_POSTAL_OVERFLOW,
    REASON_MIXED_POSTAL_WITHOUT_POSTAL,
    REASON_OTHER_MUNICIPALITY_POSTAL,
    REASON_POSTAL_IN_BALLOT_BOX,
)
from wahlen.model import BilingualText, NoteRow, UnitRow
from wahlen.places import canonical_unit_number

# Informational note codes emitted by packages/election_files that do not
# invalidate district comparability on their own.
KNOWN_INFO_NOTE_CODES: frozenset[str] = frozenset(
    {
        "adjusted_figures",
        "turnout_breakdown_deviation",
        "negative_vote_count",
        "trailing_name_overflow",
        "special_district",
        "unassigned_voters_district",
        "unexpected_district_type",
        "unpaired_contest_row",
        "duplicate_unit_number_across_kinds",
        "duplicate_unit_number",
        # A name, a key or a heading was unclear; the figures were not.
        "ambiguous_leitband_name",
        "empty_option_column",
        "key_association_changed",
        # The reading says so in its fields as well (status, basis, election kind).
        "election_kind_unstated",
        "partial_repeat_election",
        "postal_mode_unstated",
        # Two printed figures disagree; the checks compare the figures themselves.
        "paired_turnout_mismatch",
        "votes_sum_mismatch",
        # What the publisher printed beside the figures, and which layout was read.
        "source_remark",
        "companion_remark",
        "headerless_layout",
        "no_printed_percents",
        # Parts of a workbook that hold no row of a district.
        "extra_sheet_ignored",
        "skipped_formula_total",
        "unmapped_empty_code_column",
        # The option carries every name of the shared code; a name no party answers to fails.
        "shared_option_code",
        # Area-total notes from election_files totals readers; missing totals are null in fields.
        "ballots_voters_mismatch",
        "empty_option_cell_verified_zero",
        "missing_option_votes",
        "missing_turnout_figure",
        "mixed_postal_basis",
        "municipality_level_mixed_postal",
        "postal_excluded_in_reference",
        "postal_included_in_ballot_boxes",
        "sub_state_coverage_only",
        "unsplit_postal_basis",
    }
)
NOTE_CODE_MERGED_BALLOT_BOX = "merged_ballot_box"
NOTE_CODE_JOINT_POSTAL_DISTRICT = "joint_postal_district"
NOTE_CODE_POSTAL_EXCEEDS_CARDS = "postal_district_exceeds_cards"
NOTE_CODE_UNLINKED_POSTAL = "unlinked_postal_district"
NOTE_CODE_COLLECTS_OTHER_POSTAL = "collects_other_postal_votes"
NOTE_CODE_MIXED_ELECTION_KINDS = "mixed_election_kinds"
NOTE_CODE_POSTAL_IN_BALLOT_BOX = "postal_voters_in_ballot_box_with_separate_postal"
NOTE_CODE_AREA_KEY_MISMATCH = "area_key_district_mismatch"
KNOWN_NOTE_CODES: frozenset[str] = KNOWN_INFO_NOTE_CODES | frozenset(
    {
        NOTE_CODE_MERGED_BALLOT_BOX,
        NOTE_CODE_JOINT_POSTAL_DISTRICT,
        NOTE_CODE_POSTAL_EXCEEDS_CARDS,
        NOTE_CODE_UNLINKED_POSTAL,
        NOTE_CODE_COLLECTS_OTHER_POSTAL,
        NOTE_CODE_MIXED_ELECTION_KINDS,
        NOTE_CODE_POSTAL_IN_BALLOT_BOX,
        NOTE_CODE_AREA_KEY_MISMATCH,
    }
)

_FEDERAL_MERGED_PARTNER_RE = re.compile(
    r"^Ballot box \S+ \(code \S+\) was counted in ([A-Za-z0-9]+) \((\d{8,14})\)$"
)
_WAHLEN_SH_MERGED_PARTNER_RE = re.compile(
    r"^Polling district \S+ \(\d{8,14}\) was counted in ([A-Za-z0-9]+)(?: / (\d{8,14}))?$"
)


def _area_key_ags(key: str) -> str:
    digits = key.strip()
    if len(digits) in (12, 14):
        return digits[:5] + digits[9:12]
    if len(digits) == 11:
        return digits[:5] + digits[8:11]
    return digits[:8]


class UnknownNoteCodeError(ValueError):
    """Raised when a reading carries a note code that ``wahlen`` does not recognise."""

    def __init__(self, code: str, *, source_ref: str | None = None) -> None:
        self.code = code
        self.source_ref = source_ref
        where = f" ({source_ref})" if source_ref else ""
        super().__init__(f"Unknown reading note code {code!r}{where}")


@dataclass(frozen=True)
class ElectionAnomalies:
    """Comparability flags derived from reading notes for one election."""

    counted_with_other_refs: frozenset[str]
    counted_with_other_all_ballot_boxes: bool
    counted_with_other_global: bool
    has_joint_postal: bool
    has_postal_exceeds_cards: bool = False
    has_unlinked_postal: bool = False
    collects_other_postal_refs: frozenset[str] = frozenset()
    collects_other_postal_all: bool = False
    collects_other_postal_within_municipality: bool = False
    has_mixed_election_kinds: bool = False
    postal_in_ballot_box_refs: frozenset[str] = frozenset()
    postal_in_ballot_box_all: bool = False
    area_key_mismatch_refs: frozenset[str] = frozenset()
    area_key_mismatch_all: bool = False
    has_unstated_postal_mode: bool = False
    has_included_with_postal: bool = False
    has_mixed_without_postal: bool = False

    @property
    def has_other_municipality_postal(self) -> bool:
        """Return whether a postal district carries votes of other municipalities."""
        return self.has_postal_exceeds_cards or self.has_unlinked_postal

    @property
    def has_collects_other_postal(self) -> bool:
        """Return whether any ballot box collects postal votes from other municipalities."""
        return (
            self.collects_other_postal_all or bool(self.collects_other_postal_refs)
        ) and not self.collects_other_postal_within_municipality

    @property
    def has_intra_municipality_postal_overflow(self) -> bool:
        """Return whether district-level postal overflow is covered by the municipality's cards."""
        return self.collects_other_postal_within_municipality and bool(
            self.collects_other_postal_refs
        )

    @property
    def municipality_withholds_percentages(self) -> bool:
        """Return whether municipality turnout and shares must be withheld."""
        return self.has_other_municipality_postal or self.has_collects_other_postal

    @property
    def has_postal_in_ballot_box(self) -> bool:
        """Return whether a ballot box records postal voters despite separate postal units."""
        return self.postal_in_ballot_box_all or bool(self.postal_in_ballot_box_refs)

    @property
    def has_area_key_mismatch(self) -> bool:
        """Return whether any unit has a conflicting area key and district number."""
        return self.area_key_mismatch_all or bool(self.area_key_mismatch_refs)

    def unit_counted_with_other(self, source_ref: str) -> bool:
        """Return whether a unit with ``source_ref`` was counted with another ballot box."""
        return (
            self.counted_with_other_global
            or self.counted_with_other_all_ballot_boxes
            or source_ref in self.counted_with_other_refs
        )

    def place_counted_with_other(self, units: Sequence[UnitRow]) -> bool:
        """Return whether any unit in a place was counted with another ballot box."""
        return (
            self.counted_with_other_global
            or self.counted_with_other_all_ballot_boxes
            or any(u.source_ref in self.counted_with_other_refs for u in units)
        )

    def unit_collects_other_postal(self, source_ref: str) -> bool:
        """Return whether a unit collects postal votes from other municipalities."""
        return self.collects_other_postal_all or source_ref in self.collects_other_postal_refs

    def place_collects_other_postal(self, units: Sequence[UnitRow]) -> bool:
        """Return whether any unit in a place collects postal votes from other municipalities."""
        return self.collects_other_postal_all or any(
            u.source_ref in self.collects_other_postal_refs for u in units
        )

    def place_postal_in_ballot_box(self, units: Sequence[UnitRow]) -> bool:
        """Return whether any unit in a place records postal voters despite separate postal."""
        return self.postal_in_ballot_box_all or any(
            u.source_ref in self.postal_in_ballot_box_refs for u in units
        )

    def place_area_key_mismatch(self, units: Sequence[UnitRow]) -> bool:
        """Return whether any unit in a place had an area-key/district mismatch."""
        return self.area_key_mismatch_all or any(
            u.source_ref in self.area_key_mismatch_refs for u in units
        )

    def municipality_extra_refusal(self) -> BilingualText | None:
        """Return an anomaly-specific refusal reason for municipality-level comparisons."""
        if self.municipality_withholds_percentages:
            return REASON_OTHER_MUNICIPALITY_POSTAL
        if self.has_included_with_postal:
            return REASON_INCLUDED_WITH_POSTAL
        if self.has_mixed_without_postal:
            return REASON_MIXED_POSTAL_WITHOUT_POSTAL
        return None

    def ballot_box_extra_refusal(self) -> BilingualText | None:
        """Return an anomaly-specific refusal reason for municipality ballot-box comparisons."""
        if self.has_postal_in_ballot_box:
            return REASON_POSTAL_IN_BALLOT_BOX
        return None

    def place_extra_refusal(self, units: Sequence[UnitRow]) -> BilingualText | None:
        """Return an anomaly-specific refusal reason for a place's share comparisons, if any."""
        if (
            self.place_collects_other_postal(units)
            and not self.has_intra_municipality_postal_overflow
        ):
            return REASON_OTHER_MUNICIPALITY_POSTAL
        if self.place_postal_in_ballot_box(units):
            return REASON_POSTAL_IN_BALLOT_BOX
        if self.place_area_key_mismatch(units):
            return REASON_AREA_KEY_MISMATCH
        return None

    def place_turnout_extra_refusal(self, units: Sequence[UnitRow]) -> BilingualText | None:
        """Return an anomaly-specific refusal reason for a place's turnout series, if any."""
        if self.has_intra_municipality_postal_overflow and self.place_collects_other_postal(units):
            return REASON_INTRA_MUNICIPALITY_POSTAL_OVERFLOW
        return None

    def reader_notes(self) -> tuple[BilingualText, ...]:
        """Return bilingual reader-facing notes required by active anomalies."""
        notes: list[BilingualText] = []
        if self.has_postal_exceeds_cards:
            notes.append(READER_NOTE_POSTAL_EXCEEDS_CARDS)
        if self.has_unlinked_postal:
            notes.append(READER_NOTE_UNLINKED_POSTAL)
        if self.has_collects_other_postal:
            notes.append(READER_NOTE_COLLECTS_OTHER_POSTAL)
        if self.has_intra_municipality_postal_overflow:
            notes.append(READER_NOTE_INTRA_MUNICIPALITY_POSTAL_OVERFLOW)
        if self.has_mixed_election_kinds:
            notes.append(READER_NOTE_MIXED_ELECTION_KINDS)
        if self.has_postal_in_ballot_box:
            notes.append(READER_NOTE_POSTAL_IN_BALLOT_BOX)
        if self.has_area_key_mismatch:
            notes.append(READER_NOTE_AREA_KEY_MISMATCH)
        if self.has_unstated_postal_mode:
            notes.append(READER_NOTE_UNSTATED_POSTAL_MODE)
        if self.has_included_with_postal:
            notes.append(READER_NOTE_INCLUDED_WITH_POSTAL)
        if self.has_mixed_without_postal:
            notes.append(READER_NOTE_MIXED_POSTAL_WITHOUT_POSTAL)
        return tuple(notes)


def _find_partner_ballot_box(
    message: str,
    ballot_boxes: Sequence[UnitRow],
    source_unit: UnitRow,
) -> UnitRow | None:
    text = message.strip()
    match = _FEDERAL_MERGED_PARTNER_RE.fullmatch(text) or _WAHLEN_SH_MERGED_PARTNER_RE.fullmatch(
        text
    )
    if match is None:
        return None
    partner_tok, partner_area = match.group(1), match.group(2)
    if partner_tok.lower() == "elsewhere":
        return None
    if partner_area is not None and _area_key_ags(partner_area) != _area_key_ags(
        source_unit.area_key
    ):
        return None
    token_canon = canonical_unit_number(partner_tok)
    if token_canon == canonical_unit_number(source_unit.number):
        return None
    candidates = [
        u
        for u in ballot_boxes
        if u.source_ref != source_unit.source_ref and canonical_unit_number(u.number) == token_canon
    ]
    if len(candidates) == 1:
        return candidates[0]
    return None


def inspect_anomalies(notes: Sequence[NoteRow], units: Sequence[UnitRow]) -> ElectionAnomalies:
    """Validate note codes and classify anomaly notes for one election.

    Raises:
        UnknownNoteCodeError: If any note carries a code not in ``KNOWN_NOTE_CODES``.
    """
    ballot_boxes = [u for u in units if u.kind == "ballot_box"]
    bb_by_ref = {u.source_ref: u for u in ballot_boxes}
    counted_refs: set[str] = set()
    counted_all_bb = False
    counted_global = False
    has_joint_postal = False
    has_postal_exceeds_cards = False
    has_unlinked_postal = False
    collects_other_refs: set[str] = set()
    collects_other_all = False
    has_mixed_election_kinds = False
    postal_in_bb_refs: set[str] = set()
    postal_in_bb_all = False
    area_mismatch_refs: set[str] = set()
    area_mismatch_all = False

    for note in notes:
        code = note.code.strip()
        if code not in KNOWN_NOTE_CODES:
            raise UnknownNoteCodeError(code, source_ref=note.source_ref)
        if code == NOTE_CODE_MERGED_BALLOT_BOX:
            src_unit = bb_by_ref.get(note.source_ref) if note.source_ref is not None else None
            if src_unit is not None:
                partner = _find_partner_ballot_box(note.message, ballot_boxes, src_unit)
                if partner is not None:
                    counted_refs.add(src_unit.source_ref)
                    counted_refs.add(partner.source_ref)
                else:
                    counted_all_bb = True
            else:
                counted_all_bb = True
                counted_global = True
        elif code == NOTE_CODE_JOINT_POSTAL_DISTRICT:
            has_joint_postal = True
        elif code == NOTE_CODE_POSTAL_EXCEEDS_CARDS:
            has_postal_exceeds_cards = True
        elif code == NOTE_CODE_UNLINKED_POSTAL:
            has_unlinked_postal = True
        elif code == NOTE_CODE_COLLECTS_OTHER_POSTAL:
            if note.source_ref is not None:
                collects_other_refs.add(note.source_ref)
            else:
                collects_other_all = True
        elif code == NOTE_CODE_MIXED_ELECTION_KINDS:
            has_mixed_election_kinds = True
        elif code == NOTE_CODE_POSTAL_IN_BALLOT_BOX:
            if note.source_ref is not None:
                postal_in_bb_refs.add(note.source_ref)
            else:
                postal_in_bb_all = True
        elif code == NOTE_CODE_AREA_KEY_MISMATCH:
            if note.source_ref is not None:
                area_mismatch_refs.add(note.source_ref)
            else:
                area_mismatch_all = True

    non_collect_bb = [
        u for u in ballot_boxes if not (collects_other_all or u.source_ref in collects_other_refs)
    ]
    has_unstated_postal_mode = any(u.postal_mode is None for u in non_collect_bb)
    bb_modes = {u.postal_mode for u in non_collect_bb}
    has_postal_units = any(u.kind == "postal" for u in units)
    has_other_muni = has_postal_exceeds_cards or has_unlinked_postal
    has_included_with_postal = (
        bool(non_collect_bb)
        and bb_modes == {"included"}
        and has_postal_units
        and not has_joint_postal
        and not has_other_muni
    )
    has_mixed_without_postal = (
        bool(non_collect_bb)
        and bb_modes == {"included", "separate"}
        and not has_postal_units
        and not has_joint_postal
        and not has_other_muni
    )
    within_muni_overflow = False
    if (
        bool(collects_other_refs)
        and not collects_other_all
        and not has_postal_units
        and not has_joint_postal
        and not has_other_muni
        and len(ballot_boxes) >= 2
        and collects_other_refs.issubset(bb_by_ref)
        and bool(non_collect_bb)
        and bb_modes == {"included"}
    ):
        turnouts = [u.contests[0].turnout for u in ballot_boxes if u.contests]
        if len(turnouts) == len(ballot_boxes) and all(
            t.entitled is not None
            and t.entitled_with_card is not None
            and t.voters is not None
            and t.voters_postal is not None
            for t in turnouts
        ):
            muni_postal = sum(t.voters_postal or 0 for t in turnouts)
            muni_cards = sum(
                (t.entitled_with_card or 0) + (t.entitled_added or 0) for t in turnouts
            )
            muni_voters = sum(t.voters or 0 for t in turnouts)
            muni_entitled = sum(t.entitled or 0 for t in turnouts)
            within_muni_overflow = 0 < muni_postal <= muni_cards and muni_voters <= muni_entitled

    return ElectionAnomalies(
        counted_with_other_refs=frozenset(counted_refs),
        counted_with_other_all_ballot_boxes=counted_all_bb,
        counted_with_other_global=counted_global,
        has_joint_postal=has_joint_postal,
        has_postal_exceeds_cards=has_postal_exceeds_cards,
        has_unlinked_postal=has_unlinked_postal,
        collects_other_postal_refs=frozenset(collects_other_refs),
        collects_other_postal_all=collects_other_all,
        collects_other_postal_within_municipality=within_muni_overflow,
        has_mixed_election_kinds=has_mixed_election_kinds,
        postal_in_ballot_box_refs=frozenset(postal_in_bb_refs),
        postal_in_ballot_box_all=postal_in_bb_all,
        area_key_mismatch_refs=frozenset(area_mismatch_refs),
        area_key_mismatch_all=area_mismatch_all,
        has_unstated_postal_mode=has_unstated_postal_mode,
        has_included_with_postal=has_included_with_postal,
        has_mixed_without_postal=has_mixed_without_postal,
    )


__all__ = [
    "KNOWN_INFO_NOTE_CODES",
    "KNOWN_NOTE_CODES",
    "NOTE_CODE_AREA_KEY_MISMATCH",
    "NOTE_CODE_COLLECTS_OTHER_POSTAL",
    "NOTE_CODE_JOINT_POSTAL_DISTRICT",
    "NOTE_CODE_MERGED_BALLOT_BOX",
    "NOTE_CODE_MIXED_ELECTION_KINDS",
    "NOTE_CODE_POSTAL_EXCEEDS_CARDS",
    "NOTE_CODE_POSTAL_IN_BALLOT_BOX",
    "NOTE_CODE_UNLINKED_POSTAL",
    "READER_NOTE_AREA_KEY_MISMATCH",
    "READER_NOTE_COLLECTS_OTHER_POSTAL",
    "READER_NOTE_INCLUDED_WITH_POSTAL",
    "READER_NOTE_INTRA_MUNICIPALITY_POSTAL_OVERFLOW",
    "READER_NOTE_MIXED_ELECTION_KINDS",
    "READER_NOTE_MIXED_POSTAL_WITHOUT_POSTAL",
    "READER_NOTE_OTHER_MUNICIPALITY_POSTAL",
    "READER_NOTE_POSTAL_IN_BALLOT_BOX",
    "READER_NOTE_UNSTATED_POSTAL_MODE",
    "REASON_AREA_KEY_MISMATCH",
    "REASON_INCLUDED_WITH_POSTAL",
    "REASON_INTRA_MUNICIPALITY_POSTAL_OVERFLOW",
    "REASON_MIXED_POSTAL_WITHOUT_POSTAL",
    "REASON_OTHER_MUNICIPALITY_POSTAL",
    "REASON_POSTAL_IN_BALLOT_BOX",
    "ElectionAnomalies",
    "UnknownNoteCodeError",
    "inspect_anomalies",
]
