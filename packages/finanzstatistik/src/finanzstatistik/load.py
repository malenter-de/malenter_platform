"""Match parsed finance-statistics files to an instance's area and load transactionally.

Registers ``core.area``, ``core.source`` and ``core.document`` (kind
``finance_statistics``) and writes one row per
``(area_id, fiscal_year, indicator, source_id)`` into
``finanzstatistik.indicator`` using only the privileges of ``malenter_loader``.
Re-loading a fiscal year with identical document id, indicator codes, units,
values and page changes nothing; loading a file with a different checksum or
any changed indicator set, unit, value or page (for example after correcting a
transcription CSV or fixing a reader) replaces that source's rows for that year.
Knows no municipality.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any, Literal

import psycopg

from finanzstatistik.bylaw_reader import (
    BylawTaxRates,
    BylawTaxRatesError,
    TranscribedBylawTaxRates,
)
from finanzstatistik.debt_reader import DebtWorkbook, DebtWorkbookError, MunicipalityDebt
from finanzstatistik.indicators import require_indicator
from finanzstatistik.instance import InstanceConfig, SourceConfig, ars_to_ags
from finanzstatistik.realsteuer_reader import (
    MunicipalityRealTax,
    RealTaxError,
    RealTaxWorkbook,
    TranscribedRealTaxRow,
)
from finanzstatistik.wegweiser_reader import WegweiserError, WegweiserExport
from malenter.load import (
    ISO_DATE_PATTERN,
    SHA256_PATTERN,
    LoadError,
    ensure_area,
    ensure_document,
    ensure_source,
    parse_fetched_at,
    sha256_file,
)
from malenter.sandbox import run_reader_in_sandbox

__all__ = [
    "DOCUMENT_KIND",
    "ISO_DATE_PATTERN",
    "SHA256_PATTERN",
    "FileLoadResult",
    "LoadAction",
    "LoadError",
    "YearLoadResult",
    "load_files",
    "load_prepared",
    "match_bylaw_area",
    "match_debt_record",
    "match_real_tax_record",
    "match_wegweiser_area",
    "parse_fetched_at",
    "prepare_files",
    "sha256_file",
]

DOCUMENT_KIND = "finance_statistics"

_PAIRED_EXACT_TAX_RATES: dict[str, str] = {
    "bylaw_property_tax_a_rate": "property_tax_a_rate",
    "property_tax_a_rate": "bylaw_property_tax_a_rate",
    "bylaw_property_tax_b_rate": "property_tax_b_rate",
    "property_tax_b_rate": "bylaw_property_tax_b_rate",
    "bylaw_trade_tax_rate": "trade_tax_rate",
    "trade_tax_rate": "bylaw_trade_tax_rate",
}

LoadAction = Literal["inserted", "updated", "unchanged"]


@dataclass(frozen=True)
class YearLoadResult:
    """Summary of one source's rows written for one fiscal year."""

    fiscal_year: int
    rows_written: int
    action: LoadAction
    missing_columns: tuple[str, ...] = ()
    overlap_warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class FileLoadResult:
    """Summary of one loaded finance-statistics file."""

    area_id: int
    source_id: str
    document_id: int
    filename: str
    years: tuple[YearLoadResult, ...]


@dataclass(frozen=True)
class _PreparedYear:
    fiscal_year: int
    # Tuple of (indicator_code, unit, value) with every code validated against INDICATORS.
    indicators: tuple[tuple[str, str, Decimal], ...]
    missing_columns: tuple[str, ...] = ()
    page: int | None = None


@dataclass(frozen=True)
class _PreparedFile:
    filename: str
    sha256: str
    file_bytes: int
    official_url: str
    document_title: str
    years: tuple[_PreparedYear, ...]


