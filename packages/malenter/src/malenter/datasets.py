"""Discover and validate dataset manifests via ``malenter.datasets`` entry points.

Each application package declares a ``dataset.toml`` file beside its modules
(conforming to ``spec/dataset.schema.json``) and registers an entry point in
the ``malenter.datasets`` group naming its package. The core locates each
package folder and reads its TOML file directly without importing any
application or reader package.
"""

from __future__ import annotations

import importlib.metadata
import importlib.util
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from malenter._dataset_manifest import (
    COMMAND_STEPS,
    MODULE_RE,
    CommandSpec,
    CompareSpec,
    DatasetEntry,
    DatasetRegistryError,
    SourceSpec,
    TestArchiveSpec,
    load_dataset_manifest,
)

ENTRY_POINT_GROUP = "malenter.datasets"
MANIFEST_FILENAME = "dataset.toml"

__all__ = [
    "COMMAND_STEPS",
    "ENTRY_POINT_GROUP",
    "MANIFEST_FILENAME",
    "CommandSpec",
    "CompareSpec",
    "DatasetEntry",
    "DatasetRegistry",
    "DatasetRegistryError",
    "SourceSpec",
    "TestArchiveSpec",
    "archive_fixtures",
    "build_registry",
    "discover_datasets",
    "load_dataset_manifest",
    "test_archive_env_keys",
]


@dataclass(frozen=True)
class DatasetRegistry:
    """Ordered collection of validated dataset entries discovered from entry points."""

    entries: tuple[DatasetEntry, ...]
    by_id: Mapping[str, DatasetEntry]

    def ids(self) -> tuple[str, ...]:
        """Return dataset ids in declared ``order``."""
        return tuple(entry.id for entry in self.entries)

    def get(self, dataset_id: str) -> DatasetEntry | None:
        """Return the entry for ``dataset_id``, or ``None`` if not installed."""
        return self.by_id.get(dataset_id)

    def require(self, dataset_id: str) -> DatasetEntry:
        """Return the entry for ``dataset_id``, raising :class:`DatasetRegistryError` if absent."""
        entry = self.by_id.get(dataset_id)
        if entry is None:
            known = ", ".join(self.ids()) or "none"
            msg = f"Unknown or uninstalled dataset {dataset_id!r} (installed: {known})."
            raise DatasetRegistryError(msg)
        return entry

    def test_archive_env_keys(self) -> tuple[tuple[str, tuple[str, ...]], ...]:
        """Return ``(ENV_VAR, candidate_archive_keys)`` pairs in dataset order."""
        return tuple(
            (arch.env, arch.archive_keys) for entry in self.entries for arch in entry.test_archives
        )

    def archive_fixtures(self) -> frozenset[str]:
        """Return all pytest fixture names declared across installed datasets."""
        return frozenset(arch.fixture for entry in self.entries for arch in entry.test_archives)

    def workspace_package_dirs(self, root: Path | None = None) -> tuple[Path, ...]:
        """Return the enclosing package directory (containing ``pyproject.toml``) per dataset."""
        base = (root or Path.cwd()).resolve()
        dirs: list[Path] = []
        seen: set[Path] = set()
        for entry in self.entries:
            pkg_root = _find_pyproject_dir(entry.package_dir)
            if pkg_root is None or pkg_root in seen:
                continue
            seen.add(pkg_root)
            try:
                dirs.append(pkg_root.relative_to(base))
            except ValueError:
                dirs.append(pkg_root)
        return tuple(dirs)


def _find_pyproject_dir(start: Path) -> Path | None:
    current = start.resolve()
    for candidate in (current, *current.parents):
        if (candidate / "pyproject.toml").is_file():
            return candidate
    return None


