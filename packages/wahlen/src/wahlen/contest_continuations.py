"""Generic contest-continuation rules when an election kind shifts ballot structure.

Loads ``data/election_kinds.toml`` and optional instance
``elections/election_kinds.toml`` so a state with a declared rule continues its
single-vote line into the declared two-vote contest, while a state without a
rule (or a state change whose two sides disagree) shows an unjoined break with
a bilingual reader sentence. Knows no municipality, state, year, or party.
"""

from __future__ import annotations

import tomllib
from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any, cast

from election_files import ContestKind, ElectionKind
from election_files.reading import CONTEST_KINDS, ELECTION_KINDS
from malenter.instance import (
    AreaConfig,
    InstanceConfigError,
    ars_on_date,
    field_error,
    read_toml,
    require_non_empty_str,
)
from wahlen._state_keys import (
    contradicts_shared_states,
    format_states_label,
    parse_optional_states,
    same_scope_state_overlap,
)
from wahlen.model import BilingualText

_DATA_DIR = Path(__file__).resolve().parent / "data"
_ELECTION_KINDS_PATH = _DATA_DIR / "election_kinds.toml"
_TWO_VOTE_CONTESTS: tuple[ContestKind, ...] = ("first_vote", "second_vote")


@dataclass(frozen=True)
class ContestContinuation:
    """Declared continuation of ``from_contest`` into ``to_contest`` for one election kind."""

    election_kind: ElectionKind
    from_contest: ContestKind
    to_contest: ContestKind
    evidence: str
    states: tuple[str, ...] | None = None
    source_path: Path | None = None

    def matches_state(self, state_prefix: str | None) -> bool:
        """Return whether this rule applies to ``state_prefix``."""
        if self.states is None:
            return True
        return state_prefix is not None and state_prefix in self.states


@dataclass(frozen=True)
class ActiveContestTransition:
    """Observed ballot-structure transition joined by agreeing continuation rules."""

    continuation: ContestContinuation
    last_from_year: int
    first_to_year: int
    remapped_slugs: frozenset[str] = frozenset()
    joined_pairs: frozenset[tuple[str, str]] = frozenset()
    first_to_slugs: frozenset[str] = frozenset()

    @property
    def contest_map(self) -> Mapping[ContestKind, ContestKind]:
        """Return the ``{from_contest: to_contest}`` mapping for series canonicalisation."""
        return {self.continuation.from_contest: self.continuation.to_contest}

    def contest_map_for_slug(self, slug: str) -> Mapping[ContestKind, ContestKind]:
        """Return the canonicalisation map for ``slug``, or empty if ``slug`` is not remapped."""
        if not self.remapped_slugs or slug in self.remapped_slugs:
            return self.contest_map
        return {}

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
class BallotStructureBreak:
    """Observed ballot-structure change without an agreeing continuation rule."""

    election_kind: ElectionKind
    from_contest: ContestKind
    to_contests: tuple[ContestKind, ...]
    last_from_year: int
    first_to_year: int
    before_slugs: frozenset[str]
    first_after_slugs: frozenset[str]
    break_pairs: frozenset[tuple[str, str]]

    def reader_note(self) -> BilingualText:
        """Return the bilingual reader note naming what changed and why it is not compared."""
        if self.from_contest == "single" and "second_vote" in self.to_contests:
            return BilingualText(
                de=(
                    f"Bis {self.last_from_year} hatte man eine Stimme, seit "
                    f"{self.first_to_year} zwei. Beide Stimmtypen werden nicht miteinander verglichen."
                ),
                en=(
                    f"Until {self.last_from_year} voters had one vote, since "
                    f"{self.first_to_year} two. The two vote types are not compared with each other."
                ),
            )
        return BilingualText(
            de=(
                f"Bis {self.last_from_year} galt ein anderer Stimmtyp als ab "
                f"{self.first_to_year}. Beide Stimmtypen werden nicht miteinander verglichen."
            ),
            en=(
                f"Until {self.last_from_year} a different vote type applied than from "
                f"{self.first_to_year}. The two vote types are not compared with each other."
            ),
        )


