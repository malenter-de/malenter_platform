"""Instance place and category catalogue readers, validators and pure resolvers.

Reads optional ``instances/<instance>/calendar/places.toml`` and
``categories.toml`` files, validates them strictly (naming the file and entry
on every failure), and provides pure place-matching and category-resolution
functions. Knows no municipality.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from malenter.areas import AreaError, build_local_key
from malenter.instance import (
    ARS_PATTERN,
    InstanceConfigError,
    field_error,
    optional_non_empty_str,
    read_toml,
    reject_unknown_keys,
    require_non_empty_str,
)
from termine.normalize import normalize_place, normalize_title
from termine.sources import CalendarSource

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")

_PLACES_TOP_KEYS: frozenset[str] = frozenset({"place"})
_PLACE_KEYS: frozenset[str] = frozenset(
    {"slug", "name", "aliases", "address", "area", "outside", "area_open"}
)

_CATEGORIES_TOP_KEYS: frozenset[str] = frozenset({"category", "rule"})
_CATEGORY_KEYS: frozenset[str] = frozenset({"slug", "name"})
_BILINGUAL_KEYS: frozenset[str] = frozenset({"de", "en"})
_RULE_KEYS: frozenset[str] = frozenset({"match", "category"})


@dataclass(frozen=True, slots=True)
class PlaceDecl:
    """One validated venue declaration from ``calendar/places.toml``."""

    slug: str
    name: str
    aliases: tuple[str, ...]
    address: str | None
    area: str | None
    outside: bool
    area_open: bool

    @property
    def all_spellings(self) -> tuple[str, ...]:
        """Return the display name followed by all declared aliases."""
        return (self.name, *self.aliases)


@dataclass(frozen=True, slots=True)
class PlacesCatalog:
    """Validated ``calendar/places.toml`` catalogue."""

    path: Path
    places: tuple[PlaceDecl, ...]

    def by_slug(self) -> dict[str, PlaceDecl]:
        """Map place slugs to declarations."""
        return {place.slug: place for place in self.places}


@dataclass(frozen=True, slots=True)
class CategoryDecl:
    """One validated category declaration from ``calendar/categories.toml``."""

    slug: str
    name_de: str
    name_en: str


@dataclass(frozen=True, slots=True)
class CategoryRule:
    """One ordered category mapping rule from ``calendar/categories.toml``."""

    match: str
    normalized_match: str
    category: str


@dataclass(frozen=True, slots=True)
class CategoriesCatalog:
    """Validated ``calendar/categories.toml`` catalogue."""

    path: Path
    categories: tuple[CategoryDecl, ...]
    rules: tuple[CategoryRule, ...]

    @property
    def slugs(self) -> frozenset[str]:
        """Return all declared category slugs."""
        return frozenset(cat.slug for cat in self.categories)


def calendar_places_path(instance_dir: Path) -> Path:
    """Return ``<instance_dir>/calendar/places.toml``."""
    return instance_dir / "calendar" / "places.toml"


def calendar_categories_path(instance_dir: Path) -> Path:
    """Return ``<instance_dir>/calendar/categories.toml``."""
    return instance_dir / "calendar" / "categories.toml"


def _parse_optional_bool(mapping: Mapping[str, Any], key: str, path: Path, field: str) -> bool:
    if key not in mapping:
        return False
    val = mapping[key]
    if not isinstance(val, bool):
        raise field_error(path, field, "must be a boolean")
    return val


def _validate_area_ref(raw_area: str, path: Path, field: str) -> str:
    if ARS_PATTERN.fullmatch(raw_area):
        return raw_area
    if ":" in raw_area:
        parts = raw_area.split(":")
        if len(parts) != 2:
            raise field_error(
                path,
                field,
                f"must be a village slug, 12-digit ARS or '<ars>:<slug>', got {raw_area!r}",
            )
        try:
            return build_local_key(parts[0], parts[1])
        except AreaError as exc:
            raise field_error(path, field, str(exc)) from exc
    if _SLUG_RE.fullmatch(raw_area) is None:
        raise field_error(
            path,
            field,
            f"must be a lowercase slug (^[a-z0-9][a-z0-9-]*$), 12-digit ARS or '<ars>:<slug>', got {raw_area!r}",
        )
    return raw_area


def resolve_area_lookup_key(area_ref: str, municipality_ars: str) -> tuple[str, str]:
    """Resolve a ``places.toml`` ``area`` value to ``(key_scheme, core_area_key)``."""
    if ARS_PATTERN.fullmatch(area_ref):
        return ("ars", area_ref)
    if ":" in area_ref:
        return ("local", area_ref)
    return ("local", build_local_key(municipality_ars, area_ref))


def load_places_file(
    path: Path,
    *,
    known_areas: Collection[str] | None = None,
) -> PlacesCatalog:
    """Read and strictly validate ``calendar/places.toml``.

    Refuses unknown keys, duplicate slugs, any spelling shared by two places
    after :func:`normalize_place`, invalid ``area``/``outside``/``area_open``
    combinations, and (when ``known_areas`` is provided) unknown areas, naming
    both ``path`` and the offending entry.
    """
    raw = read_toml(path)
    reject_unknown_keys(raw, _PLACES_TOP_KEYS, path)

    entries_raw = raw.get("place", [])
    if not isinstance(entries_raw, list):
        raise field_error(path, "place", "must be a list of tables ([[place]])")

    places: list[PlaceDecl] = []
    seen_slugs: set[str] = set()
    seen_spellings: dict[str, str] = {}
    known_area_set = frozenset(known_areas) if known_areas is not None else None

    for idx, entry in enumerate(entries_raw):
        prefix = f"place[{idx}]"
        if not isinstance(entry, Mapping):
            raise field_error(path, prefix, "must be a table")
        reject_unknown_keys(entry, _PLACE_KEYS, path, prefix)

        slug = require_non_empty_str(entry, "slug", path, f"{prefix}.slug")
        if _SLUG_RE.fullmatch(slug) is None:
            raise field_error(
                path,
                f"{prefix}.slug",
                f"must be a lowercase slug (^[a-z0-9][a-z0-9-]*$), got {slug!r}",
            )
        entry_label = f"place[{idx}] ({slug!r})"
        if slug in seen_slugs:
            raise field_error(path, f"{entry_label}.slug", f"duplicates an earlier place {slug!r}")
        seen_slugs.add(slug)

        name = require_non_empty_str(entry, "name", path, f"{entry_label}.name")
        if not normalize_place(name):
            raise field_error(path, f"{entry_label}.name", "normalises to an empty string")

        aliases_raw = entry.get("aliases", [])
        if not isinstance(aliases_raw, list):
            raise field_error(path, f"{entry_label}.aliases", "must be a list of strings")
        aliases: list[str] = []
        for a_idx, raw_alias in enumerate(aliases_raw):
            if not isinstance(raw_alias, str) or not raw_alias.strip():
                raise field_error(
                    path,
                    f"{entry_label}.aliases[{a_idx}]",
                    "must be a non-empty string",
                )
            cleaned_alias = raw_alias.strip()
            if not normalize_place(cleaned_alias):
                raise field_error(
                    path,
                    f"{entry_label}.aliases[{a_idx}]",
                    "normalises to an empty string",
                )
            aliases.append(cleaned_alias)

        address = optional_non_empty_str(entry, "address", path, f"{entry_label}.address")
        raw_area = optional_non_empty_str(entry, "area", path, f"{entry_label}.area")
        area = (
            _validate_area_ref(raw_area, path, f"{entry_label}.area")
            if raw_area is not None
            else None
        )
        outside = _parse_optional_bool(entry, "outside", path, f"{entry_label}.outside")
        area_open = _parse_optional_bool(entry, "area_open", path, f"{entry_label}.area_open")

        active_modes = int(area is not None) + int(outside) + int(area_open)
        if active_modes != 1:
            raise field_error(
                path,
                entry_label,
                "must set exactly one of 'area', 'outside = true', or 'area_open = true'",
            )

        if known_area_set is not None and area is not None and area not in known_area_set:
            raise field_error(
                path,
                f"{entry_label}.area",
                f"references unknown core area {area!r}",
            )

        own_spellings = {normalize_place(s) for s in (name, *aliases)}
        for norm in sorted(own_spellings):
            if norm in seen_spellings:
                other_slug = seen_spellings[norm]
                raise field_error(
                    path,
                    entry_label,
                    (f"normalised spelling {norm!r} collides with earlier place {other_slug!r}"),
                )
            seen_spellings[norm] = slug

        places.append(
            PlaceDecl(
                slug=slug,
                name=name,
                aliases=tuple(aliases),
                address=address,
                area=area,
                outside=outside,
                area_open=area_open,
            )
        )

    return PlacesCatalog(path=path, places=tuple(places))


def load_optional_places(
    instance_dir: Path,
    *,
    known_areas: Collection[str] | None = None,
) -> PlacesCatalog | None:
    """Load ``<instance_dir>/calendar/places.toml`` if present, else return ``None``."""
    path = calendar_places_path(instance_dir)
    if not path.exists():
        return None
    return load_places_file(path, known_areas=known_areas)


def load_categories_file(path: Path) -> CategoriesCatalog:
    """Read and strictly validate ``calendar/categories.toml``."""
    raw = read_toml(path)
    reject_unknown_keys(raw, _CATEGORIES_TOP_KEYS, path)

    cats_raw = raw.get("category", [])
    if not isinstance(cats_raw, list):
        raise field_error(path, "category", "must be a list of tables ([[category]])")

    categories: list[CategoryDecl] = []
    seen_slugs: set[str] = set()
    for idx, entry in enumerate(cats_raw):
        prefix = f"category[{idx}]"
        if not isinstance(entry, Mapping):
            raise field_error(path, prefix, "must be a table")
        reject_unknown_keys(entry, _CATEGORY_KEYS, path, prefix)

        slug = require_non_empty_str(entry, "slug", path, f"{prefix}.slug")
        if _SLUG_RE.fullmatch(slug) is None:
            raise field_error(
                path,
                f"{prefix}.slug",
                f"must be a lowercase slug (^[a-z0-9][a-z0-9-]*$), got {slug!r}",
            )
        entry_label = f"category[{idx}] ({slug!r})"
        if slug in seen_slugs:
            raise field_error(
                path, f"{entry_label}.slug", f"duplicates an earlier category {slug!r}"
            )
        seen_slugs.add(slug)

        name_raw = entry.get("name")
        if not isinstance(name_raw, Mapping):
            raise field_error(path, f"{entry_label}.name", "must be a table with 'de' and 'en'")
        reject_unknown_keys(name_raw, _BILINGUAL_KEYS, path, f"{entry_label}.name")
        name_de = require_non_empty_str(name_raw, "de", path, f"{entry_label}.name.de")
        name_en = require_non_empty_str(name_raw, "en", path, f"{entry_label}.name.en")
        categories.append(CategoryDecl(slug=slug, name_de=name_de, name_en=name_en))

    rules_raw = raw.get("rule", [])
    if not isinstance(rules_raw, list):
        raise field_error(path, "rule", "must be a list of tables ([[rule]])")

    rules: list[CategoryRule] = []
    for idx, entry in enumerate(rules_raw):
        prefix = f"rule[{idx}]"
        if not isinstance(entry, Mapping):
            raise field_error(path, prefix, "must be a table")
        reject_unknown_keys(entry, _RULE_KEYS, path, prefix)

        match_text = require_non_empty_str(entry, "match", path, f"{prefix}.match")
        norm_match = normalize_title(match_text)
        if not norm_match:
            raise field_error(path, f"{prefix}.match", "normalises to an empty string")
        cat_slug = require_non_empty_str(entry, "category", path, f"{prefix}.category")
        if cat_slug not in seen_slugs:
            allowed = ", ".join(sorted(seen_slugs))
            raise field_error(
                path,
                f"{prefix}.category",
                f"references undeclared category {cat_slug!r} (declared: {allowed})",
            )
        rules.append(CategoryRule(match=match_text, normalized_match=norm_match, category=cat_slug))

    return CategoriesCatalog(path=path, categories=tuple(categories), rules=tuple(rules))


def load_optional_categories(instance_dir: Path) -> CategoriesCatalog | None:
    """Load ``<instance_dir>/calendar/categories.toml`` if present, else return ``None``."""
    path = calendar_categories_path(instance_dir)
    if not path.exists():
        return None
    return load_categories_file(path)


def validate_source_categories(
    sources: Mapping[str, CalendarSource],
    categories: CategoriesCatalog | None,
) -> None:
    """Verify every source's ``default_category`` is declared in ``categories.toml``."""
    if categories is None:
        return
    declared = categories.slugs
    allowed = ", ".join(sorted(declared))
    for source in sorted(sources.values(), key=lambda s: s.id):
        if source.default_category not in declared:
            msg = (
                f"{source.toml_path}: field 'default_category' ({source.default_category!r}) "
                f"is not declared in {categories.path} (declared: {allowed})"
            )
            raise InstanceConfigError(msg)