def match_debt_record(
    workbook: DebtWorkbook,
    *,
    ars: str,
    state_code: str | None = None,
    filename: str = "<workbook>",
) -> MunicipalityDebt:
    """Find the unique municipality debt record matching an instance's 12-digit ARS.

    When ``state_code`` is given, the instance's 2-digit federal state prefix
    (``ars[:2]``) must match it. When the workbook carries 8-digit ``AGS`` keys,
    matches ``record.key == ags``. When it carries 8-digit state-internal
    ``Schlüssel für Gem./Gv.`` keys (which omit the 2-digit federal state code),
    ``state_code`` is required and the loader matches the 6-digit
    district+municipality prefix ``record.key[:6] == ags[2:]``.
    """
    try:
        ags = ars_to_ags(ars)
    except ValueError as exc:
        raise LoadError(str(exc)) from exc

    if state_code is not None and ars[:2] != state_code:
        msg = (
            f"{filename} ({workbook.reference_date.isoformat()}): instance ARS {ars} "
            f"(state {ars[:2]!r}) does not match source state_code {state_code!r}"
        )
        raise LoadError(msg)

    if workbook.key_kind == "ags":
        matches = [rec for rec in workbook.records if rec.key == ags]
        key_desc = f"8-digit AGS {ags}"
    else:
        if state_code is None:
            msg = (
                f"{filename} ({workbook.reference_date.isoformat()}): workbook uses "
                "state-internal 'Schlüssel für Gem./Gv.' keys without a 2-digit state prefix; "
                "source declaration must set 'state_code'"
            )
            raise LoadError(msg)
        prefix6 = ags[2:]
        matches = [rec for rec in workbook.records if rec.key[:6] == prefix6]
        key_desc = f"8-digit AGS {ags} (Gem./Gv. prefix {prefix6})"

    if not matches:
        msg = (
            f"{filename} ({workbook.reference_date.isoformat()}): ARS {ars} "
            f"({key_desc}) matched no municipality record"
        )
        raise LoadError(msg)
    if len(matches) > 1:
        msg = (
            f"{filename} ({workbook.reference_date.isoformat()}): ARS {ars} "
            f"({key_desc}) matched {len(matches)} records"
        )
        raise LoadError(msg)
    return matches[0]


def match_real_tax_record(
    workbook: RealTaxWorkbook,
    *,
    ars: str,
    state_code: str | None = None,
    filename: str = "<workbook>",
) -> MunicipalityRealTax:
    """Find the unique municipality real-tax record matching an instance's 12-digit ARS.

    When ``state_code`` is given, ``ars[:2]`` must match it. When the workbook
    uses 8-digit ``AGS`` keys, matches ``record.key == ags``. When it uses
    6-digit state-internal district+municipality keys (``district_mun``),
    ``state_code`` is required and the loader matches ``record.key == ags[2:]``.
    """
    try:
        ags = ars_to_ags(ars)
    except ValueError as exc:
        raise LoadError(str(exc)) from exc

    if state_code is not None and ars[:2] != state_code:
        msg = (
            f"{filename} ({workbook.fiscal_year}): instance ARS {ars} "
            f"(state {ars[:2]!r}) does not match source state_code {state_code!r}"
        )
        raise LoadError(msg)

    if workbook.key_kind == "ags":
        matches = [rec for rec in workbook.records if rec.key == ags]
        key_desc = f"8-digit AGS {ags}"
    else:
        if state_code is None:
            msg = (
                f"{filename} ({workbook.fiscal_year}): workbook uses "
                "state-internal district+municipality keys without a 2-digit state prefix; "
                "source declaration must set 'state_code'"
            )
            raise LoadError(msg)
        key6 = ags[2:]
        matches = [rec for rec in workbook.records if rec.key == key6]
        key_desc = f"8-digit AGS {ags} (district+municipality key {key6})"

    if not matches:
        msg = (
            f"{filename} ({workbook.fiscal_year}): ARS {ars} "
            f"({key_desc}) matched no municipality record"
        )
        raise LoadError(msg)
    if len(matches) > 1:
        msg = (
            f"{filename} ({workbook.fiscal_year}): ARS {ars} "
            f"({key_desc}) matched {len(matches)} records"
        )
        raise LoadError(msg)
    return matches[0]


def match_wegweiser_area(
    export: WegweiserExport,
    *,
    expected_area_name: str,
    filename: str = "<csv>",
) -> None:
    """Verify that a Wegweiser CSV header names the source's declared area."""
    actual = " ".join(export.municipality.split())
    expected = " ".join(expected_area_name.split())
    if actual.casefold() != expected.casefold():
        msg = (
            f"{filename}: Wegweiser header names area {actual!r}, "
            f"expected {expected!r} from source declaration"
        )
        raise LoadError(msg)


