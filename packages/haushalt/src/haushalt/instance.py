"""Instance and source configuration reader for budget loading.

Reads an instance's ``instance.toml`` (its area declaration) and a source's
``sources/<id>.toml`` together with its discovery state file
``sources/<id>.state.json``. Every missing or malformed field raises
:class:`InstanceConfigError` naming both the file and the field.
"""

from __future__ import annotations

import json
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

AREA_LEVELS = frozenset({"municipality"})
ARS_PATTERN = re.compile(r"^\d{12}$")


class InstanceConfigError(ValueError):
    """Raised when an instance, source or state file is missing or invalid."""


class DocumentNotInStateError(ValueError):
    """Raised when a document file cannot be uniquely matched in a source state."""


@dataclass(frozen=True)
class AreaConfig:
    """Validated ``[area]`` section of an instance's ``instance.toml``."""

    ars: str
    name: str
    level: str


@dataclass(frozen=True)
class InstanceConfig:
    """Validated configuration of one platform instance."""

    root: Path
    area: AreaConfig


@dataclass(frozen=True)
class StateDocument:
    """One document entry from a source's ``<id>.state.json``."""

    url: str
    title: str
    kind: str
    year: int | None
    bytes: int | None

    @property
    def filename(self) -> str:
        """Return the final decoded path segment of the document's URL."""
        return unquote(urlsplit(self.url).path).rsplit("/", 1)[-1]


@dataclass(frozen=True)
class SourceConfig:
    """Validated source declaration and its recorded discovery state."""

    id: str
    title: str
    publisher: str | None
    address: str
    licence: str | None
    terms: str | None
    documents: tuple[StateDocument, ...]
    toml_path: Path
    state_path: Path

    def find_document(self, filename: str, *, file_bytes: int | None = None) -> StateDocument:
        """Find the state entry whose URL ends in ``filename``.

        Args:
            filename: Base filename of the document (for example ``Haushaltsplan_2026.pdf``).
            file_bytes: Optional file size used to disambiguate if two URLs share
                the same filename with different byte sizes.

        Returns:
            The matching :class:`StateDocument`.

        Raises:
            DocumentNotInStateError: If no state entry matches ``filename`` or
                multiple entries match ambiguously.
        """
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
        if len(matches) > 1:
            urls = ", ".join(doc.url for doc in matches)
            msg = (
                f"Document {filename!r} matches multiple entries in source state "
                f"{self.state_path}: {urls}"
            )
            raise DocumentNotInStateError(msg)
        return matches[0]


def _field_error(path: Path, field: str, reason: str) -> InstanceConfigError:
    return InstanceConfigError(f"{path}: field {field!r} {reason}")


def _require_non_empty_str(mapping: Mapping[str, Any], key: str, path: Path, field: str) -> str:
    if key not in mapping:
        raise _field_error(path, field, "is missing")
    value = mapping[key]
    if not isinstance(value, str) or not value.strip():
        raise _field_error(path, field, "must be a non-empty string")
    return value.strip()


def _optional_non_empty_str(
    mapping: Mapping[str, Any], key: str, path: Path, field: str
) -> str | None:
    if key not in mapping:
        return None
    value = mapping[key]
    if not isinstance(value, str) or not value.strip():
        raise _field_error(path, field, "must be a non-empty string")
    return value.strip()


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


def _read_toml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        msg = f"Configuration file not found: {path}"
        raise InstanceConfigError(msg)
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        msg = f"{path}: failed to parse TOML: {exc}"
        raise InstanceConfigError(msg) from exc
    if not isinstance(data, dict):
        msg = f"{path}: expected a TOML table at top level"
        raise InstanceConfigError(msg)
    return data


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        msg = f"State file not found: {path}"
        raise InstanceConfigError(msg)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        msg = f"{path}: failed to parse JSON: {exc}"
        raise InstanceConfigError(msg) from exc
    if not isinstance(data, dict):
        msg = f"{path}: expected a JSON object at top level"
        raise InstanceConfigError(msg)
    return data


def load_instance(instance_dir: Path) -> InstanceConfig:
    """Read and validate ``<instance_dir>/instance.toml``.

    Args:
        instance_dir: Path to the instance directory (for example ``instances/<name>``).

    Returns:
        The validated :class:`InstanceConfig`.

    Raises:
        InstanceConfigError: If ``instance.toml`` is missing or any required field
            is missing or invalid.
    """
    path = instance_dir / "instance.toml"
    raw = _read_toml(path)

    area_raw = raw.get("area")
    if not isinstance(area_raw, Mapping):
        raise _field_error(path, "area", "is missing or not a table")

    ars = _require_non_empty_str(area_raw, "ars", path, "area.ars")
    if not ARS_PATTERN.fullmatch(ars):
        raise _field_error(path, "area.ars", f"must be 12 digits, got {ars!r}")

    name = _require_non_empty_str(area_raw, "name", path, "area.name")
    level = _require_non_empty_str(area_raw, "level", path, "area.level")
    if level not in AREA_LEVELS:
        allowed = ", ".join(sorted(AREA_LEVELS))
        raise _field_error(path, "area.level", f"must be one of ({allowed}), got {level!r}")

    return InstanceConfig(root=instance_dir, area=AreaConfig(ars=ars, name=name, level=level))


def _resolve_source_toml(instance_dir: Path, source_id: str) -> Path:
    sources_dir = instance_dir / "sources"
    direct = sources_dir / f"{source_id}.toml"
    if direct.is_file():
        return direct
    if sources_dir.is_dir():
        for candidate in sorted(sources_dir.glob("*.toml")):
            try:
                parsed = tomllib.loads(candidate.read_text(encoding="utf-8"))
            except OSError, tomllib.TOMLDecodeError:
                continue
            if isinstance(parsed, dict) and parsed.get("id") == source_id:
                return candidate
    return direct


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
    if not source_id or not source_id.strip():
        msg = f"{instance_dir / 'sources'}: field 'source' must be a non-empty string"
        raise InstanceConfigError(msg)

    toml_path = _resolve_source_toml(instance_dir, source_id.strip())
    raw = _read_toml(toml_path)

    declared_id = _require_non_empty_str(raw, "id", toml_path, "id")
    address = _optional_non_empty_str(raw, "address", toml_path, "address")
    base = _optional_non_empty_str(raw, "base", toml_path, "base")
    resolved_address = address or base
    if resolved_address is None:
        raise _field_error(toml_path, "base", "is missing (provide 'address' or 'base')")

    title = _optional_non_empty_str(raw, "title", toml_path, "title") or declared_id
    publisher = _optional_non_empty_str(raw, "publisher", toml_path, "publisher")
    licence = _optional_non_empty_str(raw, "licence", toml_path, "licence")
    terms = _optional_non_empty_str(raw, "terms", toml_path, "terms")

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
        documents.append(
            StateDocument(url=url, title=doc_title, kind=kind, year=year, bytes=doc_bytes)
        )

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
    )
