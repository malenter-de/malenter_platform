"""Workbook specification types and headerless-layout builder for state workbooks."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from election_files.headerless import HeaderlessLayout
from election_files.reading import (
    Contest,
    ContestKind,
    ElectionFileError,
    ElectionKind,
    Option,
    OptionKind,
    ReadingNote,
    ResultStatus,
)

GROUP_OPTION_NAMES: frozenset[str] = frozenset({"übrige", "sonstige", "wählergruppen", "ezb"})


@dataclass(frozen=True)
class OptionCol:
    """One option column located in a state workbook."""

    col_idx: int
    option: Option


@dataclass(frozen=True)
class ContestSpec:
    """Column indices for one contest inside a state workbook."""

    kind: ContestKind
    position: int
    invalid_col: int | None
    valid_col: int
    options: tuple[OptionCol, ...]

    def to_contest(self) -> Contest:
        return Contest(
            kind=self.kind,
            position=self.position,
            options=tuple(c.option for c in self.options),
        )


@dataclass(frozen=True)
class WorkbookSpec:
    """Normalized structural specification for reading a state workbook sheet."""

    data_start_idx: int
    roles: dict[str, int]
    contests: tuple[ContestSpec, ...]
    election_kind: ElectionKind | None
    mixed_kreisfreie: bool
    election_date: date | None
    year: int | None
    result_status: ResultStatus
    state_prefix: str | None
    notes: tuple[ReadingNote, ...]
    text_encoding_repair: str | None = None
    expected_totals: tuple[tuple[int, str, str, int], ...] = ()


def classify_option(
    name: str,
    contest_kind: ContestKind,
    override: OptionKind | None,
) -> OptionKind:
    """Classify one option column into ``group``, ``candidate`` or ``list``."""
    if override is not None:
        return override
    low = name.strip().lower()
    if low in GROUP_OPTION_NAMES:
        return "group"
    if contest_kind == "first_vote":
        return "candidate"
    if "," in name and not any(
        tok in low for tok in ("e.v.", "partei", "gemeinschaft", "bündnis", "liste", "initiative")
    ):
        return "candidate"
    return "list"


def spec_from_headerless(layout: HeaderlessLayout, *, filename: str) -> WorkbookSpec:
    """Build a ``WorkbookSpec`` from a SHA-256-registered ``HeaderlessLayout``."""
    roles: dict[str, int] = {}
    first_inv = first_val = second_inv = second_val = single_inv = single_val = None
    first_opts: list[OptionCol] = []
    second_opts: list[OptionCol] = []
    single_opts: list[OptionCol] = []

    opt_targets: dict[str, tuple[ContestKind, list[OptionCol]]] = {
        "first_option": ("first_vote", first_opts),
        "second_option": ("second_vote", second_opts),
        "single_option": ("single", single_opts),
    }
    for idx, col in enumerate(layout.columns):
        role = col.role
        if role == "first_invalid":
            first_inv = idx
        elif role == "first_valid":
            first_val = idx
        elif role == "second_invalid":
            second_inv = idx
        elif role == "second_valid":
            second_val = idx
        elif role == "single_invalid":
            single_inv = idx
        elif role == "single_valid":
            single_val = idx
        elif role in opt_targets:
            ck, bucket = opt_targets[role]
            opt = Option(
                len(bucket) + 1,
                classify_option(col.heading, ck, col.option_kind),
                col.heading,
                col.heading,
                col.code,
            )
            bucket.append(OptionCol(idx, opt))
        else:
            roles[role] = idx

    contests: list[ContestSpec] = []
    if first_val is not None:
        contests.append(ContestSpec("first_vote", 1, first_inv, first_val, tuple(first_opts)))
    if second_val is not None:
        contests.append(ContestSpec("second_vote", 2, second_inv, second_val, tuple(second_opts)))
    if single_val is not None:
        contests.append(ContestSpec("single", 1, single_inv, single_val, tuple(single_opts)))
    if not contests:
        raise ElectionFileError(f"Headerless layout for {filename} declares no contests")

    notes: list[ReadingNote] = [
        ReadingNote(
            code="headerless_layout",
            message=(
                f"Headerless workbook read by declared layout from {layout.description_document} "
                f"(p. {layout.description_page}, sha256={layout.sha256})"
            ),
        )
    ]
    if layout.note:
        notes.append(ReadingNote(code="source_remark", message=layout.note))
    expected_specs: list[tuple[int, str, str, int]] = []
    if layout.expected_totals:
        col_by_code = {col.code: (idx, col.heading) for idx, col in enumerate(layout.columns)}
        for exp_code, exp_val in layout.expected_totals.items():
            if exp_code not in col_by_code:
                raise ElectionFileError(
                    f"Headerless layout for {filename} names unknown expected_totals code {exp_code!r}"
                )
            col_i, col_h = col_by_code[exp_code]
            expected_specs.append((col_i, exp_code, col_h, exp_val))
    return WorkbookSpec(
        data_start_idx=0,
        roles=roles,
        contests=tuple(contests),
        election_kind=layout.election_kind,
        mixed_kreisfreie=layout.mixed_kreisfreie,
        election_date=layout.election_date,
        year=layout.year,
        result_status=layout.result_status,
        state_prefix=layout.state_prefix,
        notes=tuple(notes),
        text_encoding_repair=layout.text_encoding_repair,
        expected_totals=tuple(expected_specs),
    )


__all__ = [
    "GROUP_OPTION_NAMES",
    "ContestSpec",
    "OptionCol",
    "WorkbookSpec",
    "classify_option",
    "spec_from_headerless",
]
