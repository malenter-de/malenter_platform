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
from dataclasses import dataclass, replace
from functools import cache
from pathlib import Path
from typing import Any, Literal

from election_files import ContestKind, ElectionKind
from malenter.instance import AreaConfig, ars_on_date, read_toml
from wahlen._contest_continuations_parse import (
    parse_continuation_rules,
    validate_contest_continuations,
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
class JoinedTransitionStep:
    """One chronological joined ballot transition with its participating election slugs."""

    from_year: int
    to_year: int
    note_slugs: frozenset[str]


@dataclass(frozen=True)
class ActiveContestTransition:
    """Observed ballot-structure transition(s) joined by agreeing continuation rules."""

    continuation: ContestContinuation
    last_from_year: int
    first_to_year: int
    remapped_slugs: frozenset[str] = frozenset()
    joined_pairs: frozenset[tuple[str, str]] = frozenset()
    first_to_slugs: frozenset[str] = frozenset()
    steps: tuple[JoinedTransitionStep, ...] = ()

    @property
    def contest_map(self) -> Mapping[ContestKind, ContestKind]:
        """Return the ``{from_contest: to_contest}`` mapping for series canonicalisation."""
        return {self.continuation.from_contest: self.continuation.to_contest}

    def contest_map_for_slug(self, slug: str) -> Mapping[ContestKind, ContestKind]:
        """Return the canonicalisation map for ``slug``, or empty if ``slug`` is not remapped."""
        if not self.remapped_slugs or slug in self.remapped_slugs:
            return self.contest_map
        return {}

    def note_for_years(self, from_year: int, to_year: int) -> BilingualText:
        """Return the bilingual continuation note for one ``(from_year, to_year)`` change."""
        if (
            self.continuation.from_contest == "single"
            and self.continuation.to_contest == "second_vote"
        ):
            return BilingualText(
                de=(
                    f"Bis {from_year} hatte man eine Stimme, seit "
                    f"{to_year} zwei. Verglichen wird mit der Zweitstimme."
                ),
                en=(
                    f"Until {from_year} voters had one vote, since "
                    f"{to_year} two. Comparisons are made against the second vote."
                ),
            )
        return BilingualText(
            de=(
                f"Bis {from_year} galt ein anderer Stimmtyp als ab "
                f"{to_year}; die Reihe wird fortgeführt."
            ),
            en=(
                f"Until {from_year} a different vote type applied than from "
                f"{to_year}; the series continues across the change."
            ),
        )

    def resolved_steps(self) -> tuple[JoinedTransitionStep, ...]:
        """Return per-change steps, falling back to a single step for legacy callers."""
        if self.steps:
            return self.steps
        return (
            JoinedTransitionStep(
                from_year=self.last_from_year,
                to_year=self.first_to_year,
                note_slugs=self.remapped_slugs | self.first_to_slugs,
            ),
        )

    def reader_note(self) -> BilingualText:
        """Return the first bilingual reader note naming both transition years from the data."""
        first = self.resolved_steps()[0]
        return self.note_for_years(first.from_year, first.to_year)


BreakKind = Literal["single_to_two", "two_to_single", "state_continuation_split"]


@dataclass(frozen=True)
class BallotStructureBreak:
    """One observed ballot-structure or state-continuation break between adjacent elections."""

    election_kind: ElectionKind
    break_kind: BreakKind
    from_year: int
    to_year: int
    prev_slug: str
    curr_slug: str
    affected_contests: tuple[ContestKind, ...]
    note_slugs: frozenset[str]

    def reader_note(self) -> BilingualText:
        """Return the bilingual reader note naming what changed and why it is not compared."""
        if self.break_kind == "single_to_two":
            return BilingualText(
                de=(
                    f"Bis {self.from_year} hatte man eine Stimme, seit "
                    f"{self.to_year} zwei. Beide Stimmtypen werden nicht miteinander verglichen."
                ),
                en=(
                    f"Until {self.from_year} voters had one vote, since "
                    f"{self.to_year} two. The two vote types are not compared with each other."
                ),
            )
        if self.break_kind == "two_to_single":
            return BilingualText(
                de=(
                    f"Bis {self.from_year} hatte man zwei Stimmen, ab "
                    f"{self.to_year} eine. Beide Stimmtypen werden nicht miteinander verglichen."
                ),
                en=(
                    f"Until {self.from_year} voters had two votes, from "
                    f"{self.to_year} one. The two vote types are not compared with each other."
                ),
            )
        return BilingualText(
            de=(
                f"Zwischen {self.from_year} und {self.to_year} wechselte das Bundesland; ab "
                f"{self.to_year} wird die Einzelstimme fortgeführt, sodass {self.from_year} "
                f"und {self.to_year} nicht miteinander verglichen werden."
            ),
            en=(
                f"Between {self.from_year} and {self.to_year} the federal state changed; from "
                f"{self.to_year} the single vote continues into the new ballot line, so "
                f"{self.from_year} and {self.to_year} are not compared with each other."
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
        dict[ElectionKind, tuple[BallotStructureBreak, ...]],
    ]:
        """Compute joined transitions and per-transition ballot-structure breaks per kind."""
        active: dict[ElectionKind, ActiveContestTransition] = {}
        breaks: dict[ElectionKind, tuple[BallotStructureBreak, ...]] = {}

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

            joined_rule: ContestContinuation | None = None
            remapped: set[str] = set()
            joined_pairs: set[tuple[str, str]] = set()
            first_to_slugs: set[str] = set()
            join_steps: list[JoinedTransitionStep] = []
            kind_breaks: list[BallotStructureBreak] = []
            seen_breaks: set[tuple[str, str, BreakKind]] = set()

            def _add_break(
                brk: BallotStructureBreak,
                out: list[BallotStructureBreak] = kind_breaks,
                seen: set[tuple[str, str, BreakKind]] = seen_breaks,
            ) -> None:
                key = (brk.prev_slug, brk.curr_slug, brk.break_kind)
                if key not in seen:
                    seen.add(key)
                    out.append(brk)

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
                    step_slugs: set[str] = {curr_slug}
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
                            # Same-ballot election in another state whose rule disagrees splits here.
                            next_pe = counted[j + 1]
                            _add_break(
                                BallotStructureBreak(
                                    election_kind=kind,
                                    break_kind="state_continuation_split",
                                    from_year=e_pe.election.election_date.year,
                                    to_year=next_pe.election.election_date.year,
                                    prev_slug=e_slug,
                                    curr_slug=next_pe.election.slug,
                                    affected_contests=(from_c, left_rule.to_contest),
                                    note_slugs=frozenset({e_slug, next_pe.election.slug}),
                                )
                            )
                            break
                        remapped.add(e_slug)
                        step_slugs.add(e_slug)
                        j -= 1
                    join_steps.append(
                        JoinedTransitionStep(
                            from_year=prev_yr,
                            to_year=curr_yr,
                            note_slugs=frozenset(step_slugs),
                        )
                    )
                    break

                if matched_join:
                    continue

                # 2. Unjoined ballot-structure changes (single -> two-vote or two-vote -> single).
                prev_single = "single" in prev_kinds and not (prev_kinds & set(_TWO_VOTE_CONTESTS))
                curr_single = "single" in curr_kinds and not (curr_kinds & set(_TWO_VOTE_CONTESTS))
                prev_two = bool(prev_kinds & set(_TWO_VOTE_CONTESTS)) and "single" not in prev_kinds
                curr_two = bool(curr_kinds & set(_TWO_VOTE_CONTESTS)) and "single" not in curr_kinds
                if prev_single and curr_two:
                    before_run: set[str] = {curr_slug}
                    j = idx
                    while j >= 0:
                        e_slug = counted[j].election.slug
                        e_kinds = kinds_of[e_slug]
                        if "single" not in e_kinds or (e_kinds & set(_TWO_VOTE_CONTESTS)):
                            break
                        before_run.add(e_slug)
                        j -= 1
                    _add_break(
                        BallotStructureBreak(
                            election_kind=kind,
                            break_kind="single_to_two",
                            from_year=prev_pe.election.election_date.year,
                            to_year=curr_pe.election.election_date.year,
                            prev_slug=prev_slug,
                            curr_slug=curr_slug,
                            affected_contests=tuple(
                                ck for ck in _TWO_VOTE_CONTESTS if ck in curr_kinds
                            ),
                            note_slugs=frozenset(before_run),
                        )
                    )
                elif prev_two and curr_single:
                    _add_break(
                        BallotStructureBreak(
                            election_kind=kind,
                            break_kind="two_to_single",
                            from_year=prev_pe.election.election_date.year,
                            to_year=curr_pe.election.election_date.year,
                            prev_slug=prev_slug,
                            curr_slug=curr_slug,
                            affected_contests=("single",),
                            note_slugs=frozenset({prev_slug, curr_slug}),
                        )
                    )

            if joined_rule is not None and join_steps:
                join_steps.sort(key=lambda s: (s.from_year, s.to_year))
                active[kind] = ActiveContestTransition(
                    continuation=joined_rule,
                    last_from_year=join_steps[0].from_year,
                    first_to_year=join_steps[0].to_year,
                    remapped_slugs=frozenset(remapped),
                    joined_pairs=frozenset(joined_pairs),
                    first_to_slugs=frozenset(first_to_slugs),
                    steps=tuple(join_steps),
                )
            if kind_breaks:
                if joined_rule is not None and remapped:
                    target_c = joined_rule.to_contest
                    kind_breaks = [
                        replace(
                            b,
                            affected_contests=(*b.affected_contests, target_c),
                        )
                        if b.curr_slug in remapped and target_c not in b.affected_contests
                        else b
                        for b in kind_breaks
                    ]
                kind_breaks.sort(key=lambda b: (b.from_year, b.to_year, b.prev_slug, b.curr_slug))
                breaks[kind] = tuple(kind_breaks)

        return active, breaks

    def active_transitions(
        self,
        prepared_elections: Sequence[Any],
        area: AreaConfig | None = None,
    ) -> dict[ElectionKind, ActiveContestTransition]:
        """Compute active joined transitions for every election kind present."""
        return self.evaluate(prepared_elections, area=area)[0]


def build_contest_continuations(
    shared_rules: Sequence[ContestContinuation],
    instance_rules: Sequence[ContestContinuation] = (),
    *,
    allowed_instance_states: AbstractSet[str] | None = None,
    default_path: Path | None = None,
) -> ContestContinuationRegistry:
    """Validate and merge shared and optional instance ``contest_continuation`` rules."""
    combined = validate_contest_continuations(
        shared_rules,
        instance_rules,
        allowed_instance_states=allowed_instance_states,
        fallback_path=_ELECTION_KINDS_PATH if default_path is None else default_path,
    )
    return ContestContinuationRegistry(by_kind=combined)


def parse_contest_continuations(raw: Mapping[str, Any], path: Path) -> ContestContinuationRegistry:
    """Parse ``election_kinds.toml`` into a :class:`ContestContinuationRegistry`."""
    rules = parse_continuation_rules(raw, path, rule_cls=ContestContinuation)
    return build_contest_continuations(rules, default_path=path)


@cache
def _load_shipped_contest_continuations() -> tuple[ContestContinuation, ...]:
    if not _ELECTION_KINDS_PATH.is_file():
        return ()
    raw = tomllib.loads(_ELECTION_KINDS_PATH.read_text(encoding="utf-8"))
    return tuple(parse_continuation_rules(raw, _ELECTION_KINDS_PATH, rule_cls=ContestContinuation))


def load_contest_continuations(
    instance_path: Path | None = None,
    *,
    allowed_states: AbstractSet[str] | None = None,
) -> ContestContinuationRegistry:
    """Load package-level contest continuations merged with optional instance ``election_kinds.toml``."""
    shared = _load_shipped_contest_continuations()
    inst_rules = (
        parse_continuation_rules(
            read_toml(instance_path),
            instance_path,
            rule_cls=ContestContinuation,
            require_states=True,
        )
        if instance_path is not None and instance_path.is_file()
        else []
    )
    return build_contest_continuations(
        shared, inst_rules, allowed_instance_states=allowed_states, default_path=instance_path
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
    ballot_breaks: Mapping[ElectionKind, Sequence[BallotStructureBreak]] | None = None,
) -> T | None:
    """Return the matching previous-election contest, following an active continuation."""
    if (
        ballot_breaks is not None
        and prev_slug is not None
        and curr_slug is not None
        and ballot_break_reason(
            election_kind, prev_slug, curr_slug, curr_contest_kind, ballot_breaks
        )
        is not None
    ):
        return None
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


def ballot_break_between(
    prev_slug: str,
    curr_slug: str,
    contest_kind: ContestKind,
    breaks: Sequence[BallotStructureBreak],
) -> BilingualText | None:
    """Single home deciding whether a recorded ballot break separates two neighbouring elections."""
    for brk in breaks:
        if (prev_slug, curr_slug) == (
            brk.prev_slug,
            brk.curr_slug,
        ) and contest_kind in brk.affected_contests:
            return brk.reader_note()
    return None


def ballot_break_reason(
    election_kind: ElectionKind,
    prev_slug: str,
    curr_slug: str,
    curr_contest_kind: ContestKind,
    ballot_breaks: Mapping[ElectionKind, Sequence[BallotStructureBreak]],
) -> BilingualText | None:
    """Return the bilingual break sentence when ``(prev_slug, curr_slug)`` is a recorded break."""
    return ballot_break_between(
        prev_slug, curr_slug, curr_contest_kind, ballot_breaks.get(election_kind, ())
    )


def chronological_transition_notes(
    transition: ActiveContestTransition | None,
    breaks: Sequence[BallotStructureBreak],
    *,
    slug: str | None = None,
    allowed_slugs: AbstractSet[str] | None = None,
) -> tuple[BilingualText, ...]:
    """Return joined-continuation and ballot-break notes ordered chronologically by transition years."""
    dated: list[tuple[int, int, int, BilingualText]] = []
    if transition is not None:
        for step in transition.resolved_steps():
            if slug is not None and slug not in step.note_slugs:
                continue
            if allowed_slugs is not None and not (step.note_slugs & allowed_slugs):
                continue
            dated.append(
                (
                    step.from_year,
                    step.to_year,
                    0,
                    transition.note_for_years(step.from_year, step.to_year),
                )
            )
    for brk in breaks:
        if slug is not None and slug not in brk.note_slugs:
            continue
        if allowed_slugs is not None and not (brk.note_slugs & allowed_slugs):
            continue
        dated.append((brk.from_year, brk.to_year, 1, brk.reader_note()))
    dated.sort(key=lambda item: (item[0], item[1], item[2]))
    return tuple(dict.fromkeys(note for _, _, _, note in dated))


__all__ = [
    "ActiveContestTransition",
    "BallotStructureBreak",
    "ContestContinuation",
    "ContestContinuationRegistry",
    "JoinedTransitionStep",
    "ballot_break_between",
    "ballot_break_reason",
    "build_contest_continuations",
    "chronological_transition_notes",
    "contest_map_for_election",
    "contest_map_for_kind",
    "load_contest_continuations",
    "parse_contest_continuations",
    "resolve_prev_contest",
]
