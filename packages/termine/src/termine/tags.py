"""Instance topic-tag catalogue reader, strict validator and linear-time rule engine.

Reads optional ``instances/<instance>/calendar/tags.toml``, validates every
declaration strictly (naming the file and entry on failure), and evaluates
fixed rules over event titles, categories and source labels in guaranteed
linear time without regex backtracking. Knows no municipality.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from malenter.instance import (
    field_error,
    read_toml,
    reject_unknown_keys,
    require_non_empty_str,
)
from termine.catalog import CategoriesCatalog
from termine.normalize import normalize_title

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_MIN_TITLE_PART_LETTERS = 4

_TAGS_TOP_KEYS: frozenset[str] = frozenset({"tag"})
_TAG_KEYS: frozenset[str] = frozenset(
    {
        "slug",
        "name",
        "source_categories",
        "title_words",
        "title_parts",
        "categories",
        "not_title",
    }
)
_BILINGUAL_KEYS: frozenset[str] = frozenset({"de", "en"})


@dataclass(frozen=True, slots=True)
class TagDecl:
    """One validated topic tag declaration and its compiled linear-time rules."""

    position: int
    slug: str
    name_de: str
    name_en: str
    source_categories: tuple[str, ...]
    normalized_source_categories: frozenset[str]
    title_words: tuple[str, ...]
    single_title_words: frozenset[str]
    phrase_title_words: tuple[str, ...]
    title_parts: tuple[str, ...]
    normalized_title_parts: tuple[str, ...]
    categories: tuple[str, ...]
    not_title: tuple[str, ...]
    not_title_parts: tuple[str, ...]
    not_title_phrases: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class TagsCatalog:
    """Validated ``calendar/tags.toml`` catalogue in declaration order."""

    path: Path
    tags: tuple[TagDecl, ...]

    @property
    def slugs(self) -> frozenset[str]:
        """Return all declared tag slugs."""
        return frozenset(tag.slug for tag in self.tags)

    def by_slug(self) -> dict[str, TagDecl]:
        """Map tag slugs to their declarations."""
        return {tag.slug: tag for tag in self.tags}

    def order_slugs(self, slugs: Iterable[str]) -> tuple[str, ...]:
        """Deduplicate and order ``slugs`` in ``tags.toml`` declaration order.

        Any slug not declared in this catalogue (for example a manual
        correction kept across a config edit) is appended sorted after all
        declared slugs.
        """
        pos = {tag.slug: tag.position for tag in self.tags}
        unique = dict.fromkeys(slugs)
        return tuple(sorted(unique, key=lambda s: (0, pos[s], s) if s in pos else (1, 0, s)))


def calendar_tags_path(instance_dir: Path) -> Path:
    """Return ``<instance_dir>/calendar/tags.toml``."""
    return instance_dir / "calendar" / "tags.toml"


def _fold_umlauts_and_marks(text: str) -> str:
    """Fold case, German umlauts (ä/ae, ö/oe, ü/ue, ß/ss) and combining marks in O(n)."""
    nfc = unicodedata.normalize("NFC", text)
    folded = nfc.casefold().replace("ä", "ae").replace("ö", "oe").replace("ü", "ue")
    decomposed = unicodedata.normalize("NFD", folded)
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return unicodedata.normalize("NFC", stripped)


def normalize_tag_label(text: str) -> str:
    """Normalise a source label identically to ``categories.toml`` plus umlaut folding."""
    base = normalize_title(text)
    if not base:
        return ""
    return _fold_umlauts_and_marks(base)


def tokenize_tag_text(text: str) -> tuple[str, ...]:
    """Normalise ``text`` and split into alphanumeric word tokens in linear time.

    Case, German umlauts, combining marks, dashes and typographic quotes make
    no difference.
    """
    norm = normalize_tag_label(text)
    if not norm:
        return ()
    tokens: list[str] = []
    start = -1
    for idx, ch in enumerate(norm):
        if ch.isalnum():
            if start < 0:
                start = idx
        elif start >= 0:
            tokens.append(norm[start:idx])
            start = -1
    if start >= 0:
        tokens.append(norm[start:])
    return tuple(tokens)


def _read_optional_str_list(
    entry: Mapping[str, Any],
    key: str,
    path: Path,
    field_prefix: str,
) -> tuple[str, ...]:
    if key not in entry:
        return ()
    raw_list = entry[key]
    if not isinstance(raw_list, list):
        raise field_error(path, f"{field_prefix}.{key}", "must be a list of strings")
    items: list[str] = []
    for idx, raw_item in enumerate(raw_list):
        if not isinstance(raw_item, str) or not raw_item.strip():
            raise field_error(path, f"{field_prefix}.{key}[{idx}]", "must be a non-empty string")
        items.append(raw_item.strip())
    return tuple(items)


def load_tags_file(path: Path) -> TagsCatalog:
    """Read and strictly validate ``calendar/tags.toml``.

    Refuses unknown keys, duplicate or invalid slugs, missing German/English
    names, empty/blank rule strings, ``title_parts`` entries shorter than four
    letters or spanning multiple tokens, and invalid category slugs.
    """
    raw = read_toml(path)
    reject_unknown_keys(raw, _TAGS_TOP_KEYS, path)

    tags_raw = raw.get("tag", [])
    if not isinstance(tags_raw, list):
        raise field_error(path, "tag", "must be a list of tables ([[tag]])")

    tags: list[TagDecl] = []
    seen_slugs: set[str] = set()

    for idx, entry in enumerate(tags_raw):
        prefix = f"tag[{idx}]"
        if not isinstance(entry, Mapping):
            raise field_error(path, prefix, "must be a table")
        reject_unknown_keys(entry, _TAG_KEYS, path, prefix)

        slug = require_non_empty_str(entry, "slug", path, f"{prefix}.slug")
        if _SLUG_RE.fullmatch(slug) is None:
            raise field_error(
                path,
                f"{prefix}.slug",
                f"must be a lowercase slug (^[a-z0-9][a-z0-9-]*$), got {slug!r}",
            )
        entry_label = f"tag[{idx}] ({slug!r})"
        if slug in seen_slugs:
            raise field_error(path, f"{entry_label}.slug", f"duplicates an earlier tag {slug!r}")
        seen_slugs.add(slug)

        name_raw = entry.get("name")
        if not isinstance(name_raw, Mapping):
            raise field_error(path, f"{entry_label}.name", "must be a table with 'de' and 'en'")
        reject_unknown_keys(name_raw, _BILINGUAL_KEYS, path, f"{entry_label}.name")
        name_de = require_non_empty_str(name_raw, "de", path, f"{entry_label}.name.de")
        name_en = require_non_empty_str(name_raw, "en", path, f"{entry_label}.name.en")

        source_categories = _read_optional_str_list(entry, "source_categories", path, entry_label)
        norm_src_cats: set[str] = set()
        for s_idx, raw_label in enumerate(source_categories):
            norm_label = normalize_tag_label(raw_label)
            if not norm_label:
                raise field_error(
                    path,
                    f"{entry_label}.source_categories[{s_idx}]",
                    "normalises to an empty string",
                )
            norm_src_cats.add(norm_label)

        title_words = _read_optional_str_list(entry, "title_words", path, entry_label)
        single_words: set[str] = set()
        phrases: list[str] = []
        for w_idx, raw_word in enumerate(title_words):
            toks = tokenize_tag_text(raw_word)
            if not toks:
                raise field_error(
                    path,
                    f"{entry_label}.title_words[{w_idx}]",
                    "normalises to no word tokens",
                )
            if len(toks) == 1:
                single_words.add(toks[0])
            else:
                phrases.append(f" {' '.join(toks)} ")

        title_parts = _read_optional_str_list(entry, "title_parts", path, entry_label)
        norm_parts: list[str] = []
        for p_idx, raw_part in enumerate(title_parts):
            nfc_part = unicodedata.normalize("NFC", raw_part)
            if any(ch.isspace() for ch in nfc_part):
                raise field_error(
                    path,
                    f"{entry_label}.title_parts[{p_idx}]",
                    "must be a single word piece without whitespace",
                )
            toks = tokenize_tag_text(nfc_part)
            if len(toks) != 1:
                raise field_error(
                    path,
                    f"{entry_label}.title_parts[{p_idx}]",
                    "must be a single word piece (got multiple or zero tokens)",
                )
            letter_count = sum(1 for ch in nfc_part if ch.isalpha())
            if letter_count < _MIN_TITLE_PART_LETTERS:
                raise field_error(
                    path,
                    f"{entry_label}.title_parts[{p_idx}]",
                    f"must have at least {_MIN_TITLE_PART_LETTERS} letters, got {raw_part!r}",
                )
            norm_parts.append(toks[0])

        categories = _read_optional_str_list(entry, "categories", path, entry_label)
        for c_idx, cat_slug in enumerate(categories):
            if _SLUG_RE.fullmatch(cat_slug) is None:
                raise field_error(
                    path,
                    f"{entry_label}.categories[{c_idx}]",
                    f"must be a lowercase slug (^[a-z0-9][a-z0-9-]*$), got {cat_slug!r}",
                )

        not_title = _read_optional_str_list(entry, "not_title", path, entry_label)
        neg_parts: list[str] = []
        neg_phrases: list[str] = []
        for n_idx, raw_neg in enumerate(not_title):
            toks = tokenize_tag_text(raw_neg)
            if not toks:
                raise field_error(
                    path,
                    f"{entry_label}.not_title[{n_idx}]",
                    "normalises to no word tokens",
                )
            if len(toks) == 1:
                neg_parts.append(toks[0])
            else:
                neg_phrases.append(f" {' '.join(toks)} ")

        tags.append(
            TagDecl(
                position=idx,
                slug=slug,
                name_de=name_de,
                name_en=name_en,
                source_categories=source_categories,
                normalized_source_categories=frozenset(norm_src_cats),
                title_words=title_words,
                single_title_words=frozenset(single_words),
                phrase_title_words=tuple(dict.fromkeys(phrases)),
                title_parts=title_parts,
                normalized_title_parts=tuple(dict.fromkeys(norm_parts)),
                categories=tuple(dict.fromkeys(categories)),
                not_title=not_title,
                not_title_parts=tuple(dict.fromkeys(neg_parts)),
                not_title_phrases=tuple(dict.fromkeys(neg_phrases)),
            )
        )

    return TagsCatalog(path=path, tags=tuple(tags))


def load_optional_tags(instance_dir: Path) -> TagsCatalog | None:
    """Load ``<instance_dir>/calendar/tags.toml`` if present, else return ``None``."""
    path = calendar_tags_path(instance_dir)
    if not path.exists():
        return None
    return load_tags_file(path)


def validate_tags_against_categories(
    tags: TagsCatalog | None,
    categories: CategoriesCatalog | None,
) -> None:
    """Verify every category slug referenced in ``tags.toml`` is declared in ``categories.toml``."""
    if tags is None or categories is None:
        return
    declared = categories.slugs
    allowed = ", ".join(sorted(declared))
    for tag in tags.tags:
        for c_idx, cat_slug in enumerate(tag.categories):
            if cat_slug not in declared:
                raise field_error(
                    tags.path,
                    f"tag[{tag.position}] ({tag.slug!r}).categories[{c_idx}]",
                    f"references undeclared category {cat_slug!r} (declared: {allowed})",
                )


def evaluate_event_tags(
    tags_catalog: TagsCatalog | None,
    *,
    title: str,
    category: str,
    source_categories: Sequence[str] = (),
) -> tuple[str, ...]:
    """Return matching tag slugs in ``tags.toml`` order for one event.

    A tag applies when at least one positive rule (``source_categories``,
    ``title_words``, ``title_parts``, or ``categories``) hits and no
    ``not_title`` entry hits. Runs in linear time over ``title``.
    """
    if tags_catalog is None or not tags_catalog.tags:
        return ()

    tokens = tokenize_tag_text(title)
    token_set = frozenset(tokens)
    padded_words = f" {' '.join(tokens)} " if tokens else ""
    joined_parts = "\x00".join(tokens)
    norm_labels = frozenset(norm for raw in source_categories if (norm := normalize_tag_label(raw)))

    matched: list[str] = []
    for tag in tags_catalog.tags:
        positive_hit = (
            (bool(tag.categories) and category in tag.categories)
            or (
                bool(tag.normalized_source_categories)
                and bool(tag.normalized_source_categories & norm_labels)
            )
            or (bool(tag.single_title_words) and bool(tag.single_title_words & token_set))
            or any(phrase in padded_words for phrase in tag.phrase_title_words)
            or any(part in joined_parts for part in tag.normalized_title_parts)
        )
        if not positive_hit:
            continue

        blocked = any(part in joined_parts for part in tag.not_title_parts) or any(
            phrase in padded_words for phrase in tag.not_title_phrases
        )
        if blocked:
            continue
        matched.append(tag.slug)

    return tuple(matched)
