"""Direct votes record parsing, strict checks, future-date and gap cross-checks.

Reads ``instances/<name>/elections/votes.toml``, validates direct votes
(municipal and state referendums), inadmissible petitions and procedural rules,
checks arithmetic consistency and future dates, and verifies that every vote
with outcome ``unknown`` has a matching gap in ``gaps.toml``. Knows no
municipality.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Literal, cast

from malenter.instance import read_toml
from wahlen.model import BilingualText, GapDef
from wahlen.records import (
    normalize_name,
    parse_bilingual_text,
    parse_date,
    parse_int,
    rec_error,
    reject_unknown_keys,
    require_str,
    validate_http_url,
)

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

_MIN_YEAR = 1900
_MAX_YEAR = 2200

_TOP_KEYS = frozenset({"vote", "petition", "rule"})
_VOTE_KEYS = frozenset(
    [
        "kind",
        "date",
        "title",
        "question_note",
        "scope",
        "outcome",
        "note",
        "checked_on",
        "source_url",
        "source_title",
        "option",
        "result",
    ]
)
_OPTION_KEYS = frozenset({"name", "text"})
_RESULT_KEYS = frozenset(
    [
        "area_name",
        "area_level",
        "entitled",
        "voters",
        "invalid",
        "valid",
        "votes",
        "source_url",
        "source_title",
        "source_ref",
    ]
)
_PETITION_KEYS = frozenset(
    ["date", "year", "title", "note", "source_url", "source_title", "checked_on"]
)
_RULE_KEYS = frozenset(
    ["level", "title", "steps", "source_url", "source_title", "as_of", "checked_on"]
)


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


def _parse_enum(
    mapping: Mapping[str, Any],
    key: str,
    allowed: frozenset[str],
    path: Path,
    entry: str,
) -> str:
    value = require_str(mapping, key, path, entry)
    if value not in allowed:
        raise rec_error(
            path,
            entry,
            f"field {key!r} must be one of {sorted(allowed)}, got {value!r}.",
        )
    return value


def _require_date(mapping: Mapping[str, Any], key: str, path: Path, entry: str) -> date:
    if key not in mapping:
        raise rec_error(path, entry, f"field {key!r} is missing.")
    return parse_date(mapping[key], path, entry, key)


def _check_not_future(value: date, *, today: date, path: Path, label: str, field: str) -> None:
    if value > today:
        raise rec_error(
            path,
            label,
            f"field {field!r} ({value.isoformat()}) is in the future (after {today.isoformat()}).",
        )


def _optional_non_negative_int(
    mapping: Mapping[str, Any], key: str, path: Path, entry: str
) -> int | None:
    return None if key not in mapping else parse_int(mapping[key], path, entry, key, minimum=0)


def _iter_table_items(
    raw_items: Any, path: Path, section: str, allowed_keys: frozenset[str]
) -> list[tuple[int, str, Mapping[str, Any]]]:
    if not isinstance(raw_items, list):
        raise rec_error(path, section, "must be a list of tables.")
    out: list[tuple[int, str, Mapping[str, Any]]] = []
    for idx, item in enumerate(raw_items):
        entry = f"{section}[{idx}]"
        if not isinstance(item, Mapping):
            raise rec_error(path, entry, "must be a table.")
        reject_unknown_keys(item, allowed_keys, path, entry)
        out.append((idx, entry, item))
    return out


def _parse_required_source(
    item: Mapping[str, Any], path: Path, label: str
) -> tuple[str, BilingualText]:
    return (
        validate_http_url(item.get("source_url"), path, label, "source_url"),
        parse_bilingual_text(item.get("source_title"), path, label, "source_title"),
    )


def _parse_options(
    raw_options: Any, *, path: Path, vote_label: str
) -> tuple[DirectVoteOption, ...]:
    return tuple(
        DirectVoteOption(
            name=parse_bilingual_text(item.get("name"), path, entry, "name"),
            text=parse_bilingual_text(item.get("text"), path, entry, "text"),
        )
        for _, entry, item in _iter_table_items(
            raw_options, path, f"{vote_label}.option", _OPTION_KEYS
        )
    )


def _parse_result_votes(
    raw_votes: Any, *, option_count: int, valid: int | None, path: Path, res_label: str
) -> tuple[int, ...]:
    if not isinstance(raw_votes, list):
        raise rec_error(path, res_label, "field 'votes' must be a list of integers.")
    counts = [
        parse_int(v, path, res_label, f"votes[{i}]", minimum=0) for i, v in enumerate(raw_votes)
    ]
    if len(counts) > option_count:
        raise rec_error(
            path,
            res_label,
            f"gives {len(counts)} vote count(s) for only {option_count} option(s) "
            "(vote for an option that does not exist).",
        )
    if not counts:
        raise rec_error(
            path,
            res_label,
            "field 'votes' must be non-empty; omit it when option counts are missing.",
        )
    if len(counts) < option_count:
        raise rec_error(
            path,
            res_label,
            f"gives {len(counts)} vote count(s), which does not match {option_count} option(s).",
        )
    if valid is not None and sum(counts) != valid:
        raise rec_error(
            path,
            res_label,
            f"valid votes ({valid}) do not equal the sum of option votes ({sum(counts)}).",
        )
    return tuple(counts)


def _parse_results(
    raw_results: Any,
    *,
    option_count: int,
    has_vote_source: bool,
    path: Path,
    vote_label: str,
) -> tuple[DirectVoteResult, ...]:
    items = _iter_table_items(raw_results, path, f"{vote_label}.result", _RESULT_KEYS)
    if items and not has_vote_source:
        raise rec_error(
            path, vote_label, "has no official source and must not declare result entries."
        )

    parsed: list[DirectVoteResult] = []
    seen_areas: set[tuple[str, str]] = set()
    for idx, entry, item in items:
        area_name = parse_bilingual_text(item.get("area_name"), path, entry, "area_name")
        area_level_raw = _parse_enum(item, "area_level", DIRECT_VOTE_AREA_LEVELS, path, entry)
        res_label = f"{vote_label}.result[{idx}] ({area_level_raw}: {area_name.de})"

        area_key = (area_level_raw, normalize_name(area_name.de))
        if area_key in seen_areas:
            raise rec_error(
                path, res_label, f"duplicates area {area_name.de!r} at level {area_level_raw!r}."
            )
        seen_areas.add(area_key)

        entitled = _optional_non_negative_int(item, "entitled", path, res_label)
        voters = _optional_non_negative_int(item, "voters", path, res_label)
        invalid = _optional_non_negative_int(item, "invalid", path, res_label)
        valid = _optional_non_negative_int(item, "valid", path, res_label)
        if voters is not None and entitled is not None and voters > entitled:
            raise rec_error(
                path, res_label, f"voters ({voters}) exceed entitled voters ({entitled})."
            )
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
        if valid is not None and voters is not None and valid > voters:
            raise rec_error(path, res_label, f"valid votes ({valid}) exceed voters ({voters}).")
        if invalid is not None and voters is not None and invalid > voters:
            raise rec_error(path, res_label, f"invalid votes ({invalid}) exceed voters ({voters}).")

        votes = (
            _parse_result_votes(
                item["votes"],
                option_count=option_count,
                valid=valid,
                path=path,
                res_label=res_label,
            )
            if "votes" in item
            else None
        )
        source_url, source_title = _parse_required_source(item, path, res_label)
        parsed.append(
            DirectVoteResult(
                area_name=area_name,
                area_level=cast("DirectVoteAreaLevel", area_level_raw),
                entitled=entitled,
                voters=voters,
                invalid=invalid,
                valid=valid,
                votes=votes,
                source_url=source_url,
                source_title=source_title,
                source_ref=require_str(item, "source_ref", path, res_label),
            )
        )
    return tuple(parsed)


def _parse_optional_source(
    item: Mapping[str, Any], path: Path, label: str
) -> tuple[str | None, BilingualText | None]:
    has_url, has_title = "source_url" in item, "source_title" in item
    if has_url != has_title:
        present, missing = (
            ("source_url", "source_title") if has_url else ("source_title", "source_url")
        )
        raise rec_error(path, label, f"sets {present!r} without {missing!r}.")
    return _parse_required_source(item, path, label) if has_url else (None, None)


def _parse_votes(raw_votes: Any, *, path: Path) -> tuple[DirectVote, ...]:
    parsed: list[DirectVote] = []
    seen_kind_date: set[tuple[str, date]] = set()
    for idx, entry, item in _iter_table_items(raw_votes, path, "vote", _VOTE_KEYS):
        kind_raw = _parse_enum(item, "kind", DIRECT_VOTE_KINDS, path, entry)
        vote_date = _require_date(item, "date", path, f"vote[{idx}] ({kind_raw})")
        vote_label = f"vote[{idx}] ({kind_raw}, {vote_date.isoformat()})"

        key = (kind_raw, vote_date)
        if key in seen_kind_date:
            raise rec_error(
                path, vote_label, f"duplicates kind {kind_raw!r} on {vote_date.isoformat()}."
            )
        seen_kind_date.add(key)

        scope_raw = _parse_enum(item, "scope", DIRECT_VOTE_SCOPES, path, vote_label)
        outcome_raw = _parse_enum(item, "outcome", DIRECT_VOTE_OUTCOMES, path, vote_label)
        note = (
            parse_bilingual_text(item["note"], path, vote_label, "note") if "note" in item else None
        )
        source_url, source_title = _parse_optional_source(item, path, vote_label)
        if source_url is None:
            if outcome_raw != "unknown":
                raise rec_error(
                    path,
                    vote_label,
                    f"has no official source so 'outcome' must be 'unknown', got {outcome_raw!r}.",
                )
            if note is None:
                raise rec_error(
                    path,
                    vote_label,
                    "has no official source and therefore requires a bilingual 'note'.",
                )

        options = _parse_options(item.get("option", []), path=path, vote_label=vote_label)
        results = _parse_results(
            item.get("result", []),
            option_count=len(options),
            has_vote_source=source_url is not None,
            path=path,
            vote_label=vote_label,
        )
        parsed.append(
            DirectVote(
                kind=cast("DirectVoteKind", kind_raw),
                vote_date=vote_date,
                title=parse_bilingual_text(item.get("title"), path, vote_label, "title"),
                question_note=parse_bilingual_text(
                    item.get("question_note"), path, vote_label, "question_note"
                ),
                scope=cast("DirectVoteScope", scope_raw),
                outcome=cast("DirectVoteOutcome", outcome_raw),
                note=note,
                checked_on=_require_date(item, "checked_on", path, vote_label),
                source_url=source_url,
                source_title=source_title,
                options=options,
                results=results,
            )
        )
    return tuple(parsed)


def _parse_petitions(raw_petitions: Any, *, path: Path) -> tuple[DirectVotePetition, ...]:
    parsed: list[DirectVotePetition] = []
    for idx, entry, item in _iter_table_items(raw_petitions, path, "petition", _PETITION_KEYS):
        has_date, has_year = "date" in item, "year" in item
        if not has_date and not has_year:
            raise rec_error(path, entry, "requires either 'date' or 'year'.")

        petition_date = parse_date(item["date"], path, entry, "date") if has_date else None
        if has_year:
            year = parse_int(
                item["year"], path, entry, "year", minimum=_MIN_YEAR, maximum=_MAX_YEAR
            )
            if petition_date is not None and year != petition_date.year:
                raise rec_error(
                    path,
                    entry,
                    f"field 'year' ({year}) does not match date year ({petition_date.year}).",
                )
        else:
            assert petition_date is not None
            year = petition_date.year

        p_label = f"petition[{idx}] ({petition_date.isoformat() if petition_date else year})"
        title = parse_bilingual_text(item.get("title"), path, p_label, "title")
        note = parse_bilingual_text(item.get("note"), path, p_label, "note")
        source_url, source_title = _parse_required_source(item, path, p_label)
        checked_on = (
            parse_date(item["checked_on"], path, p_label, "checked_on")
            if "checked_on" in item
            else None
        )
        parsed.append(
            DirectVotePetition(
                year=year,
                petition_date=petition_date,
                title=title,
                note=note,
                source_url=source_url,
                source_title=source_title,
                checked_on=checked_on,
            )
        )
    return tuple(parsed)


def _parse_rules(raw_rules: Any, *, path: Path) -> tuple[DirectVoteRule, ...]:
    parsed: list[DirectVoteRule] = []
    for idx, entry, item in _iter_table_items(raw_rules, path, "rule", _RULE_KEYS):
        level_raw = _parse_enum(item, "level", DIRECT_VOTE_RULE_LEVELS, path, entry)
        r_label = f"rule[{idx}] ({level_raw})"
        title = parse_bilingual_text(item.get("title"), path, r_label, "title")
        raw_steps = item.get("steps")
        if not isinstance(raw_steps, list) or not raw_steps:
            raise rec_error(path, r_label, "field 'steps' must be a non-empty list of texts.")
        steps = tuple(
            parse_bilingual_text(step, path, r_label, f"steps[{s_idx}]")
            for s_idx, step in enumerate(raw_steps)
        )
        source_url, source_title = _parse_required_source(item, path, r_label)
        parsed.append(
            DirectVoteRule(
                level=cast("DirectVoteRuleLevel", level_raw),
                title=title,
                steps=steps,
                source_url=source_url,
                source_title=source_title,
                as_of=_require_date(item, "as_of", path, r_label),
                checked_on=_require_date(item, "checked_on", path, r_label),
            )
        )
    return tuple(parsed)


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


def parse_votes_config(
    raw: Mapping[str, Any],
    path: Path,
    *,
    today: date | None = None,
    check_future: bool = True,
) -> DirectVotesConfig:
    """Validate and parse a ``votes.toml`` mapping into ``DirectVotesConfig``."""
    reject_unknown_keys(raw, _TOP_KEYS, path, "top-level")
    votes = _parse_votes(raw.get("vote", []), path=path)
    petitions = _parse_petitions(raw.get("petition", []), path=path)
    rules = _parse_rules(raw.get("rule", []), path=path)
    config = DirectVotesConfig(path=path, votes=votes, petitions=petitions, rules=rules)
    if check_future:
        ref_day = today if today is not None else datetime.now(UTC).date()
        validate_votes_dates(config, today=ref_day)
    return config


def load_votes_config(
    path: Path,
    *,
    today: date | None = None,
    check_future: bool = True,
) -> DirectVotesConfig | None:
    """Load ``votes.toml`` if present, else return ``None``."""
    if not path.is_file():
        return None
    return parse_votes_config(read_toml(path), path, today=today, check_future=check_future)
