"""Calendar source declaration reader and validator.

Reads and validates ``instances/<instance>/calendar/sources/<id>.toml`` files
according to the calendar source declaration contract. Every unknown field,
unknown format or invalid value raises :class:`InstanceConfigError` naming both
the file path and the offending field. Knows no municipality.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Literal, cast

from event_feeds import Quirks, ReadOptions
from malenter.instance import (
    ISO_DATE_PATTERN,
    InstanceConfigError,
    field_error,
    optional_non_empty_str,
    read_toml,
    reject_unknown_keys,
    require_non_empty_str,
    validate_url,
)
from malenter.register import SPDX_LICENCE_PATTERN

SourceFormat = Literal["ical", "rss", "tribe", "destination_one", "jsonld", "page"]
SourceLane = Literal["direct", "proposal"]

SOURCE_FORMATS: frozenset[str] = frozenset(
    {"ical", "rss", "tribe", "destination_one", "jsonld", "page"}
)
SOURCE_LANES: frozenset[str] = frozenset({"direct", "proposal"})
VALID_RANKS: frozenset[int] = frozenset({1, 2, 3, 4})

_SOURCE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
_FEED_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_EVERY_RE = re.compile(r"^([1-9]\d*)([mhd])$")

_TOP_LEVEL_KEYS: frozenset[str] = frozenset(
    {
        "id",
        "name",
        "homepage",
        "format",
        "address",
        "lane",
        "every",
        "rank",
        "feeds",
        "default_category",
        "texts",
        "terms",
        "release",
        "quirks",
        "rss",
        "original",
    }
)
_TERMS_KEYS: frozenset[str] = frozenset(
    {"licence", "read_on", "note", "note_de", "note_en", "asked_on", "answer"}
)
_RELEASE_KEYS: frozenset[str] = frozenset({"by", "on"})
_QUIRKS_KEYS: frozenset[str] = frozenset(
    {
        "utc_is_local",
        "ignore_end",
        "midnight_is_untimed",
        "empty_page_text",
        "refusal_texts",
        "skip_titles",
        "cancelled_prefixes",
    }
)
_RSS_KEYS: frozenset[str] = frozenset({"title_pattern"})
_ORIGINAL_KEYS: frozenset[str] = frozenset(
    {"public", "checked_by_hand_on", "known_fields", "allowed_contacts"}
)


@dataclass(frozen=True, slots=True)
class SourceTerms:
    """Validated ``[terms]`` table of a calendar source declaration."""

    licence: str
    read_on: date
    note: str
    note_de: str | None = None
    note_en: str | None = None
    asked_on: date | None = None
    answer: str | None = None


@dataclass(frozen=True, slots=True)
class SourceRelease:
    """Validated ``[release]`` table recording the initial human check of a source."""

    by: str
    on: date


@dataclass(frozen=True, slots=True)
class SourceOriginal:
    """Validated ``[original]`` table governing public archiving of raw originals."""

    public: bool = False
    checked_by_hand_on: date | None = None
    known_fields: tuple[str, ...] = ()
    allowed_contacts: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class CalendarSource:
    """Validated calendar source declaration implementing ``malenter.load.SourceMetadata``."""

    id: str
    name: str
    homepage: str
    format: SourceFormat
    address: str
    lane: SourceLane
    every: str
    rank: int
    feeds: tuple[str, ...]
    default_category: str
    terms_info: SourceTerms
    toml_path: Path
    texts: bool = False
    release: SourceRelease | None = None
    quirks: Quirks = field(default_factory=Quirks)
    rss_title_pattern: str | None = None
    original: SourceOriginal = field(default_factory=SourceOriginal)

    @property
    def title(self) -> str:
        """Human-readable source title for ``core.source``."""
        return self.name

    @property
    def publisher(self) -> str:
        """Publishing organisation for ``core.source``."""
        return self.name

    @property
    def licence(self) -> str | None:
        """Declared source-level SPDX licence for ``core.source``, or ``None`` when unstated/per-item."""
        low = self.terms_info.licence.lower()
        if low == "none stated" or low.startswith("per-item"):
            return None
        return self.terms_info.licence

    @property
    def terms(self) -> str | None:
        """Terms-of-use note with read date for ``core.source``."""
        return f"{self.terms_info.note} (read {self.terms_info.read_on.isoformat()})"

    def to_read_options(self, *, zone: str = "Europe/Berlin", country: str = "DE") -> ReadOptions:
        """Build an ``event_feeds.ReadOptions`` value from this source's quirks."""
        return ReadOptions(
            zone=zone,
            country=country,
            quirks=self.quirks,
            rss_title_pattern=self.rss_title_pattern,
        )


