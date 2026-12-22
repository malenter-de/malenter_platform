"""Instance and finance-statistics source configuration reader and ARS-to-AGS mapping.

Reads an instance's ``instance.toml`` (its ``[area]`` declaration) and a
finance-statistics source's ``sources/<id>.toml`` (its source metadata, format,
declared area name for Wegweiser CSVs, publisher file URLs, and optional
document-proven ``[[breaks]]`` declarations). Every missing or malformed field
raises :class:`InstanceConfigError` naming both the file and the field. Knows
no municipality.
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, cast

from finanzstatistik.indicators import (
    ALLOWED_BREAK_KINDS,
    BreakKind,
    UnknownIndicatorError,
    require_indicator,
)
from malenter.register import DatasetConfig, parse_datasets

SourceFormat = Literal[
    "debt_xlsx",
    "debt_pdf",
    "debt_table",
    "wegweiser_csv",
    "realsteuer_xlsx",
    "realsteuer_csv",
    "realsteuer_table",
    "bylaw_pdf",
    "bylaw_csv",
    "bylaw_table",
]

AREA_LEVELS = frozenset({"municipality"})
YEAR_INDEXED_FORMATS = frozenset(
    {
        "debt_xlsx",
        "debt_pdf",
        "debt_table",
        "realsteuer_xlsx",
        "realsteuer_csv",
        "realsteuer_table",
        "bylaw_pdf",
        "bylaw_csv",
        "bylaw_table",
    }
)
SOURCE_FORMATS = YEAR_INDEXED_FORMATS | frozenset({"wegweiser_csv"})
ARS_PATTERN = re.compile(r"^\d{12}$")
STATE_CODE_PATTERN = re.compile(r"^\d{2}$")
YEAR_PATTERN = re.compile(r"^\d{4}$")
URL_PREFIXES = ("https://", "http://")
_MIN_BREAK_YEAR = 1900
_MAX_BREAK_YEAR = 2200


class InstanceConfigError(ValueError):
    """Raised when an instance or finance-statistics source configuration file is invalid."""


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
class SeriesBreakConfig:
    """Validated ``[[breaks]]`` entry from a finance-statistics source TOML."""

    fiscal_year: int
    kind: BreakKind
    indicators: tuple[str, ...]
    text_de: str
    text_en: str


@dataclass(frozen=True)
class SourceConfig:
    """Validated finance-statistics source declaration from ``sources/<id>.toml``."""

    id: str
    format: SourceFormat
    title: str
    publisher: str
    address: str
    licence: str | None
    terms: str | None
    area_name: str | None
    year_urls: Mapping[int, str]
    export_url: str | None
    definitions_url: str | None
    toml_path: Path
    state_code: str | None = None
    breaks: tuple[SeriesBreakConfig, ...] = ()

    def url_for_year(self, fiscal_year: int) -> str:
        """Return the publisher's official file URL for ``fiscal_year``."""
        url = self.year_urls.get(fiscal_year)
        if url is None:
            msg = (
                f"{self.toml_path}: no file URL declared under [files] for fiscal year "
                f"{fiscal_year} (source {self.id!r})"
            )
            raise InstanceConfigError(msg)
        return url

    def url_for_export(self) -> str:
        """Return the publisher's official export URL for a single-file export source."""
        if self.export_url is None:
            msg = f"{self.toml_path}: no 'export' URL declared under [files] (source {self.id!r})"
            raise InstanceConfigError(msg)
        return self.export_url


def ars_to_ags(ars: str) -> str:
    """Derive the 8-digit AGS (Amtlicher Gemeindeschlüssel) from a 12-digit ARS.

    Drops the 4-digit municipal association segment (positions 6-9):
    ``ars[:5] + ars[9:]``.
    """
    if not isinstance(ars, str) or not ars.isascii() or not ARS_PATTERN.fullmatch(ars):
        msg = f"ARS must be 12 digits, got {ars!r}"
        raise ValueError(msg)
    return ars[:5] + ars[9:]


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


def _validate_url(raw_url: Any, path: Path, field: str) -> str:
    if not isinstance(raw_url, str) or not raw_url.strip():
        raise _field_error(path, field, "must be a non-empty URL string")
    url = raw_url.strip()
    if not url.startswith(URL_PREFIXES):
        raise _field_error(path, field, f"must start with http:// or https://, got {url!r}")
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


