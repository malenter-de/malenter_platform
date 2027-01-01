"""Coming-elections records, shared strict validators and freshness checks.

Reads and validates ``instances/<name>/elections/coming.toml``, shares strict
key/URL/date/text validation helpers with :mod:`wahlen.council`, and reports
records whose ``checked_on`` or ``as_of`` is older than 120 days or whose
coming election day is past. Knows no municipality.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, cast
from urllib.parse import urlsplit

from election_files import ElectionKind
from election_files.reading import ELECTION_KINDS
from malenter.instance import InstanceConfigError, load_instance, read_toml
from wahlen.model import BilingualText
from wahlen.parties import load_party_registry

if TYPE_CHECKING:
    from malenter.instance import AreaConfig
    from wahlen.council import CouncilConfig
    from wahlen.votes import DirectVotesConfig

ComingCertainty = Literal["fixed", "window", "calculated", "announced"]
COMING_CERTAINTIES = frozenset({"fixed", "window", "calculated", "announced"})
DEFAULT_MAX_AGE_DAYS = 120

_COMING_TOP_KEYS = frozenset({"coming"})
_COMING_ENTRY_KEYS = frozenset(
    {
        "kind",
        "certainty",
        "date",
        "from",
        "to",
        "year",
        "title",
        "when",
        "note",
        "source_url",
        "checked_on",
    }
)
_TEXT_KEYS = frozenset({"de", "en"})
_MIN_YEAR = 1900
_MAX_YEAR = 2200


class RecordValidationError(InstanceConfigError):
    """Raised when ``coming.toml``, ``council.toml`` or ``votes.toml`` fails validation."""


@dataclass(frozen=True)
class ComingElection:
    """One validated coming election entry from ``coming.toml``."""

    kind: ElectionKind
    title: BilingualText
    certainty: ComingCertainty
    year: int
    when: BilingualText
    from_date: date | None
    to_date: date | None
    note: BilingualText | None
    source_url: str
    checked_on: date


@dataclass(frozen=True)
class ComingConfig:
    """Parsed ``coming.toml`` file."""

    path: Path
    entries: tuple[ComingElection, ...]


@dataclass(frozen=True)
class RecordFinding:
    """One overdue or past record reported by ``python -m wahlen records``."""

    file: Path
    entry: str
    reasons: tuple[str, ...]
    page_url: str

    def format_line(self) -> str:
        """Format as a single human-readable status line naming file, entry, reason and URL."""
        reason_text = "; ".join(self.reasons)
        if self.page_url:
            return f"{self.file}: {self.entry}: {reason_text} — {self.page_url}"
        return f"{self.file}: {self.entry}: {reason_text}"


def rec_error(path: Path, entry: str, message: str) -> RecordValidationError:
    """Construct a one-sentence ``RecordValidationError`` naming file and entry."""
    return RecordValidationError(f"{path}: {entry}: {message}")


def reject_unknown_keys(
    mapping: Mapping[str, Any],
    allowed: frozenset[str],
    path: Path,
    entry: str,
) -> None:
    """Raise ``RecordValidationError`` if ``mapping`` contains any key outside ``allowed``."""
    unknown = sorted(k for k in mapping if k not in allowed)
    if unknown:
        raise rec_error(path, entry, f"contains unknown key {unknown[0]!r}.")


def require_str(mapping: Mapping[str, Any], key: str, path: Path, entry: str) -> str:
    """Read a required non-empty trimmed string from ``mapping``."""
    if key not in mapping:
        raise rec_error(path, entry, f"field {key!r} is missing.")
    value = mapping[key]
    if not isinstance(value, str) or not value.strip():
        raise rec_error(path, entry, f"field {key!r} must be a non-empty string.")
    return value.strip()


def optional_str(mapping: Mapping[str, Any], key: str, path: Path, entry: str) -> str | None:
    """Read an optional non-empty trimmed string from ``mapping``."""
    if key not in mapping:
        return None
    value = mapping[key]
    if not isinstance(value, str) or not value.strip():
        raise rec_error(path, entry, f"field {key!r} must be a non-empty string.")
    return value.strip()


def parse_int(
    raw: Any,
    path: Path,
    entry: str,
    field: str,
    *,
    minimum: int = 0,
    maximum: int | None = None,
) -> int:
    """Parse an integer within ``[minimum, maximum]``, refusing booleans."""
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise rec_error(path, entry, f"field {field!r} must be an integer.")
    if raw < minimum:
        raise rec_error(path, entry, f"field {field!r} must be at least {minimum}, got {raw}.")
    if maximum is not None and raw > maximum:
        raise rec_error(path, entry, f"field {field!r} must be at most {maximum}, got {raw}.")
    return raw


def parse_date(raw: Any, path: Path, entry: str, field: str) -> date:
    """Parse an ISO calendar date, refusing datetimes and malformed strings."""
    if isinstance(raw, datetime):
        raise rec_error(path, entry, f"field {field!r} must be a date (YYYY-MM-DD), not datetime.")
    if isinstance(raw, date):
        return raw
    if isinstance(raw, str):
        try:
            return date.fromisoformat(raw.strip())
        except ValueError as exc:
            raise rec_error(
                path, entry, f"field {field!r} must be YYYY-MM-DD, got {raw!r}."
            ) from exc
    raise rec_error(path, entry, f"field {field!r} must be a date (YYYY-MM-DD).")


def parse_bilingual_text(raw: Any, path: Path, entry: str, field: str) -> BilingualText:
    """Parse a strict ``{de, en}`` bilingual text table."""
    if not isinstance(raw, Mapping):
        raise rec_error(path, entry, f"field {field!r} must be a table with 'de' and 'en'.")
    reject_unknown_keys(raw, _TEXT_KEYS, path, f"{entry}.{field}")
    return BilingualText(
        de=require_str(raw, "de", path, f"{entry}.{field}"),
        en=require_str(raw, "en", path, f"{entry}.{field}"),
    )


def validate_http_url(raw: Any, path: Path, entry: str, field: str) -> str:
    """Validate that ``raw`` is an absolute ``http://`` or ``https://`` URL with a host."""
    if not isinstance(raw, str) or not raw.strip():
        raise rec_error(
            path, entry, f"field {field!r} must be an absolute http(s) address, got {raw!r}."
        )
    url = raw.strip()
    if any(ch.isspace() for ch in url):
        raise rec_error(
            path, entry, f"field {field!r} must be an absolute http(s) address, got {url!r}."
        )
    try:
        parts = urlsplit(url)
        _ = parts.port
    except ValueError as exc:
        raise rec_error(
            path, entry, f"field {field!r} must be an absolute http(s) address, got {url!r}."
        ) from exc
    if (
        parts.scheme not in ("http", "https")
        or not parts.netloc
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
    ):
        raise rec_error(
            path, entry, f"field {field!r} must be an absolute http(s) address, got {url!r}."
        )
    return url


