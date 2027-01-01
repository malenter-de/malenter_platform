"""Strict TOML parsing and validation for package ``dataset.toml`` manifests.

Validates every manifest against the contract in ``spec/dataset.schema.json``
(unknown fields, required fields, identifier/flag patterns, compare-file groups,
and per-step command placeholders), raising :class:`DatasetRegistryError` with
a sentence naming the manifest file before anything runs.
"""

from __future__ import annotations

import re
import string
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

COMMAND_STEPS = ("register", "load", "release", "freeze", "proof")

_TOP_LEVEL_KEYS = frozenset({"id", "order", "source", "commands", "compare", "test_archives"})
_SOURCE_KEYS = frozenset({"require_year", "year_flag", "kind_year_flags", "sources_provider"})
_COMMAND_KEYS = frozenset({"module", "subcommand", "recipe", "args"})
_REGISTER_COMMAND_KEYS = _COMMAND_KEYS | frozenset({"registers_all"})
_RELEASE_COMMAND_KEYS = _COMMAND_KEYS | frozenset({"note_args"})
_COMMAND_STEP_SET = frozenset(COMMAND_STEPS)
_COMPARE_KEYS = frozenset({"required", "optional", "when_in_baseline"})
_TEST_ARCHIVE_KEYS = frozenset({"env", "archive_keys", "fixture"})

_ID_RE = re.compile(r"^[a-z][a-z0-9_-]*$")
_FLAG_RE = re.compile(r"^--?[A-Za-z0-9][A-Za-z0-9_-]*$")
MODULE_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*$")
_PROVIDER_RE = re.compile(
    r"^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*:[A-Za-z_][A-Za-z0-9_]*$"
)
_RECIPE_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
_ENV_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
_FIXTURE_RE = re.compile(r"^[a-z_][a-z0-9_]*$")

_ALLOWED_PLACEHOLDERS: Mapping[str, frozenset[str]] = {
    "register": frozenset({"instance"}),
    "load": frozenset({"instance", "source", "fetched_at", "file"}),
    "release": frozenset({"instance", "out", "released_by"}),
    "release_note": frozenset({"instance", "out", "released_by", "note"}),
    "freeze": frozenset({"instance", "out", "release", "release_dir", "api_out"}),
    "proof": frozenset({"instance", "out", "release", "release_dir", "archive", "report"}),
}

_FORMATTER = string.Formatter()


class DatasetRegistryError(ValueError):
    """Raised when a dataset entry point or ``dataset.toml`` manifest is invalid."""


@dataclass(frozen=True)
class SourceSpec:
    """What a source document entry must provide for a dataset's load step."""

    require_year: bool = False
    year_flag: str | None = None
    kind_year_flags: Mapping[str, str] = field(default_factory=dict)
    sources_provider: str | None = None

    @property
    def has_year_flag(self) -> bool:
        """Return whether a year flag can be resolved for documents of this dataset."""
        return self.year_flag is not None or bool(self.kind_year_flags)

    def resolve_year_flag(self, kind: str | None, *, path: Path, field: str) -> str:
        """Resolve the CLI year flag for a document ``kind``."""
        if kind is not None and kind in self.kind_year_flags:
            return self.kind_year_flags[kind]
        if self.year_flag is not None:
            return self.year_flag
        allowed = ", ".join(sorted(self.kind_year_flags))
        msg = (
            f"{path}: field {field!r} must be one of ({allowed}) to select a year flag, "
            f"got {kind!r}"
        )
        raise DatasetRegistryError(msg)


