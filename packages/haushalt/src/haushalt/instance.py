"""Instance, source and corrections configuration reader for budget workflows.

Reads an instance's ``instance.toml`` (its area, optional framework and root
level declarations), optional ``corrections.toml`` (reviewed hold-back, refile,
amend and assign entries), and a source's ``sources/<id>.toml`` together with
its discovery state file ``sources/<id>.state.json``. Every missing or malformed
field raises :class:`InstanceConfigError` (or :class:`CorrectionsError`) naming
both the file and the field.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from email.utils import parsedate_to_datetime
from functools import cache
from itertools import pairwise
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import unquote, urlsplit

from haushaltsrecht import StateProfile, UnknownStateError, get_state_profile
from malenter.instance import (
    AREA_LEVELS,
    ARS_PATTERN,
    AreaConfig,
    InstanceConfigError,
    open_source_toml,
    parse_area,
    parse_intake_exceptions,
    parse_project_name,
    parse_source_header,
)
from malenter.instance import (
    field_error as _field_error,
)
from malenter.instance import (
    optional_non_empty_str as _optional_non_empty_str,
)
from malenter.instance import (
    read_json as _read_json,
)
from malenter.instance import (
    read_toml as _read_toml,
)
from malenter.instance import (
    require_non_empty_str as _require_non_empty_str,
)
from malenter.intake import IntakeException
from malenter.register import (
    DATASET_CADENCES,
    SPDX_LICENCE_PATTERN,
    DatasetConfig,
    parse_datasets,
)

PORTAL_LANGUAGE_PATTERN = re.compile(r"^[a-z]{2}(?:-[a-z0-9]+)*$")
UNIT_SLUG_PATTERN = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
ALLOWED_CORRECTION_STATEMENTS = frozenset({"result", "financial"})
ALLOWED_ZERO_TABLE_SOURCES = frozenset({"overall"})
_DEPARTMENT_HEADING_FIELDS = frozenset({"actual", "planned"})
_UNITS_FIELDS = frozenset({"moved", "buildings"})
_UNIT_MOVE_FIELDS = frozenset({"plan_year", "slug", "year", "key"})
_UNIT_BUILDING_FIELDS = frozenset({"from_plan_year", "to_plan_year", "building_slug", "task_slug"})
_MOVED_NOTE_PLACEHOLDER_RE = re.compile(r"\{([^{}]*)\}")
_MOVED_NOTE_ALLOWED_PLACEHOLDERS = frozenset({"year", "key"})
_PORTAL_LOCALIZED_URL_FIELDS = frozenset(
    {"project", "imprint", "privacy", "accessibility", "feedback"}
)
_PORTAL_FIELDS = frozenset(
    {
        "languages",
        "site",
        "project_name",
        "source_code",
        *_PORTAL_LOCALIZED_URL_FIELDS,
    }
)
_HOLD_BACK_FIELDS = frozenset(
    {"plan_year", "level", "key", "slug", "statement", "reason", "note_en"}
)
_ZERO_TABLE_FIELDS = frozenset(
    {
        "plan_year",
        "statement",
        "level",
        "key",
        "slug",
        "pages",
        "printed_source",
        "evidence_pages",
        "overview_pages",
        "reason",
        "note",
        "note_en",
        "group",
    }
)
_REFILE_FIELDS = frozenset(
    {
        "plan_year",
        "page",
        "statement",
        "level",
        "key",
        "slug",
        "reason",
        "note",
        "note_en",
        "group",
    }
)
_AMEND_FIELDS = frozenset(
    {
        "plan_year",
        "statement",
        "level",
        "key",
        "slug",
        "page",
        "row",
        "item",
        "column",
        "printed",
        "corrected",
        "note",
        "note_en",
        "group",
    }
)
_CORRECTION_GROUP_FIELDS = frozenset(
    {"id", "plan_year", "title", "title_en", "reason", "reason_en"}
)
_ASSIGN_FIELDS = frozenset({"plan_year", "level", "key", "slug", "code", "reason", "note_en"})
_SUPPLEMENT_UNIT_FIELDS = frozenset(
    {
        "plan_year",
        "supplement",
        "supplement_level",
        "supplement_key",
        "supplement_slug",
        "plan_slug",
        "statement",
        "partial",
        "unamended_rows",
        "reason",
        "note",
        "note_en",
    }
)
_TAX_OVERVIEW_COLUMN_FIELDS = frozenset(
    {
        "plan_year",
        "supplement",
        "page",
        "fiscal_year",
        "printed_head",
        "corrected_kind",
        "reason",
        "note",
        "note_en",
    }
)
_TAX_OVERVIEW_CELL_FIELDS = frozenset(
    {
        "plan_year",
        "supplement",
        "page",
        "fiscal_year",
        "line_code",
        "printed_eur",
        "accounts_eur",
        "reason",
        "note",
        "note_en",
    }
)
_CORRECTION_SECTIONS = frozenset(
    {
        "correction_group",
        "hold_back",
        "zero_table",
        "refile",
        "amend",
        "assign",
        "supplement_unit",
        "tax_overview_column",
        "tax_overview_cell",
    }
)

__all__ = [
    "ALLOWED_CORRECTION_STATEMENTS",
    "ALLOWED_ZERO_TABLE_SOURCES",
    "AREA_LEVELS",
    "ARS_PATTERN",
    "DATASET_CADENCES",
    "PORTAL_LANGUAGE_PATTERN",
    "SPDX_LICENCE_PATTERN",
    "UNIT_SLUG_PATTERN",
    "Amend",
    "AreaConfig",
    "Assign",
    "BuildingUnit",
    "Correction",
    "CorrectionGroup",
    "CorrectionsError",
    "DatasetConfig",
    "DocumentNotInStateError",
    "FrameworkConfig",
    "HoldBack",
    "InstanceConfig",
    "InstanceConfigError",
    "MovedUnit",
    "PortalConfig",
    "Refile",
    "SourceConfig",
    "StateDocument",
    "SupplementUnit",
    "TaxOverviewCell",
    "TaxOverviewColumn",
    "UnitsConfig",
    "ZeroTable",
    "compile_moved_note_template",
    "load_corrections",
    "load_instance",
    "load_source",
    "parse_corrections",
    "parse_moved_note",
    "validate_corrections",
]


class CorrectionsError(InstanceConfigError):
    """Raised when ``corrections.toml`` is malformed or names an unknown entry."""


class DocumentNotInStateError(ValueError):
    """Raised when a document file cannot be uniquely matched in a source state."""


@dataclass(frozen=True)
class FrameworkConfig:
    """Validated optional ``[framework]`` section of ``instance.toml``."""

    key_levels: tuple[str, ...] = ()
    areas_en: tuple[tuple[str, str], ...] = ()
    level_names: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = ()
    department_heading: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = ()
    moved_note: str | None = None


def _printed_literal_pattern(text: str) -> str:
    """Return ``text`` as a pattern in which the space around punctuation may vary, as it does in print."""
    chunks: list[str] = []
    for token in re.findall(r"\s+|\w+|[^\w\s]", text):
        if token.isspace():
            chunks.append(r"\s+")
        elif token[0].isalnum() or token[0] == "_":
            chunks.append(token)
        else:
            chunks.append(rf"\s*{re.escape(token)}\s*")
    return "".join(chunks).replace(r"\s*\s+", r"\s*").replace(r"\s+\s*", r"\s*")


@cache
def compile_moved_note_template(template: str) -> re.Pattern[str]:
    """Compile a strict ``[framework] moved_note`` template into a matcher.

    The template is plain text carrying ``{year}`` and ``{key}`` exactly once
    each, never a free regular expression. Every literal segment is escaped
    literally (with whitespace runs matching ``\\s+``), and a leading word
    character enforces a word boundary so partial words never match.

    Raises:
        ValueError: If ``template`` is empty, has unbalanced braces, uses
            unknown or repeated placeholders, lacks literal context, or puts
            ``{year}`` and ``{key}`` directly adjacent without a separator.
    """
    cleaned = template.strip()
    if not cleaned:
        msg = "must be a non-empty template string containing {year} and {key}"
        raise ValueError(msg)

    parts: list[tuple[str, str]] = []
    pos = 0
    seen_placeholders: list[str] = []
    for match in _MOVED_NOTE_PLACEHOLDER_RE.finditer(cleaned):
        literal = cleaned[pos : match.start()]
        if "{" in literal or "}" in literal:
            msg = "contains unbalanced braces"
            raise ValueError(msg)
        if literal:
            parts.append(("lit", literal))
        name = match.group(1)
        if name not in _MOVED_NOTE_ALLOWED_PLACEHOLDERS:
            msg = (
                f"contains unknown placeholder '{{{name}}}' (only {{year}} and {{key}} are allowed)"
            )
            raise ValueError(msg)
        seen_placeholders.append(name)
        parts.append(("ph", name))
        pos = match.end()

    tail = cleaned[pos:]
    if "{" in tail or "}" in tail:
        msg = "contains unbalanced braces"
        raise ValueError(msg)
    if tail:
        parts.append(("lit", tail))

    if seen_placeholders.count("year") != 1 or seen_placeholders.count("key") != 1:
        msg = "must contain {year} and {key} exactly once each"
        raise ValueError(msg)

    for prev_part, next_part in pairwise(parts):
        if prev_part[0] == "ph" and next_part[0] == "ph":
            msg = "must place a literal separator between {year} and {key}"
            raise ValueError(msg)

    has_literal_word = any(
        kind == "lit" and any(not ch.isspace() for ch in text) for kind, text in parts
    )
    if not has_literal_word:
        msg = "must contain literal text beside {year} and {key}"
        raise ValueError(msg)

    regex_chunks: list[str] = []
    for idx, (kind, text) in enumerate(parts):
        if kind == "lit":
            literal = _printed_literal_pattern(text)
            regex_chunks.append(r"\b" + literal if idx == 0 and text[0].isalnum() else literal)
        elif text == "year":
            regex_chunks.append(r"(?P<year>\d{4})")
        else:
            regex_chunks.append(r"(?P<key>[A-Za-z0-9](?:[A-Za-z0-9./-]*[A-Za-z0-9])?)")
    if parts[-1][0] == "ph":
        regex_chunks.append(r"(?=$|[\s,;.)\]])")

    return re.compile("".join(regex_chunks), re.IGNORECASE)


def parse_moved_note(name: str, template: str) -> tuple[int, str] | None:
    """Parse a printed forwarding reference from ``name`` using ``template``.

    Returns ``(year, key)`` when ``name`` matches ``template`` and the parsed
    year is in ``1900..2999``, otherwise ``None``.
    """
    match = compile_moved_note_template(template).search(name)
    if match is None:
        return None
    year = int(match.group("year"))
    if year < 1900 or year > 2999:
        return None
    key = match.group("key").strip()
    return (year, key) if key else None


def resembles_moved_note(name: str, template: str) -> bool:
    """Return whether ``name`` starts a note of ``template`` that `parse_moved_note` cannot read.

    A plan that prints its note differently one year must not lose it silently.
    """
    head, _, _ = template.partition("{year}")
    word = head.strip()
    if not word or "{key}" in head or parse_moved_note(name, template) is not None:
        return False
    return (
        re.search(rf"\b{_printed_literal_pattern(word)}\s*\d{{4}}\b", name, re.IGNORECASE)
        is not None
    )


@dataclass(frozen=True)
class MovedUnit:
    """One ``[[units.moved]]`` forwarding entry from ``instance.toml``."""

    plan_year: int
    slug: str
    year: int
    key: str

    def describe(self) -> str:
        """Return a concise human-readable identifier for error output."""
        return f"plan_year={self.plan_year}, slug={self.slug!r}, moved_to={self.year}:{self.key!r}"


@dataclass(frozen=True)
class BuildingUnit:
    """One ``[[units.buildings]]`` relation entry from ``instance.toml``.

    Holds from ``from_plan_year`` onward until ``to_plan_year`` (inclusive) or
    until another entry for the same ``building_slug`` starts at a later
    ``from_plan_year``.
    """

    from_plan_year: int
    building_slug: str
    task_slug: str
    to_plan_year: int | None = None

    def describe(self) -> str:
        """Return a concise human-readable identifier for error output."""
        end = f", to_plan_year={self.to_plan_year}" if self.to_plan_year is not None else ""
        return (
            f"from_plan_year={self.from_plan_year}{end}, "
            f"building_slug={self.building_slug!r}, task_slug={self.task_slug!r}"
        )


@dataclass(frozen=True)
class UnitsConfig:
    """Validated optional ``[units]`` section of ``instance.toml``."""

    moved: tuple[MovedUnit, ...] = ()
    buildings: tuple[BuildingUnit, ...] = ()


@dataclass(frozen=True)
class PortalConfig:
    """Validated optional ``[portal]`` section of ``instance.toml``."""

    languages: tuple[str, ...] = ()
    site: str | None = None
    project_name: str | None = None
    source_code: str | None = None
    project: tuple[tuple[str, str], ...] = ()
    imprint: tuple[tuple[str, str], ...] = ()
    privacy: tuple[tuple[str, str], ...] = ()
    accessibility: tuple[tuple[str, str], ...] = ()
    feedback: tuple[tuple[str, str], ...] = ()


QUESTION_SLOTS: tuple[str, ...] = (
    "childcare",
    "schools",
    "administration",
    "council",
    "fire",
    "roads",
    "sport",
    "culture",
)


@dataclass(frozen=True)
class QuestionSlotConfig:
    """One validated entry of ``[questions]`` in ``instance.toml``."""

    slot: str
    topic_id: str | None = None
    codes: tuple[str, ...] = ()


@dataclass(frozen=True)
class InstanceConfig:
    """Validated configuration of one platform instance."""

    root: Path
    area: AreaConfig
    root_levels: tuple[str, ...]
    state: str
    profile: StateProfile
    framework: FrameworkConfig = FrameworkConfig()
    project_name: str | None = None
    datasets: tuple[DatasetConfig, ...] = ()
    portal: PortalConfig = PortalConfig()
    units: UnitsConfig = UnitsConfig()
    questions: tuple[QuestionSlotConfig, ...] = ()
    intake_exceptions: tuple[IntakeException, ...] = ()
    schedule_row_keys: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = ()

    def schedule_row_key_map(self) -> dict[str, dict[str, str]]:
        """Return ``{schedule: {normalised_printed_label: stable_row_key}}``."""
        return {
            sched: {lbl.strip().lower(): key for lbl, key in pairs}
            for sched, pairs in self.schedule_row_keys
        }


@dataclass(frozen=True)
class HoldBack:
    """One reviewed ``[[hold_back]]`` entry from ``corrections.toml``."""

    plan_year: int
    reason: str
    level: str | None = None
    key: str | None = None
    slug: str | None = None
    statement: str | None = None
    note_en: str | None = None

    def describe(self) -> str:
        """Return a concise human-readable identifier for error and status output."""
        parts = [f"plan_year={self.plan_year}"]
        if self.slug is not None:
            parts.append(f"slug={self.slug!r}")
        if self.level is not None:
            parts.append(f"level={self.level!r}")
        if self.key is not None or self.slug is None:
            parts.append(f"key={self.key!r}")
        if self.statement is not None:
            parts.append(f"statement={self.statement!r}")
        return ", ".join(parts)


@dataclass(frozen=True)
class ZeroTable:
    """One reviewed ``[[zero_table]]`` entry from ``corrections.toml``.

    Declares a table that prints another unit's figures (for example the overall
    plan) and whose own proven figures are zero in every cell. The release only
    accepts it after proving both halves itself.
    """

    plan_year: int
    statement: str
    pages: tuple[int, ...]
    printed_source: str
    evidence_pages: tuple[int, ...]
    reason: str
    note: str
    level: str | None = None
    key: str | None = None
    slug: str | None = None
    overview_pages: tuple[int, ...] = ()
    note_en: str | None = None
    group: str | None = None
    group_title: str | None = None
    group_title_en: str | None = None
    group_reason: str | None = None
    group_reason_en: str | None = None

    def describe(self) -> str:
        """Return a concise human-readable identifier for error and status output."""
        parts = [f"plan_year={self.plan_year}", f"statement={self.statement!r}"]
        if self.slug is not None:
            parts.append(f"slug={self.slug!r}")
        if self.level is not None:
            parts.append(f"level={self.level!r}")
        if self.key is not None or self.slug is None:
            parts.append(f"key={self.key!r}")
        parts.append(f"pages={list(self.pages)}")
        return ", ".join(parts)


@dataclass(frozen=True)
class CorrectionGroup:
    """One reviewed ``[[correction_group]]`` entry from ``corrections.toml``."""

    id: str
    plan_year: int
    title: str
    reason: str
    title_en: str | None = None
    reason_en: str | None = None

    def describe(self) -> str:
        """Return a concise human-readable identifier for error and status output."""
        return f"plan_year={self.plan_year}, id={self.id!r}"


@dataclass(frozen=True)
class Refile:
    """One reviewed ``[[refile]]`` entry from ``corrections.toml``."""

    plan_year: int
    page: int
    statement: str
    level: str
    key: str
    reason: str
    note: str
    slug: str | None = None
    note_en: str | None = None
    group: str | None = None
    group_title: str | None = None
    group_title_en: str | None = None
    group_reason: str | None = None
    group_reason_en: str | None = None

    def describe(self) -> str:
        """Return a concise human-readable identifier for error and status output."""
        parts = [
            f"plan_year={self.plan_year}",
            f"page={self.page}",
            f"statement={self.statement!r}",
            f"level={self.level!r}",
            f"key={self.key!r}",
        ]
        if self.slug is not None:
            parts.append(f"slug={self.slug!r}")
        return ", ".join(parts)


@dataclass(frozen=True)
class Amend:
    """One reviewed ``[[amend]]`` entry from ``corrections.toml``."""

    plan_year: int
    statement: str
    level: str
    page: int
    row: int
    column: int
    corrected: int
    note: str
    key: str | None = None
    slug: str | None = None
    item: str | None = None
    printed: int | None = None
    note_en: str | None = None
    group: str | None = None
    group_title: str | None = None
    group_title_en: str | None = None
    group_reason: str | None = None
    group_reason_en: str | None = None

    def describe(self) -> str:
        """Return a concise human-readable identifier for error and status output."""
        parts = [
            f"plan_year={self.plan_year}",
            f"statement={self.statement!r}",
            f"level={self.level!r}",
            f"key={self.key!r}",
        ]
        if self.slug is not None:
            parts.append(f"slug={self.slug!r}")
        parts.append(f"page={self.page}")
        parts.append(f"row={self.row}")
        if self.item is not None:
            parts.append(f"item={self.item!r}")
        parts.append(f"column={self.column}")
        return ", ".join(parts)


@dataclass(frozen=True)
class Assign:
    """One reviewed ``[[assign]]`` entry from ``corrections.toml``."""

    plan_year: int
    code: str
    reason: str
    level: str | None = None
    key: str | None = None
    slug: str | None = None
    note_en: str | None = None

    def describe(self) -> str:
        """Return a concise human-readable identifier for error and status output."""
        parts = [f"plan_year={self.plan_year}"]
        if self.slug is not None:
            parts.append(f"slug={self.slug!r}")
        if self.level is not None:
            parts.append(f"level={self.level!r}")
        if self.key is not None or self.slug is None:
            parts.append(f"key={self.key!r}")
        parts.append(f"code={self.code!r}")
        return ", ".join(parts)


@dataclass(frozen=True)
class SupplementUnit:
    """One reviewed ``[[supplement_unit]]`` pairing from ``corrections.toml``."""

    plan_year: int
    supplement: int
    plan_slug: str
    reason: str
    supplement_level: str | None = None
    supplement_key: str | None = None
    supplement_slug: str | None = None
    statement: str | None = None
    partial: bool = False
    unamended_rows: tuple[tuple[int, int], ...] = ()
    note: str | None = None
    note_en: str | None = None

    def describe(self) -> str:
        """Return a concise human-readable identifier for error and status output."""
        parts = [f"plan_year={self.plan_year}", f"supplement={self.supplement}"]
        if self.supplement_slug is not None:
            parts.append(f"supplement_slug={self.supplement_slug!r}")
        if self.supplement_level is not None:
            parts.append(f"supplement_level={self.supplement_level!r}")
        if self.supplement_key is not None:
            parts.append(f"supplement_key={self.supplement_key!r}")
        if self.statement is not None:
            parts.append(f"statement={self.statement!r}")
        parts.append(f"plan_slug={self.plan_slug!r}")
        if self.partial:
            parts.append("partial=True")
        return ", ".join(parts)


@dataclass(frozen=True)
class TaxOverviewColumn:
    """One reviewed ``[[tax_overview_column]]`` correction from ``corrections.toml``."""

    plan_year: int
    page: int
    fiscal_year: int
    printed_head: str | None
    corrected_kind: str
    reason: str
    note: str
    supplement: int | None = None
    note_en: str | None = None

    def describe(self) -> str:
        """Return a concise human-readable identifier for error and status output."""
        parts = [f"plan_year={self.plan_year}"]
        if self.supplement is not None:
            parts.append(f"supplement={self.supplement}")
        parts.extend(
            [
                f"page={self.page}",
                f"fiscal_year={self.fiscal_year}",
                f"corrected_kind={self.corrected_kind!r}",
            ]
        )
        return ", ".join(parts)


@dataclass(frozen=True)
class TaxOverviewCell:
    """One reviewed ``[[tax_overview_cell]]`` discrepancy entry from ``corrections.toml``."""

    plan_year: int
    page: int
    fiscal_year: int
    line_code: str
    printed_eur: int
    accounts_eur: int
    reason: str
    note: str
    supplement: int | None = None
    note_en: str | None = None

    def describe(self) -> str:
        """Return a concise human-readable identifier for error and status output."""
        parts = [f"plan_year={self.plan_year}"]
        if self.supplement is not None:
            parts.append(f"supplement={self.supplement}")
        parts.extend(
            [
                f"page={self.page}",
                f"fiscal_year={self.fiscal_year}",
                f"line_code={self.line_code!r}",
            ]
        )
        return ", ".join(parts)


type Correction = (
    CorrectionGroup
    | HoldBack
    | ZeroTable
    | Refile
    | Amend
    | Assign
    | SupplementUnit
    | TaxOverviewColumn
    | TaxOverviewCell
)


@dataclass(frozen=True)
class StateDocument:
    """One document entry from a source's ``<id>.state.json``."""

    url: str
    title: str
    kind: str
    year: int | None
    bytes: int | None
    source_date: date | None = None
    skip_reason: str | None = None
    archive_path: str | None = None
    supplement: int | None = None

    @property
    def filename(self) -> str:
        """Return the final decoded path segment of the document's URL."""
        return unquote(urlsplit(self.url).path).rsplit("/", 1)[-1]


