"""The model forms of Schleswig-Holstein's partial plans: which rows are totals.

Every total row is a sum or a difference of other rows, the same in every
column. The reader needs to know which rows are totals, because a total is
never broken down into items; the check recomputes them.
"""

from __future__ import annotations

from collections.abc import Collection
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


# 27-row partial result plan variant: inserts row 18 ("Globale
# Minderaufwendungen nach § 26 Abs. 1 Satz 3 GemHVO", account group 59,
# subtracted in row 19), shifting rows 18..26 down by one to 19..27.
PARTIAL_RESULT_27 = (
    Rule(10, span(1, 9)),
    Rule(19, span(11, 16), (18,)),
    Rule(20, (10,), (19,)),
    Rule(23, (21,), (22,)),
    Rule(24, (20, 23)),
    Rule(27, (24, 25), (26,)),
)


# The overall plans (Muster 1 and 2 of Schleswig-Holstein).
# The overall result plan omits row 17 ("davon Verfügungsmittel"), shifting
# rows 17 to 22 up by one. Depending on the year it closes at row 24 (reserve
# drawdown in 23: "Zeilen 22 und 23") or at row 25 (global expense reduction
# in 23, account group 59, and reserve drawdown in 24, account group 49:
# "Zeile 22 abzgl. Zeile 23 und 24", i.e. 22 - 23 + 24; row 23 is 0 in the
# 2026 archived supplement, so this sign follows the printed formula and has
# not yet been observed on a non-zero real document).
OVERALL_RESULT_BASE = (
    Rule(10, span(1, 9)),
    Rule(17, span(11, 16)),
    Rule(18, (10,), (17,)),
    Rule(21, (19,), (20,)),
    Rule(22, (18, 21)),
)
OVERALL_FINANCIAL = (
    *RULES["financial"],
    Rule(44, (36, 43), optional=True),
    Rule(48, (44, 45, 47), (46,), optional=True),
)


# The overall annual accounts statements (Jahresabschluss: Ergebnisrechnung and
# Finanzrechnung). Outflow rows printed with a leading `-` carry a trailing
# minus sign in the PDF (result row 20; financial rows 35b, 40, 41, 42, 46), so
# their totals add the signed row values.
ACCOUNTS_RESULT_BASE = (
    Rule(10, span(1, 9)),
    Rule(17, span(11, 16)),
    Rule(18, (10,), (17,)),
    Rule(21, (19, 20)),
    Rule(22, (18, 21)),
)
ACCOUNTS_FINANCIAL = (
    Rule(9, span(1, 8)),
    Rule(16, span(10, 15)),
    Rule(17, (9,), (16,)),
    Rule(26, span(18, 25)),
    Rule(34, span(27, 33)),
    Rule(35, (26,), (34,)),
    Rule(36, (17, 35)),
    Rule(43, (37, 38, 39, 40, 41, 42), optional=True),
    Rule(44, (36, 43), optional=True),
    Rule(48, (44, 45, 46, 47), optional=True),
)


def rules(
    statement: str,
    *,
    overall: bool = False,
    accounts: bool = False,
    rows: Collection[int] | None = None,
) -> tuple[Rule, ...]:
    """Return the total rules for a partial, overall or annual-accounts statement."""
    if accounts:
        if statement == "financial":
            return ACCOUNTS_FINANCIAL
        if statement == "result":
            closing = (
                Rule(25, (22, 24), (23,))
                if rows is not None and 25 in rows
                else Rule(24, (22, 23), optional=True)
            )
            return (*ACCOUNTS_RESULT_BASE, closing)
        raise KeyError(statement)
    if not overall:
        if statement == "result" and rows is not None and 27 in rows:
            return PARTIAL_RESULT_27
        return RULES[statement]
    if statement == "financial":
        return OVERALL_FINANCIAL
    if statement == "result":
        closing = (
            Rule(25, (22, 24), (23,))
            if rows is not None and 25 in rows
            else Rule(24, (22, 23), optional=True)
        )
        return (*OVERALL_RESULT_BASE, closing)
    raise KeyError(statement)


def totals(
    statement: str,
    *,
    overall: bool = False,
    accounts: bool = False,
    rows: Collection[int] | None = None,
) -> set[int]:
    """Return the numbers of the total rows of a statement's form."""
    return {rule.total for rule in rules(statement, overall=overall, accounts=accounts, rows=rows)}
