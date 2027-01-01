"""Structural option checks, cross-unit pointers and total postal-mode rules.

Keeps M1 (never guess postal_mode), M2 (merged ballot boxes and joint postal
districts) and M3 (empty option columns, unknown numeric trailing headings and
vote-sum mismatch notes) isolated from CSV decoding and ZIP orchestration.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from election_files.reading import (
    Contest,
    Option,
    OptionSeat,
    OptionVote,
    PostalMode,
    ReadingNote,
    SeatAllocation,
    UnitContestResult,
    UnitKind,
    UnknownColumnError,
)


@dataclass(frozen=True)
class RowCheckInput:
    """Minimal row view passed to option validation."""

    source_ref: str
    contest_results: tuple[UnitContestResult, ...]


def validate_contest_options(
    contests: tuple[Contest, ...],
    rows: Sequence[RowCheckInput],
    *,
    member_name: str,
    full_file_check: Callable[[int, Sequence[Option]], tuple[list[Option], bool]] | None = None,
) -> tuple[tuple[Contest, ...], list[tuple[UnitContestResult, ...]], list[ReadingNote]]:
    """Verify option headings against the rows read (M3).

    - Any option column empty in every row read is omitted from ``contests`` and
      named in an ``empty_option_column`` note.
    - If omitting exactly one heading makes all otherwise mismatched rows add up
      to ``valid`` without breaking any valid row, that heading is not an option
      and ``UnknownColumnError`` is raised naming it.
    - Remaining rows whose options do not add up to ``valid`` receive a
      ``votes_sum_mismatch`` note.
    """
    notes: list[ReadingNote] = []
    if not rows:
        return contests, [r.contest_results for r in rows], notes

    new_contests: list[Contest] = []
    per_row_results: list[list[UnitContestResult]] = [[] for _ in rows]

    for c_idx, contest in enumerate(contests):
        # 1. Detect headings that carry neither votes nor seats in any row read.
        seen_positions: set[int] = set()
        for row in rows:
            uc_in = row.contest_results[c_idx]
            for vote in uc_in.votes:
                seen_positions.add(vote.option_position)
            if uc_in.seats is not None:
                for seat in uc_in.seats.options:
                    seen_positions.add(seat.option_position)

        kept_options: list[Option] = []
        pos_remap: dict[int, int] = {}
        for opt in contest.options:
            if opt.position not in seen_positions:
                notes.append(
                    ReadingNote(
                        code="empty_option_column",
                        message=(
                            f"Heading {opt.source_column!r} is empty in every row read "
                            "and omitted from options"
                        ),
                        source_ref=member_name,
                    )
                )
            else:
                new_pos = len(kept_options) + 1
                pos_remap[opt.position] = new_pos
                kept_options.append(
                    Option(
                        position=new_pos,
                        kind=opt.kind,
                        printed_name=opt.printed_name,
                        printed_short=opt.printed_short,
                        source_column=opt.source_column,
                    )
                )

        remapped_contest = Contest(
            kind=contest.kind,
            position=contest.position,
            options=tuple(kept_options),
            votes_per_voter=contest.votes_per_voter,
            question=contest.question,
        )

        # 2. Check option sums against printed valid votes on every row read.
        remapped_ucs: list[UnitContestResult] = []
        mismatched_indices: list[tuple[int, int, int]] = []  # (row_idx, row_sum, valid)
        valid_row_indices: list[int] = []

        for r_idx, row in enumerate(rows):
            uc = row.contest_results[c_idx]
            remapped_votes = tuple(
                OptionVote(
                    option_position=pos_remap[v.option_position],
                    votes=v.votes,
                    printed_share=v.printed_share,
                )
                for v in uc.votes
                if v.option_position in pos_remap
            )
            remapped_seats: SeatAllocation | None = None
            if uc.seats is not None:
                remapped_seats = SeatAllocation(
                    regular=uc.seats.regular,
                    awarded=uc.seats.awarded,
                    options=tuple(
                        OptionSeat(
                            option_position=pos_remap[s.option_position],
                            seats=s.seats,
                            direct_seats=s.direct_seats,
                            women=s.women,
                            men=s.men,
                        )
                        for s in uc.seats.options
                        if s.option_position in pos_remap
                    ),
                )
            new_uc = UnitContestResult(
                contest_kind=uc.contest_kind,
                contest_position=uc.contest_position,
                turnout=uc.turnout,
                votes=remapped_votes,
                seats=remapped_seats,
            )
            remapped_ucs.append(new_uc)
            if new_uc.turnout.valid is not None:
                row_sum = sum(v.votes for v in new_uc.votes if v.votes is not None)
                if row_sum != new_uc.turnout.valid:
                    mismatched_indices.append((r_idx, row_sum, new_uc.turnout.valid))
                else:
                    valid_row_indices.append(r_idx)
            elif any(v.votes is not None for v in new_uc.votes):
                row_sum = sum(v.votes for v in new_uc.votes if v.votes is not None)
                notes.append(
                    ReadingNote(
                        code="votes_sum_mismatch",
                        message=(
                            f"Option votes sum to {row_sum}, printed valid is missing "
                            f"({remapped_contest.kind})"
                        ),
                        source_ref=rows[r_idx].source_ref,
                        amount=row_sum,
                        contest=remapped_contest.kind,
                    )
                )

        if mismatched_indices:
            offenders = _find_single_non_option_headings(
                remapped_contest.options, remapped_ucs, mismatched_indices, valid_row_indices
            )
            has_valid_row = bool(valid_row_indices)
            if full_file_check is not None:
                offenders, file_has_valid = full_file_check(c_idx, offenders)
                has_valid_row = has_valid_row or file_has_valid
            if len(offenders) == 1:
                raise UnknownColumnError(offenders[0].source_column, member=member_name)
            if not has_valid_row:
                suspects = _suspect_headings_when_no_row_matches(
                    remapped_contest.options, remapped_ucs, mismatched_indices, offenders
                )
                raise UnknownColumnError(", ".join(suspects), member=member_name)
            for r_idx, row_sum, valid_val in mismatched_indices:
                notes.append(
                    ReadingNote(
                        code="votes_sum_mismatch",
                        message=(
                            f"Option votes sum to {row_sum}, printed valid is {valid_val} "
                            f"({remapped_contest.kind})"
                        ),
                        source_ref=rows[r_idx].source_ref,
                        amount=row_sum - valid_val,
                        contest=remapped_contest.kind,
                    )
                )

        new_contests.append(remapped_contest)
        for r_idx, new_uc in enumerate(remapped_ucs):
            per_row_results[r_idx].append(new_uc)

    return tuple(new_contests), [tuple(ucs) for ucs in per_row_results], notes


def _find_single_non_option_headings(
    options: tuple[Option, ...],
    ucs: list[UnitContestResult],
    mismatched_indices: list[tuple[int, int, int]],
    valid_row_indices: list[int],
) -> list[Option]:
    """Return options whose omission alone fixes all mismatched rows without breaking valid ones."""
    vote_maps = [{v.option_position: v.votes for v in uc.votes} for uc in ucs]
    offenders: list[Option] = []
    for opt in options:
        pos = opt.position
        fixes_all = all(
            (row_sum - (vote_maps[r_idx].get(pos) or 0)) == valid_val
            for r_idx, row_sum, valid_val in mismatched_indices
        )
        if not fixes_all:
            continue
        keeps_valid = all((vote_maps[r_idx].get(pos) or 0) == 0 for r_idx in valid_row_indices)
        if keeps_valid:
            offenders.append(opt)
    return offenders


def _suspect_headings_when_no_row_matches(
    options: tuple[Option, ...],
    ucs: list[UnitContestResult],
    mismatched_indices: list[tuple[int, int, int]],
    single_offenders: list[Option],
) -> list[str]:
    """Identify the heading(s) that could explain why zero rows add up to ``valid``."""
    if single_offenders:
        return [opt.source_column for opt in single_offenders]

    vote_maps = [{v.option_position: v.votes for v in uc.votes} for uc in ucs]
    pair_suspects: list[str] = []
    seen: set[str] = set()
    for i, opt_a in enumerate(options):
        pos_a = opt_a.position
        for opt_b in options[i + 1 :]:
            pos_b = opt_b.position
            fixes_all = all(
                (row_sum - (vote_maps[r_idx].get(pos_a) or 0) - (vote_maps[r_idx].get(pos_b) or 0))
                == valid_val
                for r_idx, row_sum, valid_val in mismatched_indices
            )
            if fixes_all:
                for heading in (opt_a.source_column, opt_b.source_column):
                    if heading not in seen:
                        seen.add(heading)
                        pair_suspects.append(heading)
    if pair_suspects:
        return pair_suspects
    return [opt.source_column for opt in options]


def resolve_total_kind_and_mode(
    unit_kind_code: str,
    *,
    scope: tuple[str, str | None],
    total_voters: int | None,
    own_postal_scopes: frozenset[tuple[str, str | None]],
    peer_bb_voters: Mapping[tuple[str, str | None], int] | None,
    peer_postal_voters: Mapping[tuple[str, str | None], int] | None,
    peer_postal_scopes: frozenset[tuple[str, str | None]] | None,
    area_key: str,
    source_ref: str,
) -> tuple[UnitKind, PostalMode | None, ReadingNote | None]:
    """Classify municipality-level rows without ever guessing postal coverage (M1)."""
    if unit_kind_code == "5":
        return "postal", None, None

    has_own_postal = scope in own_postal_scopes
    if (
        peer_bb_voters is not None
        and peer_postal_voters is not None
        and peer_postal_scopes is not None
    ):
        has_bb = scope in peer_bb_voters
        has_peer_postal = scope in peer_postal_scopes
        if total_voters is not None and has_bb:
            bb_voters = peer_bb_voters[scope]
            po_voters = peer_postal_voters.get(scope, 0)
            if (
                has_peer_postal
                and po_voters > 0
                and not has_own_postal
                and total_voters == bb_voters + po_voters
            ):
                return "total", "included", None
            if total_voters == bb_voters and (
                has_own_postal or (has_peer_postal and po_voters > 0)
            ):
                return "total", "excluded", None
            return (
                "total",
                None,
                ReadingNote(
                    code="postal_mode_unstated",
                    message=(
                        f"File does not state whether postal votes are included in municipality "
                        f"total for {area_key}"
                    ),
                    source_ref=source_ref,
                ),
            )
        if has_own_postal:
            return "total", "excluded", None
        return (
            "total",
            None,
            ReadingNote(
                code="postal_mode_unstated",
                message=(
                    f"File does not state whether postal votes are included in municipality "
                    f"total for {area_key}"
                ),
                source_ref=source_ref,
            ),
        )

    if has_own_postal:
        return "total", "excluded", None
    return (
        "total",
        None,
        ReadingNote(
            code="postal_mode_unstated",
            message=(
                f"File does not state whether postal votes are included in municipality "
                f"total for {area_key}"
            ),
            source_ref=source_ref,
        ),
    )