@dataclass(frozen=True)
class CommandSpec:
    """Declarative subprocess command specification for one dataset pipeline step."""

    step: str
    module: str
    subcommand: tuple[str, ...]
    recipe: str | None
    args: tuple[str, ...]
    note_args: tuple[str, ...] = ()
    registers_all: bool = False

    def module_invocation(self, python_executable: str) -> tuple[str, ...]:
        """Return the base ``(python, '-m', module, *subcommand)`` prefix."""
        return (python_executable, "-m", self.module, *self.subcommand)

    def render_args(
        self, values: Mapping[str, str], *, include_note: bool = False
    ) -> tuple[str, ...]:
        """Substitute placeholders into ``args`` (and ``note_args`` when requested)."""
        templates = (*self.args, *self.note_args) if include_note else self.args
        return tuple(_render_template(arg, values) for arg in templates)

    def build_command(
        self, python_executable: str, values: Mapping[str, str], *, include_note: bool = False
    ) -> tuple[str, ...]:
        """Build the full subprocess command vector for this step."""
        return (
            *self.module_invocation(python_executable),
            *self.render_args(values, include_note=include_note),
        )

    def build_repeat_command(
        self, dataset_id: str, values: Mapping[str, str], *, include_note: bool = False
    ) -> tuple[str, ...]:
        """Build the operator-facing ``just`` repeat command for this step."""
        rendered = self.render_args(values, include_note=include_note)
        if self.recipe is not None:
            return ("just", self.recipe, *rendered)
        return ("just", "dataset", dataset_id, self.step, *rendered)


@dataclass(frozen=True)
class CompareSpec:
    """Released files compared byte by byte between two releases, in three groups."""

    required: tuple[str, ...]
    optional: tuple[str, ...] = ()
    when_in_baseline: tuple[str, ...] = ()


@dataclass(frozen=True)
class TestArchiveSpec:
    """Test-archive environment variable, instance archive keys and pytest fixture."""

    env: str
    archive_keys: tuple[str, ...]
    fixture: str


@dataclass(frozen=True)
class DatasetEntry:
    """Validated metadata and commands read from one package's ``dataset.toml``."""

    id: str
    order: int
    manifest_path: Path
    package_dir: Path
    source: SourceSpec
    register: CommandSpec | None
    load: CommandSpec
    release: CommandSpec | None
    freeze: CommandSpec | None
    proof: CommandSpec | None
    compare: CompareSpec | None
    test_archives: tuple[TestArchiveSpec, ...]

    def command_for(self, step: str) -> CommandSpec | None:
        """Return the :class:`CommandSpec` for ``step``, or ``None`` if not declared."""
        mapping: dict[str, CommandSpec | None] = {
            "register": self.register,
            "load": self.load,
            "release": self.release,
            "freeze": self.freeze,
            "proof": self.proof,
        }
        return mapping.get(step)


def _reject_unknown_keys(
    mapping: Mapping[str, Any], allowed: frozenset[str], path: Path, section: str | None = None
) -> None:
    unknown = sorted(set(mapping) - allowed)
    if unknown:
        field = f"{section}.{unknown[0]}" if section else unknown[0]
        msg = f"{path}: unknown field {field!r} (allowed: {', '.join(sorted(allowed))})."
        raise DatasetRegistryError(msg)


def _require_str(
    mapping: Mapping[str, Any],
    key: str,
    path: Path,
    field: str,
    *,
    pattern: re.Pattern[str] | None = None,
    pattern_hint: str | None = None,
) -> str:
    if key not in mapping:
        raise DatasetRegistryError(f"{path}: required field {field!r} is missing.")
    value = mapping[key]
    if not isinstance(value, str) or not value.strip():
        raise DatasetRegistryError(f"{path}: field {field!r} must be a non-empty string.")
    cleaned = value.strip()
    if pattern is not None and pattern.fullmatch(cleaned) is None:
        detail = f" ({pattern_hint})" if pattern_hint else ""
        raise DatasetRegistryError(
            f"{path}: field {field!r} has invalid value {cleaned!r}{detail}."
        )
    return cleaned


def _optional_str(
    mapping: Mapping[str, Any],
    key: str,
    path: Path,
    field: str,
    *,
    pattern: re.Pattern[str] | None = None,
    pattern_hint: str | None = None,
) -> str | None:
    if key not in mapping:
        return None
    return _require_str(mapping, key, path, field, pattern=pattern, pattern_hint=pattern_hint)