def _locate_manifest_without_importing(ep: Any) -> Path:
    """Locate ``dataset.toml`` for entry point ``ep`` without importing its package."""
    raw_value = str(getattr(ep, "value", "")).strip()
    module_part, _, attr_part = raw_value.partition(":")
    module_part = module_part.strip()
    filename = attr_part.strip() or MANIFEST_FILENAME
    if not module_part or MODULE_RE.fullmatch(module_part) is None:
        raise DatasetRegistryError(
            f"Entry point {ep.name!r} in group {ENTRY_POINT_GROUP!r} has invalid target "
            f"{raw_value!r}; expected a Python package name."
        )
    if "/" in filename or "\\" in filename or filename in {".", ".."}:
        raise DatasetRegistryError(
            f"Entry point {ep.name!r} in group {ENTRY_POINT_GROUP!r} names invalid manifest "
            f"filename {filename!r}."
        )

    parts = module_part.split(".")
    top_pkg = parts[0]
    sub_parts = parts[1:]

    # Call find_spec on the top-level package name only: Python never imports
    # a top-level package when resolving its spec, whereas a dotted name would.
    spec = importlib.util.find_spec(top_pkg)
    checked: list[Path] = []
    if spec is not None:
        locations: list[Path] = []
        if spec.submodule_search_locations:
            locations.extend(Path(loc) for loc in spec.submodule_search_locations)
        elif spec.origin:
            locations.append(Path(spec.origin).parent)
        for base in locations:
            candidate = base.joinpath(*sub_parts, filename)
            checked.append(candidate)
            if candidate.is_file():
                return candidate

    dist = getattr(ep, "dist", None)
    if dist is not None:
        located_path = Path(dist.locate_file(Path(*parts, filename)))
        checked.append(located_path)
        if located_path.is_file():
            return located_path

    hint = str(checked[0]) if checked else f"{module_part}/{filename}"
    raise DatasetRegistryError(
        f"{hint}: dataset manifest declared by entry point {ep.name!r} "
        f"({ENTRY_POINT_GROUP}) was not found."
    )


def build_registry(entries: Sequence[DatasetEntry]) -> DatasetRegistry:
    """Validate cross-entry uniqueness and return an ordered :class:`DatasetRegistry`."""
    ordered = sorted(entries, key=lambda entry: (entry.order, entry.id, str(entry.manifest_path)))
    by_id: dict[str, DatasetEntry] = {}
    env_owners: dict[str, DatasetEntry] = {}
    fixture_owners: dict[str, DatasetEntry] = {}

    for entry in ordered:
        if entry.id in by_id:
            first = by_id[entry.id]
            raise DatasetRegistryError(
                f"{entry.manifest_path}: duplicate dataset id {entry.id!r} "
                f"(already declared in {first.manifest_path})."
            )
        by_id[entry.id] = entry

        for arch in entry.test_archives:
            if arch.env in env_owners:
                first = env_owners[arch.env]
                raise DatasetRegistryError(
                    f"{entry.manifest_path}: duplicate test_archives env {arch.env!r} "
                    f"(already declared in {first.manifest_path})."
                )
            env_owners[arch.env] = entry
            if arch.fixture in fixture_owners:
                first = fixture_owners[arch.fixture]
                raise DatasetRegistryError(
                    f"{entry.manifest_path}: duplicate test_archives fixture {arch.fixture!r} "
                    f"(already declared in {first.manifest_path})."
                )
            fixture_owners[arch.fixture] = entry

    return DatasetRegistry(entries=tuple(ordered), by_id=by_id)


def discover_datasets(entry_points: Sequence[Any] | None = None) -> DatasetRegistry:
    """Discover and validate every installed dataset via ``malenter.datasets`` entry points."""
    eps = (
        list(entry_points)
        if entry_points is not None
        else list(importlib.metadata.entry_points(group=ENTRY_POINT_GROUP))
    )
    loaded: list[DatasetEntry] = []
    seen_manifests: set[Path] = set()
    for ep in sorted(
        eps, key=lambda item: (str(getattr(item, "name", "")), str(getattr(item, "value", "")))
    ):
        manifest_path = _locate_manifest_without_importing(ep)
        resolved = manifest_path.resolve()
        if resolved in seen_manifests:
            continue
        seen_manifests.add(resolved)
        loaded.append(load_dataset_manifest(resolved))
    return build_registry(loaded)


def test_archive_env_keys(
    registry: DatasetRegistry | None = None,
) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """Return ``(ENV_VAR, candidate_keys)`` tuples declared by installed datasets."""
    reg = registry if registry is not None else discover_datasets()
    return reg.test_archive_env_keys()


def archive_fixtures(registry: DatasetRegistry | None = None) -> frozenset[str]:
    """Return pytest archive fixture names declared by installed datasets."""
    reg = registry if registry is not None else discover_datasets()
    return reg.archive_fixtures()
