"""Neutral core handover types for statutory holdings overview readers.

Contract: ``spec/readings/holdings_reading.md``.

Every format reader for statutory municipal holdings overviews (such as
``budget_pdf.holdings`` or a future CSV / spreadsheet reader) fills these
dataclasses and returns them across ``malenter.sandbox`` as strictly validated
UTF-8 JSON. Readers know no organisation, no municipality and no database.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

HOLDINGS_METRICS: frozenset[str] = frozenset(
    {
        "capital",
        "holder_capital",
        "share_pct",
        "result",
        "holder_payment",
        "equity",
        "loans",
        "loans_opening",
        "loans_borrowing",
        "loans_repayment",
        "investments",
        "total_debt_core",
        "total_debt_cash",
        "total_debt_i",
        "total_debt_ii",
    }
)

HOLDINGS_BASES: frozenset[str] = frozenset({"actual", "plan", "unstated"})
HOLDINGS_UNITS: frozenset[str] = frozenset({"EUR", "percent"})
HOLDINGS_OVERVIEWS: frozenset[str] = frozenset(
    {
        "nr13_overview",
        "nr14_financial_position",
        "nr15_loans",
        "nr16_investments",
        "nr17_total_debt",
        "annex44_overview",
    }
)
HOLDINGS_DOCUMENT_KINDS: frozenset[str] = frozenset(
    {"budget_plan", "supplementary_budget", "annual_accounts"}
)
HOLDINGS_SUM_CHECK_KINDS: frozenset[str] = frozenset(
    {"total_debt_i", "total_debt_ii", "loan_rollforward", "share_capital"}
)
HOLDINGS_SUM_CHECK_STATUSES: frozenset[str] = frozenset({"exact", "rounding", "failed"})

__all__ = [
    "HOLDINGS_BASES",
    "HOLDINGS_DOCUMENT_KINDS",
    "HOLDINGS_METRICS",
    "HOLDINGS_OVERVIEWS",
    "HOLDINGS_SUM_CHECK_KINDS",
    "HOLDINGS_SUM_CHECK_STATUSES",
    "HOLDINGS_UNITS",
    "HoldingsFact",
    "HoldingsReading",
    "HoldingsSumCheck",
]


def _validate_evidence(page: int | None, source_line: int | None, label: str) -> None:
    if (page is None) == (source_line is None):
        msg = (
            f"{label}: exactly one of page or source_line must be set "
            f"(got page={page!r}, source_line={source_line!r})."
        )
        raise ValueError(msg)
    if page is not None and page < 1:
        msg = f"{label}: page must be >= 1, got {page!r}."
        raise ValueError(msg)
    if source_line is not None and source_line < 1:
        msg = f"{label}: source_line must be >= 1, got {source_line!r}."
        raise ValueError(msg)


@dataclass(frozen=True)
class HoldingsFact:
    """One yearly fact extracted from a statutory holdings overview."""

    printed_name: str
    section: str | None
    fiscal_year: int
    metric: str
    basis: str
    value: Decimal
    unit: str
    precision_eur: int | None
    overview: str
    page: int | None = None
    source_line: int | None = None
    is_municipality_total: bool = False
    holder_specific: bool = False
    basis_inferred: bool = False
    footnote: str | None = None

    def __post_init__(self) -> None:
        _validate_evidence(self.page, self.source_line, f"HoldingsFact({self.metric!r})")
        if not self.is_municipality_total and not self.printed_name.strip():
            msg = "HoldingsFact requires non-empty printed_name unless is_municipality_total=True."
            raise ValueError(msg)
        if self.metric not in HOLDINGS_METRICS:
            msg = f"Unknown holdings metric {self.metric!r}."
            raise ValueError(msg)
        if self.basis not in HOLDINGS_BASES:
            msg = f"Unknown holdings basis {self.basis!r}; expected 'actual', 'plan' or 'unstated'."
            raise ValueError(msg)
        if self.unit not in HOLDINGS_UNITS:
            msg = f"Unknown holdings unit {self.unit!r}; expected 'EUR' or 'percent'."
            raise ValueError(msg)
        if self.overview not in HOLDINGS_OVERVIEWS:
            msg = f"Unknown holdings overview {self.overview!r}."
            raise ValueError(msg)
        if not self.value.is_finite():
            msg = f"HoldingsFact value must be finite, got {self.value!r}."
            raise ValueError(msg)


@dataclass(frozen=True)
class HoldingsSumCheck:
    """One recomputed arithmetic check on a printed sum or roll-forward."""

    overview: str
    check_kind: str
    subject: str
    fiscal_year: int | None
    printed_value: Decimal
    computed_value: Decimal
    tolerance: Decimal
    status: str
    page: int | None = None
    source_line: int | None = None
    note: str | None = None

    def __post_init__(self) -> None:
        _validate_evidence(
            self.page, self.source_line, f"HoldingsSumCheck({self.check_kind!r}, {self.subject!r})"
        )
        if self.overview not in HOLDINGS_OVERVIEWS:
            msg = f"Unknown holdings overview {self.overview!r}."
            raise ValueError(msg)
        if self.check_kind not in HOLDINGS_SUM_CHECK_KINDS:
            msg = f"Unknown holdings sum check kind {self.check_kind!r}."
            raise ValueError(msg)
        if self.status not in HOLDINGS_SUM_CHECK_STATUSES:
            msg = f"Unknown holdings sum check status {self.status!r}."
            raise ValueError(msg)
        if not self.subject.strip():
            msg = "HoldingsSumCheck subject must not be empty."
            raise ValueError(msg)


@dataclass(frozen=True)
class HoldingsReading:
    """Neutral holdings overview reading returned by any format reader."""

    document_kind: str
    document_year: int
    facts: tuple[HoldingsFact, ...] = ()
    sum_checks: tuple[HoldingsSumCheck, ...] = ()
    skipped: tuple[tuple[int, str], ...] = ()
    pages: int = 0
    source_lines: int = 0

    def __post_init__(self) -> None:
        if self.document_kind not in HOLDINGS_DOCUMENT_KINDS:
            msg = f"Unknown document_kind {self.document_kind!r}."
            raise ValueError(msg)
        if self.pages < 0 or self.source_lines < 0:
            msg = "pages and source_lines must be non-negative."
            raise ValueError(msg)
