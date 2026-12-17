"""Official municipal population statistics: workbook reader and database loader."""

from __future__ import annotations

from bevoelkerung.reader import (
    MunicipalityPopulation,
    PopulationWorkbook,
    WorkbookError,
    read_workbook,
)

__all__ = [
    "MunicipalityPopulation",
    "PopulationWorkbook",
    "WorkbookError",
    "read_workbook",
]
