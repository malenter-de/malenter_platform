"""Instance and population-source configuration reader and ARS-to-AGS mapping.

Reads an instance's ``instance.toml`` (its ``[area]`` declaration) and a
population source's ``sources/<id>.toml`` (its source metadata, format and
publisher file URLs). Supports both annual A I 2 workbooks (``format =
"workbook"``, the default) and regional-database time-series CSV exports
(``format = "timeline_csv"``). Every missing or malformed field raises
:class:`InstanceConfigError` naming both the file and the field. Knows no
municipality.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Literal

from malenter.register import DatasetConfig, parse_datasets

SourceFormat = Literal["workbook", "timeline_csv"]

AREA_LEVELS = frozenset({"municipality"})
SOURCE_FORMATS = frozenset({"workbook", "timeline_csv"})
ARS_PATTERN = re.compile(r"^\d{12}$")
ISO_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")
URL_PREFIXES = ("https://", "http://")


class InstanceConfigError(ValueError):
    """Raised when an instance or population source configuration file is invalid."""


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
    project_name: str | None = None
    datasets: tuple[DatasetConfig, ...] = ()


@dataclass(frozen=True)
class SourceConfig:
    """Validated population source declaration from ``sources/<id>.toml``."""

    id: str
    title: str
    publisher: str
    address: str
    licence: str | None
    terms: str | None
    files: Mapping[date, str]
    toml_path: Path
    format: SourceFormat = "workbook"
    export_url: str | None = None
    area_name: str | None = field(default=None)
    workbook_source: str | None = field(default=None)

    def url_for(self, reference_date: date) -> str:
        """Return the publisher's official file URL for ``reference_date``.

        Args:
            reference_date: Reference date read from the population workbook.

        Returns:
            The declared official URL for that reference date.

        Raises:
            InstanceConfigError: If ``reference_date`` has no URL declared in
                ``[files]``.
        """
        url = self.files.get(reference_date)
        if url is None:
            msg = (
                f"{self.toml_path}: no file URL declared under [files] for reference date "
                f"{reference_date.isoformat()} (source {self.id!r})"
            )
            raise InstanceConfigError(msg)
        return url

    def url_for_export(self) -> str:
        """Return the publisher's official export URL for a ``timeline_csv`` source.

        Returns:
            The declared ``[files].export`` URL.

        Raises:
            InstanceConfigError: If no ``export`` URL is declared under ``[files]``.
        """
        if self.export_url is None:
            msg = f"{self.toml_path}: no 'export' URL declared under [files] (source {self.id!r})"
            raise InstanceConfigError(msg)
        return self.export_url


def ars_to_ags(ars: str) -> str:
    """Derive the 8-digit AGS (Amtlicher Gemeindeschlüssel) from a 12-digit ARS.

    In Germany's official 12-digit regional key (Amtlicher Regionalschlüssel,
    ARS), digits 1-2 identify the federal state, digit 3 the administrative
    region, digits 4-5 the district, digits 6-9 the municipal association
    (Gemeindeverband / Amt), and digits 10-12 the municipality. The 8-digit AGS
    drops the 4-digit association segment: ``ars[:5] + ars[9:]``.

    Args:
        ars: 12-digit ASCII regional key from ``core.area.ars``.

    Returns:
        The corresponding 8-digit AGS string.

    Raises:
        ValueError: If ``ars`` is not exactly 12 ASCII digits.
    """
    if not isinstance(ars, str) or not ars.isascii() or not ARS_PATTERN.fullmatch(ars):
        msg = f"ARS must be 12 digits, got {ars!r}"
        raise ValueError(msg)
    return ars[:5] + ars[9:]


def _field_error(path: Path, field_name: str, reason: str) -> InstanceConfigError:
    return InstanceConfigError(f"{path}: field {field_name!r} {reason}")


def _require_non_empty_str(
    mapping: Mapping[str, Any], key: str, path: Path, field_name: str
) -> str:
    if key not in mapping:
        raise _field_error(path, field_name, "is missing")
    value = mapping[key]
    if not isinstance(value, str) or not value.strip():
        raise _field_error(path, field_name, "must be a non-empty string")
    return value.strip()


def _optional_non_empty_str(
    mapping: Mapping[str, Any], key: str, path: Path, field_name: str
) -> str | None:
    if key not in mapping:
        return None
    value = mapping[key]
    if not isinstance(value, str) or not value.strip():
        raise _field_error(path, field_name, "must be a non-empty string")
    return value.strip()


def _validate_url(raw_url: Any, path: Path, field_name: str) -> str:
    if not isinstance(raw_url, str) or not raw_url.strip():
        raise _field_error(path, field_name, "must be a non-empty URL string")
    url = raw_url.strip()
    if not url.startswith(URL_PREFIXES):
        raise _field_error(
            path,
            field_name,
            f"must start with http:// or https://, got {url!r}",
        )
    return url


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


def load_instance(instance_dir: Path) -> InstanceConfig:
    """Read and validate ``<instance_dir>/instance.toml``.

    Args:
        instance_dir: Path to the instance directory (for example ``instances/<name>``).

    Returns:
        The validated :class:`InstanceConfig`.

    Raises:
        InstanceConfigError: If ``instance.toml`` is missing or its ``[area]``
            section is malformed.
    """
    path = instance_dir / "instance.toml"
    raw = _read_toml(path)

    area_raw = raw.get("area")
    if not isinstance(area_raw, Mapping):
        raise _field_error(path, "area", "is missing or not a table")

    ars = _require_non_empty_str(area_raw, "ars", path, "area.ars")
    if not ars.isascii() or not ARS_PATTERN.fullmatch(ars):
        raise _field_error(path, "area.ars", f"must be 12 digits, got {ars!r}")

    name = _require_non_empty_str(area_raw, "name", path, "area.name")
    level = _require_non_empty_str(area_raw, "level", path, "area.level")
    if level not in AREA_LEVELS:
        allowed = ", ".join(sorted(AREA_LEVELS))
        raise _field_error(path, "area.level", f"must be one of ({allowed}), got {level!r}")

    project_name: str | None = None
    if "project" in raw:
        project_raw = raw["project"]
        if not isinstance(project_raw, Mapping):
            raise _field_error(path, "project", "must be a table")
        project_name = _optional_non_empty_str(project_raw, "name", path, "project.name")

    datasets = parse_datasets(raw, path, error_type=InstanceConfigError)

    return InstanceConfig(
        root=instance_dir,
        area=AreaConfig(ars=ars, name=name, level=level),
        project_name=project_name,
        datasets=datasets,
    )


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
    """Read and validate a population source declaration under ``<instance_dir>/sources/``.

    Looks for ``<instance_dir>/sources/<source_id>.toml`` first and falls back to
    scanning ``sources/*.toml`` for a file declaring ``id = source_id``.

    Args:
        instance_dir: Path to the instance directory.
        source_id: Source filename stem or declared ``id``.

    Returns:
        The validated :class:`SourceConfig`.

    Raises:
        InstanceConfigError: If the file is missing or any required field or
            ``[files]`` entry is invalid.
    """
    if not source_id or not source_id.strip():
        msg = f"{instance_dir / 'sources'}: field 'source' must be a non-empty string"
        raise InstanceConfigError(msg)

    toml_path = _resolve_source_toml(instance_dir, source_id.strip())
    raw = _read_toml(toml_path)

    declared_dataset = _optional_non_empty_str(raw, "dataset", toml_path, "dataset")
    if declared_dataset is not None and declared_dataset != "bevoelkerung":
        raise _field_error(
            toml_path,
            "dataset",
            f"belongs to dataset {declared_dataset!r}, not 'bevoelkerung'",
        )
    declared_id = _require_non_empty_str(raw, "id", toml_path, "id")
    raw_format = _optional_non_empty_str(raw, "format", toml_path, "format") or "workbook"
    if raw_format not in SOURCE_FORMATS:
        allowed = ", ".join(sorted(SOURCE_FORMATS))
        raise _field_error(toml_path, "format", f"must be one of ({allowed}), got {raw_format!r}")
    source_format: SourceFormat = "timeline_csv" if raw_format == "timeline_csv" else "workbook"

    address = _optional_non_empty_str(raw, "address", toml_path, "address")
    base = _optional_non_empty_str(raw, "base", toml_path, "base")
    resolved_address = address or base
    if resolved_address is None:
        raise _field_error(toml_path, "address", "is missing (provide 'address' or 'base')")

    title = _require_non_empty_str(raw, "title", toml_path, "title")
    publisher = _require_non_empty_str(raw, "publisher", toml_path, "publisher")
    licence = _optional_non_empty_str(raw, "licence", toml_path, "licence")
    terms = _optional_non_empty_str(raw, "terms", toml_path, "terms")
    area_name = _optional_non_empty_str(raw, "area_name", toml_path, "area_name")
    workbook_source = _optional_non_empty_str(raw, "workbook_source", toml_path, "workbook_source")
    if workbook_source is not None and source_format != "timeline_csv":
        raise _field_error(
            toml_path,
            "workbook_source",
            "is only valid for format 'timeline_csv'",
        )

    files_raw = raw.get("files")
    if not isinstance(files_raw, Mapping) or not files_raw:
        raise _field_error(toml_path, "files", "is missing or must be a non-empty table")

    parsed_files: dict[date, str] = {}
    export_url: str | None = None

    if source_format == "workbook":
        for raw_date, raw_url in files_raw.items():
            if not isinstance(raw_date, str) or not ISO_DATE_PATTERN.fullmatch(raw_date):
                raise _field_error(
                    toml_path,
                    f"files.{raw_date}",
                    "key must be an ISO 8601 date (YYYY-MM-DD)",
                )
            try:
                ref_date = date.fromisoformat(raw_date)
            except ValueError as exc:
                raise _field_error(
                    toml_path,
                    f"files.{raw_date}",
                    f"is not a valid calendar date: {exc}",
                ) from exc
            parsed_files[ref_date] = _validate_url(raw_url, toml_path, f"files.{raw_date}")
    else:
        if "export" not in files_raw:
            raise _field_error(toml_path, "files.export", "is missing")
        unknown_keys = sorted(k for k in files_raw if k != "export")
        if unknown_keys:
            raise _field_error(
                toml_path,
                f"files.{unknown_keys[0]}",
                "is not supported for format 'timeline_csv' (expected only 'export')",
            )
        export_url = _validate_url(files_raw["export"], toml_path, "files.export")

    return SourceConfig(
        id=declared_id,
        title=title,
        publisher=publisher,
        address=resolved_address,
        licence=licence,
        terms=terms,
        files=parsed_files,
        toml_path=toml_path,
        format=source_format,
        export_url=export_url,
        area_name=area_name,
        workbook_source=workbook_source,
    )
