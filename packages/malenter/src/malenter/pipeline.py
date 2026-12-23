"""Unattended rebuild pipeline chaining the existing load, release, freeze and proof commands.

Reads every source's load list and default archive folders from the instance
directory (``instance.toml``, ``sources/*.toml`` and ``sources/*.state.json``)
without hardcoding any municipality, document list, or second loader. Chains
the existing dataset CLIs in declared order, stops at the first failure naming
the document and the single command that repeats the step, supports ``--plan``
to print the steps without changing anything, and ``--compare <release folder>``
to verify byte-for-byte identity against an earlier release.
"""

from __future__ import annotations

import json
import re
import shlex
import subprocess
import sys
import tomllib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal, Protocol, TextIO

from malenter.register import load_instance_datasets

DatasetId = Literal["haushalt", "bevoelkerung", "finanzstatistik"]
StepKind = Literal["migrate", "register", "load", "release", "freeze", "proof"]

SUPPORTED_DATASETS: tuple[DatasetId, ...] = ("haushalt", "bevoelkerung", "finanzstatistik")
_SUPPORTED_DATASET_SET = frozenset(SUPPORTED_DATASETS)
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_RELEASE_LABEL_RE = re.compile(r"^release\s+(\S+)\s+\(id\s+\d+\):", re.MULTILINE)
_RELEASE_PLAN_COUNTS_RE = re.compile(
    r"^release\s+\S+\s+\(id\s+\d+\):\s+(\d+)\s+of\s+(\d+)\s+plan\(s\)\s+released",
    re.MULTILINE,
)
_HELD_BACK_SUPPLEMENTS_RE = re.compile(r"^\s*supplements held back:", re.MULTILINE | re.IGNORECASE)
_PLAN_NOT_RELEASED_RE = re.compile(r"\[not released\b", re.IGNORECASE)
_VERSION_DIR_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\.(\d+)$")
_LABEL_PLACEHOLDER = "<label>"
_CATALOGUE_METADATA_FILES = frozenset({"manifest.yaml", "SHA256SUMS"})
_ARCHIVE_PYTEST_PLUGIN = "malenter._archive_plugin"

# Primary CSV files compared byte by byte per dataset:
# (required_files, optional_when_present_in_either)
_COMPARE_FILES: Mapping[DatasetId, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "haushalt": (("amounts.csv",), ("units.csv",)),
    "bevoelkerung": (("population.csv",), ()),
    "finanzstatistik": (("indicators.csv",), ()),
}

# Archive env variables exported by `just test-archive` -> candidate keys in instance.toml [archives].
# First matching key wins (lets `budget` point to the dataset root while `budget_pdf_archive`
# targets the version folder layout expected by tests reading `archive / "Finanzen"`).
TEST_ARCHIVE_ENV_KEYS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("BUDGET_PDF_ARCHIVE", ("budget_pdf_archive", "budget")),
    ("POPULATION_ARCHIVE", ("population",)),
    ("POPULATION_HISTORY_ARCHIVE", ("population_history",)),
    ("FINANZSTATISTIK_ARCHIVE", ("datasets",)),
)


class PipelineConfigError(ValueError):
    """Raised when an instance's archive or load configuration is missing or malformed."""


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

    @property
    def comparisons_passed(self) -> bool:
        """Return whether every compared file matched byte by byte."""
        return all(item.identical for item in self.comparisons)


def _read_toml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        msg = f"Configuration file not found: {path}"
        raise PipelineConfigError(msg)
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        msg = f"{path}: failed to parse TOML: {exc}"
        raise PipelineConfigError(msg) from exc
    if not isinstance(data, dict):
        msg = f"{path}: expected a TOML table at top level"
        raise PipelineConfigError(msg)
    return data


def _read_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        msg = f"State file not found: {path}"
        raise PipelineConfigError(msg)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        msg = f"{path}: failed to parse JSON: {exc}"
        raise PipelineConfigError(msg) from exc
    if not isinstance(data, dict):
        msg = f"{path}: expected a JSON object at top level"
        raise PipelineConfigError(msg)
    return data