def normalize_name(name: str) -> str:
    """Normalise whitespace and case for duplicate-name comparisons."""
    return " ".join(name.strip().split()).casefold()


def parse_coming_config(raw: Mapping[str, Any], path: Path) -> ComingConfig:
    """Validate and parse a ``coming.toml`` mapping into ``ComingConfig``."""
    reject_unknown_keys(raw, _COMING_TOP_KEYS, path, "top-level")
    raw_entries = raw.get("coming", [])
    if not isinstance(raw_entries, list):
        raise rec_error(path, "coming", "must be a list of tables.")

    entries: list[ComingElection] = []
    for idx, item in enumerate(raw_entries):
        entry = f"coming[{idx}]"
        if not isinstance(item, Mapping):
            raise rec_error(path, entry, "must be a table.")
        reject_unknown_keys(item, _COMING_ENTRY_KEYS, path, entry)

        kind_raw = require_str(item, "kind", path, entry)
        if kind_raw not in ELECTION_KINDS:
            raise rec_error(path, entry, f"has unknown election kind {kind_raw!r}.")
        entry_label = f"coming[{idx}] ({kind_raw})"

        certainty_raw = require_str(item, "certainty", path, entry_label)
        if certainty_raw not in COMING_CERTAINTIES:
            raise rec_error(
                path,
                entry_label,
                f"field 'certainty' must be one of {sorted(COMING_CERTAINTIES)}, "
                f"got {certainty_raw!r}.",
            )
        certainty = cast("ComingCertainty", certainty_raw)

        title = parse_bilingual_text(item.get("title"), path, entry_label, "title")
        when = parse_bilingual_text(item.get("when"), path, entry_label, "when")
        note = (
            parse_bilingual_text(item["note"], path, entry_label, "note")
            if "note" in item
            else None
        )
        source_url = validate_http_url(item.get("source_url"), path, entry_label, "source_url")
        if "checked_on" not in item:
            raise rec_error(path, entry_label, "field 'checked_on' is missing.")
        checked_on = parse_date(item["checked_on"], path, entry_label, "checked_on")

        from_date, to_date, year = _parse_coming_timing(
            item, certainty=certainty, path=path, entry_label=entry_label
        )
        entries.append(
            ComingElection(
                kind=cast("ElectionKind", kind_raw),
                title=title,
                certainty=certainty,
                year=year,
                when=when,
                from_date=from_date,
                to_date=to_date,
                note=note,
                source_url=source_url,
                checked_on=checked_on,
            )
        )

    return ComingConfig(path=path, entries=tuple(entries))


