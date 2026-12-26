"""Direct votes record parsing and loading for ``instances/<name>/elections/votes.toml``.

Validates direct votes (municipal and state referendums), inadmissible
petitions and procedural rules, delegates count, future-date and gap checks to
:mod:`wahlen.votes_checks`, and knows no municipality.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, cast

from malenter.instance import read_toml
from wahlen.model import BilingualText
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
from wahlen.votes_checks import (
    DIRECT_VOTE_AREA_LEVELS,
    DIRECT_VOTE_KINDS,
    DIRECT_VOTE_OUTCOMES,
    DIRECT_VOTE_RULE_LEVELS,
    DIRECT_VOTE_SCOPES,
    DirectVote,
    DirectVoteAreaLevel,
    DirectVoteKind,
    DirectVoteOption,
    DirectVoteOutcome,
    DirectVotePetition,
    DirectVoteResult,
    DirectVoteRule,
    DirectVoteRuleLevel,
    DirectVotesConfig,
    DirectVoteScope,
    check_result_counts,
    validate_votes_against_gaps,
    validate_votes_dates,
)

_MIN_YEAR = 1900
_MAX_YEAR = 2200

_KIND_SCOPE: Mapping[str, str] = {
    "municipal_referendum": "municipality",
    "state_referendum": "state",
}

_TOP_KEYS = frozenset({"vote", "petition", "rule"})
_VOTE_KEYS = frozenset(
    {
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
    }
)
_OPTION_KEYS = frozenset({"name", "text"})
_RESULT_KEYS = frozenset(
    {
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
    }
)
_PETITION_KEYS = frozenset(
    {"date", "year", "title", "note", "source_url", "source_title", "checked_on"}
)
_RULE_KEYS = frozenset(
    {"level", "title", "steps", "source_url", "source_title", "as_of", "checked_on"}
)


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
    raw_votes: Any, *, option_count: int, path: Path, res_label: str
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
        votes = (
            _parse_result_votes(
                item["votes"], option_count=option_count, path=path, res_label=res_label
            )
            if "votes" in item
            else None
        )
        check_result_counts(entitled, voters, invalid, valid, votes, path=path, res_label=res_label)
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
    if parsed and option_count < 2:
        raise rec_error(
            path,
            vote_label,
            f"declares results with only {option_count} option(s); "
            "a vote with results requires at least 2 options.",
        )
    return tuple(parsed)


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
        expected_scope = _KIND_SCOPE[kind_raw]
        if scope_raw != expected_scope:
            raise rec_error(
                path,
                vote_label,
                f"kind {kind_raw!r} requires scope {expected_scope!r}, got {scope_raw!r}.",
            )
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
                title=parse_bilingual_text(item.get("title"), path, p_label, "title"),
                note=parse_bilingual_text(item.get("note"), path, p_label, "note"),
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
                title=parse_bilingual_text(item.get("title"), path, r_label, "title"),
                steps=steps,
                source_url=source_url,
                source_title=source_title,
                as_of=_require_date(item, "as_of", path, r_label),
                checked_on=_require_date(item, "checked_on", path, r_label),
            )
        )
    return tuple(parsed)


def parse_votes_config(
    raw: Mapping[str, Any],
    path: Path,
    *,
    today: date | None = None,
    check_future: bool = True,
) -> DirectVotesConfig:
    """Validate and parse a ``votes.toml`` mapping into ``DirectVotesConfig``."""
    reject_unknown_keys(raw, _TOP_KEYS, path, "top-level")
    config = DirectVotesConfig(
        path=path,
        votes=_parse_votes(raw.get("vote", []), path=path),
        petitions=_parse_petitions(raw.get("petition", []), path=path),
        rules=_parse_rules(raw.get("rule", []), path=path),
    )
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


__all__ = [
    "DIRECT_VOTE_AREA_LEVELS",
    "DIRECT_VOTE_KINDS",
    "DIRECT_VOTE_OUTCOMES",
    "DIRECT_VOTE_RULE_LEVELS",
    "DIRECT_VOTE_SCOPES",
    "DirectVote",
    "DirectVoteAreaLevel",
    "DirectVoteKind",
    "DirectVoteOption",
    "DirectVoteOutcome",
    "DirectVotePetition",
    "DirectVoteResult",
    "DirectVoteRule",
    "DirectVoteRuleLevel",
    "DirectVoteScope",
    "DirectVotesConfig",
    "check_result_counts",
    "load_votes_config",
    "parse_votes_config",
    "validate_votes_against_gaps",
    "validate_votes_dates",
]
