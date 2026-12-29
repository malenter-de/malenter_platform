"""Pure readers for official German election files."""

from __future__ import annotations

from election_files.area_totals import (
    AREA_TOTALS_BASES,
    AREA_TOTALS_BASIS_ORDER,
    AREA_TOTALS_SCHEMA_VERSION,
    AreaTotals,
    AreaTotalsBasis,
    BasisOptionTotal,
    BasisTotals,
    ContestTotals,
    area_totals_from_dict,
    area_totals_from_json,
    area_totals_to_dict,
    area_totals_to_json,
)
from election_files.codec import (
    reading_from_dict,
    reading_from_json,
    reading_to_dict,
    reading_to_json,
)
from election_files.dispatch import read_election_file
from election_files.federal import read_federal_zip
from election_files.federal_totals import total_federal_zip
from election_files.headerless import HeaderlessColumn, HeaderlessLayout, load_headerless_layouts
from election_files.html_table import read_html_table
from election_files.local_common import DEFAULT_LOCAL_LIMITS, LocalReaderLimits
from election_files.municipal_table import read_municipal_table
from election_files.pcwahl import read_pcwahl_html, read_pcwahl_js
from election_files.pdf_table import read_pdf_table
from election_files.reading import (
    AREA_KEY_SOURCES,
    SCHEMA_VERSION,
    AreaKeySource,
    AreaRef,
    Contest,
    ContestKind,
    DocumentMeta,
    ElectionFileError,
    ElectionKind,
    ElectionMeta,
    Option,
    OptionKind,
    OptionSeat,
    OptionVote,
    PostalMode,
    Reading,
    ReadingNote,
    ReadingValidationError,
    ResultStatus,
    SeatAllocation,
    Turnout,
    Unit,
    UnitContestResult,
    UnitKind,
    UnknownColumnError,
    ZipLimitError,
)
from election_files.report_transcription import (
    REPORT_TRANSCRIPTION_FORMAT,
    REPORT_TRANSCRIPTION_SCHEMA_VERSION,
    is_report_transcription_json,
    read_report_transcription,
    total_report_transcription,
)
from election_files.state_totals import total_state_workbook, total_wahlen_sh_csv
from election_files.state_workbook import read_state_workbook
from election_files.wahlen_sh_csv import read_wahlen_sh_csv
from election_files.zip_io import DEFAULT_MAX_MEMBER_BYTES

__all__ = [
    "AREA_KEY_SOURCES",
    "AREA_TOTALS_BASES",
    "AREA_TOTALS_BASIS_ORDER",
    "AREA_TOTALS_SCHEMA_VERSION",
    "DEFAULT_LOCAL_LIMITS",
    "DEFAULT_MAX_MEMBER_BYTES",
    "REPORT_TRANSCRIPTION_FORMAT",
    "REPORT_TRANSCRIPTION_SCHEMA_VERSION",
    "SCHEMA_VERSION",
    "AreaKeySource",
    "AreaRef",
    "AreaTotals",
    "AreaTotalsBasis",
    "BasisOptionTotal",
    "BasisTotals",
    "Contest",
    "ContestKind",
    "ContestTotals",
    "DocumentMeta",
    "ElectionFileError",
    "ElectionKind",
    "ElectionMeta",
    "HeaderlessColumn",
    "HeaderlessLayout",
    "LocalReaderLimits",
    "Option",
    "OptionKind",
    "OptionSeat",
    "OptionVote",
    "PostalMode",
    "Reading",
    "ReadingNote",
    "ReadingValidationError",
    "ResultStatus",
    "SeatAllocation",
    "Turnout",
    "Unit",
    "UnitContestResult",
    "UnitKind",
    "UnknownColumnError",
    "ZipLimitError",
    "area_totals_from_dict",
    "area_totals_from_json",
    "area_totals_to_dict",
    "area_totals_to_json",
    "is_report_transcription_json",
    "load_headerless_layouts",
    "read_election_file",
    "read_federal_zip",
    "read_html_table",
    "read_municipal_table",
    "read_pcwahl_html",
    "read_pcwahl_js",
    "read_pdf_table",
    "read_report_transcription",
    "read_state_workbook",
    "read_wahlen_sh_csv",
    "reading_from_dict",
    "reading_from_json",
    "reading_to_dict",
    "reading_to_json",
    "total_federal_zip",
    "total_report_transcription",
    "total_state_workbook",
    "total_wahlen_sh_csv",
]