def _election_state_prefix(pe: Any, area: AreaConfig | None) -> str | None:
    if area is not None:
        return ars_on_date(area, pe.election.election_date).strip()[:2] or None
    for unit in (*pe.election.units, *pe.election.printed_totals):
        key = unit.area_key.strip()
        if len(key) >= 2 and key[:2].isdigit() and key[:2] != "00":
            return key[:2]
    return None


@dataclass(frozen=True)
class ContestContinuationRegistry:
    """Lookup table of declared contest continuations keyed by election kind."""

    by_kind: Mapping[ElectionKind, tuple[ContestContinuation, ...]]

    def rule_for(
        self,
        kind: ElectionKind,
        from_contest: ContestKind,
        state_prefix: str | None,
    ) -> ContestContinuation | None:
        """Return the matching rule for ``(kind, from_contest, state_prefix)`` (state before unscoped)."""
        rules = self.by_kind.get(kind, ())
        for require_states in (True, False):
            for rule in rules:
                if rule.from_contest != from_contest:
                    continue
                if (rule.states is not None) != require_states:
                    continue
                if rule.matches_state(state_prefix):
                    return rule
        return None

    def evaluate(
        self,
        prepared_elections: Sequence[Any],
        area: AreaConfig | None = None,
    ) -> tuple[
        dict[ElectionKind, ActiveContestTransition],
        dict[ElectionKind, BallotStructureBreak],
    ]:
        """Compute joined transitions and unjoined ballot-structure breaks per election kind."""
        active: dict[ElectionKind, ActiveContestTransition] = {}
        breaks: dict[ElectionKind, BallotStructureBreak] = {}

        kinds_present = tuple(dict.fromkeys(pe.election.kind for pe in prepared_elections))
        for kind in kinds_present:
            counted = sorted(
                (
                    pe
                    for pe in prepared_elections
                    if pe.election.kind == kind and pe.result_contests
                ),
                key=lambda pe: (pe.election.election_date, pe.election.round, pe.election.slug),
            )
            if len(counted) < 2:
                continue
            kinds_of = {
                pe.election.slug: frozenset(c.contest.kind for c in pe.result_contests)
                for pe in counted
            }
            state_of = {pe.election.slug: _election_state_prefix(pe, area) for pe in counted}

            # Evaluate adjacent ballot-structure transitions in chronological order.
            joined_rule: ContestContinuation | None = None
            remapped: set[str] = set()
            joined_pairs: set[tuple[str, str]] = set()
            first_to_slugs: set[str] = set()
            last_joined_from_year: int | None = None
            first_joined_to_year: int | None = None

            break_from: ContestKind | None = None
            break_to: set[ContestKind] = set()
            break_before: set[str] = set()
            break_after: set[str] = set()
            break_pairs: set[tuple[str, str]] = set()
            last_break_from_year: int | None = None
            first_break_to_year: int | None = None

            for idx in range(len(counted) - 1):
                prev_pe, curr_pe = counted[idx], counted[idx + 1]
                prev_slug, curr_slug = prev_pe.election.slug, curr_pe.election.slug
                prev_kinds, curr_kinds = kinds_of[prev_slug], kinds_of[curr_slug]
                prev_state, curr_state = state_of[prev_slug], state_of[curr_slug]

                # 1. Check declared continuation rules where both sides' states agree.
                matched_join = False
                for from_c in sorted(prev_kinds):
                    left_rule = self.rule_for(kind, from_c, prev_state)
                    if left_rule is None or left_rule.to_contest in prev_kinds:
                        continue
                    if left_rule.to_contest not in curr_kinds or from_c in curr_kinds:
                        continue
                    right_rule = self.rule_for(kind, from_c, curr_state)
                    if right_rule is None or right_rule.to_contest != left_rule.to_contest:
                        continue
                    matched_join = True
                    joined_rule = right_rule
                    joined_pairs.add((prev_slug, curr_slug))
                    first_to_slugs.add(curr_slug)
                    prev_yr = prev_pe.election.election_date.year
                    curr_yr = curr_pe.election.election_date.year
                    last_joined_from_year = (
                        prev_yr
                        if last_joined_from_year is None
                        else max(last_joined_from_year, prev_yr)
                    )
                    first_joined_to_year = (
                        curr_yr
                        if first_joined_to_year is None
                        else min(first_joined_to_year, curr_yr)
                    )
                    # Walk back consecutive earlier from_c-only elections whose state agrees.
                    j = idx
                    while j >= 0:
                        e_pe = counted[j]
                        e_slug = e_pe.election.slug
                        e_kinds = kinds_of[e_slug]
                        if from_c not in e_kinds or left_rule.to_contest in e_kinds:
                            break
                        e_rule = self.rule_for(kind, from_c, state_of[e_slug])
                        if e_rule is None or e_rule.to_contest != left_rule.to_contest:
                            break
                        remapped.add(e_slug)
                        j -= 1
                    break

                if matched_join:
                    continue

                # 2. Unjoined ballot-structure change (single -> two-vote without agreeing rule).
                prev_single_only = "single" in prev_kinds and not (
                    prev_kinds & set(_TWO_VOTE_CONTESTS)
                )
                curr_two_vote = (
                    bool(curr_kinds & set(_TWO_VOTE_CONTESTS)) and "single" not in curr_kinds
                )
                if prev_single_only and curr_two_vote:
                    break_from = "single"
                    break_to.update(ck for ck in _TWO_VOTE_CONTESTS if ck in curr_kinds)
                    break_pairs.add((prev_slug, curr_slug))
                    break_after.add(curr_slug)
                    prev_yr = prev_pe.election.election_date.year
                    curr_yr = curr_pe.election.election_date.year
                    last_break_from_year = (
                        prev_yr
                        if last_break_from_year is None
                        else max(last_break_from_year, prev_yr)
                    )
                    first_break_to_year = (
                        curr_yr
                        if first_break_to_year is None
                        else min(first_break_to_year, curr_yr)
                    )
                    j = idx
                    while j >= 0:
                        e_slug = counted[j].election.slug
                        e_kinds = kinds_of[e_slug]
                        if "single" not in e_kinds or (e_kinds & set(_TWO_VOTE_CONTESTS)):
                            break
                        break_before.add(e_slug)
                        j -= 1

            if (
                joined_rule is not None
                and last_joined_from_year is not None
                and first_joined_to_year is not None
            ):
                active[kind] = ActiveContestTransition(
                    continuation=joined_rule,
                    last_from_year=last_joined_from_year,
                    first_to_year=first_joined_to_year,
                    remapped_slugs=frozenset(remapped),
                    joined_pairs=frozenset(joined_pairs),
                    first_to_slugs=frozenset(first_to_slugs),
                )
            if (
                break_from is not None
                and last_break_from_year is not None
                and first_break_to_year is not None
            ):
                breaks[kind] = BallotStructureBreak(
                    election_kind=kind,
                    from_contest=break_from,
                    to_contests=tuple(ck for ck in _TWO_VOTE_CONTESTS if ck in break_to),
                    last_from_year=last_break_from_year,
                    first_to_year=first_break_to_year,
                    before_slugs=frozenset(break_before),
                    first_after_slugs=frozenset(break_after),
                    break_pairs=frozenset(break_pairs),
                )

        return active, breaks

    def active_transitions(
        self,
        prepared_elections: Sequence[Any],
        area: AreaConfig | None = None,
    ) -> dict[ElectionKind, ActiveContestTransition]:
        """Compute active joined transitions for every election kind present."""
        return self.evaluate(prepared_elections, area=area)[0]