def _parse_coming_timing(
    item: Mapping[str, Any],
    *,
    certainty: ComingCertainty,
    path: Path,
    entry_label: str,
) -> tuple[date | None, date | None, int]:
    if certainty == "fixed":
        has_date = "date" in item
        has_from = "from" in item
        has_to = "to" in item
        if has_date and not has_from and not has_to:
            day = parse_date(item["date"], path, entry_label, "date")
            from_date, to_date = day, day
        elif not has_date and has_from and has_to:
            from_d = parse_date(item["from"], path, entry_label, "from")
            to_d = parse_date(item["to"], path, entry_label, "to")
            if from_d > to_d:
                raise rec_error(
                    path,
                    entry_label,
                    f"has 'from' ({from_d.isoformat()}) after 'to' ({to_d.isoformat()}).",
                )
            if from_d != to_d:
                raise rec_error(
                    path,
                    entry_label,
                    f"has certainty 'fixed' without a single day "
                    f"({from_d.isoformat()} to {to_d.isoformat()}).",
                )
            from_date, to_date = from_d, to_d
        else:
            raise rec_error(path, entry_label, "has certainty 'fixed' without a single day.")
        if "year" in item:
            year = parse_int(
                item["year"], path, entry_label, "year", minimum=_MIN_YEAR, maximum=_MAX_YEAR
            )
            if year != from_date.year:
                raise rec_error(
                    path,
                    entry_label,
                    f"field 'year' ({year}) does not match date year ({from_date.year}).",
                )
        else:
            year = from_date.year
        return from_date, to_date, year

    if certainty in ("window", "calculated"):
        if "date" in item:
            raise rec_error(
                path,
                entry_label,
                f"certainty {certainty!r} uses 'from' and 'to', not 'date'.",
            )
        if "from" not in item or "to" not in item:
            raise rec_error(
                path,
                entry_label,
                f"certainty {certainty!r} requires both 'from' and 'to'.",
            )
        from_date = parse_date(item["from"], path, entry_label, "from")
        to_date = parse_date(item["to"], path, entry_label, "to")
        if from_date > to_date:
            raise rec_error(
                path,
                entry_label,
                f"has 'from' ({from_date.isoformat()}) after 'to' ({to_date.isoformat()}).",
            )
        if "year" in item:
            year = parse_int(
                item["year"], path, entry_label, "year", minimum=_MIN_YEAR, maximum=_MAX_YEAR
            )
            if not (from_date.year <= year <= to_date.year):
                raise rec_error(
                    path,
                    entry_label,
                    f"field 'year' ({year}) lies outside {from_date.year}-{to_date.year}.",
                )
        else:
            year = to_date.year
        return from_date, to_date, year

    if any(k in item for k in ("date", "from", "to")):
        raise rec_error(
            path,
            entry_label,
            "certainty 'announced' must not set 'date', 'from' or 'to'.",
        )
    if "year" not in item:
        raise rec_error(path, entry_label, "certainty 'announced' requires 'year'.")
    year = parse_int(item["year"], path, entry_label, "year", minimum=_MIN_YEAR, maximum=_MAX_YEAR)
    return None, None, year


