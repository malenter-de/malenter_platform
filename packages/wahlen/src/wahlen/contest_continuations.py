"""Generic contest-continuation rules when an election kind shifts ballot structure.

Loads ``data/election_kinds.toml`` so an election kind that moved from a single
vote to a two-vote ballot forms one continuous party-vote series without
hardcoding any state, municipality, year, or party in code.
"""

from __future__ import annotations

import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any, cast

from election_files import ContestKind, ElectionKind
from election_files.reading import CONTEST_KINDS, ELECTION_KINDS
from malenter.instance import field_error, require_non_empty_str
from wahlen.model import BilingualText

_DATA_DIR = Path(__file__).resolve().parent / "data"
_ELECTION_KINDS_PATH = _DATA_DIR / "election_kinds.toml"


@dataclass(frozen=True)
class ContestContinuation:
    """Declared continuation of ``from_contest`` into ``to_contest`` for one election kind."""

    election_kind: ElectionKind
    from_contest: ContestKind
    to_contest: ContestKind
    evidence: str


@dataclass(frozen=True)
class ActiveContestTransition:
    """Observed ballot-structure transition computed from the loaded elections of one kind."""

    continuation: ContestContinuation
    last_from_year: int
    first_to_year: int

    @property
    def contest_map(self) -> Mapping[ContestKind, ContestKind]:
        """Return the ``{from_contest: to_contest}`` mapping for series canonicalisation."""
        return {self.continuation.from_contest: self.continuation.to_contest}

    def reader_note(self) -> BilingualText:
        """Return the bilingual reader note naming both transition years from the data."""
        if (
            self.continuation.from_contest == "single"
            and self.continuation.to_contest == "second_vote"
        ):
            return BilingualText(
                de=(
                    f"Bis {self.last_from_year} hatte man eine Stimme, seit "
                    f"{self.first_to_year} zwei. Verglichen wird mit der Zweitstimme."
                ),
                en=(
                    f"Until {self.last_from_year} voters had one vote, since "
                    f"{self.first_to_year} two. Comparisons are made against the second vote."
                ),
            )
        return BilingualText(
            de=(
                f"Bis {self.last_from_year} galt ein anderer Stimmtyp als ab "
                f"{self.first_to_year}; die Reihe wird fortgeführt."
            ),
            en=(
                f"Until {self.last_from_year} a different vote type applied than from "
                f"{self.first_to_year}; the series continues across the change."
            ),
        )


@dataclass(frozen=True)
class ContestContinuationRegistry:
    """Lookup table of declared contest continuations keyed by election kind."""

    by_kind: Mapping[ElectionKind, tuple[ContestContinuation, ...]]

    def active_transitions(
        self,
        prepared_elections: Sequence[Any],
    ) -> dict[ElectionKind, ActiveContestTransition]:
        """Compute active transitions for every election kind present in ``prepared_elections``."""
        active: dict[ElectionKind, ActiveContestTransition] = {}
        for kind, rules in self.by_kind.items():
            of_kind = sorted(
                (pe for pe in prepared_elections if pe.election.kind == kind),
                key=lambda pe: (pe.election.election_date, pe.election.slug),
            )
            if not of_kind:
                continue
            for rule in rules:
                from_years = [
                    pe.election.election_date.year
                    for pe in of_kind
                    if any(c.contest.kind == rule.from_contest for c in pe.result_contests)
                    and not any(c.contest.kind == rule.to_contest for c in pe.result_contests)
                ]
                to_years = [
                    pe.election.election_date.year
                    for pe in of_kind
                    if any(c.contest.kind == rule.to_contest for c in pe.result_contests)
                ]
                if not from_years or not to_years:
                    continue
                last_from = max(from_years)
                later_to = [y for y in to_years if y > last_from]
                if not later_to:
                    continue
                active[kind] = ActiveContestTransition(
                    continuation=rule,
                    last_from_year=last_from,
                    first_to_year=min(later_to),
                )
                break
        return active


def parse_contest_continuations(
    raw: Mapping[str, Any],
    path: Path,
) -> ContestContinuationRegistry:
    """Parse ``election_kinds.toml`` into a :class:`ContestContinuationRegistry`."""
    items = raw.get("contest_continuation", [])
    if not isinstance(items, list):
        raise field_error(path, "contest_continuation", "must be a list of tables")
    by_kind: dict[ElectionKind, list[ContestContinuation]] = {}
    for idx, item in enumerate(items):
        p = f"contest_continuation[{idx}]"
        if not isinstance(item, Mapping):
            raise field_error(path, p, "must be a table")
        ek_raw = require_non_empty_str(item, "election_kind", path, f"{p}.election_kind")
        if ek_raw not in ELECTION_KINDS:
            raise field_error(path, f"{p}.election_kind", f"unknown election kind {ek_raw!r}")
        from_raw = require_non_empty_str(item, "from_contest", path, f"{p}.from_contest")
        if from_raw not in CONTEST_KINDS:
            raise field_error(path, f"{p}.from_contest", f"unknown contest kind {from_raw!r}")
        to_raw = require_non_empty_str(item, "to_contest", path, f"{p}.to_contest")
        if to_raw not in CONTEST_KINDS:
            raise field_error(path, f"{p}.to_contest", f"unknown contest kind {to_raw!r}")
        if from_raw == to_raw:
            raise field_error(path, p, "from_contest and to_contest must differ")
        evidence = require_non_empty_str(item, "evidence", path, f"{p}.evidence")
        ek = cast("ElectionKind", ek_raw)
        by_kind.setdefault(ek, []).append(
            ContestContinuation(
                election_kind=ek,
                from_contest=cast("ContestKind", from_raw),
                to_contest=cast("ContestKind", to_raw),
                evidence=evidence,
            )
        )
    return ContestContinuationRegistry(by_kind={k: tuple(v) for k, v in by_kind.items()})


@cache
def load_contest_continuations() -> ContestContinuationRegistry:
    """Load package-level contest continuations from ``data/election_kinds.toml``."""
    if not _ELECTION_KINDS_PATH.is_file():
        return ContestContinuationRegistry(by_kind={})
    raw = tomllib.loads(_ELECTION_KINDS_PATH.read_text(encoding="utf-8"))
    return parse_contest_continuations(raw, _ELECTION_KINDS_PATH)


def contest_map_for_kind(
    kind: ElectionKind,
    active_continuations: Mapping[ElectionKind, ActiveContestTransition],
) -> Mapping[ContestKind, ContestKind]:
    """Return the canonicalisation map for ``kind`` (empty when no transition is active)."""
    tr = active_continuations.get(kind)
    return {} if tr is None else tr.contest_map


def resolve_prev_contest[T](
    prev_map: Mapping[ContestKind, T],
    curr_contest_kind: ContestKind,
    election_kind: ElectionKind,
    active_continuations: Mapping[ElectionKind, ActiveContestTransition],
) -> T | None:
    """Return the matching previous-election contest, following an active continuation."""
    direct = prev_map.get(curr_contest_kind)
    if direct is not None:
        return direct
    tr = active_continuations.get(election_kind)
    if tr is not None and tr.continuation.to_contest == curr_contest_kind:
        return prev_map.get(tr.continuation.from_contest)
    return None


__all__ = [
    "ActiveContestTransition",
    "ContestContinuation",
    "ContestContinuationRegistry",
    "contest_map_for_kind",
    "load_contest_continuations",
    "parse_contest_continuations",
    "resolve_prev_contest",
]