def _parse_rules(
    raw: Mapping[str, Any],
    path: Path,
    *,
    require_states: bool = False,
) -> list[ContestContinuation]:
    items = raw.get("contest_continuation", [])
    if not isinstance(items, list):
        raise field_error(path, "contest_continuation", "must be a list of tables")
    rules: list[ContestContinuation] = []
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
        states = parse_optional_states(item.get("states"), path, f"{p}.states")
        if require_states and states is None:
            raise field_error(
                path,
                f"{p}.states",
                f"instance contest_continuation for {ek_raw!r} must declare 'states'",
            )
        evidence = require_non_empty_str(item, "evidence", path, f"{p}.evidence")
        rules.append(
            ContestContinuation(
                election_kind=cast("ElectionKind", ek_raw),
                from_contest=cast("ContestKind", from_raw),
                to_contest=cast("ContestKind", to_raw),
                evidence=evidence,
                states=states,
                source_path=path,
            )
        )
    return rules


def build_contest_continuations(
    shared_rules: Sequence[ContestContinuation],
    instance_rules: Sequence[ContestContinuation] = (),
    *,
    allowed_instance_states: AbstractSet[str] | None = None,
    default_path: Path | None = None,
) -> ContestContinuationRegistry:
    """Validate and merge shared and optional instance ``contest_continuation`` rules."""
    fallback = _ELECTION_KINDS_PATH if default_path is None else default_path
    shared_by_kind: dict[ElectionKind, list[ContestContinuation]] = {}
    for rule in shared_rules:
        where = rule.source_path if rule.source_path is not None else fallback
        for prev in shared_by_kind.get(rule.election_kind, ()):
            if prev.from_contest != rule.from_contest:
                continue
            overlap = same_scope_state_overlap(prev.states, rule.states)
            if overlap is not None:
                st_desc = format_states_label(overlap or None)
                raise InstanceConfigError(
                    f"{where}: overlapping contest_continuation for {rule.election_kind!r} "
                    f"({st_desc}: {prev.from_contest!r} -> {prev.to_contest!r} and "
                    f"{rule.from_contest!r} -> {rule.to_contest!r})"
                )
        shared_by_kind.setdefault(rule.election_kind, []).append(rule)

    inst_by_kind: dict[ElectionKind, list[ContestContinuation]] = {}
    for rule in instance_rules:
        where = rule.source_path if rule.source_path is not None else fallback
        if rule.states is None:
            raise InstanceConfigError(
                f"{where}: instance contest_continuation for {rule.election_kind!r} "
                "must declare 'states' for its own state"
            )
        if allowed_instance_states is not None:
            for st in rule.states:
                if st not in allowed_instance_states:
                    raise InstanceConfigError(
                        f"{where}: contest_continuation for {rule.election_kind!r} names state "
                        f"{st!r}, outside instance state(s) {sorted(allowed_instance_states)}"
                    )
        for prev in shared_by_kind.get(rule.election_kind, ()):
            if prev.from_contest != rule.from_contest:
                continue
            overlap = contradicts_shared_states(prev.states, rule.states)
            if overlap is not None:
                st_desc = format_states_label(overlap or rule.states)
                raise InstanceConfigError(
                    f"{where}: contest_continuation for {rule.election_kind!r} ({st_desc}) "
                    f"contradicts shared rule ({prev.from_contest!r} -> {prev.to_contest!r} "
                    f"vs {rule.from_contest!r} -> {rule.to_contest!r})"
                )
        for prev in inst_by_kind.get(rule.election_kind, ()):
            if prev.from_contest != rule.from_contest:
                continue
            overlap = same_scope_state_overlap(prev.states, rule.states)
            if overlap is not None:
                st_desc = format_states_label(overlap or None)
                raise InstanceConfigError(
                    f"{where}: overlapping contest_continuation for {rule.election_kind!r} "
                    f"({st_desc}: {prev.from_contest!r} -> {prev.to_contest!r} and "
                    f"{rule.from_contest!r} -> {rule.to_contest!r})"
                )
        inst_by_kind.setdefault(rule.election_kind, []).append(rule)

    combined: dict[ElectionKind, tuple[ContestContinuation, ...]] = {}
    for ek in dict.fromkeys((*shared_by_kind, *inst_by_kind)):
        combined[ek] = (*shared_by_kind.get(ek, ()), *inst_by_kind.get(ek, ()))
    return ContestContinuationRegistry(by_kind=combined)