def match_bylaw_area(
    rates: BylawTaxRates,
    *,
    expected_area_name: str,
    filename: str = "<pdf>",
) -> None:
    """Verify that a budget bylaw heading names the instance's municipality."""
    actual = " ".join(rates.area_name.split())
    expected = " ".join(expected_area_name.split())
    if not expected:
        msg = f"{filename}: expected area name must be non-empty"
        raise LoadError(msg)
    pattern = re.compile(rf"(?<!\w){re.escape(expected)}(?!\w)", re.IGNORECASE)
    if pattern.search(actual) is None:
        msg = (
            f"{filename} ({rates.fiscal_year}, page {rates.page}): budget bylaw heading names "
            f"area {actual!r}, expected {expected!r}"
        )
        raise LoadError(msg)


def _validated_indicators(
    pairs: Sequence[tuple[str, Decimal]],
) -> tuple[tuple[str, str, Decimal], ...]:
    validated: list[tuple[str, str, Decimal]] = []
    for code, value in pairs:
        ind = require_indicator(code)
        validated.append((ind.code, ind.unit, value))
    return tuple(validated)


def _prepare_debt_xlsx_file(
    path: Path,
    *,
    instance: InstanceConfig,
    source: SourceConfig,
) -> _PreparedFile:
    file_bytes = path.stat().st_size
    digest = sha256_file(path)
    workbook = run_reader_in_sandbox(
        path,
        "finanzstatistik.debt_reader:read_debt_workbook",
        DebtWorkbook,
        kind="xlsx",
        exceptions=instance.intake_exceptions,
        error_types=(DebtWorkbookError,),
    )
    record = match_debt_record(
        workbook,
        ars=instance.area.ars,
        state_code=source.state_code,
        filename=path.name,
    )
    official_url = source.url_for_year(workbook.fiscal_year)
    validated = _validated_indicators(record.to_indicator_values())
    doc_title = f"{source.title} ({workbook.fiscal_year})"
    return _PreparedFile(
        filename=path.name,
        sha256=digest,
        file_bytes=file_bytes,
        official_url=official_url,
        document_title=doc_title,
        years=(_PreparedYear(fiscal_year=workbook.fiscal_year, indicators=validated),),
    )


def _prepare_debt_pdf_file(
    path: Path,
    *,
    instance: InstanceConfig,
    source: SourceConfig,
) -> _PreparedFile:
    file_bytes = path.stat().st_size
    digest = sha256_file(path)
    workbooks: tuple[DebtWorkbook, ...] = run_reader_in_sandbox(
        path,
        "finanzstatistik.debt_pdf_reader:read_debt_pdf",
        tuple[DebtWorkbook, ...],
        kind="pdf",
        exceptions=instance.intake_exceptions,
        error_types=(DebtWorkbookError,),
    )

    prepared_years: list[_PreparedYear] = []
    official_urls: set[str] = set()
    for workbook in workbooks:
        record = match_debt_record(
            workbook,
            ars=instance.area.ars,
            state_code=source.state_code,
            filename=path.name,
        )
        official_urls.add(source.url_for_year(workbook.fiscal_year))
        validated = _validated_indicators(record.to_indicator_values())
        prepared_years.append(
            _PreparedYear(
                fiscal_year=workbook.fiscal_year,
                indicators=validated,
                missing_columns=record.missing_columns,
            )
        )

    if len(official_urls) != 1:
        years_str = ", ".join(str(yr.fiscal_year) for yr in prepared_years)
        msg = (
            f"{path.name}: combined multi-year PDF ({years_str}) has differing [files] URLs "
            f"in {source.toml_path}: {sorted(official_urls)}"
        )
        raise LoadError(msg)

    official_url = next(iter(official_urls))
    years_sorted = sorted(yr.fiscal_year for yr in prepared_years)
    year_span = (
        f"{years_sorted[0]}-{years_sorted[-1]}" if len(years_sorted) > 1 else str(years_sorted[0])
    )
    doc_title = f"{source.title} ({year_span})"
    return _PreparedFile(
        filename=path.name,
        sha256=digest,
        file_bytes=file_bytes,
        official_url=official_url,
        document_title=doc_title,
        years=tuple(sorted(prepared_years, key=lambda yr: yr.fiscal_year)),
    )


