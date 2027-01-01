"""Unattended rebuild pipeline chaining the installed dataset CLIs from data.

Reads every dataset's manifest (``dataset.toml``) via the ``malenter.datasets``
entry-point group without importing any application or reader package, and reads
every source's load list and default archive folders from the instance directory
(``instance.toml``, ``sources/*.toml`` and ``sources/*.state.json``) without
hardcoding any municipality, dataset name, document list, or second loader.
Chains the existing dataset CLIs in declared order, skips unknown or missing
datasets while reporting their source files and ending non-zero, stops at the
first failure of a known dataset naming the document and the single command that
repeats the step, supports ``--plan`` to print the steps without changing
anything, and ``--compare <release folder>`` to verify byte-for-byte identity
against an earlier release.
"""

from __future__ import annotations

import importlib
import re
import shlex
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal, Protocol, TextIO

from malenter.datasets import (
    DatasetEntry,
    DatasetRegistry,
    DatasetRegistryError,
    discover_datasets,
)
from malenter.datasets import (
    test_archive_env_keys as _dataset_test_archive_env_keys,
)
from malenter.instance import (
    InstanceConfigError,
    optional_non_empty_str,
    read_json,
    read_toml,
    require_non_empty_str,
)
from malenter.register import load_instance_datasets

DatasetId = str
StepKind = Literal["migrate", "register", "load", "release", "freeze", "proof"]

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_RELEASE_LABEL_RE = re.compile(r"^release\s+(\S+)\s+\(id\s+\d+\):", re.MULTILINE)
_VERSION_DIR_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\.(\d+)$")
_LABEL_PLACEHOLDER = "<label>"
_CATALOGUE_METADATA_FILES = frozenset({"manifest.yaml", "SHA256SUMS"})
_ARCHIVE_PYTEST_PLUGIN = "malenter._archive_plugin"