def build_place_lookup(places: Sequence[PlaceDecl]) -> dict[str, PlaceDecl]:
    """Build an exact normalised-spelling lookup map from ``places``."""
    lookup: dict[str, PlaceDecl] = {}
    for place in places:
        for spelling in place.all_spellings:
            norm = normalize_place(spelling)
            if norm:
                lookup[norm] = place
    return lookup


def resolve_place_text[T](
    location_text: str | None,
    place_lookup: Mapping[str, T],
) -> T | None:
    """Match printed ``location_text`` strictly by exact equality after :func:`normalize_place`.

    Never guesses from a substring or partial name.
    """
    if location_text is None:
        return None
    norm = normalize_place(location_text)
    if not norm:
        return None
    return place_lookup.get(norm)


def choose_event_place[T](
    occurrence_places: Sequence[T | None],
    *,
    leading_place: T | None = None,
    tie_key: Callable[[T], Any] | None = None,
) -> T | None:
    """Choose the place shared by most occurrences of an event.

    When tied with ``None`` (unmatched/unknown), returns ``None`` so an
    unmatched occurrence never falsely inherits a known venue; when tied
    between known venues, prefers ``leading_place`` if tied, else the lowest
    ``tie_key``.
    """
    if not occurrence_places:
        return leading_place
    counts: Counter[T | None] = Counter(occurrence_places)
    top_count = max(counts.values())
    winners = [place for place, count in counts.items() if count == top_count]
    if len(winners) == 1:
        return winners[0]
    if None in winners:
        return None
    non_null = [w for w in winners if w is not None]
    if leading_place is not None and leading_place in non_null:
        return leading_place
    if tie_key is not None:
        return min(non_null, key=tie_key)
    return min(non_null, key=str)


def resolve_category(
    categories_text: Sequence[str],
    *,
    default_category: str,
    rules: Sequence[CategoryRule],
) -> str:
    """Resolve an event's category from ``categories_text`` by file-ordered ``rules``.

    The first matching rule in ``rules`` order wins; if none matches, returns
    ``default_category``.
    """
    if not categories_text or not rules:
        return default_category
    norm_cats = {normalize_title(item) for item in categories_text}
    norm_cats.discard("")
    if not norm_cats:
        return default_category
    for rule in rules:
        if rule.normalized_match in norm_cats:
            return rule.category
    return default_category