def _prepare_real_tax_xlsx_file(
    path: Path,
    *,
    instance: InstanceConfig,
    source: SourceConfig,
) -> _PreparedFile:
    file_bytes = path.stat().st_size
    digest = sha256_file(path)
    workbook = run_reader_in_sandbox(
        path,
        "finanzstatistik.realsteuer_reader:read_real_tax_workbook",
        RealTaxWorkbook,
        kind="xlsx",
        exceptions=instance.intake_exceptions,
        error_types=(RealTaxError,),
    )
    record = match_real_tax_record(
        workbook,
        ars=instance.area.ars,
        state_code=source.state_code,
        filename=path.name,
    )
    official_url = source.url_for_year(workbook.fiscal_year)
    validated = _validated_indicators(record.to_indicator_values())
    doc_title = f"{source.title} ({workbook.fiscal_year})"
    return _PreparedFile(
        filename=path.name,
        sha256=digest,
        file_bytes=file_bytes,
        official_url=official_url,
        document_title=doc_title,
        years=(_PreparedYear(fiscal_year=workbook.fiscal_year, indicators=validated),),
    )


def _prepare_real_tax_transcription_file(
    path: Path,
    *,
    instance: InstanceConfig,
    source: SourceConfig,
) -> tuple[_PreparedFile, ...]:
    rows: tuple[TranscribedRealTaxRow, ...] = run_reader_in_sandbox(
        path,
        "finanzstatistik.realsteuer_reader:read_real_tax_transcription",
        tuple[TranscribedRealTaxRow, ...],
        kind="csv",
        exceptions=instance.intake_exceptions,
        error_types=(RealTaxError,),
    )
    prepared: list[_PreparedFile] = []
    for row in rows:
        if row.ars != instance.area.ars:
            msg = (
                f"{path.name} ({row.fiscal_year}): transcribed row has ARS {row.ars}, "
                f"expected instance ARS {instance.area.ars}"
            )
            raise LoadError(msg)
        official_url = source.url_for_year(row.fiscal_year)
        validated = _validated_indicators(row.record.to_indicator_values())
        doc_title = f"{source.title} ({row.fiscal_year})"
        prepared.append(
            _PreparedFile(
                filename=row.document_filename,
                sha256=row.document_sha256,
                file_bytes=row.document_bytes,
                official_url=official_url,
                document_title=doc_title,
                years=(_PreparedYear(fiscal_year=row.fiscal_year, indicators=validated),),
            )
        )
    return tuple(prepared)


def _prepare_bylaw_pdf_file(
    path: Path,
    *,
    instance: InstanceConfig,
    source: SourceConfig,
) -> _PreparedFile:
    file_bytes = path.stat().st_size
    digest = sha256_file(path)
    rates = run_reader_in_sandbox(
        path,
        "finanzstatistik.bylaw_reader:read_bylaw_pdf",
        BylawTaxRates,
        kind="pdf",
        exceptions=instance.intake_exceptions,
        error_types=(BylawTaxRatesError,),
    )
    expected_name = source.area_name or instance.area.name
    match_bylaw_area(rates, expected_area_name=expected_name, filename=path.name)
    official_url = source.url_for_year(rates.fiscal_year)
    validated = _validated_indicators(rates.to_indicator_values())
    doc_title = f"{source.title} ({rates.fiscal_year})"
    return _PreparedFile(
        filename=path.name,
        sha256=digest,
        file_bytes=file_bytes,
        official_url=official_url,
        document_title=doc_title,
        years=(
            _PreparedYear(fiscal_year=rates.fiscal_year, indicators=validated, page=rates.page),
        ),
    )


def _prepare_bylaw_transcription_file(
    path: Path,
    *,
    instance: InstanceConfig,
    source: SourceConfig,
) -> tuple[_PreparedFile, ...]:
    rows: tuple[TranscribedBylawTaxRates, ...] = run_reader_in_sandbox(
        path,
        "finanzstatistik.bylaw_reader:read_bylaw_transcription",
        tuple[TranscribedBylawTaxRates, ...],
        kind="csv",
        exceptions=instance.intake_exceptions,
        error_types=(BylawTaxRatesError,),
    )
    expected_name = source.area_name or instance.area.name
    prepared: list[_PreparedFile] = []
    for row in rows:
        if row.ars != instance.area.ars:
            msg = (
                f"{path.name} ({row.fiscal_year}): transcribed bylaw row has ARS {row.ars}, "
                f"expected instance ARS {instance.area.ars}"
            )
            raise LoadError(msg)
        match_bylaw_area(row.rates, expected_area_name=expected_name, filename=path.name)
        official_url = source.url_for_year(row.fiscal_year)
        validated = _validated_indicators(row.rates.to_indicator_values())
        doc_title = f"{source.title} ({row.fiscal_year})"
        prepared.append(
            _PreparedFile(
                filename=row.document_filename,
                sha256=row.document_sha256,
                file_bytes=row.document_bytes,
                official_url=official_url,
                document_title=doc_title,
                years=(
                    _PreparedYear(
                        fiscal_year=row.fiscal_year,
                        indicators=validated,
                        page=row.page,
                    ),
                ),
            )
        )
    return tuple(prepared)


