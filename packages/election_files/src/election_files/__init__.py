"""Pure readers for official German election files."""

from __future__ import annotations

from election_files.codec import (
    reading_from_dict,
    reading_from_json,
    reading_to_dict,
    reading_to_json,
)
from election_files.federal import read_federal_zip
from election_files.reading import (
    SCHEMA_VERSION,
    AreaRef,
    Contest,
    ContestKind,
    DocumentMeta,
    ElectionFileError,
    ElectionKind,
    ElectionMeta,
    Option,
    OptionKind,
    OptionVote,
    PostalMode,
    Reading,
    ReadingNote,
    ReadingValidationError,
    ResultStatus,
    Turnout,
    Unit,
    UnitContestResult,
    UnitKind,
    UnknownColumnError,
    ZipLimitError,
)
from election_files.zip_io import DEFAULT_MAX_MEMBER_BYTES

__all__ = [
    "DEFAULT_MAX_MEMBER_BYTES",
    "SCHEMA_VERSION",
    "AreaRef",
    "Contest",
    "ContestKind",
    "DocumentMeta",
    "ElectionFileError",
    "ElectionKind",
    "ElectionMeta",
    "Option",
    "OptionKind",
    "OptionVote",
    "PostalMode",
    "Reading",
    "ReadingNote",
    "ReadingValidationError",
    "ResultStatus",
    "Turnout",
    "Unit",
    "UnitContestResult",
    "UnitKind",
    "UnknownColumnError",
    "ZipLimitError",
    "read_federal_zip",
    "reading_from_dict",
    "reading_from_json",
    "reading_to_dict",
    "reading_to_json",
]
