"""Official municipal finance statistics: readers, catalogue, loader, release and read API."""

from __future__ import annotations

from finanzstatistik.answers import (
    IndicatorRow,
    PublishedFinanceStatsRelease,
    get_finance_stats,
    list_finance_stats_areas,
    load_release,
)
from finanzstatistik.debt_reader import (
    DebtWorkbook,
    DebtWorkbookError,
    MunicipalityDebt,
    read_debt_workbook,
)
from finanzstatistik.freeze import (
    build_frozen_answers,
    freeze_release,
)
from finanzstatistik.indicators import (
    ALLOWED_UNITS,
    DEBT_INDICATOR_CODES,
    INDICATOR_BY_CODE,
    INDICATORS,
    WEGWEISER_LABEL_TO_INDICATOR,
    FinanceIndicator,
    UnknownIndicatorError,
    lookup_wegweiser_indicator,
    require_indicator,
)
from finanzstatistik.instance import (
    AreaConfig,
    InstanceConfig,
    InstanceConfigError,
    SourceConfig,
    ars_to_ags,
    load_instance,
    load_source,
)
from finanzstatistik.load import (
    DOCUMENT_KIND,
    FileLoadResult,
    LoadError,
    YearLoadResult,
    load_files,
    load_prepared,
    match_debt_record,
    match_wegweiser_area,
    prepare_files,
    sha256_file,
)
from finanzstatistik.release import (
    DATASET_ID,
    INDICATOR_COLUMNS,
    FinanceStatsReleaseResult,
    SourceInfo,
    format_release_summary,
    render_license_text,
    write_release_files,
)
from finanzstatistik.wegweiser_reader import (
    WegweiserError,
    WegweiserExport,
    WegweiserObservation,
    read_wegweiser_csv,
)

__all__ = [
    "ALLOWED_UNITS",
    "DATASET_ID",
    "DEBT_INDICATOR_CODES",
    "DOCUMENT_KIND",
    "INDICATORS",
    "INDICATOR_BY_CODE",
    "INDICATOR_COLUMNS",
    "WEGWEISER_LABEL_TO_INDICATOR",
    "AreaConfig",
    "DebtWorkbook",
    "DebtWorkbookError",
    "FileLoadResult",
    "FinanceIndicator",
    "FinanceStatsReleaseResult",
    "IndicatorRow",
    "InstanceConfig",
    "InstanceConfigError",
    "LoadError",
    "MunicipalityDebt",
    "PublishedFinanceStatsRelease",
    "SourceConfig",
    "SourceInfo",
    "UnknownIndicatorError",
    "WegweiserError",
    "WegweiserExport",
    "WegweiserObservation",
    "YearLoadResult",
    "ars_to_ags",
    "build_frozen_answers",
    "format_release_summary",
    "freeze_release",
    "get_finance_stats",
    "list_finance_stats_areas",
    "load_files",
    "load_instance",
    "load_prepared",
    "load_release",
    "load_source",
    "lookup_wegweiser_indicator",
    "match_debt_record",
    "match_wegweiser_area",
    "prepare_files",
    "read_debt_workbook",
    "read_wegweiser_csv",
    "render_license_text",
    "require_indicator",
    "sha256_file",
    "write_release_files",
]