def _prepare_wegweiser_file(
    path: Path,
    *,
    instance: InstanceConfig,
    source: SourceConfig,
) -> _PreparedFile:
    if source.area_name is None:
        msg = f"{source.toml_path}: field 'area_name' is required for Wegweiser sources"
        raise LoadError(msg)

    file_bytes = path.stat().st_size
    digest = sha256_file(path)
    export = run_reader_in_sandbox(
        path,
        "finanzstatistik.wegweiser_reader:read_wegweiser_csv",
        WegweiserExport,
        kind="csv",
        exceptions=instance.intake_exceptions,
        error_types=(WegweiserError,),
    )
    match_wegweiser_area(export, expected_area_name=source.area_name, filename=path.name)
    official_url = source.url_for_export()

    by_year: dict[int, list[tuple[str, str, Decimal]]] = {y: [] for y in export.years}
    for obs in export.records:
        if obs.value is None:
            continue
        ind = require_indicator(obs.indicator)
        by_year[obs.fiscal_year].append((ind.code, ind.unit, obs.value))

    prepared_years = tuple(
        _PreparedYear(fiscal_year=year, indicators=tuple(by_year[year])) for year in export.years
    )
    year_span = (
        f"{export.years[0]}-{export.years[-1]}" if len(export.years) > 1 else str(export.years[0])
    )
    doc_title = f"{source.title} ({year_span})"
    return _PreparedFile(
        filename=path.name,
        sha256=digest,
        file_bytes=file_bytes,
        official_url=official_url,
        document_title=doc_title,
        years=prepared_years,
    )


def _prepare_one_path(
    path: Path,
    *,
    instance: InstanceConfig,
    source: SourceConfig,
) -> tuple[_PreparedFile, ...]:
    suffix = path.suffix.lower()
    if source.format == "debt_xlsx":
        return (_prepare_debt_xlsx_file(path, instance=instance, source=source),)
    if source.format == "debt_pdf":
        return (_prepare_debt_pdf_file(path, instance=instance, source=source),)
    if source.format == "debt_table":
        if suffix == ".xlsx":
            return (_prepare_debt_xlsx_file(path, instance=instance, source=source),)
        if suffix == ".pdf":
            return (_prepare_debt_pdf_file(path, instance=instance, source=source),)
        msg = (
            f"{path.name}: unsupported file suffix {suffix!r} for format 'debt_table' "
            "(expected '.pdf' or '.xlsx')"
        )
        raise LoadError(msg)
    if source.format == "realsteuer_xlsx":
        return (_prepare_real_tax_xlsx_file(path, instance=instance, source=source),)
    if source.format == "realsteuer_csv":
        return _prepare_real_tax_transcription_file(path, instance=instance, source=source)
    if source.format == "realsteuer_table":
        if suffix == ".xlsx":
            return (_prepare_real_tax_xlsx_file(path, instance=instance, source=source),)
        if suffix == ".csv":
            return _prepare_real_tax_transcription_file(path, instance=instance, source=source)
        msg = (
            f"{path.name}: unsupported file suffix {suffix!r} for format 'realsteuer_table' "
            "(expected '.xlsx' or '.csv')"
        )
        raise LoadError(msg)
    if source.format == "bylaw_pdf":
        return (_prepare_bylaw_pdf_file(path, instance=instance, source=source),)
    if source.format == "bylaw_csv":
        return _prepare_bylaw_transcription_file(path, instance=instance, source=source)
    if source.format == "bylaw_table":
        if suffix == ".pdf":
            return (_prepare_bylaw_pdf_file(path, instance=instance, source=source),)
        if suffix == ".csv":
            return _prepare_bylaw_transcription_file(path, instance=instance, source=source)
        msg = (
            f"{path.name}: unsupported file suffix {suffix!r} for format 'bylaw_table' "
            "(expected '.pdf' or '.csv')"
        )
        raise LoadError(msg)
    return (_prepare_wegweiser_file(path, instance=instance, source=source),)


