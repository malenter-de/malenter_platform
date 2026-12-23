"""Instance and finance-statistics source configuration reader and ARS-to-AGS mapping.

Reads an instance's ``instance.toml`` (via :mod:`malenter.instance`) and a
finance-statistics source's ``sources/<id>.toml`` (its source metadata, format,
declared area name for Wegweiser CSVs, publisher file URLs, and optional
document-proven ``[[breaks]]`` declarations). Every missing or malformed field
raises :class:`InstanceConfigError` naming both the file and the field. Knows
no municipality.
"""

from __future__ import annotations

import re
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
from malenter.instance import (
    AREA_LEVELS,
    ARS_PATTERN,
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
    read_toml,
    require_non_empty_str,
    validate_url,
)

__all__ = [
    "AREA_LEVELS",
    "ARS_PATTERN",
    "SOURCE_FORMATS",
    "STATE_CODE_PATTERN",
    "URL_PREFIXES",
    "YEAR_INDEXED_FORMATS",
    "YEAR_PATTERN",
    "AreaConfig",
    "InstanceConfig",
    "InstanceConfigError",
    "SeriesBreakConfig",
    "SourceConfig",
    "SourceFormat",
    "ars_to_ags",
    "load_all_sources",
    "load_instance",
    "load_source",
]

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
STATE_CODE_PATTERN = re.compile(r"^\d{2}$")
YEAR_PATTERN = re.compile(r"^\d{4}$")
_MIN_BREAK_YEAR = 1900
_MAX_BREAK_YEAR = 2200
_DATASET_ID = "finanzstatistik"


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


def _parse_breaks(raw: Mapping[str, Any], toml_path: Path) -> tuple[SeriesBreakConfig, ...]:
    if "breaks" not in raw:
        return ()
    raw_breaks = raw["breaks"]
    if not isinstance(raw_breaks, list):
        raise field_error(toml_path, "breaks", "must be an array of tables ([[breaks]])")

    parsed: list[SeriesBreakConfig] = []
    seen_keys: set[tuple[str, int, str]] = set()
    for idx, entry in enumerate(raw_breaks):
        prefix = f"breaks[{idx}]"
        if not isinstance(entry, Mapping):
            raise field_error(toml_path, prefix, "must be a table")

        raw_year = entry.get("fiscal_year")
        if (
            isinstance(raw_year, bool)
            or not isinstance(raw_year, int)
            or not (_MIN_BREAK_YEAR <= raw_year <= _MAX_BREAK_YEAR)
        ):
            raise field_error(
                toml_path,
                f"{prefix}.fiscal_year",
                f"must be a 4-digit integer year, got {raw_year!r}",
            )

        raw_kind = require_non_empty_str(entry, "kind", toml_path, f"{prefix}.kind")
        if raw_kind not in ALLOWED_BREAK_KINDS:
            allowed = ", ".join(sorted(ALLOWED_BREAK_KINDS))
            raise field_error(
                toml_path,
                f"{prefix}.kind",
                f"must be one of ({allowed}), got {raw_kind!r}",
            )
        kind = cast("BreakKind", raw_kind)

        raw_indicators = entry.get("indicators")
        if not isinstance(raw_indicators, list) or not raw_indicators:
            raise field_error(
                toml_path,
                f"{prefix}.indicators",
                "must be a non-empty list of indicator codes",
            )
        indicators: list[str] = []
        seen_in_entry: set[str] = set()
        for ind_idx, raw_code in enumerate(raw_indicators):
            if not isinstance(raw_code, str) or not raw_code.strip():
                raise field_error(
                    toml_path,
                    f"{prefix}.indicators[{ind_idx}]",
                    "must be a non-empty indicator code string",
                )
            code = raw_code.strip()
            try:
                require_indicator(code)
            except UnknownIndicatorError as exc:
                raise field_error(
                    toml_path,
                    f"{prefix}.indicators[{ind_idx}]",
                    str(exc),
                ) from exc
            if code in seen_in_entry:
                raise field_error(
                    toml_path,
                    f"{prefix}.indicators[{ind_idx}]",
                    f"duplicate indicator code {code!r} in break entry",
                )
            seen_in_entry.add(code)

            dup_key = (code, raw_year, kind)
            if dup_key in seen_keys:
                raise field_error(
                    toml_path,
                    f"{prefix}.indicators[{ind_idx}]",
                    f"duplicate break ({code!r}, {raw_year}, {kind!r}) in source",
                )
            seen_keys.add(dup_key)
            indicators.append(code)

        text_de = require_non_empty_str(entry, "text_de", toml_path, f"{prefix}.text_de")
        text_en = require_non_empty_str(entry, "text_en", toml_path, f"{prefix}.text_en")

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


