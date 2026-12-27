"""Neutral core handover types for statutory budget schedule readers.

Contract: ``spec/readings/schedule_reading.md``.

Every format reader for statutory schedules outside core budget statements
(debt, reserves, maturities, cash-flow memos, and future statutory schedules
such as investments, grants, balance sheets, and staffing) fills these
dataclasses and returns them across ``malenter.sandbox`` as strictly validated
UTF-8 JSON. Readers know no municipality, no fixed year, no fixed page, and no
database.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

SCHEDULE_COLUMN_MEANINGS: frozenset[str] = frozenset(
    {
        "opening_stock",
        "closing_stock",
        "stock_at_date",
        "inflow",
        "outflow",
        "addition",
        "withdrawal",
        "change",
        "change_pct",
        "plan",
        "actual",
        "maturity_lt_1y",
        "maturity_1_5y",
        "maturity_gt_5y",
        "maturity_year",
        "per_resident_printed",
        "carryover_authorisation",
        "memo_borrowing",
    }
)

SCHEDULE_BASES: frozenset[str] = frozenset(
    {
        "actual",
        "plan",
        "unstated",
        "supplement_previous",
        "supplement_change",
        "supplement_new",
    }
)

SCHEDULE_UNITS: frozenset[str] = frozenset({"EUR", "EUR_per_resident", "percent", "FTE"})

SCHEDULE_CHECK_KINDS: frozenset[str] = frozenset(
    {
        "rollforward",
        "vertical_sum",
        "horizontal_sum",
        "total_debt_i",
        "total_debt_ii",
        "yoy_change",
    }
)

SCHEDULE_CHECK_STATUSES: frozenset[str] = frozenset({"exact", "rounding", "failed"})

SCHEDULE_TABLE_STATUSES: frozenset[str] = frozenset(
    {"exact", "rounding", "failed", "incomplete", "unchecked", "empty_notice"}
)

__all__ = [
    "SCHEDULE_BASES",
    "SCHEDULE_CHECK_KINDS",
    "SCHEDULE_CHECK_STATUSES",
    "SCHEDULE_COLUMN_MEANINGS",
    "SCHEDULE_TABLE_STATUSES",
    "SCHEDULE_UNITS",
    "ScheduleCheck",
    "ScheduleReading",
    "ScheduleRefusalError",
    "ScheduleRow",
    "ScheduleTable",
    "ScheduleUnreadable",
    "format_decimal",
]


class ScheduleRefusalError(ValueError):
    """Typed refusal from a statutory schedule reader or mapper.

    Subclasses :class:`ValueError` for backwards compatibility with callers that
    isolate reader refusals, while carrying a stable machine-readable
    ``reason_code`` and a user-facing German ``detail_de`` sentence so callers
    never parse English exception prose.
    """

    def __init__(
        self,
        message: str,
        *,
        reason_code: str,
        detail_de: str,
    ) -> None:
        super().__init__(message)
        self.reason_code = reason_code
        self.detail_de = detail_de


def format_decimal(value: Decimal | None) -> str | None:
    """Format a :class:`Decimal` as a plain fixed-point string without trailing zeros."""
    if value is None:
        return None
    text = format(value.normalize(), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _validate_evidence(page: int | None, source_line: int | None, label: str) -> None:
    if (page is None) == (source_line is None):
        msg = (
            f"{label}: exactly one of page or source_line must be set "
            f"(got page={page!r}, source_line={source_line!r})."
        )
        raise ValueError(msg)
    if page is not None and (isinstance(page, bool) or page < 1):
        msg = f"{label}: page must be >= 1, got {page!r}."
        raise ValueError(msg)
    if source_line is not None and (isinstance(source_line, bool) or source_line < 1):
        msg = f"{label}: source_line must be >= 1, got {source_line!r}."
        raise ValueError(msg)


@dataclass(frozen=True)
class ScheduleRow:
    """One neutral cell extracted from a statutory budget schedule table."""

    schedule: str
    row_key: str
    printed_label: str | None
    row_order: int
    column_meaning: str
    amount: Decimal
    unit: str = "EUR"
    is_total: bool = False
    basis: str | None = None
    basis_inferred: bool = False
    fiscal_year: int | None = None
    as_of_date: str | None = None
    maturity_year: int | None = None
    maturity_open_ended: bool = False
    precision_eur: int | None = None
    page: int | None = None
    source_line: int | None = None
    section: str | None = None
    footnote_marks: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        _validate_evidence(
            self.page,
            self.source_line,
            f"ScheduleRow({self.schedule!r}, {self.row_key!r})",
        )
        if not self.schedule.strip():
            msg = "ScheduleRow.schedule must not be empty."
            raise ValueError(msg)
        if not self.row_key.strip():
            msg = "ScheduleRow.row_key must not be empty."
            raise ValueError(msg)
        if self.row_order < 1:
            msg = f"ScheduleRow.row_order must be >= 1, got {self.row_order!r}."
            raise ValueError(msg)
        if self.column_meaning not in SCHEDULE_COLUMN_MEANINGS:
            msg = f"Unknown schedule column_meaning {self.column_meaning!r}."
            raise ValueError(msg)
        if self.basis is not None and self.basis not in SCHEDULE_BASES:
            msg = f"Unknown schedule basis {self.basis!r}."
            raise ValueError(msg)
        if self.unit not in SCHEDULE_UNITS:
            msg = f"Unknown schedule unit {self.unit!r}."
            raise ValueError(msg)
        if not self.amount.is_finite():
            msg = f"ScheduleRow.amount must be finite, got {self.amount!r}."
            raise ValueError(msg)


@dataclass(frozen=True)
class ScheduleCheck:
    """One recomputed arithmetic check on a printed sum or roll-forward inside a schedule."""

    schedule: str
    check_kind: str
    subject: str
    printed_value: Decimal
    computed_value: Decimal
    tolerance: Decimal
    status: str
    fiscal_year: int | None = None
    page: int | None = None
    source_line: int | None = None
    note: str | None = None

    def __post_init__(self) -> None:
        _validate_evidence(
            self.page,
            self.source_line,
            f"ScheduleCheck({self.schedule!r}, {self.check_kind!r}, {self.subject!r})",
        )
        if not self.schedule.strip():
            msg = "ScheduleCheck.schedule must not be empty."
            raise ValueError(msg)
        if self.check_kind not in SCHEDULE_CHECK_KINDS:
            msg = f"Unknown schedule check_kind {self.check_kind!r}."
            raise ValueError(msg)
        if not self.subject.strip():
            msg = "ScheduleCheck.subject must not be empty."
            raise ValueError(msg)
        if self.status not in SCHEDULE_CHECK_STATUSES:
            msg = f"Unknown schedule check status {self.status!r}."
            raise ValueError(msg)
        if (
            not self.printed_value.is_finite()
            or not self.computed_value.is_finite()
            or not self.tolerance.is_finite()
        ):
            msg = "ScheduleCheck values and tolerance must be finite Decimals."
            raise ValueError(msg)


@dataclass(frozen=True)
class ScheduleUnreadable:
    """One statutory schedule page or line block whose text could not be read."""

    schedule: str
    reason: str
    page: int | None = None
    page_end: int | None = None
    source_line: int | None = None

    def __post_init__(self) -> None:
        _validate_evidence(
            self.page,
            self.source_line,
            f"ScheduleUnreadable({self.schedule!r})",
        )
        if self.page_end is not None and (
            isinstance(self.page_end, bool) or self.page is None or self.page_end < self.page
        ):
            msg = (
                f"ScheduleUnreadable({self.schedule!r}): page_end must be >= page when set "
                f"(got page={self.page!r}, page_end={self.page_end!r})."
            )
            raise ValueError(msg)
        if not self.schedule.strip():
            msg = "ScheduleUnreadable.schedule must not be empty."
            raise ValueError(msg)
        if not self.reason.strip():
            msg = "ScheduleUnreadable.reason must not be empty."
            raise ValueError(msg)


@dataclass(frozen=True)
class ScheduleTable:
    """One parsed statutory schedule table with its neutral rows and arithmetic checks."""

    schedule: str
    legal_reference: str
    title: str
    pages: tuple[int, ...] = ()
    source_lines: tuple[int, ...] = ()
    unit_eur: int | None = None
    is_empty_notice: bool = False
    empty_notice_text: str | None = None
    rows: tuple[ScheduleRow, ...] = ()
    checks: tuple[ScheduleCheck, ...] = ()
    footnotes: dict[str, str] = field(default_factory=dict)
    problems: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()
    check_status: str = "unchecked"

    def __post_init__(self) -> None:
        if not self.schedule.strip():
            msg = "ScheduleTable.schedule must not be empty."
            raise ValueError(msg)
        if not self.legal_reference.strip():
            msg = "ScheduleTable.legal_reference must not be empty."
            raise ValueError(msg)
        if not self.pages and not self.source_lines:
            msg = f"ScheduleTable({self.schedule!r}): pages or source_lines must be non-empty."
            raise ValueError(msg)
        if self.pages and self.source_lines:
            msg = f"ScheduleTable({self.schedule!r}): cannot set both pages and source_lines."
            raise ValueError(msg)
        if self.check_status not in SCHEDULE_TABLE_STATUSES:
            msg = f"Unknown schedule check_status {self.check_status!r}."
            raise ValueError(msg)


@dataclass(frozen=True)
class ScheduleReading:
    """Neutral reading returned by any statutory schedule reader."""

    tables: tuple[ScheduleTable, ...] = ()
    unreadable: tuple[ScheduleUnreadable, ...] = ()
    pages: int = 0
    source_lines: int = 0

    def __post_init__(self) -> None:
        if self.pages < 0 or self.source_lines < 0:
            msg = "ScheduleReading pages and source_lines must be non-negative."
            raise ValueError(msg)