def _require_str_list(
    mapping: Mapping[str, Any],
    key: str,
    path: Path,
    field: str,
    *,
    required: bool,
    min_items: int = 0,
    unique: bool = False,
) -> tuple[str, ...]:
    if key not in mapping:
        if required:
            raise DatasetRegistryError(f"{path}: required field {field!r} is missing.")
        return ()
    raw = mapping[key]
    if not isinstance(raw, list):
        raise DatasetRegistryError(f"{path}: field {field!r} must be a list of strings.")
    items: list[str] = []
    seen: set[str] = set()
    for idx, entry in enumerate(raw):
        if not isinstance(entry, str) or not entry.strip():
            raise DatasetRegistryError(
                f"{path}: field {f'{field}[{idx}]'!r} must be a non-empty string."
            )
        cleaned = entry.strip()
        if unique and cleaned in seen:
            raise DatasetRegistryError(f"{path}: field {field!r} contains duplicate {cleaned!r}.")
        seen.add(cleaned)
        items.append(cleaned)
    if len(items) < min_items:
        raise DatasetRegistryError(
            f"{path}: field {field!r} must contain at least {min_items} item(s)."
        )
    return tuple(items)


def _validate_filename(value: str, path: Path, field: str) -> None:
    if "/" in value or "\\" in value or value in {".", ".."}:
        raise DatasetRegistryError(
            f"{path}: field {field!r} must be a plain filename without path separators, "
            f"got {value!r}."
        )


def _validate_placeholders(
    args: Sequence[str], allowed: frozenset[str], path: Path, field: str
) -> None:
    for idx, template in enumerate(args):
        item_field = f"{field}[{idx}]"
        try:
            parsed = list(_FORMATTER.parse(template))
        except ValueError as exc:
            msg = f"{path}: field {item_field!r} has malformed placeholder syntax in {template!r}: {exc}."
            raise DatasetRegistryError(msg) from exc
        for _literal, field_name, format_spec, conversion in parsed:
            if field_name is None:
                continue
            if not field_name or format_spec or conversion:
                raise DatasetRegistryError(
                    f"{path}: field {item_field!r} contains unsupported placeholder syntax "
                    f"in {template!r}; use plain '{{name}}' placeholders."
                )
            if field_name not in allowed:
                known = ", ".join(f"{{{name}}}" for name in sorted(allowed))
                raise DatasetRegistryError(
                    f"{path}: field {item_field!r} uses placeholder '{{{field_name}}}' "
                    f"which nothing fills (available here: {known})."
                )


def _render_template(template: str, values: Mapping[str, str]) -> str:
    parts: list[str] = []
    for literal, field_name, _format_spec, _conversion in _FORMATTER.parse(template):
        parts.append(literal)
        if field_name is not None:
            parts.append(values[field_name])
    return "".join(parts)


def _parse_source(raw: Mapping[str, Any], path: Path) -> SourceSpec:
    if "source" not in raw:
        return SourceSpec()
    section = raw["source"]
    if not isinstance(section, Mapping):
        raise DatasetRegistryError(f"{path}: field 'source' must be a table.")
    _reject_unknown_keys(section, _SOURCE_KEYS, path, "source")

    raw_req_year = section.get("require_year", False)
    if not isinstance(raw_req_year, bool):
        raise DatasetRegistryError(f"{path}: field 'source.require_year' must be a boolean.")

    year_flag = _optional_str(
        section, "year_flag", path, "source.year_flag", pattern=_FLAG_RE, pattern_hint="CLI flag"
    )
    kind_year_flags: dict[str, str] = {}
    if "kind_year_flags" in section:
        raw_map = section["kind_year_flags"]
        if not isinstance(raw_map, Mapping):
            raise DatasetRegistryError(f"{path}: field 'source.kind_year_flags' must be a table.")
        for kind in raw_map:
            if not isinstance(kind, str) or not kind.strip():
                raise DatasetRegistryError(
                    f"{path}: 'source.kind_year_flags' keys must be non-empty strings."
                )
            cleaned_flag = _require_str(
                raw_map,
                kind,
                path,
                f"source.kind_year_flags.{kind}",
                pattern=_FLAG_RE,
                pattern_hint="CLI flag",
            )
            kind_year_flags[kind.strip()] = cleaned_flag

    sources_provider = _optional_str(
        section,
        "sources_provider",
        path,
        "source.sources_provider",
        pattern=_PROVIDER_RE,
        pattern_hint="Python module:callable",
    )
    return SourceSpec(
        require_year=raw_req_year,
        year_flag=year_flag,
        kind_year_flags=kind_year_flags,
        sources_provider=sources_provider,
    )