@dataclass(frozen=True)
class SourceConfig:
    """Validated source declaration and its recorded discovery state."""

    id: str
    title: str
    publisher: str
    address: str
    licence: str | None
    terms: str | None
    documents: tuple[StateDocument, ...]
    toml_path: Path
    state_path: Path
    reader: str = "budget_pdf"

    def find_document(
        self, filename: str, *, file_bytes: int | None = None, path: Path | None = None
    ) -> StateDocument:
        """Find the state entry of an archived file, or the one whose URL ends in ``filename``.

        Args:
            filename: Base filename of the document (for example ``Haushaltsplan_2026.pdf``).
            file_bytes: Optional file size used to disambiguate if two URLs share
                the same filename with different byte sizes.
            path: Optional path of the archived file. An entry whose
                ``archive_path`` it ends in wins over the filename: answers of a
                data interface share their names and have no URL of their own.

        Returns:
            The matching :class:`StateDocument`.

        Raises:
            DocumentNotInStateError: If no state entry matches ``filename`` or
                multiple entries match ambiguously.
        """
        if path is not None:
            parts = path.resolve().parts
            archived = [
                doc
                for doc in self.documents
                if doc.archive_path is not None
                and parts[-len(PurePosixPath(doc.archive_path).parts) :]
                == PurePosixPath(doc.archive_path).parts
            ]
            if len(archived) == 1:
                return archived[0]
        matches = [doc for doc in self.documents if doc.filename == filename]
        if not matches:
            msg = (
                f"Document {filename!r} is not known in source state {self.state_path} "
                f"(source {self.id!r})"
            )
            raise DocumentNotInStateError(msg)
        if len(matches) > 1 and file_bytes is not None:
            by_size = [doc for doc in matches if doc.bytes == file_bytes]
            if len(by_size) == 1:
                return by_size[0]
            if by_size:
                matches = by_size
        if len(matches) > 1:
            active = [doc for doc in matches if doc.skip_reason is None]
            if len(active) == 1:
                return active[0]
        if len(matches) > 1:
            urls = ", ".join(doc.url for doc in matches)
            msg = (
                f"Document {filename!r} matches multiple entries in source state "
                f"{self.state_path}: {urls}"
            )
            raise DocumentNotInStateError(msg)
        return matches[0]


def _require_str(mapping: Mapping[str, Any], key: str, path: Path, field: str) -> str:
    if key not in mapping:
        raise _field_error(path, field, "is missing")
    value = mapping[key]
    if not isinstance(value, str):
        raise _field_error(path, field, "must be a string")
    return value


def _require_optional_int(
    mapping: Mapping[str, Any],
    key: str,
    path: Path,
    field: str,
    *,
    non_negative: bool = False,
) -> int | None:
    if key not in mapping:
        raise _field_error(path, field, "is missing")
    value = mapping[key]
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise _field_error(path, field, "must be an integer or null")
    if non_negative and value < 0:
        raise _field_error(path, field, "must be a non-negative integer")
    return value


def _optional_source_date(mapping: Mapping[str, Any], path: Path, prefix: str) -> date | None:
    raw_date = mapping.get("source_date")
    if raw_date is not None:
        if not isinstance(raw_date, str) or not raw_date.strip():
            raise _field_error(path, f"{prefix}.source_date", "must be an ISO date string or null")
        try:
            return date.fromisoformat(raw_date.strip())
        except ValueError as exc:
            raise _field_error(
                path, f"{prefix}.source_date", f"is not a valid ISO date: {raw_date!r}"
            ) from exc

    raw_lm = mapping.get("last_modified")
    if raw_lm is None or not isinstance(raw_lm, str):
        return None
    cleaned = raw_lm.strip()
    if not cleaned:
        return None
    try:
        parsed_http = parsedate_to_datetime(cleaned)
    except TypeError, ValueError, IndexError:
        parsed_http = None
    if parsed_http is not None:
        dt = (
            parsed_http.astimezone(UTC)
            if parsed_http.tzinfo is not None
            else parsed_http.replace(tzinfo=UTC)
        )
        return dt.date()
    try:
        if len(cleaned) == 10:
            return date.fromisoformat(cleaned)
        parsed_iso = datetime.fromisoformat(cleaned)
    except ValueError:
        # Unrecognised third-party HTTP Last-Modified header: ignore gracefully.
        return None
    dt_iso = (
        parsed_iso.astimezone(UTC)
        if parsed_iso.tzinfo is not None
        else parsed_iso.replace(tzinfo=UTC)
    )
    return dt_iso.date()


