"""Official municipal population statistics: workbook reader and database loader."""

from __future__ import annotations

from bevoelkerung.answers import (
    MissingSourceMetadataError,
    PopulationRow,
    PublishedPopulationRelease,
    get_population,
    list_population_areas,
    load_release,
)
from bevoelkerung.freeze import (
    build_frozen_answers,
    freeze_release,
)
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
from bevoelkerung.release import (
    DATASET_ID,
    POPULATION_COLUMNS,
    PopulationReleaseResult,
    SourceInfo,
    format_release_summary,
    render_license_text,
    write_release_files,
)

__all__ = [
    "DATASET_ID",
    "DOCUMENT_KIND",
    "POPULATION_COLUMNS",
    "AreaConfig",
    "InstanceConfig",
    "InstanceConfigError",
    "LoadError",
    "MissingSourceMetadataError",
    "MunicipalityPopulation",
    "PopulationLoadResult",
    "PopulationReleaseResult",
    "PopulationRow",
    "PopulationWorkbook",
    "PublishedPopulationRelease",
    "SourceConfig",
    "SourceInfo",
    "WorkbookError",
    "ars_to_ags",
    "build_frozen_answers",
    "format_release_summary",
    "freeze_release",
    "get_population",
    "list_population_areas",
    "load_files",
    "load_instance",
    "load_population",
    "load_release",
    "load_source",
    "match_area_record",
    "read_workbook",
    "render_license_text",
    "write_release_files",
]