def _parse_command(
    raw_commands: Mapping[str, Any], step: str, path: Path, *, source: SourceSpec, required: bool
) -> CommandSpec | None:
    if step not in raw_commands:
        if required:
            raise DatasetRegistryError(f"{path}: required section 'commands.{step}' is missing.")
        return None
    section = raw_commands[step]
    prefix = f"commands.{step}"
    if not isinstance(section, Mapping):
        raise DatasetRegistryError(f"{path}: section {prefix!r} must be a table.")
    if step == "release":
        allowed_keys = _RELEASE_COMMAND_KEYS
    elif step == "register":
        allowed_keys = _REGISTER_COMMAND_KEYS
    else:
        allowed_keys = _COMMAND_KEYS
    _reject_unknown_keys(section, allowed_keys, path, prefix)

    module = _require_str(
        section, "module", path, f"{prefix}.module", pattern=MODULE_RE, pattern_hint="Python module"
    )
    subcommand = _require_str_list(
        section, "subcommand", path, f"{prefix}.subcommand", required=False
    )
    recipe = _optional_str(
        section, "recipe", path, f"{prefix}.recipe", pattern=_RECIPE_RE, pattern_hint="just recipe"
    )
    args = _require_str_list(section, "args", path, f"{prefix}.args", required=True)

    allowed_placeholders = set(_ALLOWED_PLACEHOLDERS[step])
    if step == "load":
        if source.require_year:
            allowed_placeholders.add("year")
        if source.has_year_flag:
            allowed_placeholders.add("year_flag")
    _validate_placeholders(args, frozenset(allowed_placeholders), path, f"{prefix}.args")

    note_args: tuple[str, ...] = ()
    if step == "release":
        note_args = _require_str_list(
            section, "note_args", path, f"{prefix}.note_args", required=False
        )
        _validate_placeholders(
            note_args, _ALLOWED_PLACEHOLDERS["release_note"], path, f"{prefix}.note_args"
        )

    registers_all = False
    if step == "register" and "registers_all" in section:
        raw_registers_all = section["registers_all"]
        if not isinstance(raw_registers_all, bool):
            raise DatasetRegistryError(f"{path}: field '{prefix}.registers_all' must be a boolean.")
        registers_all = raw_registers_all

    return CommandSpec(
        step=step,
        module=module,
        subcommand=subcommand,
        recipe=recipe,
        args=args,
        note_args=note_args,
        registers_all=registers_all,
    )


def _parse_compare(raw: Mapping[str, Any], path: Path) -> CompareSpec:
    section = raw.get("compare")
    if not isinstance(section, Mapping):
        raise DatasetRegistryError(f"{path}: required section 'compare' is missing or not a table.")
    _reject_unknown_keys(section, _COMPARE_KEYS, path, "compare")

    required = _require_str_list(
        section, "required", path, "compare.required", required=True, min_items=1, unique=True
    )
    optional = _require_str_list(
        section, "optional", path, "compare.optional", required=False, unique=True
    )
    when_in_baseline = _require_str_list(
        section, "when_in_baseline", path, "compare.when_in_baseline", required=False, unique=True
    )
    seen: dict[str, str] = {}
    for group_name, files in (
        ("required", required),
        ("optional", optional),
        ("when_in_baseline", when_in_baseline),
    ):
        for fname in files:
            _validate_filename(fname, path, f"compare.{group_name}")
            if fname in seen:
                raise DatasetRegistryError(
                    f"{path}: compare file {fname!r} appears in both "
                    f"'compare.{seen[fname]}' and 'compare.{group_name}'."
                )
            seen[fname] = group_name
    return CompareSpec(required=required, optional=optional, when_in_baseline=when_in_baseline)