def _validate_portal_url(value: str, path: Path, field: str) -> None:
    parsed = urlsplit(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise _field_error(path, field, f"must be an http(s) URL, got {value!r}")


def _optional_str_list(
    mapping: Mapping[str, Any], key: str, path: Path, field: str
) -> tuple[str, ...] | None:
    if key not in mapping:
        return None
    value = mapping[key]
    if not isinstance(value, list):
        raise _field_error(path, field, "must be a list of non-empty strings")
    items: list[str] = []
    for index, entry in enumerate(value):
        if not isinstance(entry, str) or not entry.strip():
            raise _field_error(path, f"{field}[{index}]", "must be a non-empty string")
        items.append(entry.strip())
    return tuple(items)


def parse_questions_table(raw: Mapping[str, Any], path: Path) -> tuple[QuestionSlotConfig, ...]:
    """Parse and validate the optional ``[questions]`` table of ``instance.toml``."""
    if "questions" not in raw:
        return ()
    q_raw = raw["questions"]
    if not isinstance(q_raw, Mapping):
        raise _field_error(path, "questions", "must be a table")
    allowed_set = set(QUESTION_SLOTS)
    out: list[QuestionSlotConfig] = []
    for slot_key, entry in q_raw.items():
        if not isinstance(slot_key, str) or slot_key not in allowed_set:
            raise _field_error(
                path,
                f"questions.{slot_key}",
                f"is unknown (allowed: {', '.join(QUESTION_SLOTS)})",
            )
        if not isinstance(entry, Mapping):
            raise _field_error(path, f"questions.{slot_key}", "must be a table")
        has_topic = "topic" in entry
        has_codes = "codes" in entry
        if has_topic == has_codes:
            raise _field_error(
                path,
                f"questions.{slot_key}",
                "must set exactly one of 'topic' or 'codes'",
            )
        unknown_k = sorted(set(entry) - {"topic", "codes"})
        if unknown_k:
            raise _field_error(
                path,
                f"questions.{slot_key}.{unknown_k[0]}",
                "is unknown (allowed: topic, codes)",
            )
        if has_topic:
            topic_id = _require_non_empty_str(entry, "topic", path, f"questions.{slot_key}.topic")
            out.append(QuestionSlotConfig(slot=slot_key, topic_id=topic_id))
        else:
            codes_raw = entry["codes"]
            if not isinstance(codes_raw, list) or not codes_raw:
                raise _field_error(
                    path, f"questions.{slot_key}.codes", "must be a non-empty array of strings"
                )
            codes: list[str] = []
            for idx, c in enumerate(codes_raw):
                if not isinstance(c, str) or not c.strip():
                    raise _field_error(
                        path, f"questions.{slot_key}.codes[{idx}]", "must be a non-empty string"
                    )
                codes.append(c.strip())
            out.append(QuestionSlotConfig(slot=slot_key, codes=tuple(codes)))
    order = {slot: idx for idx, slot in enumerate(QUESTION_SLOTS)}
    out.sort(key=lambda q: order[q.slot])
    return tuple(out)


def load_instance(instance_dir: Path) -> InstanceConfig:
    """Read and validate ``<instance_dir>/instance.toml``.

    Reads the required ``[area]`` table, required ``root_levels`` (declared
    either at top level or under ``[framework]``, never both), optional
    ``[framework]`` settings (``key_levels``), and optional ``[project]``
    metadata (``name``).

    Args:
        instance_dir: Path to the instance directory (for example ``instances/<name>``).

    Returns:
        The validated :class:`InstanceConfig`.

    Raises:
        InstanceConfigError: If ``instance.toml`` is missing or any required or
            provided optional field is invalid.
    """
    path = instance_dir / "instance.toml"
    raw = _read_toml(path)
    state_raw = _require_non_empty_str(raw, "state", path, "state")
    try:
        profile = get_state_profile(state_raw)
    except UnknownStateError as exc:
        raise InstanceConfigError(f"{path}: {exc}") from exc
    area = parse_area(raw, path)

    key_levels: tuple[str, ...] = ()
    areas_en: tuple[tuple[str, str], ...] = ()
    level_names: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = ()
    department_heading: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = ()
    moved_note: str | None = None
    framework_root_levels: tuple[str, ...] | None = None
    if "framework" in raw:
        framework_raw = raw["framework"]
        if not isinstance(framework_raw, Mapping):
            raise _field_error(path, "framework", "must be a table")
        parsed_key_levels = _optional_str_list(
            framework_raw, "key_levels", path, "framework.key_levels"
        )
        if parsed_key_levels is not None:
            key_levels = parsed_key_levels
        if "moved_note" in framework_raw:
            raw_moved_note = framework_raw["moved_note"]
            if not isinstance(raw_moved_note, str):
                raise _field_error(path, "framework.moved_note", "must be a string template")
            try:
                compile_moved_note_template(raw_moved_note)
            except ValueError as exc:
                raise _field_error(path, "framework.moved_note", str(exc)) from exc
            moved_note = raw_moved_note.strip()
        framework_root_levels = _optional_str_list(
            framework_raw, "root_levels", path, "framework.root_levels"
        )
        if "areas_en" in framework_raw:
            areas_en_raw = framework_raw["areas_en"]
            if not isinstance(areas_en_raw, Mapping):
                raise _field_error(path, "framework.areas_en", "must be a table")
            parsed_areas_en: list[tuple[str, str]] = []
            for area_code_raw, label_raw in areas_en_raw.items():
                area_code = str(area_code_raw).strip()
                if not re.fullmatch(r"[1-9][0-9]*", area_code):
                    raise _field_error(
                        path,
                        f"framework.areas_en.{area_code_raw}",
                        "must be a positive area code",
                    )
                if not isinstance(label_raw, str) or not label_raw.strip():
                    raise _field_error(
                        path,
                        f"framework.areas_en.{area_code}",
                        "must be a non-empty string",
                    )
                parsed_areas_en.append((area_code, label_raw.strip()))
            areas_en = tuple(sorted(parsed_areas_en, key=lambda pair: int(pair[0])))
        if "level_names" in framework_raw:
            level_names_raw = framework_raw["level_names"]
            if not isinstance(level_names_raw, Mapping) or not level_names_raw:
                raise _field_error(path, "framework.level_names", "must be a non-empty table")
            parsed_level_names: list[tuple[str, tuple[tuple[str, str], ...]]] = []
            for lang_key, mapping_raw in sorted(level_names_raw.items()):
                if not isinstance(lang_key, str) or not PORTAL_LANGUAGE_PATTERN.fullmatch(lang_key):
                    raise _field_error(
                        path,
                        f"framework.level_names.{lang_key}",
                        "key must be a lowercase language code (e.g. 'de', 'en')",
                    )
                if not isinstance(mapping_raw, Mapping) or not mapping_raw:
                    raise _field_error(
                        path,
                        f"framework.level_names.{lang_key}",
                        "must be a non-empty table",
                    )
                lang_entries: list[tuple[str, str]] = []
                for printed_level, plain_raw in sorted(mapping_raw.items()):
                    if not isinstance(printed_level, str) or not printed_level.strip():
                        raise _field_error(
                            path,
                            f"framework.level_names.{lang_key}",
                            "level key must be a non-empty string",
                        )
                    if not isinstance(plain_raw, str) or not plain_raw.strip():
                        raise _field_error(
                            path,
                            f"framework.level_names.{lang_key}.{printed_level}",
                            "must be a non-empty string",
                        )
                    lang_entries.append((printed_level.strip(), plain_raw.strip()))
                parsed_level_names.append((lang_key, tuple(lang_entries)))
            level_names = tuple(parsed_level_names)
        if "department_heading" in framework_raw:
            dept_heading_raw = framework_raw["department_heading"]
            if not isinstance(dept_heading_raw, Mapping) or not dept_heading_raw:
                raise _field_error(
                    path, "framework.department_heading", "must be a non-empty table"
                )
            parsed_dept_headings: list[tuple[str, tuple[tuple[str, str], ...]]] = []
            for lang_key, modes_raw in sorted(dept_heading_raw.items()):
                if not isinstance(lang_key, str) or not PORTAL_LANGUAGE_PATTERN.fullmatch(lang_key):
                    raise _field_error(
                        path,
                        f"framework.department_heading.{lang_key}",
                        "key must be a lowercase language code (e.g. 'de', 'en')",
                    )
                if not isinstance(modes_raw, Mapping):
                    raise _field_error(
                        path,
                        f"framework.department_heading.{lang_key}",
                        "must be a table with 'actual' and 'planned'",
                    )
                unknown_modes = sorted(set(modes_raw) - _DEPARTMENT_HEADING_FIELDS)
                if unknown_modes:
                    raise _field_error(
                        path,
                        f"framework.department_heading.{lang_key}.{unknown_modes[0]}",
                        "is unknown (allowed: actual, planned)",
                    )
                mode_entries: list[tuple[str, str]] = []
                for mode_key in ("actual", "planned"):
                    val = modes_raw.get(mode_key)
                    if not isinstance(val, str) or not val.strip():
                        raise _field_error(
                            path,
                            f"framework.department_heading.{lang_key}.{mode_key}",
                            "must be a non-empty string",
                        )
                    cleaned_heading = val.strip()
                    if "{year}" not in cleaned_heading:
                        raise _field_error(
                            path,
                            f"framework.department_heading.{lang_key}.{mode_key}",
                            "must contain the {year} placeholder",
                        )
                    mode_entries.append((mode_key, cleaned_heading))
                parsed_dept_headings.append((lang_key, tuple(mode_entries)))
            department_heading = tuple(parsed_dept_headings)

    top_root_levels = _optional_str_list(raw, "root_levels", path, "root_levels")
    if top_root_levels is not None and framework_root_levels is not None:
        raise _field_error(
            path,
            "root_levels",
            "cannot be set both at top level and under [framework]",
        )
    if top_root_levels is not None:
        root_levels = top_root_levels
    elif framework_root_levels is not None:
        root_levels = framework_root_levels
    else:
        raise _field_error(
            path,
            "root_levels",
            "is missing (declare root_levels at top level or under [framework])",
        )
    if not root_levels:
        raise _field_error(path, "root_levels", "must be a non-empty list of strings")

    project_name = parse_project_name(raw, path)

    portal_languages: tuple[str, ...] = ()
    portal_site: str | None = None
    portal_project_name: str | None = None
    portal_source_code: str | None = None
    portal_localized: dict[str, tuple[tuple[str, str], ...]] = dict.fromkeys(
        _PORTAL_LOCALIZED_URL_FIELDS, ()
    )
    if "portal" in raw:
        portal_raw = raw["portal"]
        if not isinstance(portal_raw, Mapping):
            raise _field_error(path, "portal", "must be a table")
        unknown_portal = sorted(set(portal_raw) - _PORTAL_FIELDS)
        if unknown_portal:
            allowed_portal = ", ".join(sorted(_PORTAL_FIELDS))
            raise _field_error(
                path,
                f"portal.{unknown_portal[0]}",
                f"is unknown (allowed: {allowed_portal})",
            )
        parsed_languages = _optional_str_list(portal_raw, "languages", path, "portal.languages")
        if parsed_languages is not None:
            if not parsed_languages:
                raise _field_error(path, "portal.languages", "must not be empty")
            seen_languages: set[str] = set()
            for index, lang in enumerate(parsed_languages):
                if not PORTAL_LANGUAGE_PATTERN.fullmatch(lang):
                    raise _field_error(
                        path,
                        f"portal.languages[{index}]",
                        f"must be a lowercase language code (e.g. 'de', 'en'), got {lang!r}",
                    )
                if lang in seen_languages:
                    raise _field_error(
                        path,
                        f"portal.languages[{index}]",
                        f"duplicates language {lang!r}",
                    )
                seen_languages.add(lang)
            portal_languages = parsed_languages

        portal_site = _optional_non_empty_str(portal_raw, "site", path, "portal.site")
        if portal_site is not None:
            _validate_portal_url(portal_site, path, "portal.site")
        portal_project_name = _optional_non_empty_str(
            portal_raw, "project_name", path, "portal.project_name"
        )
        portal_source_code = _optional_non_empty_str(
            portal_raw, "source_code", path, "portal.source_code"
        )
        if portal_source_code is not None:
            _validate_portal_url(portal_source_code, path, "portal.source_code")
        for key in sorted(_PORTAL_LOCALIZED_URL_FIELDS):
            if key not in portal_raw:
                continue
            table_raw = portal_raw[key]
            if not isinstance(table_raw, Mapping) or not table_raw:
                raise _field_error(path, f"portal.{key}", "must be a non-empty table")
            pairs: list[tuple[str, str]] = []
            for lang_key, url_raw in table_raw.items():
                if not isinstance(lang_key, str) or not PORTAL_LANGUAGE_PATTERN.fullmatch(lang_key):
                    raise _field_error(
                        path,
                        f"portal.{key}.{lang_key}",
                        "key must be a lowercase language code (e.g. 'de', 'en')",
                    )
                if not isinstance(url_raw, str) or not url_raw.strip():
                    raise _field_error(
                        path, f"portal.{key}.{lang_key}", "must be a non-empty URL string"
                    )
                cleaned = url_raw.strip()
                _validate_portal_url(cleaned, path, f"portal.{key}.{lang_key}")
                pairs.append((lang_key, cleaned))
            portal_localized[key] = tuple(sorted(pairs))

    if portal_languages:
        level_name_langs = {lang for lang, _entries in level_names}
        dept_heading_langs = {lang for lang, _entries in department_heading}
        for lang in portal_languages:
            base_lang = lang.split("-", 1)[0]
            if lang not in level_name_langs and base_lang not in level_name_langs:
                raise _field_error(
                    path,
                    f"framework.level_names.{base_lang}",
                    f"is required because portal.languages lists {lang!r}",
                )
            if lang not in dept_heading_langs and base_lang not in dept_heading_langs:
                raise _field_error(
                    path,
                    f"framework.department_heading.{base_lang}",
                    f"is required because portal.languages lists {lang!r}",
                )

    moved_units: list[MovedUnit] = []
    building_units: list[BuildingUnit] = []
    if "units" in raw:
        units_raw = raw["units"]
        if not isinstance(units_raw, Mapping):
            raise _field_error(path, "units", "must be a table")
        unknown_units = sorted(set(units_raw) - _UNITS_FIELDS)
        if unknown_units:
            allowed_units = ", ".join(sorted(_UNITS_FIELDS))
            raise _field_error(
                path,
                f"units.{unknown_units[0]}",
                f"is unknown (allowed: {allowed_units})",
            )
        if "moved" in units_raw:
            moved_raw = units_raw["moved"]
            if not isinstance(moved_raw, list):
                raise _field_error(path, "units.moved", "must be an array of tables")
            seen_moved: set[tuple[int, str]] = set()
            for idx, item in enumerate(moved_raw):
                prefix = f"units.moved[{idx}]"
                if not isinstance(item, Mapping):
                    raise _field_error(path, prefix, "must be a table")
                unknown_m = sorted(set(item) - _UNIT_MOVE_FIELDS)
                if unknown_m:
                    allowed_m = ", ".join(sorted(_UNIT_MOVE_FIELDS))
                    raise _field_error(
                        path, f"{prefix}.{unknown_m[0]}", f"is unknown (allowed: {allowed_m})"
                    )
                plan_year = item.get("plan_year")
                if isinstance(plan_year, bool) or not isinstance(plan_year, int) or plan_year <= 0:
                    raise _field_error(path, f"{prefix}.plan_year", "must be a positive integer")
                slug = _require_non_empty_str(item, "slug", path, f"{prefix}.slug")
                if not UNIT_SLUG_PATTERN.fullmatch(slug):
                    raise _field_error(
                        path, f"{prefix}.slug", f"must be a valid unit slug, got {slug!r}"
                    )
                year = item.get("year")
                if isinstance(year, bool) or not isinstance(year, int) or year < 1900:
                    raise _field_error(
                        path, f"{prefix}.year", "must be an integer fiscal year >= 1900"
                    )
                key = _require_non_empty_str(item, "key", path, f"{prefix}.key")
                pair = (plan_year, slug)
                if pair in seen_moved:
                    raise _field_error(
                        path,
                        prefix,
                        f"duplicates moved entry for plan_year={plan_year}, slug={slug!r}",
                    )
                seen_moved.add(pair)
                moved_units.append(MovedUnit(plan_year=plan_year, slug=slug, year=year, key=key))
        if "buildings" in units_raw:
            buildings_raw = units_raw["buildings"]
            if not isinstance(buildings_raw, list):
                raise _field_error(path, "units.buildings", "must be an array of tables")
            seen_buildings: set[tuple[int, str]] = set()
            for idx, item in enumerate(buildings_raw):
                prefix = f"units.buildings[{idx}]"
                if not isinstance(item, Mapping):
                    raise _field_error(path, prefix, "must be a table")
                unknown_b = sorted(set(item) - _UNIT_BUILDING_FIELDS)
                if unknown_b:
                    allowed_b = ", ".join(sorted(_UNIT_BUILDING_FIELDS))
                    raise _field_error(
                        path, f"{prefix}.{unknown_b[0]}", f"is unknown (allowed: {allowed_b})"
                    )
                from_plan_year = item.get("from_plan_year")
                if (
                    isinstance(from_plan_year, bool)
                    or not isinstance(from_plan_year, int)
                    or from_plan_year < 1900
                ):
                    raise _field_error(
                        path, f"{prefix}.from_plan_year", "must be an integer year >= 1900"
                    )
                to_plan_year_raw = item.get("to_plan_year")
                to_plan_year: int | None = None
                if to_plan_year_raw is not None:
                    if (
                        isinstance(to_plan_year_raw, bool)
                        or not isinstance(to_plan_year_raw, int)
                        or to_plan_year_raw < from_plan_year
                    ):
                        raise _field_error(
                            path,
                            f"{prefix}.to_plan_year",
                            f"must be an integer year >= from_plan_year ({from_plan_year})",
                        )
                    to_plan_year = to_plan_year_raw
                building_slug = _require_non_empty_str(
                    item, "building_slug", path, f"{prefix}.building_slug"
                )
                if not UNIT_SLUG_PATTERN.fullmatch(building_slug):
                    raise _field_error(
                        path,
                        f"{prefix}.building_slug",
                        f"must be a valid unit slug, got {building_slug!r}",
                    )
                task_slug = _require_non_empty_str(item, "task_slug", path, f"{prefix}.task_slug")
                if not UNIT_SLUG_PATTERN.fullmatch(task_slug):
                    raise _field_error(
                        path,
                        f"{prefix}.task_slug",
                        f"must be a valid unit slug, got {task_slug!r}",
                    )
                if building_slug == task_slug:
                    raise _field_error(
                        path,
                        prefix,
                        f"building_slug and task_slug must differ (both are {building_slug!r})",
                    )
                pair = (from_plan_year, building_slug)
                if pair in seen_buildings:
                    raise _field_error(
                        path,
                        prefix,
                        f"duplicates building entry for from_plan_year={from_plan_year}, "
                        f"building_slug={building_slug!r}",
                    )
                seen_buildings.add(pair)
                building_units.append(
                    BuildingUnit(
                        from_plan_year=from_plan_year,
                        to_plan_year=to_plan_year,
                        building_slug=building_slug,
                        task_slug=task_slug,
                    )
                )

            by_bldg: dict[str, list[BuildingUnit]] = {}
            for entry in building_units:
                by_bldg.setdefault(entry.building_slug, []).append(entry)
            for bldg_slug, entries in by_bldg.items():
                ordered = sorted(entries, key=lambda item: item.from_plan_year)
                for prev_entry, next_entry in pairwise(ordered):
                    if (
                        prev_entry.to_plan_year is not None
                        and prev_entry.to_plan_year >= next_entry.from_plan_year
                    ):
                        raise _field_error(
                            path,
                            "units.buildings",
                            f"overlapping ranges for {bldg_slug!r}: "
                            f"{prev_entry.from_plan_year}..{prev_entry.to_plan_year} "
                            f"overlaps from_plan_year={next_entry.from_plan_year}",
                        )

    datasets = parse_datasets(raw, path, error_type=InstanceConfigError)
    questions = parse_questions_table(raw, path)
    intake_exceptions = parse_intake_exceptions(raw, path)
    schedule_row_keys: list[tuple[str, tuple[tuple[str, str], ...]]] = []
    if "schedule_row_keys" in raw:
        srk_raw = raw["schedule_row_keys"]
        if not isinstance(srk_raw, Mapping):
            raise _field_error(path, "schedule_row_keys", "must be a table")
        for skey_raw, mapping_raw in sorted(srk_raw.items()):
            skey = str(skey_raw).strip()
            if profile.schedule_forms and skey not in profile.schedule_forms:
                raise _field_error(
                    path,
                    f"schedule_row_keys.{skey}",
                    f"unknown schedule for state {profile.code!r}",
                )
            if not isinstance(mapping_raw, Mapping):
                raise _field_error(path, f"schedule_row_keys.{skey}", "must be a table")
            pairs: list[tuple[str, str]] = []
            for printed_raw, target_raw in mapping_raw.items():
                printed = " ".join(str(printed_raw).split())
                if not printed:
                    raise _field_error(
                        path, f"schedule_row_keys.{skey}", "printed label must not be empty"
                    )
                if not isinstance(target_raw, str) or not re.fullmatch(
                    r"[a-z0-9_]+", target_raw.strip()
                ):
                    raise _field_error(
                        path,
                        f"schedule_row_keys.{skey}.{printed}",
                        "target row_key must be a lowercase slug ([a-z0-9_]+)",
                    )
                pairs.append((printed, target_raw.strip()))
            schedule_row_keys.append((skey, tuple(pairs)))

    return InstanceConfig(
        root=instance_dir,
        area=area,
        state=profile.code,
        profile=profile,
        framework=FrameworkConfig(
            key_levels=key_levels,
            areas_en=areas_en,
            level_names=level_names,
            department_heading=department_heading,
            moved_note=moved_note,
        ),
        root_levels=root_levels,
        project_name=project_name,
        datasets=datasets,
        portal=PortalConfig(
            languages=portal_languages,
            site=portal_site,
            project_name=portal_project_name,
            source_code=portal_source_code,
            project=portal_localized["project"],
            imprint=portal_localized["imprint"],
            privacy=portal_localized["privacy"],
            accessibility=portal_localized["accessibility"],
            feedback=portal_localized["feedback"],
        ),
        units=UnitsConfig(moved=tuple(moved_units), buildings=tuple(building_units)),
        questions=questions,
        intake_exceptions=intake_exceptions,
        schedule_row_keys=tuple(schedule_row_keys),
    )


def _corrections_error(path: Path, field: str, reason: str) -> CorrectionsError:
    return CorrectionsError(f"{path}: field {field!r} {reason}")


def _optional_correction_note_en(entry: Mapping[str, Any], path: Path, prefix: str) -> str | None:
    if "note_en" not in entry:
        return None
    note_en_raw = entry["note_en"]
    if not isinstance(note_en_raw, str) or not note_en_raw.strip():
        raise _corrections_error(path, f"{prefix}.note_en", "must be a non-empty string")
    return note_en_raw.strip()


def _require_note_en_if_needed(
    entry: Correction,
    *,
    path: Path,
    prefix: str,
    require_note_en: bool,
) -> None:
    if isinstance(entry, CorrectionGroup):
        if require_note_en and (entry.title_en is None or not entry.title_en.strip()):
            raise _corrections_error(
                path,
                f"{prefix}.title_en",
                "is required because the instance declares English ('en') as a portal language "
                f"({entry.describe()})",
            )
        if require_note_en and (entry.reason_en is None or not entry.reason_en.strip()):
            raise _corrections_error(
                path,
                f"{prefix}.reason_en",
                "is required because the instance declares English ('en') as a portal language "
                f"({entry.describe()})",
            )
        return
    if require_note_en and (entry.note_en is None or not entry.note_en.strip()):
        raise _corrections_error(
            path,
            f"{prefix}.note_en",
            "is required because the instance declares English ('en') as a portal language "
            f"({entry.describe()})",
        )


def _declares_english(portal_languages: Collection[str]) -> bool:
    """Return True when ``portal_languages`` declares English (``"en"`` or ``"en-*"``)."""
    return any(lang == "en" or lang.startswith("en-") for lang in portal_languages)


def validate_corrections(
    corrections: Sequence[Correction],
    instance: InstanceConfig,
    *,
    path: Path | None = None,
) -> None:
    """Validate correction entries against an instance's declared portal languages.

    When ``instance.portal.languages`` includes English (``"en"`` or ``"en-*"``),
    every ``hold_back``, ``refile``, ``amend`` and ``assign`` entry must carry a
    non-empty ``note_en``.

    Args:
        corrections: Correction entries to validate.
        instance: Validated instance configuration.
        path: Optional path to ``corrections.toml`` used in error messages.

    Raises:
        CorrectionsError: If any entry lacks ``note_en`` when English is declared.
    """
    if not _declares_english(instance.portal.languages):
        return
    source_path = instance.root / "corrections.toml" if path is None else path
    counts: dict[str, int] = {}
    for entry in corrections:
        if isinstance(entry, CorrectionGroup):
            section = "correction_group"
        elif isinstance(entry, HoldBack):
            section = "hold_back"
        elif isinstance(entry, ZeroTable):
            section = "zero_table"
        elif isinstance(entry, Refile):
            section = "refile"
        elif isinstance(entry, Amend):
            section = "amend"
        elif isinstance(entry, Assign):
            section = "assign"
        elif isinstance(entry, SupplementUnit):
            section = "supplement_unit"
        elif isinstance(entry, TaxOverviewColumn):
            section = "tax_overview_column"
        else:
            section = "tax_overview_cell"
        index = counts.get(section, 0)
        counts[section] = index + 1
        _require_note_en_if_needed(
            entry,
            path=source_path,
            prefix=f"{section}[{index}]",
            require_note_en=True,
        )


def parse_corrections(
    raw: Mapping[str, Any],
    path: Path,
    *,
    portal_languages: Collection[str] = (),
    profile: StateProfile,
) -> tuple[Correction, ...]:
    """Validate a parsed ``corrections.toml`` mapping into correction entries.

    Supports ``[[hold_back]]`` (:class:`HoldBack`), ``[[refile]]``
    (:class:`Refile`), ``[[amend]]`` (:class:`Amend`) and ``[[assign]]``
    (:class:`Assign`) entries. Every entry kind accepts an optional ``note_en``;
    when ``"en"`` is in ``portal_languages``, every entry must provide it.

    Args:
        raw: Top-level TOML mapping parsed from ``corrections.toml``.
        path: File path used in error messages.
        portal_languages: Portal languages declared by the instance (e.g. ``("de", "en")``).

    Returns:
        Validated tuple of :class:`HoldBack`, :class:`Refile`, :class:`Amend`
        and :class:`Assign` entries.

    Raises:
        CorrectionsError: If any top-level key, entry or field is invalid or unknown.
    """
    require_note_en = _declares_english(portal_languages)
    unknown_top = sorted(set(raw) - _CORRECTION_SECTIONS)
    if unknown_top:
        allowed_top = ", ".join(f"{name!r}" for name in sorted(_CORRECTION_SECTIONS))
        raise _corrections_error(
            path,
            unknown_top[0],
            f"is unknown (only {allowed_top} are allowed; found {', '.join(unknown_top)})",
        )

    entries: list[Correction] = []
    groups_by_id: dict[str, CorrectionGroup] = {}
    referenced_groups: set[str] = set()
    if "correction_group" in raw:
        groups_raw = raw["correction_group"]
        if not isinstance(groups_raw, list):
            raise _corrections_error(
                path, "correction_group", "must be a list of tables ([[correction_group]])"
            )
        for index, entry in enumerate(groups_raw):
            prefix = f"correction_group[{index}]"
            if not isinstance(entry, Mapping):
                raise _corrections_error(path, prefix, "must be a table")
            unknown_fields = sorted(set(entry) - _CORRECTION_GROUP_FIELDS)
            if unknown_fields:
                raise _corrections_error(
                    path,
                    f"{prefix}.{unknown_fields[0]}",
                    f"is unknown (allowed: {', '.join(sorted(_CORRECTION_GROUP_FIELDS))})",
                )
            if "id" not in entry:
                raise _corrections_error(path, f"{prefix}.id", "is missing")
            gid_raw = entry["id"]
            if not isinstance(gid_raw, str) or not UNIT_SLUG_PATTERN.fullmatch(gid_raw.strip()):
                raise _corrections_error(
                    path,
                    f"{prefix}.id",
                    "must be a lowercase slug (letters, digits, hyphens)",
                )
            gid = gid_raw.strip()
            if gid in groups_by_id:
                raise _corrections_error(path, f"{prefix}.id", f"duplicate group id {gid!r}")
            if "plan_year" not in entry:
                raise _corrections_error(path, f"{prefix}.plan_year", "is missing")
            g_plan_year = entry["plan_year"]
            if (
                isinstance(g_plan_year, bool)
                or not isinstance(g_plan_year, int)
                or g_plan_year <= 0
            ):
                raise _corrections_error(
                    path,
                    f"{prefix}.plan_year",
                    f"must be a positive integer, got {g_plan_year!r}",
                )
            if "title" not in entry:
                raise _corrections_error(path, f"{prefix}.title", "is missing")
            title_raw = entry["title"]
            if not isinstance(title_raw, str) or not title_raw.strip():
                raise _corrections_error(path, f"{prefix}.title", "must be a non-empty string")
            if "reason" not in entry:
                raise _corrections_error(path, f"{prefix}.reason", "is missing")
            g_reason_raw = entry["reason"]
            if not isinstance(g_reason_raw, str) or not g_reason_raw.strip():
                raise _corrections_error(path, f"{prefix}.reason", "must be a non-empty string")
            title_en: str | None = None
            if "title_en" in entry:
                title_en_raw = entry["title_en"]
                if not isinstance(title_en_raw, str) or not title_en_raw.strip():
                    raise _corrections_error(
                        path, f"{prefix}.title_en", "must be a non-empty string"
                    )
                title_en = title_en_raw.strip()
            reason_en: str | None = None
            if "reason_en" in entry:
                reason_en_raw = entry["reason_en"]
                if not isinstance(reason_en_raw, str) or not reason_en_raw.strip():
                    raise _corrections_error(
                        path, f"{prefix}.reason_en", "must be a non-empty string"
                    )
                reason_en = reason_en_raw.strip()
            group = CorrectionGroup(
                id=gid,
                plan_year=g_plan_year,
                title=title_raw.strip(),
                reason=g_reason_raw.strip(),
                title_en=title_en,
                reason_en=reason_en,
            )
            _require_note_en_if_needed(
                group, path=path, prefix=prefix, require_note_en=require_note_en
            )
            groups_by_id[gid] = group
            entries.append(group)

    def _resolve_group(
        entry: Mapping[str, Any], *, prefix: str, plan_year: int
    ) -> CorrectionGroup | None:
        if "group" not in entry:
            return None
        g_raw = entry["group"]
        if not isinstance(g_raw, str) or not g_raw.strip():
            raise _corrections_error(path, f"{prefix}.group", "must be a non-empty string")
        gid = g_raw.strip()
        grp = groups_by_id.get(gid)
        if grp is None:
            raise _corrections_error(
                path,
                f"{prefix}.group",
                f"references unknown correction_group {gid!r}",
            )
        if grp.plan_year != plan_year:
            raise _corrections_error(
                path,
                f"{prefix}.group",
                f"references correction_group {gid!r} of plan_year {grp.plan_year}, "
                f"not {plan_year}",
            )
        referenced_groups.add(gid)
        return grp

    if "hold_back" in raw:
        entries_raw = raw["hold_back"]
        if not isinstance(entries_raw, list):
            raise _corrections_error(path, "hold_back", "must be a list of tables ([[hold_back]])")
        for index, entry in enumerate(entries_raw):
            prefix = f"hold_back[{index}]"
            if not isinstance(entry, Mapping):
                raise _corrections_error(path, prefix, "must be a table")

            unknown_fields = sorted(set(entry) - _HOLD_BACK_FIELDS)
            if unknown_fields:
                raise _corrections_error(
                    path,
                    f"{prefix}.{unknown_fields[0]}",
                    f"is unknown (allowed: {', '.join(sorted(_HOLD_BACK_FIELDS))})",
                )

            if "plan_year" not in entry:
                raise _corrections_error(path, f"{prefix}.plan_year", "is missing")
            plan_year = entry["plan_year"]
            if isinstance(plan_year, bool) or not isinstance(plan_year, int) or plan_year <= 0:
                raise _corrections_error(
                    path,
                    f"{prefix}.plan_year",
                    f"must be a positive integer, got {plan_year!r}",
                )

            slug: str | None = None
            if "slug" in entry:
                slug_raw = entry["slug"]
                if not isinstance(slug_raw, str) or not slug_raw.strip():
                    raise _corrections_error(path, f"{prefix}.slug", "must be a non-empty string")
                slug = slug_raw.strip()

            level: str | None = None
            if "level" in entry:
                level_raw = entry["level"]
                if not isinstance(level_raw, str) or not level_raw.strip():
                    raise _corrections_error(path, f"{prefix}.level", "must be a non-empty string")
                level = level_raw.strip()
            elif slug is None:
                raise _corrections_error(path, f"{prefix}.level", "is missing")

            key: str | None = None
            if "key" in entry:
                key_raw = entry["key"]
                if not isinstance(key_raw, str) or not key_raw.strip():
                    raise _corrections_error(path, f"{prefix}.key", "must be a non-empty string")
                key = key_raw.strip()

            if "reason" not in entry:
                raise _corrections_error(path, f"{prefix}.reason", "is missing")
            reason_raw = entry["reason"]
            if not isinstance(reason_raw, str) or not reason_raw.strip():
                raise _corrections_error(path, f"{prefix}.reason", "must be a non-empty string")
            reason = reason_raw.strip()

            statement: str | None = None
            if "statement" in entry:
                stmt_raw = entry["statement"]
                if not isinstance(stmt_raw, str) or stmt_raw not in ALLOWED_CORRECTION_STATEMENTS:
                    allowed = ", ".join(sorted(ALLOWED_CORRECTION_STATEMENTS))
                    raise _corrections_error(
                        path,
                        f"{prefix}.statement",
                        f"must be one of ({allowed}), got {stmt_raw!r}",
                    )
                statement = stmt_raw

            note_en = _optional_correction_note_en(entry, path, prefix)
            hold_back = HoldBack(
                plan_year=plan_year,
                level=level,
                key=key,
                slug=slug,
                reason=reason,
                statement=statement,
                note_en=note_en,
            )
            _require_note_en_if_needed(
                hold_back, path=path, prefix=prefix, require_note_en=require_note_en
            )
            entries.append(hold_back)

    if "zero_table" in raw:
        zeros_raw = raw["zero_table"]
        if not isinstance(zeros_raw, list):
            raise _corrections_error(
                path, "zero_table", "must be a list of tables ([[zero_table]])"
            )
        for index, entry in enumerate(zeros_raw):
            prefix = f"zero_table[{index}]"
            if not isinstance(entry, Mapping):
                raise _corrections_error(path, prefix, "must be a table")

            unknown_fields = sorted(set(entry) - _ZERO_TABLE_FIELDS)
            if unknown_fields:
                raise _corrections_error(
                    path,
                    f"{prefix}.{unknown_fields[0]}",
                    f"is unknown (allowed: {', '.join(sorted(_ZERO_TABLE_FIELDS))})",
                )

            if "plan_year" not in entry:
                raise _corrections_error(path, f"{prefix}.plan_year", "is missing")
            plan_year = entry["plan_year"]
            if isinstance(plan_year, bool) or not isinstance(plan_year, int) or plan_year <= 0:
                raise _corrections_error(
                    path,
                    f"{prefix}.plan_year",
                    f"must be a positive integer, got {plan_year!r}",
                )

            if "statement" not in entry:
                raise _corrections_error(path, f"{prefix}.statement", "is missing")
            stmt_raw = entry["statement"]
            if not isinstance(stmt_raw, str) or stmt_raw not in ALLOWED_CORRECTION_STATEMENTS:
                allowed = ", ".join(sorted(ALLOWED_CORRECTION_STATEMENTS))
                raise _corrections_error(
                    path,
                    f"{prefix}.statement",
                    f"must be one of ({allowed}), got {stmt_raw!r}",
                )

            slug: str | None = None
            if "slug" in entry:
                slug_raw = entry["slug"]
                if not isinstance(slug_raw, str) or not slug_raw.strip():
                    raise _corrections_error(path, f"{prefix}.slug", "must be a non-empty string")
                slug = slug_raw.strip()

            level: str | None = None
            if "level" in entry:
                level_raw = entry["level"]
                if not isinstance(level_raw, str) or not level_raw.strip():
                    raise _corrections_error(path, f"{prefix}.level", "must be a non-empty string")
                level = level_raw.strip()
            elif slug is None:
                raise _corrections_error(path, f"{prefix}.level", "is missing")

            key: str | None = None
            if "key" in entry:
                key_raw = entry["key"]
                if not isinstance(key_raw, str) or not key_raw.strip():
                    raise _corrections_error(path, f"{prefix}.key", "must be a non-empty string")
                key = key_raw.strip()

            def _parse_pages(
                field_name: str,
                *,
                required: bool,
                _entry: Mapping[str, Any] = entry,
                _prefix: str = prefix,
            ) -> tuple[int, ...]:
                if field_name not in _entry:
                    if required:
                        raise _corrections_error(path, f"{_prefix}.{field_name}", "is missing")
                    return ()
                raw_pages = _entry[field_name]
                if not isinstance(raw_pages, list) or not raw_pages:
                    raise _corrections_error(
                        path,
                        f"{_prefix}.{field_name}",
                        "must be a non-empty list of positive integers",
                    )
                parsed_pages: list[int] = []
                for p_idx, p_val in enumerate(raw_pages):
                    if isinstance(p_val, bool) or not isinstance(p_val, int) or p_val <= 0:
                        raise _corrections_error(
                            path,
                            f"{_prefix}.{field_name}[{p_idx}]",
                            f"must be a positive integer, got {p_val!r}",
                        )
                    parsed_pages.append(p_val)
                return tuple(parsed_pages)

            pages = _parse_pages("pages", required=True)
            evidence_pages = _parse_pages("evidence_pages", required=True)
            overview_pages = _parse_pages("overview_pages", required=False)

            if "printed_source" not in entry:
                raise _corrections_error(path, f"{prefix}.printed_source", "is missing")
            printed_source_raw = entry["printed_source"]
            if (
                not isinstance(printed_source_raw, str)
                or printed_source_raw not in ALLOWED_ZERO_TABLE_SOURCES
            ):
                allowed_src = ", ".join(sorted(ALLOWED_ZERO_TABLE_SOURCES))
                raise _corrections_error(
                    path,
                    f"{prefix}.printed_source",
                    f"must be one of ({allowed_src}), got {printed_source_raw!r}",
                )

            if "reason" not in entry:
                raise _corrections_error(path, f"{prefix}.reason", "is missing")
            reason_raw = entry["reason"]
            if not isinstance(reason_raw, str) or not reason_raw.strip():
                raise _corrections_error(path, f"{prefix}.reason", "must be a non-empty string")

            if "note" not in entry:
                raise _corrections_error(path, f"{prefix}.note", "is missing")
            note_raw = entry["note"]
            if not isinstance(note_raw, str) or not note_raw.strip():
                raise _corrections_error(path, f"{prefix}.note", "must be a non-empty string")

            note_en = _optional_correction_note_en(entry, path, prefix)
            grp = _resolve_group(entry, prefix=prefix, plan_year=plan_year)
            zero_entry = ZeroTable(
                plan_year=plan_year,
                statement=stmt_raw,
                level=level,
                key=key,
                slug=slug,
                pages=pages,
                printed_source=printed_source_raw,
                evidence_pages=evidence_pages,
                overview_pages=overview_pages,
                reason=reason_raw.strip(),
                note=note_raw.strip(),
                note_en=note_en,
                group=None if grp is None else grp.id,
                group_title=None if grp is None else grp.title,
                group_title_en=None if grp is None else grp.title_en,
                group_reason=None if grp is None else grp.reason,
                group_reason_en=None if grp is None else grp.reason_en,
            )
            _require_note_en_if_needed(
                zero_entry, path=path, prefix=prefix, require_note_en=require_note_en
            )
            entries.append(zero_entry)

    if "refile" in raw:
        refiles_raw = raw["refile"]
        if not isinstance(refiles_raw, list):
            raise _corrections_error(path, "refile", "must be a list of tables ([[refile]])")
        for index, entry in enumerate(refiles_raw):
            prefix = f"refile[{index}]"
            if not isinstance(entry, Mapping):
                raise _corrections_error(path, prefix, "must be a table")

            unknown_fields = sorted(set(entry) - _REFILE_FIELDS)
            if unknown_fields:
                raise _corrections_error(
                    path,
                    f"{prefix}.{unknown_fields[0]}",
                    f"is unknown (allowed: {', '.join(sorted(_REFILE_FIELDS))})",
                )

            if "plan_year" not in entry:
                raise _corrections_error(path, f"{prefix}.plan_year", "is missing")
            plan_year = entry["plan_year"]
            if isinstance(plan_year, bool) or not isinstance(plan_year, int) or plan_year <= 0:
                raise _corrections_error(
                    path,
                    f"{prefix}.plan_year",
                    f"must be a positive integer, got {plan_year!r}",
                )

            if "page" not in entry:
                raise _corrections_error(path, f"{prefix}.page", "is missing")
            page = entry["page"]
            if isinstance(page, bool) or not isinstance(page, int) or page <= 0:
                raise _corrections_error(
                    path,
                    f"{prefix}.page",
                    f"must be a positive integer, got {page!r}",
                )

            if "statement" not in entry:
                raise _corrections_error(path, f"{prefix}.statement", "is missing")
            stmt_raw = entry["statement"]
            if not isinstance(stmt_raw, str) or stmt_raw not in ALLOWED_CORRECTION_STATEMENTS:
                allowed = ", ".join(sorted(ALLOWED_CORRECTION_STATEMENTS))
                raise _corrections_error(
                    path,
                    f"{prefix}.statement",
                    f"must be one of ({allowed}), got {stmt_raw!r}",
                )

            if "level" not in entry:
                raise _corrections_error(path, f"{prefix}.level", "is missing")
            level_raw = entry["level"]
            if not isinstance(level_raw, str) or not level_raw.strip():
                raise _corrections_error(path, f"{prefix}.level", "must be a non-empty string")
            level_str = level_raw.strip()

            if "key" not in entry:
                raise _corrections_error(path, f"{prefix}.key", "is missing")
            key_raw = entry["key"]
            if not isinstance(key_raw, str) or not key_raw.strip():
                raise _corrections_error(path, f"{prefix}.key", "must be a non-empty string")
            key_str = key_raw.strip()

            slug = None
            if "slug" in entry:
                slug_raw = entry["slug"]
                if not isinstance(slug_raw, str) or not slug_raw.strip():
                    raise _corrections_error(path, f"{prefix}.slug", "must be a non-empty string")
                slug = slug_raw.strip()

            if "reason" not in entry:
                raise _corrections_error(path, f"{prefix}.reason", "is missing")
            reason_raw = entry["reason"]
            if not isinstance(reason_raw, str) or not reason_raw.strip():
                raise _corrections_error(path, f"{prefix}.reason", "must be a non-empty string")
            reason = reason_raw.strip()

            if "note" not in entry:
                raise _corrections_error(path, f"{prefix}.note", "is missing")
            note_raw = entry["note"]
            if not isinstance(note_raw, str) or not note_raw.strip():
                raise _corrections_error(path, f"{prefix}.note", "must be a non-empty string")
            note = note_raw.strip()

            note_en = _optional_correction_note_en(entry, path, prefix)
            grp = _resolve_group(entry, prefix=prefix, plan_year=plan_year)
            refile = Refile(
                plan_year=plan_year,
                page=page,
                statement=stmt_raw,
                level=level_str,
                key=key_str,
                slug=slug,
                reason=reason,
                note=note,
                note_en=note_en,
                group=None if grp is None else grp.id,
                group_title=None if grp is None else grp.title,
                group_title_en=None if grp is None else grp.title_en,
                group_reason=None if grp is None else grp.reason,
                group_reason_en=None if grp is None else grp.reason_en,
            )
            _require_note_en_if_needed(
                refile, path=path, prefix=prefix, require_note_en=require_note_en
            )
            entries.append(refile)

    if "amend" in raw:
        amends_raw = raw["amend"]
        if not isinstance(amends_raw, list):
            raise _corrections_error(path, "amend", "must be a list of tables ([[amend]])")
        seen_amend_cells: set[
            tuple[int, str, str, str | None, str | None, int, int, str | None, int]
        ] = set()
        for index, entry in enumerate(amends_raw):
            prefix = f"amend[{index}]"
            if not isinstance(entry, Mapping):
                raise _corrections_error(path, prefix, "must be a table")

            unknown_fields = sorted(set(entry) - _AMEND_FIELDS)
            if unknown_fields:
                raise _corrections_error(
                    path,
                    f"{prefix}.{unknown_fields[0]}",
                    f"is unknown (allowed: {', '.join(sorted(_AMEND_FIELDS))})",
                )

            if "plan_year" not in entry:
                raise _corrections_error(path, f"{prefix}.plan_year", "is missing")
            plan_year = entry["plan_year"]
            if isinstance(plan_year, bool) or not isinstance(plan_year, int) or plan_year <= 0:
                raise _corrections_error(
                    path,
                    f"{prefix}.plan_year",
                    f"must be a positive integer, got {plan_year!r}",
                )

            if "statement" not in entry:
                raise _corrections_error(path, f"{prefix}.statement", "is missing")
            stmt_raw = entry["statement"]
            if not isinstance(stmt_raw, str) or stmt_raw not in ALLOWED_CORRECTION_STATEMENTS:
                allowed = ", ".join(sorted(ALLOWED_CORRECTION_STATEMENTS))
                raise _corrections_error(
                    path,
                    f"{prefix}.statement",
                    f"must be one of ({allowed}), got {stmt_raw!r}",
                )

            if "level" not in entry:
                raise _corrections_error(path, f"{prefix}.level", "is missing")
            level_raw = entry["level"]
            if not isinstance(level_raw, str) or not level_raw.strip():
                raise _corrections_error(path, f"{prefix}.level", "must be a non-empty string")
            level_str = level_raw.strip()

            key: str | None = None
            if "key" in entry:
                key_raw = entry["key"]
                if not isinstance(key_raw, str) or not key_raw.strip():
                    raise _corrections_error(path, f"{prefix}.key", "must be a non-empty string")
                key = key_raw.strip()

            slug: str | None = None
            if "slug" in entry:
                slug_raw = entry["slug"]
                if not isinstance(slug_raw, str) or not slug_raw.strip():
                    raise _corrections_error(path, f"{prefix}.slug", "must be a non-empty string")
                slug = slug_raw.strip()

            if "page" not in entry:
                raise _corrections_error(path, f"{prefix}.page", "is missing")
            page = entry["page"]
            if isinstance(page, bool) or not isinstance(page, int) or page <= 0:
                raise _corrections_error(
                    path,
                    f"{prefix}.page",
                    f"must be a positive integer, got {page!r}",
                )

            if "row" not in entry:
                raise _corrections_error(path, f"{prefix}.row", "is missing")
            row_no = entry["row"]
            if isinstance(row_no, bool) or not isinstance(row_no, int) or row_no <= 0:
                raise _corrections_error(
                    path,
                    f"{prefix}.row",
                    f"must be a positive integer, got {row_no!r}",
                )

            item: str | None = None
            if "item" in entry:
                item_raw = entry["item"]
                if not isinstance(item_raw, str) or not item_raw.strip():
                    raise _corrections_error(path, f"{prefix}.item", "must be a non-empty string")
                item = item_raw.strip()

            if "column" not in entry:
                raise _corrections_error(path, f"{prefix}.column", "is missing")
            column_no = entry["column"]
            if isinstance(column_no, bool) or not isinstance(column_no, int) or column_no <= 0:
                raise _corrections_error(
                    path,
                    f"{prefix}.column",
                    f"must be a positive integer, got {column_no!r}",
                )

            printed: int | None = None
            if "printed" in entry:
                printed_raw = entry["printed"]
                if isinstance(printed_raw, bool) or not isinstance(printed_raw, int):
                    raise _corrections_error(
                        path,
                        f"{prefix}.printed",
                        f"must be an integer, got {printed_raw!r}",
                    )
                printed = printed_raw

            if "corrected" not in entry:
                raise _corrections_error(path, f"{prefix}.corrected", "is missing")
            corrected = entry["corrected"]
            if isinstance(corrected, bool) or not isinstance(corrected, int):
                raise _corrections_error(
                    path,
                    f"{prefix}.corrected",
                    f"must be an integer, got {corrected!r}",
                )
            if printed is not None and printed == corrected:
                raise _corrections_error(
                    path,
                    f"{prefix}.corrected",
                    f"must differ from printed ({printed})",
                )

            if "note" not in entry:
                raise _corrections_error(path, f"{prefix}.note", "is missing")
            note_raw = entry["note"]
            if not isinstance(note_raw, str) or not note_raw.strip():
                raise _corrections_error(path, f"{prefix}.note", "must be a non-empty string")
            note = note_raw.strip()

            note_en = _optional_correction_note_en(entry, path, prefix)
            grp = _resolve_group(entry, prefix=prefix, plan_year=plan_year)
            amend = Amend(
                plan_year=plan_year,
                statement=stmt_raw,
                level=level_str,
                key=key,
                slug=slug,
                page=page,
                row=row_no,
                item=item,
                column=column_no,
                printed=printed,
                corrected=corrected,
                note=note,
                note_en=note_en,
                group=None if grp is None else grp.id,
                group_title=None if grp is None else grp.title,
                group_title_en=None if grp is None else grp.title_en,
                group_reason=None if grp is None else grp.reason,
                group_reason_en=None if grp is None else grp.reason_en,
            )
            _require_note_en_if_needed(
                amend, path=path, prefix=prefix, require_note_en=require_note_en
            )
            cell_key = (
                plan_year,
                stmt_raw,
                level_str,
                key,
                slug,
                page,
                row_no,
                item,
                column_no,
            )
            if cell_key in seen_amend_cells:
                msg = f"{path}: duplicate amend entry for same cell ({amend.describe()})"
                raise CorrectionsError(msg)
            seen_amend_cells.add(cell_key)
            entries.append(amend)

    if "assign" in raw:
        assigns_raw = raw["assign"]
        if not isinstance(assigns_raw, list):
            raise _corrections_error(path, "assign", "must be a list of tables ([[assign]])")
        seen_assign_targets: set[tuple[int, str | None, str | None, str | None]] = set()
        for index, entry in enumerate(assigns_raw):
            prefix = f"assign[{index}]"
            if not isinstance(entry, Mapping):
                raise _corrections_error(path, prefix, "must be a table")

            unknown_fields = sorted(set(entry) - _ASSIGN_FIELDS)
            if unknown_fields:
                raise _corrections_error(
                    path,
                    f"{prefix}.{unknown_fields[0]}",
                    f"is unknown (allowed: {', '.join(sorted(_ASSIGN_FIELDS))})",
                )

            if "plan_year" not in entry:
                raise _corrections_error(path, f"{prefix}.plan_year", "is missing")
            plan_year = entry["plan_year"]
            if isinstance(plan_year, bool) or not isinstance(plan_year, int) or plan_year <= 0:
                raise _corrections_error(
                    path,
                    f"{prefix}.plan_year",
                    f"must be a positive integer, got {plan_year!r}",
                )

            slug = None
            if "slug" in entry:
                slug_raw = entry["slug"]
                if not isinstance(slug_raw, str) or not slug_raw.strip():
                    raise _corrections_error(path, f"{prefix}.slug", "must be a non-empty string")
                slug = slug_raw.strip()

            level = None
            if "level" in entry:
                level_raw = entry["level"]
                if not isinstance(level_raw, str) or not level_raw.strip():
                    raise _corrections_error(path, f"{prefix}.level", "must be a non-empty string")
                level = level_raw.strip()
            elif slug is None:
                raise _corrections_error(path, f"{prefix}.level", "is missing")

            key = None
            if "key" in entry:
                key_raw = entry["key"]
                if not isinstance(key_raw, str) or not key_raw.strip():
                    raise _corrections_error(path, f"{prefix}.key", "must be a non-empty string")
                key = key_raw.strip()

            if "code" not in entry:
                raise _corrections_error(path, f"{prefix}.code", "is missing")
            code_raw = entry["code"]
            if not isinstance(code_raw, str) or not code_raw.strip():
                raise _corrections_error(path, f"{prefix}.code", "must be a non-empty string")
            code = code_raw.strip()
            if not profile.product_framework.code_pattern.fullmatch(code):
                raise _corrections_error(
                    path,
                    f"{prefix}.code",
                    f"must be a dot-separated product framework code (e.g. '1.2.6'), got {code!r}",
                )
            valid_areas = profile.product_area_codes
            area = code.split(".", 1)[0]
            if area not in valid_areas:
                allowed_areas = ", ".join(sorted(valid_areas))
                raise _corrections_error(
                    path,
                    f"{prefix}.code",
                    f"names unknown product area {area!r} (allowed: {allowed_areas})",
                )

            if "reason" not in entry:
                raise _corrections_error(path, f"{prefix}.reason", "is missing")
            reason_raw = entry["reason"]
            if not isinstance(reason_raw, str) or not reason_raw.strip():
                raise _corrections_error(path, f"{prefix}.reason", "must be a non-empty string")
            reason = reason_raw.strip()

            note_en = _optional_correction_note_en(entry, path, prefix)
            assign = Assign(
                plan_year=plan_year,
                level=level,
                key=key,
                slug=slug,
                code=code,
                reason=reason,
                note_en=note_en,
            )
            _require_note_en_if_needed(
                assign, path=path, prefix=prefix, require_note_en=require_note_en
            )
            target_key = (plan_year, slug, level, key)
            if target_key in seen_assign_targets:
                msg = f"{path}: duplicate assign entry for same unit ({assign.describe()})"
                raise CorrectionsError(msg)
            seen_assign_targets.add(target_key)
            entries.append(assign)

    if "supplement_unit" in raw:
        su_raw = raw["supplement_unit"]
        if not isinstance(su_raw, list):
            raise _corrections_error(
                path, "supplement_unit", "must be a list of tables ([[supplement_unit]])"
            )
        seen_su_targets: set[tuple[int, int, str | None, str | None, str | None, str | None]] = (
            set()
        )
        for index, entry in enumerate(su_raw):
            prefix = f"supplement_unit[{index}]"
            if not isinstance(entry, Mapping):
                raise _corrections_error(path, prefix, "must be a table")

            unknown_fields = sorted(set(entry) - _SUPPLEMENT_UNIT_FIELDS)
            if unknown_fields:
                raise _corrections_error(
                    path,
                    f"{prefix}.{unknown_fields[0]}",
                    f"is unknown (allowed: {', '.join(sorted(_SUPPLEMENT_UNIT_FIELDS))})",
                )

            if "plan_year" not in entry:
                raise _corrections_error(path, f"{prefix}.plan_year", "is missing")
            plan_year = entry["plan_year"]
            if isinstance(plan_year, bool) or not isinstance(plan_year, int) or plan_year <= 0:
                raise _corrections_error(
                    path,
                    f"{prefix}.plan_year",
                    f"must be a positive integer, got {plan_year!r}",
                )

            if "supplement" not in entry:
                raise _corrections_error(path, f"{prefix}.supplement", "is missing")
            supplement_no = entry["supplement"]
            if (
                isinstance(supplement_no, bool)
                or not isinstance(supplement_no, int)
                or supplement_no <= 0
            ):
                raise _corrections_error(
                    path,
                    f"{prefix}.supplement",
                    f"must be a positive integer, got {supplement_no!r}",
                )

            supplement_slug: str | None = None
            if "supplement_slug" in entry:
                raw_val = entry["supplement_slug"]
                if not isinstance(raw_val, str) or not raw_val.strip():
                    raise _corrections_error(
                        path, f"{prefix}.supplement_slug", "must be a non-empty string"
                    )
                supplement_slug = raw_val.strip()

            supplement_level: str | None = None
            if "supplement_level" in entry:
                raw_val = entry["supplement_level"]
                if not isinstance(raw_val, str) or not raw_val.strip():
                    raise _corrections_error(
                        path, f"{prefix}.supplement_level", "must be a non-empty string"
                    )
                supplement_level = raw_val.strip()

            supplement_key: str | None = None
            if "supplement_key" in entry:
                raw_val = entry["supplement_key"]
                if not isinstance(raw_val, str) or not raw_val.strip():
                    raise _corrections_error(
                        path, f"{prefix}.supplement_key", "must be a non-empty string"
                    )
                supplement_key = raw_val.strip()

            if supplement_slug is None and supplement_key is None:
                raise _corrections_error(
                    path,
                    f"{prefix}.supplement_key",
                    "is missing (provide 'supplement_key' or 'supplement_slug')",
                )

            if "plan_slug" not in entry:
                raise _corrections_error(path, f"{prefix}.plan_slug", "is missing")
            plan_slug_raw = entry["plan_slug"]
            if not isinstance(plan_slug_raw, str) or not plan_slug_raw.strip():
                raise _corrections_error(path, f"{prefix}.plan_slug", "must be a non-empty string")
            plan_slug = plan_slug_raw.strip()

            statement_val: str | None = None
            if "statement" in entry:
                stmt_raw = entry["statement"]
                if not isinstance(stmt_raw, str) or stmt_raw not in ALLOWED_CORRECTION_STATEMENTS:
                    allowed = ", ".join(sorted(ALLOWED_CORRECTION_STATEMENTS))
                    raise _corrections_error(
                        path,
                        f"{prefix}.statement",
                        f"must be one of ({allowed}), got {stmt_raw!r}",
                    )
                statement_val = stmt_raw

            partial_val = False
            if "partial" in entry:
                raw_partial = entry["partial"]
                if not isinstance(raw_partial, bool):
                    raise _corrections_error(
                        path, f"{prefix}.partial", f"must be a boolean, got {raw_partial!r}"
                    )
                partial_val = raw_partial

            unamended_rows_list: list[tuple[int, int]] = []
            if "unamended_rows" in entry:
                raw_ur = entry["unamended_rows"]
                if not isinstance(raw_ur, Mapping):
                    raise _corrections_error(
                        path,
                        f"{prefix}.unamended_rows",
                        "must be a table mapping row numbers to EUR integers",
                    )
                if not partial_val:
                    raise _corrections_error(
                        path,
                        f"{prefix}.unamended_rows",
                        "requires partial = true",
                    )
                if statement_val is None:
                    raise _corrections_error(
                        path,
                        f"{prefix}.statement",
                        "is required when unamended_rows is set",
                    )
                for rk, rv in raw_ur.items():
                    if not isinstance(rk, str) or not rk.isdigit() or int(rk) <= 0:
                        raise _corrections_error(
                            path,
                            f"{prefix}.unamended_rows.{rk}",
                            f"row key must be a positive integer string, got {rk!r}",
                        )
                    if isinstance(rv, bool) or not isinstance(rv, int):
                        raise _corrections_error(
                            path,
                            f"{prefix}.unamended_rows.{rk}",
                            f"must be an integer EUR amount, got {rv!r}",
                        )
                    unamended_rows_list.append((int(rk), rv))
                unamended_rows_list.sort()

            if "reason" not in entry:
                raise _corrections_error(path, f"{prefix}.reason", "is missing")
            reason_raw = entry["reason"]
            if not isinstance(reason_raw, str) or not reason_raw.strip():
                raise _corrections_error(path, f"{prefix}.reason", "must be a non-empty string")
            reason = reason_raw.strip()

            note: str | None = None
            if "note" in entry:
                note_raw = entry["note"]
                if not isinstance(note_raw, str) or not note_raw.strip():
                    raise _corrections_error(path, f"{prefix}.note", "must be a non-empty string")
                note = note_raw.strip()

            note_en = _optional_correction_note_en(entry, path, prefix)
            supp_unit = SupplementUnit(
                plan_year=plan_year,
                supplement=supplement_no,
                supplement_level=supplement_level,
                supplement_key=supplement_key,
                supplement_slug=supplement_slug,
                plan_slug=plan_slug,
                statement=statement_val,
                partial=partial_val,
                unamended_rows=tuple(unamended_rows_list),
                reason=reason,
                note=note,
                note_en=note_en,
            )
            _require_note_en_if_needed(
                supp_unit, path=path, prefix=prefix, require_note_en=require_note_en
            )
            su_target_key = (
                plan_year,
                supplement_no,
                statement_val,
                supplement_slug,
                supplement_level,
                supplement_key,
            )
            if su_target_key in seen_su_targets:
                msg = (
                    f"{path}: duplicate supplement_unit entry for same target "
                    f"({supp_unit.describe()})"
                )
                raise CorrectionsError(msg)
            seen_su_targets.add(su_target_key)
            entries.append(supp_unit)

    if "tax_overview_column" in raw:
        raw_toc = raw["tax_overview_column"]
        if not isinstance(raw_toc, list):
            raise _corrections_error(
                path,
                "tax_overview_column",
                "must be an array of tables ([[tax_overview_column]])",
            )
        seen_toc_targets: set[tuple[int, int | None, int, int]] = set()
        for index, entry in enumerate(raw_toc):
            prefix = f"tax_overview_column[{index}]"
            if not isinstance(entry, Mapping):
                raise _corrections_error(path, prefix, "must be a TOML table")
            unknown_fields = sorted(set(entry) - _TAX_OVERVIEW_COLUMN_FIELDS)
            if unknown_fields:
                names = ", ".join(f"{name!r}" for name in unknown_fields)
                raise _corrections_error(path, prefix, f"contains unknown field(s): {names}")

            plan_year_raw = entry.get("plan_year")
            if (
                isinstance(plan_year_raw, bool)
                or not isinstance(plan_year_raw, int)
                or plan_year_raw <= 0
            ):
                raise _corrections_error(
                    path, f"{prefix}.plan_year", "must be a positive integer budget year"
                )
            plan_year = plan_year_raw

            supplement_val: int | None = None
            if "supplement" in entry:
                supp_raw = entry["supplement"]
                if isinstance(supp_raw, bool) or not isinstance(supp_raw, int) or supp_raw < 1:
                    raise _corrections_error(
                        path, f"{prefix}.supplement", "must be an integer >= 1"
                    )
                supplement_val = supp_raw

            page_raw = entry.get("page")
            if isinstance(page_raw, bool) or not isinstance(page_raw, int) or page_raw < 1:
                raise _corrections_error(
                    path, f"{prefix}.page", "must be a positive integer page number"
                )
            page_no = page_raw

            fy_raw = entry.get("fiscal_year")
            if isinstance(fy_raw, bool) or not isinstance(fy_raw, int) or fy_raw <= 0:
                raise _corrections_error(
                    path, f"{prefix}.fiscal_year", "must be a positive integer fiscal year"
                )
            fiscal_year = fy_raw

            printed_head: str | None = None
            head_raw = entry.get("printed_head")
            if not isinstance(head_raw, str):
                raise _corrections_error(
                    path, f"{prefix}.printed_head", "must be a string (use '' for unlabeled)"
                )
            if head_raw == "":
                printed_head = None
            elif not head_raw.strip():
                raise _corrections_error(
                    path,
                    f"{prefix}.printed_head",
                    "must be a non-empty string or '' for an unlabeled column",
                )
            else:
                printed_head = head_raw.strip()

            kind_raw = entry.get("corrected_kind")
            if not isinstance(kind_raw, str) or kind_raw.strip() not in ("result", "plan"):
                raise _corrections_error(
                    path, f"{prefix}.corrected_kind", "must be 'result' or 'plan'"
                )
            corrected_kind = kind_raw.strip()

            reason_raw = entry.get("reason")
            if not isinstance(reason_raw, str) or not reason_raw.strip():
                raise _corrections_error(path, f"{prefix}.reason", "must be a non-empty string")
            reason = reason_raw.strip()

            note_raw = entry.get("note")
            if not isinstance(note_raw, str) or not note_raw.strip():
                raise _corrections_error(path, f"{prefix}.note", "must be a non-empty string")
            note = note_raw.strip()

            note_en = _optional_correction_note_en(entry, path, prefix)
            toc = TaxOverviewColumn(
                plan_year=plan_year,
                supplement=supplement_val,
                page=page_no,
                fiscal_year=fiscal_year,
                printed_head=printed_head,
                corrected_kind=corrected_kind,
                reason=reason,
                note=note,
                note_en=note_en,
            )
            _require_note_en_if_needed(
                toc, path=path, prefix=prefix, require_note_en=require_note_en
            )
            toc_key = (plan_year, supplement_val, page_no, fiscal_year)
            if toc_key in seen_toc_targets:
                msg = (
                    f"{path}: duplicate tax_overview_column entry for same target "
                    f"({toc.describe()})"
                )
                raise CorrectionsError(msg)
            seen_toc_targets.add(toc_key)
            entries.append(toc)

    raw_cells = raw.get("tax_overview_cell")
    if raw_cells is not None:
        if not isinstance(raw_cells, list):
            raise _corrections_error(
                path,
                "tax_overview_cell",
                "must be an array of tables ([[tax_overview_cell]])",
            )
        seen_cell_targets: set[tuple[int, int | None, int, int, str]] = set()
        for index, entry in enumerate(raw_cells):
            prefix = f"tax_overview_cell[{index}]"
            if not isinstance(entry, Mapping):
                raise _corrections_error(path, prefix, "must be a TOML table")
            unknown_fields = sorted(set(entry) - _TAX_OVERVIEW_CELL_FIELDS)
            if unknown_fields:
                names = ", ".join(f"{name!r}" for name in unknown_fields)
                raise _corrections_error(path, prefix, f"contains unknown field(s): {names}")

            plan_year_raw = entry.get("plan_year")
            if (
                isinstance(plan_year_raw, bool)
                or not isinstance(plan_year_raw, int)
                or plan_year_raw <= 0
            ):
                raise _corrections_error(
                    path, f"{prefix}.plan_year", "must be a positive integer budget year"
                )
            supplement_val = None
            if "supplement" in entry:
                supp_raw = entry["supplement"]
                if isinstance(supp_raw, bool) or not isinstance(supp_raw, int) or supp_raw < 1:
                    raise _corrections_error(
                        path, f"{prefix}.supplement", "must be an integer >= 1"
                    )
                supplement_val = supp_raw

            page_raw = entry.get("page")
            if isinstance(page_raw, bool) or not isinstance(page_raw, int) or page_raw < 1:
                raise _corrections_error(
                    path, f"{prefix}.page", "must be a positive integer page number"
                )
            fy_raw = entry.get("fiscal_year")
            if isinstance(fy_raw, bool) or not isinstance(fy_raw, int) or fy_raw <= 0:
                raise _corrections_error(
                    path, f"{prefix}.fiscal_year", "must be a positive integer fiscal year"
                )
            line_code_raw = entry.get("line_code")
            if not isinstance(line_code_raw, str) or not line_code_raw.strip():
                raise _corrections_error(path, f"{prefix}.line_code", "must be a non-empty string")
            printed_raw = entry.get("printed_eur")
            if isinstance(printed_raw, bool) or not isinstance(printed_raw, int):
                raise _corrections_error(
                    path, f"{prefix}.printed_eur", "must be an integer amount in whole euros"
                )
            accounts_raw = entry.get("accounts_eur")
            if isinstance(accounts_raw, bool) or not isinstance(accounts_raw, int):
                raise _corrections_error(
                    path, f"{prefix}.accounts_eur", "must be an integer amount in whole euros"
                )
            reason_raw = entry.get("reason")
            if not isinstance(reason_raw, str) or not reason_raw.strip():
                raise _corrections_error(path, f"{prefix}.reason", "must be a non-empty string")
            note_raw = entry.get("note")
            if not isinstance(note_raw, str) or not note_raw.strip():
                raise _corrections_error(path, f"{prefix}.note", "must be a non-empty string")
            note_en = _optional_correction_note_en(entry, path, prefix)
            cell = TaxOverviewCell(
                plan_year=plan_year_raw,
                supplement=supplement_val,
                page=page_raw,
                fiscal_year=fy_raw,
                line_code=line_code_raw.strip(),
                printed_eur=printed_raw,
                accounts_eur=accounts_raw,
                reason=reason_raw.strip(),
                note=note_raw.strip(),
                note_en=note_en,
            )
            _require_note_en_if_needed(
                cell, path=path, prefix=prefix, require_note_en=require_note_en
            )
            cell_key = (plan_year_raw, supplement_val, page_raw, fy_raw, cell.line_code)
            if cell_key in seen_cell_targets:
                msg = (
                    f"{path}: duplicate tax_overview_cell entry for same target ({cell.describe()})"
                )
                raise CorrectionsError(msg)
            seen_cell_targets.add(cell_key)
            entries.append(cell)

    unreferenced = sorted(set(groups_by_id) - referenced_groups)
    if unreferenced:
        raise _corrections_error(
            path,
            "correction_group",
            f"declares unreferenced group(s): {', '.join(repr(g) for g in unreferenced)}",
        )

    return tuple(entries)


def load_corrections(
    instance_dir: Path,
    *,
    instance: InstanceConfig | None = None,
    profile: StateProfile | None = None,
) -> tuple[Correction, ...]:
    """Read and validate ``<instance_dir>/corrections.toml`` if it exists.

    When ``corrections.toml`` is absent, returns an empty tuple. When the
    instance declares English (``"en"``) in ``[portal] languages`` (read from
    ``instance`` if passed, or from ``<instance_dir>/instance.toml`` when
    present), every entry must carry a non-empty ``note_en``.

    Args:
        instance_dir: Path to the instance directory.
        instance: Optional already-loaded :class:`InstanceConfig` for
            ``instance_dir``.

    Returns:
        Validated tuple of :class:`HoldBack`, :class:`Refile`, :class:`Amend`
        and :class:`Assign` entries.

    Raises:
        CorrectionsError: If ``corrections.toml`` exists but cannot be parsed
            or contains any invalid or unknown entry.
    """
    path = instance_dir / "corrections.toml"
    if not path.exists():
        return ()
    if not path.is_file():
        msg = f"{path}: expected a regular file"
        raise CorrectionsError(msg)
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        msg = f"{path}: failed to parse TOML: {exc}"
        raise CorrectionsError(msg) from exc
    if not isinstance(data, dict):
        msg = f"{path}: expected a TOML table at top level"
        raise CorrectionsError(msg)
    if instance is not None:
        portal_languages: Collection[str] = instance.portal.languages
        resolved_profile = instance.profile if profile is None else profile
    elif (instance_dir / "instance.toml").is_file():
        loaded_inst = load_instance(instance_dir)
        portal_languages = loaded_inst.portal.languages
        resolved_profile = loaded_inst.profile if profile is None else profile
    elif profile is not None:
        portal_languages = ()
        resolved_profile = profile
    else:
        msg = f"{path}: instance.toml (or an explicit state profile) is required to validate corrections"
        raise CorrectionsError(msg)
    return parse_corrections(
        data, path, portal_languages=portal_languages, profile=resolved_profile
    )


def load_source(instance_dir: Path, source_id: str) -> SourceConfig:
    """Read and validate a source declaration and its state file.

    Looks for ``<instance_dir>/sources/<source_id>.toml`` and its sibling
    ``<stem>.state.json``. If no file matches ``<source_id>.toml`` by stem,
    also checks whether a TOML file under ``sources/`` declares ``id = source_id``.

    Args:
        instance_dir: Path to the instance directory.
        source_id: Source filename stem or declared ``id``.

    Returns:
        The validated :class:`SourceConfig` including its recorded documents.

    Raises:
        InstanceConfigError: If either file is missing or has missing/invalid fields.
    """
    toml_path, raw = open_source_toml(instance_dir, source_id)
    header = parse_source_header(raw, toml_path, address_missing_field="base")
    declared_id = header.id
    resolved_address = header.address
    title = header.title
    publisher = header.publisher
    licence = header.licence
    terms = header.terms

    state_path = toml_path.with_name(f"{toml_path.stem}.state.json")
    state_raw = _read_json(state_path)

    state_source = _require_non_empty_str(state_raw, "source", state_path, "source")
    if state_source != declared_id:
        raise _field_error(
            state_path,
            "source",
            f"does not match source id {declared_id!r} in {toml_path.name} (got {state_source!r})",
        )

    if "documents" not in state_raw:
        raise _field_error(state_path, "documents", "is missing")
    docs_raw = state_raw["documents"]
    if not isinstance(docs_raw, list):
        raise _field_error(state_path, "documents", "must be a list")

    documents: list[StateDocument] = []
    for index, entry in enumerate(docs_raw):
        prefix = f"documents[{index}]"
        if not isinstance(entry, Mapping):
            raise _field_error(state_path, prefix, "must be a JSON object")
        url = _require_non_empty_str(entry, "url", state_path, f"{prefix}.url")
        doc_title = _require_str(entry, "title", state_path, f"{prefix}.title")
        kind = _require_non_empty_str(entry, "kind", state_path, f"{prefix}.kind")
        year = _require_optional_int(entry, "year", state_path, f"{prefix}.year")
        doc_bytes = _require_optional_int(
            entry, "bytes", state_path, f"{prefix}.bytes", non_negative=True
        )
        source_date = _optional_source_date(entry, state_path, prefix)
        skip_reason = _optional_non_empty_str(
            entry, "skip_reason", state_path, f"{prefix}.skip_reason"
        )
        archive_path = _optional_non_empty_str(
            entry, "archive_path", state_path, f"{prefix}.archive_path"
        )
        supplement = (
            _require_optional_int(
                entry, "supplement", state_path, f"{prefix}.supplement", non_negative=True
            )
            if "supplement" in entry
            else None
        )
        documents.append(
            StateDocument(
                url=url,
                title=doc_title,
                kind=kind,
                year=year,
                bytes=doc_bytes,
                source_date=source_date,
                skip_reason=skip_reason,
                archive_path=archive_path,
                supplement=supplement,
            )
        )

    load_section = raw.get("load")
    reader_name = "budget_pdf"
    if load_section is not None:
        if not isinstance(load_section, Mapping):
            raise _field_error(toml_path, "load", "must be a table")
        raw_reader = load_section.get("reader")
        if raw_reader is not None:
            if not isinstance(raw_reader, str) or not raw_reader.strip():
                raise _field_error(toml_path, "load.reader", "must be a non-empty string")
            reader_name = raw_reader.strip()

    return SourceConfig(
        id=declared_id,
        title=title,
        publisher=publisher,
        address=resolved_address,
        licence=licence,
        terms=terms,
        documents=tuple(documents),
        toml_path=toml_path,
        state_path=state_path,
        reader=reader_name,
    )


TOPIC_ID_PATTERN = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
ALLOWED_TOPIC_MEASURES = frozenset({"expenses", "income", "interest"})
_TOPIC_FIELDS = frozenset(
    {
        "id",
        "name_de",
        "name_en",
        "description_de",
        "description_en",
        "measure",
        "synonyms_de",
        "synonyms_en",
        "codes",
        "unit_names",
        "items",
        "items_group_rest",
        "featured",
        "link_development",
    }
)


class TopicsConfigError(InstanceConfigError):
    """Raised when ``topics.toml`` is malformed or declares an invalid topic entry."""


@dataclass(frozen=True)
class TopicConfig:
    """One curated everyday topic parsed from ``instances/<name>/topics.toml``."""

    id: str
    name_de: str
    name_en: str
    description_de: str = ""
    description_en: str = ""
    measure: str = "expenses"
    synonyms_de: tuple[str, ...] = ()
    synonyms_en: tuple[str, ...] = ()
    codes: tuple[str, ...] = ()
    unit_names: tuple[str, ...] = ()
    items: tuple[str, ...] = ()
    items_group_rest: bool = False
    featured: bool = True
    link_development: bool = False


def _topic_str(raw: Mapping[str, Any], key: str, source: Path, topic_id: str) -> str:
    val = raw.get(key)
    if val is None:
        return ""
    if not isinstance(val, str):
        raise TopicsConfigError(f'{source}: topic "{topic_id}" field "{key}" must be a string')
    return val.strip()


def _topic_str_list(
    raw: Mapping[str, Any], key: str, source: Path, topic_id: str
) -> tuple[str, ...]:
    val = raw.get(key)
    if val is None:
        return ()
    if not isinstance(val, list) or any(not isinstance(item, str) for item in val):
        raise TopicsConfigError(
            f'{source}: topic "{topic_id}" field "{key}" must be a list of strings'
        )
    return tuple(item.strip() for item in val if item.strip())


def _topic_bool(
    raw: Mapping[str, Any], key: str, source: Path, topic_id: str, *, default: bool
) -> bool:
    val = raw.get(key)
    if val is None:
        return default
    if not isinstance(val, bool):
        raise TopicsConfigError(f'{source}: topic "{topic_id}" field "{key}" must be a boolean')
    return val


def parse_topics_toml(raw: str, source: Path | str = "topics.toml") -> tuple[TopicConfig, ...]:
    """Parse and validate a ``topics.toml`` string into ordered :class:`TopicConfig` rows."""
    source_path = Path(source)
    try:
        doc = tomllib.loads(raw)
    except tomllib.TOMLDecodeError as exc:
        raise TopicsConfigError(f"{source_path}: invalid TOML ({exc})") from exc

    raw_topics = doc.get("topics")
    if raw_topics is None:
        return ()
    if not isinstance(raw_topics, list):
        raise TopicsConfigError(
            f'{source_path}: expected "topics" to be an array of tables ([[topics]])'
        )

    topics: list[TopicConfig] = []
    seen_ids: set[str] = set()
    for idx, entry in enumerate(raw_topics):
        if not isinstance(entry, Mapping):
            raise TopicsConfigError(f"{source_path}: topics[{idx}] must be a TOML table")
        raw_id = entry.get("id")
        if not isinstance(raw_id, str) or not TOPIC_ID_PATTERN.fullmatch(raw_id.strip()):
            raise TopicsConfigError(
                f"{source_path}: topics[{idx}].id must be a lowercase kebab-case identifier "
                f"(got {raw_id!r})"
            )
        topic_id = raw_id.strip()
        if topic_id in seen_ids:
            raise TopicsConfigError(f'{source_path}: duplicate topic id "{topic_id}"')
        seen_ids.add(topic_id)

        unknown_keys = sorted(set(entry) - _TOPIC_FIELDS)
        if unknown_keys:
            raise TopicsConfigError(
                f'{source_path}: topic "{topic_id}" has unknown fields: {", ".join(unknown_keys)}'
            )

        name_de = _topic_str(entry, "name_de", source_path, topic_id)
        name_en = _topic_str(entry, "name_en", source_path, topic_id)
        if not name_de or not name_en:
            raise TopicsConfigError(
                f'{source_path}: topic "{topic_id}" requires both name_de and name_en'
            )

        raw_measure = entry.get("measure")
        if raw_measure is None:
            measure = "expenses"
        elif isinstance(raw_measure, str) and raw_measure in ALLOWED_TOPIC_MEASURES:
            measure = raw_measure
        else:
            raise TopicsConfigError(
                f'{source_path}: invalid measure {raw_measure!r} in topic "{topic_id}" '
                "(expected 'expenses', 'income', or 'interest')"
            )

        codes = _topic_str_list(entry, "codes", source_path, topic_id)
        unit_names = _topic_str_list(entry, "unit_names", source_path, topic_id)
        items = _topic_str_list(entry, "items", source_path, topic_id)
        items_group_rest = _topic_bool(
            entry, "items_group_rest", source_path, topic_id, default=False
        )
        featured = _topic_bool(entry, "featured", source_path, topic_id, default=True)
        link_development = _topic_bool(
            entry, "link_development", source_path, topic_id, default=False
        )
        if measure != "interest" and not codes and not unit_names:
            raise TopicsConfigError(
                f'{source_path}: topic "{topic_id}" must specify at least one code or unit_name'
            )

        topics.append(
            TopicConfig(
                id=topic_id,
                name_de=name_de,
                name_en=name_en,
                description_de=_topic_str(entry, "description_de", source_path, topic_id),
                description_en=_topic_str(entry, "description_en", source_path, topic_id),
                measure=measure,
                synonyms_de=_topic_str_list(entry, "synonyms_de", source_path, topic_id),
                synonyms_en=_topic_str_list(entry, "synonyms_en", source_path, topic_id),
                codes=codes,
                unit_names=unit_names,
                items=items,
                items_group_rest=items_group_rest,
                featured=featured,
                link_development=link_development,
            )
        )
    return tuple(topics)


def load_topics_config(instance_dir: Path) -> tuple[TopicConfig, ...]:
    """Load and validate ``topics.toml`` inside ``instance_dir`` (empty tuple when absent)."""
    topics_path = instance_dir / "topics.toml"
    if not topics_path.is_file():
        return ()
    try:
        raw = topics_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise TopicsConfigError(f"Could not read {topics_path}: {exc}") from exc
    return parse_topics_toml(raw, source=topics_path)
