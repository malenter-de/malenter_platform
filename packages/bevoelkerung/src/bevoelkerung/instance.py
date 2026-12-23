"""Instance and population-source configuration reader and ARS-to-AGS mapping.

Reads an instance's ``instance.toml`` (via :mod:`malenter.instance`) and a
population source's ``sources/<id>.toml`` (its source metadata, format and
publisher file URLs). Supports both annual A I 2 workbooks (``format =
"workbook"``, the default) and regional-database time-series CSV exports
(``format = "timeline_csv"``). Every missing or malformed field raises
:class:`InstanceConfigError` naming both the file and the field. Knows no
municipality.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Literal

from malenter.instance import (
    AREA_LEVELS,
    ARS_PATTERN,
    ISO_DATE_PATTERN,
    URL_PREFIXES,
    AreaConfig,
    InstanceConfig,
    InstanceConfigError,
    ars_to_ags,
    field_error,
    load_instance,
    open_source_toml,
    optional_non_empty_str,
    parse_source_header,
    validate_url,
)

__all__ = [
    "AREA_LEVELS",
    "ARS_PATTERN",
    "ISO_DATE_PATTERN",
    "SOURCE_FORMATS",
    "URL_PREFIXES",
    "AreaConfig",
    "InstanceConfig",
    "InstanceConfigError",
    "SourceConfig",
    "SourceFormat",
    "ars_to_ags",
    "load_instance",
    "load_source",
]

SourceFormat = Literal["workbook", "timeline_csv"]
SOURCE_FORMATS = frozenset({"workbook", "timeline_csv"})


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
    toml_path, raw = open_source_toml(instance_dir, source_id)
    header = parse_source_header(
        raw,
        toml_path,
        dataset_id="bevoelkerung",
        allowed_formats=SOURCE_FORMATS,
        default_format="workbook",
    )
    source_format: SourceFormat = "timeline_csv" if header.format == "timeline_csv" else "workbook"

    area_name = optional_non_empty_str(raw, "area_name", toml_path, "area_name")
    workbook_source = optional_non_empty_str(raw, "workbook_source", toml_path, "workbook_source")
    if workbook_source is not None and source_format != "timeline_csv":
        raise field_error(
            toml_path,
            "workbook_source",
            "is only valid for format 'timeline_csv'",
        )

    files_raw = raw.get("files")
    if not isinstance(files_raw, Mapping) or not files_raw:
        raise field_error(toml_path, "files", "is missing or must be a non-empty table")

    parsed_files: dict[date, str] = {}
    export_url: str | None = None

    if source_format == "workbook":
        for raw_date, raw_url in files_raw.items():
            if not isinstance(raw_date, str) or not ISO_DATE_PATTERN.fullmatch(raw_date):
                raise field_error(
                    toml_path,
                    f"files.{raw_date}",
                    "key must be an ISO 8601 date (YYYY-MM-DD)",
                )
            try:
                ref_date = date.fromisoformat(raw_date)
            except ValueError as exc:
                raise field_error(
                    toml_path,
                    f"files.{raw_date}",
                    f"is not a valid calendar date: {exc}",
                ) from exc
            parsed_files[ref_date] = validate_url(raw_url, toml_path, f"files.{raw_date}")
    else:
        if "export" not in files_raw:
            raise field_error(toml_path, "files.export", "is missing")
        unknown_keys = sorted(k for k in files_raw if k != "export")
        if unknown_keys:
            raise field_error(
                toml_path,
                f"files.{unknown_keys[0]}",
                "is not supported for format 'timeline_csv' (expected only 'export')",
            )
        export_url = validate_url(files_raw["export"], toml_path, "files.export")

    return SourceConfig(
        id=header.id,
        title=header.title,
        publisher=header.publisher,
        address=header.address,
        licence=header.licence,
        terms=header.terms,
        files=parsed_files,
        toml_path=toml_path,
        format=source_format,
        export_url=export_url,
        area_name=area_name,
        workbook_source=workbook_source,
    )
