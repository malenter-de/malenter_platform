"""Official municipal population statistics: workbook reader and database loader."""

from __future__ import annotations

from bevoelkerung.instance import (
    AreaConfig,
    InstanceConfig,
    InstanceConfigError,
    SourceConfig,
    ars_to_ags,
    load_instance,
    load_source,
)
from bevoelkerung.load import (
    DOCUMENT_KIND,
    LoadError,
    PopulationLoadResult,
    load_files,
    load_population,
    match_area_record,
)
from bevoelkerung.reader import (
    MunicipalityPopulation,
    PopulationWorkbook,
    WorkbookError,
    read_workbook,
)

__all__ = [
    "DOCUMENT_KIND",
    "AreaConfig",
    "InstanceConfig",
    "InstanceConfigError",
    "LoadError",
    "MunicipalityPopulation",
    "PopulationLoadResult",
    "PopulationWorkbook",
    "SourceConfig",
    "WorkbookError",
    "ars_to_ags",
    "load_files",
    "load_instance",
    "load_population",
    "load_source",
    "match_area_record",
    "read_workbook",
]
