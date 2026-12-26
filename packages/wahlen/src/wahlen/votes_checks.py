"""Frozen data types and validation checks for direct votes records (``votes.toml``)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Literal

from wahlen.model import BilingualText, GapDef
from wahlen.records import rec_error

DirectVoteKind = Literal["municipal_referendum", "state_referendum"]
DirectVoteScope = Literal["municipality", "state"]
DirectVoteOutcome = Literal["accepted", "rejected", "quorum_missed", "unknown"]
DirectVoteAreaLevel = Literal["municipality", "county", "state"]
DirectVoteRuleLevel = Literal["municipality", "state"]

DIRECT_VOTE_KINDS = frozenset({"municipal_referendum", "state_referendum"})
DIRECT_VOTE_SCOPES = frozenset({"municipality", "state"})
DIRECT_VOTE_OUTCOMES = frozenset({"accepted", "rejected", "quorum_missed", "unknown"})
DIRECT_VOTE_AREA_LEVELS = frozenset({"municipality", "county", "state"})
DIRECT_VOTE_RULE_LEVELS = frozenset({"municipality", "state"})


@dataclass(frozen=True)
class DirectVoteOption:
    """One selectable choice on the ballot of a direct vote."""

    name: BilingualText
    text: BilingualText


@dataclass(frozen=True)
class DirectVoteResult:
    """Official result of a direct vote for one named area and level."""

    area_name: BilingualText
    area_level: DirectVoteAreaLevel
    entitled: int | None
    voters: int | None
    invalid: int | None
    valid: int | None
    votes: tuple[int, ...] | None
    source_url: str
    source_title: BilingualText
    source_ref: str


@dataclass(frozen=True)
class DirectVote:
    """One municipal or state referendum entry from ``votes.toml``."""

    kind: DirectVoteKind
    vote_date: date
    title: BilingualText
    question_note: BilingualText
    scope: DirectVoteScope
    outcome: DirectVoteOutcome
    note: BilingualText | None
    checked_on: date
    source_url: str | None
    source_title: BilingualText | None
    options: tuple[DirectVoteOption, ...]
    results: tuple[DirectVoteResult, ...]


@dataclass(frozen=True)
class DirectVotePetition:
    """One petition held inadmissible with an official source."""

    year: int
    petition_date: date | None
    title: BilingualText
    note: BilingualText
    source_url: str
    source_title: BilingualText
    checked_on: date | None = None


@dataclass(frozen=True)
class DirectVoteRule:
    """How a municipal or state referendum comes about, from an official source."""

    level: DirectVoteRuleLevel
    title: BilingualText
    steps: tuple[BilingualText, ...]
    source_url: str
    source_title: BilingualText
    as_of: date
    checked_on: date


@dataclass(frozen=True)
class DirectVotesConfig:
    """Parsed ``votes.toml`` file."""

    path: Path
    votes: tuple[DirectVote, ...]
    petitions: tuple[DirectVotePetition, ...]
    rules: tuple[DirectVoteRule, ...]


def check_result_counts(
    entitled: int | None,
    voters: int | None,
    invalid: int | None,
    valid: int | None,
    votes: tuple[int, ...] | None,
    *,
    path: Path,
    res_label: str,
) -> None:
    """Check every pair of printed counts that is present in one area result."""
    if voters is not None and entitled is not None and voters > entitled:
        raise rec_error(path, res_label, f"voters ({voters}) exceed entitled voters ({entitled}).")
    if (
        voters is not None
        and valid is not None
        and invalid is not None
        and voters != valid + invalid
    ):
        raise rec_error(
            path,
            res_label,
            f"voters ({voters}) do not equal valid ({valid}) + invalid ({invalid}).",
        )
    if (
        valid is not None
        and invalid is not None
        and entitled is not None
        and valid + invalid > entitled
    ):
        raise rec_error(
            path,
            res_label,
            f"valid ({valid}) + invalid ({invalid}) exceed entitled voters ({entitled}).",
        )
    opt_sum = sum(votes) if votes is not None else None
    if opt_sum is not None and valid is not None and opt_sum != valid:
        raise rec_error(
            path,
            res_label,
            f"valid votes ({valid}) do not equal the sum of option votes ({opt_sum}).",
        )
    if opt_sum is not None and invalid is not None:
        if voters is not None and opt_sum + invalid != voters:
            raise rec_error(
                path,
                res_label,
                f"option votes ({opt_sum}) + invalid ({invalid}) do not equal voters ({voters}).",
            )
        if entitled is not None and opt_sum + invalid > entitled:
            raise rec_error(
                path,
                res_label,
                f"option votes ({opt_sum}) + invalid ({invalid}) exceed entitled voters ({entitled}).",
            )
    for name, val in (
        ("option votes", opt_sum),
        ("valid votes", valid),
        ("invalid votes", invalid),
    ):
        if val is None:
            continue
        if voters is not None and val > voters:
            raise rec_error(path, res_label, f"{name} ({val}) exceed voters ({voters}).")
        if entitled is not None and val > entitled:
            raise rec_error(path, res_label, f"{name} ({val}) exceed entitled voters ({entitled}).")


def _check_not_future(value: date, *, today: date, path: Path, label: str, field: str) -> None:
    if value > today:
        raise rec_error(
            path,
            label,
            f"field {field!r} ({value.isoformat()}) is in the future (after {today.isoformat()}).",
        )


def validate_votes_dates(config: DirectVotesConfig, *, today: date) -> None:
    """Refuse any date in ``votes.toml`` that lies after ``today``."""
    for idx, vote in enumerate(config.votes):
        label = f"vote[{idx}] ({vote.kind}, {vote.vote_date.isoformat()})"
        _check_not_future(vote.vote_date, today=today, path=config.path, label=label, field="date")
        _check_not_future(
            vote.checked_on, today=today, path=config.path, label=label, field="checked_on"
        )

    for idx, petition in enumerate(config.petitions):
        label = (
            f"petition[{idx}] ({petition.petition_date.isoformat()})"
            if petition.petition_date is not None
            else f"petition[{idx}] ({petition.year})"
        )
        if petition.petition_date is not None:
            _check_not_future(
                petition.petition_date, today=today, path=config.path, label=label, field="date"
            )
        elif petition.year > today.year:
            raise rec_error(
                config.path,
                label,
                f"field 'year' ({petition.year}) is in the future (after {today.year}).",
            )
        if petition.checked_on is not None:
            _check_not_future(
                petition.checked_on, today=today, path=config.path, label=label, field="checked_on"
            )

    for idx, rule in enumerate(config.rules):
        label = f"rule[{idx}] ({rule.level})"
        _check_not_future(rule.as_of, today=today, path=config.path, label=label, field="as_of")
        _check_not_future(
            rule.checked_on, today=today, path=config.path, label=label, field="checked_on"
        )


def validate_votes_against_gaps(
    config: DirectVotesConfig,
    gaps: Sequence[GapDef],
) -> None:
    """Require a matching ``gaps.toml`` entry for every direct vote with outcome ``unknown``."""
    gaps_path = config.path.parent / "gaps.toml"
    for idx, vote in enumerate(config.votes):
        if vote.outcome != "unknown":
            continue
        has_gap = any(
            gap.kind == vote.kind and gap.from_date <= vote.vote_date <= gap.to_date for gap in gaps
        )
        if not has_gap:
            label = f"vote[{idx}] ({vote.kind}, {vote.vote_date.isoformat()})"
            raise rec_error(
                config.path,
                label,
                f"has outcome 'unknown', but {gaps_path} lacks a gap for kind "
                f"{vote.kind!r} on {vote.vote_date.isoformat()}.",
            )