def _parse_source_toml(toml_path: Path, raw: Mapping[str, Any]) -> SourceConfig:
    header = parse_source_header(
        raw,
        toml_path,
        dataset_id=_DATASET_ID,
        allowed_formats=SOURCE_FORMATS,
    )
    source_format = cast("SourceFormat", header.format)

    area_name = optional_non_empty_str(raw, "area_name", toml_path, "area_name")
    state_code = optional_non_empty_str(raw, "state_code", toml_path, "state_code")
    if state_code is not None and (
        not state_code.isascii() or not STATE_CODE_PATTERN.fullmatch(state_code)
    ):
        raise field_error(toml_path, "state_code", f"must be 2 ASCII digits, got {state_code!r}")

    files_raw = raw.get("files")
    if not isinstance(files_raw, Mapping) or not files_raw:
        raise field_error(toml_path, "files", "is missing or must be a non-empty table")

    year_urls: dict[int, str] = {}
    export_url: str | None = None
    definitions_url: str | None = None

    if source_format in YEAR_INDEXED_FORMATS:
        for raw_year, raw_url in files_raw.items():
            if not isinstance(raw_year, str) or not YEAR_PATTERN.fullmatch(raw_year):
                raise field_error(
                    toml_path,
                    f"files.{raw_year}",
                    "key must be a 4-digit fiscal year (YYYY)",
                )
            year_urls[int(raw_year)] = validate_url(raw_url, toml_path, f"files.{raw_year}")
    else:
        if area_name is None:
            raise field_error(
                toml_path,
                "area_name",
                "is required for format 'wegweiser_csv' to verify the export header",
            )
        if "export" not in files_raw:
            raise field_error(toml_path, "files.export", "is missing")
        export_url = validate_url(files_raw["export"], toml_path, "files.export")
        if "definitions" in files_raw:
            definitions_url = validate_url(files_raw["definitions"], toml_path, "files.definitions")

    breaks = _parse_breaks(raw, toml_path)

    return SourceConfig(
        id=header.id,
        format=source_format,
        title=header.title,
        publisher=header.publisher,
        address=header.address,
        licence=header.licence,
        terms=header.terms,
        area_name=area_name,
        year_urls=year_urls,
        export_url=export_url,
        definitions_url=definitions_url,
        toml_path=toml_path,
        state_code=state_code,
        breaks=breaks,
    )


def load_source(instance_dir: Path, source_id: str) -> SourceConfig:
    """Read and validate a finance-statistics source declaration under ``<instance_dir>/sources/``."""
    toml_path, raw = open_source_toml(instance_dir, source_id)
    return _parse_source_toml(toml_path, raw)


def load_all_sources(instance_dir: Path) -> dict[str, SourceConfig]:
    """Read and validate every finance-statistics source TOML under ``<instance_dir>/sources/``."""
    sources_dir = instance_dir / "sources"
    if not sources_dir.is_dir():
        return {}

    result: dict[str, SourceConfig] = {}
    for candidate in sorted(sources_dir.glob("*.toml")):
        raw = read_toml(candidate)
        declared_dataset = optional_non_empty_str(raw, "dataset", candidate, "dataset")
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