def _parse_toml_date(raw: Any, path: Path, field: str) -> date:
    if isinstance(raw, date):
        from datetime import datetime

        if isinstance(raw, datetime):
            raise field_error(path, field, "must be a date (YYYY-MM-DD), not a datetime")
        return raw
    if isinstance(raw, str) and ISO_DATE_PATTERN.fullmatch(raw.strip()):
        try:
            return date.fromisoformat(raw.strip())
        except ValueError as exc:
            raise field_error(path, field, f"is not a valid calendar date: {exc}") from exc
    raise field_error(path, field, "must be a TOML date (YYYY-MM-DD)")


def _require_bool(
    mapping: Mapping[str, Any], key: str, path: Path, field: str, default: bool
) -> bool:
    if key not in mapping:
        return default
    val = mapping[key]
    if not isinstance(val, bool):
        raise field_error(path, field, "must be a boolean")
    return val


def _parse_str_list(
    mapping: Mapping[str, Any],
    key: str,
    path: Path,
    field: str,
    *,
    required: bool = False,
    allow_empty_items: bool = False,
) -> tuple[str, ...]:
    if key not in mapping:
        if required:
            raise field_error(path, field, "is missing")
        return ()
    raw = mapping[key]
    if not isinstance(raw, list):
        raise field_error(path, field, "must be a list of strings")
    items: list[str] = []
    for idx, item in enumerate(raw):
        if not isinstance(item, str):
            raise field_error(path, f"{field}[{idx}]", "must be a string")
        if not allow_empty_items and not item.strip():
            raise field_error(path, f"{field}[{idx}]", "must be a non-empty string")
        items.append(item)
    return tuple(items)


def _parse_terms(raw: Mapping[str, Any], path: Path) -> SourceTerms:
    terms_raw = raw.get("terms")
    if not isinstance(terms_raw, Mapping):
        raise field_error(path, "terms", "is missing or must be a table")
    reject_unknown_keys(terms_raw, _TERMS_KEYS, path, "terms")
    licence = require_non_empty_str(terms_raw, "licence", path, "terms.licence")
    if licence.lower() not in {"none stated", "per-item"} and not SPDX_LICENCE_PATTERN.fullmatch(
        licence
    ):
        raise field_error(
            path,
            "terms.licence",
            (
                "must be an SPDX identifier (for example 'CC-BY-4.0'), "
                f"'none stated' or 'per-item', got {licence!r}"
            ),
        )
    if "read_on" not in terms_raw:
        raise field_error(path, "terms.read_on", "is missing")
    read_on = _parse_toml_date(terms_raw["read_on"], path, "terms.read_on")
    note = require_non_empty_str(terms_raw, "note", path, "terms.note")
    note_de = optional_non_empty_str(terms_raw, "note_de", path, "terms.note_de")
    note_en = optional_non_empty_str(terms_raw, "note_en", path, "terms.note_en")
    asked_on = (
        _parse_toml_date(terms_raw["asked_on"], path, "terms.asked_on")
        if "asked_on" in terms_raw
        else None
    )
    answer = optional_non_empty_str(terms_raw, "answer", path, "terms.answer")
    return SourceTerms(
        licence=licence,
        read_on=read_on,
        note=note,
        note_de=note_de,
        note_en=note_en,
        asked_on=asked_on,
        answer=answer,
    )


def _parse_release(raw: Mapping[str, Any], path: Path) -> SourceRelease | None:
    if "release" not in raw:
        return None
    rel_raw = raw["release"]
    if not isinstance(rel_raw, Mapping):
        raise field_error(path, "release", "must be a table")
    reject_unknown_keys(rel_raw, _RELEASE_KEYS, path, "release")
    by = require_non_empty_str(rel_raw, "by", path, "release.by")
    if "on" not in rel_raw:
        raise field_error(path, "release.on", "is missing")
    on = _parse_toml_date(rel_raw["on"], path, "release.on")
    return SourceRelease(by=by, on=on)