def parse_contest_continuations(
    raw: Mapping[str, Any],
    path: Path,
) -> ContestContinuationRegistry:
    """Parse ``election_kinds.toml`` into a :class:`ContestContinuationRegistry`."""
    return build_contest_continuations(_parse_rules(raw, path), default_path=path)


@cache
def _load_shipped_contest_continuations() -> tuple[ContestContinuation, ...]:
    if not _ELECTION_KINDS_PATH.is_file():
        return ()
    raw = tomllib.loads(_ELECTION_KINDS_PATH.read_text(encoding="utf-8"))
    return tuple(_parse_rules(raw, _ELECTION_KINDS_PATH))


def load_contest_continuations(
    instance_path: Path | None = None,
    *,
    allowed_states: AbstractSet[str] | None = None,
) -> ContestContinuationRegistry:
    """Load package-level contest continuations merged with optional instance ``election_kinds.toml``."""
    shared = _load_shipped_contest_continuations()
    inst_rules: list[ContestContinuation] = []
    if instance_path is not None and instance_path.is_file():
        inst_rules = _parse_rules(read_toml(instance_path), instance_path, require_states=True)
    return build_contest_continuations(
        shared,
        inst_rules,
        allowed_instance_states=allowed_states,
        default_path=instance_path,
    )