def _require_non_empty_str(mapping: Mapping[str, Any], key: str, path: Path, field: str) -> str:
    value = mapping.get(key)
    if not isinstance(value, str) or not value.strip():
        msg = f"{path}: field {field!r} must be a non-empty string"
        raise PipelineConfigError(msg)
    return value.strip()


def _optional_non_empty_str(
    mapping: Mapping[str, Any], key: str, path: Path, field: str
) -> str | None:
    if key not in mapping or mapping[key] is None:
        return None
    value = mapping[key]
    if not isinstance(value, str) or not value.strip():
        msg = f"{path}: field {field!r} must be a non-empty string"
        raise PipelineConfigError(msg)
    return value.strip()


def _require_positive_int(mapping: Mapping[str, Any], key: str, path: Path, field: str) -> int:
    value = mapping.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        msg = f"{path}: field {field!r} must be a positive integer, got {value!r}"
        raise PipelineConfigError(msg)
    return value


def _validate_fetched_at(value: str, path: Path, field: str) -> str:
    try:
        if _ISO_DATE_RE.fullmatch(value):
            date.fromisoformat(value)
        else:
            datetime.fromisoformat(value)
    except ValueError as exc:
        msg = f"{path}: field {field!r} is not a valid ISO 8601 date or time: {value!r}"
        raise PipelineConfigError(msg) from exc
    return value


def _resolve_relative_path(base: Path, raw_rel: str, path: Path, field: str) -> Path:
    rel = Path(raw_rel)
    if rel.is_absolute() or ".." in rel.parts:
        msg = f"{path}: field {field!r} must be a relative path inside its root, got {raw_rel!r}"
        raise PipelineConfigError(msg)
    return base / rel


def load_instance_archives(instance_dir: Path) -> dict[str, Path]:
    """Read default archive directories from ``<instance_dir>/instance.toml`` ``[archives]``."""
    toml_path = instance_dir / "instance.toml"
    raw = _read_toml(toml_path)
    archives_raw = raw.get("archives")
    if not isinstance(archives_raw, Mapping) or not archives_raw:
        msg = f"{toml_path}: section '[archives]' is missing or empty"
        raise PipelineConfigError(msg)
    archives: dict[str, Path] = {}
    for key, value in archives_raw.items():
        if not isinstance(key, str) or not key.strip():
            msg = f"{toml_path}: '[archives]' keys must be non-empty strings"
            raise PipelineConfigError(msg)
        if not isinstance(value, str) or not value.strip():
            msg = f"{toml_path}: field 'archives.{key}' must be a non-empty path string"
            raise PipelineConfigError(msg)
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
            raise PipelineConfigError(msg)
        for key, path in overrides.items():
            resolved[key] = path.expanduser()
    return resolved


def parse_archive_overrides(items: Sequence[str]) -> dict[str, Path]:
    """Parse repeatable ``KEY=PATH`` archive override CLI arguments."""
    overrides: dict[str, Path] = {}
    for item in items:
        if "=" not in item:
            msg = f"Invalid --archive value {item!r}: expected KEY=PATH"
            raise PipelineConfigError(msg)
        key, raw_path = item.split("=", 1)
        key = key.strip()
        raw_path = raw_path.strip()
        if not key or not raw_path:
            msg = f"Invalid --archive value {item!r}: both KEY and PATH must be non-empty"
            raise PipelineConfigError(msg)
        overrides[key] = Path(raw_path).expanduser()
    return overrides