def _parse_breaks(raw: Mapping[str, Any], toml_path: Path) -> tuple[SeriesBreakConfig, ...]:
    if "breaks" not in raw:
        return ()
    raw_breaks = raw["breaks"]
    if not isinstance(raw_breaks, list):
        raise _field_error(toml_path, "breaks", "must be an array of tables ([[breaks]])")

    parsed: list[SeriesBreakConfig] = []
    seen_keys: set[tuple[str, int, str]] = set()
    for idx, entry in enumerate(raw_breaks):
        prefix = f"breaks[{idx}]"
        if not isinstance(entry, Mapping):
            raise _field_error(toml_path, prefix, "must be a table")

        raw_year = entry.get("fiscal_year")
        if (
            isinstance(raw_year, bool)
            or not isinstance(raw_year, int)
            or not (_MIN_BREAK_YEAR <= raw_year <= _MAX_BREAK_YEAR)
        ):
            raise _field_error(
                toml_path,
                f"{prefix}.fiscal_year",
                f"must be a 4-digit integer year, got {raw_year!r}",
            )

        raw_kind = _require_non_empty_str(entry, "kind", toml_path, f"{prefix}.kind")
        if raw_kind not in ALLOWED_BREAK_KINDS:
            allowed = ", ".join(sorted(ALLOWED_BREAK_KINDS))
            raise _field_error(
                toml_path,
                f"{prefix}.kind",
                f"must be one of ({allowed}), got {raw_kind!r}",
            )
        kind = cast("BreakKind", raw_kind)

        raw_indicators = entry.get("indicators")
        if not isinstance(raw_indicators, list) or not raw_indicators:
            raise _field_error(
                toml_path,
                f"{prefix}.indicators",
                "must be a non-empty list of indicator codes",
            )
        indicators: list[str] = []
        seen_in_entry: set[str] = set()
        for ind_idx, raw_code in enumerate(raw_indicators):
            if not isinstance(raw_code, str) or not raw_code.strip():
                raise _field_error(
                    toml_path,
                    f"{prefix}.indicators[{ind_idx}]",
                    "must be a non-empty indicator code string",
                )
            code = raw_code.strip()
            try:
                require_indicator(code)
            except UnknownIndicatorError as exc:
                raise _field_error(
                    toml_path,
                    f"{prefix}.indicators[{ind_idx}]",
                    str(exc),
                ) from exc
            if code in seen_in_entry:
                raise _field_error(
                    toml_path,
                    f"{prefix}.indicators[{ind_idx}]",
                    f"duplicate indicator code {code!r} in break entry",
                )
            seen_in_entry.add(code)

            dup_key = (code, raw_year, kind)
            if dup_key in seen_keys:
                raise _field_error(
                    toml_path,
                    f"{prefix}.indicators[{ind_idx}]",
                    f"duplicate break ({code!r}, {raw_year}, {kind!r}) in source",
                )
            seen_keys.add(dup_key)
            indicators.append(code)

        text_de = _require_non_empty_str(entry, "text_de", toml_path, f"{prefix}.text_de")
        text_en = _require_non_empty_str(entry, "text_en", toml_path, f"{prefix}.text_en")

        parsed.append(
            SeriesBreakConfig(
                fiscal_year=raw_year,
                kind=kind,
                indicators=tuple(indicators),
                text_de=text_de,
                text_en=text_en,
            )
        )
    return tuple(parsed)


def load_instance(instance_dir: Path) -> InstanceConfig:
    """Read and validate ``<instance_dir>/instance.toml``."""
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


_DATASET_ID = "finanzstatistik"