def _parse_quirks(raw: Mapping[str, Any], path: Path) -> Quirks:
    if "quirks" not in raw:
        return Quirks()
    quirks_raw = raw["quirks"]
    if not isinstance(quirks_raw, Mapping):
        raise field_error(path, "quirks", "must be a table")
    reject_unknown_keys(quirks_raw, _QUIRKS_KEYS, path, "quirks")
    utc_is_local = _require_bool(quirks_raw, "utc_is_local", path, "quirks.utc_is_local", False)
    ignore_end = _require_bool(quirks_raw, "ignore_end", path, "quirks.ignore_end", False)
    midnight_is_untimed = _require_bool(
        quirks_raw, "midnight_is_untimed", path, "quirks.midnight_is_untimed", False
    )
    empty_page_text = quirks_raw.get("empty_page_text", "")
    if not isinstance(empty_page_text, str):
        raise field_error(path, "quirks.empty_page_text", "must be a string")
    refusal_texts = _parse_str_list(quirks_raw, "refusal_texts", path, "quirks.refusal_texts")
    skip_titles = _parse_str_list(quirks_raw, "skip_titles", path, "quirks.skip_titles")
    cancelled_prefixes = _parse_str_list(
        quirks_raw, "cancelled_prefixes", path, "quirks.cancelled_prefixes"
    )
    return Quirks(
        utc_is_local=utc_is_local,
        ignore_end=ignore_end,
        midnight_is_untimed=midnight_is_untimed,
        empty_page_text=empty_page_text,
        refusal_texts=refusal_texts,
        skip_titles=skip_titles,
        cancelled_prefixes=cancelled_prefixes,
    )


def _parse_rss(raw: Mapping[str, Any], path: Path, fmt: SourceFormat) -> str | None:
    if "rss" not in raw:
        return None
    if fmt != "rss":
        raise field_error(path, "rss", "is only allowed when format is 'rss'")
    rss_raw = raw["rss"]
    if not isinstance(rss_raw, Mapping):
        raise field_error(path, "rss", "must be a table")
    reject_unknown_keys(rss_raw, _RSS_KEYS, path, "rss")
    pattern = optional_non_empty_str(rss_raw, "title_pattern", path, "rss.title_pattern")
    if pattern is not None:
        try:
            re.compile(pattern)
        except re.error as exc:
            raise field_error(path, "rss.title_pattern", f"is not a valid regex: {exc}") from exc
    return pattern


def _parse_original(raw: Mapping[str, Any], path: Path) -> SourceOriginal:
    if "original" not in raw:
        return SourceOriginal()
    orig_raw = raw["original"]
    if not isinstance(orig_raw, Mapping):
        raise field_error(path, "original", "must be a table")
    reject_unknown_keys(orig_raw, _ORIGINAL_KEYS, path, "original")
    public = _require_bool(orig_raw, "public", path, "original.public", False)
    checked = (
        _parse_toml_date(orig_raw["checked_by_hand_on"], path, "original.checked_by_hand_on")
        if "checked_by_hand_on" in orig_raw
        else None
    )
    if public and checked is None:
        raise field_error(
            path,
            "original.checked_by_hand_on",
            "is required when original.public is true",
        )
    known_fields = _parse_str_list(orig_raw, "known_fields", path, "original.known_fields")
    allowed_contacts = _parse_str_list(
        orig_raw, "allowed_contacts", path, "original.allowed_contacts"
    )
    return SourceOriginal(
        public=public,
        checked_by_hand_on=checked,
        known_fields=known_fields,
        allowed_contacts=allowed_contacts,
    )