def _parse_state_documents(
    *,
    stem: str,
    source_id: str,
    dataset: DatasetId,
    archive_key: str,
    archive_dir: Path,
    state_path: Path,
) -> tuple[tuple[LoadDocument, ...], tuple[SkippedDocument, ...]]:
    state_raw = _read_json(state_path)
    state_source = _require_non_empty_str(state_raw, "source", state_path, "source")
    if state_source != source_id:
        msg = (
            f"{state_path}: field 'source' is {state_source!r}, expected {source_id!r} "
            f"to match {stem}.toml"
        )
        raise PipelineConfigError(msg)
    docs_raw = state_raw.get("documents")
    if not isinstance(docs_raw, list):
        msg = f"{state_path}: field 'documents' must be a list"
        raise PipelineConfigError(msg)

    loaded: list[LoadDocument] = []
    skipped: list[SkippedDocument] = []
    seen_orders: set[int] = set()

    for idx, entry in enumerate(docs_raw):
        prefix = f"documents[{idx}]"
        if not isinstance(entry, Mapping):
            msg = f"{state_path}: {prefix} must be a JSON object"
            raise PipelineConfigError(msg)
        skip_reason = _optional_non_empty_str(
            entry, "skip_reason", state_path, f"{prefix}.skip_reason"
        )
        archive_path = _optional_non_empty_str(
            entry, "archive_path", state_path, f"{prefix}.archive_path"
        )
        fetched_at = _optional_non_empty_str(
            entry, "fetched_at", state_path, f"{prefix}.fetched_at"
        )
        raw_order = entry.get("order")

        if skip_reason is not None:
            if fetched_at is not None or raw_order is not None:
                msg = (
                    f"{state_path}: {prefix} sets 'skip_reason' and cannot also set "
                    "'fetched_at' or 'order'"
                )
                raise PipelineConfigError(msg)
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
            raise PipelineConfigError(msg)

        order = _require_positive_int(entry, "order", state_path, f"{prefix}.order")
        if order in seen_orders:
            msg = f"{state_path}: duplicate load order {order} at {prefix}"
            raise PipelineConfigError(msg)
        seen_orders.add(order)

        _validate_fetched_at(fetched_at, state_path, f"{prefix}.fetched_at")
        kind = _require_non_empty_str(entry, "kind", state_path, f"{prefix}.kind")
        year = _require_positive_int(entry, "year", state_path, f"{prefix}.year")
        raw_bytes = entry.get("bytes")
        expected_bytes: int | None = None
        if raw_bytes is not None:
            if isinstance(raw_bytes, bool) or not isinstance(raw_bytes, int) or raw_bytes < 0:
                msg = (
                    f"{state_path}: field '{prefix}.bytes' must be a non-negative integer, "
                    f"got {raw_bytes!r}"
                )
                raise PipelineConfigError(msg)
            expected_bytes = raw_bytes
        resolved_path = _resolve_relative_path(
            archive_dir, archive_path, state_path, f"{prefix}.archive_path"
        )
        loaded.append(
            LoadDocument(
                source_stem=stem,
                source_id=source_id,
                dataset=dataset,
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
    dataset: DatasetId,
    archive_key: str,
    archive_dir: Path,
    instance_dir: Path,
    toml_path: Path,
    load_section: Mapping[str, Any],
) -> tuple[tuple[LoadDocument, ...], tuple[SkippedDocument, ...]]:
    raw_docs = load_section.get("documents")
    if not isinstance(raw_docs, list) or not raw_docs:
        msg = f"{toml_path}: '[[load.documents]]' must be a non-empty list of tables"
        raise PipelineConfigError(msg)

    loaded: list[LoadDocument] = []
    skipped: list[SkippedDocument] = []
    seen_orders: set[int] = set()

    for idx, entry in enumerate(raw_docs):
        prefix = f"load.documents[{idx}]"
        if not isinstance(entry, Mapping):
            msg = f"{toml_path}: {prefix} must be a table"
            raise PipelineConfigError(msg)
        skip_reason = _optional_non_empty_str(
            entry, "skip_reason", toml_path, f"{prefix}.skip_reason"
        )
        archive_path = _optional_non_empty_str(entry, "path", toml_path, f"{prefix}.path")
        instance_path = _optional_non_empty_str(
            entry, "instance_path", toml_path, f"{prefix}.instance_path"
        )
        fetched_at = _optional_non_empty_str(entry, "fetched_at", toml_path, f"{prefix}.fetched_at")
        raw_order = entry.get("order")

        if skip_reason is not None:
            if fetched_at is not None or raw_order is not None or instance_path is not None:
                msg = (
                    f"{toml_path}: {prefix} sets 'skip_reason' and cannot also set "
                    "'fetched_at', 'order' or 'instance_path'"
                )
                raise PipelineConfigError(msg)
            if archive_path is None:
                msg = f"{toml_path}: {prefix} with 'skip_reason' must declare 'path'"
                raise PipelineConfigError(msg)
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
            raise PipelineConfigError(msg)
        if fetched_at is None:
            msg = f"{toml_path}: {prefix} is missing required 'fetched_at'"
            raise PipelineConfigError(msg)
        _validate_fetched_at(fetched_at, toml_path, f"{prefix}.fetched_at")

        if raw_order is None:
            order = idx + 1
        else:
            order = _require_positive_int(entry, "order", toml_path, f"{prefix}.order")
        if order in seen_orders:
            msg = f"{toml_path}: duplicate load order {order} at {prefix}"
            raise PipelineConfigError(msg)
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

        kind = _optional_non_empty_str(entry, "kind", toml_path, f"{prefix}.kind")
        year: int | None = None
        if "year" in entry and entry["year"] is not None:
            year = _require_positive_int(entry, "year", toml_path, f"{prefix}.year")
        if dataset == "haushalt" and year is None:
            msg = f"{toml_path}: {prefix} requires 'year' for dataset 'haushalt'"
            raise PipelineConfigError(msg)

        loaded.append(
            LoadDocument(
                source_stem=stem,
                source_id=source_id,
                dataset=dataset,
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


def load_pipeline_sources(
    instance_dir: Path,
    archives: Mapping[str, Path],
) -> tuple[SourceLoadSpec, ...]:
    """Read and validate every ``sources/*.toml`` load specification in ``instance_dir``."""
    sources_dir = instance_dir / "sources"
    if not sources_dir.is_dir():
        msg = f"Sources directory not found: {sources_dir}"
        raise PipelineConfigError(msg)

    toml_files = sorted(sources_dir.glob("*.toml"))
    if not toml_files:
        msg = f"No source TOML files found under {sources_dir}"
        raise PipelineConfigError(msg)

    specs: list[SourceLoadSpec] = []
    seen_source_orders: dict[int, Path] = {}

    for toml_path in toml_files:
        raw = _read_toml(toml_path)
        source_id = _require_non_empty_str(raw, "id", toml_path, "id")
        raw_dataset = _require_non_empty_str(raw, "dataset", toml_path, "dataset")
        if raw_dataset not in _SUPPORTED_DATASET_SET:
            allowed = ", ".join(SUPPORTED_DATASETS)
            msg = f"{toml_path}: field 'dataset' must be one of ({allowed}), got {raw_dataset!r}"
            raise PipelineConfigError(msg)
        dataset: DatasetId = raw_dataset  # type: ignore[assignment]

        load_section = raw.get("load")
        if not isinstance(load_section, Mapping):
            msg = f"{toml_path}: section '[load]' is missing or not a table"
            raise PipelineConfigError(msg)

        archive_key = _require_non_empty_str(load_section, "archive", toml_path, "load.archive")
        if archive_key not in archives:
            msg = (
                f"{toml_path}: load.archive {archive_key!r} is not declared in "
                f"{instance_dir / 'instance.toml'} [archives] or --archive"
            )
            raise PipelineConfigError(msg)
        archive_dir = archives[archive_key]

        order = _require_positive_int(load_section, "order", toml_path, "load.order")
        if order in seen_source_orders:
            msg = (
                f"{toml_path}: duplicate load.order {order} "
                f"(already used by {seen_source_orders[order].name})"
            )
            raise PipelineConfigError(msg)
        seen_source_orders[order] = toml_path

        raw_from_state = load_section.get("from_state", False)
        if not isinstance(raw_from_state, bool):
            msg = f"{toml_path}: field 'load.from_state' must be a boolean"
            raise PipelineConfigError(msg)

        stem = toml_path.stem
        state_path: Path | None = None
        if raw_from_state:
            state_path = toml_path.with_name(f"{stem}.state.json")
            loaded, skipped = _parse_state_documents(
                stem=stem,
                source_id=source_id,
                dataset=dataset,
                archive_key=archive_key,
                archive_dir=archive_dir,
                state_path=state_path,
            )
        else:
            loaded, skipped = _parse_toml_documents(
                stem=stem,
                source_id=source_id,
                dataset=dataset,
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
                dataset=dataset,
                archive_key=archive_key,
                order=order,
                toml_path=toml_path,
                state_path=state_path,
                documents=loaded,
                skipped=skipped,
            )
        )

    specs.sort(key=lambda spec: spec.order)
    return tuple(specs)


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
) -> None:
    """Verify archive completeness in both directions before any command runs.

    Raises :class:`ArchiveError` if:
    - a referenced archive directory is missing;
    - any listed document (loaded or skipped with an archive path) is absent from disk;
    - any archived file on disk is absent from the instance's source lists.
    """
    missing_dirs: list[str] = []
    checked_keys: set[str] = set()
    for spec in sources:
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
            if not skip.resolved_path.is_file():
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

    unlisted_files: list[str] = []
    for archive_root, accounted in sorted(accounted_by_dir.items()):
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
) -> tuple[PipelineStep, ...]:
    """Build the ordered chain of existing commands for one full rebuild."""
    py = python_executable or sys.executable
    inst_str = str(instance_dir)
    out_str = str(out_dir)

    steps: list[PipelineStep] = [
        PipelineStep(
            name="db-migrate",
            kind="migrate",
            command=(py, "-m", "malenter", "db", "upgrade"),
            repeat_command=("just", "db-migrate"),
        ),
        PipelineStep(
            name="register",
            kind="register",
            command=(py, "-m", "haushalt.register", "--instance", inst_str),
            repeat_command=("just", "budget-register", "--instance", inst_str),
        ),
    ]

    budget_archive_dir: Path | None = None
    loaded_datasets: set[DatasetId] = set()

    for spec in sources:
        if spec.dataset == "haushalt" and budget_archive_dir is None:
            budget_archive_dir = archives[spec.archive_key]
        for doc in spec.documents:
            loaded_datasets.add(spec.dataset)
            path_str = str(doc.resolved_path)
            if spec.dataset == "haushalt":
                year_flag = "--fiscal-year" if doc.kind == "annual_accounts" else "--plan-year"
                assert doc.year is not None
                args = (
                    "--instance",
                    inst_str,
                    "--source",
                    spec.stem,
                    year_flag,
                    str(doc.year),
                    "--fetched-at",
                    doc.fetched_at,
                    path_str,
                )
                steps.append(
                    PipelineStep(
                        name=f"load:{spec.stem}:{doc.document_name}",
                        kind="load",
                        dataset="haushalt",
                        document_name=doc.document_name,
                        command=(py, "-m", "haushalt", "load", *args),
                        repeat_command=("just", "budget-load", *args),
                    )
                )
            elif spec.dataset == "bevoelkerung":
                args = (
                    "--instance",
                    inst_str,
                    "--source",
                    spec.stem,
                    "--fetched-at",
                    doc.fetched_at,
                    path_str,
                )
                steps.append(
                    PipelineStep(
                        name=f"load:{spec.stem}:{doc.document_name}",
                        kind="load",
                        dataset="bevoelkerung",
                        document_name=doc.document_name,
                        command=(py, "-m", "bevoelkerung", "load", *args),
                        repeat_command=("just", "population-load", *args),
                    )
                )
            else:
                args = (
                    "--instance",
                    inst_str,
                    "--source",
                    spec.stem,
                    "--fetched-at",
                    doc.fetched_at,
                    path_str,
                )
                steps.append(
                    PipelineStep(
                        name=f"load:{spec.stem}:{doc.document_name}",
                        kind="load",
                        dataset="finanzstatistik",
                        document_name=doc.document_name,
                        command=(py, "-m", "finanzstatistik", "load", *args),
                        repeat_command=("just", "finance-stats-load", *args),
                    )
                )

    if datasets is None:
        configured = {ds.id for ds in load_instance_datasets(instance_dir)}
        active_datasets = tuple(
            ds for ds in SUPPORTED_DATASETS if ds in configured and ds in loaded_datasets
        )
    else:
        active_datasets = tuple(ds for ds in datasets if ds in loaded_datasets)

    note_args = ("--note", note) if note else ()

    for dataset in active_datasets:
        rel_args = (
            "--instance",
            inst_str,
            "--out",
            out_str,
            "--released-by",
            released_by,
            *note_args,
        )
        api_out = str(out_dir / dataset / _LABEL_PLACEHOLDER / "api")
        if dataset == "haushalt":
            steps.append(
                PipelineStep(
                    name="release:haushalt",
                    kind="release",
                    dataset="haushalt",
                    command=(py, "-m", "haushalt.release", *rel_args),
                    repeat_command=("just", "budget-release", *rel_args),
                )
            )
            steps.append(
                PipelineStep(
                    name="freeze:haushalt",
                    kind="freeze",
                    dataset="haushalt",
                    command=(
                        py,
                        "-m",
                        "haushalt.freeze",
                        "--release",
                        _LABEL_PLACEHOLDER,
                        "--out",
                        api_out,
                    ),
                    repeat_command=(
                        "just",
                        "budget-freeze",
                        "--release",
                        _LABEL_PLACEHOLDER,
                        "--out",
                        api_out,
                    ),
                )
            )
            assert budget_archive_dir is not None
            release_path = str(out_dir / "haushalt" / _LABEL_PLACEHOLDER)
            report_path = str(out_dir / "haushalt" / f"{_LABEL_PLACEHOLDER}-proof.md")
            proof_args = (
                "--release",
                release_path,
                "--archive",
                str(budget_archive_dir),
                "--instance",
                inst_str,
                "--report",
                report_path,
            )
            steps.append(
                PipelineStep(
                    name="proof:haushalt",
                    kind="proof",
                    dataset="haushalt",
                    archive_dir=budget_archive_dir,
                    command=(py, "-m", "haushalt.proof", *proof_args),
                    repeat_command=("just", "budget-proof", *proof_args),
                )
            )
        elif dataset == "bevoelkerung":
            steps.append(
                PipelineStep(
                    name="release:bevoelkerung",
                    kind="release",
                    dataset="bevoelkerung",
                    command=(py, "-m", "bevoelkerung", "release", *rel_args),
                    repeat_command=("just", "population-release", *rel_args),
                )
            )
            steps.append(
                PipelineStep(
                    name="freeze:bevoelkerung",
                    kind="freeze",
                    dataset="bevoelkerung",
                    command=(
                        py,
                        "-m",
                        "bevoelkerung",
                        "freeze",
                        "--release",
                        _LABEL_PLACEHOLDER,
                        "--out",
                        api_out,
                    ),
                    repeat_command=(
                        "just",
                        "population-freeze",
                        "--release",
                        _LABEL_PLACEHOLDER,
                        "--out",
                        api_out,
                    ),
                )
            )
        else:
            steps.append(
                PipelineStep(
                    name="release:finanzstatistik",
                    kind="release",
                    dataset="finanzstatistik",
                    command=(py, "-m", "finanzstatistik", "release", *rel_args),
                    repeat_command=("just", "finance-stats-release", *rel_args),
                )
            )
            steps.append(
                PipelineStep(
                    name="freeze:finanzstatistik",
                    kind="freeze",
                    dataset="finanzstatistik",
                    command=(
                        py,
                        "-m",
                        "finanzstatistik",
                        "freeze",
                        "--release",
                        _LABEL_PLACEHOLDER,
                        "--out",
                        api_out,
                    ),
                    repeat_command=(
                        "just",
                        "finance-stats-freeze",
                        "--release",
                        _LABEL_PLACEHOLDER,
                        "--out",
                        api_out,
                    ),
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
    dataset: DatasetId,
    *,
    exclude_dir: Path | None = None,
) -> Path | None:
    """Resolve the baseline release folder for ``dataset`` inside ``compare_root``."""
    required_files = _COMPARE_FILES[dataset][0]
    if all((compare_root / fname).is_file() for fname in required_files):
        return compare_root

    ds_dir = compare_root / dataset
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


def _matching_single_dataset(folder: Path) -> DatasetId | None:
    """Return the unique dataset whose required CSV files sit directly in ``folder``, or None."""
    matched = [
        dataset
        for dataset in SUPPORTED_DATASETS
        if all((folder / fname).is_file() for fname in _COMPARE_FILES[dataset][0])
    ]
    if len(matched) == 1:
        return matched[0]
    return None


def parse_compare_specs(items: Sequence[str]) -> tuple[tuple[Path, ...], dict[DatasetId, Path]]:
    """Parse ``--compare`` arguments (release folders/roots or ``dataset=folder`` pairs)."""
    roots: list[Path] = []
    per_dataset: dict[DatasetId, Path] = {}
    for item in items:
        if "=" in item:
            key, raw_path = item.split("=", 1)
            key = key.strip()
            raw_path = raw_path.strip()
            if key not in _SUPPORTED_DATASET_SET or not raw_path:
                allowed = ", ".join(SUPPORTED_DATASETS)
                msg = f"Invalid --compare value {item!r}: expected <dir> or ({allowed})=<dir>"
                raise CompareError(msg)
            ds_key: DatasetId = key  # type: ignore[assignment]
            if ds_key in per_dataset:
                msg = f"Duplicate --compare baseline for dataset {ds_key!r}"
                raise CompareError(msg)
            per_dataset[ds_key] = Path(raw_path).expanduser()
        else:
            roots.append(Path(item).expanduser())
    return tuple(roots), per_dataset


def resolve_compare_targets(
    compare_items: Sequence[str],
    datasets: Sequence[DatasetId],
    *,
    current_release_dirs: Mapping[DatasetId, Path] | None = None,
) -> dict[DatasetId, Path]:
    """Resolve and validate baseline release folders for every compared dataset."""
    roots, explicit = parse_compare_specs(compare_items)
    for ds_key, path in explicit.items():
        if not path.is_dir():
            msg = f"Comparison baseline folder for {ds_key!r} does not exist: {path}"
            raise CompareError(msg)
        for fname in _COMPARE_FILES[ds_key][0]:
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
        single_ds = _matching_single_dataset(root)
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
        exclude = current_release_dirs.get(dataset) if current_release_dirs else None
        resolved_hits = [
            hit
            for root in release_roots
            if (hit := _resolve_baseline_dir_for_dataset(root, dataset, exclude_dir=exclude))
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
) -> tuple[FileComparison, ...]:
    """Compare released CSV files byte by byte between baseline and newly cut releases."""
    results: list[FileComparison] = []
    for dataset in SUPPORTED_DATASETS:
        if dataset not in baseline_dirs or dataset not in current_dirs:
            continue
        base_dir = baseline_dirs[dataset]
        curr_dir = current_dirs[dataset]
        required_files, optional_files = _COMPARE_FILES[dataset]
        filenames: list[str] = list(required_files)
        for opt in optional_files:
            if (base_dir / opt).is_file() or (curr_dir / opt).is_file():
                filenames.append(opt)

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


def format_plan(
    steps: Sequence[PipelineStep],
    sources: Sequence[SourceLoadSpec],
    *,
    compare_targets: Mapping[DatasetId, Path] | None = None,
) -> str:
    """Render the human-readable ``--plan`` output without changing any state."""
    lines = [f"Pipeline plan ({len(steps)} steps):"]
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
        raise PipelineConfigError(msg)


def _check_complete_budget_release(step: PipelineStep, result: CommandResult) -> None:
    """Fail if ``haushalt.release`` left plans unreleased, held back supplements, or changed format."""
    if step.kind != "release" or step.dataset != "haushalt":
        return

    def _fail(detail: str) -> None:
        stderr = f"{result.stderr.rstrip()}\n{detail}".strip() if result.stderr.strip() else detail
        raise PipelineFailure(
            step,
            CommandResult(returncode=1, stdout=result.stdout, stderr=stderr),
        )

    if _HELD_BACK_SUPPLEMENTS_RE.search(result.stdout):
        _fail("Budget release held back one or more supplementary budgets.")

    if _PLAN_NOT_RELEASED_RE.search(result.stdout):
        _fail("Budget release reported one or more plans as not released.")

    match = _RELEASE_PLAN_COUNTS_RE.search(result.stdout)
    if match is None:
        _fail(
            "Budget release output did not match expected '<N> of <M> plan(s) released' summary; "
            "refusing to assume all plans were released."
        )
    assert match is not None
    released_count = int(match.group(1))
    total_count = int(match.group(2))
    if total_count == 0 or released_count < total_count:
        _fail(
            f"Budget release left {total_count - released_count} plan(s) unreleased "
            f"({released_count} of {total_count} plan(s) released)."
        )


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
) -> PipelineRunResult:
    """Validate archive lists and run (or print) the complete rebuild pipeline."""
    out = stream or sys.stdout
    err = err_stream or sys.stderr
    default_archives = load_instance_archives(instance_dir)
    archives = resolve_archives(
        default_archives,
        archive_root=archive_root,
        overrides=archive_overrides,
    )
    sources = load_pipeline_sources(instance_dir, archives)
    validate_archives(sources, archives)

    actor = released_by.strip() if released_by is not None else ""
    if not plan_only and not actor:
        msg = "--released-by is required when running the pipeline (omit only with --plan)"
        raise PipelineConfigError(msg)

    steps = build_steps(
        instance_dir,
        sources,
        archives,
        out_dir=out_dir,
        released_by=actor or "<released-by>",
        note=note,
        python_executable=python_executable,
    )
    active_datasets = tuple(
        step.dataset for step in steps if step.kind == "release" and step.dataset is not None
    )

    compare_targets: dict[DatasetId, Path] = {}
    if compare_items:
        compare_targets = resolve_compare_targets(compare_items, active_datasets)

    if plan_only:
        print(
            format_plan(steps, sources, compare_targets=compare_targets or None),
            file=out,
            flush=True,
        )
        return PipelineRunResult(
            steps=steps,
            executed=(),
            release_labels={},
            release_dirs={},
            comparisons=(),
        )

    _check_out_dir_conflicts(out_dir, active_datasets, today=today)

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
        _check_complete_budget_release(step, result)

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
        )
        comparisons = compare_releases(resolved_baselines, release_dirs)
        print(format_comparisons(comparisons), file=out, flush=True)

    return PipelineRunResult(
        steps=steps,
        executed=tuple(executed),
        release_labels=release_labels,
        release_dirs=release_dirs,
        comparisons=comparisons,
    )


