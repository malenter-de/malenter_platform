"""Official municipal finance statistics: readers, indicator catalogue and database loader."""

from __future__ import annotations

from finanzstatistik.debt_reader import (
    DebtWorkbook,
    DebtWorkbookError,
    MunicipalityDebt,
    read_debt_workbook,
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
from finanzstatistik.wegweiser_reader import (
    WegweiserError,
    WegweiserExport,
    WegweiserObservation,
    read_wegweiser_csv,
)

__all__ = [
    "ALLOWED_UNITS",
    "DEBT_INDICATOR_CODES",
    "DOCUMENT_KIND",
    "INDICATORS",
    "INDICATOR_BY_CODE",
    "WEGWEISER_LABEL_TO_INDICATOR",
    "AreaConfig",
    "DebtWorkbook",
    "DebtWorkbookError",
    "FileLoadResult",
    "FinanceIndicator",
    "InstanceConfig",
    "InstanceConfigError",
    "LoadError",
    "MunicipalityDebt",
    "SourceConfig",
    "UnknownIndicatorError",
    "WegweiserError",
    "WegweiserExport",
    "WegweiserObservation",
    "YearLoadResult",
    "ars_to_ags",
    "load_files",
    "load_instance",
    "load_prepared",
    "load_source",
    "lookup_wegweiser_indicator",
    "match_debt_record",
    "match_wegweiser_area",
    "prepare_files",
    "read_debt_workbook",
    "read_wegweiser_csv",
    "require_indicator",
    "sha256_file",
]