def _parse_test_archives(raw: Mapping[str, Any], path: Path) -> tuple[TestArchiveSpec, ...]:
    if "test_archives" not in raw:
        return ()
    entries = raw["test_archives"]
    if not isinstance(entries, list):
        raise DatasetRegistryError(f"{path}: field 'test_archives' must be a list of tables.")
    parsed: list[TestArchiveSpec] = []
    for idx, entry in enumerate(entries):
        prefix = f"test_archives[{idx}]"
        if not isinstance(entry, Mapping):
            raise DatasetRegistryError(f"{path}: {prefix} must be a table.")
        _reject_unknown_keys(entry, _TEST_ARCHIVE_KEYS, path, prefix)
        env = _require_str(
            entry, "env", path, f"{prefix}.env", pattern=_ENV_RE, pattern_hint="env var name"
        )
        archive_keys = _require_str_list(
            entry,
            "archive_keys",
            path,
            f"{prefix}.archive_keys",
            required=True,
            min_items=1,
            unique=True,
        )
        fixture = _require_str(
            entry, "fixture", path, f"{prefix}.fixture", pattern=_FIXTURE_RE, pattern_hint="fixture"
        )
        parsed.append(TestArchiveSpec(env=env, archive_keys=archive_keys, fixture=fixture))
    return tuple(parsed)


def load_dataset_manifest(path: Path) -> DatasetEntry:
    """Read and strictly validate one ``dataset.toml`` manifest file."""
    if not path.is_file():
        raise DatasetRegistryError(f"{path}: dataset manifest file not found.")
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        msg = f"{path}: failed to parse dataset manifest TOML: {exc}."
        raise DatasetRegistryError(msg) from exc
    if not isinstance(raw, dict):
        raise DatasetRegistryError(f"{path}: dataset manifest must be a TOML table at top level.")

    _reject_unknown_keys(raw, _TOP_LEVEL_KEYS, path)
    dataset_id = _require_str(raw, "id", path, "id", pattern=_ID_RE, pattern_hint="dataset id")
    raw_order = raw.get("order")
    if isinstance(raw_order, bool) or not isinstance(raw_order, int) or raw_order <= 0:
        raise DatasetRegistryError(
            f"{path}: field 'order' must be a positive integer, got {raw_order!r}."
        )

    source = _parse_source(raw, path)
    raw_commands = raw.get("commands")
    if not isinstance(raw_commands, Mapping):
        raise DatasetRegistryError(
            f"{path}: required section 'commands' is missing or not a table."
        )
    _reject_unknown_keys(raw_commands, _COMMAND_STEP_SET, path, "commands")

    register_cmd = _parse_command(raw_commands, "register", path, source=source, required=False)
    load_cmd = _parse_command(raw_commands, "load", path, source=source, required=True)
    release_cmd = _parse_command(raw_commands, "release", path, source=source, required=False)
    freeze_cmd = _parse_command(raw_commands, "freeze", path, source=source, required=False)
    proof_cmd = _parse_command(raw_commands, "proof", path, source=source, required=False)
    assert load_cmd is not None

    if release_cmd is None:
        if freeze_cmd is not None:
            raise DatasetRegistryError(
                f"{path}: section 'commands.freeze' requires 'commands.release'."
            )
        if proof_cmd is not None:
            raise DatasetRegistryError(
                f"{path}: section 'commands.proof' requires 'commands.release'."
            )
        if "compare" in raw:
            raise DatasetRegistryError(f"{path}: section 'compare' requires 'commands.release'.")
        compare_spec: CompareSpec | None = None
    else:
        compare_spec = _parse_compare(raw, path)

    resolved_path = path.resolve()
    return DatasetEntry(
        id=dataset_id,
        order=raw_order,
        manifest_path=resolved_path,
        package_dir=resolved_path.parent,
        source=source,
        register=register_cmd,
        load=load_cmd,
        release=release_cmd,
        freeze=freeze_cmd,
        proof=proof_cmd,
        compare=compare_spec,
        test_archives=_parse_test_archives(raw, path),
    )
