"""What a proof found: every comparison, its cause and whether the proof passes."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from haushalt.proof.explanations import Known

PROVEN = "every released figure behind the sum is printed so on its page"


@dataclass
class Comparison:
    """One printed figure against what the release says about it."""

    year: int
    check: str
    row: str
    column: str
    page: int | None
    printed: int | None
    released: int | None
    cause: str = ""
    detail: str = ""

    @property
    def equal(self) -> bool:
        return self.printed == self.released


@dataclass
class Outcome:
    """Every comparison made, and what could not be compared."""

    comparisons: list[Comparison] = field(default_factory=list)
    skipped: Counter[tuple[int, str, str]] = field(default_factory=Counter)
    stale: list[Known] = field(default_factory=list)
    missing: list[tuple[int, str]] = field(default_factory=list)

    @property
    def differences(self) -> list[Comparison]:
        return [item for item in self.comparisons if not item.equal]

    @property
    def unexplained(self) -> list[Comparison]:
        return [item for item in self.differences if item.cause == "unexplained"]

    @property
    def passed(self) -> bool:
        return not (self.unexplained or self.stale or self.missing)

    def add(
        self,
        year: int,
        check: str,
        row: str,
        column: str,
        page: int | None,
        printed: int | None,
        released: int | None,
        *,
        correction: str = "",
        terms: int = 1,
        actual: bool = False,
        proven: bool = False,
        detail: str = "",
    ) -> Comparison:
        """Record one comparison and, where the two differ, why.

        Args:
            year: Plan or fiscal year of the document.
            check: Name of the check.
            row: Row the figure stands in, as the report names it.
            column: Column or period of the figure.
            page: PDF page of the printed figure.
            printed: The figure as the document prints it, if it does.
            released: The figure as the release has it, if it does.
            correction: Name of the reviewed correction behind the difference.
            terms: How many figures a sum added up.
            actual: Whether these are actual results, which a sum rounds: each
                summand is released in whole euros, not in the printed cents.
            proven: Whether every released figure behind it is printed so. That
                places the fault in the document and does not explain it: the
                difference stays unexplained until a finding says why.
            detail: Evidence to report beside an equal or unexplained figure.
        """
        item = Comparison(year, check, row, column, page, printed, released, detail=detail)
        if not item.equal:
            if correction:
                item.cause, item.detail = "known correction", correction
            elif (
                actual
                and terms > 1
                and printed is not None
                and released is not None
                and abs(printed - released) <= terms // 2
            ):
                item.cause = "rounding"
            else:
                item.cause = "unexplained"
                if proven:
                    item.detail = PROVEN
        self.comparisons.append(item)
        return item

    def skip(self, year: int, check: str, reason: str, count: int = 1) -> None:
        """Record figures that could not be compared, with the reason."""
        if count:
            self.skipped[(year, check, reason)] += count
