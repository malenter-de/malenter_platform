"""Calendar feed declarations (``feeds.toml``), validation and matching rules.

Reads ``instances/<instance>/calendar/feeds.toml`` and ``[portals.termine].site``
from ``instance.toml``, validates every key and cross-reference strictly, and
evaluates which feeds an occurrence belongs to. Knows no municipality.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, cast
from urllib.parse import urlsplit

from malenter.instance import (
    InstanceConfig,
    InstanceConfigError,
    field_error,
    read_toml,
    reject_unknown_keys,
    require_non_empty_str,
    validate_url,
)
from termine.catalog import CategoriesCatalog
from termine.sources import CalendarSource

FeedGroup = Literal["all", "topic", "village"]
FEED_GROUPS: frozenset[str] = frozenset({"all", "topic", "village"})

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_TOP_KEYS: frozenset[str] = frozenset({"feed"})
_FEED_KEYS: frozenset[str] = frozenset(
    {
        "slug",
        "group",
        "title",
        "description",
        "categories",
        "areas",
        "sources",
        "exclude_feeds",
        "regular",
    }
)
_BILINGUAL_KEYS: frozenset[str] = frozenset({"de", "en"})


@dataclass(frozen=True, slots=True)
class FeedDecl:
    """One validated feed declaration from ``calendar/feeds.toml``."""

    position: int
    slug: str
    group: FeedGroup
    title_de: str
    title_en: str
    description_de: str
    description_en: str
    categories: tuple[str, ...] = ()
    areas: tuple[str, ...] = ()
    sources: tuple[str, ...] = ()
    exclude_feeds: tuple[str, ...] = ()
    regular: bool = True


@dataclass(frozen=True, slots=True)
class FeedsCatalog:
    """Validated ``calendar/feeds.toml`` catalogue in declaration order."""

    path: Path
    feeds: tuple[FeedDecl, ...]
    eval_order: tuple[str, ...]

    def by_slug(self) -> dict[str, FeedDecl]:
        """Map feed slugs to their validated declarations."""
        return {feed.slug: feed for feed in self.feeds}

    @property
    def slugs(self) -> frozenset[str]:
        """Return all declared feed slugs."""
        return frozenset(feed.slug for feed in self.feeds)


def calendar_feeds_path(instance_dir: Path) -> Path:
    """Return ``<instance_dir>/calendar/feeds.toml``."""
    return instance_dir / "calendar" / "feeds.toml"


def _parse_bilingual(
    mapping: Mapping[str, Any],
    key: str,
    path: Path,
    field: str,
) -> tuple[str, str]:
    raw = mapping.get(key)
    if not isinstance(raw, Mapping):
        raise field_error(path, field, "must be a table with 'de' and 'en'")
    reject_unknown_keys(raw, _BILINGUAL_KEYS, path, field)
    de = require_non_empty_str(raw, "de", path, f"{field}.de")
    en = require_non_empty_str(raw, "en", path, f"{field}.en")
    return (de, en)


def _parse_slug_list(
    mapping: Mapping[str, Any],
    key: str,
    path: Path,
    field: str,
    *,
    allow_underscore: bool = False,
) -> tuple[str, ...]:
    if key not in mapping:
        return ()
    raw = mapping[key]
    if not isinstance(raw, list):
        raise field_error(path, field, "must be a list of strings")
    pattern = re.compile(r"^[a-z0-9][a-z0-9_-]*$") if allow_underscore else _SLUG_RE
    seen: set[str] = set()
    items: list[str] = []
    for idx, val in enumerate(raw):
        if not isinstance(val, str) or not val.strip():
            raise field_error(path, f"{field}[{idx}]", "must be a non-empty string")
        cleaned = val.strip()
        if pattern.fullmatch(cleaned) is None:
            raise field_error(
                path,
                f"{field}[{idx}]",
                f"is not a valid lowercase identifier: {cleaned!r}",
            )
        if cleaned in seen:
            raise field_error(path, f"{field}[{idx}]", f"duplicates {cleaned!r}")
        seen.add(cleaned)
        items.append(cleaned)
    return tuple(items)


def _topological_eval_order(feeds: tuple[FeedDecl, ...], path: Path) -> tuple[str, ...]:
    """Order feeds so every ``exclude_feeds`` target is evaluated before its referrer."""
    by_slug = {feed.slug: feed for feed in feeds}
    state: dict[str, int] = {}  # 0/absent=unvisited, 1=visiting, 2=done
    order: list[str] = []

    def visit(slug: str, stack: list[str]) -> None:
        st = state.get(slug, 0)
        if st == 2:
            return
        if st == 1:
            cycle = " -> ".join([*stack[stack.index(slug) :], slug])
            raise field_error(path, f"feed ({slug!r}).exclude_feeds", f"contains a cycle: {cycle}")
        state[slug] = 1
        stack.append(slug)
        for dep in by_slug[slug].exclude_feeds:
            visit(dep, stack)
        stack.pop()
        state[slug] = 2
        order.append(slug)

    for feed in feeds:
        visit(feed.slug, [])
    return tuple(order)


def load_feeds_file(path: Path) -> FeedsCatalog:
    """Read and strictly validate ``calendar/feeds.toml``.

    Refuses unknown keys, duplicate slugs, invalid slugs or groups, missing
    German/English text, unknown or cyclic ``exclude_feeds`` targets, and empty
    feed lists, always naming ``path`` and the offending entry.
    """
    raw = read_toml(path)
    reject_unknown_keys(raw, _TOP_KEYS, path)

    entries_raw = raw.get("feed")
    if not isinstance(entries_raw, list) or not entries_raw:
        raise field_error(path, "feed", "must be a non-empty list of tables ([[feed]])")

    feeds: list[FeedDecl] = []
    seen_slugs: set[str] = set()

    for idx, entry in enumerate(entries_raw):
        prefix = f"feed[{idx}]"
        if not isinstance(entry, Mapping):
            raise field_error(path, prefix, "must be a table")
        reject_unknown_keys(entry, _FEED_KEYS, path, prefix)

        slug = require_non_empty_str(entry, "slug", path, f"{prefix}.slug")
        if _SLUG_RE.fullmatch(slug) is None:
            raise field_error(
                path,
                f"{prefix}.slug",
                f"must be a lowercase slug (^[a-z0-9][a-z0-9-]*$), got {slug!r}",
            )
        label = f"feed[{idx}] ({slug!r})"
        if slug in seen_slugs:
            raise field_error(path, f"{label}.slug", f"duplicates an earlier feed {slug!r}")
        seen_slugs.add(slug)

        raw_group = require_non_empty_str(entry, "group", path, f"{label}.group")
        if raw_group not in FEED_GROUPS:
            allowed = ", ".join(sorted(FEED_GROUPS))
            raise field_error(
                path,
                f"{label}.group",
                f"must be one of ({allowed}), got {raw_group!r}",
            )
        group = cast(FeedGroup, raw_group)

        title_de, title_en = _parse_bilingual(entry, "title", path, f"{label}.title")
        desc_de, desc_en = _parse_bilingual(entry, "description", path, f"{label}.description")

        categories = _parse_slug_list(entry, "categories", path, f"{label}.categories")
        areas = _parse_slug_list(entry, "areas", path, f"{label}.areas")
        sources = _parse_slug_list(
            entry, "sources", path, f"{label}.sources", allow_underscore=True
        )
        exclude_feeds = _parse_slug_list(entry, "exclude_feeds", path, f"{label}.exclude_feeds")

        if slug in exclude_feeds:
            raise field_error(path, f"{label}.exclude_feeds", "cannot exclude itself")

        if "regular" in entry:
            raw_regular = entry["regular"]
            if not isinstance(raw_regular, bool):
                raise field_error(path, f"{label}.regular", "must be a boolean")
            regular = raw_regular
        else:
            regular = True

        feeds.append(
            FeedDecl(
                position=idx,
                slug=slug,
                group=group,
                title_de=title_de,
                title_en=title_en,
                description_de=desc_de,
                description_en=desc_en,
                categories=categories,
                areas=areas,
                sources=sources,
                exclude_feeds=exclude_feeds,
                regular=regular,
            )
        )

    declared = frozenset(feed.slug for feed in feeds)
    for feed in feeds:
        for target in feed.exclude_feeds:
            if target not in declared:
                allowed = ", ".join(sorted(declared))
                raise field_error(
                    path,
                    f"feed ({feed.slug!r}).exclude_feeds",
                    f"references undeclared feed {target!r} (declared: {allowed})",
                )

    feeds_tuple = tuple(feeds)
    eval_order = _topological_eval_order(feeds_tuple, path)
    return FeedsCatalog(path=path, feeds=feeds_tuple, eval_order=eval_order)


def load_feeds(instance_dir: Path) -> FeedsCatalog:
    """Load and validate ``<instance_dir>/calendar/feeds.toml``."""
    return load_feeds_file(calendar_feeds_path(instance_dir))


def validate_feeds_against_instance(
    feeds: FeedsCatalog,
    *,
    instance: InstanceConfig,
    categories: CategoriesCatalog | None = None,
    sources: Mapping[str, CalendarSource] | None = None,
) -> None:
    """Cross-validate feed selectors and source feed lists against the instance files."""
    declared_categories = categories.slugs if categories is not None else None
    declared_localities = frozenset(loc.slug for loc in instance.localities)
    declared_sources = frozenset(sources) if sources is not None else None

    for feed in feeds.feeds:
        if declared_categories is not None:
            for cat in feed.categories:
                if cat not in declared_categories:
                    allowed = ", ".join(sorted(declared_categories))
                    raise field_error(
                        feeds.path,
                        f"feed ({feed.slug!r}).categories",
                        f"references undeclared category {cat!r} (declared: {allowed})",
                    )
        if declared_localities:
            for area in feed.areas:
                if area not in declared_localities:
                    allowed = ", ".join(sorted(declared_localities))
                    raise field_error(
                        feeds.path,
                        f"feed ({feed.slug!r}).areas",
                        f"references undeclared locality {area!r} (declared: {allowed})",
                    )
        if declared_sources is not None:
            for src_id in feed.sources:
                if src_id not in declared_sources:
                    allowed = ", ".join(sorted(declared_sources))
                    raise field_error(
                        feeds.path,
                        f"feed ({feed.slug!r}).sources",
                        f"references undeclared source {src_id!r} (declared: {allowed})",
                    )

    if sources is not None:
        by_slug = feeds.by_slug()
        feed_slugs = feeds.slugs
        allowed_feeds = ", ".join(sorted(feed_slugs))
        for src in sorted(sources.values(), key=lambda s: s.id):
            for slug in src.feeds:
                if slug not in feed_slugs:
                    msg = (
                        f"{src.toml_path}: field 'feeds' references undeclared feed {slug!r} "
                        f"not in {feeds.path} (declared: {allowed_feeds})"
                    )
                    raise InstanceConfigError(msg)
            # Ensure at least one feed declared by the source can accept its default_category.
            if not any(
                (not by_slug[slug].categories or src.default_category in by_slug[slug].categories)
                and (not by_slug[slug].sources or src.id in by_slug[slug].sources)
                for slug in src.feeds
            ):
                msg = (
                    f"{src.toml_path}: field 'feeds' ({list(src.feeds)}) contains no feed in "
                    f"{feeds.path} that matches default_category {src.default_category!r}"
                )
                raise InstanceConfigError(msg)


def load_termine_portal_site(instance_dir: Path) -> tuple[str, str]:
    """Read required ``[portals.termine].site`` from ``instance.toml``.

    Returns:
        ``(site_url_without_trailing_slash, domain_hostname)``.
    """
    toml_path = instance_dir / "instance.toml"
    raw = read_toml(toml_path)
    portals = raw.get("portals")
    if not isinstance(portals, Mapping):
        raise field_error(toml_path, "portals.termine", "is missing (calendar portal origin)")
    termine_raw = portals.get("termine")
    if not isinstance(termine_raw, Mapping):
        raise field_error(toml_path, "portals.termine", "is missing (calendar portal origin)")
    site = validate_url(termine_raw.get("site"), toml_path, "portals.termine.site").rstrip("/")
    parsed = urlsplit(site)
    if not parsed.hostname:
        raise field_error(toml_path, "portals.termine.site", f"has no hostname: {site!r}")
    return (site, parsed.hostname.lower())


def match_occurrence_feeds(
    feeds_catalog: FeedsCatalog,
    *,
    category: str,
    village: str | None,
    source_id: str,
    source_feeds: Collection[str] | None = None,
    regular: bool = False,
) -> tuple[str, ...]:
    """Return feed slugs matching an occurrence, in ``feeds.toml`` declaration order.

    When ``source_feeds`` (from the source declaration's ``feeds`` field) is
    provided, any ``group == "all"`` feed requires its slug to appear in
    ``source_feeds`` (so a district source declaring only ``["kreistag"]`` never
    enters ``alles`` even if a category rule reclassifies one of its items).
    A feed declaring ``regular = false`` excludes occurrences of regular events.
    """
    by_slug = feeds_catalog.by_slug()
    allowed_source_feeds = frozenset(source_feeds) if source_feeds is not None else None
    matched: dict[str, bool] = {}

    for slug in feeds_catalog.eval_order:
        feed = by_slug[slug]
        ok = True
        if (
            allowed_source_feeds is not None
            and feed.group == "all"
            and feed.slug not in allowed_source_feeds
        ):
            ok = False
        if ok and not feed.regular and regular:
            ok = False
        if ok and feed.categories and category not in feed.categories:
            ok = False
        if ok and feed.areas and (village is None or village not in feed.areas):
            ok = False
        if ok and feed.sources and source_id not in feed.sources:
            ok = False
        if ok and feed.exclude_feeds and any(matched.get(ex, False) for ex in feed.exclude_feeds):
            ok = False
        matched[slug] = ok

    return tuple(feed.slug for feed in feeds_catalog.feeds if matched.get(feed.slug, False))