def contest_map_for_kind(
    kind: ElectionKind,
    active_continuations: Mapping[ElectionKind, ActiveContestTransition],
) -> Mapping[ContestKind, ContestKind]:
    """Return the canonicalisation map for ``kind`` (empty when no transition is active)."""
    tr = active_continuations.get(kind)
    return {} if tr is None else tr.contest_map


def contest_map_for_election(
    kind: ElectionKind,
    slug: str,
    active_continuations: Mapping[ElectionKind, ActiveContestTransition],
) -> Mapping[ContestKind, ContestKind]:
    """Return the canonicalisation map for one election ``slug`` of ``kind``."""
    tr = active_continuations.get(kind)
    return {} if tr is None else tr.contest_map_for_slug(slug)


def resolve_prev_contest[T](
    prev_map: Mapping[ContestKind, T],
    curr_contest_kind: ContestKind,
    election_kind: ElectionKind,
    active_continuations: Mapping[ElectionKind, ActiveContestTransition],
    *,
    prev_slug: str | None = None,
    curr_slug: str | None = None,
) -> T | None:
    """Return the matching previous-election contest, following an active continuation."""
    direct = prev_map.get(curr_contest_kind)
    if direct is not None:
        return direct
    tr = active_continuations.get(election_kind)
    if tr is not None and tr.continuation.to_contest == curr_contest_kind:
        if (
            tr.joined_pairs
            and prev_slug is not None
            and curr_slug is not None
            and (prev_slug, curr_slug) not in tr.joined_pairs
        ):
            return None
        return prev_map.get(tr.continuation.from_contest)
    return None


def ballot_break_reason(
    election_kind: ElectionKind,
    prev_slug: str,
    curr_slug: str,
    curr_contest_kind: ContestKind,
    ballot_breaks: Mapping[ElectionKind, BallotStructureBreak],
) -> BilingualText | None:
    """Return the bilingual ballot-change break sentence when ``(prev_slug, curr_slug)`` is an unjoined break."""
    brk = ballot_breaks.get(election_kind)
    if brk is None:
        return None
    if (prev_slug, curr_slug) in brk.break_pairs and curr_contest_kind in brk.to_contests:
        return brk.reader_note()
    return None


__all__ = [
    "ActiveContestTransition",
    "BallotStructureBreak",
    "ContestContinuation",
    "ContestContinuationRegistry",
    "ballot_break_reason",
    "build_contest_continuations",
    "contest_map_for_election",
    "contest_map_for_kind",
    "load_contest_continuations",
    "parse_contest_continuations",
    "resolve_prev_contest",
]
