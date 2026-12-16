"""The model forms of Schleswig-Holstein's partial plans: which rows are totals.

Every total row is a sum or a difference of other rows, the same in every
column. The reader needs to know which rows are totals, because a total is
never broken down into items; the check recomputes them.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Rule:
    """A total row: the rows it adds and the rows it subtracts.

    An optional rule applies only where its total row is printed: the
    financing rows 37 to 43 appear in the financial plan of the general
    finance product in some years, and nowhere else.
    """

    total: int
    plus: tuple[int, ...]
    minus: tuple[int, ...] = ()
    optional: bool = False

    @property
    def terms(self) -> tuple[int, ...]:
        """Every row the total is computed from."""
        return self.plus + self.minus

    @property
    def tolerance(self) -> int:
        """The largest difference rounding can explain: half a euro per term, and the total's own."""
        return (len(self.terms) + 1) // 2


def span(first: int, last: int) -> tuple[int, ...]:
    """Return the row numbers from first to last, both included."""
    return tuple(range(first, last + 1))


# The model forms of Schleswig-Holstein, as the plans 2021 to 2026 print them.
# Row 17 of the result plan ("davon Verfügungsmittel") is part of row 16 and
# in no total.
RULES = {
    "result": (
        Rule(10, span(1, 9)),
        Rule(18, span(11, 16)),
        Rule(19, (10,), (18,)),
        Rule(22, (20,), (21,)),
        Rule(23, (19, 22)),
        Rule(26, (23, 24), (25,)),
    ),
    "financial": (
        Rule(9, span(1, 8)),
        Rule(16, span(10, 15)),
        Rule(17, (9,), (16,)),
        Rule(26, span(18, 25)),
        Rule(34, span(27, 33)),
        Rule(35, (26,), (34,)),
        Rule(36, (17, 35)),
        Rule(43, (37, 38, 39), (40, 41, 42), optional=True),
    ),
}


def totals(statement: str) -> set[int]:
    """Return the numbers of the total rows of a statement's form."""
    return {rule.total for rule in RULES[statement]}