def load_coming_config(path: Path) -> ComingConfig | None:
    """Load ``coming.toml`` if present, else return ``None``."""
    if not path.is_file():
        return None
    return parse_coming_config(read_toml(path), path)


def latest_possible_day(entry: ComingElection) -> date:
    """Return the latest possible date of a coming election entry."""
    if entry.to_date is not None:
        return entry.to_date
    return date(entry.year, 12, 31)


def is_coming_due_by(entry: ComingElection, as_of: date) -> bool:
    """Return whether ``entry`` is due on or before ``as_of`` (freeze omission rule)."""
    return latest_possible_day(entry) <= as_of


def is_coming_past(entry: ComingElection, as_of: date) -> bool:
    """Return whether ``entry`` is strictly past ``as_of`` (records freshness rule)."""
    return latest_possible_day(entry) < as_of


def _age_reason(field: str, value: date, *, today: date, max_age_days: int) -> str | None:
    age_days = (today - value).days
    if age_days < 0:
        return f"{field} {value.isoformat()} is in the future (after {today.isoformat()})"
    if age_days > max_age_days:
        return f"{field} {value.isoformat()} is {age_days} days old (limit {max_age_days})"
    return None


def _collect_votes_findings(
    votes: DirectVotesConfig,
    *,
    today: date,
    max_age_days: int,
) -> list[RecordFinding]:
    findings: list[RecordFinding] = []
    for idx, vote in enumerate(votes.votes):
        reasons: list[str] = []
        age_msg = _age_reason("checked_on", vote.checked_on, today=today, max_age_days=max_age_days)
        if age_msg is not None:
            reasons.append(age_msg)
        if vote.vote_date > today:
            reasons.append(
                f"date {vote.vote_date.isoformat()} is in the future (after {today.isoformat()})"
            )
        if reasons:
            findings.append(
                RecordFinding(
                    file=votes.path,
                    entry=f"vote[{idx}] ({vote.kind}, {vote.vote_date.isoformat()})",
                    reasons=tuple(reasons),
                    page_url=vote.source_url or "",
                )
            )

    for idx, petition in enumerate(votes.petitions):
        reasons = []
        if petition.checked_on is not None:
            age_msg = _age_reason(
                "checked_on", petition.checked_on, today=today, max_age_days=max_age_days
            )
            if age_msg is not None:
                reasons.append(age_msg)
        if petition.petition_date is not None and petition.petition_date > today:
            reasons.append(
                f"date {petition.petition_date.isoformat()} is in the future "
                f"(after {today.isoformat()})"
            )
        elif petition.petition_date is None and petition.year > today.year:
            reasons.append(f"year {petition.year} is in the future (after {today.year})")
        if reasons:
            label = (
                petition.petition_date.isoformat()
                if petition.petition_date is not None
                else str(petition.year)
            )
            findings.append(
                RecordFinding(
                    file=votes.path,
                    entry=f"petition[{idx}] ({label}, {petition.title.en})",
                    reasons=tuple(reasons),
                    page_url=petition.source_url,
                )
            )

    for idx, rule in enumerate(votes.rules):
        reasons = []
        age_msg = _age_reason("checked_on", rule.checked_on, today=today, max_age_days=max_age_days)
        if age_msg is not None:
            reasons.append(age_msg)
        if rule.as_of > today:
            reasons.append(
                f"as_of {rule.as_of.isoformat()} is in the future (after {today.isoformat()})"
            )
        if reasons:
            findings.append(
                RecordFinding(
                    file=votes.path,
                    entry=f"rule[{idx}] ({rule.level}, {rule.title.en})",
                    reasons=tuple(reasons),
                    page_url=rule.source_url,
                )
            )
    return findings