def _parse_source_toml(toml_path: Path, raw: Mapping[str, Any]) -> SourceConfig:
    declared_dataset = _optional_non_empty_str(raw, "dataset", toml_path, "dataset")
    if declared_dataset is not None and declared_dataset != _DATASET_ID:
        raise _field_error(
            toml_path,
            "dataset",
            f"belongs to dataset {declared_dataset!r}, not {_DATASET_ID!r}",
        )
    declared_id = _require_non_empty_str(raw, "id", toml_path, "id")
    raw_format = _require_non_empty_str(raw, "format", toml_path, "format")
    if raw_format not in SOURCE_FORMATS:
        allowed = ", ".join(sorted(SOURCE_FORMATS))
        raise _field_error(toml_path, "format", f"must be one of ({allowed}), got {raw_format!r}")
    source_format = cast("SourceFormat", raw_format)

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
    state_code = _optional_non_empty_str(raw, "state_code", toml_path, "state_code")
    if state_code is not None and (
        not state_code.isascii() or not STATE_CODE_PATTERN.fullmatch(state_code)
    ):
        raise _field_error(toml_path, "state_code", f"must be 2 ASCII digits, got {state_code!r}")

    files_raw = raw.get("files")
    if not isinstance(files_raw, Mapping) or not files_raw:
        raise _field_error(toml_path, "files", "is missing or must be a non-empty table")

    year_urls: dict[int, str] = {}
    export_url: str | None = None
    definitions_url: str | None = None

    if source_format in YEAR_INDEXED_FORMATS:
        for raw_year, raw_url in files_raw.items():
            if not isinstance(raw_year, str) or not YEAR_PATTERN.fullmatch(raw_year):
                raise _field_error(
                    toml_path,
                    f"files.{raw_year}",
                    "key must be a 4-digit fiscal year (YYYY)",
                )
            year_urls[int(raw_year)] = _validate_url(raw_url, toml_path, f"files.{raw_year}")
    else:
        if area_name is None:
            raise _field_error(
                toml_path,
                "area_name",
                "is required for format 'wegweiser_csv' to verify the export header",
            )
        if "export" not in files_raw:
            raise _field_error(toml_path, "files.export", "is missing")
        export_url = _validate_url(files_raw["export"], toml_path, "files.export")
        if "definitions" in files_raw:
            definitions_url = _validate_url(
                files_raw["definitions"], toml_path, "files.definitions"
            )

    breaks = _parse_breaks(raw, toml_path)

    return SourceConfig(
        id=declared_id,
        format=source_format,
        title=title,
        publisher=publisher,
        address=resolved_address,
        licence=licence,
        terms=terms,
        area_name=area_name,
        year_urls=year_urls,
        export_url=export_url,
        definitions_url=definitions_url,
        toml_path=toml_path,
        state_code=state_code,
        breaks=breaks,
    )


def load_source(instance_dir: Path, source_id: str) -> SourceConfig:
    """Read and validate a finance-statistics source declaration under ``<instance_dir>/sources/``.

    Looks for ``<instance_dir>/sources/<source_id>.toml`` first and falls back to
    scanning ``sources/*.toml`` for a file declaring ``id = source_id``.
    """
    if not source_id or not source_id.strip():
        msg = f"{instance_dir / 'sources'}: field 'source' must be a non-empty string"
        raise InstanceConfigError(msg)

    toml_path = _resolve_source_toml(instance_dir, source_id.strip())
    raw = _read_toml(toml_path)
    return _parse_source_toml(toml_path, raw)


def load_all_sources(instance_dir: Path) -> dict[str, SourceConfig]:
    """Read and validate every finance-statistics source TOML under ``<instance_dir>/sources/``.

    Skips source files belonging to another dataset (those declaring
    ``dataset`` other than ``"finanzstatistik"``, or legacy non-statistics
    files without ``dataset`` or ``format``). Returns a mapping from
    ``source.id`` to :class:`SourceConfig`. Returns an empty mapping if
    ``<instance_dir>/sources`` does not exist.
    """
    sources_dir = instance_dir / "sources"
    if not sources_dir.is_dir():
        return {}

    result: dict[str, SourceConfig] = {}
    for candidate in sorted(sources_dir.glob("*.toml")):
        raw = _read_toml(candidate)
        declared_dataset = _optional_non_empty_str(raw, "dataset", candidate, "dataset")
        if declared_dataset is not None and declared_dataset != _DATASET_ID:
            continue
        if declared_dataset is None and "format" not in raw:
            continue
        source = _parse_source_toml(candidate, raw)
        if source.id in result:
            msg = (
                f"{candidate}: duplicate finance-statistics source id {source.id!r} "
                f"(already declared in {result[source.id].toml_path})"
            )
            raise InstanceConfigError(msg)
        result[source.id] = source
    return result