def load_calendar_source_file(toml_path: Path) -> CalendarSource:
    """Read and strictly validate a single calendar source TOML file.

    Args:
        toml_path: Path to ``<instance>/calendar/sources/<id>.toml``.

    Returns:
        The validated :class:`CalendarSource`.

    Raises:
        InstanceConfigError: On any missing, unknown, or malformed field,
            always naming ``toml_path``.
    """
    raw = read_toml(toml_path)
    reject_unknown_keys(raw, _TOP_LEVEL_KEYS, toml_path)

    source_id = require_non_empty_str(raw, "id", toml_path, "id")
    if _SOURCE_ID_RE.fullmatch(source_id) is None:
        raise field_error(
            toml_path,
            "id",
            f"must match ^[a-z0-9][a-z0-9_-]*$, got {source_id!r}",
        )
    if source_id != toml_path.stem:
        raise field_error(
            toml_path,
            "id",
            f"must match filename stem {toml_path.stem!r}, got {source_id!r}",
        )
    name = require_non_empty_str(raw, "name", toml_path, "name")
    homepage = validate_url(raw.get("homepage"), toml_path, "homepage")

    raw_format = require_non_empty_str(raw, "format", toml_path, "format")
    if raw_format not in SOURCE_FORMATS:
        allowed = ", ".join(sorted(SOURCE_FORMATS))
        raise field_error(toml_path, "format", f"must be one of ({allowed}), got {raw_format!r}")
    fmt = cast(SourceFormat, raw_format)

    address = validate_url(raw.get("address"), toml_path, "address")

    raw_lane = require_non_empty_str(raw, "lane", toml_path, "lane")
    if raw_lane not in SOURCE_LANES:
        allowed = ", ".join(sorted(SOURCE_LANES))
        raise field_error(toml_path, "lane", f"must be one of ({allowed}), got {raw_lane!r}")
    lane = cast(SourceLane, raw_lane)

    every = require_non_empty_str(raw, "every", toml_path, "every")
    if _EVERY_RE.fullmatch(every) is None:
        raise field_error(
            toml_path,
            "every",
            f"must be a positive duration like '3h', '6h', '1d', got {every!r}",
        )

    if "rank" not in raw:
        raise field_error(toml_path, "rank", "is missing")
    rank = raw["rank"]
    if isinstance(rank, bool) or not isinstance(rank, int) or rank not in VALID_RANKS:
        raise field_error(toml_path, "rank", f"must be an integer in 1..4, got {rank!r}")

    feeds = _parse_str_list(raw, "feeds", toml_path, "feeds", required=True)
    if not feeds:
        raise field_error(toml_path, "feeds", "must contain at least one feed slug")
    for idx, slug in enumerate(feeds):
        if _FEED_SLUG_RE.fullmatch(slug) is None:
            raise field_error(
                toml_path,
                f"feeds[{idx}]",
                f"must be a lowercase slug (^[a-z0-9][a-z0-9-]*$), got {slug!r}",
            )

    default_category = require_non_empty_str(raw, "default_category", toml_path, "default_category")
    texts = _require_bool(raw, "texts", toml_path, "texts", False)
    terms_info = _parse_terms(raw, toml_path)
    release = _parse_release(raw, toml_path)
    quirks = _parse_quirks(raw, toml_path)
    rss_title_pattern = _parse_rss(raw, toml_path, fmt)
    original = _parse_original(raw, toml_path)

    return CalendarSource(
        id=source_id,
        name=name,
        homepage=homepage,
        format=fmt,
        address=address,
        lane=lane,
        every=every,
        rank=rank,
        feeds=feeds,
        default_category=default_category,
        terms_info=terms_info,
        toml_path=toml_path,
        texts=texts,
        release=release,
        quirks=quirks,
        rss_title_pattern=rss_title_pattern,
        original=original,
    )


def calendar_sources_dir(instance_dir: Path) -> Path:
    """Return ``<instance_dir>/calendar/sources``."""
    return instance_dir / "calendar" / "sources"


def load_calendar_source(instance_dir: Path, source_id: str) -> CalendarSource:
    """Load one calendar source declaration by filename stem or declared ``id``."""
    if not source_id or not source_id.strip():
        msg = f"{calendar_sources_dir(instance_dir)}: field 'source' must be a non-empty string"
        raise InstanceConfigError(msg)
    clean_id = source_id.strip()
    sources_dir = calendar_sources_dir(instance_dir)
    direct = sources_dir / f"{clean_id}.toml"
    if direct.is_file():
        return load_calendar_source_file(direct)
    if sources_dir.is_dir():
        for candidate in sorted(sources_dir.glob("*.toml")):
            source = load_calendar_source_file(candidate)
            if source.id == clean_id:
                return source
    return load_calendar_source_file(direct)


def load_all_calendar_sources(instance_dir: Path) -> dict[str, CalendarSource]:
    """Load and validate every ``*.toml`` under ``<instance_dir>/calendar/sources/``."""
    sources_dir = calendar_sources_dir(instance_dir)
    if not sources_dir.is_dir():
        msg = f"Calendar sources directory not found: {sources_dir}"
        raise InstanceConfigError(msg)
    toml_files = sorted(sources_dir.glob("*.toml"))
    if not toml_files:
        msg = f"No calendar source declarations found under {sources_dir}"
        raise InstanceConfigError(msg)
    loaded: dict[str, CalendarSource] = {}
    for toml_path in toml_files:
        source = load_calendar_source_file(toml_path)
        if source.id in loaded:
            prev = loaded[source.id].toml_path
            msg = (
                f"{toml_path}: duplicate calendar source id {source.id!r} "
                f"(already declared in {prev})"
            )
            raise InstanceConfigError(msg)
        loaded[source.id] = source
    return loaded


def find_unexpected_public_originals(
    sources: Mapping[str, CalendarSource],
    *,
    allowed_ids: Collection[str],
) -> tuple[str, ...]:
    """Return sorted source ids setting ``original.public = true`` outside ``allowed_ids``.

    Used by source-directory audits and tests to ensure no source enables
    public archiving of raw originals beyond the explicitly authorised set.
    """
    allowed = frozenset(allowed_ids)
    return tuple(
        sorted(src.id for src in sources.values() if src.original.public and src.id not in allowed)
    )