def find_stale_or_past_records(
    coming: ComingConfig | None,
    council: CouncilConfig | None,
    votes: DirectVotesConfig | None = None,
    *,
    today: date,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
) -> tuple[RecordFinding, ...]:
    """Return every coming, council or direct-votes record older than ``max_age_days`` or past."""
    findings: list[RecordFinding] = []
    if coming is not None:
        for idx, item in enumerate(coming.entries):
            reasons: list[str] = []
            age_msg = _age_reason(
                "checked_on", item.checked_on, today=today, max_age_days=max_age_days
            )
            if age_msg is not None:
                reasons.append(age_msg)
            if is_coming_past(item, today):
                due_day = latest_possible_day(item)
                reasons.append(f"past (due by {due_day.isoformat()})")
            if reasons:
                findings.append(
                    RecordFinding(
                        file=coming.path,
                        entry=f"coming[{idx}] ({item.kind}, {item.title.en})",
                        reasons=tuple(reasons),
                        page_url=item.source_url,
                    )
                )

    if council is not None:
        age_msg = _age_reason("as_of", council.as_of, today=today, max_age_days=max_age_days)
        if age_msg is not None:
            findings.append(
                RecordFinding(
                    file=council.path,
                    entry=f"council ({council.election})",
                    reasons=(age_msg,),
                    page_url=council.source_url,
                )
            )

    if votes is not None:
        findings.extend(_collect_votes_findings(votes, today=today, max_age_days=max_age_days))

    return tuple(findings)


def check_records_freshness(
    instance_dir: Path,
    *,
    today: date,
    max_age_days: int = DEFAULT_MAX_AGE_DAYS,
    catalogue_dir: Path | None = None,
) -> tuple[RecordFinding, ...]:
    """Load an instance's ``coming.toml``, ``council.toml`` and ``votes.toml`` and check freshness."""
    from wahlen._catalogue_merge import resolve_instance_elections_and_checks
    from wahlen.council import load_council_config
    from wahlen.votes import load_votes_config

    elections_dir = instance_dir / "elections"
    council_path = elections_dir / "council.toml"
    area: AreaConfig | None = None
    own_states: frozenset[str] | None = None
    election_dates: dict[str, date] | None = None
    if (instance_dir / "instance.toml").is_file():
        area = load_instance(instance_dir).area
        own_states = frozenset({area.ars[:2], *(fk.ars[:2] for fk in area.former_keys)})
        if council_path.is_file():
            resolved = resolve_instance_elections_and_checks(
                area, instance_dir=instance_dir, catalogue_dir=catalogue_dir
            )
            election_dates = {e.slug: e.election_date for e in resolved.elections}
    parties_path = elections_dir / "parties.toml"
    party_registry = load_party_registry(
        parties_path if parties_path.is_file() else None,
        allowed_states=own_states,
    )
    coming = load_coming_config(elections_dir / "coming.toml")
    council = load_council_config(
        council_path,
        party_registry=party_registry,
        area=area,
        election_dates=election_dates,
    )
    votes = load_votes_config(elections_dir / "votes.toml", check_future=False)
    return find_stale_or_past_records(
        coming, council, votes, today=today, max_age_days=max_age_days
    )