def discover_archive_instance(instances_root: Path) -> Path:
    """Locate the single instance directory under ``instances_root`` declaring ``[archives]``."""
    if not instances_root.is_dir():
        msg = f"Instances directory not found: {instances_root}"
        raise PipelineConfigError(msg)
    matches: list[Path] = []
    for candidate in sorted(instances_root.iterdir()):
        toml_path = candidate / "instance.toml"
        if not toml_path.is_file():
            continue
        raw = _read_toml(toml_path)
        if isinstance(raw.get("archives"), Mapping):
            matches.append(candidate)
    if len(matches) != 1:
        msg = (
            f"Expected exactly 1 instance with [archives] under {instances_root}, "
            f"found {len(matches)}; pass --instance explicitly"
        )
        raise PipelineConfigError(msg)
    return matches[0]


def resolve_test_archive_env(
    instance_dir: Path,
    *,
    environ: Mapping[str, str] | None = None,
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

    for env_var, candidate_keys in TEST_ARCHIVE_ENV_KEYS:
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
                raise PipelineConfigError(msg)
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
) -> int:
    """Validate every archive folder and run every test requesting an archive fixture."""
    archive_env = resolve_test_archive_env(instance_dir, environ=environ)
    merged_env = dict(environ)
    merged_env.update(archive_env)
    py = python_executable or sys.executable
    cmd = [py, "-m", "pytest", "-p", _ARCHIVE_PYTEST_PLUGIN, "packages", *extra_pytest_args]
    if runner is not None:
        return runner(cmd, merged_env)
    proc = subprocess.run(cmd, env=merged_env, check=False)
    return proc.returncode