def test_archive_env_keys(
    registry: DatasetRegistry | None = None,
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """Return ``(ENV_VAR, candidate_keys)`` pairs declared by installed datasets."""
    return _dataset_test_archive_env_keys(registry)


class ArchiveError(ValueError):
    """Raised when an archive folder is missing or its files disagree with the instance list."""


class CompareError(ValueError):
    """Raised when a comparison baseline cannot be resolved or files differ."""


@dataclass(frozen=True)
class CommandResult:
    """Captured result of running one pipeline command."""

    returncode: int
    stdout: str = ""
    stderr: str = ""


class StepRunner(Protocol):
    """Callable executing one :class:`PipelineStep` (real subprocess or test stand-in)."""

    def __call__(self, step: PipelineStep) -> CommandResult: ...


@dataclass(frozen=True)
class LoadDocument:
    """One document scheduled to be loaded by an existing dataset CLI."""

    source_stem: str
    source_id: str
    dataset: DatasetId
    archive_key: str
    resolved_path: Path
    fetched_at: str
    order: int
    archive_path: str | None = None
    instance_path: str | None = None
    kind: str | None = None
    year: int | None = None
    expected_bytes: int | None = None

    @property
    def document_name(self) -> str:
        """Human-readable filename of the document."""
        return self.resolved_path.name


@dataclass(frozen=True)
class SkippedDocument:
    """One document left out of loading on purpose with its recorded reason."""

    source_stem: str
    archive_key: str
    skip_reason: str
    archive_path: str | None = None
    resolved_path: Path | None = None


@dataclass(frozen=True)
class SkippedDatasetSource:
    """One source file skipped because its dataset is unknown or its package is missing."""

    dataset: DatasetId
    toml_path: Path
    reason: str
    archive_key: str | None = None
    accounted_paths: tuple[Path, ...] = ()
    unlisted_check_exempt: bool = False


@dataclass(frozen=True)
class SourceLoadSpec:
    """Validated load specification for one ``sources/<stem>.toml`` file."""

    stem: str
    source_id: str
    dataset: DatasetId
    archive_key: str
    order: int
    toml_path: Path
    state_path: Path | None
    documents: tuple[LoadDocument, ...]
    skipped: tuple[SkippedDocument, ...]


@dataclass(frozen=True)
class PipelineStep:
    """One executable step in the rebuild chain."""

    name: str
    kind: StepKind
    command: tuple[str, ...]
    repeat_command: tuple[str, ...]
    dataset: DatasetId | None = None
    document_name: str | None = None
    archive_dir: Path | None = None

    def format_repeat(self) -> str:
        """Render the single shell-quoted command that repeats this step."""
        return shlex.join(self.repeat_command)

    def with_label(self, label: str) -> PipelineStep:
        """Replace the ``<label>`` placeholder in command and repeat command."""
        return replace(
            self,
            command=tuple(arg.replace(_LABEL_PLACEHOLDER, label) for arg in self.command),
            repeat_command=tuple(
                arg.replace(_LABEL_PLACEHOLDER, label) for arg in self.repeat_command
            ),
        )


class PipelineFailure(RuntimeError):
    """Raised when a pipeline step exits non-zero; names document and repeat command."""

    def __init__(self, step: PipelineStep, result: CommandResult) -> None:
        self.step = step
        self.result = result
        target = f" (document: {step.document_name})" if step.document_name else ""
        detail = result.stderr.strip() or result.stdout.strip()
        lines = [
            f"step {step.name!r} failed with exit code {result.returncode}{target}",
        ]
        if detail:
            lines.append(detail)
        lines.append(f"Repeat with: {step.format_repeat()}")
        super().__init__("\n".join(lines))


@dataclass(frozen=True)
class ByteDifference:
    """First byte-level difference between two files."""

    byte_offset: int
    line_no: int
    baseline_size: int
    current_size: int
    baseline_line: str
    current_line: str


@dataclass(frozen=True)
class FileComparison:
    """Byte-by-byte comparison outcome for one released CSV file."""

    dataset: DatasetId
    filename: str
    baseline_path: Path
    current_path: Path
    identical: bool
    size_bytes: int
    difference: ByteDifference | None = None


@dataclass(frozen=True)
class PipelineRunResult:
    """Outcome of a pipeline run (or ``--plan`` dry run)."""

    steps: tuple[PipelineStep, ...]
    executed: tuple[PipelineStep, ...]
    release_labels: Mapping[DatasetId, str]
    release_dirs: Mapping[DatasetId, Path]
    comparisons: tuple[FileComparison, ...] = ()
    skipped_datasets: tuple[SkippedDatasetSource, ...] = ()

    @property
    def comparisons_passed(self) -> bool:
        """Return whether every compared file matched byte by byte."""
        return all(item.identical for item in self.comparisons)


def _require_positive_int(mapping: Mapping[str, Any], key: str, path: Path, field: str) -> int:
    value = mapping.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        msg = f"{path}: field {field!r} must be a positive integer, got {value!r}"
        raise InstanceConfigError(msg)
    return value


def _validate_fetched_at(value: str, path: Path, field: str) -> str:
    try:
        if _ISO_DATE_RE.fullmatch(value):
            date.fromisoformat(value)
        else:
            datetime.fromisoformat(value)
    except ValueError as exc:
        msg = f"{path}: field {field!r} is not a valid ISO 8601 date or time: {value!r}"
        raise InstanceConfigError(msg) from exc
    return value


def _resolve_relative_path(base: Path, raw_rel: str, path: Path, field: str) -> Path:
    rel = Path(raw_rel)
    if rel.is_absolute() or ".." in rel.parts:
        msg = f"{path}: field {field!r} must be a relative path inside its root, got {raw_rel!r}"
        raise InstanceConfigError(msg)
    return base / rel


def load_instance_archives(instance_dir: Path) -> dict[str, Path]:
    """Read default archive directories from ``<instance_dir>/instance.toml`` ``[archives]``."""
    toml_path = instance_dir / "instance.toml"
    raw = read_toml(toml_path)
    archives_raw = raw.get("archives")
    if not isinstance(archives_raw, Mapping) or not archives_raw:
        msg = f"{toml_path}: section '[archives]' is missing or empty"
        raise InstanceConfigError(msg)
    archives: dict[str, Path] = {}
    for key, value in archives_raw.items():
        if not isinstance(key, str) or not key.strip():
            msg = f"{toml_path}: '[archives]' keys must be non-empty strings"
            raise InstanceConfigError(msg)
        if not isinstance(value, str) or not value.strip():
            msg = f"{toml_path}: field 'archives.{key}' must be a non-empty path string"
            raise InstanceConfigError(msg)
        archives[key.strip()] = Path(value.strip()).expanduser()
    return archives


def resolve_archives(
    defaults: Mapping[str, Path],
    *,
    archive_root: Path | None = None,
    overrides: Mapping[str, Path] | None = None,
) -> dict[str, Path]:
    """Apply optional ``--archive-root`` rebasing and per-key ``--archive KEY=PATH`` overrides."""
    resolved: dict[str, Path] = dict(defaults)
    if archive_root is not None:
        new_root = archive_root.expanduser()
        old_root = defaults.get("datasets")
        for key, path in list(resolved.items()):
            if key == "datasets":
                resolved[key] = new_root
            elif old_root is not None:
                try:
                    rel = path.relative_to(old_root)
                except ValueError:
                    continue
                resolved[key] = new_root / rel
    if overrides:
        unknown = sorted(key for key in overrides if key not in resolved)
        if unknown:
            valid = ", ".join(sorted(resolved))
            listed = ", ".join(unknown)
            msg = (
                f"Unknown --archive key(s): {listed} "
                f"(declared in instance.toml [archives]: {valid})"
            )
            raise InstanceConfigError(msg)
        for key, path in overrides.items():
            resolved[key] = path.expanduser()
    return resolved


def parse_archive_overrides(items: Sequence[str]) -> dict[str, Path]:
    """Parse repeatable ``KEY=PATH`` archive override CLI arguments."""
    overrides: dict[str, Path] = {}
    for item in items:
        if "=" not in item:
            msg = f"Invalid --archive value {item!r}: expected KEY=PATH"
            raise InstanceConfigError(msg)
        key, raw_path = item.split("=", 1)
        key = key.strip()
        raw_path = raw_path.strip()
        if not key or not raw_path:
            msg = f"Invalid --archive value {item!r}: both KEY and PATH must be non-empty"
            raise InstanceConfigError(msg)
        overrides[key] = Path(raw_path).expanduser()
    return overrides


def _parse_state_documents(
    *,
    stem: str,
    source_id: str,
    dataset_entry: DatasetEntry,
    archive_key: str,
    archive_dir: Path,
    state_path: Path,
) -> tuple[tuple[LoadDocument, ...], tuple[SkippedDocument, ...]]:
    state_raw = read_json(state_path)
    state_source = require_non_empty_str(state_raw, "source", state_path, "source")
    if state_source != source_id:
        msg = (
            f"{state_path}: field 'source' is {state_source!r}, expected {source_id!r} "
            f"to match {stem}.toml"
        )
        raise InstanceConfigError(msg)
    docs_raw = state_raw.get("documents")
    if not isinstance(docs_raw, list):
        msg = f"{state_path}: field 'documents' must be a list"
        raise InstanceConfigError(msg)

    loaded: list[LoadDocument] = []
    skipped: list[SkippedDocument] = []
    seen_orders: set[int] = set()

    for idx, entry in enumerate(docs_raw):
        prefix = f"documents[{idx}]"
        if not isinstance(entry, Mapping):
            msg = f"{state_path}: {prefix} must be a JSON object"
            raise InstanceConfigError(msg)
        skip_reason = optional_non_empty_str(
            entry, "skip_reason", state_path, f"{prefix}.skip_reason"
        )
        archive_path = optional_non_empty_str(
            entry, "archive_path", state_path, f"{prefix}.archive_path"
        )
        fetched_at = optional_non_empty_str(entry, "fetched_at", state_path, f"{prefix}.fetched_at")
        raw_order = entry.get("order")

        if skip_reason is not None:
            if fetched_at is not None or raw_order is not None:
                msg = (
                    f"{state_path}: {prefix} sets 'skip_reason' and cannot also set "
                    "'fetched_at' or 'order'"
                )
                raise InstanceConfigError(msg)
            resolved = (
                _resolve_relative_path(
                    archive_dir, archive_path, state_path, f"{prefix}.archive_path"
                )
                if archive_path is not None
                else None
            )
            skipped.append(
                SkippedDocument(
                    source_stem=stem,
                    archive_key=archive_key,
                    archive_path=archive_path,
                    resolved_path=resolved,
                    skip_reason=skip_reason,
                )
            )
            continue

        if archive_path is None or fetched_at is None or raw_order is None:
            url = entry.get("url", f"index {idx}")
            msg = (
                f"{state_path}: {prefix} ({url}) must declare 'archive_path', 'fetched_at' and "
                "'order' to load, or 'skip_reason' to leave out on purpose"
            )
            raise InstanceConfigError(msg)

        order = _require_positive_int(entry, "order", state_path, f"{prefix}.order")
        if order in seen_orders:
            msg = f"{state_path}: duplicate load order {order} at {prefix}"
            raise InstanceConfigError(msg)
        seen_orders.add(order)

        _validate_fetched_at(fetched_at, state_path, f"{prefix}.fetched_at")

        if dataset_entry.source.has_year_flag:
            kind: str | None = require_non_empty_str(entry, "kind", state_path, f"{prefix}.kind")
            try:
                dataset_entry.source.resolve_year_flag(
                    kind, path=state_path, field=f"{prefix}.kind"
                )
            except DatasetRegistryError as exc:
                raise InstanceConfigError(str(exc)) from exc
        else:
            kind = optional_non_empty_str(entry, "kind", state_path, f"{prefix}.kind")

        year: int | None = None
        if dataset_entry.source.require_year or ("year" in entry and entry["year"] is not None):
            year = _require_positive_int(entry, "year", state_path, f"{prefix}.year")

        raw_bytes = entry.get("bytes")
        expected_bytes: int | None = None
        if raw_bytes is not None:
            if isinstance(raw_bytes, bool) or not isinstance(raw_bytes, int) or raw_bytes < 0:
                msg = (
                    f"{state_path}: field '{prefix}.bytes' must be a non-negative integer, "
                    f"got {raw_bytes!r}"
                )
                raise InstanceConfigError(msg)
            expected_bytes = raw_bytes
        resolved_path = _resolve_relative_path(
            archive_dir, archive_path, state_path, f"{prefix}.archive_path"
        )
        loaded.append(
            LoadDocument(
                source_stem=stem,
                source_id=source_id,
                dataset=dataset_entry.id,
                archive_key=archive_key,
                archive_path=archive_path,
                resolved_path=resolved_path,
                fetched_at=fetched_at,
                order=order,
                kind=kind,
                year=year,
                expected_bytes=expected_bytes,
            )
        )

    loaded.sort(key=lambda doc: doc.order)
    return tuple(loaded), tuple(skipped)


def _parse_toml_documents(
    *,
    stem: str,
    source_id: str,
    dataset_entry: DatasetEntry,
    archive_key: str,
    archive_dir: Path,
    instance_dir: Path,
    toml_path: Path,
    load_section: Mapping[str, Any],
) -> tuple[tuple[LoadDocument, ...], tuple[SkippedDocument, ...]]:
    raw_docs = load_section.get("documents")
    if not isinstance(raw_docs, list) or not raw_docs:
        msg = f"{toml_path}: '[[load.documents]]' must be a non-empty list of tables"
        raise InstanceConfigError(msg)

    loaded: list[LoadDocument] = []
    skipped: list[SkippedDocument] = []
    seen_orders: set[int] = set()

    for idx, entry in enumerate(raw_docs):
        prefix = f"load.documents[{idx}]"
        if not isinstance(entry, Mapping):
            msg = f"{toml_path}: {prefix} must be a table"
            raise InstanceConfigError(msg)
        skip_reason = optional_non_empty_str(
            entry, "skip_reason", toml_path, f"{prefix}.skip_reason"
        )
        archive_path = optional_non_empty_str(entry, "path", toml_path, f"{prefix}.path")
        instance_path = optional_non_empty_str(
            entry, "instance_path", toml_path, f"{prefix}.instance_path"
        )
        fetched_at = optional_non_empty_str(entry, "fetched_at", toml_path, f"{prefix}.fetched_at")
        raw_order = entry.get("order")

        if skip_reason is not None:
            if fetched_at is not None or raw_order is not None or instance_path is not None:
                msg = (
                    f"{toml_path}: {prefix} sets 'skip_reason' and cannot also set "
                    "'fetched_at', 'order' or 'instance_path'"
                )
                raise InstanceConfigError(msg)
            if archive_path is None:
                msg = f"{toml_path}: {prefix} with 'skip_reason' must declare 'path'"
                raise InstanceConfigError(msg)
            resolved = _resolve_relative_path(
                archive_dir, archive_path, toml_path, f"{prefix}.path"
            )
            skipped.append(
                SkippedDocument(
                    source_stem=stem,
                    archive_key=archive_key,
                    archive_path=archive_path,
                    resolved_path=resolved,
                    skip_reason=skip_reason,
                )
            )
            continue

        if (archive_path is None) == (instance_path is None):
            msg = (
                f"{toml_path}: {prefix} must set exactly one of 'path' (in archive) "
                "or 'instance_path' (in instance directory)"
            )
            raise InstanceConfigError(msg)
        if fetched_at is None:
            msg = f"{toml_path}: {prefix} is missing required 'fetched_at'"
            raise InstanceConfigError(msg)
        _validate_fetched_at(fetched_at, toml_path, f"{prefix}.fetched_at")

        if raw_order is None:
            order = idx + 1
        else:
            order = _require_positive_int(entry, "order", toml_path, f"{prefix}.order")
        if order in seen_orders:
            msg = f"{toml_path}: duplicate load order {order} at {prefix}"
            raise InstanceConfigError(msg)
        seen_orders.add(order)

        if archive_path is not None:
            resolved_path = _resolve_relative_path(
                archive_dir, archive_path, toml_path, f"{prefix}.path"
            )
        else:
            assert instance_path is not None
            resolved_path = _resolve_relative_path(
                instance_dir, instance_path, toml_path, f"{prefix}.instance_path"
            )

        kind = optional_non_empty_str(entry, "kind", toml_path, f"{prefix}.kind")
        if dataset_entry.source.has_year_flag:
            try:
                dataset_entry.source.resolve_year_flag(kind, path=toml_path, field=f"{prefix}.kind")
            except DatasetRegistryError as exc:
                raise InstanceConfigError(str(exc)) from exc

        year: int | None = None
        if "year" in entry and entry["year"] is not None:
            year = _require_positive_int(entry, "year", toml_path, f"{prefix}.year")
        if dataset_entry.source.require_year and year is None:
            msg = f"{toml_path}: {prefix} requires 'year' for dataset {dataset_entry.id!r}"
            raise InstanceConfigError(msg)

        loaded.append(
            LoadDocument(
                source_stem=stem,
                source_id=source_id,
                dataset=dataset_entry.id,
                archive_key=archive_key,
                archive_path=archive_path,
                instance_path=instance_path,
                resolved_path=resolved_path,
                fetched_at=fetched_at,
                order=order,
                kind=kind,
                year=year,
            )
        )

    loaded.sort(key=lambda doc: doc.order)
    return tuple(loaded), tuple(skipped)


def _inspect_skipped_source_archive(
    raw: Mapping[str, Any],
    toml_path: Path,
    archives: Mapping[str, Path],
) -> tuple[str | None, tuple[Path, ...], bool]:
    """Best-effort read of archive paths listed by a skipped source without validating its schema."""
    load_section = raw.get("load")
    if not isinstance(load_section, Mapping):
        return None, (), False
    raw_key = load_section.get("archive")
    if not isinstance(raw_key, str) or not raw_key.strip():
        return None, (), False
    archive_key = raw_key.strip()
    if archive_key not in archives:
        return archive_key, (), False
    archive_dir = archives[archive_key]

    def _safe_rel(raw_rel: object) -> Path | None:
        if not isinstance(raw_rel, str) or not raw_rel.strip():
            return None
        rel = Path(raw_rel.strip())
        if rel.is_absolute() or ".." in rel.parts:
            return None
        return archive_dir / rel

    if load_section.get("from_state") is True:
        state_path = toml_path.with_name(f"{toml_path.stem}.state.json")
        try:
            state_raw = read_json(state_path)
        except InstanceConfigError:
            return archive_key, (), True
        docs_raw = state_raw.get("documents")
        if not isinstance(docs_raw, list):
            return archive_key, (), True
        paths = [
            resolved
            for entry in docs_raw
            if isinstance(entry, Mapping)
            and (resolved := _safe_rel(entry.get("archive_path"))) is not None
        ]
        return archive_key, tuple(paths), False

    docs_raw = load_section.get("documents")
    if isinstance(docs_raw, list) and docs_raw:
        paths = [
            resolved
            for entry in docs_raw
            if isinstance(entry, Mapping) and (resolved := _safe_rel(entry.get("path"))) is not None
        ]
        return archive_key, tuple(paths), False

    return archive_key, (), True


def _load_provider_sources(
    entry: DatasetEntry,
    instance_dir: Path,
    archives: Mapping[str, Path],
) -> tuple[SourceLoadSpec, ...]:
    provider_spec = entry.source.sources_provider
    if provider_spec is None:
        return ()
    module_name, _, attr_name = provider_spec.partition(":")
    module = importlib.import_module(module_name)
    provider = getattr(module, attr_name)
    return tuple(provider(instance_dir, archives, entry))


def collect_pipeline_sources(
    instance_dir: Path,
    archives: Mapping[str, Path],
    *,
    registry: DatasetRegistry | None = None,
) -> tuple[tuple[SourceLoadSpec, ...], tuple[SkippedDatasetSource, ...]]:
    """Read and validate every ``sources/*.toml`` file and dataset provider source."""
    reg = registry if registry is not None else discover_datasets()
    sources_dir = instance_dir / "sources"
    toml_files = sorted(sources_dir.glob("*.toml")) if sources_dir.is_dir() else []

    specs: list[SourceLoadSpec] = []
    skipped_datasets: list[SkippedDatasetSource] = []
    seen_source_orders: dict[int, Path] = {}

    for toml_path in toml_files:
        raw = read_toml(toml_path)
        source_id = require_non_empty_str(raw, "id", toml_path, "id")
        raw_dataset = require_non_empty_str(raw, "dataset", toml_path, "dataset")
        dataset_entry = reg.get(raw_dataset)
        if dataset_entry is None:
            skip_archive_key, accounted_paths, exempt = _inspect_skipped_source_archive(
                raw, toml_path, archives
            )
            skipped_datasets.append(
                SkippedDatasetSource(
                    dataset=raw_dataset,
                    toml_path=toml_path,
                    reason=(f"dataset {raw_dataset!r} is unknown or its package is not installed"),
                    archive_key=skip_archive_key,
                    accounted_paths=accounted_paths,
                    unlisted_check_exempt=exempt,
                )
            )
            continue

        if dataset_entry.source.sources_provider is not None:
            # This dataset resolves its shared and instance publisher specs via its provider.
            continue

        load_section = raw.get("load")
        if not isinstance(load_section, Mapping):
            msg = f"{toml_path}: section '[load]' is missing or not a table"
            raise InstanceConfigError(msg)

        archive_key = require_non_empty_str(load_section, "archive", toml_path, "load.archive")
        if archive_key not in archives:
            msg = (
                f"{toml_path}: load.archive {archive_key!r} is not declared in "
                f"{instance_dir / 'instance.toml'} [archives] or --archive"
            )
            raise InstanceConfigError(msg)
        archive_dir = archives[archive_key]

        order = _require_positive_int(load_section, "order", toml_path, "load.order")
        if order in seen_source_orders:
            msg = (
                f"{toml_path}: duplicate load.order {order} "
                f"(already used by {seen_source_orders[order].name})"
            )
            raise InstanceConfigError(msg)
        seen_source_orders[order] = toml_path

        raw_from_state = load_section.get("from_state", False)
        if not isinstance(raw_from_state, bool):
            msg = f"{toml_path}: field 'load.from_state' must be a boolean"
            raise InstanceConfigError(msg)

        stem = toml_path.stem
        state_path: Path | None = None
        if raw_from_state:
            state_path = toml_path.with_name(f"{stem}.state.json")
            loaded, skipped = _parse_state_documents(
                stem=stem,
                source_id=source_id,
                dataset_entry=dataset_entry,
                archive_key=archive_key,
                archive_dir=archive_dir,
                state_path=state_path,
            )
        else:
            loaded, skipped = _parse_toml_documents(
                stem=stem,
                source_id=source_id,
                dataset_entry=dataset_entry,
                archive_key=archive_key,
                archive_dir=archive_dir,
                instance_dir=instance_dir,
                toml_path=toml_path,
                load_section=load_section,
            )

        specs.append(
            SourceLoadSpec(
                stem=stem,
                source_id=source_id,
                dataset=dataset_entry.id,
                archive_key=archive_key,
                order=order,
                toml_path=toml_path,
                state_path=state_path,
                documents=loaded,
                skipped=skipped,
            )
        )

    for dataset_entry in reg.entries:
        if dataset_entry.source.sources_provider is None:
            continue
        for provider_spec in _load_provider_sources(dataset_entry, instance_dir, archives):
            if provider_spec.order in seen_source_orders:
                msg = (
                    f"{provider_spec.toml_path}: duplicate load.order {provider_spec.order} "
                    f"(already used by {seen_source_orders[provider_spec.order].name})"
                )
                raise InstanceConfigError(msg)
            seen_source_orders[provider_spec.order] = provider_spec.toml_path
            specs.append(provider_spec)

    if not specs and not skipped_datasets:
        if not sources_dir.is_dir():
            msg = f"Sources directory not found: {sources_dir}"
            raise InstanceConfigError(msg)
        msg = f"No source TOML files found under {sources_dir}"
        raise InstanceConfigError(msg)

    specs.sort(key=lambda spec: spec.order)
    return tuple(specs), tuple(skipped_datasets)


def load_pipeline_sources(
    instance_dir: Path,
    archives: Mapping[str, Path],
    *,
    registry: DatasetRegistry | None = None,
) -> tuple[SourceLoadSpec, ...]:
    """Read and validate every known ``sources/*.toml`` load specification in ``instance_dir``."""
    specs, _skipped = collect_pipeline_sources(instance_dir, archives, registry=registry)
    return specs


def _archive_data_files(archive_dir: Path) -> list[Path]:
    """Return all archived data files below ``archive_dir``, ignoring catalogue metadata."""
    found: list[Path] = []
    for path in sorted(archive_dir.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(archive_dir)
        if any(part.startswith(".") for part in rel.parts):
            continue
        if len(rel.parts) == 1 and rel.name in _CATALOGUE_METADATA_FILES:
            continue
        found.append(path)
    return found


def validate_archives(
    sources: Sequence[SourceLoadSpec],
    archives: Mapping[str, Path],
    *,
    skipped_datasets: Sequence[SkippedDatasetSource] = (),
) -> None:
    """Verify archive completeness in both directions before any command runs.

    Raises :class:`ArchiveError` if:
    - a referenced archive directory is missing;
    - any listed document (loaded or skipped with an archive path) is absent from disk;
    - any archived file on disk is absent from the instance's source lists.

    A skipped entry may name a folder; it then accounts for every file below it.
    """
    missing_dirs: list[str] = []
    checked_keys: set[str] = set()
    for spec in sources:
        if not spec.documents and spec.archive_key not in archives:
            continue
        if spec.archive_key in checked_keys:
            continue
        checked_keys.add(spec.archive_key)
        archive_dir = archives[spec.archive_key]
        if not archive_dir.is_dir():
            missing_dirs.append(f"{spec.archive_key}: {archive_dir}")
    if missing_dirs:
        msg = "Missing archive folder(s):\n  " + "\n  ".join(missing_dirs)
        raise ArchiveError(msg)

    missing_files: list[str] = []
    size_mismatches: list[str] = []
    accounted_by_dir: dict[Path, set[Path]] = {}
    sources_by_dir: dict[Path, list[str]] = {}

    for spec in sources:
        if not spec.documents and spec.archive_key not in archives:
            continue
        archive_root = archives[spec.archive_key].resolve()
        accounted_by_dir.setdefault(archive_root, set())
        list_name = spec.state_path.name if spec.state_path is not None else spec.toml_path.name
        sources_by_dir.setdefault(archive_root, [])
        if list_name not in sources_by_dir[archive_root]:
            sources_by_dir[archive_root].append(list_name)

        for doc in spec.documents:
            if not doc.resolved_path.is_file():
                missing_files.append(
                    f"{spec.stem}: listed document absent from archive: {doc.resolved_path}"
                )
            else:
                if doc.expected_bytes is not None:
                    actual_size = doc.resolved_path.stat().st_size
                    if actual_size != doc.expected_bytes:
                        size_mismatches.append(
                            f"{spec.stem}: {doc.resolved_path} is {actual_size} bytes on disk, "
                            f"but state records {doc.expected_bytes} bytes"
                        )
                if doc.archive_path is not None:
                    accounted_by_dir[archive_root].add(doc.resolved_path.resolve())

        for skip in spec.skipped:
            if skip.resolved_path is None:
                continue
            if skip.resolved_path.is_dir():
                # A folder left out as a whole, such as a draft nobody adopted.
                accounted_by_dir[archive_root].update(
                    path.resolve() for path in _archive_data_files(skip.resolved_path)
                )
            elif not skip.resolved_path.is_file():
                missing_files.append(
                    f"{spec.stem}: listed skipped document absent from archive: {skip.resolved_path}"
                )
            else:
                accounted_by_dir[archive_root].add(skip.resolved_path.resolve())

    if missing_files:
        msg = "Listed document(s) absent from archive:\n  " + "\n  ".join(missing_files)
        raise ArchiveError(msg)

    if size_mismatches:
        msg = "Archived file size disagrees with source state:\n  " + "\n  ".join(size_mismatches)
        raise ArchiveError(msg)

    exempt_unlisted_dirs: set[Path] = set()
    for skipped_ds in skipped_datasets:
        if skipped_ds.archive_key is None or skipped_ds.archive_key not in archives:
            continue
        shared_root = archives[skipped_ds.archive_key].resolve()
        if shared_root not in accounted_by_dir:
            continue
        if skipped_ds.unlisted_check_exempt:
            exempt_unlisted_dirs.add(shared_root)
            continue
        for skipped_path in skipped_ds.accounted_paths:
            accounted_by_dir[shared_root].add(skipped_path.resolve())
        if skipped_ds.toml_path.name not in sources_by_dir[shared_root]:
            sources_by_dir[shared_root].append(skipped_ds.toml_path.name)

    unlisted_files: list[str] = []
    for archive_root, accounted in sorted(accounted_by_dir.items()):
        if archive_root in exempt_unlisted_dirs:
            continue
        source_names = ", ".join(sources_by_dir[archive_root])
        for disk_file in _archive_data_files(archive_root):
            if disk_file.resolve() not in accounted:
                rel = disk_file.relative_to(archive_root)
                unlisted_files.append(f"{rel} (in {archive_root}; not listed in {source_names})")

    if unlisted_files:
        msg = (
            "Archived document(s) absent from the instance list "
            "(add each to load or with skip_reason):\n  " + "\n  ".join(unlisted_files)
        )
        raise ArchiveError(msg)


def build_steps(
    instance_dir: Path,
    sources: Sequence[SourceLoadSpec],
    archives: Mapping[str, Path],
    *,
    out_dir: Path,
    released_by: str,
    note: str | None = None,
    python_executable: str | None = None,
    datasets: Sequence[DatasetId] | None = None,
    registry: DatasetRegistry | None = None,
) -> tuple[PipelineStep, ...]:
    """Build the ordered chain of existing commands for one full rebuild."""
    reg = registry if registry is not None else discover_datasets()
    py = python_executable or sys.executable
    inst_str = str(instance_dir)
    out_str = str(out_dir)

    if not sources:
        return ()

    dataset_archive_dirs: dict[DatasetId, Path] = {}
    loaded_datasets: set[DatasetId] = set()
    load_steps: list[PipelineStep] = []

    for spec in sources:
        entry = reg.require(spec.dataset)
        if spec.archive_key in archives and spec.dataset not in dataset_archive_dirs:
            dataset_archive_dirs[spec.dataset] = archives[spec.archive_key]
        for doc in spec.documents:
            loaded_datasets.add(spec.dataset)
            values: dict[str, str] = {
                "instance": inst_str,
                "source": spec.stem,
                "fetched_at": doc.fetched_at,
                "file": str(doc.resolved_path),
            }
            if entry.source.require_year:
                assert doc.year is not None
                values["year"] = str(doc.year)
            if entry.source.has_year_flag:
                values["year_flag"] = entry.source.resolve_year_flag(
                    doc.kind,
                    path=spec.state_path or spec.toml_path,
                    field="kind",
                )
            load_steps.append(
                PipelineStep(
                    name=f"load:{spec.stem}:{doc.document_name}",
                    kind="load",
                    dataset=entry.id,
                    document_name=doc.document_name,
                    command=entry.load.build_command(py, values),
                    repeat_command=entry.load.build_repeat_command(entry.id, values),
                )
            )

    if datasets is None:
        configured = {ds.id for ds in load_instance_datasets(instance_dir)}
        unregistered = sorted(set(loaded_datasets) - configured)
        if unregistered:
            msg = (
                f"{instance_dir / 'instance.toml'}: sources load {', '.join(unregistered)}, but no "
                "[datasets.<id>] entry registers it, so it would never be released"
            )
            raise InstanceConfigError(msg)
        active_datasets = tuple(entry.id for entry in reg.entries if entry.id in loaded_datasets)
    else:
        active_datasets = tuple(ds for ds in datasets if ds in loaded_datasets)

    steps: list[PipelineStep] = [
        PipelineStep(
            name="db-migrate",
            kind="migrate",
            command=(py, "-m", "malenter", "db", "upgrade"),
            repeat_command=("just", "db-migrate"),
        ),
    ]

    register_entries = [
        entry for ds_id in active_datasets if (entry := reg.require(ds_id)).register is not None
    ]
    has_unregistered_peer = any(reg.require(ds_id).register is None for ds_id in active_datasets)
    covered_by_all = any(
        entry.register is not None and entry.register.registers_all for entry in register_entries
    )
    needs_core_register = has_unregistered_peer and not covered_by_all
    total_register_steps = len(register_entries) + (1 if needs_core_register else 0)
    if needs_core_register:
        steps.append(
            PipelineStep(
                name="register",
                kind="register",
                command=(py, "-m", "malenter.register", "--instance", inst_str),
                repeat_command=("just", "dataset-register", "--instance", inst_str),
            )
        )
    for entry in register_entries:
        assert entry.register is not None
        reg_values = {"instance": inst_str}
        single_register = total_register_steps == 1
        steps.append(
            PipelineStep(
                name="register" if single_register else f"register:{entry.id}",
                kind="register",
                dataset=None if single_register else entry.id,
                command=entry.register.build_command(py, reg_values),
                repeat_command=entry.register.build_repeat_command(entry.id, reg_values),
            )
        )

    steps.extend(load_steps)

    for dataset_id in active_datasets:
        entry = reg.require(dataset_id)
        if entry.release is None:
            continue
        rel_values: dict[str, str] = {
            "instance": inst_str,
            "out": out_str,
            "released_by": released_by,
        }
        include_note = bool(note)
        if note:
            rel_values["note"] = note
        steps.append(
            PipelineStep(
                name=f"release:{entry.id}",
                kind="release",
                dataset=entry.id,
                command=entry.release.build_command(py, rel_values, include_note=include_note),
                repeat_command=entry.release.build_repeat_command(
                    entry.id, rel_values, include_note=include_note
                ),
            )
        )

        release_dir = str(out_dir / entry.id / _LABEL_PLACEHOLDER)
        api_out = str(out_dir / entry.id / _LABEL_PLACEHOLDER / "api")
        if entry.freeze is not None:
            freeze_values = {
                "instance": inst_str,
                "out": out_str,
                "release": _LABEL_PLACEHOLDER,
                "release_dir": release_dir,
                "api_out": api_out,
            }
            steps.append(
                PipelineStep(
                    name=f"freeze:{entry.id}",
                    kind="freeze",
                    dataset=entry.id,
                    command=entry.freeze.build_command(py, freeze_values),
                    repeat_command=entry.freeze.build_repeat_command(entry.id, freeze_values),
                )
            )

        if entry.proof is not None:
            archive_dir = dataset_archive_dirs[entry.id]
            report_path = str(out_dir / entry.id / f"{_LABEL_PLACEHOLDER}-proof.md")
            proof_values = {
                "instance": inst_str,
                "out": out_str,
                "release": _LABEL_PLACEHOLDER,
                "release_dir": release_dir,
                "archive": str(archive_dir),
                "report": report_path,
            }
            steps.append(
                PipelineStep(
                    name=f"proof:{entry.id}",
                    kind="proof",
                    dataset=entry.id,
                    archive_dir=archive_dir,
                    command=entry.proof.build_command(py, proof_values),
                    repeat_command=entry.proof.build_repeat_command(entry.id, proof_values),
                )
            )

    return tuple(steps)


def subprocess_runner(step: PipelineStep) -> CommandResult:
    """Execute one pipeline step in a child process inheriting the environment."""
    proc = subprocess.run(
        step.command,
        capture_output=True,
        text=True,
        check=False,
    )
    return CommandResult(returncode=proc.returncode, stdout=proc.stdout, stderr=proc.stderr)


def _list_subdirs(path: Path) -> set[str]:
    if not path.is_dir():
        return set()
    return {child.name for child in path.iterdir() if child.is_dir()}


def _detect_release_label(
    stdout: str,
    dataset_out_dir: Path,
    before_dirs: set[str],
) -> str:
    match = _RELEASE_LABEL_RE.search(stdout)
    if match is not None:
        return match.group(1)
    created = sorted(_list_subdirs(dataset_out_dir) - before_dirs)
    if len(created) == 1:
        return created[0]
    msg = (
        f"Could not determine release label from output or newly created folder under "
        f"{dataset_out_dir}"
    )
    raise RuntimeError(msg)


def _version_sort_key(name: str) -> tuple[str, int] | None:
    match = _VERSION_DIR_RE.fullmatch(name)
    if match is None:
        return None
    return (match.group(1), int(match.group(2)))


def _resolve_baseline_dir_for_dataset(
    compare_root: Path,
    entry: DatasetEntry,
    *,
    exclude_dir: Path | None = None,
) -> Path | None:
    """Resolve the baseline release folder for ``entry`` inside ``compare_root``."""
    if entry.compare is None:
        return None
    required_files = entry.compare.required
    if all((compare_root / fname).is_file() for fname in required_files):
        return compare_root

    ds_dir = compare_root / entry.id
    if not ds_dir.is_dir():
        return None

    if all((ds_dir / fname).is_file() for fname in required_files):
        return ds_dir

    excluded = exclude_dir.resolve() if exclude_dir is not None else None
    candidates: list[tuple[tuple[str, int], Path]] = []
    for child in ds_dir.iterdir():
        if not child.is_dir():
            continue
        if excluded is not None and child.resolve() == excluded:
            continue
        sort_key = _version_sort_key(child.name)
        if sort_key is not None and all((child / fname).is_file() for fname in required_files):
            candidates.append((sort_key, child))
    if not candidates:
        return None
    candidates.sort(key=lambda pair: pair[0])
    return candidates[-1][1]


def _matching_single_dataset(folder: Path, registry: DatasetRegistry) -> DatasetId | None:
    """Return the unique dataset whose required CSV files sit directly in ``folder``, or None."""
    matched = [
        entry.id
        for entry in registry.entries
        if entry.compare is not None
        and all((folder / fname).is_file() for fname in entry.compare.required)
    ]
    if len(matched) == 1:
        return matched[0]
    return None


def parse_compare_specs(
    items: Sequence[str],
    *,
    registry: DatasetRegistry | None = None,
) -> tuple[tuple[Path, ...], dict[DatasetId, Path]]:
    """Parse ``--compare`` arguments (release folders/roots or ``dataset=folder`` pairs)."""
    reg = registry if registry is not None else discover_datasets()
    roots: list[Path] = []
    per_dataset: dict[DatasetId, Path] = {}
    for item in items:
        if "=" in item:
            key, raw_path = item.split("=", 1)
            key = key.strip()
            raw_path = raw_path.strip()
            if reg.get(key) is None or not raw_path:
                allowed = ", ".join(reg.ids())
                msg = f"Invalid --compare value {item!r}: expected <dir> or ({allowed})=<dir>"
                raise CompareError(msg)
            if key in per_dataset:
                msg = f"Duplicate --compare baseline for dataset {key!r}"
                raise CompareError(msg)
            per_dataset[key] = Path(raw_path).expanduser()
        else:
            roots.append(Path(item).expanduser())
    return tuple(roots), per_dataset


def resolve_compare_targets(
    compare_items: Sequence[str],
    datasets: Sequence[DatasetId],
    *,
    current_release_dirs: Mapping[DatasetId, Path] | None = None,
    registry: DatasetRegistry | None = None,
) -> dict[DatasetId, Path]:
    """Resolve and validate baseline release folders for every compared dataset."""
    reg = registry if registry is not None else discover_datasets()
    roots, explicit = parse_compare_specs(compare_items, registry=reg)
    for ds_key, path in explicit.items():
        if ds_key not in datasets:
            msg = f"Comparison baseline given for {ds_key!r}, which this run does not release"
            raise CompareError(msg)
        if not path.is_dir():
            msg = f"Comparison baseline folder for {ds_key!r} does not exist: {path}"
            raise CompareError(msg)
        entry = reg.require(ds_key)
        if entry.compare is None:
            msg = f"Comparison baseline given for {ds_key!r}, which declares no compare files"
            raise CompareError(msg)
        for fname in entry.compare.required:
            if not (path / fname).is_file():
                msg = (
                    f"Comparison baseline folder for {ds_key!r} is missing required file "
                    f"{fname!r}: {path}"
                )
                raise CompareError(msg)

    direct: dict[DatasetId, Path] = {}
    release_roots: list[Path] = []
    for root in roots:
        if not root.is_dir():
            msg = f"Comparison release folder does not exist: {root}"
            raise CompareError(msg)
        single_ds = _matching_single_dataset(root, reg)
        if single_ds is not None:
            if single_ds in explicit or single_ds in direct:
                msg = f"Duplicate --compare baseline for dataset {single_ds!r}: {root}"
                raise CompareError(msg)
            direct[single_ds] = root
        else:
            release_roots.append(root)

    targets: dict[DatasetId, Path] = {}
    missing_for_roots: list[DatasetId] = []
    for dataset in datasets:
        if dataset in explicit:
            targets[dataset] = explicit[dataset]
            continue
        if dataset in direct:
            targets[dataset] = direct[dataset]
            continue
        if not release_roots:
            continue
        entry = reg.require(dataset)
        exclude = current_release_dirs.get(dataset) if current_release_dirs else None
        resolved_hits = [
            hit
            for root in release_roots
            if (hit := _resolve_baseline_dir_for_dataset(root, entry, exclude_dir=exclude))
            is not None
        ]
        if len(resolved_hits) > 1:
            joined_hits = ", ".join(str(p) for p in resolved_hits)
            msg = f"Duplicate --compare baseline for dataset {dataset!r}: {joined_hits}"
            raise CompareError(msg)
        if len(resolved_hits) == 1:
            targets[dataset] = resolved_hits[0]
        else:
            missing_for_roots.append(dataset)

    if release_roots and missing_for_roots:
        missing_list = ", ".join(missing_for_roots)
        roots_list = ", ".join(str(r) for r in release_roots)
        msg = (
            f"Comparison release folder {roots_list} has no baseline for dataset(s): "
            f"{missing_list} (pass explicit <dataset>=<folder> or single-dataset release "
            "folders to compare a subset)"
        )
        raise CompareError(msg)

    if not targets:
        joined = ", ".join(compare_items)
        msg = f"No comparable dataset release folder found under: {joined}"
        raise CompareError(msg)
    return targets


def _line_excerpt(data: bytes, offset: int, max_len: int = 200) -> str:
    if offset >= len(data):
        return "<EOF>"
    start = data.rfind(b"\n", 0, offset) + 1
    end = data.find(b"\n", offset)
    if end == -1:
        end = len(data)
    text = data[start:end].decode("utf-8", errors="replace")
    if len(text) > max_len:
        return text[:max_len] + "..."
    return text


def first_byte_difference(baseline: bytes, current: bytes) -> ByteDifference | None:
    """Compare two byte strings and return the first differing offset and line, or None."""
    if baseline == current:
        return None
    limit = min(len(baseline), len(current))
    diff_offset = limit
    for idx in range(limit):
        if baseline[idx] != current[idx]:
            diff_offset = idx
            break
    line_no = baseline[:diff_offset].count(b"\n") + 1
    return ByteDifference(
        byte_offset=diff_offset,
        line_no=line_no,
        baseline_size=len(baseline),
        current_size=len(current),
        baseline_line=_line_excerpt(baseline, diff_offset),
        current_line=_line_excerpt(current, diff_offset),
    )


def compare_releases(
    baseline_dirs: Mapping[DatasetId, Path],
    current_dirs: Mapping[DatasetId, Path],
    *,
    registry: DatasetRegistry | None = None,
) -> tuple[FileComparison, ...]:
    """Compare released CSV files byte by byte between baseline and newly cut releases."""
    reg = registry if registry is not None else discover_datasets()
    results: list[FileComparison] = []
    for entry in reg.entries:
        dataset = entry.id
        if dataset not in baseline_dirs or dataset not in current_dirs:
            continue
        if entry.compare is None:
            continue
        base_dir = baseline_dirs[dataset]
        curr_dir = current_dirs[dataset]
        filenames: list[str] = list(entry.compare.required)
        for opt in entry.compare.optional:
            if (base_dir / opt).is_file() or (curr_dir / opt).is_file():
                filenames.append(opt)
        for gated in entry.compare.when_in_baseline:
            if (base_dir / gated).is_file():
                filenames.append(gated)

        for filename in filenames:
            base_path = base_dir / filename
            curr_path = curr_dir / filename
            if not base_path.is_file():
                msg = f"Baseline file missing for {dataset}: {base_path}"
                raise CompareError(msg)
            if not curr_path.is_file():
                msg = f"Current release file missing for {dataset}: {curr_path}"
                raise CompareError(msg)
            base_bytes = base_path.read_bytes()
            curr_bytes = curr_path.read_bytes()
            diff = first_byte_difference(base_bytes, curr_bytes)
            results.append(
                FileComparison(
                    dataset=dataset,
                    filename=filename,
                    baseline_path=base_path,
                    current_path=curr_path,
                    identical=diff is None,
                    size_bytes=len(curr_bytes),
                    difference=diff,
                )
            )
    return tuple(results)


def format_comparisons(comparisons: Sequence[FileComparison]) -> str:
    """Format byte-by-byte comparison outcomes for operator output."""
    lines: list[str] = []
    for item in comparisons:
        if item.identical:
            lines.append(
                f"compare {item.dataset}/{item.filename}: identical "
                f"({item.size_bytes} bytes, baseline: {item.baseline_path})"
            )
        else:
            assert item.difference is not None
            diff = item.difference
            lines.append(
                f"compare {item.dataset}/{item.filename}: DIFFERS at line {diff.line_no}, "
                f"byte {diff.byte_offset} "
                f"(baseline {diff.baseline_size} bytes vs current {diff.current_size} bytes)"
            )
            lines.append(f"  baseline ({item.baseline_path}): {diff.baseline_line}")
            lines.append(f"  current  ({item.current_path}): {diff.current_line}")
    return "\n".join(lines)


def format_skipped_datasets(skipped: Sequence[SkippedDatasetSource]) -> str:
    """Format skipped unknown or missing-package dataset sources for operator output."""
    lines = [f"Skipped datasets ({len(skipped)} source file(s)):"]
    for item in skipped:
        lines.append(f"  - {item.dataset} ({item.toml_path}): {item.reason}")
        if item.unlisted_check_exempt:
            lines.append(
                f"    it lists no documents, so archive {item.archive_key!r} was not checked for "
                "files no source lists"
            )
    return "\n".join(lines)


def format_run_summary(
    *,
    skipped_datasets: Sequence[SkippedDatasetSource],
    release_dirs: Mapping[DatasetId, Path],
) -> str:
    """Render the end-of-run summary when unknown or missing datasets were skipped."""
    lines: list[str] = []
    if skipped_datasets:
        lines.append(format_skipped_datasets(skipped_datasets))
    if release_dirs:
        if lines:
            lines.append("")
        lines.append(f"Completed releases ({len(release_dirs)}):")
        for dataset_id, path in release_dirs.items():
            lines.append(f"  - {dataset_id}: {path}")
    elif lines:
        lines.append("")
        lines.append("Completed releases: none")
    return "\n".join(lines)


def format_plan(
    steps: Sequence[PipelineStep],
    sources: Sequence[SourceLoadSpec],
    *,
    compare_targets: Mapping[DatasetId, Path] | None = None,
    skipped_datasets: Sequence[SkippedDatasetSource] = (),
    unreleased_datasets: Sequence[DatasetId] = (),
) -> str:
    """Render the human-readable ``--plan`` output without changing any state."""
    lines: list[str] = []
    if skipped_datasets:
        lines.append(format_skipped_datasets(skipped_datasets))
        lines.append("")
    lines.append(f"Pipeline plan ({len(steps)} steps):")
    for idx, step in enumerate(steps, start=1):
        lines.append(f"  {idx:2d}. [{step.name}] {step.format_repeat()}")
    skipped_all = [skip for spec in sources for skip in spec.skipped]
    if skipped_all:
        lines.append("")
        lines.append(f"Skipped on purpose ({len(skipped_all)} documents):")
        for skip in skipped_all:
            label = skip.archive_path or "<unarchived>"
            lines.append(f"  - {skip.source_stem}: {label} — {skip.skip_reason}")
    if compare_targets:
        lines.append("")
        lines.append("Compare byte by byte against:")
        for dataset, path in compare_targets.items():
            lines.append(f"  - {dataset}: {path}")
    if unreleased_datasets:
        lines.append("")
        lines.append(f"No release step declared (load only): {', '.join(unreleased_datasets)}")
    return "\n".join(lines)


def _check_out_dir_conflicts(
    out_dir: Path,
    datasets: Sequence[DatasetId],
    *,
    today: date | None = None,
) -> None:
    """Refuse an ``--out`` directory already holding today's ``.1`` release folder.

    An empty database numbers its first release of the day ``<today>.1``, so
    running against an ``--out`` that already contains ``<today>.1`` would only
    fail after all load steps complete, with a repeat command that collides on
    the same directory.
    """
    label_date = (today or datetime.now().astimezone().date()).isoformat()
    first_label = f"{label_date}.1"
    conflicts = [
        out_dir / dataset / first_label
        for dataset in datasets
        if (out_dir / dataset / first_label).exists()
    ]
    if conflicts:
        listed = ", ".join(str(path) for path in conflicts)
        msg = (
            f"Output directory already contains today's first release label ({first_label}): "
            f"{listed}; pass a fresh --out directory so a rebuild into an empty database "
            "cannot collide after loading"
        )
        raise InstanceConfigError(msg)


def run_pipeline(
    instance_dir: Path,
    *,
    out_dir: Path,
    released_by: str | None = None,
    note: str | None = None,
    archive_root: Path | None = None,
    archive_overrides: Mapping[str, Path] | None = None,
    compare_items: Sequence[str] = (),
    plan_only: bool = False,
    runner: StepRunner | None = None,
    python_executable: str | None = None,
    stream: TextIO | None = None,
    err_stream: TextIO | None = None,
    today: date | None = None,
    registry: DatasetRegistry | None = None,
) -> PipelineRunResult:
    """Validate manifests and archive lists and run (or print) the complete rebuild pipeline."""
    out = stream or sys.stdout
    err = err_stream or sys.stderr
    reg = registry if registry is not None else discover_datasets()
    default_archives = load_instance_archives(instance_dir)
    archives = resolve_archives(
        default_archives,
        archive_root=archive_root,
        overrides=archive_overrides,
    )
    sources, skipped_datasets = collect_pipeline_sources(instance_dir, archives, registry=reg)
    validate_archives(sources, archives, skipped_datasets=skipped_datasets)

    actor = released_by.strip() if released_by is not None else ""
    if not plan_only and not actor:
        msg = "--released-by is required when running the pipeline (omit only with --plan)"
        raise InstanceConfigError(msg)

    steps = build_steps(
        instance_dir,
        sources,
        archives,
        out_dir=out_dir,
        released_by=actor or "<released-by>",
        note=note,
        python_executable=python_executable,
        registry=reg,
    )
    active_datasets = tuple(
        step.dataset for step in steps if step.kind == "release" and step.dataset is not None
    )
    loaded_datasets = tuple(
        dict.fromkeys(
            step.dataset for step in steps if step.kind == "load" and step.dataset is not None
        )
    )
    unreleased_datasets = tuple(ds for ds in loaded_datasets if reg.require(ds).release is None)

    compare_targets: dict[DatasetId, Path] = {}
    if compare_items:
        compare_targets = resolve_compare_targets(compare_items, active_datasets, registry=reg)

    if plan_only:
        print(
            format_plan(
                steps,
                sources,
                compare_targets=compare_targets or None,
                skipped_datasets=skipped_datasets,
                unreleased_datasets=unreleased_datasets,
            ),
            file=out,
            flush=True,
        )
        return PipelineRunResult(
            steps=steps,
            executed=(),
            release_labels={},
            release_dirs={},
            comparisons=(),
            skipped_datasets=skipped_datasets,
        )

    _check_out_dir_conflicts(out_dir, active_datasets, today=today)

    if skipped_datasets:
        for item in skipped_datasets:
            print(
                f"warning: skipping {item.dataset} ({item.toml_path}): {item.reason}",
                file=err,
                flush=True,
            )

    exec_fn = runner or subprocess_runner
    executed: list[PipelineStep] = []
    release_labels: dict[DatasetId, str] = {}
    release_dirs: dict[DatasetId, Path] = {}

    total = len(steps)
    for idx, raw_step in enumerate(steps, start=1):
        step = raw_step
        if step.kind in ("freeze", "proof") and step.dataset is not None:
            label = release_labels.get(step.dataset)
            if label is None:
                msg = f"No release label recorded before step {step.name!r}"
                raise RuntimeError(msg)
            step = step.with_label(label)

        before_dirs: set[str] = set()
        if step.kind == "release" and step.dataset is not None:
            before_dirs = _list_subdirs(out_dir / step.dataset)

        print(f"[{idx}/{total}] {step.name}", file=out, flush=True)
        result = exec_fn(step)
        if result.stdout.strip():
            print(result.stdout.rstrip(), file=out, flush=True)
        if result.returncode != 0:
            raise PipelineFailure(step, result)
        if result.stderr.strip():
            print(result.stderr.rstrip(), file=err, flush=True)

        executed.append(step)
        if step.kind == "release" and step.dataset is not None:
            label = _detect_release_label(result.stdout, out_dir / step.dataset, before_dirs)
            release_labels[step.dataset] = label
            release_dirs[step.dataset] = out_dir / step.dataset / label

    comparisons: tuple[FileComparison, ...] = ()
    if compare_items:
        resolved_baselines = resolve_compare_targets(
            compare_items,
            active_datasets,
            current_release_dirs=release_dirs,
            registry=reg,
        )
        comparisons = compare_releases(resolved_baselines, release_dirs, registry=reg)
        print(format_comparisons(comparisons), file=out, flush=True)

    if skipped_datasets:
        print(
            format_run_summary(skipped_datasets=skipped_datasets, release_dirs=release_dirs),
            file=out,
            flush=True,
        )

    return PipelineRunResult(
        steps=steps,
        executed=tuple(executed),
        release_labels=release_labels,
        release_dirs=release_dirs,
        comparisons=comparisons,
        skipped_datasets=skipped_datasets,
    )


def discover_archive_instance(instances_root: Path) -> Path:
    """Locate the single instance directory under ``instances_root`` declaring ``[archives]``."""
    if not instances_root.is_dir():
        msg = f"Instances directory not found: {instances_root}"
        raise InstanceConfigError(msg)
    matches: list[Path] = []
    for candidate in sorted(instances_root.iterdir()):
        toml_path = candidate / "instance.toml"
        if not toml_path.is_file():
            continue
        raw = read_toml(toml_path)
        if isinstance(raw.get("archives"), Mapping):
            matches.append(candidate)
    if len(matches) != 1:
        msg = (
            f"Expected exactly 1 instance with [archives] under {instances_root}, "
            f"found {len(matches)}; pass --instance explicitly"
        )
        raise InstanceConfigError(msg)
    return matches[0]


def resolve_test_archive_env(
    instance_dir: Path,
    *,
    environ: Mapping[str, str] | None = None,
    registry: DatasetRegistry | None = None,
) -> dict[str, str]:
    """Resolve and validate archive environment variables for ``just test-archive``.

    Reads default archive folders from ``instance.toml`` ``[archives]``, honors
    any non-empty override already present in ``environ``, and raises
    :class:`ArchiveError` if any archive folder does not exist (red failure,
    never a skip).
    """
    defaults = load_instance_archives(instance_dir)
    env_in = environ or {}
    resolved_env: dict[str, str] = {}
    missing: list[str] = []

    for env_var, candidate_keys in test_archive_env_keys(registry):
        override = env_in.get(env_var, "").strip()
        if override:
            matched_key = candidate_keys[0]
            path = Path(override).expanduser()
        else:
            chosen = next(((k, defaults[k]) for k in candidate_keys if k in defaults), None)
            if chosen is None:
                key_list = " or ".join(f"'archives.{k}'" for k in candidate_keys)
                msg = (
                    f"{instance_dir / 'instance.toml'}: field {key_list} "
                    f"is missing (needed for {env_var})"
                )
                raise InstanceConfigError(msg)
            matched_key, path = chosen

        if not path.is_dir():
            missing.append(f"{env_var} ({matched_key}): {path}")
        else:
            resolved_env[env_var] = str(path)

    if missing:
        msg = "Archive folder(s) missing for test-archive:\n  " + "\n  ".join(missing)
        raise ArchiveError(msg)

    return resolved_env


def run_test_archive(
    instance_dir: Path,
    *,
    environ: Mapping[str, str],
    extra_pytest_args: Sequence[str] = (),
    python_executable: str | None = None,
    runner: Callable[[Sequence[str], Mapping[str, str]], int] | None = None,
    registry: DatasetRegistry | None = None,
) -> int:
    """Validate every archive folder and run every test requesting an archive fixture."""
    archive_env = resolve_test_archive_env(instance_dir, environ=environ, registry=registry)
    merged_env = dict(environ)
    merged_env.update(archive_env)
    py = python_executable or sys.executable
    cmd = [py, "-m", "pytest", "-p", _ARCHIVE_PYTEST_PLUGIN, "packages", *extra_pytest_args]
    if runner is not None:
        return runner(cmd, merged_env)
    proc = subprocess.run(cmd, env=merged_env, check=False)
    return proc.returncode