def prepare_files(
    paths: Sequence[Path],
    *,
    instance: InstanceConfig,
    source: SourceConfig,
) -> tuple[_PreparedFile, ...]:
    """Read and validate one or more finance-statistics files before touching the database."""
    if not paths:
        msg = "At least one input file is required"
        raise LoadError(msg)

    prepared_items: list[_PreparedFile] = []
    seen_years: dict[int, str] = {}

    for path in paths:
        if not path.is_file():
            msg = f"Input file not found: {path}"
            raise LoadError(msg)
        items = _prepare_one_path(path, instance=instance, source=source)

        for item in items:
            for yr in item.years:
                if yr.fiscal_year in seen_years:
                    msg = (
                        f"Fiscal year {yr.fiscal_year} appears in multiple files of one load batch: "
                        f"{seen_years[yr.fiscal_year]!r} and {item.filename!r}"
                    )
                    raise LoadError(msg)
                seen_years[yr.fiscal_year] = item.filename
            prepared_items.append(item)

    return tuple(prepared_items)


def _as_stored(value: Decimal) -> Decimal:
    """Round as the column ``numeric(18,2)`` does, so that a stored figure equals its source."""
    return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _find_tax_rate_overlap_warnings(
    cur: psycopg.Cursor[Any],
    *,
    area_id: int,
    source_id: str,
    prepared_year: _PreparedYear,
) -> tuple[str, ...]:
    """Return disagreement warnings when a tax-rate row differs from a companion source.

    Reported during ``load`` rather than raising so a joint correction of both
    sources for an overlapping year does not deadlock; :func:`finanzstatistik.release.release`
    unconditionally refuses to publish any disagreement.
    """
    warnings: list[str] = []
    for code, _unit, incoming_value in prepared_year.indicators:
        companion_code = _PAIRED_EXACT_TAX_RATES.get(code)
        if companion_code is None:
            continue
        companion_rows = cur.execute(
            """
            SELECT value, source_id
            FROM finanzstatistik.indicator
            WHERE area_id = %s AND fiscal_year = %s AND indicator = %s
            """,
            (area_id, prepared_year.fiscal_year, companion_code),
        ).fetchall()
        for existing_raw, existing_source in companion_rows:
            existing_val = (
                existing_raw if isinstance(existing_raw, Decimal) else Decimal(str(existing_raw))
            )
            if existing_val != incoming_value:
                warnings.append(
                    f"Tax-rate disagreement for fiscal year {prepared_year.fiscal_year}: "
                    f"{code} ({source_id}) = {incoming_value} != "
                    f"{companion_code} ({existing_source}) = {existing_val}"
                )
    return tuple(warnings)


def _upsert_year(
    cur: psycopg.Cursor[Any],
    *,
    area_id: int,
    source_id: str,
    document_id: int,
    prepared_year: _PreparedYear,
) -> YearLoadResult:
    overlap_warnings = _find_tax_rate_overlap_warnings(
        cur,
        area_id=area_id,
        source_id=source_id,
        prepared_year=prepared_year,
    )
    existing = cur.execute(
        """
        SELECT id, indicator, document_id, page, unit, value
        FROM finanzstatistik.indicator
        WHERE area_id = %s AND source_id = %s AND fiscal_year = %s
        FOR UPDATE
        """,
        (area_id, source_id, prepared_year.fiscal_year),
    ).fetchall()

    if not existing:
        if not prepared_year.indicators:
            return YearLoadResult(
                fiscal_year=prepared_year.fiscal_year,
                rows_written=0,
                action="unchanged",
                missing_columns=prepared_year.missing_columns,
                overlap_warnings=overlap_warnings,
            )
        for code, unit, value in prepared_year.indicators:
            cur.execute(
                """
                INSERT INTO finanzstatistik.indicator
                    (area_id, fiscal_year, indicator, value, unit, source_id, document_id, page, loaded_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, now())
                """,
                (
                    area_id,
                    prepared_year.fiscal_year,
                    code,
                    value,
                    unit,
                    source_id,
                    document_id,
                    prepared_year.page,
                ),
            )
        return YearLoadResult(
            fiscal_year=prepared_year.fiscal_year,
            rows_written=len(prepared_year.indicators),
            action="inserted",
            missing_columns=prepared_year.missing_columns,
            overlap_warnings=overlap_warnings,
        )

    existing_by_code = {
        str(row[1]): (
            str(row[4]),
            _as_stored(Decimal(str(row[5]))),
            int(row[2]),
            None if row[3] is None else int(row[3]),
        )
        for row in existing
    }
    incoming_by_code = {
        code: (unit, _as_stored(value), document_id, prepared_year.page)
        for code, unit, value in prepared_year.indicators
    }
    if existing_by_code == incoming_by_code:
        return YearLoadResult(
            fiscal_year=prepared_year.fiscal_year,
            rows_written=0,
            action="unchanged",
            missing_columns=prepared_year.missing_columns,
            overlap_warnings=overlap_warnings,
        )

    # A file with another checksum, page, indicator set, unit, or value replaces this source's rows for this fiscal year.
    cur.execute(
        """
        DELETE FROM finanzstatistik.indicator
        WHERE area_id = %s AND source_id = %s AND fiscal_year = %s
        """,
        (area_id, source_id, prepared_year.fiscal_year),
    )
    for code, unit, value in prepared_year.indicators:
        cur.execute(
            """
            INSERT INTO finanzstatistik.indicator
                (area_id, fiscal_year, indicator, value, unit, source_id, document_id, page, loaded_at)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, now())
            """,
            (
                area_id,
                prepared_year.fiscal_year,
                code,
                value,
                unit,
                source_id,
                document_id,
                prepared_year.page,
            ),
        )
    return YearLoadResult(
        fiscal_year=prepared_year.fiscal_year,
        rows_written=len(prepared_year.indicators),
        action="updated",
        missing_columns=prepared_year.missing_columns,
        overlap_warnings=overlap_warnings,
    )


def load_prepared(
    connection: psycopg.Connection[Any],
    prepared_items: Sequence[_PreparedFile],
    *,
    instance: InstanceConfig,
    source: SourceConfig,
    fetched_at: datetime | date | str,
) -> tuple[FileLoadResult, ...]:
    """Write already-validated finance-statistics files in one transaction as ``malenter_loader``."""
    if not prepared_items:
        msg = "At least one input file is required"
        raise LoadError(msg)
    fetched_dt = parse_fetched_at(fetched_at)

    results: list[FileLoadResult] = []
    with connection.transaction(), connection.cursor() as cur:
        cur.execute("SET LOCAL ROLE malenter_loader")
        area_id = ensure_area(cur, instance.area)
        source_id = ensure_source(cur, source)

        for prepared in prepared_items:
            document_id = ensure_document(
                cur,
                source_id=source_id,
                kind=DOCUMENT_KIND,
                title=prepared.document_title,
                official_url=prepared.official_url,
                filename=prepared.filename,
                sha256=prepared.sha256,
                file_bytes=prepared.file_bytes,
                fetched_at=fetched_dt,
                update_official_url=True,
                validate_sha256=True,
                dataset_id="finanzstatistik",
            )
            year_results = tuple(
                _upsert_year(
                    cur,
                    area_id=area_id,
                    source_id=source_id,
                    document_id=document_id,
                    prepared_year=yr,
                )
                for yr in prepared.years
            )
            results.append(
                FileLoadResult(
                    area_id=area_id,
                    source_id=source_id,
                    document_id=document_id,
                    filename=prepared.filename,
                    years=year_results,
                )
            )
    return tuple(results)


def load_files(
    connection: psycopg.Connection[Any],
    paths: Sequence[Path],
    *,
    instance: InstanceConfig,
    source: SourceConfig,
    fetched_at: datetime | date | str,
) -> tuple[FileLoadResult, ...]:
    """Read, validate and load one or more finance-statistics files in one transaction.

    Every file is read, matched against the instance's area and checked against
    the source's declared URLs before any database transaction opens, so a
    single invalid file leaves the database untouched.
    """
    fetched_dt = parse_fetched_at(fetched_at)
    prepared_items = prepare_files(paths, instance=instance, source=source)
    return load_prepared(
        connection,
        prepared_items,
        instance=instance,
        source=source,
        fetched_at=fetched_dt,
    )
